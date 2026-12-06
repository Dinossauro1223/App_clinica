"""Testes de integração dos componentes de interface reutilizáveis."""
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class TestAdocaoTemaCompartilhado(unittest.TestCase):
    def test_modulos_operacionais_usam_cabecalho_ou_cartao_compartilhado(self):
        verificacoes = {
            "ambulatorial_ui.py": ("tema.fonte(19, \"bold\")", "tema.VERDE_ESC"),
            "pep_evolucao_ui.py": ("tema.cartao(pai", "tema.fonte(22, \"bold\")"),
            "mapa_ui.py": ("tema.BORDA", "corner_radius=14"),
            "configuracoes_ui.py": ("tema.cabecalho_pagina(", "tema.cartao(conteudo)"),
            "condutas_alta_ui.py": ("tema.fonte(17, \"bold\")", "corner_radius=14"),
        }
        for arquivo, trechos in verificacoes.items():
            fonte = (ROOT / arquivo).read_text(encoding="utf-8")
            for trecho in trechos:
                self.assertIn(trecho, fonte, f"{arquivo}: {trecho}")

    def test_mobile_web_usa_navegacao_e_container_responsivos(self):
        fonte = (ROOT / "mobile" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn("class=\"app-nav\"", fonte)
        self.assertIn("class=\"app-main\"", fonte)
        self.assertIn("Sistema visual NutriLab", fonte)
        self.assertIn("prefers-reduced-motion", fonte)
        self.assertIn("const GUIA_PERFIL=", fonte)
        self.assertIn("function guiaPerfilHtml(", fonte)
        for perfil in ("admin:", "nutricionista:", "copa:", "estoque_cozinha:", "estoque_almox:"):
            self.assertIn(perfil, fonte)
        self.assertIn("id=guia-perfil", fonte)


if __name__ == "__main__":
    unittest.main()
