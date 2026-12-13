# -*- coding: utf-8 -*-
"""Contratos do layout institucional do Mapa (PDF e XLSX)."""
import os
import sys
import tempfile
import unittest
import zipfile
from datetime import datetime
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

import mapa_export as mex
from fake_fpdf import FakePDF


def leito(codigo="16", sigla="CM"):
    return {"codigo": codigo, "setor": "Clínica médica", "sigla_setor": sigla,
            "grupo_setor": "Internos"}


def registro(**extra):
    base = {
        "nome_paciente": "Paciente Exemplo", "acompanhante": 1, "sexo": "F", "cor": "B",
        "idade_anos": 67, "idade_meses": 0, "aj_cm": 50.3, "pp_cm": 19.8, "pb_cm": 21.9,
        "aj_origem": "A", "pp_origem": "I", "pb_origem": "A",
        "altura_cm": 156.0, "altura_origem": "E", "peso_kg": 66.6, "peso_origem": "A",
        "imc": 27.0, "imc_class": "Sobrepeso", "data": "2026-11-20",
        "data_reavaliacao": "2026-11-27", "via": "Enteral", "dm": 1, "has": 1,
        "laxativa": 1, "constipante": 0, "drc": 1, "consistencia": "Pastosa",
        "obs_sim": "Mamão, aveia", "obs_nao": "Leite", "fi_estado": "P",
        "fi_freq": 1, "fi_dias_ausente": None,
        "nrs2002_json": '{"completo": true, "escore": 4, "grau": "risco"}',
        "nrs2002_classificacao": "risco", "condicoes": "drc",
        "suplementos": [{"nome": "Trophic Soya 1,5", "qtd_dia": 200,
                         "unidade": "mL", "refeicoes": ["desjejum", "almoco"]}],
        "meta_kcal": 1998, "meta_proteina_g": 79.92,
    }
    base.update(extra)
    return base


class TestContratoTextoMapa(unittest.TestCase):
    def test_identificacao_leito_e_acompanhante(self):
        t = mex.textos_linha(leito(), registro())
        self.assertEqual(t["leito"], "CM 16")
        self.assertEqual(t["acomp"], "X")

    def test_paciente_em_um_bloco_com_antropometria_e_metas(self):
        t = mex.textos_linha(leito(), registro())
        p = t["paciente"]
        self.assertIsInstance(p, str)
        self.assertIn("Paciente Exemplo", p.splitlines()[0])
        self.assertIn("20/11/2026", p)
        self.assertIn("AJ: 50,3 cm — Aferida", p)
        self.assertIn("PP: 19,8 cm — Referida", p)
        self.assertIn("PB: 21,9 cm — Aferida", p)
        self.assertIn("Altura: 156 cm — Estimada", p)
        self.assertIn("Peso: 66,6 kg — Aferida", p)
        self.assertIn("IMC: 27 kg/m² (Sobrepeso)", p)
        self.assertIn("Meta de energia: 1.998 kcal/dia", p)
        self.assertIn("Meta proteica: 79,9 g/dia", p)
        self.assertIn("1,2 g/kg/dia", p)

    def test_antropometria_aferida_mantem_medidas_auxiliares(self):
        t = mex.textos_linha(leito(), registro(altura_origem="R", peso_origem="R"))
        p = t["paciente"]
        self.assertIn("AJ: 50,3 cm", p)
        self.assertIn("PP: 19,8 cm", p)
        self.assertIn("PB: 21,9 cm", p)
        self.assertIn("origem não diferenciada", p)

    def test_consistencia_e_caracteristicas_em_colunas_marcaveis(self):
        t = mex.textos_linha(leito(), registro())
        self.assertEqual(t["consistencias"], {"LV": "", "BR": "", "PAS": "X",
                                             "LÍQ. PAS": "", "LÍQ.": ""})
        self.assertEqual(
            {k: t[k] for k in ("carac_dm", "carac_has", "carac_lax", "carac_con", "carac_drc", "carac_itu")},
            {"carac_dm": "X", "carac_has": "X", "carac_lax": "X",
             "carac_con": "", "carac_drc": "X", "carac_itu": ""})
        self.assertNotIn("carac", t)

    def test_fi_suplementos_preferencias_diagnosticos(self):
        t = mex.textos_linha(leito(), registro())
        self.assertEqual(t["fi"], "Presente · 1x/dia")
        self.assertIn("Trophic Soya 1,5", t["supl"])
        self.assertIn("Desjejum", t["supl"])
        self.assertIn("Almoço", t["supl"])
        self.assertIn("Prefere consumir: Mamão, aveia", t["preferencias"])
        self.assertIn("Não gosta de consumir: Leite", t["preferencias"])
        self.assertIn("Doença renal crônica", t["diagnosticos"])

    def test_reavaliacao_usa_classificacao_nrs_e_data_antropometria(self):
        # NRS 3-4: sete dias após a última antropometria; não usa data manual antiga.
        with patch("nrs2002.ler_intervalos", return_value={
            "triagem_negativa": 30, "sem_risco": 30, "risco": 7, "alto_risco": 7
        }):
            t = mex.textos_linha(leito(), registro(data="2026-11-20", data_reavaliacao="2026-12-31"))
        self.assertEqual(t["reav"], "27/11/2026")

    def test_reavaliacao_interpreta_rotulo_salvo_quando_json_nao_tem_grau(self):
        reg = registro(nrs2002_json='{"completo": true, "escore": 4}',
                       nrs2002_classificacao="4 pontos — Risco nutricional")
        with patch("nrs2002.ler_intervalos", return_value={
            "triagem_negativa": 30, "sem_risco": 30, "risco": 7, "alto_risco": 7
        }):
            t = mex.textos_linha(leito(), reg)
        self.assertEqual(t["reav"], "27/11/2026")

    def test_leito_vago_tem_campos_vazios(self):
        t = mex.textos_linha(leito(), None)
        self.assertEqual(t["acomp"], "")
        self.assertIsNone(t["paciente"])
        self.assertEqual(t["consistencias"]["PAS"], "")


class TestExportacaoXLSX(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "mapa.xlsx")

    def tearDown(self):
        self.tmp.cleanup()

    def test_cabecalho_hierarquico_estilos_e_conteudo(self):
        mex.exportar_excel(self.path, [{"leito": leito(), "registro": registro()},
                                       {"leito": leito("17"), "registro": None}],
                           "2026-11-24", "Clínica médica")
        from openpyxl import load_workbook
        wb = load_workbook(self.path)
        ws = wb.active
        self.assertEqual(ws["A1"].value, "SETOR DE NUTRIÇÃO")
        self.assertTrue(any("MAPA NUTRICIONAL" in str(c.value) and "CLÍNICA MÉDICA" in str(c.value)
                            for row in ws.iter_rows(min_row=2, max_row=3) for c in row))
        self.assertTrue(any("IMPRESSO EM" in str(c.value)
                            for row in ws.iter_rows(min_row=1, max_row=3) for c in row))
        cabecalhos = [str(c.value) for row in ws.iter_rows() for c in row if c.value]
        for titulo in ("CARACTERÍSTICA", "CONSISTÊNCIA", "DM", "HAS", "LAX", "CON", "DRC", "ITU",
                       "LV", "BR", "PAS", "LÍQ. PAS", "LÍQ.", "VIA ALM.",
                       "PREFERÊNCIAS", "DIAGNÓSTICOS"):
            self.assertIn(titulo, cabecalhos)
        texto = " ".join(str(c.value) for row in ws.iter_rows() for c in row if c.value)
        for trecho in ("Paciente Exemplo", "AJ: 50,3 cm — Aferida", "IMC: 27 kg/m²",
                       "Meta de energia: 1.998 kcal/dia", "Meta proteica: 79,9 g/dia",
                       "Trophic Soya 1,5", "Mamão", "Doença renal crônica"):
            self.assertIn(trecho, texto)
        self.assertTrue(ws.sheet_properties.pageSetUpPr.fitToPage)
        self.assertEqual(ws.page_setup.orientation, "landscape")
        self.assertEqual(ws.page_setup.fitToWidth, 2)
        self.assertEqual(ws.print_title_cols.replace("$", ""), "A:E")
        self.assertGreater(ws.row_dimensions[6].height, 66)

    def test_exportacao_historica_pode_excluir_leitos_vazios_sem_perder_dados(self):
        mex.exportar_excel(
            self.path,
            [{"leito": leito(), "registro": registro()},
             {"leito": leito("17"), "registro": None}],
            "2026-11-24", "Clínica médica", incluir_vagos=False,
        )
        from openpyxl import load_workbook
        ws = load_workbook(self.path).active
        self.assertEqual(ws.max_row, 6)
        texto = " ".join(str(cell.value) for row in ws.iter_rows() for cell in row if cell.value)
        self.assertIn("Paciente Exemplo", texto)
        self.assertNotIn("CM 17", texto)

    def test_suplementacao_colorida_apenas_quando_preenchida(self):
        mex.exportar_excel(self.path, [{"leito": leito(), "registro": registro()},
                                       {"leito": leito("17"), "registro": None}],
                           "2026-11-24", "Clínica médica")
        from openpyxl import load_workbook
        ws = load_workbook(self.path).active
        # Localiza a coluna pelo cabeçalho, sem acoplar o teste à posição física.
        cab = {str(c.value): c.column for row in ws.iter_rows(min_row=1, max_row=5) for c in row if c.value}
        col = cab["SUPLEMENTAÇÃO / DIETA ENTERAL"]
        celulas = [ws.cell(r, col) for r in range(6, ws.max_row + 1)]
        preenchida = next(c for c in celulas if c.value)
        vazia = next(c for c in celulas if not c.value)
        self.assertEqual(preenchida.fill.fgColor.rgb[-6:], "E58A36")
        self.assertEqual(vazia.fill.fgColor.rgb[-6:], "E58A36")
        self.assertEqual(preenchida.font.color.rgb[-6:], "0F3D2E")
        self.assertEqual(preenchida.alignment.horizontal, "center")
        self.assertEqual(ws["A4"].fill.fgColor.rgb[-6:], "0F3D2E")
        self.assertEqual(ws["A4"].font.color.rgb[-6:], "FFFFFF")
        self.assertEqual(ws.cell(4, col).fill.fgColor.rgb[-6:], "E58A36")
        self.assertEqual(ws.cell(4, col).font.color.rgb[-6:], "FFFFFF")
        paciente_coluna = next(c.column for row in ws.iter_rows(min_row=1, max_row=5)
                               for c in row if c.value == "PACIENTE")
        self.assertEqual(ws.cell(6, paciente_coluna).alignment.horizontal, "left")
        self.assertEqual(ws.cell(6, 1).alignment.horizontal, "center")


class TestExportacaoPDF(unittest.TestCase):
    def test_pdf_usa_paleta_institucional_e_alinhamento_por_coluna(self):
        tmp = tempfile.TemporaryDirectory()
        try:
            path = os.path.join(tmp.name, "mapa.pdf")
            holder = {}
            def factory(**kwargs):
                holder["pdf"] = FakePDF(**kwargs)
                return holder["pdf"]
            mex.exportar_pdf(
                path, [{"leito": leito(), "registro": registro()}],
                "2026-11-24", "Clínica médica", pdf_factory=factory,
            )
            pdf = holder["pdf"]
            cor_verde = (15, 61, 46)
            cor_branca = (255, 255, 255)
            self.assertIn(("SETOR DE NUTRICAO", cor_verde),
                          [(item[3], item[4]) for item in pdf.textos])
            self.assertTrue(any(item[3] == "SUPLEMENTOS" and item[4] == cor_branca
                                for item in pdf.textos))
            self.assertTrue(any(item[3].startswith("Trophic Soya") and item[4] == cor_verde
                                for item in pdf.textos))
        finally:
            tmp.cleanup()

    def test_pdf_contem_cabecalho_hierarquico_e_campos_clinicos(self):
        tmp = tempfile.TemporaryDirectory()
        try:
            path = os.path.join(tmp.name, "mapa.pdf")
            holder = {}
            def factory(**kwargs):
                holder["pdf"] = FakePDF(**kwargs)
                return holder["pdf"]
            mex.exportar_pdf(path, [{"leito": leito(), "registro": registro()}],
                             "2026-11-24", "Clínica médica", pdf_factory=factory)
            pdf = holder["pdf"]
            textos = [x[3] for x in pdf.textos]
            for trecho in ("SETOR DE NUTRICAO", "MAPA NUTRICIONAL", "CLÍNICA MÉDICA",
                           "DATA DO MAPA", "CARACTERÍSTICA", "CONSISTÊNCIA",
                           "VIA ALM.", "PREFERÊNCIAS", "DIAGNÓSTICOS",
                           "AJ: 50,3", "Trophic Soya 1,5", "g/kg/dia"):
                self.assertTrue(any(trecho in x for x in textos), trecho)
            self.assertGreater(os.path.getsize(path), 1000)
        finally:
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main(verbosity=2)
