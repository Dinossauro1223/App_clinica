# -*- coding: utf-8 -*-
"""Testes do relatório mensal de retiradas e da classificação ABC."""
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

    def item(self, nome, preco):
        return db.salvar_item(self.path, {"nome": nome, "unidade": "kg",
            "categoria": "Gêneros alimentícios", "valor_unitario": preco})

    def test_classificacao_abc_por_custo_acumulado(self):
        dados = [
            {"item":"Arroz","custo_total":800},
            {"item":"Feijão","custo_total":150},
            {"item":"Óleo","custo_total":50},
        ]
        resultado = exp.classificar_abc(dados)
        self.assertEqual([x["classe_abc"] for x in resultado], ["A", "B", "C"])
        self.assertAlmostEqual(sum(x["participacao"] for x in resultado), 100)

    def test_lista_periodo_ignora_entradas_e_estornos(self):
        arroz = self.item("Arroz", "5,00")
        feijao = self.item("Feijão", "8,00")
        db.registrar_movimento(self.path, "2026-12-02", arroz, "entrada", 20, "5,00")
        original = db.registrar_movimento(self.path, "2026-12-02", arroz, "consumo", 2, refeicao="almoco", usuario="Equipe A")
        db.registrar_movimento(self.path, "2026-12-02", arroz, "consumo", 1, refeicao="jantar", usuario="Equipe B")
        db.registrar_movimento(self.path, "2026-12-02", feijao, "entrada", 10, "8,00")
        db.registrar_movimento(self.path, "2026-12-02", feijao, "consumo", 2, refeicao="almoco", usuario="Equipe C")
        db.estornar_movimento(self.path, original, data="2026-12-02", justificativa="Duplicidade")
        retiradas = db.listar_retiradas_periodo(self.path, "2026-12-01", "2026-12-31")
        self.assertEqual(len(retiradas), 2)
        self.assertEqual({x["usuario"] for x in retiradas}, {"Equipe B", "Equipe C"})

    def test_pdf_tem_resumo_grafico_abc_e_colunas_impares_esquerda_pares_direita(self):
        arroz = self.item("Arroz", "5,00")
        db.registrar_movimento(self.path, "2026-12-02", arroz, "entrada", 20, "5,00")
        db.registrar_movimento(self.path, "2026-12-02", arroz, "consumo", 2, refeicao="almoco", usuario="Equipe Par")
        db.registrar_movimento(self.path, "2026-12-03", arroz, "consumo", 1, refeicao="jantar", usuario="Equipe Impar")
        holder = {}
        def factory(**kwargs):
            holder["pdf"] = FakePDF(**kwargs)
            return holder["pdf"]
        destino = os.path.join(self.tmp.name, "retiradas.pdf")
        exp.exportar_relatorio_retiradas_pdf(self.path, destino, 2026, 12, pdf_factory=factory)
        pdf = holder["pdf"]
        textos = [x[3] for x in pdf.textos]
        for esperado in ("RELATORIO MENSAL DE RETIRADAS", "CUSTO DAS RETIRADAS POR DIA",
                         "CLASSIFICACAO ABC POR CUSTO", "DIA 02 - PAR", "DIA 01 - IMPAR",
                         "DIA 03 - IMPAR", "Equipe Par", "Equipe Impar"):
            self.assertTrue(any(esperado in t for t in textos), esperado)
        posicoes = {texto: x for x, y, _, texto in pdf.textos if texto.startswith("DIA 02 - PAR") or texto.startswith("DIA 03 - IMPAR")}
        self.assertLess(posicoes["DIA 03 - IMPAR"], posicoes["DIA 02 - PAR"])
        self.assertGreater(os.path.getsize(destino), 500)


if __name__ == "__main__":
    unittest.main(verbosity=2)
