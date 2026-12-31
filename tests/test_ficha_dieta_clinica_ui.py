# -*- coding: utf-8 -*-
"""Contratos estruturais da interface da ficha clínica de dieta."""
import ast
import unittest
from pathlib import Path


RAIZ = Path(__file__).resolve().parents[1]
FONTE = (RAIZ / "ficha_dieta_clinica_ui.py").read_text(encoding="utf-8")
ARVORE = ast.parse(FONTE)


def classe(nome):
    return next(no for no in ARVORE.body if isinstance(no, ast.ClassDef) and no.name == nome)


def metodos(no_classe):
    return {
        no.name: no for no in no_classe.body
        if isinstance(no, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


class TestFichaDietaClinicaUI(unittest.TestCase):
    def test_interface_tem_as_sete_etapas_solicitadas(self):
        for rotulo in (
            "1 · Identificação", "2 · Contexto domiciliar", "3 · Exames e histórico",
            "4 · Metas nutricionais", "5 · Recordatório 24 h",
            "6 · Preparações e dieta", "7 · Combinados",
        ):
            self.assertIn(rotulo, FONTE)

    def test_recordatorio_comeca_com_seis_refeicoes_e_permite_adicionais(self):
        self.assertIn(
            '"Desjejum", "Colação", "Almoço", "Lanche da tarde", "Jantar", "Ceia"',
            FONTE,
        )
        self.assertIn("def _adicionar_refeicao_extra", FONTE)
        self.assertIn("＋ Adicionar refeição (ex.: segundo lanche)", FONTE)

    def test_montagem_tem_preparacao_principal_e_duas_substituicoes(self):
        self.assertIn("Preparação do paciente", FONTE)
        self.assertIn("Substituição 1", FONTE)
        self.assertIn("Substituição 2", FONTE)
        self.assertIn("def _mover_refeicao", FONTE)
        self.assertIn("if not refeicao.get(\\"slot_vars\\")", FONTE)

    def test_ficha_tecnica_clinica_nao_exige_almoxarifado(self):
        editor = FONTE.split("def _abrir_editor_preparacao", 1)[1]
        self.assertIn("Ingredientes da TBCA", editor)
        self.assertIn("Não há vínculo com produto, preço ou estoque.", editor)
        self.assertIn("fd.salvar_preparacao(", editor)

    def test_exportacao_exibe_docx_e_pdf(self):
        self.assertIn("command=self.exportar_docx", FONTE)
        self.assertIn("command=self.exportar_pdf", FONTE)

    def test_implicacoes_laboratoriais_podem_ser_sugeridas_por_referencia(self):
        self.assertIn("fd.sugestao_implicacao_exame", FONTE)
        self.assertIn("def _sugerir_implicacao_linha_exame", FONTE)


if __name__ == "__main__":
    unittest.main()
