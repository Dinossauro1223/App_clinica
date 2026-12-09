import unittest
from pathlib import Path

from ui_text import calcular_altura_dinamica


class TestAlturaDinamicaTexto(unittest.TestCase):
    def test_preserva_altura_inicial_quando_texto_cabe(self):
        self.assertEqual(calcular_altura_dinamica(1, 70, 18), 70)

    def test_expande_conforme_linhas_visuais(self):
        self.assertEqual(calcular_altura_dinamica(5, 70, 18), 108)

    def test_nao_reduz_abaixo_do_tamanho_inicial(self):
        self.assertEqual(calcular_altura_dinamica(0, 90, 20), 90)

    def test_valores_invalidos_nao_provocam_altura_zero(self):
        self.assertGreaterEqual(calcular_altura_dinamica(None, 50, None), 50)


class TestIntegracaoTextoMultilinha(unittest.TestCase):
    def test_desktop_instala_autocrescimento_antes_de_criar_telas(self):
        raiz = Path(__file__).resolve().parents[1]
        main = (raiz / "main.py").read_text(encoding="utf-8")
        self.assertIn("from ui_text import instalar_textbox_autocrescimento", main)
        self.assertIn("instalar_textbox_autocrescimento()", main)

    def test_mobile_usa_campos_multilinha_e_redimensiona_dinamicamente(self):
        raiz = Path(__file__).resolve().parents[1]
        html = (raiz / "mobile" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn('class="ps auto-grow" rows=1', html)
        self.assertIn('class="pn auto-grow" rows=1', html)
        self.assertIn("function ajustarAlturaTextarea", html)
        self.assertIn("new MutationObserver", html)


if __name__ == "__main__":
    unittest.main(verbosity=2)
