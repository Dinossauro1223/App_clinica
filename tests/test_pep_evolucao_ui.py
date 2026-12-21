"""Testes da evolução nutricional e apresentação das metas."""

import unittest
from pathlib import Path
from types import SimpleNamespace

import pep_evolucao_ui


class Campo:
    def __init__(self, valor):
        self.valor = str(valor)

    def get(self):
        return self.valor


class Rotulo:
    def configure(self, **kwargs):
        self.config = kwargs


class TestPepEvolucaoUIImport(unittest.TestCase):
    def test_editor_existe_sem_criar_janela_no_import(self):
        self.assertTrue(hasattr(pep_evolucao_ui, "FormEvolucaoUI"))

    def test_meta_hidrica_aparece_junto_das_metas_energetica_e_proteica(self):
        tela = SimpleNamespace(
            reg={"meta_hidrica_ml": 2100},
            dados_existentes={},
            e_kcal_kg=Campo("30"),
            e_ptn_kg=Campo("1,2"),
            lbl_metas=Rotulo(),
            _peso_nutricional=lambda: 70,
        )
        pep_evolucao_ui.FormEvolucaoUI._atualizar_metas(tela)
        texto = tela.lbl_metas.config["text"]
        self.assertIn("2100 mL/dia", texto)
        self.assertIn("2100 kcal/dia", texto)
        self.assertIn("84.0 g PTN/dia", texto)

    def test_meta_hidrica_aparece_mesmo_sem_metodos_energeticos_preenchidos(self):
        tela = SimpleNamespace(
            reg={"meta_hidrica_ml": 1800},
            dados_existentes={},
            e_kcal_kg=Campo(""),
            e_ptn_kg=Campo(""),
            lbl_metas=Rotulo(),
            _peso_nutricional=lambda: 70,
        )
        pep_evolucao_ui.FormEvolucaoUI._atualizar_metas(tela)
        self.assertIn("1800 mL/dia", tela.lbl_metas.config["text"])

    def test_meta_hidrica_e_recuperada_do_rascunho_antigo(self):
        tela = SimpleNamespace(
            reg={},
            dados_existentes={"meta_hidrica_ml_dia": 1700},
            e_kcal_kg=Campo(""),
            e_ptn_kg=Campo(""),
            lbl_metas=Rotulo(),
            _peso_nutricional=lambda: 70,
        )
        pep_evolucao_ui.FormEvolucaoUI._atualizar_metas(tela)
        self.assertIn("1700 mL/dia", tela.lbl_metas.config["text"])

    def test_evolucao_persiste_meta_hidrica_no_objeto_e_no_grupo_de_metas(self):
        raiz = Path(__file__).resolve().parents[1]
        fonte = (raiz / "pep_evolucao_ui.py").read_text(encoding="utf-8")
        self.assertIn('"meta_hidrica_ml_dia":', fonte)
        self.assertIn('meta_hidrica = FormEvolucaoUI._dados_meta_hidrica_registro(self)', fonte)
        self.assertIn('metas["hidrica_ml_dia"] = volume_hidrico', fonte)
        self.assertIn('metas["hidrica_ml_kg"] = meta_hidrica["fator_ml_kg"]', fonte)
        self.assertIn('"meta_hidrica": meta_hidrica,', fonte)


if __name__ == "__main__":
    unittest.main()
