import os
import sqlite3
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

import db_service
import integracao_mobile as im
import mapa_db as mdb


from contextlib import contextmanager


@contextmanager
def conexao_sqlite(*args, **kwargs):
    """Contexto de teste que também fecha a conexão (o with nativo só faz commit)."""
    conn = sqlite3.connect(*args, **kwargs)
    try:
        with conn:
            yield conn
    finally:
        conn.close()




class TestCaminhoMobileDB(unittest.TestCase):
    def test_usa_pasta_persistente_de_dados(self):
        with tempfile.TemporaryDirectory() as pasta:
            banco_clinico = os.path.join(pasta, "clinica.db")
            mdb.inicializar(banco_clinico)
            dados = Path(pasta) / "NutriLab_Dados"
            with mock.patch.object(db_service, "diretorio_dados", return_value=dados):
                esperado = str(dados / "mobile" / "mobile.db")
                self.assertEqual(im.caminho_mobile_db(banco_clinico, os.path.join(pasta, "_internal")), esperado)

    def test_preserva_caminho_mobile_explicitamente_configurado(self):
        with tempfile.TemporaryDirectory() as pasta:
            banco_clinico = os.path.join(pasta, "clinica.db")
            mdb.inicializar(banco_clinico)
            personalizado = os.path.join(pasta, "servidor_escolhido", "mobile.db")
            mdb.inicializar(personalizado)
            mdb.salvar_config(banco_clinico, "mobile_db", personalizado)
            with mock.patch.object(db_service, "diretorio_dados", return_value=Path(pasta) / "NutriLab_Dados"):
                self.assertEqual(im.caminho_mobile_db(banco_clinico, pasta), personalizado)

    def test_migra_banco_mobile_legado_sem_alterar_origem(self):
        with tempfile.TemporaryDirectory() as pasta:
            banco_clinico = os.path.join(pasta, "clinica.db")
            mdb.inicializar(banco_clinico)
            raiz_local = Path(pasta) / "LocalAppData"
            legado = raiz_local / "NutriLab" / "mobile" / "mobile.db"
            mdb.inicializar(str(legado))
            with conexao_sqlite(str(legado)) as c:
                c.execute("CREATE TABLE registro_teste (valor TEXT)")
                c.execute("INSERT INTO registro_teste VALUES ('preservado')")
                c.execute("CREATE TABLE sistema_config (chave TEXT PRIMARY KEY, valor TEXT NOT NULL)")
                c.execute("INSERT INTO sistema_config VALUES ('server_identity', 'identidade-servidor-antigo')")
            antes = legado.read_bytes()
            dados = Path(pasta) / "NutriLab_Dados"
            with mock.patch.object(im.sys, "frozen", True, create=True), mock.patch.dict(
                os.environ, {"LOCALAPPDATA": str(raiz_local)}
            ), mock.patch.object(db_service, "diretorio_dados", return_value=dados):
                destino = im.caminho_mobile_db(banco_clinico, os.path.join(pasta, "_internal"))
            self.assertEqual(destino, str(dados / "mobile" / "mobile.db"))
            with sqlite3.connect(destino) as c:
                self.assertEqual(c.execute("SELECT valor FROM registro_teste").fetchall(), [("preservado",)])
                self.assertEqual(c.execute(
                    "SELECT valor FROM sistema_config WHERE chave='server_identity'"
                ).fetchone()[0], "identidade-servidor-antigo")
            self.assertEqual(legado.read_bytes(), antes)


if __name__ == "__main__":
    unittest.main(verbosity=2)
