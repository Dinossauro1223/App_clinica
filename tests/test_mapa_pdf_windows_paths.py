"""Regressões de abertura de PDF e limites de caminho no Windows."""
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class TestMapaPdfWindowsPaths(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mapa = (ROOT / "mapa_ui.py").read_text(encoding="utf-8")
        cls.exportacoes = (ROOT / "exportacoes.py").read_text(encoding="utf-8")

    def test_preview_abre_caminho_nativo_sem_montar_url_file(self):
        inicio = self.mapa.index("    def _executar_exportacao_impressao(self, acao):")
        fim = self.mapa.index("    def _previsualizar_impressao", inicio)
        bloco = self.mapa[inicio:fim]
        self.assertIn("exportacoes.abrir_arquivo(caminho)", bloco)
        self.assertNotIn("webbrowser.open", bloco)
        self.assertNotIn(".as_uri()", bloco)

    def test_abridor_windows_tenta_alias_83_antes_de_chamar_o_shell(self):
        inicio = self.exportacoes.index("def abrir_arquivo(caminho)")
        fim = self.exportacoes.index("\ndef abrir_pasta", inicio)
        bloco = self.exportacoes[inicio:fim]
        self.assertIn("_caminho_curto_windows(caminho_absoluto)", bloco)
        self.assertLess(bloco.index("_caminho_curto_windows(caminho_absoluto)"), bloco.index("os.path.isfile(caminho_sistema)"))
        self.assertIn("os.path.isfile(caminho_sistema)", bloco)
        self.assertIn("os.startfile(", bloco)
        self.assertNotIn(".as_uri()", bloco)
        self.assertNotIn("webbrowser.open", bloco)

    def test_nome_pdf_do_mapa_nao_repete_nome_extenso_do_setor(self):
        inicio = self.mapa.index("    def _exportar(self, extensao")
        fim = self.mapa.index("    def _exportar_pdf(self)", inicio)
        bloco = self.mapa[inicio:fim]
        self.assertIn('nome = f"Mapa_{self.data.strftime(\'%Y-%m-%d\')}.pdf"', bloco)
        trecho_pdf = bloco.split('elif extensao.lower() == ".pdf":', 1)[1].split("else:", 1)[0]
        self.assertIn('nome = f"Mapa_{self.data.strftime(\'%Y-%m-%d\')}.pdf"', trecho_pdf)
        self.assertIn("Mapa_Nutricional_{self._nome_setor()", bloco)

    def test_pdf_de_impressao_tem_nome_curto_e_categoria_contextual(self):
        inicio = self.mapa.index("    def _executar_exportacao_impressao(self, acao):")
        fim = self.mapa.index("    def _previsualizar_impressao", inicio)
        bloco = self.mapa[inicio:fim]
        self.assertIn('nome_base = f"Mapa_{self.data.strftime(\'%Y-%m-%d\')}.pdf"', bloco)
        self.assertIn('nome = "Imp_" + self.data.strftime', bloco)


if __name__ == "__main__":
    unittest.main(verbosity=2)
