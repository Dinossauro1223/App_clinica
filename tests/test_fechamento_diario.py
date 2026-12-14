# -*- coding: utf-8 -*-
"""Testes do snapshot diário versionado."""
import json
import os
import sqlite3
import tempfile
import unittest

import fechamento_diario


class TestFechamentoDiario(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "nutrilab.db")
        conn = sqlite3.connect(self.db)
        conn.executescript("""
            CREATE TABLE Mapa_Registros (
                id_registro INTEGER PRIMARY KEY, data TEXT, id_leito INTEGER,
                id_paciente INTEGER, nome_paciente TEXT
            );
            CREATE TABLE Mapa_Evolucao_Dados (
                id_registro INTEGER PRIMARY KEY, dados_json TEXT
            );
            CREATE TABLE Mapa_Registro_Suplementos (
                id INTEGER PRIMARY KEY, id_registro INTEGER, nome TEXT
            );
            CREATE TABLE Mapa_Setores (id_setor INTEGER PRIMARY KEY, nome TEXT);
            CREATE TABLE Mapa_Leitos (id_leito INTEGER PRIMARY KEY, id_setor INTEGER, codigo TEXT);
            CREATE TABLE Mapa_Liberacoes (data TEXT, id_leito INTEGER, motivo TEXT);
            CREATE TABLE Pacientes (id_paciente INTEGER PRIMARY KEY, nome TEXT);
            CREATE TABLE Refeicoes_Servidas (
                id_servico INTEGER PRIMARY KEY, data_refeicao TEXT, quantidade REAL
            );
            CREATE TABLE Almox_Movimentos (
                id_movimento INTEGER PRIMARY KEY, data TEXT, id_item INTEGER, quantidade REAL
            );
            CREATE TABLE Almox_Itens (id_item INTEGER PRIMARY KEY, nome TEXT);
            CREATE TABLE Almox_Composicao_Nutricional (id_item INTEGER PRIMARY KEY, kcal REAL);
            CREATE TABLE GA_Preparacoes_Dia (
                id_preparacao_dia INTEGER PRIMARY KEY, data TEXT, id_ficha INTEGER
            );
            CREATE TABLE GA_Ficha_Ingredientes (
                id_ingrediente INTEGER PRIMARY KEY, id_ficha INTEGER, nome TEXT
            );
            CREATE TABLE Refeicoes_Permanencias_Paciente (
                id_permanencia INTEGER PRIMARY KEY, inicio_em TEXT, fim_em TEXT, id_paciente TEXT
            );
            INSERT INTO Mapa_Registros VALUES (1, '2026-12-13', 10, 20, 'Paciente A');
            INSERT INTO Mapa_Registros VALUES (2, '2026-12-12', 11, 21, 'Paciente B');
            INSERT INTO Mapa_Evolucao_Dados VALUES (1, '{"evolucao":"completa"}');
            INSERT INTO Mapa_Registro_Suplementos VALUES (1, 1, 'Suplemento A');
            INSERT INTO Mapa_Setores VALUES (1, 'Clínica Médica');
            INSERT INTO Mapa_Leitos VALUES (10, 1, 'CM 10');
            INSERT INTO Mapa_Leitos VALUES (12, 1, 'CM 12');
            INSERT INTO Mapa_Liberacoes VALUES ('2026-12-13', 12, 'manutenção');
            INSERT INTO Pacientes VALUES (20, 'Paciente A');
            INSERT INTO Refeicoes_Servidas VALUES (1, '2026-12-13', 2);
            INSERT INTO Refeicoes_Servidas VALUES (2, '2026-12-12', 1);
            INSERT INTO Almox_Movimentos VALUES (1, '2026-12-13', 30, 5);
            INSERT INTO Almox_Movimentos VALUES (2, '2026-12-12', 31, 8);
            INSERT INTO Almox_Itens VALUES (30, 'Arroz');
            INSERT INTO Almox_Composicao_Nutricional VALUES (30, 130);
            INSERT INTO GA_Preparacoes_Dia VALUES (1, '2026-12-13', 40);
            INSERT INTO GA_Ficha_Ingredientes VALUES (1, 40, 'Arroz');
            INSERT INTO Refeicoes_Permanencias_Paciente VALUES (1, '2026-12-10', NULL, '20');
        """)
        conn.commit()
        conn.close()

    def tearDown(self):
        self.tmp.cleanup()

    def test_snapshot_separa_dia_e_preserva_relacoes_clinicas(self):
        snap = fechamento_diario.criar_snapshot_diario(
            self.db, "2026-12-13", gerado_em="2026-12-14T10:00:00-03:00"
        )
        secoes = snap["secoes"]
        self.assertEqual(len(secoes["clinico"]["Mapa_Registros"]), 1)
        self.assertEqual(secoes["clinico"]["Mapa_Registros"][0]["nome_paciente"], "Paciente A")
        self.assertEqual(len(secoes["clinico"]["Mapa_Leitos"]), 2)
        self.assertEqual(len(secoes["clinico"]["Mapa_Liberacoes"]), 1)
        self.assertEqual(secoes["clinico"]["Mapa_Evolucao_Dados"][0]["dados_json"],
                         '{"evolucao":"completa"}')
        self.assertEqual(len(secoes["refeicoes"]["Refeicoes_Servidas"]), 1)
        self.assertEqual(len(secoes["estoque"]["Almox_Movimentos"]), 1)
        self.assertEqual(len(secoes["cozinha"]["GA_Preparacoes_Dia"]), 1)
        self.assertEqual(len(secoes["refeicoes"]["Refeicoes_Permanencias_Paciente"]), 1)

    def test_snapshot_nao_altera_banco(self):
        fechamento_diario.criar_snapshot_diario(self.db, "2026-12-13")
        conn = sqlite3.connect(self.db)
        quantidade = conn.execute("SELECT COUNT(*) FROM Mapa_Registros").fetchone()[0]
        conn.close()
        self.assertEqual(quantidade, 2)

    def test_serializacao_json_e_hash_do_conteudo(self):
        snap = fechamento_diario.criar_snapshot_diario(self.db, "2026-12-13")
        texto = fechamento_diario.serializar_snapshot(snap)
        decodificado = json.loads(texto)
        self.assertEqual(decodificado["schema_version"], 1)
        self.assertEqual(decodificado["estado"], "fechado_localmente")
        self.assertEqual(len(decodificado["sha256_conteudo"]), 64)
        self.assertFalse(decodificado["arquivamento_remoto"]["confirmado"])

    def test_rejeita_data_invalida_e_banco_inexistente(self):
        with self.assertRaises(fechamento_diario.ErroFechamento):
            fechamento_diario.criar_snapshot_diario(self.db, "13/12/2026")
        with self.assertRaises(fechamento_diario.ErroFechamento):
            fechamento_diario.criar_snapshot_diario(
                os.path.join(self.tmp.name, "ausente.db"), "2026-12-13"
            )


if __name__ == "__main__":
    unittest.main()
