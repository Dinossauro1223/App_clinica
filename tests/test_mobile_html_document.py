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

    def test_css_de_passos_permanece_no_documento(self):
        caminho = Path(__file__).resolve().parents[1] / "mobile" / "static" / "index.html"
        conteudo = caminho.read_text(encoding="utf-8")
        self.assertIn(".passos-imagem{display:grid", conteudo)
        self.assertIn(".passo-imagem img{display:block", conteudo)


if __name__ == "__main__":
    unittest.main(verbosity=2)
