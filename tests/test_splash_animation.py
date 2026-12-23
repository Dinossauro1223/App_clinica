"""Tests for the automatic NutriLab opening and its smooth transitions."""
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class TestSplashAnimationContract(unittest.TestCase):
    def test_opening_fades_image_and_credits_without_blocking_tk(self):
        source = (ROOT / "tela_abertura.py").read_text(encoding="utf-8")
        for token in (
            "DURACAO_FADE_IMAGEM = 820",
            "DURACAO_FADE_CREDITOS = 620",
            "TEMPO_IMAGEM_MS",
            "TEMPO_CREDITOS_MS",
            "def _animar_alpha",
            "def _agendar",
            "self.frame.after",
            "self.frame.after_cancel",
            "self._suavizar",
            "Image.blend",
            "ImageOps.fit",
        ):
            self.assertIn(token, source)

    def test_credits_keep_the_requested_line_order_and_small_institutional_mark(self):
        source = (ROOT / "tela_abertura.py").read_text(encoding="utf-8")
        thiago = source.index('text="Thiago"')
        neis = source.index('text="neis"')
        rights = source.index('text="Todos os direitos reservados."')
        logo = source.index("largura_logo =", rights)
        self.assertLess(thiago, neis)
        self.assertLess(neis, rights)
        self.assertLess(rights, logo)
        self.assertIn("largura_logo = min(270", source)
        self.assertIn("anchor=\"center\"", source)

    def test_closing_or_transition_cancels_pending_callbacks(self):
        source = (ROOT / "tela_abertura.py").read_text(encoding="utf-8")
        self.assertIn("def parar(self):", source)
        self.assertIn("self._ativo = False", source)
        self.assertIn("self._cancelar_timer()", source)
        self.assertIn("if not self._ativo or self._concluido:", source)
        self.assertIn("self._concluido = True", source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
