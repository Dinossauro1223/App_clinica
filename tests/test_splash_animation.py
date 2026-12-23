"""Regression tests for the NutriLab opening animation and credits."""

from pathlib import Path
import tempfile
import unittest

from PIL import Image

from tela_abertura import TelaAbertura


ROOT = Path(__file__).resolve().parents[1]


class TestSplashAnimationContract(unittest.TestCase):
    def test_opening_uses_a_real_multiframe_gif_loader(self):
        source = (ROOT / "tela_abertura.py").read_text(encoding="utf-8")
        self.assertIn("Image.open(caminho)", source)
        self.assertIn('getattr(animacao, "n_frames", 1)', source)
        self.assertIn("animacao.seek(indice)", source)
        self.assertIn("self._agendar_proximo_quadro()", source)
        self.assertIn("self._avancar_quadro", source)
        self.assertIn("self._cancelar_frame_timer()", source)

    def test_repository_brand_gif_is_a_real_multiframe_animation(self):
        caminho = ROOT / "NUTRILAB_broto_logo_loop_HD_2segundos.gif"
        self.assertTrue(caminho.is_file(), "O GIF oficial deve acompanhar o projeto.")
        with Image.open(caminho) as animacao:
            self.assertEqual(animacao.format, "GIF")
            self.assertGreater(animacao.n_frames, 1)
            self.assertEqual(animacao.size, (1280, 720))

    def test_loader_reads_all_frames_and_frame_durations(self):
        with tempfile.TemporaryDirectory() as pasta:
            caminho = Path(pasta) / "animacao.gif"
            quadros = [
                Image.new("RGB", (8, 8), "red"),
                Image.new("RGB", (8, 8), "blue"),
                Image.new("RGB", (8, 8), "green"),
            ]
            quadros[0].save(
                caminho,
                save_all=True,
                append_images=quadros[1:],
                duration=[70, 120, 200],
                loop=0,
            )
            carregados = TelaAbertura._carregar_quadros([caminho])
            self.assertEqual(len(carregados), 3)
            self.assertEqual([duracao for _imagem, duracao in carregados], [70, 120, 200])

    def test_single_frame_or_non_gif_is_not_mistaken_for_animation(self):
        with tempfile.TemporaryDirectory() as pasta:
            caminho = Path(pasta) / "imagem.gif"
            Image.new("RGB", (8, 8), "white").save(caminho, format="PNG")
            self.assertEqual(TelaAbertura._carregar_quadros([caminho]), [])

    def test_credits_have_full_names_author_rights_institution_and_year(self):
        source = (ROOT / "tela_abertura.py").read_text(encoding="utf-8")
        self.assertIn("THIAGO DA SILVA SANTOS", source)
        self.assertIn("NEIS BILA DE ALENCAR", source)
        self.assertIn(
            "© Direitos autorais reservados aos desenvolvedores.",
            source
        )
        self.assertIn("UFRN - FACISA", source)
        self.assertIn('"2026"', source)
        self.assertNotIn("facisa_ufrn.png", source)
        self.assertNotIn('text="Thiago"', source)
        self.assertNotIn('text="neis"', source)

    def test_credits_use_a_minimal_professional_hierarchy_and_spacing(self):
        source = (ROOT / "tela_abertura.py").read_text(encoding="utf-8")
        self.assertIn('text="IDEALIZAÇÃO E DESENVOLVIMENTO"', source)
        self.assertIn('(\"THIAGO DA SILVA SANTOS\", 0.390, tamanho_nome_principal)', source)
        self.assertIn('(\"NEIS BILA DE ALENCAR\", 0.480, tamanho_nome_secundario)', source)
        self.assertIn("tamanho_nome_principal", source)
        self.assertIn("tamanho_nome_secundario", source)
        self.assertIn("tamanho_nome_principal * 0.76", source)
        self.assertIn('self._altura * 0.625', source)
        self.assertIn('self._altura * 0.745', source)
        self.assertIn('self._altura * 0.815', source)
        self.assertIn("def _desenhar_linha_creditos", source)
        self.assertIn('font=("Segoe UI Semibold"', source)
        self.assertIn("spacing1=3", source)
    def test_names_reuse_the_previous_nutrilab_green_gradient(self):
        source = (ROOT / "tela_abertura.py").read_text(encoding="utf-8")
        theme = (ROOT / "tema.py").read_text(encoding="utf-8")
        self.assertIn('VERDE_MARCA_INICIO = ("#064D3C", "#064D3C")', theme)
        self.assertIn('VERDE_MARCA_FIM = ("#35A765", "#35A765")', theme)
        self.assertIn("tema.cor_atual(tema.VERDE_MARCA_INICIO)", source)
        self.assertIn("tema.cor_atual(tema.VERDE_MARCA_FIM)", source)
        self.assertIn("def _criar_texto_gradiente", source)

    def test_transitions_remain_nonblocking_and_cancel_callbacks(self):
        source = (ROOT / "tela_abertura.py").read_text(encoding="utf-8")
        for token in (
            "self.frame.after",
            "self.frame.after_cancel",
            "def _animar_alpha",
            "def parar(self):",
            "self._cancelar_timer()",
            "self._cancelar_frame_timer()",
        ):
            self.assertIn(token, source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
