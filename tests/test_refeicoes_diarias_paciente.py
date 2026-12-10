"""Persistência das refeições diárias por paciente, sem dependência de leito."""
import os
import tempfile
import unittest
from contextlib import closing

import mapa_db as mdb


class TestRefeicoesDiariasPaciente(unittest.TestCase):
    def setUp(self):
        fd, self.db = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.addCleanup(lambda: os.path.exists(self.db) and os.remove(self.db))
        mdb.inicializar(self.db)
        with closing(mdb.conectar(self.db)) as c:
            self.paciente = c.execute(
                "INSERT INTO Pacientes(nome) VALUES(?)", ("Paciente A",)
            ).lastrowid
            self.homonimo = c.execute(
                "INSERT INTO Pacientes(nome) VALUES(?)", ("Paciente A",)
            ).lastrowid
            c.commit()

    def test_refeicao_unica_por_paciente_data_e_refeicao_apesar_de_transferencia(self):
        primeira = mdb.salvar_refeicao_paciente(
            self.db, self.paciente, "2026-12-10", "almoco",
            status="realizada", ofertada=True, id_setor=1, id_leito=10,
        )
        transferida = mdb.salvar_refeicao_paciente(
            self.db, self.paciente, "2026-12-10", "almoco",
            status="realizada", ofertada=True, consumo_percentual=50,
            id_setor=2, id_leito=20,
        )
        self.assertEqual(primeira["id"], transferida["id"])
        self.assertEqual(transferida["id_leito"], 20)
        self.assertEqual(transferida["consumo_percentual"], 50)
        self.assertEqual(len(mdb.listar_refeicoes_paciente(
            self.db, self.paciente, "2026-12-10", "2026-12-10"
        )), 1)

    def test_oferta_e_consumo_sao_campos_independentes(self):
        refeicao = mdb.salvar_refeicao_paciente(
            self.db, self.paciente, "2026-12-10", "jantar",
            status="realizada", ofertada=True,
        )
        self.assertEqual(refeicao["status"], "realizada")
        self.assertEqual(refeicao["ofertada"], 1)
        self.assertIsNone(refeicao["consumo_percentual"])

    def test_homonimos_nao_compartilham_registros_de_refeicao(self):
        mdb.salvar_refeicao_paciente(
            self.db, self.paciente, "2026-12-10", "desjejum", status="nao_ofertada"
        )
        self.assertEqual(mdb.listar_refeicoes_paciente(self.db, self.homonimo), [])
        self.assertEqual(
            mdb.listar_refeicoes_paciente(self.db, self.paciente)[0]["status"],
            "nao_ofertada",
        )

    def test_estados_legados_ausentes_permanecem_sem_registro(self):
        self.assertEqual(mdb.listar_refeicoes_paciente(self.db, self.paciente), [])
        for status in ("pendente", "nao_realizada", "nao_ofertada", "nao_aplicavel"):
            row = mdb.salvar_refeicao_paciente(
                self.db, self.paciente, "2026-12-10", "ceia", status=status
            )
            self.assertEqual(row["status"], status)

    def test_validacao_de_refeicao_status_e_consumo(self):
        with self.assertRaisesRegex(ValueError, "Refeição inválida"):
            mdb.salvar_refeicao_paciente(
                self.db, self.paciente, "2026-12-10", "cafe", status="realizada"
            )
        with self.assertRaisesRegex(ValueError, "Situação"):
            mdb.salvar_refeicao_paciente(
                self.db, self.paciente, "2026-12-10", "ceia", status="consumida"
            )
        with self.assertRaisesRegex(ValueError, "entre 0 e 100"):
            mdb.salvar_refeicao_paciente(
                self.db, self.paciente, "2026-12-10", "ceia",
                status="realizada", consumo_percentual=110,
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
