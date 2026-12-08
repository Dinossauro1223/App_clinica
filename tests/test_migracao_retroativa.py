import sqlite3
import tempfile
import unittest
from pathlib import Path

import migracao_retroativa


class TestInventarioVersaoAnterior(unittest.TestCase):
    def test_identifica_banco_integro_e_arquivos_auxiliares_sem_alterar_origem(self):
        with tempfile.TemporaryDirectory() as pasta:
            raiz = Path(pasta) / "App_clinica-main"
            raiz.mkdir()
            banco = raiz / "clinica.db"
            with sqlite3.connect(banco) as c:
                c.execute("CREATE TABLE Pacientes (id INTEGER PRIMARY KEY, nome TEXT)")
                c.execute("INSERT INTO Pacientes VALUES (1, 'Paciente sintético')")
            auxiliar = raiz / "TBCA 2024.xlsx"
            auxiliar.write_bytes(b"planilha sintetica")
            antes = banco.read_bytes()

            inventario = migracao_retroativa.analisar_pasta_anterior(raiz)
            self.assertEqual(len(inventario["bancos"]), 1)
            self.assertTrue(inventario["bancos"][0]["integro"])
            self.assertEqual(inventario["bancos"][0]["tabelas"]["Pacientes"], 1)
            self.assertEqual(inventario["arquivos_auxiliares"][0]["arquivo"], "TBCA 2024.xlsx")
            self.assertEqual(banco.read_bytes(), antes)
            self.assertIn("Paciente", migracao_retroativa.resumir_inventario(inventario))

    def test_recusa_pasta_inexistente(self):
        with tempfile.TemporaryDirectory() as pasta:
            with self.assertRaises(FileNotFoundError):
                migracao_retroativa.analisar_pasta_anterior(Path(pasta) / "ausente")


if __name__ == "__main__":
    unittest.main(verbosity=2)
