"""Regressions tests for the welcome-screen leaf animation contract."""
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class TestSplashAnimationContract(unittest.TestCase):
    def test_large_leaves_are_anchored_and_only_sway(self):
        source = (ROOT / "tela_boas_vindas.py").read_text(encoding="utf-8")
        self.assertIn('"base_x": 870 + px_svg * .86', source)
        self.assertIn('"base_y": 88 + py_svg * .86', source)
        self.assertIn('center=folha["pivo"]', source)
        self.assertIn('math.sin(folha["fase"]) * folha["amplitude"]', source)
        self.assertNotIn('folha["x"] +=', source)
        self.assertNotIn('folha["x"] = -', source)
        self.assertIn("def _reposicionar_cena", source)
        redim = source.split("def _redimensionar", 1)[1].split("def _reposicionar_cena", 1)[0]
        self.assertIn("if not self._cena_criada:", redim)
        self.assertIn("self._desenhar_cena()", redim)
        self.assertIn("else:", redim)
        self.assertIn("self._reposicionar_cena()", redim)

    def test_small_leaflets_have_random_motion_and_fade_before_apple(self):
        source = (ROOT / "tela_boas_vindas.py").read_text(encoding="utf-8")
        for token in ("random.uniform(-1.15, 1.15)", "random.randint(35, 75)",
                      "def _animar_flores", "flores_maca",
                      "progresso - .35", 'p["x"] >= 850', "folha_marca"):
            self.assertIn(token, source)
        stem = (ROOT / "assets" / "identidade" / "componentes" / "haste_folhas.svg").read_text(encoding="utf-8")
        for attachment in ("M200 225", "M200 238", "M200 285"):
            self.assertIn(attachment, stem)


if __name__ == "__main__":
    unittest.main(verbosity=2)
