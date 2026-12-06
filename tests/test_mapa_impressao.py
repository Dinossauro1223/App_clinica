# -*- coding: utf-8 -*-
"""Testes dos filtros exclusivos da impressão do Mapa Nutricional."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import mapa_export as mex


def item(grupo, ocupado=True, codigo="1", id_setor=None):
    return {
        "leito": {"codigo": codigo, "grupo_setor": grupo, "id_setor": id_setor},
        "registro": {"nome_paciente": "Paciente sintético"} if ocupado else None,
    }


class TestFiltrosImpressao(unittest.TestCase):
    def setUp(self):
        self.linhas = [
            item("Internos", True, "OP-1"),
            item("Internos", False, "OP-2"),
            item("Externos", True, "SVA-1"),
            item("Externos", False, "SVA-2"),
            item("Outros", True, "LEG-1"),
        ]

    def test_ambos_inclui_os_dois_grupos_e_exclui_outros(self):
        resultado = mex.filtrar_para_impressao(self.linhas, "Ambos", True)
        self.assertEqual([x["leito"]["codigo"] for x in resultado],
                         ["OP-1", "OP-2", "SVA-1", "SVA-2"])

    def test_filtra_somente_internos(self):
        resultado = mex.filtrar_para_impressao(self.linhas, "Internos", True)
        self.assertEqual([x["leito"]["codigo"] for x in resultado], ["OP-1", "OP-2"])

    def test_filtra_somente_externos(self):
        resultado = mex.filtrar_para_impressao(self.linhas, "Externos", True)
        self.assertEqual([x["leito"]["codigo"] for x in resultado], ["SVA-1", "SVA-2"])

    def test_exclui_leitos_vazios(self):
        resultado = mex.filtrar_para_impressao(self.linhas, "Ambos", False)
        self.assertEqual([x["leito"]["codigo"] for x in resultado], ["OP-1", "SVA-1"])

    def test_nao_altera_lista_original(self):
        original = list(self.linhas)
        mex.filtrar_para_impressao(self.linhas, "Internos", False)
        self.assertEqual(self.linhas, original)

    def test_rejeita_grupo_invalido(self):
        with self.assertRaises(ValueError):
            mex.filtrar_para_impressao(self.linhas, "Pediatria", True)

    def test_todos_os_setores_pode_incluir_ou_excluir_outros(self):
        todos = mex.filtrar_para_impressao(self.linhas, "Todos", True, incluir_outros=True)
        assistenciais = mex.filtrar_para_impressao(self.linhas, "Todos", True, incluir_outros=False)
        self.assertEqual([x["leito"]["codigo"] for x in todos],
                         ["OP-1", "OP-2", "SVA-1", "SVA-2", "LEG-1"])
        self.assertEqual([x["leito"]["codigo"] for x in assistenciais],
                         ["OP-1", "OP-2", "SVA-1", "SVA-2"])

    def test_filtra_outros_explicitamente(self):
        resultado = mex.filtrar_para_impressao(self.linhas, "Outros", True)
        self.assertEqual([x["leito"]["codigo"] for x in resultado], ["LEG-1"])

    def test_filtra_ocupacao(self):
        ocupados = mex.filtrar_para_impressao(self.linhas, "Todos", True, incluir_outros=True,
                                              ocupacao="Ocupados")
        vazios = mex.filtrar_para_impressao(self.linhas, "Todos", True, incluir_outros=True,
                                            ocupacao="Vazios")
        self.assertEqual([x["leito"]["codigo"] for x in ocupados], ["OP-1", "SVA-1", "LEG-1"])
        self.assertEqual([x["leito"]["codigo"] for x in vazios], ["OP-2", "SVA-2"])

    def test_filtra_setor_atual_por_id(self):
        linhas = [
            item("Internos", True, "A", id_setor=1),
            item("Internos", True, "B", id_setor=2),
        ]
        resultado = mex.filtrar_para_impressao(linhas, "Setor atual", True, id_setor=2)
        self.assertEqual([x["leito"]["codigo"] for x in resultado], ["B"])

    def test_pdf_filtrado_nao_reintroduz_coluna_de_setor(self):
        chaves = [c[0] for c in mex._colunas("Grupo_Internos")]
        self.assertNotIn("setor", chaves)


if __name__ == "__main__":
    unittest.main()
