# -*- coding: utf-8 -*-
"""Testes da ficha clínica de dieta, receitas TBCA e exportação documental."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from docx import Document

import ficha_dieta_clinica as fd
import gestao_alimentar_db as ga


class TestFichaDietaClinica(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.pasta = Path(tmp.name)
        self.db = str(self.pasta / "nutrilab.db")
        fd.inicializar(self.db)
        conn = ga.conectar(self.db)
        try:
            conn.execute(
                """INSERT INTO GA_TBCA_Alimentos
                   (id_tbca,alimento,kcal,proteina,carboidrato,lipidio,
                    fibra,sodio,importado_em)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                ("TBCA-TESTE-001", "Alimento sintético para teste",
                 200, 10, 30, 5, 4, 40, "2026-12-30T12:00:00-03:00"),
            )
            conn.commit()
        finally:
            conn.close()

    def test_classificacao_de_exame_usa_intervalo_do_laudo(self):
        self.assertEqual(
            fd.classificar_exame("4,2", "3,5", "5,0"),
            "Dentro do intervalo informado",
        )
        self.assertEqual(
            fd.classificar_exame("3,2", "3,5", "5,0"),
            "Abaixo do intervalo informado",
        )
        self.assertEqual(
            fd.classificar_exame("5,5", "3,5", "5,0"),
            "Acima do intervalo informado",
        )
        self.assertEqual(
            fd.classificar_exame("4,0"),
            "Sem intervalo de referência",
        )
        self.assertEqual(
            fd.classificar_exame("4,0", "5,0", "3,0"),
            "Intervalo inválido",
        )

    def test_sugestoes_laboratoriais_sao_referenciadas_e_nao_diagnosticam(self):
        ferritina = fd.sugestao_implicacao_exame(
            "Ferritina sérica", "Abaixo do intervalo informado"
        )
        self.assertIn("PCR/AGP", ferritina["implicacoes"])
        self.assertIn("who.int", ferritina["fonte"])

        albumina = fd.sugestao_implicacao_exame(
            "Albumina", "Abaixo do intervalo informado"
        )
        self.assertIn("Não deve ser usada isoladamente", albumina["implicacoes"])
        self.assertIn("doi.org/10.1002/ncp.10588", albumina["fonte"])

        hba1c = fd.sugestao_implicacao_exame(
            "HbA1c", "Acima do intervalo informado"
        )
        self.assertIn("2–3 meses", hba1c["implicacoes"])
        self.assertIn("2026", hba1c["fonte"])

        renal = fd.sugestao_implicacao_exame(
            "Creatinina", "Acima do intervalo informado"
        )
        self.assertIn("3 meses", renal["implicacoes"])
        self.assertIn("kdigo.org", renal["fonte"])

        self.assertIsNone(fd.sugestao_implicacao_exame(
            "Exame sem regra cadastrada", "Acima do intervalo informado"
        ))
        albuminuria = fd.sugestao_implicacao_exame(
            "Relação albumina/creatinina urinária", "Acima do intervalo informado"
        )
        self.assertIn("kdigo.org", albuminuria["fonte"])
        glicose = fd.sugestao_implicacao_exame(
            "Glicemia de jejum", "Acima do intervalo informado"
        )
        self.assertIn("Standards of Care in Diabetes—2026", glicose["fonte"])

        self.assertIsNone(fd.sugestao_implicacao_exame(
            "Hemoglobina", "Acima do intervalo informado"
        ))
        self.assertIsNone(fd.sugestao_implicacao_exame(
            "HbA1c", "Abaixo do intervalo informado"
        ))
        self.assertIsNone(fd.sugestao_implicacao_exame(
            "Ferritina", "Dentro do intervalo informado"
        ))

    def test_nova_preparacao_clinica_usa_tbca_sem_item_de_almoxarifado(self):
        identificador = fd.salvar_preparacao(
            self.db, "Preparação clínica teste", "Preparação", 2,
            [{
                "tbca_id": "TBCA-TESTE-001",
                "quantidade_g": 100,
                "medida_caseira": "1 porção",
            }],
            descricao="Receita sintética.",
            modo_preparo="Misturar e cozinhar.",
            rendimento_texto="2 porções de 50 g",
        )
        receita = fd.obter_preparacao(self.db, "clinica", identificador)
        self.assertEqual(receita["nome"], "Preparação clínica teste")
        self.assertEqual(receita["rendimento"], 2)
        self.assertEqual(receita["nutrientes_por_porcao"]["kcal"], 100)
        self.assertEqual(receita["nutrientes_por_porcao"]["proteina"], 5)
        self.assertEqual(receita["ingredientes"][0]["medida_caseira"], "1 porção")

        conn = ga.conectar(self.db)
        try:
            vinculados = conn.execute(
                "SELECT COUNT(*) FROM GA_Produtos_Almox WHERE nome=?",
                ("Preparação clínica teste",),
            ).fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(vinculados, 0)

        catalogo = fd.listar_preparacoes(self.db, "clínica teste")
        self.assertTrue(any(
            item["origem"] == "clinica" and item["id"] == identificador
            for item in catalogo
        ))

    def test_ficha_existente_marca_macros_parciais_como_incompletos(self):
        calculo = {
            "ficha": {
                "nome": "Receita antiga", "categoria": "Prato",
                "porcoes": 2, "descricao": "", "modo_preparo": "Cozinhar",
                "etapas_preparo": [],
            },
            "nutrientes_per_capita": {
                "kcal": 150, "proteina": 8, "carboidrato": 20, "lipidio": 4,
            },
            "nutrientes_faltantes": {
                "kcal": 0, "proteina": 1, "carboidrato": 0, "lipidio": 0,
            },
            "linhas": [{
                "nome": "Ingrediente de teste", "tbca_id": "TBCA-TESTE-001",
                "qtd_per_capita": 50, "unidade": "g", "medida_caseira": "1/2 unidade",
            }],
        }
        with patch.object(ga, "calcular_ficha", return_value=calculo):
            receita = fd.obter_preparacao(self.db, "gestao_alimentar", 123)
        self.assertEqual(receita["nutrientes_por_porcao"]["kcal"], 150)
        self.assertIsNone(receita["nutrientes_por_porcao"]["proteina"])
        self.assertIn("proteina", receita["nutrientes_incompletos"])

    def test_comparacao_de_substituicoes_considera_macros_por_porcao(self):
        principal = {"nutrientes_por_porcao": {
            "kcal": 200, "proteina": 10, "carboidrato": 30, "lipidio": 5,
        }}
        alternativa = {"nutrientes_por_porcao": {
            "kcal": 220, "proteina": 12, "carboidrato": 27, "lipidio": 6,
        }}
        resultado = fd.comparar_substituicao(principal, alternativa)
        self.assertEqual(resultado["kcal"], 10.0)
        self.assertEqual(resultado["proteina"], 20.0)
        self.assertEqual(resultado["carboidrato"], -10.0)
        self.assertEqual(resultado["lipidio"], 20.0)

    def test_resumo_nao_apresenta_zero_kcal_sem_preparacoes(self):
        resumo = fd._resumo_dieta({
            "refeicoes": [{
                "nome": "Desjejum",
                "preparacoes": [],
            }],
        })
        self.assertIsNone(resumo["kcal_dia"])
        self.assertIsNone(resumo["macros_dia"]["proteina"])
        self.assertEqual(resumo["kcal_por_refeicao"], [("Desjejum", None)])

    def test_limita_duas_substituicoes_por_refeicao(self):
        dados = {
            "paciente_nome": "Paciente de Teste",
            "data_atendimento": "2026-12-30",
            "refeicoes": [{
                "nome": "Almoço",
                "horario": "12:00",
                "preparacoes": [
                    {"papel": "principal"},
                    {"papel": "substituicao"},
                    {"papel": "substituicao"},
                    {"papel": "substituicao"},
                ],
            }],
        }
        with self.assertRaisesRegex(fd.ErroFichaDieta, "no máximo duas"):
            fd.salvar_ficha_dieta(self.db, dados)

    def test_salva_e_recupera_anamnese_refeicoes_e_combinados(self):
        dados = {
            "id_paciente": 15,
            "paciente_nome": "Paciente Sintético",
            "data_atendimento": "2026-12-30",
            "anamnese": {
                "identificacao": {"idade": "34", "genero": "Feminino"},
                "social": {"possui_geladeira": True},
                "historico_doencas": ["DM", "HAS"],
                "metas": {"energia_kcal_dia": "1800"},
            },
            "refeicoes": [{
                "nome": "Desjejum", "horario": "07:00",
                "recordatorio": "Pão e leite",
                "preparacoes": [{"papel": "principal", "quantidade_porcoes": 1}],
            }],
            "combinados": ["Beber água ao longo do dia."],
        }
        identificador = fd.salvar_ficha_dieta(self.db, dados)
        recuperado = fd.obter_ficha_dieta(self.db, identificador)
        self.assertEqual(recuperado["id_paciente"], 15)
        self.assertEqual(recuperado["anamnese"]["historico_doencas"], ["DM", "HAS"])
        self.assertEqual(recuperado["refeicoes"][0]["recordatorio"], "Pão e leite")
        self.assertEqual(recuperado["combinados"], ["Beber água ao longo do dia."])

    def test_exporta_docx_e_pdf_com_cabecalho_e_tabela_de_quatro_colunas(self):
        identificador = fd.salvar_ficha_dieta(self.db, {
            "paciente_nome": "Maria de Souza",
            "data_atendimento": "2026-12-30",
            "anamnese": {
                "identificacao": {"idade": "40", "peso_kg": "70"},
                "social": {"escolaridade": "Ensino médio", "possui_geladeira": False},
                "metas": {"energia_kcal_dia": "1800"},
            },
            "refeicoes": [{
                "nome": "Almoço", "horario": "12:00", "recordatorio": "Arroz e feijão",
                "preparacoes": [],
            }],
            "combinados": ["Beber água em intervalos regulares."],
        })
        caminho_docx = self.pasta / "ficha_dieta.docx"
        caminho_pdf = self.pasta / "ficha_dieta.pdf"

        fd.exportar_docx(self.db, identificador, caminho_docx)
        fd.exportar_pdf(self.db, identificador, caminho_pdf)

        self.assertTrue(caminho_docx.is_file())
        self.assertGreater(caminho_docx.stat().st_size, 0)
        self.assertTrue(caminho_pdf.is_file())
        self.assertGreater(caminho_pdf.stat().st_size, 0)

        documento = Document(caminho_docx)
        self.assertEqual(documento.paragraphs[0].text, "MARIA DE SOUZA")
        texto = "\n".join(p.text for p in documento.paragraphs)
        self.assertIn("DIETA PROPOSTA", texto)
        self.assertIn("Nutricionista responsável:", texto)
        self.assertIn("Possui geladeira: Não", texto)
        titulos = [p.text for p in documento.paragraphs]
        self.assertLess(titulos.index("FICHAS DAS PREPARAÇÕES"),
                        titulos.index("ANAMNESE E AVALIAÇÃO NUTRICIONAL"))
        self.assertEqual(len(documento.tables[0].columns), 4)
        self.assertEqual(
            [cell.text for cell in documento.tables[0].rows[0].cells],
            ["Refeição / horário", "Preparação do paciente", "Substituição 1", "Substituição 2"],
        )


if __name__ == "__main__":
    unittest.main()
