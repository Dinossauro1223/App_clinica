import os
import tempfile
import unittest
from unittest import mock

import mapa_db as mdb
import integracao_mobile as im
import db_service


class TestCaminhoMobileDB(unittest.TestCase):
    def test_executavel_usa_pasta_persistente_de_dados(self):
        with tempfile.TemporaryDirectory() as pasta:
            banco_clinico = os.path.join(pasta, "clinica.db")
            mdb.inicializar(banco_clinico)
            dados = os.path.join(pasta, "NutriLab_Dados")
            with mock.patch.object(db_service, "diretorio_dados", return_value=__import__("pathlib").Path(dados)):
                esperado = os.path.join(dados, "mobile", "mobile.db")
                self.assertEqual(im.caminho_mobile_db(banco_clinico, os.path.join(pasta, "_internal")), esperado)

    def test_migra_banco_mobile_legado_sem_alterar_origem(self):
        with tempfile.TemporaryDirectory() as pasta:
            banco_clinico = os.path.join(pasta, "clinica.db")
            mdb.inicializar(banco_clinico)
            legado = os.path.join(pasta, "LocalAppData", "NutriLab", "mobile", "mobile.db")
            mdb.inicializar(legado)
            with __import__("sqlite3").connect(legado) as c:
                c.execute("CREATE TABLE IF NOT EXISTS registro_teste (valor TEXT)")
                c.execute("INSERT INTO registro_teste VALUES ('preservado')")
            antes = open(legado, "rb").read()
            dados = os.path.join(pasta, "NutriLab_Dados")
            with mock.patch.object(im.sys, "frozen", True, create=True), \\
                 mock.patch.dict(os.environ, {"LOCALAPPDATA": os.path.join(pasta, "LocalAppData")}), \\
                 mock.patch.object(db_service, "diretorio_dados", return_value=__import__("pathlib").Path(dados)):
                destino = im.caminho_mobile_db(banco_clinico, os.path.join(pasta, "_internal"))
            self.assertEqual(destino, os.path.join(dados, "mobile", "mobile.db"))
            with __import__("sqlite3").connect(destino) as c:
                self.assertEqual(c.execute("SELECT valor FROM registro_teste").fetchall(), [("preservado",)])
            self.assertEqual(open(legado, "rb").read(), antes)


if __name__ == "__main__":
    unittest.main(verbosity=2)
