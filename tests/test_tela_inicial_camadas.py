"""Regressões da composição vetorial e das camadas da tela inicial do NutriLab."""
from pathlib import Path
import unittest
import xml.etree.ElementTree as ET

from tela_abertura import TelaAbertura

RAIZ = Path(__file__).resolve().parent.parent
IDENTIDADE = RAIZ / "assets" / "branding" / "identidade"
COMPONENTES = IDENTIDADE / "componentes"


class TestTelaInicialEmCamadas(unittest.TestCase):
    def test_componentes_da_cena_sao_svg_independentes(self):
        obrigatorios = (
            "arco.svg", "assinatura.svg", "facisa_ufrn.svg",
            "folhas.svg", "frasco.svg", "maca.svg", "wordmark.svg",
            "topo_temas.svg", "boas_vindas.svg", "decoracao_inferior.svg",
            "haste_folhas.svg",
        )
        for nome in obrigatorios:
            caminho = COMPONENTES / nome
            self.assertTrue(caminho.is_file(), nome)
            raiz = ET.parse(caminho).getroot()
            self.assertTrue(raiz.tag.endswith("svg"), nome)

    def test_folhas_tem_ids_individuais_para_extracao_e_animacao(self):
        svg = (COMPONENTES / "folhas.svg").read_text(encoding="utf-8")
        for indice in range(1, 6):
            self.assertIn(f'id="folha-{indice}"', svg)
        gerador = (RAIZ / "tools" / "build" / "gerar_identidade_visual.py").read_text(encoding="utf-8")
        self.assertIn("renderizar_folhas_individuais", gerador)
        self.assertIn("folhas.json", gerador)
        self.assertIn("getbbox()", gerador)

    def test_wrapper_antigo_encaminha_para_implementacao_organizada(self):
        wrapper = (RAIZ / "tools" / "gerar_identidade_visual.py").read_text(encoding="utf-8")
        implementacao = (RAIZ / "tools" / "build" / "gerar_identidade_visual.py").read_text(encoding="utf-8")
        self.assertIn("runpy.run_path", wrapper)
        self.assertIn('run_name="__main__"', wrapper)
        self.assertIn('tools" / "build" / "gerar_identidade_visual.py', wrapper)
        self.assertIn("parents[2]", implementacao)
        self.assertIn("def main():", implementacao)

    def test_abertura_reproduz_gif_multiquadro_e_exibe_creditos_tipograficos(self):
        tela = (RAIZ / "tela_abertura.py").read_text(encoding="utf-8")
        imagem = RAIZ / "assets" / "images" / "tela_inicial" / "nutrilab_splash.jpg"
        self.assertTrue(imagem.is_file(), "A imagem estática permanece como fallback.")
        self.assertIn("def _compor_imagem_sem_ampliar", tela)
        self.assertIn("ImageTk.PhotoImage", tela)
        self.assertNotIn("Image.blend", tela)
        self.assertIn('"nutrilab_splash.jpg"', tela)
        self.assertIn("nutrilab_splash.gif", tela)
        self.assertIn("NUTRILAB_logo.gif", tela)
        self.assertIn("def _abrir_gif", tela)
        self.assertIn("animacao.seek(0)", tela)
        self.assertIn("self._agendar_proximo_quadro()", tela)
        self.assertIn("THIAGO DA SILVA SANTOS", tela)
        self.assertIn("NEIS BILA DE ALENCAR", tela)
        self.assertIn("TEXTO_DIREITOS", tela)
        self.assertIn("UFRN • FACISA", tela)
        self.assertIn("UNIVERSIDADE FEDERAL DO RIO GRANDE DO NORTE", tela)
        self.assertIn("FACULDADE DE CIÊNCIAS DA SAÚDE DO TRAIRI • FACISA", tela)
        self.assertIn('"2026"', tela)
        self.assertNotIn("facisa_ufrn.png", tela)
        self.assertIn("def _mostrar_creditos", tela)
        self.assertIn("def _concluir", tela)
        self.assertIn("def parar", tela)

    def test_entrada_na_visao_geral_acontece_automaticamente_apos_os_creditos(self):
        main = (RAIZ / "main.py").read_text(encoding="utf-8")
        tela = (RAIZ / "tela_abertura.py").read_text(encoding="utf-8")
        self.assertIn("from tela_abertura import TelaAbertura", main)
        self.assertNotIn("TelaBoasVindas", main)
        self.assertIn('lambda: self._entrar_na_area_inicial("inicio")', main)
        self.assertIn('"inicio": ("Visão geral", self.tela_inicio_painel)', main)
        self.assertEqual(TelaAbertura.DURACAO_IMAGEM_FALLBACK_MS, 2000)
        self.assertEqual(TelaAbertura.TEMPO_CREDITOS_MS, 2000)
        self.assertIn("self._timer_owner.after", tela)
        self.assertIn("self._gif.seek(proximo)", tela)
        self.assertIn("except (OSError, EOFError, ValueError)", tela)
        self.assertIn("self._mostrar_creditos", tela)

    def test_janela_inicia_em_modo_janela_com_tela_cheia_opcional(self):
        main = (RAIZ / "main.py").read_text(encoding="utf-8")
        inicio = main.index("class AppClinica")
        classe = main[inicio:]
        construtor = classe.split("    def __init__(self):", 1)[1].split(
            "    def ", 1
        )[0]
        self.assertIn('self.state("normal")', construtor)
        self.assertIn("self.resizable(True, True)", construtor)
        self.assertIn("self._aplicar_geometria_janela_proporcional()", construtor)
        self.assertNotIn('self.geometry("1280x800")', construtor)
        self.assertIn("def _obter_area_util_monitor(self):", classe)
        self.assertIn("def _aplicar_geometria_janela_proporcional(self):", classe)
        self.assertIn('self.state("zoomed")', classe)
        self.assertNotIn("SetWindowPos", classe)
        self.assertNotIn("escala = 0.94", classe)
        self.assertNotIn('self.after(250, self._ativar_tela_cheia)', construtor)
        self.assertIn('self.bind("<F11>", self._alternar_tela_cheia', construtor)
        self.assertIn('self.bind("<Escape>", self._sair_tela_cheia', construtor)
        self.assertIn('self.attributes("-fullscreen", True)', classe)
        self.assertIn('self.state("zoomed")', classe)  # fallback somente ao ativar F11
        self.assertIn("TelaAbertura", main)

    def test_spec_e_inicializador_incluem_as_camadas(self):
        spec = (RAIZ / "packaging" / "desktop" / "app_clinica.spec").read_text(encoding="utf-8")
        launcher = (RAIZ / "Gerar_e_Abrir_NutriLab.bat").read_text(encoding="utf-8")
        self.assertIn("assets', 'branding', 'identidade', 'renderizados", spec)
        self.assertIn("nutrilab_splash.jpg", spec)
        self.assertNotIn("welcome_nutrilab.png", spec)
        self.assertIn('test_svg_pipeline.py', launcher)
        self.assertLess(
            launcher.index('test_svg_pipeline.py'),
            launcher.index('call %PY_CMD% tools\\gerar_banco_modelo.py')
        )
        self.assertLess(
            launcher.index('test_svg_pipeline.py'),
            launcher.index('-m PyInstaller')
        )
        requisitos = (RAIZ / "requirements-build.txt").read_text(encoding="utf-8")
        self.assertIn("resvg_py==0.5.0", requisitos)
        self.assertNotIn("cairosvg", requisitos.lower())


if __name__ == "__main__":
    unittest.main()
