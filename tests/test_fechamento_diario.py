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
            INSERT INTO Pacientes VALUES (22, 'Paciente C');
            INSERT INTO Pacientes VALUES (24, 'Paciente Consulta');
            INSERT INTO Pacientes VALUES (26, 'Paciente Alta');
            INSERT INTO Pacientes VALUES (28, 'Paciente Consulta ISO');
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


    def test_snapshot_inclui_pep_final_rascunhos_e_consultas_do_dia(self):
        conn = sqlite3.connect(self.db)
        conn.executescript("""
            CREATE TABLE Pep_Evolucoes (
                id_evolucao INTEGER PRIMARY KEY, id_paciente INTEGER, paciente_nome TEXT,
                data_evolucao TEXT, cabecalho_json TEXT, texto TEXT, id_usuario INTEGER,
                assinante_nome TEXT, assinante_crn TEXT, criada_em TEXT, adendo_de INTEGER
            );
            CREATE TABLE Pep_Evolucao_Metadados (
                id_evolucao INTEGER PRIMARY KEY, id_elaborador INTEGER, elaborador_nome TEXT,
                fechada_em TEXT, dados_json TEXT, confirmacao_json TEXT
            );
            CREATE TABLE Pep_Evolucao_Equipe (
                id_evolucao INTEGER, id_membro INTEGER, papel TEXT, nome_snapshot TEXT, crn_snapshot TEXT
            );
            CREATE TABLE Pep_Rascunhos (
                id_rascunho INTEGER PRIMARY KEY, id_paciente INTEGER, paciente_nome TEXT,
                data_evolucao TEXT, dados_json TEXT, id_elaborador INTEGER, status TEXT,
                criado_em TEXT, atualizado_em TEXT
            );
            CREATE TABLE Pep_Rascunho_Historico (
                id_historico INTEGER PRIMARY KEY, id_rascunho INTEGER, id_autor INTEGER,
                acao TEXT, snapshot_json TEXT, criado_em TEXT
            );
            CREATE TABLE Pep_Rascunho_Equipe (id_rascunho INTEGER, id_membro INTEGER, papel TEXT);
            CREATE TABLE Pep_Equipe (
                id_membro INTEGER PRIMARY KEY, nome TEXT, funcao TEXT, crn TEXT,
                crn_conferido INTEGER, id_usuario INTEGER, ativo INTEGER, criado_em TEXT
            );
            CREATE TABLE Pep_Usuarios (
                id_usuario INTEGER PRIMARY KEY, login TEXT, salt TEXT, senha_hash TEXT, assinatura BLOB
            );
            CREATE TABLE Consultas (
                id_consulta INTEGER PRIMARY KEY, id_paciente INTEGER, data_consulta TEXT,
                anamnese TEXT, conduta TEXT, analise_exames TEXT
            );
            CREATE TABLE Consulta_Dados_Estruturados (
                id_consulta INTEGER PRIMARY KEY, anamnese_guiada_json TEXT,
                recordatorio_24h TEXT, antropometria_json TEXT, necessidades_json TEXT, criado_em TEXT
            );
            CREATE TABLE Consulta_Medicamentos (
                id_medicamento INTEGER PRIMARY KEY, id_consulta INTEGER, nome TEXT, dose TEXT
            );
            CREATE TABLE Consulta_Metas (
                id_meta INTEGER PRIMARY KEY, id_consulta INTEGER, descricao TEXT
            );
            CREATE TABLE Consulta_Triagens (
                id_triagem INTEGER PRIMARY KEY, id_consulta INTEGER, instrumento TEXT, resultado_json TEXT
            );
            CREATE TABLE Consulta_Recomendacoes (
                id_associacao INTEGER PRIMARY KEY, id_consulta INTEGER, id_paciente INTEGER, id_recomendacao INTEGER
            );
            CREATE TABLE Recomendacoes_Docs (
                id_recomendacao INTEGER PRIMARY KEY, titulo TEXT, arquivo_relativo TEXT
            );
            CREATE TABLE Exames_Solicitados (id_solicitacao INTEGER PRIMARY KEY, id_consulta INTEGER, id_exame TEXT);
            CREATE TABLE Resultados_Exames (id INTEGER PRIMARY KEY, id_consulta INTEGER, id_exame TEXT, valor REAL);
            CREATE TABLE Resultados_Exames_Referencias (
                id_consulta INTEGER, id_exame TEXT, ref_texto TEXT
            );
            CREATE TABLE Exames_Catalogo (id_exame TEXT PRIMARY KEY, nome_amigavel TEXT);
            CREATE TABLE Condutas_Alta_Docs (
                id_doc INTEGER PRIMARY KEY, id_paciente INTEGER, criado_em TEXT, atualizado_em TEXT,
                status TEXT, entregue_em TEXT
            );
            CREATE TABLE Condutas_Alta_Itens (
                id_item INTEGER PRIMARY KEY, id_doc INTEGER, codigo TEXT, texto_paciente TEXT
            );
            INSERT INTO Pep_Evolucoes VALUES
                (101, 20, 'Paciente A', '2026-12-13', '{}', 'Evolução PEP assinada', 900, 'Nutricionista', 'CRN-6 1234', '2026-12-13T12:00:00', NULL),
                (102, 21, 'Paciente B', '2026-12-12', '{}', 'Não incluir', 901, 'Outro', 'CRN-6 9999', '2026-12-12T12:00:00', NULL);
            INSERT INTO Pep_Evolucao_Metadados VALUES
                (101, 31, 'Elaborador', '2026-12-13T12:00:00', '{"metas":{"kcal":1500}}', '{"confirmado":true}');
            INSERT INTO Pep_Evolucao_Equipe VALUES
                (101, 31, 'estagiario', 'Colaborador', NULL),
                (102, 32, 'estagiario', 'Não incluir', NULL);
            INSERT INTO Pep_Rascunhos VALUES
                (201, 22, 'Paciente C', '2026-12-13', '{"status":"em_revisao"}', 31, 'em_revisao', '2026-12-13T09:00:00', '2026-12-13T10:00:00'),
                (202, 23, 'Paciente D', '2026-12-12', '{"status":"rascunho"}', 32, 'rascunho', '2026-12-12T09:00:00', '2026-12-12T10:00:00');
            INSERT INTO Pep_Rascunho_Historico VALUES
                (1, 201, 31, 'atualizado', '{"texto":"versão auditada"}', '2026-12-13T10:00:00'),
                (2, 202, 32, 'atualizado', '{"texto":"não incluir"}', '2026-12-12T10:00:00');
            INSERT INTO Pep_Rascunho_Equipe VALUES (201, 31, 'estagiario'), (202, 32, 'estagiario');
            INSERT INTO Pep_Equipe VALUES
                (31, 'Colaborador', 'estagiario', NULL, 0, NULL, 1, '2026-12-01'),
                (32, 'Outro', 'estagiario', NULL, 0, NULL, 1, '2026-12-01');
            INSERT INTO Pep_Usuarios VALUES (900, 'nutri', 'salt-sensivel', 'hash-sensivel', X'0102');
            INSERT INTO Consultas VALUES
                (301, 24, '13/12/2026 10:15', 'Anamnese do dia', 'Conduta do dia', 'Exame do dia'),
                (302, 25, '12/12/2026 10:15', 'Não incluir', '', ''),
                (303, 28, '2026-12-13T14:00:00', 'Anamnese ISO', 'Conduta ISO', '');
            INSERT INTO Consulta_Dados_Estruturados VALUES
                (301, '{"queixa":"perda de apetite"}', 'Recordatório do dia', '{"peso":60}', '{"meta":1800}', '2026-12-13T10:15:00');
            INSERT INTO Consulta_Medicamentos VALUES (1, 301, 'Medicamento A', '10 mg');
            INSERT INTO Consulta_Metas VALUES (1, 301, 'Meta ambulatorial');
            INSERT INTO Consulta_Triagens VALUES (1, 301, 'NRS-2002', '{"pontuacao":3}');
            INSERT INTO Consulta_Recomendacoes VALUES (1, 301, 24, 401);
            INSERT INTO Recomendacoes_Docs VALUES (401, 'Recomendação clínica', 'recomendacoes_clinicas/segredo-local.docx');
            INSERT INTO Exames_Solicitados VALUES (1, 301, 'EXM-1');
            INSERT INTO Resultados_Exames VALUES (1, 301, 'EXM-1', 4.2);
            INSERT INTO Resultados_Exames_Referencias VALUES (301, 'EXM-1', 'Referência sintética');
            INSERT INTO Exames_Catalogo VALUES ('EXM-1', 'Exame sintético');
            INSERT INTO Condutas_Alta_Docs VALUES
                (501, 26, '2026-12-13T11:00:00', '2026-12-13T11:30:00', 'entregue', '2026-12-13T11:30:00'),
                (502, 27, '2026-12-12T11:00:00', '2026-12-12T11:30:00', 'entregue', '2026-12-12T11:30:00');
            INSERT INTO Condutas_Alta_Itens VALUES
                (1, 501, 'REN-01', 'Orientação entregue'),
                (2, 502, 'REN-02', 'Não incluir');
        """)
        conn.commit()
        conn.close()

        snap = fechamento_diario.criar_snapshot_diario(self.db, "2026-12-13")
        clinico = snap["secoes"]["clinico"]
        self.assertEqual([r["id_evolucao"] for r in clinico["Pep_Evolucoes"]], [101])
        self.assertEqual(clinico["Pep_Evolucao_Metadados"][0]["confirmacao_json"], '{"confirmado":true}')
        self.assertEqual(clinico["Pep_Evolucao_Equipe"][0]["nome_snapshot"], "Colaborador")
        self.assertEqual([r["id_rascunho"] for r in clinico["Pep_Rascunhos"]], [201])
        self.assertEqual(clinico["Pep_Rascunho_Historico"][0]["snapshot_json"], '{"texto":"versão auditada"}')
        self.assertEqual({r["id_consulta"] for r in clinico["Consultas"]}, {301, 303})
        self.assertEqual(clinico["Consulta_Dados_Estruturados"][0]["recordatorio_24h"], "Recordatório do dia")
        self.assertEqual(clinico["Consulta_Medicamentos"][0]["nome"], "Medicamento A")
        self.assertEqual(clinico["Consulta_Metas"][0]["descricao"], "Meta ambulatorial")
        self.assertEqual(clinico["Consulta_Triagens"][0]["instrumento"], "NRS-2002")
        self.assertEqual(clinico["Recomendacoes_Docs"][0]["id_recomendacao"], 401)
        self.assertNotIn("arquivo_relativo", clinico["Recomendacoes_Docs"][0])
        self.assertEqual(clinico["Exames_Catalogo"][0]["nome_amigavel"], "Exame sintético")
        self.assertEqual([r["id_doc"] for r in clinico["Condutas_Alta_Docs"]], [501])
        self.assertEqual(clinico["Condutas_Alta_Itens"][0]["codigo"], "REN-01")
        self.assertEqual(set(r["id_paciente"] for r in clinico["Pacientes"]), {20, 22, 24, 26, 28})
        serialized = fechamento_diario.serializar_snapshot(snap)
        self.assertNotIn("Pep_Usuarios", serialized)
        self.assertNotIn("salt-sensivel", serialized)
        self.assertNotIn("hash-sensivel", serialized)
        self.assertNotIn("assinatura", serialized)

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
        self.assertEqual(decodificado["schema_version"], 2)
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
