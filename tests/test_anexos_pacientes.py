# -*- coding: utf-8 -*-
"""Testes do armazenamento compartilhado de fotos e documentos dos pacientes."""
import sqlite3
import tempfile
import unittest
from pathlib import Path

import anexos_pacientes as ap


class TestAnexosPacientes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.db = self.root / "clinica.db"
        self.base_recursos = self.root / "recursos"
        self.base_recursos.mkdir()
        with sqlite3.connect(self.db) as conn:
            conn.executescript("""
                CREATE TABLE Pacientes (
                    id_paciente INTEGER PRIMARY KEY,
                    nome TEXT NOT NULL
                );
                INSERT INTO Pacientes VALUES (1, 'Paciente de teste');
                INSERT INTO Pacientes VALUES (2, 'Outro paciente');
                CREATE TABLE Arquivos_Paciente (
                    id_arquivo INTEGER PRIMARY KEY AUTOINCREMENT,
                    id_paciente INTEGER,
                    nome_arquivo TEXT,
                    caminho_arquivo TEXT,
                    data_upload TEXT
                );
            """)

    def _arquivo(self, pasta, nome, conteudo):
        pasta.mkdir(parents=True, exist_ok=True)
        caminho = pasta / nome
        caminho.write_bytes(conteudo)
        return caminho

    def test_anexa_foto_e_documento_na_pasta_legada_e_lista_por_paciente(self):
        foto = self._arquivo(self.root / "originais", "foto_exame.JPG", b"imagem sintetica")
        pdf = self._arquivo(self.root / "originais", "hemograma.pdf", b"%PDF sintetico")

        salvos = ap.anexar_arquivos(
            self.db, 1, [foto, pdf], self.base_recursos
        )

        pasta_paciente = self.base_recursos / "arquivos_pacientes" / "paciente_1"
        self.assertTrue((pasta_paciente / "foto_exame.JPG").is_file())
        self.assertTrue((pasta_paciente / "hemograma.pdf").is_file())
        self.assertEqual((pasta_paciente / "foto_exame.JPG").read_bytes(), b"imagem sintetica")
        self.assertEqual(len(salvos), 2)
        self.assertEqual(len(ap.listar_anexos(self.db, 1)), 2)
        self.assertEqual(ap.listar_anexos(self.db, 2), [])
        self.assertEqual(ap.listar_anexos(self.db, None), [])
        self.assertEqual(foto.read_bytes(), b"imagem sintetica")

    def test_arquivos_com_mesmo_nome_nao_sobrescrevem_anexo_anterior(self):
        primeira = self._arquivo(self.root / "um", "laudo.pdf", b"primeiro")
        segunda = self._arquivo(self.root / "dois", "laudo.pdf", b"segundo")
        salvos = ap.anexar_arquivos(
            self.db, 1, [primeira, segunda], self.base_recursos
        )
        nomes = {item["nome_arquivo"] for item in salvos}
        self.assertEqual(nomes, {"laudo.pdf", "laudo (2).pdf"})
        pasta = self.base_recursos / "arquivos_pacientes" / "paciente_1"
        self.assertEqual((pasta / "laudo.pdf").read_bytes(), b"primeiro")
        self.assertEqual((pasta / "laudo (2).pdf").read_bytes(), b"segundo")

    def test_lista_antigos_anexos_e_recupera_pelo_nome_se_caminho_mudou(self):
        arquivo = self._arquivo(self.root / "originais", "resultado.png", b"png")
        salvo = ap.anexar_arquivos(self.db, 1, [arquivo], self.base_recursos)[0]
        antigo = dict(salvo, caminho_arquivo=str(self.root / "pasta_antiga" / "resultado.png"))
        recuperado = ap.resolver_caminho_anexo(antigo, 1, self.base_recursos)
        self.assertEqual(recuperado, self.base_recursos / "arquivos_pacientes" / "paciente_1" / "resultado.png")

    def test_desvincular_remove_registro_e_apaga_somente_a_copia_interna(self):
        original = self._arquivo(self.root / "originais", "resultado.pdf", b"original")
        salvo = ap.anexar_arquivos(
            self.db, 1, [original], self.base_recursos
        )[0]
        copia = Path(salvo["caminho_arquivo"])
        self.assertTrue(copia.is_file())

        resultado = ap.desvincular_anexo(
            self.db, 1, salvo["id_arquivo"], self.base_recursos
        )

        self.assertTrue(resultado["desvinculado"])
        self.assertTrue(resultado["arquivo_excluido"])
        self.assertFalse(copia.exists())
        self.assertEqual(ap.listar_anexos(self.db, 1), [])
        self.assertEqual(original.read_bytes(), b"original")

    def test_desvincular_preserva_arquivo_ainda_referenciado_por_outro_registro(self):
        original = self._arquivo(self.root / "originais", "compartilhado.pdf", b"conteudo")
        salvo = ap.anexar_arquivos(
            self.db, 1, [original], self.base_recursos
        )[0]
        with sqlite3.connect(self.db) as conn:
            conn.execute(
                """INSERT INTO Arquivos_Paciente
                   (id_paciente,nome_arquivo,caminho_arquivo,data_upload)
                   VALUES(?,?,?,?)""",
                (1, salvo["nome_arquivo"], salvo["caminho_arquivo"], salvo["data_upload"]),
            )
        copia = Path(salvo["caminho_arquivo"])

        resultado = ap.desvincular_anexo(
            self.db, 1, salvo["id_arquivo"], self.base_recursos
        )

        self.assertTrue(resultado["desvinculado"])
        self.assertFalse(resultado["arquivo_excluido"])
        self.assertTrue(copia.is_file())
        self.assertEqual(len(ap.listar_anexos(self.db, 1)), 1)

    def test_desvincular_remove_registro_mas_preserva_arquivo_fora_da_pasta_gerenciada(self):
        externo = self._arquivo(self.root / "arquivo_legado_externo", "antigo.pdf", b"legado")
        with sqlite3.connect(self.db) as conn:
            cursor = conn.execute(
                """INSERT INTO Arquivos_Paciente
                   (id_paciente,nome_arquivo,caminho_arquivo,data_upload)
                   VALUES(?,?,?,?)""",
                (1, externo.name, str(externo), "31/12/2026 00:00"),
            )
            arquivo_id = cursor.lastrowid

        resultado = ap.desvincular_anexo(
            self.db, 1, arquivo_id, self.base_recursos
        )

        self.assertTrue(resultado["desvinculado"])
        self.assertFalse(resultado["arquivo_excluido"])
        self.assertTrue(externo.is_file())
        self.assertEqual(ap.listar_anexos(self.db, 1), [])

    def test_nao_desvincula_anexo_pertencente_a_outro_paciente(self):
        original = self._arquivo(self.root / "originais", "exame.pdf", b"conteudo")
        salvo = ap.anexar_arquivos(
            self.db, 1, [original], self.base_recursos
        )[0]
        resultado = ap.desvincular_anexo(
            self.db, 2, salvo["id_arquivo"], self.base_recursos
        )
        self.assertFalse(resultado["desvinculado"])
        self.assertTrue(Path(salvo["caminho_arquivo"]).is_file())
        self.assertEqual(len(ap.listar_anexos(self.db, 1)), 1)

    def test_rejeita_paciente_inexistente_ou_extensao_nao_permitida(self):
        documento_valido = self._arquivo(self.root / "originais", "exame.pdf", b"%PDF sintetico")
        with self.assertRaisesRegex(ValueError, "não existe"):
            ap.anexar_arquivos(self.db, 99, [documento_valido], self.base_recursos)
        documento_invalido = self._arquivo(self.root / "originais", "script.exe", b"nao executar")
        with self.assertRaisesRegex(ValueError, "Formato não permitido"):
            ap.anexar_arquivos(self.db, 1, [documento_invalido], self.base_recursos)
        self.assertEqual(ap.listar_anexos(self.db, 1), [])

    def test_rejeita_arquivo_que_nao_existe(self):
        with self.assertRaises(FileNotFoundError):
            ap.anexar_arquivos(
                self.db, 1, [self.root / "nao_existe.pdf"], self.base_recursos
            )

    def test_abertura_rejeita_caminho_inexistente(self):
        with self.assertRaises(FileNotFoundError):
            ap.abrir_anexo(self.root / "nao_existe.pdf")


if __name__ == "__main__":
    unittest.main()
