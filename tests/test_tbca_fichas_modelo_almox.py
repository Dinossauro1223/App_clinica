# -*- coding: utf-8 -*-
"""Integração entre TBCA 2024, produtos vinculados do Almoxarifado e cardápio oral."""
import tempfile
import unittest
from pathlib import Path

import gestao_alimentar_db as ga

try:
    import openpyxl
except ImportError:  # pragma: no cover
    openpyxl = None


@unittest.skipIf(openpyxl is None, "openpyxl não instalado")
class TestFichasDemoTbcaAlmox(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = str(Path(self.tmp.name) / "nutrilab.db")
        ga.inicializar(self.db)
        arquivo = Path(self.tmp.name) / "tbca_teste.xlsx"
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "TBCA (2024)"
        ws.append(["ID", "ALIMENTO", "Kcal", "Proteína", "Carboidrato", "Lipídio"])
        for i, codigo in enumerate(ga.CODIGOS_FICHAS_MODELO_DIETA_ORAL_TBCA, 1):
            ws.append([codigo, f"Alimento {codigo}", 80 + i, 5 + i / 10, 10, 2])
        wb.save(arquivo)
        ga.importar_tbca_excel(self.db, str(arquivo))

        # Espelho sintético equivalente ao catálogo mobile: um produto de estoque
        # demonstrativo por alimento, todos com código TBCA correspondente.
        linhas = []
        for i, codigo in enumerate(ga.CODIGOS_FICHAS_MODELO_DIETA_ORAL_TBCA, 1):
            alimento = ga.listar_alimentos(self.db, codigo, limite=2)[0]
            unidade = "ml" if codigo in {"C0021L", "C0145H", "C0044G", "C0038C"} else "g"
            linhas.append({
                "id_item": i,
                "nome": "DEMONSTRAÇÃO — " + alimento["alimento"],
                "unidade": "un",
                "preco_unitario": None,
                "embalagem_qtd": 1000,
                "embalagem_un": unidade,
                "tbca_id": codigo,
                "qtd": 0,
                "data_base": "2026-12-02",
            })
        ga.sincronizar_produtos_almox(self.db, linhas)

    def test_cria_fichas_com_vinculos_tbca_e_almox_compativeis(self):
        resultado = ga.criar_fichas_modelo_dieta_oral_tbca(self.db)
        self.assertEqual(resultado["criados"], 8)
        self.assertEqual(resultado["pendencias_vinculo"], [])
        self.assertEqual(len(resultado["fichas"]), 8)

        for resumo in resultado["fichas"]:
            ficha = ga.obter_ficha(self.db, resumo["id_ficha"])
            self.assertEqual(ficha["publico"], "paciente_sem_sal")
            self.assertGreater(len(ficha["ingredientes"]), 0)
            for ingrediente in ficha["ingredientes"]:
                self.assertTrue(ingrediente["tbca_id"])
                self.assertIsNotNone(ingrediente["id_produto_mobile"])
                self.assertEqual(ingrediente["tbca_id"], ingrediente["alimento_tbca"] and
                                 next(x["tbca_id"] for x in ga.listar_produtos_almox(self.db)
                                      if x["id_mobile"] == ingrediente["id_produto_mobile"]))
                self.assertTrue(ingrediente["nome_produto"].startswith("DEMONSTRAÇÃO —"))
            calculo = ga.calcular_ficha(self.db, ficha["id_ficha"])
            self.assertGreater(calculo["nutrientes_per_capita"]["kcal"], 0)
            self.assertGreater(calculo["nutrientes_per_capita"]["proteina"], 0)
            self.assertTrue(all(x["vinculo_tbca_compativel"] for x in calculo["linhas"]))

        segunda = ga.criar_fichas_modelo_dieta_oral_tbca(self.db)
        self.assertEqual(segunda["criados"], 0)
        self.assertEqual(len(segunda["ignoradas_existentes"]), 8)

    def test_cardapio_inclui_seis_refeicoes_e_calcula_adequacao_oral(self):
        resultado = ga.criar_cardapio_modelo_dieta_oral_tbca(self.db, "2026-12-02")
        self.assertTrue(resultado["cardapio_salvo"])
        self.assertEqual(resultado["preparacoes"], 15)
        menu = ga.listar_preparacoes_dia(self.db, "2026-12-02")
        self.assertEqual(len(menu), 15)
        self.assertEqual({x["refeicao"] for x in menu},
                         {"desjejum", "colacao", "almoco", "lanche", "jantar", "ceia"})
        self.assertTrue(all(x["id_ficha"] for x in menu))
        fichas = [{"id_ficha": x["id_ficha"], "porcoes": 1} for x in menu]
        adequacao = ga.calcular_adequacao_oral(
            self.db, fichas_consumidas=fichas, meta_kcal=2000, meta_proteina=80
        )
        self.assertTrue(adequacao["energia"]["completo"])
        self.assertTrue(adequacao["proteina"]["completo"])
        self.assertGreater(adequacao["energia"]["oferta_alimentacao"], 0)
        self.assertGreater(adequacao["proteina"]["oferta_alimentacao"], 0)
        self.assertIsNotNone(adequacao["energia"]["percentual_meta"])
        self.assertIsNotNone(adequacao["proteina"]["percentual_meta"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
