"""Testes estruturais do fluxo cardápio → programação de insumos."""
import ast
import unittest
from pathlib import Path

FONTE = (Path(__file__).resolve().parents[1] / "gestao_alimentar_ui.py").read_text(encoding="utf-8")
ARVORE = ast.parse(FONTE)
CLASSE = next(no for no in ARVORE.body if isinstance(no, ast.ClassDef) and no.name == "GestaoAlimentarUI")
METODOS = {no.name: no for no in CLASSE.body if isinstance(no, ast.FunctionDef)}


class TestProgramacaoDerivadaDoCardapio(unittest.TestCase):
    def test_navegacao_coloca_cardapios_antes_da_programacao(self):
        self.assertLess(FONTE.index('self.tab_cardapios = self.tabs.add("Cardápios")'),
                        FONTE.index('self.tab_programacao = self.tabs.add("Programação")'))

    def test_programacao_le_cardapio_e_calcula_fichas(self):
        metodo = ast.get_source_segment(FONTE, METODOS["_carregar_programacao_cardapio"])
        self.assertIn("ga.listar_preparacoes_dia(self.db, data)", metodo)
        self.assertIn("ga.calcular_ficha(self.db, int(ficha_id))", metodo)
        self.assertIn("porcoes_previstas", metodo)
        self.assertIn("qtd_bruta_base", metodo)

    def test_programacao_nao_executa_baixa_de_estoque(self):
        metodo = ast.get_source_segment(FONTE, METODOS["_carregar_programacao_cardapio"])
        self.assertNotIn("realizar_programacao", metodo)
        self.assertNotIn("registrar_movimento", metodo)
        self.assertIn("A previsão não baixa estoque", metodo)

    def test_cardapio_e_programacao_tem_estado_vazio_e_pendencias(self):
        cardapios = ast.get_source_segment(FONTE, METODOS["_atualizar_cardapios"])
        programacao = ast.get_source_segment(FONTE, METODOS["_carregar_programacao_cardapio"])
        self.assertIn("Sem ficha vinculada", cardapios)
        self.assertIn("Nenhum cardápio cadastrado", programacao)
        self.assertIn("Porções não informadas", programacao)


if __name__ == "__main__":
    unittest.main()
