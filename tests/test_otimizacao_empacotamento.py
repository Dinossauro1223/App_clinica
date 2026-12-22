# -*- coding: utf-8 -*-
"""Contratos para manter a distribuição desktop enxuta sem retirar formatos usados."""
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class TestOtimizacaoEmpacotamento(unittest.TestCase):
    def test_spec_importa_renderizadores_leves_e_exclui_matplotlib(self):
        spec = (ROOT / "packaging" / "desktop" / "app_clinica.spec").read_text(encoding="utf-8")
        self.assertIn("'graficos_png'", spec)
        self.assertIn("'curvas_oms_canvas'", spec)
        self.assertIn("'matplotlib'", spec.split("excludes=[", 1)[1])
        self.assertIn("'numpy'", spec.split("excludes=[", 1)[1])
        self.assertNotIn("'matplotlib.backends.backend_agg'", spec)
        self.assertNotIn("'matplotlib.backends.backend_tkagg'", spec)

    def test_requisitos_de_execucao_nao_instalam_matplotlib_ou_numpy(self):
        requisitos = (ROOT / "requirements.txt").read_text(encoding="utf-8").lower()
        lock = (ROOT / "requirements.lock.txt").read_text(encoding="utf-8").lower()
        dependencias = [
            linha.split("#", 1)[0].strip()
            for linha in requisitos.splitlines()
            if linha.strip() and not linha.lstrip().startswith("#")
        ]
        self.assertFalse(any(linha.startswith(("matplotlib", "numpy")) for linha in dependencias))
        self.assertNotIn("matplotlib==", lock)
        self.assertNotIn("numpy==", lock)

    def test_decoder_avif_excluido_e_webp_preservado_no_contrato_de_build(self):
        spec = (ROOT / "packaging" / "desktop" / "app_clinica.spec").read_text(encoding="utf-8")
        workflow = (ROOT / ".github" / "workflows" / "build-windows.yml").read_text(encoding="utf-8")
        self.assertIn("'PIL.AvifImagePlugin'", spec)
        self.assertIn("'PIL._avif'", spec)
        self.assertIn('"_webp*.pyd"', workflow)
        self.assertIn("WEBP obrigatório", workflow)


if __name__ == "__main__":
    unittest.main(verbosity=2)
