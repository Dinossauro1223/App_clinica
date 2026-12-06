# -*- coding: utf-8 -*-
"""Regressões dos períodos, indicadores e Curva ABC do almoxarifado."""
import tempfile
import unittest
from datetime import date
from pathlib import Path

import almox_analise as analise
import almox_db as db


class TestPeriodoAnalise(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = str(Path(self.tmp.name) / "almox.db")
        db.inicializar(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def item(self, nome, categoria, preco):
        return db.salvar_item(self.path, {
            "nome": nome, "unidade": "un", "categoria": categoria, "valor_unitario": preco,
        })

    def test_intervalo_semanal_comeca_na_segunda_e_termina_no_domingo(self):
        inicio, fim = analise.periodo_datas("semana", "2026-12-06")
        self.assertEqual((inicio, fim), ("2026-11-30", "2026-12-06"))

    def test_intervalo_mensal_e_ano_bissexto(self):
        self.assertEqual(analise.periodo_datas("mes", "2024-02"), ("2024-02-01", "2024-02-29"))

    def test_intervalo_anual_e_validado(self):
        self.assertEqual(analise.periodo_datas("ano", "2026"), ("2026-01-01", "2026-12-31"))
        with self.assertRaisesRegex(ValueError, "ano válido"):
            analise.periodo_datas("ano", "2201")

    def test_meses_e_anos_disponiveis_sao_dinamicos(self):
        hoje = date(2026, 12, 6)
        self.assertEqual(analise.meses_disponiveis(self.path, hoje), ["2026-12"])
        self.assertEqual(analise.anos_disponiveis(self.path, hoje), [2026])
        arroz = self.item("Arroz", "Grãos e cereais", "5,00")
        db.registrar_movimento(self.path, "2026-10-03", arroz, "entrada", 5, "5,00")
        db.registrar_movimento(self.path, "2025-02-01", arroz, "entrada", 5, "5,00")
        self.assertEqual(analise.meses_disponiveis(self.path, hoje), ["2026-12", "2026-10", "2025-02"])
        self.assertEqual(analise.anos_disponiveis(self.path, hoje), [2026, 2025])

    def test_entradas_consumos_perdas_e_estornos_ficam_separados(self):
        arroz = self.item("Arroz", "Grãos e cereais", "5,00")
        feijao = self.item("Feijão", "Grãos e cereais", "8,00")
        db.registrar_movimento(self.path, "2026-12-01", arroz, "entrada", 20, "5,00")
        db.registrar_movimento(self.path, "2026-12-01", feijao, "entrada", 10, "8,00")
        consumo_arroz = db.registrar_movimento(self.path, "2026-12-02", arroz, "consumo", 4, refeicao="almoco")
        db.registrar_movimento(self.path, "2026-12-03", arroz, "perda", 1)
        db.registrar_movimento(self.path, "2026-12-03", feijao, "consumo", 2, refeicao="jantar")
        db.estornar_movimento(self.path, consumo_arroz, data="2026-12-04", justificativa="Registro duplicado")
        resumo = analise.analisar_periodo(self.path, "2026-12-01", "2026-12-04")
        self.assertEqual(resumo["totais"]["entradas"], 180.0)
        self.assertEqual(resumo["totais"]["consumo"], 16.0)
        self.assertEqual(resumo["totais"]["perdas"], 5.0)
        self.assertEqual(resumo["totais"]["estornos"], 1)
        self.assertEqual(resumo["totais"]["movimentos_consumo"], 1)
        self.assertEqual(resumo["curva_abc"][0]["nome"], "Feijão")
        self.assertEqual(resumo["curva_abc"][0]["custo"], 16.0)

    def test_estorno_em_competencia_posterior_reverte_custo_liquido_do_periodo(self):
        arroz = self.item("Arroz", "Grãos e cereais", "5,00")
        db.registrar_movimento(self.path, "2026-11-01", arroz, "entrada", 10, "5,00")
        movimento = db.registrar_movimento(
            self.path, "2026-11-02", arroz, "consumo", 2, refeicao="almoco"
        )
        db.estornar_movimento(
            self.path, movimento, data="2026-12-01", justificativa="Correção lançada no mês seguinte"
        )
        resumo = analise.analisar_periodo(self.path, "2026-12-01", "2026-12-31")
        self.assertEqual(resumo["totais"]["consumo"], -10.0)
        self.assertEqual(resumo["totais"]["estornos"], 1)
        self.assertEqual(resumo["totais"]["estornos_valor"], 10.0)
        self.assertEqual(resumo["curva_abc"], [])
        self.assertEqual(resumo["consumo_categoria"], [])

    def test_mesmo_nome_em_unidades_diferentes_nao_e_somado_na_abc(self):
        kg = db.salvar_item(self.path, {
            "nome": "Farinha", "unidade": "kg", "categoria": "Gêneros alimentícios", "valor_unitario": "5,00"
        })
        gramas = db.salvar_item(self.path, {
            "nome": "Farinha", "unidade": "g", "categoria": "Gêneros alimentícios", "valor_unitario": "0,005"
        })
        for iid, qtd, preco in ((kg, 2, "5,00"), (gramas, 100, "0,005")):
            db.registrar_movimento(self.path, "2026-11-01", iid, "entrada", qtd, preco)
            db.registrar_movimento(self.path, "2026-11-02", iid, "consumo", qtd, refeicao="almoco")
        resumo = analise.analisar_periodo(self.path, "2026-11-01", "2026-11-30")
        self.assertEqual({x["unidade"] for x in resumo["curva_abc"]}, {"kg", "g"})
        self.assertEqual(len(resumo["curva_abc"]), 2)

    def test_curva_abc_usa_custo_liquido_de_consumo_e_limiares(self):
        a = self.item("Insumo A", "Outros", "1,00")
        b = self.item("Insumo B", "Outros", "1,00")
        c = self.item("Insumo C", "Outros", "1,00")
        for iid, qtd in ((a, 80), (b, 15), (c, 5)):
            db.registrar_movimento(self.path, "2026-11-02", iid, "entrada", qtd, "1,00")
            db.registrar_movimento(self.path, "2026-11-03", iid, "consumo", qtd, refeicao="almoco")
        resumo = analise.analisar_periodo(self.path, "2026-11-01", "2026-11-30")
        self.assertEqual([x["classe"] for x in resumo["curva_abc"]], ["A", "B", "C"])
        self.assertEqual([x["acumulado"] for x in resumo["curva_abc"]], [80.0, 95.0, 100.0])
        self.assertEqual(resumo["total_abc"], 100.0)

    def test_dados_vazios_nao_criam_divisoes_por_zero(self):
        resumo = analise.analisar_periodo(self.path, "2026-11-01", "2026-11-30")
        self.assertEqual(resumo["curva_abc"], [])
        self.assertEqual(resumo["totais"]["consumo"], 0)
        grupos = analise.especificar_graficos(resumo, "novembro de 2026")
        self.assertEqual([g["id"] for g in grupos], ["entradas", "uso", "perdas"])
        self.assertTrue(all(spec[2]["tipo"] == "vazio" for g in grupos for spec in g["graficos"]))

    def test_especificacoes_de_graficos_explicam_o_indicador(self):
        resumo = analise.analisar_periodo(self.path, "2026-11-01", "2026-11-30")
        grupos = analise.especificar_graficos(resumo, "novembro de 2026")
        for grupo in grupos:
            for _, _, spec in grupo["graficos"]:
                self.assertTrue(spec["descricao"])
                self.assertIn("periodo", spec)

    def test_curva_abc_tem_grafico_pareto_colorido_e_tabela_completa(self):
        a = self.item("Insumo A", "Outros", "1,00")
        b = self.item("Insumo B", "Outros", "1,00")
        for iid, qtd in ((a, 80), (b, 20)):
            db.registrar_movimento(self.path, "2026-11-02", iid, "entrada", qtd, "1,00")
            db.registrar_movimento(self.path, "2026-11-03", iid, "consumo", qtd, refeicao="almoco")
        resumo = analise.analisar_periodo(self.path, "2026-11-01", "2026-11-30")
        spec = analise.especificar_curva_abc(resumo, "novembro de 2026")
        self.assertEqual(spec["tipo"], "barras_h")
        self.assertEqual([x["cor"] for x in spec["itens"]], ["#1b5e20", "#ef6c00"])
        self.assertIn("tabela abaixo", spec["descricao"])
        self.assertEqual(spec["total"], resumo["total_abc"])

    def test_grafico_pareto_sem_consumo_mostra_estado_vazio(self):
        resumo = analise.analisar_periodo(self.path, "2026-11-01", "2026-11-30")
        spec = analise.especificar_curva_abc(resumo, "novembro de 2026")
        self.assertEqual(spec["tipo"], "vazio")
        self.assertTrue(spec["descricao"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
