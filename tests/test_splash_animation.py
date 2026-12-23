"""Regression tests for the fast NutriLab opening and credits."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from PIL import Image

from tela_abertura import TelaAbertura


ROOT = Path(__file__).resolve().parents[1]


class TestSplashAnimationContract(unittest.TestCase):
    def test_opening_uses_lazy_multiframe_gif_loading(self):
        source = (ROOT / "tela_abertura.py").read_text(encoding="utf-8")
        self.assertIn("Image.open(caminho)", source)
        self.assertIn("animacao.seek(1)", source)
        self.assertIn("animacao.seek(0)", source)
        self.assertIn("self._agendar_proximo_quadro()", source)
        self.assertIn("self._avancar_quadro", source)
        self.assertIn("self._cancelar_frame_timer()", source)
        self.assertNotIn("for indice in range(quantidade)", source)

    def test_repository_brand_gif_is_a_real_multiframe_animation(self):
        caminho = ROOT / "NUTRILAB_broto_logo_loop_HD_2segundos.gif"
        self.assertTrue(caminho.is_file(), "O GIF oficial deve acompanhar o projeto.")
        with Image.open(caminho) as animacao:
            self.assertEqual(animacao.format, "GIF")
            self.assertGreater(animacao.n_frames, 1)
            self.assertEqual(animacao.size, (1280, 720))

    def test_loader_opens_only_the_first_frame_and_keeps_the_gif_available(self):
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
            carregado = TelaAbertura._abrir_gif([caminho])
            self.assertIsNotNone(carregado)
            animacao, primeiro, duracao = carregado
            try:
                self.assertEqual(animacao.n_frames, 3)
                self.assertEqual(duracao, 70)
                self.assertEqual(primeiro.size, (8, 8))
                self.assertEqual(primeiro.getpixel((0, 0))[:3], (255, 0, 0))
                self.assertEqual(animacao.tell(), 0)
            finally:
                animacao.close()

    def test_last_gif_frame_finishes_before_credits_are_shown(self):
        tela = object.__new__(TelaAbertura)
        tela._frame_timer = "frame-pendente"
        tela._ativo = True
        tela._fase = "imagem"
        tela._gif = Mock()
        tela._gif.seek.side_effect = EOFError
        tela._indice_quadro = 11
        tela._mostrar_creditos = Mock()

        tela._avancar_quadro()

        tela._mostrar_creditos.assert_called_once_with()
        self.assertIsNone(tela._frame_timer)
        tela._gif.seek.assert_called_once_with(12)

    def test_single_frame_or_non_gif_is_not_mistaken_for_animation(self):
        with tempfile.TemporaryDirectory() as pasta:
            caminho = Path(pasta) / "imagem.gif"
            Image.new("RGB", (8, 8), "white").save(caminho, format="PNG")
            self.assertIsNone(TelaAbertura._abrir_gif([caminho]))

    def test_large_monitor_does_not_upscale_the_original_art(self):
        imagem = Image.new("RGB", (1280, 720), "red")
        quadro = TelaAbertura._compor_imagem_sem_ampliar(
            imagem, 1920, 1080, "#FFFFFF"
        )
        self.assertEqual(quadro.size, (1920, 1080))
        self.assertEqual(quadro.getpixel((10, 10)), (255, 255, 255))
        self.assertEqual(quadro.getpixel((320, 180)), (255, 0, 0))
        self.assertEqual(quadro.getpixel((1599, 899)), (255, 0, 0))
        self.assertEqual(quadro.getpixel((1910, 1070)), (255, 255, 255))

    def test_gif_background_is_sampled_from_the_official_asset(self):
        caminho = ROOT / "NUTRILAB_broto_logo_loop_HD_2segundos.gif"
        with Image.open(caminho) as animacao:
            animacao.seek(0)
            quadro = animacao.convert("RGB")
            amostras = {
                "top_left": quadro.getpixel((0, 0)),
                "top_center": quadro.getpixel((quadro.width // 2, 0)),
                "top_right": quadro.getpixel((quadro.width - 1, 0)),
                "middle_left": quadro.getpixel((0, quadro.height // 2)),
                "middle_right": quadro.getpixel((quadro.width - 1, quadro.height // 2)),
                "bottom_left": quadro.getpixel((0, quadro.height - 1)),
                "bottom_center": quadro.getpixel((quadro.width // 2, quadro.height - 1)),
                "bottom_right": quadro.getpixel((quadro.width - 1, quadro.height - 1)),
            }
            fundo_indice = animacao.info.get("background")
            paleta = animacao.getpalette()
            cor_paleta = (
                tuple(paleta[fundo_indice * 3:fundo_indice * 3 + 3])
                if fundo_indice is not None and paleta else None
            )
            print(
                "NUTRILAB_GIF_EYEDROPPER",
                {"samples": amostras, "background_palette": cor_paleta,
                 "frame_count": animacao.n_frames},
                flush=True,
            )
        self.assertEqual(TelaAbertura.COR_FUNDO_ABERTURA, "#F9FCF8")
        caminho = ROOT / "NUTRILAB_broto_logo_loop_HD_2segundos.gif"
        with Image.open(caminho) as animacao:
            animacao.seek(0)
            amostra = animacao.convert("RGB").getpixel((0, 0))
        self.assertEqual(amostra, (249, 252, 248))
        imagem = Image.new("RGB", (1280, 720), "red")
        quadro = TelaAbertura._compor_imagem_sem_ampliar(
            imagem, 1920, 1080, TelaAbertura.COR_FUNDO_ABERTURA
        )
        self.assertEqual(quadro.getpixel((10, 10)), (249, 252, 248))
        self.assertEqual(quadro.getpixel((320, 180)), (255, 0, 0))
        self.assertEqual(quadro.getpixel((1910, 1070)), (249, 252, 248))

    def test_opening_waits_for_the_last_gif_frame_then_shows_two_second_credits(self):
        self.assertEqual(TelaAbertura.DURACAO_IMAGEM_FALLBACK_MS, 2000)
        self.assertEqual(TelaAbertura.TEMPO_CREDITOS_MS, 2000)
        source = (ROOT / "tela_abertura.py").read_text(encoding="utf-8")
        self.assertIn("self._timer_owner.after_idle(self._iniciar)", source)
        self.assertIn("proximo = self._indice_quadro + 1", source)
        self.assertIn("self._gif.seek(proximo)", source)
        self.assertIn("except (OSError, EOFError, ValueError)", source)
        self.assertNotIn("_quantidade_quadros", source)
        self.assertIn("self._mostrar_creditos()", source)
        self.assertNotIn("self.DURACAO_GIF_MS, self._mostrar_creditos", source)
        self.assertIn("self.TEMPO_CREDITOS_MS, self._concluir", source)
        self.assertNotIn("DURACAO_FADE", source)
        self.assertNotIn("_animar_alpha", source)
        self.assertNotIn("Image.blend", source)

    def test_credits_have_full_names_author_rights_institution_and_year(self):
        source = (ROOT / "tela_abertura.py").read_text(encoding="utf-8")
        self.assertIn("THIAGO DA SILVA SANTOS", source)
        self.assertIn("NEIS BILA DE ALENCAR", source)
        self.assertIn(
            "© Todos os direitos reservados aos desenvolvedores.",
            source
        )
        self.assertIn("UFRN • FACISA", source)
        self.assertIn("UNIVERSIDADE FEDERAL DO RIO GRANDE DO NORTE", source)
        self.assertIn("FACULDADE DE CIÊNCIAS DA SAÚDE DO TRAIRI • FACISA", source)
        self.assertIn('"2026"', source)
        self.assertNotIn("facisa_ufrn.png", source)

    def test_credits_keep_the_requested_name_hierarchy(self):
        source = (ROOT / "tela_abertura.py").read_text(encoding="utf-8")
        self.assertIn('text="IDEALIZAÇÃO E DESENVOLVIMENTO"', source)
        self.assertIn('("THIAGO DA SILVA SANTOS", 0.390, tamanho_nome_principal)', source)
        self.assertIn('("NEIS BILA DE ALENCAR", 0.480, tamanho_nome_secundario)', source)
        self.assertIn("tamanho_nome_principal * 0.76", source)
        self.assertIn("self._altura * 0.625", source)
        self.assertIn("self._altura * 0.715", source)
        self.assertIn("self._altura * 0.765", source)
        self.assertIn("self._altura * 0.805", source)
        self.assertIn("self._altura * 0.87", source)
        self.assertIn("def _desenhar_linha_creditos", source)
        self.assertIn('font=("Segoe UI Semibold"', source)

    def test_names_retain_the_nutrilab_green_gradient(self):
        source = (ROOT / "tela_abertura.py").read_text(encoding="utf-8")
        theme = (ROOT / "tema.py").read_text(encoding="utf-8")
        self.assertIn('VERDE_MARCA_INICIO = ("#064D3C", "#064D3C")', theme)
        self.assertIn('VERDE_MARCA_FIM = ("#35A765", "#35A765")', theme)
        self.assertIn("tema.cor_atual(tema.VERDE_MARCA_INICIO)", source)
        self.assertIn("tema.cor_atual(tema.VERDE_MARCA_FIM)", source)
        self.assertIn("def _criar_texto_gradiente", source)

    def test_canvas_credit_render_uses_supported_text_options(self):
        source = (ROOT / "tela_abertura.py").read_text(encoding="utf-8")
        self.assertNotIn("spacing1=", source)
        self.assertNotIn("spacing3=", source)
        self.assertIn("TEXTO_DIREITOS = \"© Todos os direitos reservados aos desenvolvedores.\"", source)
        self.assertIn("TEXTO_INSTITUICAO", source)
        self.assertIn("TEXTO_UNIDADE", source)

    def test_credit_timer_is_scheduled_before_rendering_and_survives_frame_destruction(self):
        source = (ROOT / "tela_abertura.py").read_text(encoding="utf-8")
        self.assertIn("self._timer_owner = master.winfo_toplevel()", source)
        self.assertIn("self._timer_owner.after_idle(self._iniciar)", source)
        trecho = source.split("def _mostrar_creditos(self):", 1)[1].split(
            "def _renderizar_creditos_fallback", 1
        )[0]
        self.assertLess(
            trecho.index("self._timer_owner.after("),
            trecho.index("self._renderizar()"),
        )
        self.assertIn("self._timer_owner.after_cancel(self._timer)", source)

    def test_callbacks_are_cancelled_when_the_splash_is_destroyed(self):
        source = (ROOT / "tela_abertura.py").read_text(encoding="utf-8")
        for token in (
            "self._timer_owner.after",
            "self._timer_owner.after_cancel",
            "def parar(self):",
            "self._cancelar_timer()",
            "self._cancelar_frame_timer()",
            "self._fechar_gif()",
        ):
            self.assertIn(token, source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
