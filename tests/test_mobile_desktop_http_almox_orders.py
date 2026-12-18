# -*- coding: utf-8 -*-
"""Testes HTTP de pedidos e recebimentos de reposição com servidor sintético."""
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path

import almox_db as adb
import mapa_db
from mobile import servidor as sv
from mobile.api_client import ClienteAPI, ErroAPI, ErroTransporte
from mobile.desktop_http_almox import sincronizar_catalogo_almox_http
import almox_reposicao as arep
from mobile import desktop_http_outbox as outbox
from mobile.desktop_http_almox_orders import (
    sincronizar_pedidos_almox_http,
    status_pedidos_almox_http,
)
from mobile.desktop_http_almox_movements import sincronizar_movimentos_almox_http


class ClienteComRespostaRecebimentoPerdida:
    """Simula perda da resposta depois que o servidor confirmou o recebimento."""

    def __init__(self, cliente):
        self.cliente = cliente
        self.perdeu = False

    def __getattr__(self, nome):
        return getattr(self.cliente, nome)

    def post(self, rota, dados=None, operation_id=None):
        resposta = self.cliente.post(rota, dados, operation_id=operation_id)
        if rota.endswith("/receber/sincronizar") and not self.perdeu:
            self.perdeu = True
            raise ErroTransporte("resposta perdida depois do recebimento")
        return resposta


class TestDesktopHttpAlmoxOrders(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="nutrilab-http-almox-orders-")
        self.addCleanup(self.tmp.cleanup)
        raiz = Path(self.tmp.name)
        self.desktop_db = str(raiz / "clinica.db")
        self.mobile_db = str(raiz / "mobile.db")

        adb.inicializar(self.desktop_db)
        mapa_db.inicializar(self.desktop_db)
        self.id_item_local = adb.salvar_item(
            self.desktop_db,
            {
                "nome": "Item sintético para pedidos",
                "unidade": "kg",
                "categoria": "Grãos e cereais",
                "valor_unitario": 5.0,
                "estoque_minimo": 0,
                "tipo_item": "insumo",
            },
        )

        self.senha_admin = sv.preparar_banco(self.mobile_db)
        self.server = sv.criar_servidor(self.mobile_db, 0, "127.0.0.1")
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._parar_servidor)

        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]
        self.api = ClienteAPI(self.url, timeout=5, cliente="desktop", versao_cliente="1.0.0")
        self.api.login("admin", self.senha_admin)
        self.data = sv.hoje()
        sincronizar_catalogo_almox_http(self.desktop_db, self.api)
        with closing(adb.conectar(self.desktop_db)) as conexao:
            row = conexao.execute(
                "SELECT id_item_mobile FROM Almox_Mobile_Vinculos WHERE id_item_desktop=?",
                (self.id_item_local,),
            ).fetchone()
        self.id_item_remoto = int(row["id_item_mobile"])

        self.device_id = "d" * 32
        self.id_pedido_local = 501
        self.id_movimento_local = 701
        self.order_operation_id = "pedido-%s-%d" % (self.device_id, self.id_pedido_local)
        self.receipt_operation_id = "almox-recebimento-%s-%d" % (self.device_id, self.id_movimento_local)
        self.movement_operation_id = "almox-%s-%d" % (self.device_id, self.id_movimento_local)

    def _parar_servidor(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def _criar_pedido(self, operation_id=None):
        operation_id = operation_id or self.order_operation_id
        payload = {
            "device_id": self.device_id,
            "id_pedido_desktop": self.id_pedido_local,
            "id_item": self.id_item_remoto,
            "quantidade": 10,
            "solicitado_em": self.data,
            "solicitado_por": "Equipe do almoxarifado",
            "fornecedor": "Fornecedor sintético",
            "observacao": "Pedido de teste",
            "operation_id": operation_id,
        }
        resposta = self.api.post(
            "admin/almox/pedidos/sincronizar",
            payload,
            operation_id=operation_id,
        )
        return resposta["id_pedido_mobile"], payload

    def _saldo(self):
        resposta = self.api.get(
            "estoque", parametros={"estoque": "almox", "data": self.data}
        )
        linha = next(
            (item for item in resposta["linhas"]
             if int(item["id_item"]) == self.id_item_remoto),
            None,
        )
        return float(linha["qtd"]) if linha else 0.0

    def _pedidos(self):
        return self.api.get("admin/almox/pedidos")["pedidos"]

    def _movimentos(self):
        return self.api.get(
            "admin/almox/movimentos",
            parametros={"inicio": self.data, "fim": self.data},
        )["movimentos"]

    def _payload_recebimento(self, pedido_remoto, quantidade=6, custo_total=30):
        preco = float(custo_total) / float(quantidade)
        movimento = {
            "device_id": self.device_id,
            "id_movimento_desktop": self.id_movimento_local,
            "id_item": self.id_item_remoto,
            "data": self.data,
            "hora": "10:30:00",
            "operacao": "entrada",
            "motivo": "compra",
            "quantidade": quantidade,
            "valor_unitario": preco,
            "refeicao": None,
            "observacao": "Recebimento do pedido local #%d" % self.id_pedido_local,
            "responsavel": "Equipe do recebimento",
            "id_estorno_de_desktop": None,
            "saldo_antes": self._saldo(),
            "operation_id": self.movement_operation_id,
        }
        return {
            "operation_id": self.receipt_operation_id,
            "data_recebimento": self.data,
            "recebido_por": "Equipe do recebimento",
            "quantidade_recebida": quantidade,
            "custo_total_compra": custo_total,
            "movimento": movimento,
        }

    def test_capacidades_anuncia_recurso_de_pedidos_almox(self):
        capacidades = self.api.capacidades()
        recurso = capacidades["resource_schemas"]["admin_almox_orders"]
        self.assertEqual(
            recurso["create_route"],
            "/api/v1/admin/almox/pedidos/sincronizar",
        )
        self.assertEqual(
            recurso["receive_route"],
            "/api/v1/admin/almox/pedidos/{id}/receber/sincronizar",
        )
        self.assertTrue(recurso["partial_receipt"])
        self.assertTrue(recurso["requires_admin"])

    def test_criar_pedido_nao_altera_saldo_e_reenvio_nao_duplica(self):
        pedido_remoto, payload = self._criar_pedido()

        self.assertGreater(pedido_remoto, 0)
        self.assertEqual(self._saldo(), 0.0)
        pedidos = self._pedidos()
        self.assertEqual(len(pedidos), 1)
        self.assertEqual(pedidos[0]["status"], "pendente")
        self.assertEqual(pedidos[0]["qtd"], 10)
        self.assertEqual(pedidos[0]["solicitado_nome"], "Equipe do almoxarifado")
        self.assertEqual(pedidos[0]["fornecedor"], "Fornecedor sintético")
        self.assertIsNone(pedidos[0]["quantidade_recebida"])

        repetido = self.api.post(
            "admin/almox/pedidos/sincronizar",
            payload,
            operation_id=self.order_operation_id,
        )
        self.assertEqual(repetido["id_pedido_mobile"], pedido_remoto)
        self.assertEqual(len(self._pedidos()), 1)
        self.assertEqual(self._saldo(), 0.0)

    def test_reutilizacao_do_id_local_com_outro_operation_id_e_recusada(self):
        self._criar_pedido()
        payload = {
            "device_id": self.device_id,
            "id_pedido_desktop": self.id_pedido_local,
            "id_item": self.id_item_remoto,
            "quantidade": 10,
            "solicitado_em": self.data,
            "solicitado_por": "Equipe do almoxarifado",
            "fornecedor": "Fornecedor sintético",
            "observacao": "Pedido alterado",
            "operation_id": "pedido-operacao-diferente",
        }
        with self.assertRaises(ErroAPI) as contexto:
            self.api.post(
                "admin/almox/pedidos/sincronizar",
                payload,
                operation_id=payload["operation_id"],
            )
        self.assertEqual(contexto.exception.status, 409)
        self.assertEqual(len(self._pedidos()), 1)

    def test_listar_pedido_filtrado_por_device_e_id_local(self):
        pedido_remoto, payload = self._criar_pedido()
        consulta = self.api.get(
            "admin/almox/pedidos",
            parametros={
                "device_id": self.device_id,
                "id_pedido_desktop": self.id_pedido_local,
            },
        )
        self.assertEqual(len(consulta["pedidos"]), 1)
        pedido = consulta["pedidos"][0]
        self.assertEqual(pedido["id"], pedido_remoto)
        self.assertEqual(pedido["pedido_operation_id"], payload["operation_id"])
        self.assertEqual(pedido["device_id"], self.device_id)
        self.assertEqual(pedido["id_pedido_desktop"], self.id_pedido_local)

    def test_recebimento_parcial_aplica_movimento_uma_vez_e_preserva_custo(self):
        pedido_remoto, _ = self._criar_pedido()
        payload = self._payload_recebimento(pedido_remoto, quantidade=6, custo_total=30)

        resposta = self.api.post(
            "admin/almox/pedidos/%d/receber/sincronizar" % pedido_remoto,
            payload,
            operation_id=self.receipt_operation_id,
        )

        self.assertEqual(resposta["id_pedido_mobile"], pedido_remoto)
        self.assertEqual(resposta["quantidade_recebida"], 6)
        self.assertEqual(resposta["custo_total_recebido"], 30)
        self.assertEqual(self._saldo(), 6)
        pedidos = self._pedidos()
        self.assertEqual(pedidos[0]["status"], "recebido")
        self.assertEqual(pedidos[0]["qtd"], 10)
        self.assertEqual(pedidos[0]["quantidade_recebida"], 6)
        self.assertEqual(pedidos[0]["custo_total_recebido"], 30)
        self.assertEqual(pedidos[0]["recebido_nome"], "Equipe do recebimento")
        self.assertIsNone(pedidos[0]["id_movimento"])
        self.assertEqual(
            pedidos[0]["id_almox_movimento_desktop"],
            resposta["id_movimento_mobile"],
        )
        self.assertEqual(pedidos[0]["id_movimento_desktop"], self.id_movimento_local)

        movimentos = self._movimentos()
        self.assertEqual(len(movimentos), 1)
        self.assertEqual(movimentos[0]["quantidade"], 6)
        self.assertEqual(movimentos[0]["valor_unitario"], 5)
        self.assertEqual(movimentos[0]["motivo"], "compra")

        preco = self.api.get("admin/almox/catalogo")["itens"]
        item = next(x for x in preco if int(x["id_item"]) == self.id_item_remoto)
        self.assertEqual(float(item["preco_unitario"]), 5)

        repetido = self.api.post(
            "admin/almox/pedidos/%d/receber/sincronizar" % pedido_remoto,
            payload,
            operation_id=self.receipt_operation_id,
        )
        self.assertEqual(repetido["id_movimento_mobile"], resposta["id_movimento_mobile"])
        self.assertEqual(self._saldo(), 6)
        self.assertEqual(len(self._movimentos()), 1)

        prazo = self.api.get("admin/almox/prazos")["prazos"]
        item_prazo = next(x for x in prazo if int(x["id_item"]) == self.id_item_remoto)
        self.assertEqual(item_prazo["pedidos_recebidos"], 1)
        self.assertEqual(item_prazo["prazo_medio_dias"], 0)
        self.assertEqual(item_prazo["menor_prazo_dias"], 0)
        self.assertEqual(item_prazo["maior_prazo_dias"], 0)

    def test_recebimento_com_resposta_perdida_reaproveita_identidade(self):
        pedido_remoto, _ = self._criar_pedido()
        payload = self._payload_recebimento(pedido_remoto, quantidade=4, custo_total=20)
        cliente_instavel = ClienteComRespostaRecebimentoPerdida(self.api)

        with self.assertRaises(ErroTransporte):
            cliente_instavel.post(
                "admin/almox/pedidos/%d/receber/sincronizar" % pedido_remoto,
                payload,
                operation_id=self.receipt_operation_id,
            )
        self.assertEqual(self._saldo(), 4)
        self.assertEqual(len(self._movimentos()), 1)
        self.assertEqual(self._pedidos()[0]["status"], "recebido")

        retomada = self.api.post(
            "admin/almox/pedidos/%d/receber/sincronizar" % pedido_remoto,
            payload,
            operation_id=self.receipt_operation_id,
        )
        self.assertEqual(retomada["id_movimento_mobile"], self._movimentos()[0]["id"])
        self.assertEqual(self._saldo(), 4)
        self.assertEqual(len(self._movimentos()), 1)

    def test_operation_id_do_corpo_precisa_bater_com_cabecalho(self):
        payload = {
            "device_id": self.device_id,
            "id_pedido_desktop": self.id_pedido_local,
            "id_item": self.id_item_remoto,
            "quantidade": 2,
            "solicitado_em": self.data,
            "operation_id": "body-operation",
        }
        with self.assertRaises(ErroAPI) as contexto:
            self.api.post(
                "admin/almox/pedidos/sincronizar",
                payload,
                operation_id="header-operation",
            )
        self.assertEqual(contexto.exception.status, 400)
        self.assertEqual(self._pedidos(), [])

    def test_recebimento_usa_operation_id_proprio_e_movimento_tem_identidade_separada(self):
        pedido_remoto, _ = self._criar_pedido()
        payload = self._payload_recebimento(pedido_remoto)

        self.assertNotEqual(
            payload["operation_id"],
            payload["movimento"]["operation_id"],
        )
        resposta = self.api.post(
            "admin/almox/pedidos/%d/receber/sincronizar" % pedido_remoto,
            payload,
            operation_id=self.receipt_operation_id,
        )
        self.assertEqual(resposta["quantidade_recebida"], 6)
        self.assertEqual(self._saldo(), 6)
        self.assertEqual(self._pedidos()[0]["status"], "recebido")

    def test_movimento_previamente_sincronizado_e_reutilizado_no_recebimento(self):
        pedido_remoto, _ = self._criar_pedido()
        payload = self._payload_recebimento(pedido_remoto)
        movimento = payload["movimento"]

        primeira = self.api.post(
            "admin/almox/movimentos/sincronizar",
            movimento,
            operation_id=self.movement_operation_id,
        )
        self.assertFalse(primeira["duplicado"])
        self.assertEqual(self._saldo(), 6)
        self.assertEqual(len(self._movimentos()), 1)

        recebimento = self.api.post(
            "admin/almox/pedidos/%d/receber/sincronizar" % pedido_remoto,
            payload,
            operation_id=self.receipt_operation_id,
        )
        self.assertEqual(recebimento["quantidade_recebida"], 6)
        self.assertEqual(self._saldo(), 6)
        self.assertEqual(len(self._movimentos()), 1)
        pedido = self._pedidos()[0]
        self.assertEqual(pedido["status"], "recebido")
        self.assertEqual(pedido["recebimento_operation_id"], self.receipt_operation_id)
        self.assertEqual(
            pedido["id_almox_movimento_desktop"],
            primeira["id_movimento_mobile"],
        )

    def test_nao_permite_receber_pedido_antes_da_solicitacao(self):
        pedido_remoto, _ = self._criar_pedido()
        payload = self._payload_recebimento(pedido_remoto)
        payload["data_recebimento"] = "2000-01-01"
        payload["movimento"]["data"] = "2000-01-01"
        with self.assertRaises(ErroAPI) as contexto:
            self.api.post(
                "admin/almox/pedidos/%d/receber/sincronizar" % pedido_remoto,
                payload,
                operation_id=self.receipt_operation_id,
            )
        self.assertEqual(contexto.exception.status, 400)
        self.assertEqual(self._saldo(), 0)
        self.assertEqual(self._pedidos()[0]["status"], "pendente")

    def test_perfil_copa_nao_pode_registrar_recebimento(self):
        pedido_remoto, _ = self._criar_pedido()
        setor = self.api.post(
            "admin/setores",
            {"nome": "Setor Copa Recebimento", "prefixo": "CR", "inicio": 1, "fim": 1},
        )
        self.api.post(
            "admin/usuarios",
            {
                "login": "copa_recebimento",
                "nome": "Copa",
                "perfil": "copa",
                "id_setor": setor["id"],
                "senha": "senha-copa-sintetica",
            },
        )
        copa = ClienteAPI(self.url, timeout=5, cliente="desktop")
        copa.login("copa_recebimento", "senha-copa-sintetica")
        payload = self._payload_recebimento(pedido_remoto)

        with self.assertRaises(ErroAPI) as contexto:
            copa.post(
                "admin/almox/pedidos/%d/receber/sincronizar" % pedido_remoto,
                payload,
                operation_id=self.receipt_operation_id,
            )
        self.assertEqual(contexto.exception.status, 403)
        self.assertEqual(self._saldo(), 0)
        self.assertEqual(self._pedidos()[0]["status"], "pendente")

    def test_perfil_copa_nao_pode_sincronizar_pedido(self):
        setor = self.api.post(
            "admin/setores",
            {"nome": "Setor Copa Pedido", "prefixo": "CP", "inicio": 1, "fim": 1},
        )
        self.api.post(
            "admin/usuarios",
            {
                "login": "copa_pedido",
                "nome": "Copa de teste",
                "perfil": "copa",
                "id_setor": setor["id"],
                "senha": "senha-copa-sintetica",
            },
        )
        copa = ClienteAPI(self.url, timeout=5, cliente="desktop")
        copa.login("copa_pedido", "senha-copa-sintetica")
        payload = {
            "device_id": self.device_id,
            "id_pedido_desktop": self.id_pedido_local,
            "id_item": self.id_item_remoto,
            "quantidade": 2,
            "solicitado_em": self.data,
            "operation_id": self.order_operation_id,
        }
        with self.assertRaises(ErroAPI) as contexto:
            copa.post(
                "admin/almox/pedidos/sincronizar",
                payload,
                operation_id=self.order_operation_id,
            )
        self.assertEqual(contexto.exception.status, 403)
        self.assertEqual(self._pedidos(), [])



class TestDesktopHttpAlmoxOrdersClient(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="nutrilab-http-orders-client-")
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.db = str(root / "clinica.db")
        self.mobile_db = str(root / "mobile.db")
        adb.inicializar(self.db)
        mapa_db.inicializar(self.db)
        arep.inicializar(self.db)
        self.id_item = adb.salvar_item(self.db, {
            "nome": "Arroz sintético para reposição",
            "unidade": "kg",
            "categoria": "Grãos e cereais",
            "valor_unitario": 5,
        })

        self.senha = sv.preparar_banco(self.mobile_db)
        self.server = sv.criar_servidor(self.mobile_db, 0, "127.0.0.1")
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._parar_servidor)

        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]
        self.api = ClienteAPI(self.url, timeout=5, cliente="desktop", versao_cliente="1.0.0")
        self.api.login("admin", self.senha)
        self.data = sv.hoje()
        self.id_pedido = arep.solicitar(
            self.db, self.id_item, 10,
            solicitado_por="Equipe sintética",
            fornecedor="Fornecedor de teste",
            observacao="Pedido criado em teste HTTP",
            quando=self.data,
        )

    def _parar_servidor(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def _id_item_remoto(self):
        with closing(adb.conectar(self.db)) as conexao:
            row = conexao.execute(
                "SELECT id_item_mobile FROM Almox_Mobile_Vinculos WHERE id_item_desktop=?",
                (self.id_item,),
            ).fetchone()
        return int(row["id_item_mobile"])

    def _saldo_remoto(self):
        resposta = self.api.get(
            "estoque", parametros={"estoque": "almox", "data": self.data}
        )
        item = next(
            (row for row in resposta["linhas"]
             if int(row["id_item"]) == self._id_item_remoto()),
            None,
        )
        return float(item["qtd"]) if item else 0.0

    def _pedido_remoto(self):
        device_id = mapa_db.obter_config(self.db, "almox_http_device_id")
        resposta = self.api.get(
            "admin/almox/pedidos",
            parametros={"device_id": device_id, "id_pedido_desktop": self.id_pedido},
        )
        pedidos = resposta["pedidos"]
        return pedidos[0] if pedidos else None

    def _contar_movimentos_remotos(self):
        resposta = self.api.get(
            "admin/almox/movimentos",
            parametros={"inicio": self.data, "fim": self.data},
        )
        return [
            item for item in resposta["movimentos"]
            if int(item["id_item"]) == self._id_item_remoto()
        ]

    def _registrar_recebimento_local(self):
        return arep.receber(
            self.db, self.id_pedido, recebido_por="Equipe de recebimento",
            quando=self.data, quantidade_recebida=6, valor_total_compra=30,
        )

    def test_pedido_pendente_eh_criado_sem_alterar_saldo(self):
        resultado = sincronizar_pedidos_almox_http(self.db, self.api)

        self.assertEqual(resultado["pedidos_criados"], 1)
        self.assertEqual(resultado["recebimentos_confirmados"], 0)
        self.assertEqual(self._saldo_remoto(), 0)
        remoto = self._pedido_remoto()
        self.assertEqual(remoto["status"], "pendente")
        self.assertEqual(remoto["qtd"], 10)
        self.assertEqual(remoto["fornecedor"], "Fornecedor de teste")
        self.assertEqual(remoto["solicitado_nome"], "Equipe sintética")
        estado = status_pedidos_almox_http(self.db)[self.id_pedido]
        self.assertEqual(estado["status"], "pedido_confirmado")
        self.assertEqual(estado["id_pedido_mobile"], remoto["id"])

        outra = sincronizar_pedidos_almox_http(self.db, self.api)
        self.assertEqual(outra["pedidos_criados"], 0)
        self.assertEqual(len(self.api.get("admin/almox/pedidos")["pedidos"]), 1)
        self.assertEqual(self._saldo_remoto(), 0)

    def test_recebimento_parcial_sincroniza_livro_e_pedido_sem_duplo_saldo(self):
        sincronizar_pedidos_almox_http(self.db, self.api)
        self._registrar_recebimento_local()

        resultado = sincronizar_pedidos_almox_http(self.db, self.api)

        self.assertEqual(resultado["recebimentos_confirmados"], 1)
        self.assertEqual(self._saldo_remoto(), 6)
        self.assertEqual(len(self._contar_movimentos_remotos()), 1)
        remoto = self._pedido_remoto()
        self.assertEqual(remoto["status"], "recebido")
        self.assertEqual(remoto["quantidade_recebida"], 6)
        self.assertEqual(remoto["custo_total_recebido"], 30)
        self.assertEqual(remoto["recebido_nome"], "Equipe de recebimento")
        estado = status_pedidos_almox_http(self.db)[self.id_pedido]
        self.assertEqual(estado["status"], "recebimento_confirmado")
        self.assertEqual(
            estado["id_movimento_mobile"],
            remoto["id_almox_movimento_desktop"],
        )
        self.assertTrue(estado["recebimento_operation_id"])
        self.assertEqual(
            estado["recebimento_operation_id"],
            remoto["recebimento_operation_id"],
        )

        repetido = sincronizar_pedidos_almox_http(self.db, self.api)
        self.assertEqual(repetido["recebimentos_confirmados"], 0)
        self.assertEqual(self._saldo_remoto(), 6)
        self.assertEqual(len(self._contar_movimentos_remotos()), 1)

    def test_resposta_perdida_reutiliza_id_e_nao_duplica_entrada(self):
        sincronizar_pedidos_almox_http(self.db, self.api)
        self._registrar_recebimento_local()

        instavel = ClienteComRespostaRecebimentoPerdida(self.api)
        primeira = sincronizar_pedidos_almox_http(self.db, instavel)
        self.assertEqual(primeira["recebimentos_confirmados"], 0)
        self.assertGreaterEqual(primeira["pendentes"], 1)
        self.assertEqual(self._saldo_remoto(), 6)
        self.assertEqual(len(self._contar_movimentos_remotos()), 1)
        self.assertEqual(self._pedido_remoto()["status"], "recebido")

        estado = status_pedidos_almox_http(self.db)[self.id_pedido]
        operation_id = estado["recebimento_operation_id"]
        chave = "%s:%d:%d" % (
            estado["device_id"], self.id_pedido, estado["id_movimento_desktop"]
        )
        fila = outbox.listar_pendentes(
            self.db, "desktop_almox_recebimento", chave
        )
        self.assertEqual(len(fila), 1)
        self.assertEqual(fila[0]["operation_id"], operation_id)

        retomada = sincronizar_pedidos_almox_http(self.db, self.api)
        self.assertEqual(retomada["recebimentos_confirmados"], 1)
        self.assertEqual(outbox.obter(self.db, operation_id)["status"], "confirmada")
        self.assertEqual(self._saldo_remoto(), 6)
        self.assertEqual(len(self._contar_movimentos_remotos()), 1)

    def test_movimento_ja_enviado_pela_aba_movimentacoes_e_reutilizado(self):
        self._registrar_recebimento_local()
        movimento = sincronizar_movimentos_almox_http(self.db, self.api)
        self.assertEqual(movimento["sincronizados"], 1)
        self.assertEqual(self._saldo_remoto(), 6)
        self.assertEqual(len(self._contar_movimentos_remotos()), 1)

        resultado = sincronizar_pedidos_almox_http(self.db, self.api)
        self.assertEqual(resultado["pedidos_criados"], 1)
        self.assertEqual(resultado["recebimentos_confirmados"], 1)
        self.assertEqual(self._saldo_remoto(), 6)
        self.assertEqual(len(self._contar_movimentos_remotos()), 1)
        self.assertEqual(self._pedido_remoto()["status"], "recebido")

    def test_sincronizacao_exige_perfil_admin(self):
        setor = self.api.post(
            "admin/setores",
            {"nome": "Setor teste copa pedidos", "prefixo": "TC", "inicio": 1, "fim": 1},
        )
        self.api.post(
            "admin/usuarios",
            {
                "login": "copa_pedidos_http",
                "nome": "Copa",
                "perfil": "copa",
                "id_setor": setor["id"],
                "senha": "senha-copa-sintetica",
            },
        )
        copa = ClienteAPI(self.url, timeout=5, cliente="desktop")
        copa.login("copa_pedidos_http", "senha-copa-sintetica")
        with self.assertRaises(Exception):
            sincronizar_pedidos_almox_http(self.db, copa)
        self.assertEqual(self.api.get("admin/almox/pedidos")["pedidos"], [])
        self.assertEqual(self._saldo_remoto(), 0)

if __name__ == "__main__":
    unittest.main(verbosity=2)
