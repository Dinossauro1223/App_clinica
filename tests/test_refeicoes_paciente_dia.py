import os
import tempfile
import unittest

import refeicoes_db as rdb


class TestStatusDiarioRefeicoesPaciente(unittest.TestCase):
    def setUp(self):
        fd, self.db = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.addCleanup(lambda: os.path.exists(self.db) and os.remove(self.db))
        rdb.inicializar(self.db)

    def salvar(self, refeicao="desjejum", status="pendente", **kwargs):
        return rdb.salvar_status_refeicao_paciente(
            self.db, id_paciente="paciente-17", id_episodio="internacao-2026-12-09",
            data_refeicao="2026-12-09", refeicao=refeicao, status=status,
            nome_paciente="Paciente Teste", **kwargs
        )

    def test_seis_refeicoes_sao_individuais_e_ordenadas(self):
        for refeicao in reversed(rdb.REFEICOES):
            self.salvar(refeicao=refeicao, status="pendente")
        linhas = rdb.listar_status_refeicoes_paciente(
            self.db, "paciente-17", "2026-12-09", "internacao-2026-12-09"
        )
        self.assertEqual([x["refeicao"] for x in linhas], list(rdb.REFEICOES))
        self.assertTrue(all(x["status"] == "pendente" for x in linhas))

    def test_oferta_consumo_e_nao_oferta_nao_sao_equivalentes(self):
        ofertada = self.salvar("desjejum", "ofertada")
        consumida = self.salvar("almoco", "consumida", consumo_percentual=50)
        nao_ofertada = self.salvar("jantar", "nao_ofertada")
        self.assertEqual(ofertada["oferta_confirmada"], 1)
        self.assertIsNone(ofertada["consumo_percentual"])
        self.assertEqual(consumida["oferta_confirmada"], 1)
        self.assertEqual(consumida["consumo_percentual"], 50)
        self.assertEqual(nao_ofertada["oferta_confirmada"], 0)

    def test_alteracao_preserva_auditoria_e_nao_duplica_registro(self):
        self.salvar("desjejum", "ofertada", usuario_registro="Copa")
        self.salvar("desjejum", "consumida", consumo_percentual=80, usuario_registro="Copa")
        linhas = rdb.listar_status_refeicoes_paciente(
            self.db, "paciente-17", "2026-12-09", "internacao-2026-12-09"
        )
        historico = rdb.historico_status_refeicoes_paciente(
            self.db, "paciente-17", "2026-12-09", "internacao-2026-12-09"
        )
        self.assertEqual(len(linhas), 1)
        self.assertEqual(linhas[0]["status"], "consumida")
        self.assertEqual(len(historico), 2)
        self.assertIn('"status": "ofertada"', historico[1]["antes_json"])

    def test_repetir_estado_identico_nao_cria_auditoria_falsa(self):
        self.salvar("desjejum", "ofertada")
        self.salvar("desjejum", "ofertada")
        historico = rdb.historico_status_refeicoes_paciente(
            self.db, "paciente-17", "2026-12-09", "internacao-2026-12-09"
        )
        self.assertEqual(len(historico), 1)

    def test_episodios_diferentes_nao_compartilham_registros(self):
        self.salvar("desjejum", "ofertada")
        rdb.salvar_status_refeicao_paciente(
            self.db, id_paciente="paciente-17", id_episodio="readmissao-2026-12-09",
            data_refeicao="2026-12-09", refeicao="desjejum", status="nao_ofertada",
            nome_paciente="Paciente Teste",
        )
        primeira = rdb.listar_status_refeicoes_paciente(
            self.db, "paciente-17", "2026-12-09", "internacao-2026-12-09"
        )
        segunda = rdb.listar_status_refeicoes_paciente(
            self.db, "paciente-17", "2026-12-09", "readmissao-2026-12-09"
        )
        self.assertEqual(primeira[0]["status"], "ofertada")
        self.assertEqual(segunda[0]["status"], "nao_ofertada")

    def test_rejeita_percentual_invalido_e_paciente_sem_id(self):
        with self.assertRaises(ValueError):
            self.salvar("almoco", "consumida", consumo_percentual=120)
        with self.assertRaises(ValueError):
            rdb.salvar_status_refeicao_paciente(
                self.db, id_paciente="", data_refeicao="2026-12-09",
                refeicao="almoco", status="consumida", nome_paciente="Homônimo",
            )

    def test_relatorio_preserva_estados_e_nao_converte_ausencia_em_zero(self):
        self.salvar("desjejum", "ofertada", setor="Clínica Médica")
        self.salvar("almoco", "consumida", consumo_percentual=50, setor="Clínica Médica")
        self.salvar("jantar", "nao_ofertada", setor="Clínica Médica")
        linhas = rdb.listar_status_refeicoes_periodo(
            self.db, "2026-12-09", "2026-12-09", setor="Clínica Médica"
        )
        resumo = rdb.resumo_status_refeicoes_periodo(
            self.db, "2026-12-09", "2026-12-09", setor="Clínica Médica"
        )
        self.assertEqual(len(linhas), 3)
        self.assertEqual(resumo["total_registros"], 3)
        self.assertEqual(resumo["por_situacao"]["ofertada"], 1)
        self.assertEqual(resumo["por_situacao"]["consumida"], 1)
        self.assertEqual(resumo["por_situacao"]["nao_ofertada"], 1)
        self.assertNotIn("ceia", resumo["por_refeicao"])
        self.assertIn("Ausência de registro", resumo["observacao"])
        filtrado = rdb.listar_status_refeicoes_periodo(
            self.db, "2026-12-09", "2026-12-09",
            setor="Clínica Médica", refeicao="almoco", status="consumida"
        )
        self.assertEqual(len(filtrado), 1)
        self.assertEqual(filtrado[0]["consumo_percentual"], 50)

    def test_relatorio_rejeita_intervalo_invertido(self):
        with self.assertRaises(ValueError):
            rdb.listar_status_refeicoes_periodo(
                self.db, "2026-12-10", "2026-12-09"
            )

    def test_permanencia_exige_intervalo_temporal_coerente(self):
        r = rdb.salvar_permanencia_paciente(
            self.db, id_paciente="paciente-17", id_episodio="internacao-1",
            inicio_em="2026-12-09T11:30:00-03:00",
            fim_em="2026-12-09T16:00:00-03:00",
            nome_paciente="Paciente Teste",
        )
        self.assertEqual(r["inicio_em"], "2026-12-09T11:30:00-03:00")
        self.assertEqual(r["fim_em"], "2026-12-09T16:00:00-03:00")
        with self.assertRaises(ValueError):
            rdb.salvar_permanencia_paciente(
                self.db, id_paciente="paciente-17", id_episodio="internacao-1",
                inicio_em="2026-12-09T16:00:00-03:00",
                fim_em="2026-12-09T11:30:00-03:00",
                nome_paciente="Paciente Teste",
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
