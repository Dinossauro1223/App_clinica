"""Testes da instalação automática do catálogo TBCA local e opcional."""
import csv
from contextlib import closing
import gzip
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

import gestao_alimentar_db as ga


class TestTBCANativa(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.raiz = Path(self.tmp.name)
        self.db = str(self.raiz / "clinica.db")
        self.asset = self.raiz / "tbca_2024.csv.gz"
        self.chave_env = ga.VAR_TBCA_NATIVA
        self.valor_env_anterior = os.environ.get(self.chave_env)
        self.valor_excel_env_anterior = os.environ.get("NUTRILAB_TBCA_XLSX")
        os.environ.pop(self.chave_env, None)
        os.environ.pop("NUTRILAB_TBCA_XLSX", None)

    def tearDown(self):
        if self.valor_env_anterior is None:
            os.environ.pop(self.chave_env, None)
        else:
            os.environ[self.chave_env] = self.valor_env_anterior
        if self.valor_excel_env_anterior is None:
            os.environ.pop("NUTRILAB_TBCA_XLSX", None)
        else:
            os.environ["NUTRILAB_TBCA_XLSX"] = self.valor_excel_env_anterior

    def _criar_asset(self, linhas=None, cabecalhos=None):
        cabecalhos = cabecalhos or ["id_tbca", "tipo", "alimento", "kcal", "proteina"]
        linhas = linhas if linhas is not None else [
            {"id_tbca": "A001", "tipo": "Alimento", "alimento": "Arroz branco cozido",
             "kcal": "128", "proteina": "2,5"},
            {"id_tbca": "A002", "tipo": "Alimento", "alimento": "Feijão carioca cozido",
             "kcal": "76", "proteina": "4,8"},
        ]
        with gzip.open(self.asset, "wt", encoding="utf-8", newline="") as arquivo:
            escritor = csv.DictWriter(arquivo, fieldnames=cabecalhos)
            escritor.writeheader()
            escritor.writerows(linhas)
        os.environ[self.chave_env] = str(self.asset)


    def test_planilha_excel_local_e_importada_automaticamente_e_com_checksum(self):
        from openpyxl import Workbook
        arquivo = self.raiz / "TBCA 2024.xlsx"
        livro = Workbook()
        aba = livro.active
        aba.title = "TBCA (2024)"
        aba.append(["ID", "TIPO", "ALIMENTO", "Kcal", "Proteína", "Carboidrato", "Lipídio"])
        aba.append(["X001", "Alimento", "Arroz de teste", 128, 2.5, 28.1, 0.2])
        livro.save(arquivo)
        os.environ["NUTRILAB_TBCA_XLSX"] = str(arquivo)

        ga.inicializar(self.db)
        self.assertEqual(ga.contar_alimentos(self.db), 1)
        item = ga.listar_alimentos(self.db, "X001")[0]
        self.assertEqual(item["alimento"], "Arroz de teste")
        self.assertEqual(item["kcal"], 128)
        self.assertEqual(ga.carregar_tbca_excel_local(self.db), 0)

    def test_inicializacao_carrega_catalogo_local_sem_planilha_excel(self):
        self._criar_asset()
        ga.inicializar(self.db)

        with closing(sqlite3.connect(self.db)) as conn, conn:
            metadados = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='GA_TBCA_Metadata'"
            ).fetchone()
        self.assertIsNotNone(metadados)
        self.assertEqual(ga.contar_alimentos(self.db), 2)
        arroz = ga.listar_alimentos(self.db, "A001")[0]
        self.assertEqual(arroz["alimento"], "Arroz branco cozido")
        self.assertEqual(arroz["kcal"], 128)
        self.assertAlmostEqual(arroz["proteina"], 2.5)

    def test_catalogo_nativo_com_mais_de_cinco_mil_registros_fica_listavel(self):
        linhas = [
            {
                "id_tbca": f"TB{i:05d}",
                "tipo": "Alimento",
                "alimento": f"Alimento sintetico {i:05d}",
                "kcal": "100",
                "proteina": "2,5",
            }
            for i in range(5321)
        ]
        self._criar_asset(linhas=linhas)
        ga.inicializar(self.db)

        self.assertTrue(ga.caminho_tbca_nativa())
        self.assertEqual(ga.contar_alimentos(self.db), 5321)
        self.assertEqual(len(ga.listar_alimentos(self.db, limite=10000)), 5321)

    def test_carregamento_e_idempotente_e_preserva_registro_local(self):
        self._criar_asset()
        ga.inicializar(self.db)
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute(
                "UPDATE GA_TBCA_Alimentos SET alimento=?, kcal=? WHERE id_tbca=?",
                ("Arroz corrigido localmente", 999, "A001"),
            )
        ga.inicializar(self.db)
        self.assertEqual(ga.contar_alimentos(self.db), 2)
        arroz = ga.listar_alimentos(self.db, "A001")[0]
        self.assertEqual(arroz["alimento"], "Arroz corrigido localmente")
        self.assertEqual(arroz["kcal"], 999)
        self.assertEqual(ga.carregar_tbca_nativa(self.db), 0)

    def test_arquivo_ausente_nao_impede_criar_esquema(self):
        os.environ[self.chave_env] = str(self.raiz / "nao-existe.csv.gz")
        ga.inicializar(self.db)
        self.assertEqual(ga.contar_alimentos(self.db), 0)

    def test_cabecalho_invalido_nao_insere_linhas_parciais(self):
        self._criar_asset(
            linhas=[{"codigo": "A001", "nome": "Alimento inválido"}],
            cabecalhos=["codigo", "nome"],
        )
        with self.assertRaisesRegex(ValueError, "id_tbca e alimento"):
            ga.inicializar(self.db)
        with closing(sqlite3.connect(self.db)) as conn, conn:
            total = conn.execute("SELECT COUNT(*) FROM GA_TBCA_Alimentos").fetchone()[0]
        self.assertEqual(total, 0)

    def test_asset_atualizado_acrescenta_ids_sem_substituir_os_existentes(self):
        self._criar_asset(linhas=[
            {"id_tbca": "A001", "tipo": "Alimento", "alimento": "Arroz", "kcal": "128", "proteina": "2,5"}
        ])
        ga.inicializar(self.db)
        self._criar_asset(linhas=[
            {"id_tbca": "A001", "tipo": "Alimento", "alimento": "Nome da fonte alterado", "kcal": "0", "proteina": "0"},
            {"id_tbca": "A003", "tipo": "Alimento", "alimento": "Banana", "kcal": "89", "proteina": "1,1"},
        ])
        ga.inicializar(self.db)
        self.assertEqual(ga.contar_alimentos(self.db), 2)
        self.assertEqual(ga.listar_alimentos(self.db, "A001")[0]["alimento"], "Arroz")
        self.assertEqual(ga.listar_alimentos(self.db, "A003")[0]["alimento"], "Banana")


if __name__ == "__main__":
    unittest.main(verbosity=2)
