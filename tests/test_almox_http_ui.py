# -*- coding: utf-8 -*-
"""Contrato estático da integração HTTP da interface de Almoxarifado."""
import ast
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "almox_ui.py"


class TestAlmoxHttpUI(unittest.TestCase):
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
        self.assertIn("from mobile.desktop_http_almox import", self.source)

    def test_saldos_consultam_api_para_os_tres_estoques_em_worker(self):
        metodo = self.trecho(
            "    def _estoques_mobile(self):",
            "    def _tbca_ui(self):",
        )
        self.assertIn("api = self._sessao_api_mobile()", metodo)
        self.assertIn('for estoque in ("almox", "cozinha", "copa")', metodo)
        self.assertIn("api.get(", metodo)
        self.assertIn('"estoque"', metodo)
        self.assertIn("ui_workers.executar_em_segundo_plano(", metodo)
        self.assertIn("im.ler_mobile(mobile_db", metodo)
        self.assertIn("if api:", metodo)

    def test_catalogo_e_classificacao_priorizam_servico_http_com_sessao(self):
        metodo = self.trecho(
            "    def _sincronizar_catalogo_mobile(self):",
            "    def _alternar_item(self):",
        )
        self.assertIn("sincronizar_catalogo_almox_http(self.db, api)", metodo)
        self.assertIn("importar_classificacao_almox_http(self.db, api)", metodo)
        self.assertIn("if api:", metodo)
        self.assertIn("im.sincronizar_catalogo_almox_desktop", metodo)
        self.assertIn("im.importar_classificacao_almox_mobile", metodo)
        self.assertGreaterEqual(
            metodo.count("ui_workers.executar_em_segundo_plano("), 2
        )

    def test_vinculo_tbca_e_fichas_demo_usam_http_e_worker(self):
        vinculo = self.trecho(
            "    def _tbca_vincular_produto(self):",
            "    def _tbca_garantir_fichas_demo(self):",
        )
        demo = self.trecho(
            "    def _tbca_garantir_fichas_demo(self):",
            "    def _tbca_criar_fichas_demo(self):",
        )
        botao = self.trecho(
            "    def _tbca_criar_fichas_demo(self):",
            "    def _tbca_criar_cardapio_demo(self):",
        )
        self.assertIn("self._sessao_api_mobile()", vinculo)
        self.assertIn("sincronizar_catalogo_almox_http", vinculo)
        self.assertIn("ui_workers.executar_em_segundo_plano(", vinculo)
        self.assertIn("self._sessao_api_mobile()", demo)
        self.assertIn("sincronizar_catalogo_almox_http", demo)
        self.assertIn("if api:", botao)
        self.assertIn("ui_workers.executar_em_segundo_plano(", botao)

    def test_sem_sessao_http_fluxos_locais_sao_preservados(self):
        self.assertIn("im.sincronizar_catalogo_almox_desktop", self.source)
        self.assertIn("im.importar_classificacao_almox_mobile", self.source)
        self.assertIn("im.ler_mobile(mobile_db", self.source)
        self.assertIn("if api:", self.source)

    def test_livro_de_movimentos_exige_sessao_http_e_executa_em_worker(self):
        self.assertIn("Sincronizar movimentos com servidor", self.source)
        metodo = self.trecho(
            "    def _sincronizar_movimentos_http(self):",
            "    def _exportar_retiradas_pdf(self):",
        )
        self.assertIn("api = self._sessao_api_mobile()", metodo)
        self.assertIn("if not api:", metodo)
        self.assertIn("sincronizar_movimentos_almox_http(self.db, api)", metodo)
        self.assertIn("ui_workers.executar_em_segundo_plano(", metodo)
        self.assertIn("ao_sucesso=sucesso", metodo)
        self.assertNotIn("adb.registrar_movimento(", metodo)
        self.assertNotIn("sincronizar_movimentos_almox_http(self.db, None)", metodo)

    def test_interface_almox_permanece_sintaticamente_valida(self):
        ast.parse(self.source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
