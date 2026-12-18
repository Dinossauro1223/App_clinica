# -*- coding: utf-8 -*-
"""Testes de pedidos de reposição e prazo médio calculado com datas reais."""
import tempfile
import unittest
from pathlib import Path
import almox_db
import almox_reposicao as repo
import gestao_alimentar_db as ga

class TestReposicaoAlmox(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name) / "clinica.db")
        almox_db.inicializar(self.db)
        repo.inicializar(self.db)
        self.item = almox_db.salvar_item(self.db, {
            "nome": "Arroz", "unidade": "kg",
            "categoria": "Gêneros alimentícios", "valor_unitario": "5,00"
        })

    def tearDown(self):
        self.tmp.cleanup()

    def test_recebimento_registra_entrada_e_prazo_real(self):
        pedido = repo.solicitar(self.db, self.item, "10", solicitado_por="Ana",
                                fornecedor="Fornecedor A", quando="2026-11-01")
        self.assertEqual(almox_db.obter_item(self.db, self.item)["saldo"], 0)
        movimento = repo.receber(self.db, pedido, recebido_por="Bia", quando="2026-11-06")
        self.assertEqual(almox_db.obter_item(self.db, self.item)["saldo"], 10)
        registro = repo.listar(self.db)[0]
        self.assertEqual(registro["status"], "recebido")
        self.assertEqual(registro["solicitado_por"], "Ana")
        self.assertEqual(registro["recebido_por"], "Bia")
        self.assertEqual(registro["id_movimento"], movimento)
        prazo = repo.prazos_medios(self.db)[0]
        self.assertEqual(prazo["pedidos_recebidos"], 1)
        self.assertEqual(prazo["prazo_medio_dias"], 5.0)

    def test_pedido_aberto_nao_entra_na_media(self):
        repo.solicitar(self.db, self.item, 4, quando="2026-11-01")
        self.assertEqual(repo.prazos_medios(self.db)[0]["pedidos_recebidos"], 0)
        self.assertIsNone(repo.prazos_medios(self.db)[0]["prazo_medio_dias"])
        self.assertEqual(repo.prazos_medios(self.db)[0]["pedidos_pendentes"], 1)

    def test_nao_permite_recebimento_duplicado_ou_antes_da_solicitacao(self):
        pedido = repo.solicitar(self.db, self.item, 2, quando="2026-11-10")
        with self.assertRaisesRegex(ValueError, "não pode anteceder"):
            repo.receber(self.db, pedido, quando="2026-11-09")
        repo.receber(self.db, pedido, quando="2026-11-10")
        with self.assertRaisesRegex(ValueError, "já foi finalizado"):
            repo.receber(self.db, pedido, quando="2026-11-11")
        self.assertEqual(almox_db.obter_item(self.db, self.item)["saldo"], 2)

    def test_item_sem_preco_exige_preco_no_recebimento(self):
        item = almox_db.salvar_item(self.db, {
            "nome": "Feijão", "unidade": "kg",
            "categoria": "Gêneros alimentícios"
        })
        pedido = repo.solicitar(self.db, item, 3, quando="2026-11-01")
        with self.assertRaisesRegex(ValueError, "Informe o valor unitário"):
            repo.receber(self.db, pedido, quando="2026-11-02")
        repo.receber(self.db, pedido, quando="2026-11-02", valor_unitario="8,50")
        self.assertEqual(almox_db.obter_item(self.db, item)["saldo"], 3)

    def test_recebimento_calcula_preco_unitario_a_partir_do_custo_total(self):
        item = almox_db.salvar_item(self.db, {
            "nome": "Fórmula enteral", "unidade": "un",
            "categoria": "Dietas enterais", "embalagem_qtd": "1000",
            "embalagem_un": "ml"
        })
        pedido = repo.solicitar(self.db, item, 12, quando="2026-11-01")
        repo.receber(self.db, pedido, quando="2026-11-03",
                     quantidade_recebida="10", valor_total_compra="250,00")
        produto = almox_db.obter_item(self.db, item)
        self.assertAlmostEqual(produto["valor_unitario"], 25.0)
        movimento = almox_db.listar_movimentos(self.db, id_item=item)[0]
        self.assertEqual(movimento["quantidade"], 10)
        self.assertAlmostEqual(movimento["valor_unitario"], 25.0)
        self.assertAlmostEqual(movimento["valor_total"], 250.0)
        registro = repo.listar(self.db)[0]
        self.assertEqual(registro["quantidade_recebida"], 10)
        self.assertAlmostEqual(registro["custo_total_recebido"], 250.0)
        self.assertEqual(produto["embalagem_qtd"], 1000)
        self.assertEqual(produto["embalagem_un"], "ml")

        # O espelho da Gestão Alimentar usa o preço da embalagem e converte a ficha para R$/ml.
        ga.inicializar(self.db)
        ga.sincronizar_produtos_almox(self.db, [{
            "id_item": item, "nome": "Fórmula enteral", "unidade": "un",
            "preco_unitario": 25.0, "embalagem_qtd": 1000, "embalagem_un": "ml",
            "qtd": 10, "data_base": "2026-11-03"
        }])
        ficha = ga.salvar_ficha(self.db, "Teste de dieta enteral", "Dieta enteral", 1, [{
            "nome": "Fórmula enteral", "id_produto_mobile": item,
            "unidade": "ml", "qtd_per_capita": 200, "fator_correcao": 1
        }])
        calculo = ga.calcular_ficha(self.db, ficha)
        self.assertAlmostEqual(calculo["linhas"][0]["custo_total"], 5.0)
        self.assertAlmostEqual(calculo["custo_por_porcao"], 5.0)

    def test_custo_unitario_com_meio_centavo_usa_round_half_up(self):
        pedido = repo.solicitar(self.db, self.item, 1, quando="2026-11-01")
        repo.receber(
            self.db, pedido, quando="2026-11-02",
            valor_unitario="1,005",
        )
        registro = repo.listar(self.db)[0]
        movimento = almox_db.listar_movimentos(self.db, id_item=self.item)[0]
        self.assertAlmostEqual(registro["custo_total_recebido"], 1.01)
        self.assertAlmostEqual(movimento["valor_total"], 1.01)

    def test_preco_cadastrado_com_meio_centavo_usa_round_half_up(self):
        item = almox_db.salvar_item(self.db, {
            "nome": "Item com preço cadastrado meio centavo",
            "unidade": "un",
            "categoria": "Gêneros alimentícios",
            "valor_unitario": "1,005",
        })
        pedido = repo.solicitar(self.db, item, 1, quando="2026-11-01")
        repo.receber(self.db, pedido, quando="2026-11-02")

        registro = repo.listar(self.db, id_item=item)[0]
        movimento = almox_db.listar_movimentos(self.db, id_item=item)[0]
        self.assertAlmostEqual(registro["custo_total_recebido"], 1.01)
        self.assertAlmostEqual(movimento["valor_total"], 1.01)

    def test_custo_total_com_meio_centavo_e_arredondado_uma_vez(self):
        pedido = repo.solicitar(self.db, self.item, 1, quando="2026-11-01")
        repo.receber(
            self.db, pedido, quando="2026-11-02",
            valor_total_compra="1,005",
        )
        registro = repo.listar(self.db)[0]
        movimento = almox_db.listar_movimentos(self.db, id_item=self.item)[0]
        self.assertAlmostEqual(registro["custo_total_recebido"], 1.01)
        self.assertAlmostEqual(movimento["valor_total"], 1.01)

    def test_recebimento_por_custo_total_rejeita_quantidade_invalida(self):
        pedido = repo.solicitar(self.db, self.item, 5, quando="2026-11-01")
        with self.assertRaisesRegex(ValueError, "quantidade recebida"):
            repo.receber(self.db, pedido, quando="2026-11-02",
                         quantidade_recebida="0", valor_total_compra="50,00")

    def test_cancelamento_nao_afeta_media(self):
        pedido = repo.solicitar(self.db, self.item, 1, quando="2026-11-01")
        repo.cancelar(self.db, pedido)
        self.assertEqual(repo.prazos_medios(self.db), [])

if __name__ == "__main__":
    unittest.main()
