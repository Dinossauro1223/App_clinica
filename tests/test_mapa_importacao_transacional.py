# -*- coding: utf-8 -*-
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing

import pep_db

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
                CREATE TABLE Pep_Documentos_Origem (
                    id_documento_origem INTEGER PRIMARY KEY AUTOINCREMENT,
                    id_paciente INTEGER NOT NULL, source_system TEXT NOT NULL,
                    source_instance_id TEXT NOT NULL, source_patient_id TEXT NOT NULL,
                    source_document_id TEXT NOT NULL,
                    tipo_documento TEXT NOT NULL, data_origem TEXT NOT NULL,
                    source_exported_at TEXT, importado_em TEXT NOT NULL,
                    importado_por TEXT NOT NULL, fingerprint TEXT NOT NULL UNIQUE,
                    conteudo_json TEXT NOT NULL, metadados_origem_json TEXT NOT NULL
                );
                CREATE TABLE Pep_Config (chave TEXT PRIMARY KEY, valor TEXT NOT NULL);
                CREATE TABLE Pep_Usuarios (id_usuario INTEGER PRIMARY KEY);
                CREATE TABLE Pep_Evolucoes (id_evolucao INTEGER PRIMARY KEY, id_paciente INTEGER);
                CREATE TABLE Pep_Rascunhos (id_rascunho INTEGER PRIMARY KEY, id_paciente INTEGER);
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

    def test_importa_pep_como_documento_de_origem_sem_assinatura_local(self):
        pacientes, suplementos = self._maps()
        previa = self._previa()
        previa["metadata"]["schema"] = "nutrilab.map"
        previa["metadata"]["exported_at"] = "2026-12-15T10:00:00-03:00"
        previa["pep_documents"] = {
            "source_instance_id": "instalacao-origem-77",
            "patients": [{
            "source_patient_id": "orig-77",
            "signed_evolutions": [{
                "id_evolucao": 44, "id_paciente": "orig-77", "data_evolucao": "2026-12-13",
                "assinante_nome": "Nutricionista de origem", "assinante_crn": "CRN-6 1234",
                "texto": "Evolução assinada na instalação de origem",
                "metadados_fechamento": {"confirmacao_json": json.dumps({"confirmado": True})},
                "equipe_snapshot": [{"id_membro": 9, "nome_snapshot": "Estagiário de origem"}],
                "adendo_de": None,
            }],
            "drafts": [{
                "id_rascunho": 51, "data_evolucao": "13/12/2026", "status": "em_revisao",
                "historico": [{"id_historico": 7, "acao": "revisado", "snapshot_json": "{}"}],
            }],
        }]}
        resultado = importar_previa_transacional(
            self.db, previa, pacientes, suplementos, "nutricionista local",
        )
        self.assertEqual(resultado["summary"]["pep_documents_archived"], 2)
        with closing(sqlite3.connect(self.db)) as conn, conn:
            rows = conn.execute(
                "SELECT id_paciente, tipo_documento, source_document_id, conteudo_json "
                "FROM Pep_Documentos_Origem ORDER BY id_documento_origem"
            ).fetchall()
            self.assertEqual([(r[0], r[1], r[2]) for r in rows], [
                (1, "evolucao_assinada", "44"), (1, "rascunho", "51")
            ])
            evolucao = json.loads(rows[0][3])
            self.assertEqual(evolucao["assinante_nome"], "Nutricionista de origem")
            self.assertEqual(json.loads(evolucao["metadados_fechamento"]["confirmacao_json"]), {"confirmado": True})
            rascunho = json.loads(rows[1][3])
            self.assertEqual(rascunho["historico"][0]["acao"], "revisado")
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM Pep_Evolucoes").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM Pep_Rascunhos").fetchone()[0], 0)
        documentos = pep_db.listar_documentos_origem(self.db, 1)
        self.assertEqual(len(documentos), 2)
        self.assertTrue(all(item["origem_externa"] for item in documentos))
        self.assertTrue(all(item["assinatura_local"] is False for item in documentos))
        self.assertEqual(documentos[0]["conteudo"]["assinante_nome"], "Nutricionista de origem")

    def test_reexportacao_nao_duplica_documento_pep_e_importa_outro_dia(self):
        pacientes, suplementos = self._maps()
        primeira = self._previa()
        primeira["metadata"].update({
            "schema": "nutrilab.map",
            "exported_at": "2026-12-15T10:00:00-03:00",
        })
        primeira["pep_documents"] = {
            "source_instance_id": "instalacao-origem-77",
            "patients": [{
                "source_patient_id": "orig-77",
                "signed_evolutions": [{
                    "id_evolucao": 44,
                    "data_evolucao": "2026-12-13",
                    "paciente_nome": "Paciente origem",
                    "texto": "Evolução assinada e imutável",
                }],
                "drafts": [],
            }],
        }
        importar_previa_transacional(
            self.db, primeira, pacientes, suplementos, "nutricionista local",
        )

        segunda = json.loads(json.dumps(primeira))
        segunda["target_date"] = "2026-12-15"
        segunda["items"][0]["target_date"] = "2026-12-15"
        segunda["metadata"]["exported_at"] = "2026-12-16T08:30:00-03:00"
        resultado = importar_previa_transacional(
            self.db, segunda, pacientes, suplementos, "nutricionista local",
        )
        self.assertEqual(resultado["summary"]["records_imported"], 1)
        self.assertEqual(resultado["summary"]["pep_documents_archived"], 0)
        self.assertEqual(resultado["summary"]["pep_documents_already_archived"], 1)

        with closing(sqlite3.connect(self.db)) as conn, conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM Mapa_Registros").fetchone()[0], 2)
            ids_pacientes_mapa = {row[0] for row in conn.execute("SELECT DISTINCT id_paciente FROM Mapa_Registros")}
            id_paciente_pep = conn.execute("SELECT DISTINCT id_paciente FROM Pep_Documentos_Origem").fetchone()[0]
            self.assertEqual(ids_pacientes_mapa, {id_paciente_pep})
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM Pacientes").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM Pep_Documentos_Origem").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM Mapa_Importacoes_XLSX").fetchone()[0], 2)

    def test_documento_pep_existente_nao_pode_ser_reatribuido_a_outro_paciente(self):
        pacientes, suplementos = self._maps()
        primeira = self._previa()
        primeira["metadata"]["schema"] = "nutrilab.map"
        primeira["pep_documents"] = {
            "source_instance_id": "instalacao-origem-88",
            "patients": [{
                "source_patient_id": "orig-77",
                "signed_evolutions": [{
                    "id_evolucao": 45,
                    "data_evolucao": "2026-12-13",
                    "paciente_nome": "Paciente origem",
                    "texto": "Documento assinado",
                }],
                "drafts": [],
            }],
        }
        importar_previa_transacional(
            self.db, primeira, pacientes, suplementos, "nutricionista local",
        )
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute(
                "INSERT INTO Pacientes (nome, data_nascimento, sexo) VALUES (?, ?, ?)",
                ("Outro paciente", None, None),
            )

        segunda = json.loads(json.dumps(primeira))
        segunda["target_date"] = "2026-12-15"
        segunda["items"][0]["target_date"] = "2026-12-15"
        with self.assertRaisesRegex(
            ImportacaoTransacionalError, "A reatribuição do documento de origem não é permitida"
        ):
            importar_previa_transacional(
                self.db, segunda, {**pacientes, "orig-77": 2}, suplementos, "nutricionista local",
            )
        with closing(sqlite3.connect(self.db)) as conn, conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM Mapa_Registros").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM Pep_Documentos_Origem").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM Mapa_Importacoes_XLSX").fetchone()[0], 1)

    def test_falha_ao_arquivar_pep_reverte_mapa_paciente_e_documentos(self):
        pacientes, suplementos = self._maps()
        previa = self._previa()
        previa["pep_documents"] = {
            "source_instance_id": "instalacao-origem-77",
            "patients": [{
                "source_patient_id": "orig-77",
                "signed_evolutions": [{
                    "id_evolucao": 44, "data_evolucao": "2026-12-13", "texto": "Evolução",
                }],
                "drafts": [],
            }],
        }
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute(
                "CREATE TRIGGER falha_arquivo_pep BEFORE INSERT ON Pep_Documentos_Origem "
                "BEGIN SELECT RAISE(ABORT, 'falha de teste no arquivo PEP'); END"
            )
        with self.assertRaisesRegex(sqlite3.IntegrityError, "falha de teste"):
            importar_previa_transacional(
                self.db, previa, pacientes, suplementos, "nutricionista local",
            )
        with closing(sqlite3.connect(self.db)) as conn, conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM Mapa_Registros").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM Pacientes").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM Pep_Documentos_Origem").fetchone()[0], 0)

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


    def test_importa_no_esquema_real_do_mapa_db(self):
        import mapa_db

        db_real = os.path.join(self.tmp.name, "mapa_real.db")
        mapa_db.inicializar(db_real)
        with closing(mapa_db.conectar(db_real)) as conn:
            leito = conn.execute(
                "SELECT id_leito, id_setor FROM Mapa_Leitos ORDER BY id_leito LIMIT 1"
            ).fetchone()
            suplemento_local = conn.execute(
                "SELECT id_suplemento FROM Mapa_Suplementos ORDER BY id_suplemento LIMIT 1"
            ).fetchone()
        self.assertIsNotNone(leito)
        self.assertIsNotNone(suplemento_local)

        suplemento = {
            "nome": "Fórmula teste", "modulo": "Suplementos",
            "qtd_dia": 4, "kcal_100": 100,
            "refeicoes": [{"nome": "Desjejum", "quantidade": 1}],
            "preparacoes": [{"nome": "Preparo", "quantidade": 1}],
            "fabricante_snapshot": "Fabricante da origem",
            "apresentacao_snapshot": "Lata 400 g",
            "preco_embalagem_snapshot": 72.5,
            "emb_qtd_snapshot": 400,
            "emb_un_snapshot": "g",
            "fonte_ficha_snapshot": "Ficha oficial",
            "url_ficha_snapshot": "https://example.org/ficha.pdf",
            "consultado_em_snapshot": "2026-12-10",
            "versao_ficha_snapshot": "Rev. 1",
            "preco_fonte_snapshot": "Nota fiscal 123",
            "preco_vigente_em_snapshot": "2026-12-01",
        }
        registro = {
            "nome_paciente": "Paciente integração",
            "sexo": "F",
            "peso_kg": 61.5,
            "nrs2002_json": '{"pontuacao": 3}',
            "avaliacao_json": '{"resultado": "moderado"}',
            "pediatria_oms_json": '{"curva": "OMS"}',
            "escalas_visita_json": '{"bristol": 4}',
            "caracteristicas_json": '["drc"]',
            "source_patient_id": "orig-integracao",
            "suplementos": [suplemento],
            "evolucao_json": {"diagnostico": "Evolução integral"},
        }
        previa = {
            "ready": True, "writes_performed": 0, "target_date": "2026-12-14",
            "metadata": {"source_date": "2026-12-13", "source_sector_name": "Teste"},
            "items": [{
                "record": registro, "target_date": "2026-12-14",
                "target_bed_id": leito["id_leito"],
                "target_sector_id": leito["id_setor"],
                "source_record_id": "orig-registro",
            }],
        }
        chave = chave_suplemento(suplemento)
        resultado = importar_previa_transacional(
            db_real, previa,
            {"orig-integracao": {"acao": "criar"}},
            {chave: suplemento_local["id_suplemento"]},
            "teste de integração",
        )
        self.assertTrue(resultado["success"])
        with closing(mapa_db.conectar(db_real)) as conn:
            salvo = conn.execute(
                "SELECT * FROM Mapa_Registros WHERE id_registro=?",
                (resultado["record_ids"][0],),
            ).fetchone()
            suplemento_salvo = conn.execute(
                "SELECT * FROM Mapa_Registro_Suplementos WHERE id_registro=?",
                (resultado["record_ids"][0],),
            ).fetchone()
            evolucao_salva = conn.execute(
                "SELECT dados_json FROM Mapa_Evolucao_Dados WHERE id_registro=?",
                (resultado["record_ids"][0],),
            ).fetchone()
            fk_violations = conn.execute("PRAGMA foreign_key_check").fetchall()
        self.assertEqual(salvo["peso_kg"], 61.5)
        self.assertEqual(salvo["nrs2002_json"], '{"pontuacao": 3}')
        self.assertEqual(salvo["avaliacao_json"], '{"resultado": "moderado"}')
        self.assertEqual(salvo["pediatria_oms_json"], '{"curva": "OMS"}')
        self.assertEqual(salvo["escalas_visita_json"], '{"bristol": 4}')
        self.assertEqual(salvo["caracteristicas_json"], '["drc"]')
        self.assertEqual(suplemento_salvo["id_suplemento"], suplemento_local["id_suplemento"])
        self.assertEqual(suplemento_salvo["refeicoes_json"], '[{"nome": "Desjejum", "quantidade": 1}]')
        self.assertEqual(suplemento_salvo["preparacoes_json"], '[{"nome": "Preparo", "quantidade": 1}]')
        self.assertEqual(suplemento_salvo["fabricante_snapshot"], "Fabricante da origem")
        self.assertEqual(suplemento_salvo["apresentacao_snapshot"], "Lata 400 g")
        self.assertEqual(suplemento_salvo["preco_embalagem_snapshot"], 72.5)
        self.assertEqual(suplemento_salvo["emb_qtd_snapshot"], 400)
        self.assertEqual(suplemento_salvo["emb_un_snapshot"], "g")
        self.assertEqual(suplemento_salvo["fonte_ficha_snapshot"], "Ficha oficial")
        self.assertEqual(suplemento_salvo["url_ficha_snapshot"], "https://example.org/ficha.pdf")
        self.assertEqual(suplemento_salvo["consultado_em_snapshot"], "2026-12-10")
        self.assertEqual(suplemento_salvo["versao_ficha_snapshot"], "Rev. 1")
        self.assertEqual(suplemento_salvo["preco_fonte_snapshot"], "Nota fiscal 123")
        self.assertEqual(suplemento_salvo["preco_vigente_em_snapshot"], "2026-12-01")
        self.assertEqual(
            json.loads(evolucao_salva["dados_json"]),
            {"diagnostico": "Evolução integral"},
        )
        self.assertEqual(fk_violations, [])


    def test_reverte_lote_se_linhas_novas_gerarem_violacao_referencial(self):
        import mapa_db

        db_real = os.path.join(self.tmp.name, "mapa_fk.db")
        mapa_db.inicializar(db_real)
        with closing(mapa_db.conectar(db_real)) as conn:
            leito = conn.execute(
                "SELECT id_leito, id_setor FROM Mapa_Leitos ORDER BY id_leito LIMIT 1"
            ).fetchone()
            suplemento_local = conn.execute(
                "SELECT id_suplemento FROM Mapa_Suplementos ORDER BY id_suplemento LIMIT 1"
            ).fetchone()
            conn.execute("""
                CREATE TRIGGER teste_gera_orfao_apos_insert
                AFTER INSERT ON Mapa_Registros
                BEGIN
                    DELETE FROM Mapa_Registros WHERE id_registro=NEW.id_registro;
                END
            """)
            conn.commit()

        suplemento = {"nome": "Fórmula teste", "modulo": "Suplementos"}
        previa = {
            "ready": True, "writes_performed": 0, "target_date": "2026-12-14",
            "metadata": {"source_sector_name": "Teste"},
            "items": [{
                "record": {
                    "nome_paciente": "Paciente integridade",
                    "source_patient_id": "orig-fk",
                    "suplementos": [suplemento],
                    "evolucao_json": {"diagnostico": "Teste de integridade"},
                },
                "target_date": "2026-12-14",
                "target_bed_id": leito["id_leito"],
                "target_sector_id": leito["id_setor"],
            }],
        }
        with self.assertRaisesRegex(ImportacaoTransacionalError, "integridade referencial"):
            importar_previa_transacional(
                db_real, previa, {"orig-fk": {"acao": "criar"}},
                {chave_suplemento(suplemento): suplemento_local["id_suplemento"]},
                "teste de integridade",
            )

        with closing(mapa_db.conectar(db_real)) as conn:
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM Mapa_Registros").fetchone()[0], 0
            )
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM Pacientes WHERE nome='Paciente integridade'").fetchone()[0], 0
            )
            auditoria = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='Mapa_Importacoes_XLSX'"
            ).fetchone()
            self.assertIsNone(auditoria)

if __name__ == "__main__":
    unittest.main()
