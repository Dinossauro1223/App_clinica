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
