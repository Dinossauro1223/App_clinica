# -*- coding: utf-8 -*-
"""Testes HTTP da Gestão Alimentar: pedidos, recebimentos e relatórios."""
import tempfile
import threading
import unittest
from pathlib import Path

import mapa_db
from mobile import servidor as sv
from mobile import desktop_http_outbox as outbox
from mobile.api_client import ClienteAPI, ErroTransporte
from mobile.desktop_http_gestao import (
    ErroGestaoAlimentarHTTP,
    criar_pedido_almox_http,
    listar_pedidos_almox_http,
    listar_prazos_almox_http,
    receber_pedido_almox_http,
    relatorio_refeicoes_servidas_http,
    retomar_pedidos_almox_http,
)


class ClienteComRespostaPerdida:
    """Processa POST no servidor e simula perda da resposta de transporte."""

    def __init__(self, cliente, rota):
        self.cliente = cliente
        self.rota = rota
        self.perdeu = False
        self.operation_id = None

    def __getattr__(self, nome):
        return getattr(self.cliente, nome)

    def post(self, rota, dados=None, operation_id=None):
        resposta = self.cliente.post(
            rota, dados, operation_id=operation_id
        )
        if rota == self.rota and not self.perdeu:
            self.perdeu = True
            self.operation_id = operation_id
            raise ErroTransporte("resposta perdida após processamento no servidor")
        return resposta


class TestDesktopGestaoAlimentarHTTP(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="nutrilab-ga-http-")
        self.addCleanup(self.tmp.cleanup)
        raiz = Path(self.tmp.name)
        self.desktop_db = str(raiz / "clinica.db")
        self.mobile_db = str(raiz / "mobile.db")
        mapa_db.inicializar(self.desktop_db)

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

        item = self.api.post(
            "admin/itens",
            {
                "nome": "Insumo de teste GA",
                "unidade": "kg",
                "preco_unitario": 4.5,
                "categoria": "Grãos e cereais",
                "embalagem_qtd": 5,
                "embalagem_un": "kg",
                "ativo": True,
            },
        )
        self.id_item = int(item["id"])

    def _parar_servidor(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def _saldo_almox(self):
        resposta = self.api.get(
            "estoque", parametros={"estoque": "almox", "data": sv.hoje()}
        )
        linha = next(
            (
                item for item in resposta["linhas"]
                if int(item["id_item"]) == self.id_item
            ),
            None,
        )
        return float(linha["qtd"]) if linha else 0.0

    def test_pedido_http_cria_e_aparece_na_lista_de_pendentes(self):
        pedido = criar_pedido_almox_http(
            self.desktop_db,
            self.api,
            self.id_item,
            "12",
            "Fornecedor Teste",
            "Entrega sintética",
        )
        self.assertEqual(pedido["status"], "pendente")
        pedidos = listar_pedidos_almox_http(self.api, apenas_pendentes=True)
        registro = next(
            item for item in pedidos if int(item["id"]) == pedido["id"]
        )
        self.assertEqual(registro["id_item"], self.id_item)
        self.assertEqual(registro["item"], "Insumo de teste GA")
        self.assertEqual(float(registro["qtd"]), 12)
        self.assertEqual(registro["fornecedor"], "Fornecedor Teste")
        self.assertEqual(outbox.resumo(self.desktop_db)["pendente"], 0)

    def test_resposta_perdida_ao_criar_pedido_reutiliza_id_sem_duplicar(self):
        cliente_instavel = ClienteComRespostaPerdida(
            self.api, "admin/almox/pedidos"
        )
        with self.assertRaises(ErroGestaoAlimentarHTTP):
            criar_pedido_almox_http(
                self.desktop_db,
                cliente_instavel,
                self.id_item,
                7,
                "Fornecedor",
                "Teste de retomada",
            )
        self.assertTrue(cliente_instavel.perdeu)
        self.assertTrue(cliente_instavel.operation_id)
        self.assertEqual(outbox.resumo(self.desktop_db)["pendente"], 1)

        retomadas = retomar_pedidos_almox_http(
            self.desktop_db, self.api
        )
        self.assertEqual(len(retomadas), 1)
        pedidos = [
            item for item in listar_pedidos_almox_http(self.api)
            if item.get("observacao") == "Teste de retomada"
        ]
        self.assertEqual(len(pedidos), 1)
        self.assertEqual(outbox.resumo(self.desktop_db)["pendente"], 0)

        with mapa_db.conectar(self.desktop_db) as conexao:
            operacoes = conexao.execute(
                """SELECT operation_id,status FROM Mobile_HTTP_Operacoes
                   WHERE tipo='desktop_ga_almox'"""
            ).fetchall()
        self.assertEqual(len(operacoes), 1)
        self.assertEqual(
            operacoes[0]["operation_id"], cliente_instavel.operation_id
        )
        self.assertEqual(operacoes[0]["status"], "confirmada")

    def test_resposta_perdida_no_recebimento_nao_duplica_entrada_de_estoque(self):
        pedido = criar_pedido_almox_http(
            self.desktop_db, self.api, self.id_item, 9
        )
        cliente_instavel = ClienteComRespostaPerdida(
            self.api,
            "admin/almox/pedidos/%d/receber" % pedido["id"],
        )
        with self.assertRaises(ErroGestaoAlimentarHTTP):
            receber_pedido_almox_http(
                self.desktop_db, cliente_instavel, pedido["id"]
            )
        self.assertTrue(cliente_instavel.perdeu)
        self.assertEqual(outbox.resumo(self.desktop_db)["pendente"], 1)
        self.assertEqual(self._saldo_almox(), 9)

        retomadas = retomar_pedidos_almox_http(
            self.desktop_db, self.api
        )
        self.assertEqual(len(retomadas), 1)
        self.assertEqual(outbox.resumo(self.desktop_db)["pendente"], 0)
        self.assertEqual(self._saldo_almox(), 9)

        # Um novo clique para um pedido já recebido não gera uma segunda entrada.
        resultado = receber_pedido_almox_http(
            self.desktop_db, self.api, pedido["id"]
        )
        self.assertEqual(resultado["status"], "ja_recebido")
        self.assertEqual(self._saldo_almox(), 9)
        pedido_atual = next(
            item for item in listar_pedidos_almox_http(self.api)
            if int(item["id"]) == pedido["id"]
        )
        self.assertEqual(pedido_atual["status"], "recebido")

    def test_prazos_e_relatorio_servidos_consultam_api(self):
        pedido = criar_pedido_almox_http(
            self.desktop_db, self.api, self.id_item, 3
        )
        prazos = listar_prazos_almox_http(self.api)
        prazo = next(
            item for item in prazos
            if int(item["id_item"]) == self.id_item
        )
        self.assertEqual(prazo["pendentes"], 1)
        self.assertEqual(prazo["pedidos_recebidos"], 0)

        relatorio = relatorio_refeicoes_servidas_http(
            self.api, sv.hoje(), sv.hoje()
        )
        self.assertEqual(relatorio["inicio"], sv.hoje())
        self.assertEqual(relatorio["fim"], sv.hoje())
        self.assertIsInstance(relatorio["servicos"], list)
        self.assertIsInstance(relatorio["custos"], dict)

        self.assertEqual(pedido["status"], "pendente")


if __name__ == "__main__":
    unittest.main(verbosity=2)
