"""Valida o conjunto de leitos fictícios e o importador do pacote de demonstração."""
import tempfile
import unittest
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
        setor_demo, importados, _resumo = importar(self.db, date(2026, 12, 1))
        self.assertEqual(len(importados), 6)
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

    def test_importador_nao_substitui_registro_nao_demonstrativo(self):
        dados = ler_exemplo()
        setor_demo, importados = importar(self.db, date(2026, 12, 1))
        setores = mdb.listar_setores(self.db, apenas_ativos=False)
        id_setor = next(x["id_setor"] for x in setores if x["nome"] == setor_demo)
        leitos = mdb.listar_leitos(self.db, id_setor, apenas_ativos=False)
        primeiro = leitos[0]
        mdb.salvar_registro(self.db, {
            "data": "2026-12-02", "id_leito": primeiro["id_leito"],
            "nome_paciente": "Paciente real de teste",
        })
        with self.assertRaisesRegex(ValueError, "não é demonstrativo"):
            importar(self.db, date(2026, 12, 2))
        registro = mdb.obter_registro(self.db, "2026-12-02", primeiro["id_leito"])
        self.assertEqual(registro["nome_paciente"], "Paciente real de teste")


if __name__ == "__main__":
    unittest.main(verbosity=2)
