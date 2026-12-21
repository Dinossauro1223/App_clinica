"""Testes de presença das orientações para usuários novos."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestOrientacaoPrimeiroUso(unittest.TestCase):
    def test_gestao_alimentar_apresenta_ordem_de_primeiro_uso(self):
        fonte = (ROOT / "gestao_alimentar_ui.py").read_text(encoding="utf-8")
        for termo in ("PRIMEIRO USO", "Almoxarifado:", "Banco de dados nutricional:",
                      "Fichas técnicas:", "Cardápios:", "Programação:",
                      "Consumo observado:"):
            self.assertIn(termo, fonte)

    def test_almoxarifado_explica_cadastro_e_fontes_nutricionais(self):
        fonte = (ROOT / "almox_ui.py").read_text(encoding="utf-8")
        for termo in ("COMO CADASTRAR:", "Associe à TBCA",
                      "tabela nutricional do rótulo", "Salvar item"):
            self.assertIn(termo, fonte)

    def test_primeiro_uso_da_gestao_alimentar_tem_etapas_clicaveis(self):
        fonte = (ROOT / "gestao_alimentar_ui.py").read_text(encoding="utf-8")
        self.assertIn("passos_primeiro_uso", fonte)
        self.assertIn("command=lambda destino=aba: self._selecionar_aba(destino)", fonte)
        self.assertIn("def _selecionar_aba(self, nome):", fonte)
        self.assertIn("self.tabs.set(nome)", fonte)
        self.assertIn("self._garantir_aba_montada(nome)", fonte)
        self.assertIn("command=self._montar_aba_selecionada", fonte)
        for nome in ("Almoxarifado", "Banco de dados nutricional", "Fichas técnicas",
                     "Cardápios", "Programação", "Consumo observado"):
            self.assertIn(nome, fonte)

    def test_guia_do_usuario_existe_e_alerta_sobre_previsao(self):
        guia = (ROOT / "docs/usuario/PRIMEIROS_PASSOS_ALMOX_GESTAO_ALIMENTAR.md").read_text(encoding="utf-8")
        for termo in ("Prepare o catálogo", "Cadastre uma ficha técnica",
                      "Monte o cardápio", "não dá baixa no estoque",
                      "não significam automaticamente"):
            self.assertIn(termo, guia)


if __name__ == "__main__":
    unittest.main()
