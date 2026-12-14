# -*- coding: utf-8 -*-
"""Testes do contrato de intercâmbio XLSX do mapa."""
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from openpyxl import Workbook

import mapa_export
import mapa_import


class TestIntercambioMapaXLSX(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "mapa.xlsx")

    def tearDown(self):
        self.tmp.cleanup()

    def _pacote(self):
        return {
            "formato": "nutrilab.registro-leito",
            "versao": 1,
            "operacao": "copiar",
            "id_instancia": "instancia-teste",
            "origem": {
                "id_leito": 16, "data_registro": "2026-12-13",
                "data_mapa": "2026-12-13", "leito": "CM 16",
                "setor": "Clínica médica",
            },
            "registro": {
                "campos": {"nome_paciente": "Paciente Teste", "data": "2026-12-13"},
                "suplementos": [],
                "evolucao_json": None,
            },
        }

    def test_exportacao_adiciona_aba_tecnica_oculta_e_reimportavel(self):
        wb = Workbook()
        with patch.object(mapa_export.mdb, "exportar_registro_portavel",
                          return_value=json.dumps(self._pacote(), ensure_ascii=False)):
            mapa_export._adicionar_dados_portaveis(
                wb,
                [{"leito": {"id_leito": 16}, "registro": {"data": "2026-12-13"}}],
                "2026-12-13", "Clínica médica", "banco-teste.db",
            )
        wb.save(self.path)

        resultado = mapa_import.ler_pacote_xlsx(self.path)
        self.assertEqual(resultado["formato"], "nutrilab.mapa-xlsx")
        self.assertEqual(resultado["data_origem"], "2026-12-13")
        self.assertEqual(resultado["setor_origem"], "Clínica médica")
        self.assertEqual(len(resultado["registros"]), 1)
        self.assertEqual(resultado["registros"][0]["registro"]["campos"]["nome_paciente"],
                         "Paciente Teste")

    def test_exportacao_sem_banco_nao_inventa_payload(self):
        wb = Workbook()
        mapa_export._adicionar_dados_portaveis(
            wb, [{"leito": {"id_leito": 16}, "registro": {"data": "2026-12-13"}}],
            "2026-12-13", "Clínica médica", None,
        )
        self.assertNotIn("_NutriLab", wb.sheetnames)

    def test_rejeita_xlsx_sem_contrato_nutrilab(self):
        wb = Workbook()
        wb.save(self.path)
        with self.assertRaisesRegex(mapa_import.ErroImportacaoXLSX, "não contém os dados estruturados"):
            mapa_import.ler_pacote_xlsx(self.path)

    def test_rejeita_versao_incompativel(self):
        wb = Workbook()
        ws = wb.create_sheet("_NutriLab")
        ws.sheet_state = "veryHidden"
        ws.append(["formato", "nutrilab.mapa-xlsx"])
        ws.append(["versao", 999])
        ws.append(["data_mapa", "2026-12-13"])
        ws.append(["setor", "Clínica médica"])
        ws.append(["gerado_em", "2026-12-13T10:00:00-03:00"])
        wb.save(self.path)
        with self.assertRaisesRegex(mapa_import.ErroImportacaoXLSX, "Versão de intercâmbio"):
            mapa_import.ler_pacote_xlsx(self.path)

    def test_rejeita_registro_incompleto_ou_com_parte_ausente(self):
        wb = Workbook()
        ws = wb.create_sheet("_NutriLab")
        ws.sheet_state = "veryHidden"
        for linha in (
            ("formato", "nutrilab.mapa-xlsx"),
            ("versao", 1),
            ("data_mapa", "2026-12-13"),
            ("setor", "Clínica médica"),
            ("gerado_em", "2026-12-13T10:00:00-03:00"),
        ):
            ws.append(linha)
        ws.cell(7, 1, "registro")
        ws.cell(7, 2, "parte")
        ws.cell(7, 3, "total_partes")
        ws.cell(7, 4, "json")
        ws.append([1, 1, 2, json.dumps(self._pacote())])
        wb.save(self.path)
        with self.assertRaisesRegex(mapa_import.ErroImportacaoXLSX, "incompleto"):
            mapa_import.ler_pacote_xlsx(self.path)


if __name__ == "__main__":
    unittest.main()
