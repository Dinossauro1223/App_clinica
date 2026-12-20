# -*- coding: utf-8 -*-
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing

from openpyxl import Workbook, load_workbook

from pep_intercambio_xlsx import (
    SHEET_NAME, anexar_documentos_pep, carregar_documentos_pep,
    coletar_documentos_pep,
)
import mapa_intercambio_xlsx as intercambio
import db_migracoes
import pep_db
import pep_evolucao_db as pep_evdb
from mapa_importacao_transacional import (
    ImportacaoTransacionalError, _validar_previa,
)


class TestPepIntercambioXlsx(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "pep.db")
        self.xlsx = os.path.join(self.tmp.name, "pep.xlsx")
        self._criar_banco()

    def tearDown(self):
        # sqlite3.Connection.__exit__ faz commit/rollback, mas não fecha o handle.
        self._setup_conn.close()
        self.tmp.cleanup()

    def _criar_banco(self):
        self._setup_conn = sqlite3.connect(self.db)
        with self._setup_conn as conn:
            conn.executescript("""
                CREATE TABLE Pep_Config (chave TEXT PRIMARY KEY, valor TEXT NOT NULL);
                CREATE TABLE Pep_Equipe (
                    id_membro INTEGER PRIMARY KEY, nome TEXT, funcao TEXT, crn TEXT
                );
                CREATE TABLE Pep_Evolucoes (
                    id_evolucao INTEGER PRIMARY KEY, id_paciente INTEGER,
                    paciente_nome TEXT, data_evolucao TEXT, cabecalho_json TEXT,
                    texto TEXT, id_usuario INTEGER, assinante_nome TEXT,
                    assinante_crn TEXT, criada_em TEXT, adendo_de INTEGER
                );
                CREATE TABLE Pep_Evolucao_Metadados (
                    id_evolucao INTEGER PRIMARY KEY, id_elaborador INTEGER,
                    elaborador_nome TEXT, fechada_em TEXT, dados_json TEXT,
                    confirmacao_json TEXT
                );
                CREATE TABLE Pep_Evolucao_Equipe (
                    id_evolucao INTEGER, id_membro INTEGER, papel TEXT,
                    nome_snapshot TEXT, crn_snapshot TEXT
                );
                CREATE TABLE Pep_Rascunhos (
                    id_rascunho INTEGER PRIMARY KEY, id_paciente INTEGER,
                    paciente_nome TEXT, data_evolucao TEXT, dados_json TEXT,
                    id_elaborador INTEGER, status TEXT, criado_em TEXT,
                    atualizado_em TEXT, id_evolucao INTEGER, fechado_em TEXT,
                    fechado_por INTEGER
                );
                CREATE TABLE Pep_Rascunho_Equipe (
                    id_rascunho INTEGER, id_membro INTEGER, papel TEXT
                );
                CREATE TABLE Pep_Rascunho_Historico (
                    id_historico INTEGER PRIMARY KEY, id_rascunho INTEGER,
                    id_autor INTEGER, acao TEXT, snapshot_json TEXT, criado_em TEXT
                );
            """)
            conn.execute("INSERT INTO Pep_Equipe VALUES (4, 'Nutricionista A', 'nutricionista', 'CRN-6 1234')")
            conn.execute(
                "INSERT INTO Pep_Evolucoes VALUES "
                "(91, 700, 'Paciente Teste', '15/12/2026', '{}', 'Evolução assinada íntegra', "
                "12, 'Nutricionista A', 'CRN-6 1234', '2026-12-15T10:00:00', NULL)"
            )
            conn.execute(
                "INSERT INTO Pep_Evolucao_Metadados VALUES "
                "(91, 4, 'Nutricionista A', '2026-12-15T10:00:00', '{\"dados\":1}', '{\"confirmado\":true}')"
            )
            conn.execute(
                "INSERT INTO Pep_Evolucao_Equipe VALUES "
                "(91, 4, 'nutricionista', 'Nutricionista A', 'CRN-6 1234')"
            )
            conn.execute(
                "INSERT INTO Pep_Rascunhos VALUES "
                "(31, 700, 'Paciente Teste', '15/12/2026', '{\"rascunho\":true}', "
                "4, 'em_revisao', '2026-12-15T08:00:00', '2026-12-15T09:00:00', "
                "NULL, NULL, NULL)"
            )
            conn.execute("INSERT INTO Pep_Rascunho_Equipe VALUES (31, 4, 'nutricionista')")
            conn.execute(
                "INSERT INTO Pep_Rascunho_Historico VALUES "
                "(51, 31, 4, 'revisado', '{\"versao\":2}', '2026-12-15T09:00:00')"
            )
            conn.execute(
                "INSERT INTO Pep_Evolucoes VALUES "
                "(92, 700, 'Paciente Teste', '2026-12-14', '{}', 'Dia anterior', "
                "12, 'Nutricionista A', 'CRN-6 1234', '2026-12-14T10:00:00', NULL)"
            )
        conn.close()

    def test_exporta_assinados_rascunhos_e_historico_sem_credenciais(self):
        payload = coletar_documentos_pep(self.db, [700, 700, None], "2026-12-15")
        repetido = coletar_documentos_pep(self.db, [700], "2026-12-15")
        self.assertTrue(payload["source_instance_id"])
        self.assertEqual(payload["source_instance_id"], repetido["source_instance_id"])
        self.assertEqual(len(payload["patients"]), 1)
        paciente = payload["patients"][0]
        self.assertEqual(paciente["source_patient_id"], "700")
        self.assertEqual(len(paciente["signed_evolutions"]), 1)
        evolucao = paciente["signed_evolutions"][0]
        self.assertEqual(evolucao["id_evolucao"], 91)
        self.assertEqual(evolucao["texto"], "Evolução assinada íntegra")
        self.assertEqual(evolucao["assinante_nome"], "Nutricionista A")
        self.assertNotIn("id_usuario", evolucao)
        self.assertEqual(evolucao["metadados_fechamento"]["confirmacao_json"], '{"confirmado":true}')
        self.assertEqual(evolucao["equipe_snapshot"][0]["nome_snapshot"], "Nutricionista A")
        self.assertEqual(len(paciente["drafts"]), 1)
        rascunho = paciente["drafts"][0]
        self.assertEqual(rascunho["status"], "em_revisao")
        self.assertEqual(rascunho["historico"][0]["acao"], "revisado")
        self.assertEqual(rascunho["equipe"][0]["nome"], "Nutricionista A")
        self.assertNotIn("fechado_por", rascunho)

    def test_pacote_pep_fica_em_aba_separada_oculta_e_suporta_fragmentos(self):
        payload = coletar_documentos_pep(self.db, [700], "2026-12-15")
        payload["observacao_longa"] = "avaliação clínica — " * 4000
        wb = Workbook()
        anexar_documentos_pep(wb, payload)
        self.assertEqual(wb[SHEET_NAME].sheet_state, "veryHidden")
        wb.save(self.xlsx)
        recuperado = carregar_documentos_pep(self.xlsx)
        self.assertEqual(recuperado, payload)

    def test_banco_sem_modulo_pep_produz_pacote_vazio(self):
        path = os.path.join(self.tmp.name, "sem_pep.db")
        sqlite3.connect(path).close()
        payload = coletar_documentos_pep(path, [700], "2026-12-15")
        self.assertEqual(payload["patients"], [])

    def test_banco_com_pep_parcial_nao_e_tratado_como_sem_documentos(self):
        path = os.path.join(self.tmp.name, "pep_parcial.db")
        with closing(sqlite3.connect(path)) as conn:
            conn.execute("CREATE TABLE Pep_Evolucoes (id_evolucao INTEGER PRIMARY KEY)")
            conn.commit()
        with self.assertRaisesRegex(intercambio.InterchangeError, "esquema documental está incompleto"):
            coletar_documentos_pep(path, [700], "2026-12-15")

    def test_migracao_cria_arquivo_pep_de_origem_imutavel(self):
        path = os.path.join(self.tmp.name, "pep_arquivo.db")
        with closing(sqlite3.connect(path)) as conn:
            conn.execute(
                "CREATE TABLE Pacientes (id_paciente INTEGER PRIMARY KEY, nome TEXT NOT NULL)"
            )
            conn.execute("INSERT INTO Pacientes VALUES (700, 'Paciente de teste')")
            conn.commit()
        db_migracoes.aplicar_migracoes(path, backup=False)
        with closing(sqlite3.connect(path)) as conn, conn:
            tabelas = {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )}
            self.assertIn("Pep_Documentos_Origem", tabelas)
            migracao_pep = next(m for m in db_migracoes.MIGRACOES if m.versao == 17)
            self.assertEqual(migracao_pep.nome, "pep_equipe_copeiras")
            self.assertIsNone(migracao_pep.down)
            conn.execute(
                "INSERT INTO Pep_Documentos_Origem "
                "(id_paciente, source_system, source_instance_id, source_patient_id, "
                "source_document_id, tipo_documento, data_origem, importado_em, importado_por, "
                "fingerprint, conteudo_json, metadados_origem_json) "
                "VALUES (700, 'nutrilab.map', 'instalacao-teste', '700', '55', 'evolucao_assinada', "
                "'2026-12-15', '2026-12-15T10:00:00', 'teste', 'fp-55', '{}', '{}')"
            )
            with self.assertRaisesRegex(sqlite3.IntegrityError, "imutável"):
                conn.execute("UPDATE Pep_Documentos_Origem SET conteudo_json='{}'")
            with self.assertRaisesRegex(sqlite3.IntegrityError, "imutável"):
                conn.execute("DELETE FROM Pep_Documentos_Origem")

    def test_integracao_com_schema_real_migrado_preserva_evolucao_e_rascunho(self):
        path = os.path.join(self.tmp.name, "pep_real.db")
        db_migracoes.aplicar_migracoes(path, backup=False)
        with closing(sqlite3.connect(path)) as conn:
            conn.execute(
                "CREATE TABLE Pacientes (id_paciente INTEGER PRIMARY KEY, nome TEXT NOT NULL, "
                "data_nascimento TEXT, sexo TEXT)"
            )
            conn.execute(
                "INSERT INTO Pacientes VALUES (700, 'Paciente Sintético Real', '01/01/1954', 'F')"
            )
            conn.commit()
        uid = pep_db.criar_usuario(
            path, "nutri_real", "Nutricionista Real", "CRN-6 1234", "senha-forte-123"
        )
        estagiario = pep_evdb.cadastrar_membro(path, "Estagiário Real", "estagiario")
        pep_evdb.cadastrar_membro(
            path, "Nutricionista Real", "nutricionista", crn="CRN-6 1234",
            crn_conferido=True, id_usuario=uid,
        )
        dados = {
            "antropometria": {"data": "15/12/2026", "idade_anos": 72, "peso_kg": 62, "peso_origem": "A", "altura_m": 1.65, "altura_origem": "A", "imc_class": "Eutrofia"},
            "metas": {"kcal_dia": 1800, "kcal_kg": 29.0, "proteina_g_dia": 78, "proteina_g_kg": 1.26},
            "via": "Oral", "tno": "Boa", "dva": False,
            "observacoes": "Observação clínica sintética",
            "conduta": "Manter acompanhamento nutricional.",
        }
        rid = pep_evdb.salvar_rascunho(
            path, 700, "15/12/2026", dados, estagiario
        )
        pep_evdb.fechar_rascunho(
            path, rid, uid, "senha-forte-123", confirmado=True
        )
        payload = coletar_documentos_pep(path, [700], "2026-12-15")
        paciente = payload["patients"][0]
        self.assertEqual(len(paciente["signed_evolutions"]), 1)
        self.assertEqual(len(paciente["drafts"]), 1)
        self.assertEqual(paciente["signed_evolutions"][0]["data_evolucao"], "2026-12-15")
        self.assertEqual(paciente["drafts"][0]["status"], "fechada")
        self.assertEqual(paciente["drafts"][0]["historico"][-1]["acao"], "fechado")

    def test_previa_detecta_documentos_pep_e_nao_permite_perda_silenciosa(self):
        wb = Workbook()
        linhas = [{
            "leito": {"id_leito": 16, "id_setor": 2, "codigo": "16",
                      "setor": "Clínica médica"},
            "registro": {"id_registro": 901, "data": "2026-12-15",
                         "id_paciente": 700, "nome_paciente": "Paciente Teste"},
        }]
        intercambio.anexar_payload_portatil(wb, linhas, "2026-12-15", "Clínica médica")
        pep = coletar_documentos_pep(self.db, [700], "2026-12-15")
        anexar_documentos_pep(wb, pep)
        wb.save(self.xlsx)
        previa = intercambio.gerar_previa_importacao(
            self.xlsx, "2026-12-16", mapa_setores={"2": 8}, mapa_leitos={"16": 80}
        )
        self.assertTrue(previa["ready"])
        self.assertEqual(len(previa["pep_documents"]["patients"]), 1)
        self.assertFalse(any("documentos PEP" in item for item in previa["pending"]))

    def test_transacao_exige_mapeamento_explicito_para_paciente_com_documentos_pep(self):
        previa = {
            "ready": True, "writes_performed": 0,
            "pep_documents": {"patients": [{
                "signed_evolutions": [{"id_evolucao": 91}], "drafts": []
            }]},
        }
        with self.assertRaisesRegex(ImportacaoTransacionalError, "paciente"):
            _validar_previa(None, previa, {}, {})



    def test_checksum_do_pacote_pep_detecta_alteracao_no_xlsx(self):
        wb = Workbook()
        linhas = [{
            "leito": {"id_leito": 16, "id_setor": 2, "codigo": "16",
                      "setor": "Clínica médica"},
            "registro": {"id_registro": 901, "data": "2026-12-15",
                         "id_paciente": 700, "nome_paciente": "Paciente Teste"},
        }]
        intercambio.anexar_payload_portatil(wb, linhas, "2026-12-15", "Clínica médica")
        pep = coletar_documentos_pep(self.db, [700], "2026-12-15")
        anexar_documentos_pep(wb, pep)
        wb.save(self.xlsx)

        previa = intercambio.carregar_payload_portatil(self.xlsx)
        checksum = previa["metadata"].get("pep_payload_sha256")
        self.assertRegex(checksum or "", r"^[0-9a-f]{64}$")

        editado = load_workbook(self.xlsx)
        fragmento = editado[SHEET_NAME]["B2"].value
        original = '"source_date":"2026-12-15"'
        alterado = '"source_date":"2026-12-16"'
        self.assertIn(original, fragmento)
        editado[SHEET_NAME]["B2"] = fragmento.replace(original, alterado, 1)
        editado.save(self.xlsx)
        with self.assertRaisesRegex(intercambio.InterchangeError, "checksum"):
            intercambio.carregar_payload_portatil(self.xlsx)

    def test_recusa_aba_pep_removida_apos_manifesto_registra_la(self):
        wb = Workbook()
        linhas = [{
            "leito": {"id_leito": 16, "id_setor": 2, "codigo": "16",
                      "setor": "Clínica médica"},
            "registro": {"id_registro": 901, "data": "2026-12-15",
                         "id_paciente": 700, "nome_paciente": "Paciente Teste"},
        }]
        intercambio.anexar_payload_portatil(wb, linhas, "2026-12-15", "Clínica médica")
        anexar_documentos_pep(wb, coletar_documentos_pep(self.db, [700], "2026-12-15"))
        del wb[SHEET_NAME]
        wb.save(self.xlsx)
        with self.assertRaisesRegex(intercambio.InterchangeError, "aba de documentos PEP"):
            intercambio.carregar_payload_portatil(self.xlsx)

if __name__ == "__main__":
    unittest.main()
