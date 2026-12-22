# -*- coding: utf-8 -*-
"""Testes da exportação operacional independente para as copeiras."""
import os
import tempfile
import unittest
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import mapa_export as mex


def leito(codigo, setor="Clínica Médica", sigla="CM", grupo="Internos"):
    return {"codigo": codigo, "setor": setor, "sigla_setor": sigla, "grupo_setor": grupo}


def registro(**extra):
    base = {
        "id_paciente": None,
        "nome_paciente": "Paciente de Teste",
        "idade_anos": 72,
        "idade_meses": 0,
        "acompanhante": 1,
        "via": "Oral",
        "tipo_dieta": "Hipossódica",
        "consistencia": "Pastosa",
        "obs_sim": "Aceita frutas",
        "obs_nao": "Não oferecer leite",
        "alergias_intolerancias": "Alergia à proteína do leite",
        "suplementos": [{
            "nome": "Suplemento hiperproteico",
            "unidade": "mL",
            "preparacoes": [
                {"refeicao": "desjejum", "dose": 200, "agua_adicionada_ml": 50,
                 "agua_separada_ml": 0, "horario": "07:30"},
                {"refeicao": "lanche", "dose": 150, "agua_adicionada_ml": 30,
                 "agua_separada_ml": 0, "horario": "15:00"},
            ],
        }],
    }
    base.update(extra)
    return base


class TestExportacaoXLSXCopeiras(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "mapa_copeiras.xlsx")

    def tearDown(self):
        self.tmp.cleanup()

    def test_aba_unica_setores_alertas_e_conferencia(self):
        linhas = [
            {"leito": leito("16"), "registro": registro()},
            {"leito": leito("17"), "registro": None},
            {"leito": leito("04", "Observação Adulto", "SAU", "Externos"),
             "registro": registro(nome_paciente="Outra Paciente", alergias_intolerancias="")},
        ]
        mex.exportar_excel_copeiras(
            self.path, linhas, "2026-12-14", "Todos_os_setores", db_path=None
        )

        from openpyxl import load_workbook
        wb = load_workbook(self.path)
        self.assertEqual(wb.sheetnames, ["Mapa das Copeiras"])
        ws = wb["Mapa das Copeiras"]

        self.assertIn("COPEIRAS", ws["A1"].value)
        self.assertIn("DATA: 14/12/2026", ws["D2"].value)
        self.assertEqual(ws["A4"].value, "IDENTIFICAÇÃO")
        self.assertEqual(ws["A5"].value, "Leito")
        self.assertEqual(ws["F5"].value, "ALERGIA / INTOLERÂNCIA")

        valores = [
            str(c.value) for row in ws.iter_rows()
            for c in row if c.value not in (None, "")
        ]
        texto = " | ".join(valores)
        for trecho in (
            "INTERNOS", "CLÍNICA MÉDICA", "EXTERNOS", "OBSERVAÇÃO ADULTO",
            "Paciente de Teste", "72 anos", "Hipossódica",
            "Pastosa", "Alergia à proteína do leite",
            "Não oferecer leite", "Aceita frutas", "Suplemento hiperproteico",
            "Desjejum", "07:30", "Lanche", "15:00", "LEGENDA DO PREENCHIMENTO",
        ):
            self.assertIn(trecho, texto)

        linha_paciente = next(
            row for row in range(6, ws.max_row + 1)
            if ws.cell(row, 2).value == "Paciente de Teste"
        )
        self.assertIsNone(ws.cell(linha_paciente, 12).value)
        self.assertIsNone(ws.cell(linha_paciente, 17).value)
        self.assertEqual(ws.cell(linha_paciente, 4).value, "Pastosa")
        self.assertEqual(ws.cell(linha_paciente, 5).value, "Hipossódica")
        self.assertTrue(ws.cell(6, 1).font.bold)
        self.assertEqual(ws.cell(6, 1).alignment.horizontal, "center")
        self.assertTrue(ws.cell(linha_paciente, 6).fill.fgColor.rgb.endswith("F4CCCC"))
        self.assertIsNone(ws.print_title_rows)
        self.assertIsNone(ws.print_title_cols)
        self.assertEqual(ws.page_setup.orientation, "landscape")
        self.assertEqual(ws.page_setup.fitToWidth, 1)
        self.assertEqual(ws.page_setup.fitToHeight, 0)
        self.assertTrue(ws.sheet_properties.pageSetUpPr.fitToPage)
        self.assertTrue(any("A6:Q6" in str(r) for r in ws.merged_cells.ranges))
        self.assertIn("LEGENDA DO PREENCHIMENTO", str(ws.cell(ws.max_row, 1).value))

    def test_exportacao_distingue_agua_nao_informada_de_zero(self):
        linhas = mex._lista_suplementos_copeiras({
            "suplementos": [{
                "nome": "Fórmula sintética", "unidade": "mL",
                "preparacoes": [
                    {"refeicao": "desjejum", "dose": 100,
                     "agua_adicionada_ml": None, "agua_separada_ml": 0},
                    {"refeicao": "jantar", "dose": 100,
                     "agua_adicionada_ml": 0, "agua_separada_ml": None},
                ],
            }],
        })

        self.assertEqual(len(linhas), 2)
        desjejum = linhas[0][1]
        jantar = linhas[1][1]
        self.assertIn("água misturada não informada", desjejum)
        self.assertIn("água separada 0", desjejum)
        self.assertIn("água misturada 0", jantar)
        self.assertIn("água separada não informada", jantar)

    def test_caracteristicas_acima_de_tres_linhas_expandem_o_bloco_do_leito(self):
        from unittest import mock
        caracteristicas = [f"Característica extra {i}" for i in range(1, 7)]
        dados = {
            "leito": "20", "vago": False, "paciente": "Paciente com várias restrições",
            "idade": "72 anos", "dieta": "Pastosa",
            "caracteristicas": caracteristicas, "alergias": "", "aversoes": "",
            "preferencias": "", "suplementos": [], "acompanhante": "Não",
        }
        with mock.patch.object(mex, "_dados_linha_copeiras", return_value=dados):
            mex.exportar_excel_copeiras(
                self.path, [{"leito": leito("20"), "registro": registro()}],
                "2026-12-22", "Clínica Médica", db_path=None,
            )
        from openpyxl import load_workbook
        ws = load_workbook(self.path)["Mapa das Copeiras"]
        linha_inicio = next(
            row for row in range(6, ws.max_row + 1)
            if ws.cell(row, 2).value == "Paciente com várias restrições"
        )
        valores = [ws.cell(row, 5).value for row in range(linha_inicio, linha_inicio + 6)]
        self.assertEqual(valores, caracteristicas)
        self.assertIn(f"A{linha_inicio}:A{linha_inicio + 5}",
                      {str(intervalo) for intervalo in ws.merged_cells.ranges})

    def test_preparacoes_acima_de_tres_linhas_nao_sao_perdidas(self):
        reg = registro(
            suplementos=[{
                "nome": "Produto teste",
                "unidade": "g",
                "preparacoes": [
                    {"refeicao": nome, "dose": 10 + i, "horario": f"0{i + 6}:00"}
                    for i, nome in enumerate(
                        ("desjejum", "colacao", "almoco", "lanche", "jantar")
                    )
                ],
            }],
        )
        mex.exportar_excel_copeiras(
            self.path, [{"leito": leito("20"), "registro": reg}],
            "2026-12-14", "Clínica Médica", db_path=None,
        )
        from openpyxl import load_workbook
        ws = load_workbook(self.path)["Mapa das Copeiras"]
        linhas_produto = [
            row for row in range(6, ws.max_row + 1)
            if ws.cell(row, 9).value == "Produto teste"
        ]
        self.assertEqual(len(linhas_produto), 5)
        self.assertEqual(ws.cell(linhas_produto[-1], 10).value.split(" · ")[0], "Jantar")


    def test_alergia_e_recuperada_da_anamnese_estruturada_ate_a_data_do_mapa(self):
        import json
        import sqlite3

        db_path = os.path.join(self.tmp.name, "clinica.db")
        from contextlib import closing
        with closing(sqlite3.connect(db_path)) as conn:
            with conn:
                conn.execute(
                    "CREATE TABLE Consultas (id_consulta INTEGER PRIMARY KEY, id_paciente INTEGER, data_consulta TEXT)"
                )
                conn.execute(
                    "CREATE TABLE Consulta_Dados_Estruturados (id_consulta INTEGER PRIMARY KEY, anamnese_guiada_json TEXT)"
                )
                conn.execute("INSERT INTO Consultas VALUES (1, 55, '13/12/2026')")
                conn.execute(
                    "INSERT INTO Consulta_Dados_Estruturados VALUES (?, ?)",
                    (1, json.dumps({"alergias_intolerancias": "Alergia a ovo"}, ensure_ascii=False)),
                )
                conn.execute("INSERT INTO Consultas VALUES (2, 55, '15/12/2026')")
                conn.execute(
                    "INSERT INTO Consulta_Dados_Estruturados VALUES (?, ?)",
                    (2, json.dumps({"alergias_intolerancias": "Alergia futura"}, ensure_ascii=False)),
                )

        reg = registro(id_paciente=55)
        reg.pop("alergias_intolerancias", None)
        mex.exportar_excel_copeiras(
            self.path, [{"leito": leito("25"), "registro": reg}],
            "2026-12-14", "Clínica Médica", db_path=db_path,
        )
        from openpyxl import load_workbook
        ws = load_workbook(self.path)["Mapa das Copeiras"]
        linha = next(
            row for row in range(6, ws.max_row + 1)
            if ws.cell(row, 2).value == "Paciente de Teste"
        )
        self.assertEqual(ws.cell(linha, 6).value, "Alergia a ovo")

    def test_leitos_vazios_podem_ser_excluidos(self):
        linhas = [
            {"leito": leito("16"), "registro": registro()},
            {"leito": leito("17"), "registro": None},
        ]
        mex.exportar_excel_copeiras(
            self.path, linhas, "2026-12-14", "Clínica Médica",
            incluir_vagos=False, db_path=None,
        )
        from openpyxl import load_workbook
        wb = load_workbook(self.path)
        ws = wb["Mapa das Copeiras"]
        texto = " ".join(
            str(c.value) for row in ws.iter_rows() for c in row if c.value
        )
        self.assertIn("Paciente de Teste", texto)
        self.assertNotIn("— leito vago —", texto)
        self.assertEqual(wb.sheetnames, ["Mapa das Copeiras"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
