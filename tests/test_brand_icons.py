"""Regressões dos ativos de marca e ícones do NutriLab."""
from pathlib import Path
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
IDENTIDADE = ROOT / "assets" / "branding" / "identidade"


class TestBrandIcons(unittest.TestCase):
    def test_wordmark_tem_apenas_o_nome_nutrilab(self):
        svg = ET.parse(IDENTIDADE / "componentes" / "wordmark.svg").getroot()
        textos = [el.text for el in svg.iter() if el.tag.endswith("text")]
        self.assertEqual(textos, ["NUTRILAB"])
        self.assertEqual(
            [el for el in svg.iter() if el.tag.endswith("path")],
            [],
            "O wordmark não deve conter folha ou símbolo junto ao nome.",
        )

    def test_icone_windows_e_monograma_n_sem_ilustracoes(self):
        svg = ET.parse(IDENTIDADE / "nutrilab_icone.svg").getroot()
        elementos_texto = [el for el in svg.iter() if el.tag.endswith("text")]
        self.assertEqual([el.text for el in elementos_texto], ["N"])
        self.assertEqual(
            [el for el in svg.iter() if el.tag.endswith("path")],
            [],
            "O ícone deve conter somente o monograma, sem maçã, folhas ou frasco.",
        )
        # A fonte é um atributo do elemento <text>, não da raiz <svg>.
        # O renderizador transforma esse texto em pixels para o PNG/ICO.
        self.assertIn("Arial", elementos_texto[0].attrib.get("font-family", ""))
        fundo = next(el for el in svg.iter() if el.tag.endswith("rect"))
        self.assertEqual(fundo.attrib.get("fill"), "#F8FCF5")

    def test_android_usa_o_monograma_n_no_icone_adaptativo(self):
        manifesto = (ROOT / "mobile" / "apk" / "app" / "AndroidManifest.xml").read_text(encoding="utf-8")
        self.assertIn('android:icon="@mipmap/ic_launcher"', manifesto)
        adaptive = ET.parse(
            ROOT / "mobile" / "apk" / "app" / "res" / "mipmap-anydpi-v26" / "ic_launcher.xml"
        ).getroot()
        foreground = next(el for el in adaptive if el.attrib.get("{http://schemas.android.com/apk/res/android}drawable", "").endswith("icone_frente"))
        self.assertTrue(foreground.attrib["{http://schemas.android.com/apk/res/android}drawable"].endswith("icone_frente"))
        vetor = ET.parse(
            ROOT / "mobile" / "apk" / "app" / "res" / "drawable" / "icone_frente.xml"
        ).getroot()
        caminhos = [el.attrib.get("{http://schemas.android.com/apk/res/android}pathData", "") for el in vetor]
        self.assertEqual(len(caminhos), 1)
        self.assertIn("M28,82V26", caminhos[0])
        self.assertNotIn("M46,32h16", caminhos[0])
        cores = ET.parse(ROOT / "mobile" / "apk" / "app" / "res" / "values" / "colors.xml").getroot()
        fundo = next(el for el in cores if el.attrib.get("name") == "icone_fundo")
        self.assertEqual(fundo.text, "#F8FCF5")

    def test_desktop_embute_e_aplica_icone_de_janela(self):
        spec = (ROOT / "app_clinica.spec").read_text(encoding="utf-8")
        main = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("'nutrilab.ico'), 'assets/branding/identidade'", spec)
        self.assertIn("self.iconbitmap(str(icone_janela))", main)
        self.assertIn('caminhos_app.caminho_recurso(', main)
        self.assertIn('"branding", "identidade", "nutrilab.ico"', main)

    def test_ilustracao_da_tela_inicial_permanece_separada(self):
        gerador = (ROOT / "tools" / "gerar_identidade_visual.py").read_text(encoding="utf-8")
        tela = (ROOT / "tela_boas_vindas.py").read_text(encoding="utf-8")
        for nome in ('"maca"', '"haste_folhas"', '"arco"', '"frasco"'):
            self.assertIn(nome, gerador)
            self.assertIn(nome, tela)


if __name__ == "__main__":
    unittest.main()
