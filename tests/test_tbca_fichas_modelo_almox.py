# -*- coding: utf-8 -*-
"""Testa a proveniência das fichas TBCA, os vínculos de estoque e o menu demonstrativo."""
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

        linhas = []
        for i, codigo in enumerate(ga.CODIGOS_FICHAS_MODELO_DIETA_ORAL_TBCA, 1):
            alimento = ga.listar_alimentos(self.db, codigo, limite=2)[0]
            linhas.append({
                "id_item": i,
                "nome": "DEMONSTRAÇÃO — " + alimento["alimento"],
                "unidade": "un",
                "preco_unitario": None,
                "embalagem_qtd": 1000,
                "embalagem_un": "g",
                "tbca_id": codigo,
                "qtd": 0,
                "data_base": "2026-12-02",
            })
        ga.sincronizar_produtos_almox(self.db, linhas)

    def test_codigos_sao_exatamente_da_planilha_e_nao_incluem_itens_inventados(self):
        codigos = set(ga.CODIGOS_FICHAS_MODELO_DIETA_ORAL_TBCA)
        self.assertIn("C0054G", codigos)
        self.assertIn("C0020L", codigos)
        self.assertIn("C0055L", codigos)
        self.assertIn("C0006C", codigos)
        self.assertIn("C0110G", codigos)
        self.assertNotIn("C0084F", codigos)
        self.assertNotIn("C0078G", codigos)

    def test_cria_fichas_com_vinculos_tbca_e_catalogo_almox(self):
        resultado = ga.criar_fichas_modelo_dieta_oral_tbca(self.db)
        self.assertEqual(resultado["criados"], 12)
        self.assertEqual(resultado["pendencias_vinculo"], [])
        self.assertEqual(len(resultado["fichas"]), 12)
        fichas = {f["nome"]: ga.obter_ficha(self.db, f["id_ficha"]) for f in resultado["fichas"]}

        nome_salada = "DEMONSTRAÇÃO TBCA 2024 — Salada crua de acelga, cenoura e beterraba"
        nome_acomp = "DEMONSTRAÇÃO TBCA 2024 — Arroz branco com cenoura e feijão carioca com charque"
        nome_suco = "DEMONSTRAÇÃO TBCA 2024 — Suco de laranja"
        for nome in (nome_salada, nome_acomp, nome_suco):
            self.assertEqual(fichas[nome]["publico"], "revisar")
        self.assertEqual(len(fichas[nome_salada]["ingredientes"]), 0)
        self.assertIn("quantidade per capita", fichas[nome_salada]["descricao"].lower())
        self.assertIn("charque", fichas[nome_acomp]["descricao"].lower())
        self.assertIn("água", fichas[nome_suco]["descricao"].lower())

        for resumo in resultado["fichas"]:
            ficha = fichas[resumo["nome"]]
            for ingrediente in ficha["ingredientes"]:
                self.assertTrue(ingrediente["tbca_id"])
                self.assertIsNotNone(ingrediente["id_produto_mobile"])
                produto = next(
                    x for x in ga.listar_produtos_almox(self.db)
                    if x["id_mobile"] == ingrediente["id_produto_mobile"]
                )
                self.assertEqual(ingrediente["tbca_id"], produto["tbca_id"])
                self.assertTrue(produto["nome"].startswith("DEMONSTRAÇÃO —"))
                self.assertEqual(ingrediente["unidade"], "g")

        nome_lasanha = "DEMONSTRAÇÃO TBCA 2024 — Lasanha de frango"
        nome_farofa = "DEMONSTRAÇÃO TBCA 2024 — Farofa d'água"
        nome_mousse = "DEMONSTRAÇÃO TBCA 2024 — Mousse de limão"
        for nome in (nome_lasanha, nome_farofa, nome_mousse):
            ficha = fichas[nome]
            self.assertEqual(ficha["publico"], "paciente_sem_sal")
            self.assertTrue(ficha["ingredientes"])
            # O modelo sem sal não inclui o ID TBCA do sal adicionado.
            self.assertNotIn("C0020L", {x["tbca_id"] for x in ficha["ingredientes"]})
            calculo = ga.calcular_ficha(self.db, ficha["id_ficha"])
            self.assertGreater(calculo["nutrientes_per_capita"]["kcal"], 0)
            self.assertGreater(calculo["nutrientes_per_capita"]["proteina"], 0)
            self.assertTrue(all(x["vinculo_tbca_compativel"] for x in calculo["linhas"]))

        # Reimportar não duplica fichas.
        segunda = ga.criar_fichas_modelo_dieta_oral_tbca(self.db)
        self.assertEqual(segunda["criados"], 0)
        self.assertEqual(len(segunda["ignoradas_existentes"]), 12)

    def test_cardapio_tem_seis_refeicoes_e_calcula_adequacao_com_fichas_completas(self):
        resultado = ga.criar_cardapio_modelo_dieta_oral_tbca(self.db, "2026-12-02")
        self.assertTrue(resultado["cardapio_salvo"])
        self.assertEqual(resultado["preparacoes"], 9)
        self.assertEqual(
            set(resultado["refeicoes"]),
            {"desjejum", "colacao", "almoco", "lanche", "jantar", "ceia"},
        )
        menu = ga.listar_preparacoes_dia(self.db, "2026-12-02")
        self.assertEqual(len(menu), 9)
        self.assertTrue(all(x["id_ficha"] for x in menu))
        nomes = {x["nome"] for x in menu}
        self.assertNotIn(
            "DEMONSTRAÇÃO TBCA 2024 — Salada crua de acelga, cenoura e beterraba", nomes
        )
        self.assertNotIn(
            "DEMONSTRAÇÃO TBCA 2024 — Arroz branco com cenoura e feijão carioca com charque", nomes
        )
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
        self.assertEqual(len(adequacao["fichas"]), 9)
        self.assertGreater(adequacao["energia"]["percentual_meta"], 0)
        self.assertGreater(adequacao["proteina"]["percentual_meta"], 0)

    def test_ficha_revisar_nao_pode_ser_agendada_como_paciente_sem_sal(self):
        resultado = ga.criar_fichas_modelo_dieta_oral_tbca(self.db)
        salada = next(
            x for x in resultado["fichas"]
            if x["nome"].endswith("Salada crua de acelga, cenoura e beterraba")
        )
        with self.assertRaisesRegex(ValueError, "não está classificada como paciente"):
            ga.calcular_adequacao_oral(
                self.db, [{"id_ficha": salada["id_ficha"], "porcoes": 1}],
                meta_kcal=2000, meta_proteina=80
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
