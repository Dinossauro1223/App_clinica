# -*- coding: utf-8 -*-
"""Contrato da primeira migração HTTP da tela Gestão Alimentar."""
import ast
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "gestao_alimentar_ui.py"


class TestGestaoAlimentarHttpUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = UI.read_text(encoding="utf-8")
        ast.parse(cls.source)

    def trecho(self, inicio, fim):
        a = self.source.index(inicio)
        b = self.source.index(fim, a)
        return self.source[a:b]

    def test_sessao_admin_reutiliza_cliente_http_do_aplicativo(self):
        self.assertIn('getattr(self.app, "_sessao_api_mobile", None)', self.source)
        self.assertIn('getattr(sessao, "conectada", False)', self.source)
        self.assertIn("return sessao.cliente", self.source)

    def test_sincronizacao_de_catalogo_prioriza_servico_http(self):
        trecho = self.trecho(
            "    def sincronizar(self, silencioso=False):",
            "    def _widgets_disponiveis(self):",
        )
        self.assertIn("self._sessao_api_mobile()", trecho)
        self.assertIn("sincronizar_catalogo_almox_http(self.db, api)", trecho)
        self.assertIn("im.ler_produtos_almox(mobile_db)", trecho)
        self.assertIn("if api:", trecho)
        self.assertIn("ui_workers.executar_em_segundo_plano(", trecho)

    def test_pedidos_e_recebimentos_usam_outbox_http_quando_conectados(self):
        novo = self.trecho(
            "    def _novo_pedido_almox(self, id_item, parent=None):",
            "    def _abrir_pedidos_almox(self):",
        )
        pedidos = self.trecho(
            "    def _abrir_pedidos_almox(self):",
            "    def _abrir_prazos_almox(self):",
        )
        self.assertIn("criar_pedido_almox_http(", novo)
        self.assertIn("receber_pedido_almox_http(", pedidos)
        self.assertIn("listar_pedidos_almox_http(", pedidos)
        self.assertIn("retomar_pedidos_almox_http(", pedidos)
        self.assertIn("ui_workers.executar_em_segundo_plano(", novo)
        self.assertIn("ui_workers.executar_em_segundo_plano(", pedidos)
        self.assertIn("im.criar_pedido_almox(", novo)
        self.assertIn("im.receber_pedido_almox(", pedidos)

    def test_prazos_e_relatorio_de_refeicoes_consultam_api(self):
        prazos = self.trecho(
            "    def _abrir_prazos_almox(self):",
            "    @perf_monitor.medir_funcao()\n    def carregar_produtos",
        )
        relatorio = self.trecho(
            "    def _carregar_refeicoes_servidas(self):",
            "    def _cancelar_autorizacao_refeicao(self):",
        )
        self.assertIn("listar_prazos_almox_http(api)", prazos)
        self.assertIn("relatorio_refeicoes_servidas_http(api, inicio, fim)", relatorio)
        self.assertIn("listar_autorizacoes_acompanhante_http(api)", relatorio)
        self.assertIn("ui_workers.executar_em_segundo_plano(", prazos)
        self.assertIn("ui_workers.executar_em_segundo_plano(", relatorio)
        self.assertIn("rdb.listar_refeicoes_servidas", relatorio)

    def test_encerrar_e_cancelar_autorizacao_usam_post_http(self):
        cancelar = self.trecho(
            "    def _cancelar_autorizacao_refeicao(self):",
            "    def _encerrar_autorizacao_refeicao(self):",
        )
        encerrar = self.trecho(
            "    def _encerrar_autorizacao_refeicao(self):",
            "\ndef _extrair_id_tbca",
        )
        self.assertIn("encerrar_autorizacao_acompanhante_http(", cancelar)
        self.assertIn("encerrar_autorizacao_acompanhante_http(", encerrar)
        self.assertIn("rdb.encerrar_autorizacao_acompanhante", cancelar)
        self.assertIn("rdb.encerrar_autorizacao_acompanhante", encerrar)

    def test_gestao_alimentar_permanece_sintaticamente_valida(self):
        ast.parse(self.source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
