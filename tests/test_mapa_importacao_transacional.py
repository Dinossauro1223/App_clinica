# -*- coding: utf-8 -*-
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing

from mapa_importacao_transacional import (
    ImportacaoTransacionalError,
    importar_previa_transacional,
    chave_suplemento,
)


class TestImportacaoTransacional(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "destino.db")
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.executescript("""
                CREATE TABLE Mapa_Leitos (id_leito INTEGER PRIMARY KEY, id_setor INTEGER NOT NULL);
                CREATE TABLE Pacientes (
                    id_paciente INTEGER PRIMARY KEY AUTOINCREMENT,
                    nome TEXT NOT NULL, data_nascimento TEXT, sexo TEXT
                );
                CREATE TABLE Mapa_Registros (
                    id_registro INTEGER PRIMARY KEY AUTOINCREMENT,
                    data TEXT NOT NULL, id_leito INTEGER NOT NULL, id_paciente INTEGER,
                    nome_paciente TEXT NOT NULL, sexo TEXT, evolucao_json TEXT,
                    criado_em TEXT, atualizado_em TEXT, UNIQUE(data, id_leito)
                );
                CREATE TABLE Mapa_Registro_Suplementos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, id_registro INTEGER NOT NULL,
                    id_suplemento INTEGER, nome TEXT NOT NULL, modulo TEXT, qtd_dia REAL,
                    kcal_100 REAL, refeicoes_json TEXT, preparacoes_json TEXT
                );
                CREATE TABLE Mapa_Evolucao_Dados (
                    id_registro INTEGER PRIMARY KEY, dados_json TEXT NOT NULL,
                    criado_em TEXT NOT NULL, atualizado_em TEXT NOT NULL
                );
                CREATE TABLE Mapa_Suplementos (
                    id_suplemento INTEGER PRIMARY KEY, nome TEXT NOT NULL
                );
                INSERT INTO Mapa_Leitos VALUES (80, 8);
                INSERT INTO Mapa_Suplementos VALUES (5, 'Fórmula local');
            """)

    def tearDown(self):
        self.tmp.cleanup()

    def _previa(self, evolucao=None):
        registro = {
            "nome_paciente": "Paciente teste",
            "sexo": "F",
            "source_patient_id": "orig-77",
            "suplementos": [{
                "nome": "Fórmula teste", "modulo": "Suplementos",
                "qtd_dia": 4, "kcal_100": 100,
            }],
        }
        if evolucao is not None:
            registro["evolucao_json"] = evolucao
        return {
            "ready": True, "writes_performed": 0, "target_date": "2026-12-14",
            "metadata": {"source_date": "2026-12-13", "source_sector_name": "Clínica médica"},
            "items": [{
                "record": registro, "target_date": "2026-12-14",
                "target_bed_id": 80, "target_sector_id": 8, "source_record_id": "901",
            }],
        }

    def _maps(self):
        return ({"orig-77": {"acao": "criar"}},
                {chave_suplemento({"nome": "Fórmula teste", "modulo": "Suplementos"}): 5})

    def test_importa_em_transacao_com_backup_e_auditoria(self):
        pacientes, suplementos = self._maps()
        resultado = importar_previa_transacional(
            self.db, self._previa({"diagnostico": "texto"}), pacientes, suplementos, "nutricionista",
        )
        self.assertTrue(resultado["success"])
        self.assertTrue(os.path.isfile(resultado["backup_path"]))
        with closing(sqlite3.connect(self.db)) as conn, conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM Mapa_Registros").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM Pacientes").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM Mapa_Registro_Suplementos").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM Mapa_Evolucao_Dados").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM Mapa_Importacoes_XLSX").fetchone()[0], 1)

    def test_aborta_se_destino_ja_estiver_ocupado(self):
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute(
                "INSERT INTO Mapa_Registros (data, id_leito, nome_paciente) VALUES (?, ?, ?)",
                ("2026-12-14", 80, "Paciente já cadastrado"),
            )
        pacientes, suplementos = self._maps()
        with self.assertRaisesRegex(ImportacaoTransacionalError, "Já existe registro"):
            importar_previa_transacional(
                self.db, self._previa(), pacientes, suplementos, "nutricionista",
            )
        with closing(sqlite3.connect(self.db)) as conn, conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM Mapa_Registros").fetchone()[0], 1)

    def test_falha_no_meio_reverte_todos_os_registros(self):
        pacientes, suplementos = self._maps()
        with self.assertRaises(ImportacaoTransacionalError):
            importar_previa_transacional(
                self.db, self._previa(["estrutura", "invalida"]),
                pacientes, suplementos, "nutricionista",
            )
        with closing(sqlite3.connect(self.db)) as conn, conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM Mapa_Registros").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM Pacientes").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM Mapa_Registro_Suplementos").fetchone()[0], 0)
            # A tabela de auditoria é criada dentro da mesma transação. Se a
            # importação falhar, o rollback também desfaz sua criação.
            tabela_auditoria = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='Mapa_Importacoes_XLSX'"
            ).fetchone()
            self.assertIsNone(tabela_auditoria)

    def test_recusa_data_diferente_da_data_do_lote(self):
        previa = self._previa()
        previa["items"][0]["target_date"] = "2026-12-15"
        pacientes, suplementos = self._maps()
        with self.assertRaisesRegex(ImportacaoTransacionalError, "mesma data"):
            importar_previa_transacional(
                self.db, previa, pacientes, suplementos, "nutricionista",
            )

    def test_recusa_decisao_de_paciente_invalida_antes_do_backup(self):
        pacientes, suplementos = self._maps()
        pacientes["orig-77"] = {"acao": "associar", "id": 999}
        with self.assertRaisesRegex(ImportacaoTransacionalError, "criação"):
            importar_previa_transacional(
                self.db, self._previa(), pacientes, suplementos, "nutricionista",
            )
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "backups_importacao")))

    def test_snapshot_sem_vinculo_grava_id_suplemento_nulo(self):
        pacientes, suplementos = self._maps()
        suplementos[chave_suplemento({"nome": "Fórmula teste", "modulo": "Suplementos"})] = ""
        resultado = importar_previa_transacional(
            self.db, self._previa(), pacientes, suplementos, "nutricionista",
        )
        with closing(sqlite3.connect(self.db)) as conn, conn:
            valor = conn.execute(
                "SELECT id_suplemento FROM Mapa_Registro_Suplementos"
            ).fetchone()[0]
        self.assertIsNone(valor)
        self.assertTrue(os.path.isfile(resultado["backup_path"]))

    def test_exige_decisao_de_vinculo_de_paciente_e_suplemento(self):
        with self.assertRaisesRegex(ImportacaoTransacionalError, "paciente"):
            importar_previa_transacional(
                self.db, self._previa(), {}, self._maps()[1], "nutricionista",
            )
        with self.assertRaisesRegex(ImportacaoTransacionalError, "suplemento"):
            importar_previa_transacional(
                self.db, self._previa(), self._maps()[0], {}, "nutricionista",
            )


if __name__ == "__main__":
    unittest.main()
