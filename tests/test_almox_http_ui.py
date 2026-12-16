# -*- coding: utf-8 -*-
"""Contrato da integração HTTP entre a interface do Almoxarifado e o servidor."""
import ast
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "almox_ui.py"


class TestAlmoxUIHttp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = UI.read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.source)

    def _trecho(self, inicio, fim):
        a = self.source.index(inicio)
        b = self.source.index(fim, a)
        return self.source[a:b]

    def test_saldos_consultam_tres_estoques_por_http_quando_sessao_ativa(self):
        trecho = self._trecho(
            "    def _estoques_mobile(self):",
            "    def _tbca_ui(self):",
        )
        self.assertIn("self._sessao_api_mobile()", trecho)
        self.assertIn('for estoque in ("almox", "cozinha", "copa")', trecho)
        self.assertIn('api.get(\\n                        "estoque"', trecho)
        self.assertIn("ui_workers.executar_em_segundo_plano(", trecho)
        self.assertIn("im.ler_mobile(mobile_db", trecho)
        self.assertIn("if api:", trecho)

    def test_catalogo_e_classificacao_priorizam_servico_http_sem_fallback_em_falha(self):
        trecho = self._trecho(
            "    def _sincronizar_catalogo_mobile(self):",
            "    def _alternar_item(self):",
        )
        self.assertIn("sincronizar_catalogo_almox_http(self.db, api)", trecho)
        self.assertIn("importar_classificacao_almox_http(self.db, api)", trecho)
        self.assertIn("if api:", trecho)
        self.assertIn("im.sincronizar_catalogo_almox_desktop", trecho)
        self.assertIn("im.importar_classificacao_almox_mobile", trecho)
        self.assertGreaterEqual(trecho.count("ui_workers.executar_em_segundo_plano("), 2)

    def test_fluxos_tbca_usam_http_quando_conectados_e_sao_assincronos(self):
        vinculo = self._trecho(
            "    def _tbca_vincular_produto(self):",
            "    def _tbca_garantir_fichas_demo(self):",
        )
        demo = self._trecho(
            "    def _tbca_garantir_fichas_demo(self):",
            "    def _tbca_atualizar_produtos(self):",
        )
        botao = self._trecho(
            "    def _tbca_criar_fichas_demo(self):",
            "    def _tbca_limpar_busca(self):",
        )
        self.assertIn("self._sessao_api_mobile()", vinculo)
        self.assertIn("sincronizar_catalogo_almox_http", vinculo)
        self.assertIn("ui_workers.executar_em_segundo_plano(", vinculo)
        self.assertIn("self._sessao_api_mobile()", demo)
        self.assertIn("sincronizar_catalogo_almox_http", demo)
        self.assertIn("if api:", botao)
        self.assertIn("ui_workers.executar_em_segundo_plano(", botao)

    def test_sessao_http_e_obtida_do_aplicativo_sem_salvar_credenciais(self):
        self.assertIn('getattr(self.app, "_sessao_api_mobile", None)', self.source)
        self.assertIn("return sessao.cliente", self.source)
        self.assertIn("getattr(sessao, \"conectada\", False)", self.source)
        self.assertNotIn("sessao_http.salvar", self.source)

    def test_interface_almox_permanece_sintaticamente_valida(self):
        ast.parse(self.source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
