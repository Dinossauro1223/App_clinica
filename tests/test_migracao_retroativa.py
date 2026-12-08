import sqlite3
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

import db_service
import migracao_retroativa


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




class TestInventarioVersaoAnterior(unittest.TestCase):
    def test_identifica_banco_integro_e_arquivos_auxiliares_sem_alterar_origem(self):
        with tempfile.TemporaryDirectory() as pasta:
            raiz = Path(pasta) / "App_clinica-main"
            raiz.mkdir()
            banco = raiz / "clinica.db"
            with conexao_sqlite(banco) as c:
                c.execute("CREATE TABLE Pacientes (id INTEGER PRIMARY KEY, nome TEXT)")
                c.execute("INSERT INTO Pacientes VALUES (1, 'Paciente Sintético')")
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

    def test_copia_anexos_e_catalogos_sem_substituir_arquivos_atuais(self):
        with tempfile.TemporaryDirectory() as pasta:
            raiz = Path(pasta) / "App_clinica-main"
            anexos = raiz / "arquivos_pacientes" / "paciente_1"
            anexos.mkdir(parents=True)
            (anexos / "novo.pdf").write_bytes(b"anexo novo")
            (anexos / "conflito.pdf").write_bytes(b"origem antiga")
            (raiz / "TBCA 2024.xlsx").write_bytes(b"planilha")
            dados = Path(pasta) / "NutriLab_Dados"
            destino_anexos = dados / "arquivos_pacientes" / "paciente_1"
            destino_anexos.mkdir(parents=True)
            (destino_anexos / "conflito.pdf").write_bytes(b"arquivo atual")

            resultado = migracao_retroativa.copiar_arquivos_auxiliares(raiz, dados)
            self.assertEqual((destino_anexos / "novo.pdf").read_bytes(), b"anexo novo")
            self.assertEqual((destino_anexos / "conflito.pdf").read_bytes(), b"arquivo atual")
            self.assertEqual((dados / "importados_versoes_anteriores" / "TBCA 2024.xlsx").read_bytes(),
                             b"planilha")
            self.assertEqual(resultado["total_copiados"], 2)
            self.assertEqual(resultado["total_conflitos"], 1)
            segunda = migracao_retroativa.copiar_arquivos_auxiliares(raiz, dados)
            self.assertEqual(segunda["total_copiados"], 0)
            self.assertGreaterEqual(segunda["total_iguais"], 2)

    def test_recusa_pasta_inexistente(self):
        with tempfile.TemporaryDirectory() as pasta:
            with self.assertRaises(FileNotFoundError):
                migracao_retroativa.analisar_pasta_anterior(Path(pasta) / "ausente")


class TestMesclagemRetroativa(unittest.TestCase):
    def _banco(self, caminho, script):
        caminho = Path(caminho)
        caminho.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(caminho) as c:
            c.executescript(script)
        return caminho

    def test_mescla_sem_sobrescrever_conflitos_e_respeita_dependencias(self):
        with tempfile.TemporaryDirectory() as pasta:
            raiz = Path(pasta)
            origem = self._banco(raiz / "antigo.db", """
                PRAGMA foreign_keys=ON;
                CREATE TABLE Pacientes (id INTEGER PRIMARY KEY, nome TEXT NOT NULL);
                CREATE TABLE Evolucoes (id INTEGER PRIMARY KEY, paciente_id INTEGER NOT NULL,
                    texto TEXT, FOREIGN KEY(paciente_id) REFERENCES Pacientes(id));
                INSERT INTO Pacientes VALUES (1, 'Nome antigo conflitante');
                INSERT INTO Pacientes VALUES (2, 'Paciente novo');
                INSERT INTO Evolucoes VALUES (10, 1, 'Não deve ser anexada ao paciente errado');
                INSERT INTO Evolucoes VALUES (20, 2, 'Evolução nova');
            """)
            destino = self._banco(raiz / "atual.db", """
                PRAGMA foreign_keys=ON;
                CREATE TABLE Pacientes (id INTEGER PRIMARY KEY, nome TEXT NOT NULL);
                CREATE TABLE Evolucoes (id INTEGER PRIMARY KEY, paciente_id INTEGER NOT NULL,
                    texto TEXT, FOREIGN KEY(paciente_id) REFERENCES Pacientes(id));
                INSERT INTO Pacientes VALUES (1, 'Nome atual preservado');
            """)
            with mock.patch.object(db_service, "criar_backup", return_value=raiz / "backup.db"):
                resultado = migracao_retroativa.mesclar_banco_sqlite(origem, destino)
            with sqlite3.connect(destino) as c:
                self.assertEqual(c.execute("SELECT nome FROM Pacientes WHERE id=1").fetchone()[0],
                                 "Nome atual preservado")
                self.assertEqual(c.execute("SELECT nome FROM Pacientes WHERE id=2").fetchone()[0],
                                 "Paciente novo")
                self.assertEqual(c.execute("SELECT texto FROM Evolucoes").fetchall(),
                                 [("Evolução nova",)])
            self.assertEqual(resultado["total_inseridos"], 2)
            self.assertGreaterEqual(resultado["total_conflitos"], 2)

    def test_protege_historico_por_id_paciente_sem_foreign_key(self):
        with tempfile.TemporaryDirectory() as pasta:
            raiz = Path(pasta)
            origem = self._banco(raiz / "antigo.db", """
                CREATE TABLE Pacientes (id_paciente INTEGER PRIMARY KEY, nome TEXT);
                CREATE TABLE PA_Registros (id_pa INTEGER PRIMARY KEY, id_paciente INTEGER, valor INTEGER);
                INSERT INTO Pacientes VALUES (5, 'Paciente antigo');
                INSERT INTO PA_Registros VALUES (50, 5, 120);
            """)
            destino = self._banco(raiz / "atual.db", """
                CREATE TABLE Pacientes (id_paciente INTEGER PRIMARY KEY, nome TEXT);
                CREATE TABLE PA_Registros (id_pa INTEGER PRIMARY KEY, id_paciente INTEGER, valor INTEGER);
                INSERT INTO Pacientes VALUES (5, 'Paciente atual diferente');
            """)
            with mock.patch.object(db_service, "criar_backup", return_value=raiz / "backup.db"):
                resultado = migracao_retroativa.mesclar_banco_sqlite(origem, destino)
            with sqlite3.connect(destino) as c:
                self.assertEqual(c.execute("SELECT nome FROM Pacientes WHERE id_paciente=5").fetchone()[0],
                                 "Paciente atual diferente")
                self.assertEqual(c.execute("SELECT COUNT(*) FROM PA_Registros").fetchone()[0], 0)
            self.assertGreaterEqual(resultado["total_conflitos"], 1)

    def test_nao_importa_caminho_ou_identidade_do_servidor_antigo(self):
        with tempfile.TemporaryDirectory() as pasta:
            raiz = Path(pasta)
            origem = self._banco(raiz / "antigo.db", """
                CREATE TABLE Mapa_Config (chave TEXT PRIMARY KEY, valor TEXT);
                INSERT INTO Mapa_Config VALUES ('mobile_db', 'C:/instalacao-antiga/mobile.db');
                INSERT INTO Mapa_Config VALUES ('server_ip', '192.0.2.10');
                INSERT INTO Mapa_Config VALUES ('rede_ip_registrado', '192.0.2.20');
                INSERT INTO Mapa_Config VALUES ('criterio_idoso', 'lipschitz');
            """)
            destino = self._banco(raiz / "atual.db", """
                CREATE TABLE Mapa_Config (chave TEXT PRIMARY KEY, valor TEXT);
            """)
            with mock.patch.object(db_service, "criar_backup", return_value=raiz / "backup.db"):
                migracao_retroativa.mesclar_banco_sqlite(origem, destino)
            with sqlite3.connect(destino) as c:
                self.assertEqual(c.execute("SELECT chave,valor FROM Mapa_Config").fetchall(),
                                 [("criterio_idoso", "lipschitz")])

    def test_importacao_repetida_nao_duplica_registros(self):
        with tempfile.TemporaryDirectory() as pasta:
            raiz = Path(pasta)
            origem = self._banco(raiz / "antigo.db", """
                CREATE TABLE Itens (id INTEGER PRIMARY KEY, nome TEXT);
                INSERT INTO Itens VALUES (1, 'Item A');
            """)
            destino = self._banco(raiz / "atual.db", """
                CREATE TABLE Itens (id INTEGER PRIMARY KEY, nome TEXT);
            """)
            with mock.patch.object(db_service, "criar_backup", return_value=raiz / "backup.db"):
                primeira = migracao_retroativa.mesclar_banco_sqlite(origem, destino)
                segunda = migracao_retroativa.mesclar_banco_sqlite(origem, destino)
            self.assertEqual(primeira["total_inseridos"], 1)
            self.assertEqual(segunda["total_inseridos"], 0)
            with sqlite3.connect(destino) as c:
                self.assertEqual(c.execute("SELECT COUNT(*) FROM Itens").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
