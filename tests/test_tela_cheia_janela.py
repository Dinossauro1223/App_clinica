"""Contrato de abertura em janela redimensionável no desktop."""
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class TestJanelaInicial(unittest.TestCase):
    def test_janela_inicia_maximizada_com_controles_nativos_sem_botoes_duplicados(self):
        codigo = (ROOT / "main.py").read_text(encoding="utf-8")
        inicio = codigo.index("class AppClinica")
        fim = codigo.index('if __name__ == "__main__":', inicio)
        classe = codigo[inicio:fim]
        metodo = classe.split(
            "    def _aplicar_geometria_janela_proporcional(self):", 1
        )[1].split("    def _ativar_tela_cheia(self):", 1)[0]

        self.assertIn('self.state("zoomed")', metodo)
        self.assertIn("self.resizable(True, True)", metodo)
        self.assertNotIn("overrideredirect", metodo.lower())
        self.assertNotIn("CTkButton(", metodo)
        self.assertNotIn('self.attributes("-fullscreen", True)', metodo)
        self.assertNotIn("SetWindowPos", metodo)

    def test_janela_inicia_em_modo_janela_e_mantem_tela_cheia_opcional(self):
        codigo = (ROOT / "main.py").read_text(encoding="utf-8")
        inicio = codigo.index("class AppClinica")
        fim = codigo.index('if __name__ == "__main__":', inicio)
        classe = codigo[inicio:fim]
        construtor = classe.split("    def __init__(self):", 1)[1].split(
            "    def ", 1
        )[0]
        self.assertIn('self.state("normal")', construtor)
        self.assertIn("self.resizable(True, True)", construtor)
        self.assertIn("self._aplicar_geometria_janela_proporcional()", construtor)
        self.assertIn('self.bind("<Map>", self._agendar_geometria_janela_apos_mapear, add="+")', construtor)
        self.assertNotIn('self.geometry("1280x800")', construtor)
        self.assertIn("def _agendar_geometria_janela_apos_mapear(self", classe)
        self.assertIn("self.after(120, self._aplicar_geometria_janela_proporcional)", classe)
        self.assertIn("def _obter_area_util_monitor(self):", classe)
        self.assertIn("def _aplicar_geometria_janela_proporcional(self):", classe)
        self.assertIn('self.state("zoomed")', classe)
        self.assertIn("self.winfo_width()", classe)
        self.assertIn("self.winfo_height()", classe)
        self.assertNotIn("SetWindowPos", classe)
        self.assertNotIn("SetThreadDpiAwarenessContext", classe)
        self.assertNotIn("SetWindowLongPtrW", classe)
        self.assertNotIn("ShowWindow(hwnd, 9)", classe)
        self.assertIn("self.state(\"zoomed\")", classe)
        self.assertNotIn("escala = 0.94", classe)
        self.assertNotIn('self.after(250, self._ativar_tela_cheia)', construtor)
        self.assertIn('self.bind("<F11>", self._alternar_tela_cheia', construtor)
        self.assertIn('self.bind("<Escape>", self._sair_tela_cheia', construtor)
        self.assertIn('self.attributes("-fullscreen", True)', classe)
        self.assertIn('self.attributes("-fullscreen", False)', classe)
        self.assertIn("def _alternar_tela_cheia(self", classe)
        self.assertIn("def _sair_tela_cheia(self", classe)
        self.assertIn("if not esta_em_tela_cheia and not esta_maximizada:", classe)


if __name__ == "__main__":
    unittest.main(verbosity=2)
