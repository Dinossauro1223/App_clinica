import os
import tempfile
import unittest

import mapa_export
import refeicoes_db as rdb


class TestExportacaoRefeicoesPDF(unittest.TestCase):
    def setUp(self):
        fd, self.db = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.addCleanup(lambda: os.path.exists(self.db) and os.remove(self.db))
        rdb.inicializar(self.db)

    def test_pdf_preserva_status_e_nao_converte_ausencia_em_nao_realizada(self):
        rdb.salvar_status_refeicao_paciente(
            self.db, id_paciente="paciente-1", id_episodio="episodio-1",
            data_refeicao="2026-12-09", refeicao="almoco", status="consumida",
            consumo_percentual=50, nome_paciente="Paciente Teste", leito="H01",
            setor="Clínica Médica",
        )
        linhas = mapa_export._linhas_refeicoes_orais_pdf(
            self.db,
            [{"leito": {"codigo": "H01"}, "registro": {
                "id_paciente": "paciente-1", "nome_paciente": "Paciente Teste",
                "via": "Oral",
            }}],
            "2026-12-09",
        )
        almoco = next(x for x in linhas if x["refeicao"] == "almoco")
        desjejum = next(x for x in linhas if x["refeicao"] == "desjejum")
        self.assertEqual(almoco["status"], "CONSUMIDA")
        self.assertEqual(almoco["consumo"], "50,0%")
        self.assertEqual(desjejum["status"], "PENDENTE / NAO INFORMADO")
        self.assertEqual(desjejum["oferta"], "NAO INFORMADO")
        self.assertEqual(len(linhas), 6)

    def test_pdf_do_mapa_anexa_folha_com_estados_e_pendencias(self):
        from fake_fpdf import FakePDF
        holder = {}
        def factory(**kwargs):
            holder["pdf"] = FakePDF(**kwargs)
            return holder["pdf"]
        with tempfile.TemporaryDirectory() as pasta:
            caminho = os.path.join(pasta, "mapa.pdf")
            rdb.salvar_status_refeicao_paciente(
                self.db, id_paciente="paciente-pdf", id_episodio="episodio-pdf",
                data_refeicao="2026-12-09", refeicao="almoco", status="consumida",
                consumo_percentual=50, nome_paciente="Paciente PDF", leito="H01",
                setor="Clínica Médica",
            )
            mapa_export.exportar_pdf(
                caminho,
                [{"leito": {"codigo": "H01", "setor": "Clínica médica",
                            "sigla_setor": "CM", "grupo_setor": "Internos"},
                  "registro": {"id_paciente": "paciente-pdf",
                               "nome_paciente": "Paciente PDF", "via": "Oral"}}],
                "2026-12-09", "Clínica médica", pdf_factory=factory, db_path=self.db,
            )
        textos = [x[3] for x in holder["pdf"].textos]
        self.assertIn("REGISTRO DIARIO DAS REFEICOES ORAIS", textos)
        self.assertIn("CONSUMIDA", textos)
        self.assertIn("PENDENTE / NAO INFORMADO", textos)

    def test_excel_cria_aba_com_estados_das_refeicoes(self):
        from openpyxl import load_workbook
        with tempfile.TemporaryDirectory() as pasta:
            caminho = os.path.join(pasta, "mapa.xlsx")
            rdb.salvar_status_refeicao_paciente(
                self.db, id_paciente="paciente-xlsx", id_episodio="episodio-xlsx",
                data_refeicao="2026-12-09", refeicao="almoco", status="consumida",
                consumo_percentual=75, nome_paciente="Paciente XLSX", leito="H03",
                setor="Clínica Médica",
            )
            mapa_export.exportar_excel(
                caminho,
                [{"leito": {"codigo": "H03", "setor": "Clínica médica",
                            "sigla_setor": "CM", "grupo_setor": "Internos"},
                  "registro": {"id_paciente": "paciente-xlsx",
                               "nome_paciente": "Paciente XLSX", "via": "Oral",
                               "data": "2026-12-09"}}],
                "2026-12-09", "Clínica médica", db_path=self.db,
            )
            wb = load_workbook(caminho)
            self.assertIn("Refeições orais", wb.sheetnames)
            ws = wb["Refeições orais"]
            valores = [str(c.value) for row in ws.iter_rows() for c in row if c.value is not None]
            self.assertIn("CONSUMIDA", valores)
            self.assertIn("PENDENTE / NAO INFORMADO", valores)
            self.assertIn("75,0%", valores)

    def test_pdf_nao_inclui_consistencia_oral_para_via_enteral(self):
        linhas = mapa_export._linhas_refeicoes_orais_pdf(
            self.db,
            [{"leito": {"codigo": "H02"}, "registro": {
                "id_paciente": "paciente-2", "nome_paciente": "Paciente Enteral",
                "via": "Enteral",
            }}],
            "2026-12-09",
        )
        self.assertEqual(linhas, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
