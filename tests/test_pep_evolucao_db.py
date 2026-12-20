import os
import sqlite3
import tempfile
import unittest
from contextlib import closing

import db_migracoes
import pep_db
import pep_evolucao_db as evdb


class TestPepEvolucaoDB(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "pep.db")
        db_migracoes.aplicar_migracoes(self.db, backup=False)
        with closing(sqlite3.connect(self.db)) as c:
            c.execute("CREATE TABLE Pacientes (id_paciente INTEGER PRIMARY KEY, nome TEXT NOT NULL, data_nascimento TEXT, sexo TEXT)")
            c.execute("INSERT INTO Pacientes VALUES (1, 'Paciente Sintético', '01/01/1954', 'F')")
            c.commit()
        self.uid = pep_db.criar_usuario(self.db, "nutri", "Nutricionista Teste", "CRN-6 1234", "senha-forte-123")

    def tearDown(self):
        self.tmp.cleanup()

    def _nutri(self, crn_conferido=True):
        return evdb.cadastrar_membro(
            self.db, "Nutricionista Teste", "nutricionista", crn="CRN-6 1234",
            crn_conferido=crn_conferido, id_usuario=self.uid)

    def _intern(self):
        return evdb.cadastrar_membro(self.db, "Estagiário Teste", "estagiario")

    def _dados(self):
        return {
            "antropometria": {
                "data": "25/11/2026", "idade_anos": 72, "altura_m": 1.65, "altura_origem": "A",
                "peso_kg": 62, "peso_origem": "A", "imc_class": "Eutrofia"
            },
            "metas": {"kcal_dia": 1800, "proteina_g_dia": 78, "kcal_kg": 30, "proteina_g_kg": 1.3, "peso_referencia_kg": 60},
            "via": "Oral", "dva": False, "tno": "Regular",
            "dieta_oral": {"consistencia": "Branda", "caracteristicas": ["DM", "HAS"]},
            "observacoes": "Observação sintética", "conduta": "Conduta sintética"
        }

    def test_migracao_17_preserva_equipe_existente_e_admite_copeira(self):
        with tempfile.TemporaryDirectory() as pasta:
            banco_antigo = os.path.join(pasta, "pep-v16.db")
            db_migracoes.aplicar_migracoes(banco_antigo, alvo=16, backup=False)
            with closing(sqlite3.connect(banco_antigo)) as conn:
                conn.execute(
                    "INSERT INTO Pep_Equipe "
                    "(nome, funcao, crn, crn_conferido, id_usuario, ativo, criado_em) "
                    "VALUES ('Estagiário Legado', 'estagiario', NULL, 0, NULL, 1, '2026-12-01')"
                )
                membro = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
                conn.execute(
                    "INSERT INTO Pep_Rascunhos "
                    "(id_paciente, paciente_nome, data_evolucao, dados_json, id_elaborador, "
                    "status, criado_em, atualizado_em) "
                    "VALUES (1, 'Paciente Legado', '2026-12-01', '{}', ?, 'rascunho', "
                    "'2026-12-01T10:00:00', '2026-12-01T10:00:00')",
                    (membro,),
                )
                rascunho = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
                conn.execute(
                    "INSERT INTO Pep_Rascunho_Equipe (id_rascunho, id_membro, papel) "
                    "VALUES (?, ?, 'estagiario')",
                    (rascunho, membro),
                )
                conn.commit()

            db_migracoes.aplicar_migracoes(banco_antigo, backup=False)
            copeira = evdb.cadastrar_membro(banco_antigo, "Copeira Nova", "copeira")
            with closing(sqlite3.connect(banco_antigo)) as conn:
                equipe = conn.execute(
                    "SELECT nome, funcao FROM Pep_Equipe ORDER BY id_membro"
                ).fetchall()
                colaboracao = conn.execute(
                    "SELECT papel FROM Pep_Rascunho_Equipe WHERE id_rascunho=? AND id_membro=?",
                    (rascunho, membro),
                ).fetchone()
            self.assertIn(("Estagiário Legado", "estagiario"), equipe)
            self.assertIn(("Copeira Nova", "copeira"), equipe)
            self.assertEqual(colaboracao[0], "estagiario")
            self.assertGreater(copeira, membro)

    def test_cadastra_e_lista_equipe(self):
        nutri = self._nutri()
        est = self._intern()
        self.assertEqual(evdb.listar_equipe(self.db, "nutricionista")[0]["id_membro"], nutri)
        self.assertEqual(evdb.listar_equipe(self.db, "estagiario")[0]["id_membro"], est)

    def test_nutricionista_exige_crn_conferido_e_conta_vinculada(self):
        with self.assertRaises(ValueError):
            self._nutri(crn_conferido=False)
        with self.assertRaises(ValueError):
            evdb.cadastrar_membro(self.db, "Nutri", "nutricionista", crn="123", crn_conferido=True, id_usuario=self.uid)

    def test_copeira_pode_integrar_equipe_e_aparecer_na_evolucao(self):
        est = self._intern()
        self._nutri()
        copeira = evdb.cadastrar_membro(self.db, "Copeira Teste", "copeira")
        self.assertEqual(
            evdb.listar_equipe(self.db, "copeira")[0]["id_membro"], copeira
        )
        dados = self._dados() | {"copeiras": ["Copeira Teste"], "alergias_intolerancias": "Alergia a ovo."}
        rid = evdb.salvar_rascunho(
            self.db, 1, "25/11/2026", dados, est, colaboradores_ids=[copeira]
        )
        eid = evdb.fechar_rascunho(
            self.db, rid, self.uid, "senha-forte-123", confirmado=True
        )
        with closing(sqlite3.connect(self.db)) as c:
            texto = c.execute(
                "SELECT texto FROM Pep_Evolucoes WHERE id_evolucao=?", (eid,)
            ).fetchone()[0]
            equipe = c.execute(
                "SELECT papel, nome_snapshot FROM Pep_Evolucao_Equipe WHERE id_evolucao=?",
                (eid,),
            ).fetchall()
        self.assertIn("**Equipe de copa:** Copeira Teste.", texto)
        self.assertIn("**Alergias e intolerâncias:** Alergia a ovo.", texto)
        self.assertIn(("copeira", "Copeira Teste"), equipe)

    def test_estagiario_nao_pode_receber_conta_de_fechamento(self):
        with self.assertRaises(ValueError):
            evdb.cadastrar_membro(self.db, "Estagiário", "estagiario", id_usuario=self.uid)

    def test_salva_rascunho_com_historico_append_only(self):
        est = self._intern()
        rid = evdb.salvar_rascunho(self.db, 1, "25/11/2026", self._dados(), est)
        evdb.salvar_rascunho(self.db, 1, "25/11/2026", self._dados() | {"observacoes": "Atualizada"}, est, rid)
        self.assertEqual(len(evdb.historico_rascunho(self.db, rid)), 2)
        with closing(sqlite3.connect(self.db)) as c:
            with self.assertRaises(sqlite3.IntegrityError):
                c.execute("UPDATE Pep_Rascunho_Historico SET acao='alterada' WHERE id_rascunho=?", (rid,))
            c.rollback()

    def test_conduta_e_kdigo_persistem_em_rascunho_sem_antropometria(self):
        est = self._intern()
        dados = {
            "antropometria": {
                "data": "25/11/2026",
                "idade_anos": 72,
                "nao_realizada": True,
                "motivo_nao_realizada": "Instabilidade clínica",
            },
            "avaliacao_renal": {
                "referencia": "KDIGO 2024",
                "condicao_renal": "DRC",
                "estagio": "G3a",
            },
            "observacoes": "Observação clínica sintética",
            "conduta": "Manter acompanhamento nutricional.",
        }
        rid = evdb.salvar_rascunho(self.db, 1, "25/11/2026", dados, est)
        recuperado = evdb.obter_rascunho(self.db, rid)["dados"]
        self.assertEqual(recuperado["conduta"], dados["conduta"])
        self.assertEqual(recuperado["avaliacao_renal"], dados["avaliacao_renal"])
        self.assertEqual(
            recuperado["antropometria"]["motivo_nao_realizada"],
            "Instabilidade clínica",
        )

    def test_estagiario_nao_fecha_sem_autenticacao_nutricionista(self):
        est = self._intern()
        rid = evdb.salvar_rascunho(self.db, 1, "25/11/2026", self._dados(), est)
        with self.assertRaises(evdb.EvolucaoPEPError):
            evdb.fechar_rascunho(self.db, rid, self.uid, "senha-errada", confirmado=True)
        self.assertEqual(evdb.obter_rascunho(self.db, rid)["status"], "rascunho")

    def test_fechar_exige_confirmacao_explicita(self):
        est = self._intern()
        self._nutri()
        rid = evdb.salvar_rascunho(self.db, 1, "25/11/2026", self._dados(), est)
        with self.assertRaises(evdb.EvolucaoPEPError):
            evdb.fechar_rascunho(self.db, rid, self.uid, "senha-forte-123", confirmado=False)

    def test_fecha_e_grava_evolucao_estruturada_com_autoria(self):
        est = self._intern()
        self._nutri()
        rid = evdb.salvar_rascunho(self.db, 1, "25/11/2026", self._dados(), est)
        eid = evdb.fechar_rascunho(self.db, rid, self.uid, "senha-forte-123", confirmado=True)
        self.assertEqual(evdb.obter_rascunho(self.db, rid)["status"], "fechada")
        with closing(sqlite3.connect(self.db)) as c:
            row = c.execute(
                "SELECT E.paciente_nome, E.texto, E.assinante_nome, E.assinante_crn, M.elaborador_nome, M.fechada_em, M.dados_json "
                "FROM Pep_Evolucoes E JOIN Pep_Evolucao_Metadados M USING(id_evolucao) WHERE E.id_evolucao=?", (eid,)).fetchone()
            self.assertEqual(row[0], "Paciente Sintético")
            self.assertIn("**TNO:** Regular (75% de consumo estimado)", row[1])
            self.assertIn("**Observações:** Observação sintética.", row[1])
            self.assertEqual(row[2:5], ("Nutricionista Teste", "CRN-6 1234", "Estagiário Teste"))
            self.assertTrue(row[5])
            self.assertIn('"via": "Oral"', row[6])

    def test_evolucao_fechada_e_inalteravel(self):
        est = self._intern()
        self._nutri()
        rid = evdb.salvar_rascunho(self.db, 1, "25/11/2026", self._dados(), est)
        evdb.fechar_rascunho(self.db, rid, self.uid, "senha-forte-123", confirmado=True)
        with self.assertRaises(evdb.EvolucaoPEPError):
            evdb.salvar_rascunho(self.db, 1, "25/11/2026", self._dados(), est, rid)
        with closing(sqlite3.connect(self.db)) as c:
            with self.assertRaises(sqlite3.IntegrityError):
                c.execute("DELETE FROM Pep_Rascunhos WHERE id_rascunho=?", (rid,))

    def test_paciente_inexistente_e_data_invalida_sao_rejeitados(self):
        est = self._intern()
        with self.assertRaises(ValueError):
            evdb.salvar_rascunho(self.db, 99, "25/11/2026", self._dados(), est)
        with self.assertRaises(ValueError):
            evdb.salvar_rascunho(self.db, 1, "31/02/2026", self._dados(), est)


    def test_fecha_com_multiplos_estagiarios_e_nutricionistas(self):
        est1 = self._intern()
        est2 = evdb.cadastrar_membro(self.db, "Estagiária Colaboradora", "estagiario")
        uid2 = pep_db.criar_usuario(self.db, "nutri2", "Nutricionista Colaboradora", "CRN-6 4321", "outra-senha-123")
        nutri1 = self._nutri()
        nutri2 = evdb.cadastrar_membro(
            self.db, "Nutricionista Colaboradora", "nutricionista", crn="CRN-6 4321",
            crn_conferido=True, id_usuario=uid2)
        rid = evdb.salvar_rascunho(
            self.db, 1, "25/11/2026", self._dados(), est1,
            colaboradores_ids=[est2, nutri2])
        eid = evdb.fechar_rascunho(self.db, rid, self.uid, "senha-forte-123", confirmado=True)
        item = evdb.obter_rascunho(self.db, rid)
        self.assertEqual({x["id_membro"] for x in item["colaboradores"]}, {est1, est2, nutri2})
        with closing(sqlite3.connect(self.db)) as c:
            texto = c.execute("SELECT texto FROM Pep_Evolucoes WHERE id_evolucao=?", (eid,)).fetchone()[0]
            equipe = c.execute(
                "SELECT papel, nome_snapshot FROM Pep_Evolucao_Equipe WHERE id_evolucao=? ORDER BY papel, nome_snapshot",
                (eid,)).fetchall()
        self.assertIn("Estagiário Teste, Estagiária Colaboradora", texto)
        self.assertIn("Nutricionista Colaboradora — CRN-6 4321", texto)
        self.assertIn("Nutricionista Teste — CRN-6 1234", texto)
        self.assertEqual(len(equipe), 4)


if __name__ == "__main__":
    unittest.main()
