# -*- coding: utf-8 -*-
"""Verificações estruturais da navegação do Almoxarifado."""
import unittest
from pathlib import Path


class TestAlmoxUI(unittest.TestCase):
    def test_almoxarifado_fica_com_cadastro_estoque_e_reposicao(self):
        raiz = Path(__file__).resolve().parents[1]
        fonte = (raiz / "almox_ui.py").read_text(encoding="utf-8")
        for nome in ("Resumo e custos", "Itens", "TBCA", "Movimentações", "Reposição"):
            self.assertIn(nome, fonte)
        self.assertNotIn('"Programação":self._programacao', fonte)
        self.assertNotIn('text="Criar programação"', fonte)

    def test_legenda_nutricional_fica_no_rodape_da_lista(self):
        raiz = Path(__file__).resolve().parents[1]
        fonte = (raiz / "almox_ui.py").read_text(encoding="utf-8")
        self.assertIn('legenda.pack(side="bottom",fill="x"', fonte)
        for termo in ("TBCA", "Rótulo", "Pendente", "Sem composição"):
            self.assertIn(termo, fonte)

    def test_classificacao_nutricional_e_rotulo_permanecem_disponiveis(self):
        raiz = Path(__file__).resolve().parents[1]
        fonte = (raiz / "almox_ui.py").read_text(encoding="utf-8")
        for termo in ("Não vinculados à TBCA", "Com rótulo nutricional",
                      "Sem composição nutricional", "Preparações prontas",
                      "Tabela nutricional da embalagem", "nutri_tbca", "nutri_rotulo"):
            self.assertIn(termo, fonte)
        self.assertIn("def _editar_composicao_embalagem(", fonte)
        self.assertIn("def _estado_nutricional_item(", fonte)


if __name__ == "__main__":
    unittest.main()
