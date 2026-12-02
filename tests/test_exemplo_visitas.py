"""Valida a linha do tempo fictícia e as altas do pacote de demonstração."""
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import mapa_db as mdb
from exemplo_visitas.importar_exemplo import importar, ler_exemplo


class TestExemploVisitas(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name) / "clinica.db")
        mdb.inicializar(self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def test_arquivo_tem_seis_pacientes_identificados_como_demo(self):
        dados = ler_exemplo()
        self.assertEqual(len(dados["leitos"]), 6)
        self.assertEqual(dados["duracao_dias"], 5)
        self.assertEqual(sum(1 for x in dados["leitos"] if x.get("alta_dia")), 2)
        self.assertTrue(all(
            str(x["nome_paciente"]).startswith("DEMONSTRAÇÃO")
            for x in dados["leitos"]
        ))
        self.assertIn("NÃO UTILIZAR EM ATENDIMENTO", dados["setor"])

    def test_importador_cria_setor_isolado_sem_substituir_setores_reais(self):
        setor_real = mdb.criar_setor(self.db, "Clínica real preservada")
        leito_real = mdb.criar_leito(self.db, setor_real, "01")
        setor_demo, importados, resumo = importar(self.db, date(2026, 12, 1))
        self.assertEqual(len(importados), 6)
        self.assertEqual(resumo["dias"], 5)
        self.assertEqual(resumo["registros_diarios"], 23)
        self.assertEqual(setor_demo, "DEMONSTRAÇÃO — NÃO UTILIZAR EM ATENDIMENTO")

        setores = mdb.listar_setores(self.db, apenas_ativos=False)
        nomes = {x["nome"] for x in setores}
        self.assertIn("Clínica real preservada", nomes)
        self.assertIn(setor_demo, nomes)
        registros = mdb.mapa_do_dia(self.db, "2026-12-01")
        demonstracao = [x for x in registros if x["leito"]["setor"] == setor_demo]
        self.assertEqual(len(demonstracao), 6)
        self.assertTrue(all(
            x["registro"]["nome_paciente"].startswith("DEMONSTRAÇÃO")
            for x in demonstracao
        ))
        self.assertIsNone(mdb.obter_registro(self.db, "2026-12-01", leito_real))

    def test_importa_varios_dias_preserva_paciente_e_registra_altas(self):
        setor_demo, importados, resumo = importar(self.db, date(2026, 12, 1), dias=5)
        self.assertEqual(len(importados), 6)
        self.assertEqual(resumo["registros_diarios"], 25)
        self.assertEqual(resumo["altas"], [("EX-02", "2026-12-03"), ("EX-04", "2026-12-02")])

        setores = mdb.listar_setores(self.db, apenas_ativos=False)
        id_setor = next(x["id_setor"] for x in setores if x["nome"] == setor_demo)
        leitos = {x["codigo"]: x["id_leito"] for x in mdb.listar_leitos(self.db, id_setor, apenas_ativos=False)}
        with closing(sqlite3.connect(self.db)) as conn:
            for codigo, total_dias, dia_alta in (
                ("EX-01", 5, None), ("EX-02", 2, "2026-12-03"), ("EX-04", 1, "2026-12-02")
            ):
                rows = conn.execute(
                    "SELECT data,id_paciente,alta_em FROM Mapa_Registros WHERE id_leito=? ORDER BY data",
                    (leitos[codigo],),
                ).fetchall()
                self.assertEqual(len(rows), total_dias)
                self.assertEqual(len({r[1] for r in rows}), 1)
                if dia_alta:
                    self.assertTrue(rows[-1][2].startswith(dia_alta))

        mapa_dia_2 = mdb.mapa_do_dia(self.db, "2026-12-02", id_setor)
        self.assertEqual(sum(1 for x in mapa_dia_2 if x["registro"]), 5)
        self.assertNotIn("EX-04", {x["leito"]["codigo"] for x in mapa_dia_2 if x["registro"]})
        mapa_dia_3 = mdb.mapa_do_dia(self.db, "2026-12-03", id_setor)
        ativos_dia_3 = {x["leito"]["codigo"] for x in mapa_dia_3 if x["registro"]}
        self.assertNotIn("EX-04", ativos_dia_3)
        self.assertNotIn("EX-02", ativos_dia_3)
        self.assertEqual(len(ativos_dia_3), 4)
        mapa_dia_4 = mdb.mapa_do_dia(self.db, "2026-12-04", id_setor)
        ativos_dia_4 = {x["leito"]["codigo"] for x in mapa_dia_4 if x["registro"]}
        self.assertNotIn("EX-02", ativos_dia_4)
        self.assertNotIn("EX-04", ativos_dia_4)
        self.assertIn("EX-01", ativos_dia_4)
        altas = mdb.resumo_altas(self.db, 2026, 12, id_setor)
        self.assertEqual([(x["data"], x["total"]) for x in altas],
                         [("2026-12-02", 1), ("2026-12-03", 1)])

    def test_preflight_impede_importacao_parcial_ao_encontrar_registro_real(self):
        setor_demo, _, _ = importar(self.db, date(2026, 12, 1), dias=5)
        id_setor = next(x["id_setor"] for x in mdb.listar_setores(self.db, apenas_ativos=False)
                        if x["nome"] == setor_demo)
        leito = next(x for x in mdb.listar_leitos(self.db, id_setor, apenas_ativos=False)
                     if x["codigo"] == "EX-01")
        antes = mdb.obter_registro(self.db, "2026-12-01", leito["id_leito"])["obs_sim"]
        mdb.salvar_registro(self.db, {
            "data": "2026-12-05", "id_leito": leito["id_leito"],
            "nome_paciente": "Paciente real de teste",
        })
        with self.assertRaisesRegex(ValueError, "sem gravar registros"):
            importar(self.db, date(2026, 12, 1), dias=5)
        self.assertEqual(mdb.obter_registro(self.db, "2026-12-01", leito["id_leito"])["obs_sim"], antes)
        self.assertEqual(mdb.obter_registro(self.db, "2026-12-05", leito["id_leito"])["nome_paciente"],
                         "Paciente real de teste")

    def test_importador_nao_substitui_registro_nao_demonstrativo(self):
        setor_demo, _importados, _resumo = importar(self.db, date(2026, 12, 1))
        setores = mdb.listar_setores(self.db, apenas_ativos=False)
        id_setor = next(x["id_setor"] for x in setores if x["nome"] == setor_demo)
        leitos = mdb.listar_leitos(self.db, id_setor, apenas_ativos=False)
        primeiro = next(x for x in leitos if x["codigo"] == "EX-01")
        mdb.salvar_registro(self.db, {
            "data": "2026-12-02", "id_leito": primeiro["id_leito"],
            "nome_paciente": "Paciente real de teste",
        })
        with self.assertRaisesRegex(ValueError, "sem gravar registros"):
            importar(self.db, date(2026, 12, 2))
        registro = mdb.obter_registro(self.db, "2026-12-02", primeiro["id_leito"])
        self.assertEqual(registro["nome_paciente"], "Paciente real de teste")


if __name__ == "__main__":
    unittest.main(verbosity=2)
