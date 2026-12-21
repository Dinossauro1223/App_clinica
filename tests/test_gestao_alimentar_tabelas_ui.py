"""Regressões das linhas e cores nas telas de consumo e destinação."""
import ast
import unittest
from pathlib import Path


class TestTabelasConsumoUI(unittest.TestCase):
    def test_botoes_da_aba_consumo_usam_cor_azul_qualificada(self):
        fonte = (Path(__file__).resolve().parents[1] / "gestao_alimentar_ui.py").read_text(encoding="utf-8")
        arvore = ast.parse(fonte)
        nomes_azul_nao_qualificados = [
            no for no in ast.walk(arvore)
            if isinstance(no, ast.Name) and no.id == "AZUL"
        ]
        self.assertEqual(
            nomes_azul_nao_qualificados, [],
            "A Gestão Alimentar deve acessar a cor azul por tema.AZUL."
        )
        self.assertIn('self.publicar_menu_mobile, 220, cor=tema.AZUL', fonte)
        self.assertIn('self.gerar_rascunhos_por_horario, 205, cor=tema.AZUL', fonte)

    def test_aba_refeicoes_permanece_metodo_da_classe_principal(self):
        fonte = (Path(__file__).resolve().parents[1] / "gestao_alimentar_ui.py").read_text(encoding="utf-8")
        arvore = ast.parse(fonte)
        classe = next(no for no in arvore.body
                      if isinstance(no, ast.ClassDef) and no.name == "GestaoAlimentarUI")
        metodos = {no.name for no in classe.body if isinstance(no, (ast.FunctionDef, ast.AsyncFunctionDef))}
        self.assertIn("_montar_tab_refeicoes", metodos)
        self.assertIn("_carregar_refeicoes_servidas", metodos)
        helper = next(no for no in arvore.body
                      if isinstance(no, ast.FunctionDef) and no.name == "_extrair_id_tbca")
        self.assertIsNotNone(helper)

    def test_quadros_consumo_por_preparacao_dividem_area_verticalmente(self):
        fonte = (Path(__file__).resolve().parents[1] / "gestao_alimentar_ui.py").read_text(encoding="utf-8")
        bloco = fonte.split("    def _montar_tab_consumo(self):", 1)[1].split("    def gerar_rascunhos_por_horario(self):", 1)[0]
        self.assertIn('tab_prep.grid_rowconfigure(0, weight=1, uniform="consumo_preparacoes")', bloco)
        self.assertIn('tab_prep.grid_rowconfigure(1, weight=1, uniform="consumo_preparacoes")', bloco)
        self.assertIn('text="Consumo por preparação e ingrediente"', bloco)
        self.assertIn('text="Produção real e custo por porção"', bloco)
        self.assertIn('("data","Data",90,"center")', bloco)
        self.assertIn('("ingredientes","Ingredientes",220,"w")', bloco)

    def test_renderizadores_aplicam_linhas_alternadas(self):
        fonte = (Path(__file__).resolve().parents[1] / "gestao_alimentar_ui.py").read_text(encoding="utf-8")
        for classe, proxima, variavel in (
            ("class PreparacoesDiaDialog:", "class AlocarRetiradaDialog:", "indice"),
            ("class AlocarRetiradaDialog:", None, "i"),
        ):
            inicio = fonte.index(classe)
            fim = fonte.index(proxima, inicio + 1) if proxima else len(fonte)
            trecho = fonte[inicio:fim]
            render = trecho.split("    def _render(self):", 1)[1]
            esperado = f'"linha_par" if {variavel} % 2 == 0 else "linha_impar"'
            self.assertIn(esperado, render)


if __name__ == "__main__":
    unittest.main()
