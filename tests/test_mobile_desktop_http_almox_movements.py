# -*- coding: utf-8 -*-
"""Testes HTTP do livro de movimentos do Almoxarifado com bancos sintéticos."""
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path

import almox_db as adb
import mapa_db
from mobile import servidor as sv
from mobile import desktop_http_outbox as outbox
from mobile.api_client import ClienteAPI, ErroTransporte
from mobile.desktop_http_almox_movements import (
    sincronizar_movimentos_almox_http,
)


class ClienteComRespostaMovimentoPerdida:
    """Deixa o servidor aplicar o movimento e simula a perda da resposta."""

    def __init__(self, cliente):
        self.cliente = cliente
        self.perdeu = False
        self.operation_id = None

    def __getattr__(self, nome):
        return getattr(self.cliente, nome)

    def post(self, rota, dados=None, operation_id=None):
        resposta = self.cliente.post(rota, dados, operation_id=operation_id)
        if rota == "admin/almox/movimentos/sincronizar" and not self.perdeu:
            self.perdeu = True
            self.operation_id = operation_id
            raise ErroTransporte("resposta perdida após aplicar movimento")
        return resposta


class TestDesktopHttpAlmoxMovements(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="nutrilab-http-almox-movements-")
        self.addCleanup(self.tmp.cleanup)
        raiz = Path(self.tmp.name)
        self.desktop_db = str(raiz / "clinica.db")
        self.mobile_db = str(raiz / "mobile.db")

        adb.inicializar(self.desktop_db)
        mapa_db.inicializar(self.desktop_db)
        self.id_item_local = adb.salvar_item(
            self.desktop_db,
            {
                "nome": "Item sintético de estoque",
                "unidade": "kg",
                "categoria": "Grãos e cereais",
                "valor_unitario": 5.0,
                "estoque_minimo": 0,
                "tipo_item": "insumo",
            },
        )

        self.senha_admin = sv.preparar_banco(self.mobile_db)
        self.server = sv.criar_servidor(self.mobile_db, 0, "127.0.0.1")
        self.thread = threading.Thread(
            target=self.server.serve_forever, daemon=True
        )
        self.thread.start()
        self.addCleanup(self._parar_servidor)
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]

        self.api = ClienteAPI(
            self.url, timeout=5, cliente="desktop", versao_cliente="1.0.0"
        )
        self.api.login("admin", self.senha_admin)
        self.data = sv.hoje()

    def _parar_servidor(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def _id_item_remoto(self):
        from mobile.desktop_http_almox import sincronizar_catalogo_almox_http

        sincronizar_catalogo_almox_http(self.desktop_db, self.api)
        with closing(adb.conectar(self.desktop_db)) as conexao:
            row = conexao.execute(
                """SELECT id_item_mobile FROM Almox_Mobile_Vinculos
                   WHERE id_item_desktop=?""",
                (self.id_item_local,),
            ).fetchone()
        self.assertIsNotNone(row)
        return int(row["id_item_mobile"])

    def _saldo_remoto(self):
        resposta = self.api.get(
            "estoque", parametros={"estoque": "almox", "data": self.data}
        )
        linha = next(
            (x for x in resposta["linhas"]
             if int(x["id_item"]) == self._id_item_remoto_sem_sync()),
            None,
        )
        return float(linha["qtd"]) if linha else 0.0

    def _id_item_remoto_sem_sync(self):
        with closing(adb.conectar(self.desktop_db)) as conexao:
            row = conexao.execute(
                "SELECT id_item_mobile FROM Almox_Mobile_Vinculos WHERE id_item_desktop=?",
                (self.id_item_local,),
            ).fetchone()
        return int(row["id_item_mobile"])

    def _movimentos_remotos(self):
        resposta = self.api.get(
            "admin/almox/movimentos",
            parametros={"inicio": self.data, "fim": self.data},
        )
        return resposta["movimentos"]

    def test_sincroniza_entrada_consumo_perda_e_ajustes_preservando_saldo(self):
        adb.registrar_movimento(
            self.desktop_db, self.data, self.id_item_local,
            "entrada", 20, 6.0, observacao="Nota sintética", usuario="Equipe A",
        )
        adb.registrar_movimento(
            self.desktop_db, self.data, self.id_item_local,
            "consumo", 4, refeicao="almoco",
            observacao="Consumo do almoço", usuario="Equipe A",
        )
        adb.registrar_movimento(
            self.desktop_db, self.data, self.id_item_local,
            "perda", 1, observacao="Avaria sintética", usuario="Equipe B",
        )
        adb.registrar_movimento(
            self.desktop_db, self.data, self.id_item_local,
            "ajuste_entrada", 2, 6.0,
            observacao="Contagem complementar", usuario="Equipe A",
        )
        adb.registrar_movimento(
            self.desktop_db, self.data, self.id_item_local,
            "ajuste_saida", 1, 6.0,
            observacao="Correção de contagem", usuario="Equipe A",
        )

        resultado = sincronizar_movimentos_almox_http(self.desktop_db, self.api)

        self.assertEqual(resultado["sincronizados"], 5)
        self.assertEqual(resultado["pendentes"], 0)
        self.assertEqual(resultado["conflitos"], [])
        self.assertEqual(resultado["erros"], [])
        self.assertEqual(outbox.resumo(self.desktop_db)["pendente"], 0)
        self.assertEqual(len(self._movimentos_remotos()), 5)

        saldo = self.api.get(
            "estoque", parametros={"estoque": "almox", "data": self.data}
        )
        linha = next(
            x for x in saldo["linhas"]
            if int(x["id_item"]) == self._id_item_remoto_sem_sync()
        )
        self.assertAlmostEqual(float(linha["qtd"]), 16.0)

        remoto = sorted(
            self._movimentos_remotos(),
            key=lambda x: int(x["id_movimento_desktop"]),
        )
        self.assertEqual(
            [x["motivo"] for x in remoto],
            ["compra", "consumo", "perda", "ajuste", "ajuste"],
        )
        consumo = next(x for x in remoto if x["motivo"] == "consumo")
        self.assertEqual(consumo["refeicao"], "almoco")
        self.assertEqual(consumo["responsavel"], "Equipe A")
        self.assertTrue(all(x["aplicado_em"] == self.data for x in remoto))

        with closing(adb.conectar(self.desktop_db)) as conexao:
            sincronizados = conexao.execute(
                """SELECT COUNT(*) n FROM Almox_HTTP_Movimentos
                   WHERE status='confirmada'"""
            ).fetchone()["n"]
        self.assertEqual(sincronizados, 5)

    def test_compras_offline_nao_sao_ponderadas_duas_vezes_no_preco_medio(self):
        # Estabelece o saldo/base inicial central e local.
        adb.registrar_movimento(
            self.desktop_db, self.data, self.id_item_local,
            "entrada", 100, 5.0, observacao="Saldo inicial conciliado",
        )
        primeira = sincronizar_movimentos_almox_http(
            self.desktop_db, self.api
        )
        self.assertEqual(primeira["sincronizados"], 1)

        # A compra offline altera o preço médio local antes do POST.
        adb.registrar_movimento(
            self.desktop_db, self.data, self.id_item_local,
            "entrada", 20, 6.0, observacao="Compra recebida offline",
        )
        with closing(adb.conectar(self.desktop_db)) as conexao:
            preco_local = float(conexao.execute(
                "SELECT valor_unitario FROM Almox_Itens WHERE id_item=?",
                (self.id_item_local,),
            ).fetchone()["valor_unitario"])
        self.assertAlmostEqual(preco_local, (100 * 5.0 + 20 * 6.0) / 120)

        segunda = sincronizar_movimentos_almox_http(
            self.desktop_db, self.api
        )
        self.assertEqual(segunda["sincronizados"], 1)
        id_remoto = self._id_item_remoto_sem_sync()
        remoto = self.api.get("admin/almox/catalogo")["itens"]
        item_remoto = next(
            item for item in remoto if int(item["id_item"]) == id_remoto
        )
        self.assertAlmostEqual(
            float(item_remoto["preco_unitario"]), preco_local, places=6
        )

    def test_resposta_perdida_reusa_operation_id_sem_aplicar_delta_duas_vezes(self):
        adb.registrar_movimento(
            self.desktop_db, self.data, self.id_item_local,
            "entrada", 7, 4.0, observacao="Compra sintética",
        )
        cliente_instavel = ClienteComRespostaMovimentoPerdida(self.api)

        primeira = sincronizar_movimentos_almox_http(
            self.desktop_db, cliente_instavel
        )
        self.assertEqual(primeira["sincronizados"], 0)
        self.assertEqual(primeira["pendentes"], 1)
        self.assertTrue(cliente_instavel.perdeu)
        self.assertTrue(cliente_instavel.operation_id)
        self.assertEqual(outbox.resumo(self.desktop_db)["pendente"], 1)
        self.assertEqual(len(self._movimentos_remotos()), 1)

        segunda = sincronizar_movimentos_almox_http(self.desktop_db, self.api)
        self.assertEqual(segunda["sincronizados"], 1)
        self.assertEqual(segunda["pendentes"], 0)
        self.assertEqual(outbox.resumo(self.desktop_db)["pendente"], 0)
        self.assertEqual(len(self._movimentos_remotos()), 1)

        saldo = self.api.get(
            "estoque", parametros={"estoque": "almox", "data": self.data}
        )
        linha = next(
            x for x in saldo["linhas"]
            if int(x["id_item"]) == self._id_item_remoto_sem_sync()
        )
        self.assertAlmostEqual(float(linha["qtd"]), 7.0)

        with closing(adb.conectar(self.desktop_db)) as conexao:
            rows = conexao.execute(
                """SELECT operation_id,status FROM Mobile_HTTP_Operacoes
                   WHERE tipo='desktop_almox_movimento'"""
            ).fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["operation_id"], cliente_instavel.operation_id)
        self.assertEqual(rows[0]["status"], "confirmada")

    def test_id_local_nao_aceita_segundo_conteudo_com_novo_operation_id(self):
        id_local = adb.registrar_movimento(
            self.desktop_db, self.data, self.id_item_local,
            "entrada", 3, 2.0, observacao="Compra original",
        )
        sincronizar_movimentos_almox_http(self.desktop_db, self.api)

        with closing(adb.conectar(self.desktop_db)) as conexao:
            local = conexao.execute(
                "SELECT * FROM Almox_Movimentos WHERE id_movimento=?",
                (id_local,),
            ).fetchone()
            vinculo = conexao.execute(
                "SELECT id_item_mobile FROM Almox_Mobile_Vinculos WHERE id_item_desktop=?",
                (self.id_item_local,),
            ).fetchone()
        device_id = mapa_db.obter_config(
            self.desktop_db, "almox_http_device_id"
        )
        operation_id = "almox-conteudo-alterado"
        payload = {
            "device_id": device_id,
            "id_movimento_desktop": id_local,
            "id_item": int(vinculo["id_item_mobile"]),
            "data": local["data"],
            "hora": local["hora"],
            "operacao": local["operacao"],
            "motivo": local["motivo"],
            "quantidade": local["quantidade"],
            "valor_unitario": local["valor_unitario"],
            "refeicao": local["refeicao"],
            "observacao": "Tentativa de alterar movimento já sincronizado",
            "responsavel": local["usuario"],
            "id_estorno_de_desktop": local["id_estorno_de"],
            "saldo_antes": 0,
            "operation_id": operation_id,
        }

        from mobile.api_client import ErroAPI
        with self.assertRaises(ErroAPI) as contexto:
            self.api.post(
                "admin/almox/movimentos/sincronizar",
                payload,
                operation_id=operation_id,
            )
        self.assertEqual(contexto.exception.status, 409)
        self.assertEqual(len(self._movimentos_remotos()), 1)
        saldo = self.api.get(
            "estoque", parametros={"estoque": "almox", "data": self.data}
        )
        linha = next(
            x for x in saldo["linhas"]
            if int(x["id_item"]) == int(vinculo["id_item_mobile"])
        )
        self.assertAlmostEqual(float(linha["qtd"]), 3.0)

    def test_conflito_de_saldo_nao_sobrescreve_estoque_remoto(self):
        id_remoto = self._id_item_remoto()
        self.api.post(
            "estoque",
            {
                "estoque": "almox",
                "data": self.data,
                "linhas": [{"id_item": id_remoto, "qtd": 9}],
            },
        )
        adb.registrar_movimento(
            self.desktop_db, self.data, self.id_item_local,
            "entrada", 5, 3.0, observacao="Entrada offline",
        )

        resultado = sincronizar_movimentos_almox_http(self.desktop_db, self.api)

        self.assertEqual(resultado["sincronizados"], 0)
        self.assertEqual(resultado["pendentes"], 1)
        self.assertEqual(len(resultado["conflitos"]), 1)
        self.assertEqual(self._movimentos_remotos(), [])
        saldo = self.api.get(
            "estoque", parametros={"estoque": "almox", "data": self.data}
        )
        linha = next(x for x in saldo["linhas"] if int(x["id_item"]) == id_remoto)
        self.assertAlmostEqual(float(linha["qtd"]), 9.0)
        self.assertEqual(outbox.resumo(self.desktop_db)["pendente"], 1)

    def test_servidor_bloqueia_movimento_antigo_apos_eventos_de_outro_dispositivo(self):
        id_remoto = self._id_item_remoto()
        device_a = "a" * 32
        device_b = "b" * 32

        primeiro = {
            "device_id": device_a,
            "id_movimento_desktop": 1,
            "id_item": id_remoto,
            "data": self.data,
            "hora": "12:00:00",
            "operacao": "entrada",
            "motivo": "compra",
            "quantidade": 2,
            "valor_unitario": 6,
            "saldo_antes": 0,
            "operation_id": "almox-a-1",
        }
        self.api.post(
            "admin/almox/movimentos/sincronizar",
            primeiro,
            operation_id=primeiro["operation_id"],
        )
        segundo = {
            **primeiro,
            "id_movimento_desktop": 2,
            "hora": "13:00:00",
            "operacao": "saida",
            "motivo": "perda",
            "quantidade": 2,
            "saldo_antes": 2,
            "responsavel": "Equipe B",
            "operation_id": "almox-a-2",
        }
        self.api.post(
            "admin/almox/movimentos/sincronizar",
            segundo,
            operation_id=segundo["operation_id"],
        )

        retroativo = {
            **primeiro,
            "device_id": device_b,
            "id_movimento_desktop": 1,
            "hora": "10:00:00",
            "quantidade": 1,
            "valor_unitario": 5,
            "saldo_antes": 0,
            "operation_id": "almox-b-1",
        }
        from mobile.api_client import ErroAPI
        with self.assertRaises(ErroAPI) as contexto:
            self.api.post(
                "admin/almox/movimentos/sincronizar",
                retroativo,
                operation_id=retroativo["operation_id"],
            )
        self.assertEqual(contexto.exception.status, 409)
        movimentos = self._movimentos_remotos()
        self.assertEqual(len(movimentos), 2)
        saldo = self.api.get(
            "estoque", parametros={"estoque": "almox", "data": self.data}
        )
        linha = next(
            item for item in saldo["linhas"]
            if int(item["id_item"]) == id_remoto
        )
        self.assertAlmostEqual(float(linha["qtd"]), 0.0)

    def test_movimento_retroativo_apos_evento_confirmado_fica_em_conflito(self):
        from datetime import date, timedelta

        adb.registrar_movimento(
            self.desktop_db, self.data, self.id_item_local,
            "entrada", 8, 2.5, observacao="Evento mais recente",
        )
        primeira = sincronizar_movimentos_almox_http(self.desktop_db, self.api)
        self.assertEqual(primeira["sincronizados"], 1)

        data_retroativa = (
            date.fromisoformat(self.data) - timedelta(days=1)
        ).isoformat()
        id_retroativo = adb.registrar_movimento(
            self.desktop_db, data_retroativa, self.id_item_local,
            "entrada", 3, 2.0, observacao="Lançamento retroativo",
        )

        resultado = sincronizar_movimentos_almox_http(self.desktop_db, self.api)

        self.assertEqual(resultado["sincronizados"], 0)
        self.assertEqual(resultado["pendentes"], 1)
        self.assertEqual(len(resultado["conflitos"]), 1)
        self.assertIn("retroativo", resultado["conflitos"][0]["erro"].lower())
        with closing(adb.conectar(self.desktop_db)) as conexao:
            status = conexao.execute(
                """SELECT status,codigo_erro FROM Almox_HTTP_Movimentos
                   WHERE id_movimento_desktop=?""",
                (id_retroativo,),
            ).fetchone()
        self.assertIsNotNone(status)
        self.assertEqual(status["status"], "conflito")
        self.assertEqual(status["codigo_erro"], "movimento_retroativo")

        remoto = self.api.get(
            "admin/almox/movimentos",
            parametros={"inicio": data_retroativa, "fim": self.data},
        )["movimentos"]
        self.assertEqual(len(remoto), 1)
        self.assertEqual(remoto[0]["data"], self.data)

        saldo = self.api.get(
            "estoque", parametros={"estoque": "almox", "data": self.data}
        )
        linha = next(
            x for x in saldo["linhas"]
            if int(x["id_item"]) == self._id_item_remoto_sem_sync()
        )
        self.assertAlmostEqual(float(linha["qtd"]), 8.0)

    def test_estorno_so_e_sincronizado_depois_do_movimento_original(self):
        original = adb.registrar_movimento(
            self.desktop_db, self.data, self.id_item_local,
            "entrada", 8, 2.5, observacao="Entrada a estornar",
        )
        adb.estornar_movimento(
            self.desktop_db, original, data=self.data,
            justificativa="Lançamento em duplicidade"
        )

        resultado = sincronizar_movimentos_almox_http(self.desktop_db, self.api)

        self.assertEqual(resultado["sincronizados"], 2)
        self.assertEqual(resultado["conflitos"], [])
        self.assertEqual(len(self._movimentos_remotos()), 2)
        saldo = self.api.get(
            "estoque", parametros={"estoque": "almox", "data": self.data}
        )
        linha = next(
            x for x in saldo["linhas"]
            if int(x["id_item"]) == self._id_item_remoto_sem_sync()
        )
        self.assertAlmostEqual(float(linha["qtd"]), 0.0)
        estorno = next(x for x in self._movimentos_remotos() if x["motivo"] == "estorno")
        self.assertEqual(int(estorno["id_estorno_de_desktop"]), original)

    def test_movimento_legado_sem_responsavel_preserva_valor_nulo(self):
        adb.registrar_movimento(
            self.desktop_db, self.data, self.id_item_local,
            "entrada", 10, 5.0, usuario=None,
        )
        adb.registrar_movimento(
            self.desktop_db, self.data, self.id_item_local,
            "consumo", 2, refeicao="almoco", usuario=None,
        )

        resultado = sincronizar_movimentos_almox_http(self.desktop_db, self.api)

        self.assertEqual(resultado["sincronizados"], 2)
        self.assertEqual(resultado["pendentes"], 0)
        remoto = self._movimentos_remotos()
        consumo = next(item for item in remoto if item["motivo"] == "consumo")
        self.assertIsNone(consumo["responsavel"])

    def test_operation_id_do_corpo_precisa_corresponder_ao_cabecalho(self):
        id_item_remoto = self._id_item_remoto()
        payload = {
            "device_id": "a" * 32,
            "id_movimento_desktop": 88001,
            "id_item": id_item_remoto,
            "data": self.data,
            "hora": "10:00:00",
            "operacao": "entrada",
            "motivo": "compra",
            "quantidade": 1,
            "valor_unitario": 1,
            "saldo_antes": 0,
            "operation_id": "op-corpo",
        }
        from mobile.api_client import ErroAPI
        with self.assertRaises(ErroAPI) as contexto:
            self.api.post(
                "admin/almox/movimentos/sincronizar",
                payload,
                operation_id="op-cabecalho",
            )
        self.assertEqual(contexto.exception.status, 400)
        self.assertEqual(self._movimentos_remotos(), [])

    def test_arredondamento_monetario_preserva_round_half_up_do_livro_local(self):
        adb.registrar_movimento(
            self.desktop_db, self.data, self.id_item_local,
            "entrada", 1, 1.005, observacao="Preço de teste",
        )
        with closing(adb.conectar(self.desktop_db)) as conexao:
            local = conexao.execute(
                "SELECT valor_total FROM Almox_Movimentos ORDER BY id_movimento DESC LIMIT 1"
            ).fetchone()
        self.assertAlmostEqual(float(local["valor_total"]), 1.01)

        resultado = sincronizar_movimentos_almox_http(self.desktop_db, self.api)
        self.assertEqual(resultado["sincronizados"], 1)
        remoto = self._movimentos_remotos()
        self.assertAlmostEqual(float(remoto[0]["valor_total"]), 1.01)

    def test_endpoint_admin_recusa_perfil_copa(self):
        from mobile.api_client import ErroAPI

        setor = self.api.post(
            "admin/setores",
            {"nome": "Setor Copa Movimentos", "prefixo": "M", "inicio": 1, "fim": 1},
        )
        self.api.post(
            "admin/usuarios",
            {
                "login": "copa_movimento",
                "nome": "Copa de teste",
                "perfil": "copa",
                "id_setor": setor["id"],
                "senha": "senha-copa-sintetica",
            },
        )
        copa = ClienteAPI(self.url, timeout=5, cliente="desktop")
        copa.login("copa_movimento", "senha-copa-sintetica")
        with self.assertRaises(ErroAPI) as contexto:
            copa.post(
                "admin/almox/movimentos/sincronizar",
                {
                    "device_id": "a" * 32,
                    "id_movimento_desktop": 1,
                    "id_item": 1,
                    "data": self.data,
                    "hora": "10:00:00",
                    "operacao": "entrada",
                    "motivo": "compra",
                    "quantidade": 1,
                    "valor_unitario": 1,
                    "saldo_antes": 0,
                    "operation_id": "op-copa-1",
                },
                operation_id="op-copa-1",
            )
        self.assertEqual(contexto.exception.status, 403)


if __name__ == "__main__":
    unittest.main(verbosity=2)
