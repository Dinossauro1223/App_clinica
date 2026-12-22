import unittest
from pathlib import Path


class TestDocumentoMobile(unittest.TestCase):
    def test_index_comeca_com_doctype_e_nao_expoe_css_antes_do_html(self):
        caminho = Path(__file__).resolve().parents[1] / "mobile" / "static" / "index.html"
        conteudo = caminho.read_text(encoding="utf-8")
        self.assertTrue(conteudo.lower().startswith("<!doctype html>"))
        self.assertLess(conteudo.index("<style>"), conteudo.index(".passos-imagem{"))
        self.assertLess(conteudo.index(".passos-imagem{"), conteudo.index("</style>"))
        self.assertNotIn("\n.passos-imagem{", conteudo[:conteudo.index("<html")])

    def test_textareas_mobile_expandem_e_preferencias_sao_separadas_de_aversoes(self):
        caminho = Path(__file__).resolve().parents[1] / "mobile" / "static" / "index.html"
        conteudo = caminho.read_text(encoding="utf-8")
        self.assertIn("function autoGrowTextarea(el)", conteudo)
        self.assertIn("el.style.height=Math.max(alturaInicial,el.scrollHeight)+'px'", conteudo)
        self.assertIn("e.target?.tagName==='TEXTAREA'", conteudo)
        self.assertIn('class="ps auto-grow"', conteudo)
        self.assertIn('class="pn auto-grow"', conteudo)
        self.assertIn("Preferências (opcional)", conteudo)
        self.assertIn("Aversões (opcional)", conteudo)
        self.assertIn("const podeProgressao=enteral&&unidadeSup==='ml'", conteudo)
        self.assertIn("Dose inicial por oferta", conteudo)
        self.assertIn("enteralAtual&&originalId>0", conteudo)
        self.assertIn("enteralAtual&&originalId>0&&id!==originalId", conteudo)

    def test_mobile_exibe_agua_nao_informada_sem_converter_para_zero(self):
        caminho = Path(__file__).resolve().parents[1] / "mobile" / "static" / "index.html"
        conteudo = caminho.read_text(encoding="utf-8")
        self.assertIn("function fmtAgua(valor)", conteudo)
        self.assertIn("if(valor===null||valor===undefined||valor==='')return 'Não informada'", conteudo)
        self.assertIn("fmtAgua(p.agua_adicionada_ml)", conteudo)
        self.assertIn("fmtAgua(p.agua_separada_ml)", conteudo)
        self.assertIn("agua_adicionada_ml:p.agua_adicionada_ml??null", conteudo)
        self.assertIn("agua_separada_ml:p.agua_separada_ml??null", conteudo)
        self.assertNotIn("Number(s.agua_ml||0)", conteudo)
        self.assertIn("agua_ml:s.agua_ml??null", conteudo)
        self.assertIn("agua_separada_ml:s.agua_separada_ml??null", conteudo)
        self.assertIn("agua_separada_ml:baseSup.agua_separada_ml??null", conteudo)
        self.assertIn("agua_ml:agua,agua_separada_ml:null", conteudo)
        self.assertIn("diluido_em_agua:diluido", conteudo)
        self.assertIn("agua_separada_ml:null", conteudo)
        self.assertIn("agua_adicionada_ml:agua", conteudo)

    def test_css_de_passos_permanece_no_documento(self):
        caminho = Path(__file__).resolve().parents[1] / "mobile" / "static" / "index.html"
        conteudo = caminho.read_text(encoding="utf-8")
        self.assertIn(".passos-imagem{display:grid", conteudo)
        self.assertIn(".passo-imagem img{display:block", conteudo)


if __name__ == "__main__":
    unittest.main(verbosity=2)
