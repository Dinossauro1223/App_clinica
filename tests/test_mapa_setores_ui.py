# -*- coding: utf-8 -*-
"""Testes da organização hierárquica dos setores no mapa desktop."""
import unittest

import mapa_ui


class TestAgrupamentoSetoresMapa(unittest.TestCase):
    def test_separa_setores_mantendo_ordem_dos_leitos(self):
        linhas = [
            {"leito": {"id_setor": 2, "setor": "Clínica médica", "sigla_setor": "CM",
                       "grupo_setor": "Internos", "id_leito": 16}, "registro": {"nome_paciente": "A"}},
            {"leito": {"id_setor": 1, "setor": "UTI", "sigla_setor": "UTI",
                       "grupo_setor": "Internos", "id_leito": 1}, "registro": None},
            {"leito": {"id_setor": 2, "setor": "Clínica médica", "sigla_setor": "CM",
                       "grupo_setor": "Internos", "id_leito": 17}, "registro": None},
        ]
        grupos = mapa_ui._agrupar_linhas_por_setor(linhas)
        self.assertEqual([g["chave"] for g in grupos], ["2", "1"])
        self.assertEqual([x["leito"]["id_leito"] for x in grupos[0]["linhas"]], [16, 17])
        self.assertEqual(grupos[0]["nome"], "Clínica médica")
        self.assertEqual(grupos[0]["sigla"], "CM")

    def test_agrupa_registros_legados_sem_id_setor_por_identificacao(self):
        linhas = [
            {"leito": {"setor": "Ambulatório", "sigla_setor": "AMB",
                       "grupo_setor": "Externos", "id_leito": 1}, "registro": None},
            {"leito": {"setor": "Ambulatório", "sigla_setor": "AMB",
                       "grupo_setor": "Externos", "id_leito": 2}, "registro": None},
            {"leito": {"setor": "GAC", "sigla_setor": "GAC",
                       "grupo_setor": "Externos", "id_leito": 3}, "registro": None},
        ]
        grupos = mapa_ui._agrupar_linhas_por_setor(linhas)
        self.assertEqual(len(grupos), 2)
        self.assertEqual([len(g["linhas"]) for g in grupos], [2, 1])

    def test_mapa_desktop_usa_arvore_com_grupos_recolhiveis(self):
        from pathlib import Path
        codigo = (Path(__file__).resolve().parents[1] / "mapa_ui.py").read_text(encoding="utf-8")
        self.assertIn('show="tree headings"', codigo)
        self.assertIn('tags=("setor_header",)', codigo)
        self.assertIn('self.tree.heading("#0", text="SETOR / GRUPO")', codigo)
        self.assertIn('def todos_ids(pai=""):', codigo)
        self.assertIn('self.tree.parent(iid)', codigo)


if __name__ == "__main__":
    unittest.main(verbosity=2)
