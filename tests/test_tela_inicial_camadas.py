"""Regressões da composição vetorial e das camadas da tela inicial do NutriLab."""
from pathlib import Path
import unittest
import xml.etree.ElementTree as ET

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

    def test_tela_inicial_usa_canvas_e_png_rgba_individuais(self):
        tela = (RAIZ / "tela_boas_vindas.py").read_text(encoding="utf-8")
        self.assertIn("ImageTk.PhotoImage", tela)
        self.assertIn('create_image(', tela)
        self.assertIn('tags=("folha-animada",)', tela)
        self.assertIn("def _desenhar_opcoes", tela)
        self.assertIn("tag_bind(", tela)
        self.assertNotIn("CTkButton(", tela)
        self.assertNotIn("CTkFrame(self.frame", tela)
        self.assertIn("identidade_camadas", tela)

    def test_layout_responsivo_e_creditos_com_autores_em_ordem(self):
        tela = (RAIZ / "tela_boas_vindas.py").read_text(encoding="utf-8")
        self.assertIn("LARGURA_BASE = 1600", tela)
        self.assertIn("ALTURA_BASE = 900", tela)
        self.assertIn("© Thiago da Silva Santos & Neis Bila de Alencar, 2026.", tela)
        self.assertNotIn("© 2026 Neis Bila de Alencar. Todos os direitos reservados.", tela)
        main = (RAIZ / "main.py").read_text(encoding="utf-8")
        self.assertIn("rodape=\"© Thiago da Silva Santos & Neis Bila de Alencar, 2026. Todos os direitos reservados.\"", main)
        self.assertIn("def _realcar_opcao", tela)
        self.assertIn("Acessar área", tela)
        self.assertNotIn("flores_maca", tela)
        self.assertNotIn('"dna",', tela)
        self.assertIn("def _reposicionar_cena", tela)
        redim = tela.split("def _redimensionar", 1)[1].split("def _reposicionar_cena", 1)[0]
        self.assertIn("if not self._cena_criada:", redim)
        self.assertIn("self._desenhar_cena()", redim)
        self.assertIn("else:", redim)
        self.assertIn("self._reposicionar_cena()", redim)

    def test_areas_aparecem_apos_tres_segundos_ou_ao_clicar(self):
        tela = (RAIZ / "tela_boas_vindas.py").read_text(encoding="utf-8")
        main = (RAIZ / "main.py").read_text(encoding="utf-8")
        self.assertIn("after(3000, self.mostrar_opcoes)", tela)
        self.assertIn("self._timer_opcoes", tela)
        self.assertIn("self.frame.after_cancel(self._timer_opcoes)", tela)
        self.assertNotIn("def _mostrar_areas_iniciais", main)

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
        self.assertIn("SetThreadDpiAwarenessContext", classe)
        self.assertIn("SetWindowPos", classe)
        self.assertNotIn("escala = 0.94", classe)
        self.assertNotIn('self.after(250, self._ativar_tela_cheia)', construtor)
        self.assertIn('self.bind("<F11>", self._alternar_tela_cheia', construtor)
        self.assertIn('self.bind("<Escape>", self._sair_tela_cheia', construtor)
        self.assertIn('self.attributes("-fullscreen", True)', classe)
        self.assertIn('self.state("zoomed")', classe)  # fallback somente ao ativar F11
        self.assertIn("TelaBoasVindas", main)

    def test_spec_e_inicializador_incluem_as_camadas(self):
        spec = (RAIZ / "packaging" / "desktop" / "app_clinica.spec").read_text(encoding="utf-8")
        launcher = (RAIZ / "Gerar_e_Abrir_NutriLab.bat").read_text(encoding="utf-8")
        self.assertIn("assets', 'branding', 'identidade', 'renderizados", spec)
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
