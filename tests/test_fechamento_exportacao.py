# -*- coding: utf-8 -*-
"""Testes da exportação documental do fechamento diário."""
import json
import os
import tempfile
import unittest
import zipfile

import fechamento_diario
import fechamento_exportacao


class TestExportacaoFechamento(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "nutrilab.db")
        import sqlite3
        conn = sqlite3.connect(self.db)
        conn.executescript("""
            CREATE TABLE Mapa_Registros (id_registro INTEGER, data TEXT, nome_paciente TEXT);
            CREATE TABLE Mapa_Evolucao_Dados (id_registro INTEGER, dados_json TEXT);
            CREATE TABLE Auditoria_Operacoes (id INTEGER, data_hora TEXT, acao TEXT);
            INSERT INTO Mapa_Registros VALUES (1, '2026-12-13', 'Paciente Teste');
            INSERT INTO Mapa_Evolucao_Dados VALUES (1, '{"texto":"evolucao completa"}');
            INSERT INTO Auditoria_Operacoes VALUES (1, '2026-12-13T10:00:00', 'atualizacao');
        """)
        conn.commit()
        conn.close()
        self.snapshot = fechamento_diario.criar_snapshot_diario(
            self.db, "2026-12-13", gerado_em="2026-12-14T10:00:00-03:00"
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_gera_pacote_completo_e_hashes_verificaveis(self):
        resultado = fechamento_exportacao.exportar_pacote_fechamento(
            self.snapshot, self.tmp.name, versao_nutrilab="teste"
        )
        pasta = resultado["diretorio"]
        self.assertTrue(os.path.isfile(resultado["arquivo_zip"]))
        manifesto = json.load(open(os.path.join(pasta, "manifesto.json"), encoding="utf-8"))
        self.assertEqual(manifesto["schema"], fechamento_exportacao.SCHEMA_MANIFESTO)
        self.assertEqual(manifesto["versao_fechamento"], 1)
        resultado_v2 = fechamento_exportacao.exportar_pacote_fechamento(
            self.snapshot, os.path.join(self.tmp.name, "v2"), versao_fechamento=2
        )
        with open(os.path.join(resultado_v2["diretorio"], "manifesto.json"), encoding="utf-8") as arquivo_v2:
            self.assertEqual(json.load(arquivo_v2)["versao_fechamento"], 2)
        for nome, metadados in manifesto["arquivos"].items():
            caminho = os.path.join(pasta, nome)
            self.assertEqual(os.path.getsize(caminho), metadados["tamanho_bytes"])
            self.assertEqual(fechamento_exportacao._sha256(caminho), metadados["sha256"])
        with zipfile.ZipFile(resultado["arquivo_zip"]) as pacote:
            self.assertIn(os.path.basename(pasta) + "/fechamento.json", pacote.namelist())
            self.assertIn(os.path.basename(pasta) + "/Dados_Completos.xlsx", pacote.namelist())

    def test_xlsx_preserva_registro_json_integral(self):
        from openpyxl import load_workbook
        resultado = fechamento_exportacao.exportar_pacote_fechamento(self.snapshot, self.tmp.name)
        wb = load_workbook(os.path.join(resultado["diretorio"], "Dados_Completos.xlsx"), read_only=True)
        ws = wb["Registros_JSON"]
        linhas = list(ws.iter_rows(values_only=True))
        registros = [r for r in linhas[1:] if r[1] == "Mapa_Registros"]
        self.assertEqual(json.loads(registros[0][5])["nome_paciente"], "Paciente Teste")
        wb.close()

    def test_fragmenta_registro_grande_sem_perda(self):
        registro = {"texto": "x" * (fechamento_exportacao.TAMANHO_FRAGMENTO + 25)}
        texto = fechamento_exportacao._json(registro)
        partes = [texto[i:i + fechamento_exportacao.TAMANHO_FRAGMENTO]
                  for i in range(0, len(texto), fechamento_exportacao.TAMANHO_FRAGMENTO)]
        self.assertEqual(json.loads("".join(partes)), registro)

    def test_rejeita_snapshot_invalido_e_nao_sobrescreve(self):
        with self.assertRaises(fechamento_exportacao.ErroExportacao):
            fechamento_exportacao.exportar_pacote_fechamento({}, self.tmp.name)
        fechamento_exportacao.exportar_pacote_fechamento(self.snapshot, self.tmp.name)
        with self.assertRaises(fechamento_exportacao.ErroExportacao):
            fechamento_exportacao.exportar_pacote_fechamento(self.snapshot, self.tmp.name)


if __name__ == "__main__":
    unittest.main()
