# -*- coding: utf-8 -*-
"""Testes do relatório mensal de retiradas, ABC, auditoria e planejamento de compras."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import almox_db as db
import almox_export as exp
from fake_fpdf import FakePDF


class TestRelatorioRetiradas(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = str(Path(self.tmp.name) / "clinica.db")
        db.inicializar(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def item(self, nome, preco, minimo=0):
        return db.salvar_item(self.path, {"nome": nome, "unidade": "kg",
            "categoria": "Generos alimenticios", "valor_unitario": preco, "estoque_minimo": minimo})

    def test_classificacao_abc_por_custo_acumulado(self):
        dados = [{"item": "Arroz", "custo_total": 800},
                 {"item": "Feijao", "custo_total": 150},
                 {"item": "Oleo", "custo_total": 50}]
        resultado = exp.classificar_abc(dados)
        self.assertEqual([x["classe_abc"] for x in resultado], ["A", "B", "C"])
        self.assertAlmostEqual(sum(x["participacao"] for x in resultado), 100)

    def test_estorno_preserva_retirada_e_identifica_data(self):
        arroz = self.item("Arroz", "5,00")
        db.registrar_movimento(self.path, "2026-12-02", arroz, "entrada", 20, "5,00")
        original = db.registrar_movimento(self.path, "2026-12-02", arroz, "consumo", 2, refeicao="almoco", usuario="Equipe A")
        db.registrar_movimento(self.path, "2026-12-02", arroz, "consumo", 1, refeicao="jantar", usuario="Equipe B")
        db.estornar_movimento(self.path, original, data="2027-01-03", justificativa="Duplicidade")
        retiradas = db.listar_retiradas_periodo(self.path, "2026-12-01", "2026-12-31")
        self.assertEqual(len(retiradas), 2)
        estornada = next(x for x in retiradas if x["id_movimento"] == original)
        self.assertEqual(estornada["estornado_em"], "2027-01-03")
        abc, _ = exp.consolidar_retiradas(retiradas)
        self.assertEqual(len(abc), 1)
        self.assertEqual(abc[0]["quantidade"], 1)

    def test_resumo_tem_comparacao_perdas_responsavel_e_subtotais(self):
        arroz = self.item("Arroz integral de grao longo com descricao extensa para testar quebra de linha", "5,00", 10)
        db.registrar_movimento(self.path, "2026-11-02", arroz, "entrada", 50, "5,00")
        db.registrar_movimento(self.path, "2026-11-02", arroz, "consumo", 3, refeicao="almoco", usuario="Equipe A")
        db.registrar_movimento(self.path, "2026-12-02", arroz, "consumo", 2, refeicao="almoco", usuario="Equipe com nome longo que precisa ser quebrado sem invadir a coluna ao lado")
        db.registrar_movimento(self.path, "2026-12-03", arroz, "perda", 1, observacao="Avaria no recebimento com justificativa extensa que nao pode ser truncada", usuario=None)
        holder = {}
        def factory(**kwargs):
            holder["pdf"] = FakePDF(**kwargs)
            return holder["pdf"]
        destino = os.path.join(self.tmp.name, "retiradas.pdf")
        exp.exportar_relatorio_retiradas_pdf(self.path, destino, 2026, 12, pdf_factory=factory)
        pdf = holder["pdf"]
        textos = [x[3] for x in pdf.textos]
        for esperado in ("VARIACAO MENSAL", "DISTRIBUICAO POR TIPO DE SAIDA",
                         "DISTRIBUICAO POR REFEICAO", "CLASSIFICACAO ABC DOS ITENS",
                         "SUBTOTAL LIQUIDO", "Responsavel:", "Obs.:",
                         "PLANEJAMENTO DE AQUISICOES"):
            self.assertTrue(any(esperado in t for t in textos), esperado)
        self.assertTrue(any("Avaria no recebimento" in t for t in textos))
        self.assertTrue(any("Classe anterior" in t for t in textos))
        self.assertGreater(os.path.getsize(destino), 500)

    def test_abc_tem_quantidade_movimentos_e_custo_unitario(self):
        arroz = self.item("Arroz", "5,00")
        db.registrar_movimento(self.path, "2026-12-02", arroz, "entrada", 20, "5,00")
        db.registrar_movimento(self.path, "2026-12-02", arroz, "consumo", 2, refeicao="almoco", usuario="Equipe")
        db.registrar_movimento(self.path, "2026-12-03", arroz, "consumo", 1, refeicao="jantar", usuario="Equipe")
        holder = {}
        def factory(**kwargs):
            holder["pdf"] = FakePDF(**kwargs)
            return holder["pdf"]
        exp.exportar_relatorio_retiradas_pdf(self.path, os.path.join(self.tmp.name, "a.pdf"), 2026, 12, pdf_factory=factory)
        textos = [x[3] for x in holder["pdf"].textos]
        self.assertTrue(any("QUANTIDADE" in t for t in textos))
        self.assertTrue(any("CUSTO/UN." in t for t in textos))
        self.assertTrue(any("Classe anterior" in t for t in textos))

    def test_colunas_impares_esquerda_pares_direita_e_textos_sem_corte(self):
        arroz = self.item("Arroz com nome de produto muito longo para caber na coluna", "5,00")
        db.registrar_movimento(self.path, "2026-12-02", arroz, "entrada", 20, "5,00")
        db.registrar_movimento(self.path, "2026-12-02", arroz, "consumo", 2, refeicao="almoco", usuario="Equipe Par")
        db.registrar_movimento(self.path, "2026-12-03", arroz, "consumo", 1, refeicao="jantar", usuario="Equipe Impar",
                               observacao="Observacao completa que deve aparecer sem ser cortada mesmo quando ultrapassa quarenta e dois caracteres")
        holder = {}
        def factory(**kwargs):
            holder["pdf"] = FakePDF(**kwargs)
            return holder["pdf"]
        exp.exportar_relatorio_retiradas_pdf(self.path, os.path.join(self.tmp.name, "b.pdf"), 2026, 12, pdf_factory=factory)
        pdf = holder["pdf"]
        posicoes = {t: x for _, x, _, t, _ in pdf.textos if t.startswith("DIA 02 - PAR") or t.startswith("DIA 03 - IMPAR")}
        self.assertLess(posicoes["DIA 03 - IMPAR"], posicoes["DIA 02 - PAR"])
        textos = [x[3] for x in pdf.textos]
        self.assertTrue(any("Observacao completa que deve aparecer" in t for t in textos))
        texto_renderizado = " ".join(textos)
        self.assertIn("ultrapassa quarenta e dois caracteres", texto_renderizado)


if __name__ == "__main__":
    unittest.main(verbosity=2)
