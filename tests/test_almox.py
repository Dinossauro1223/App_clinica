# -*- coding: utf-8 -*-
"""Testes sintéticos do almoxarifado e do cálculo de custos por refeição."""
import sqlite3
from contextlib import closing
import tempfile
import unittest
from unittest import mock
from pathlib import Path

import almox_db as db
import db_migracoes


class TestAlmoxarifado(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = str(Path(self.tmp.name) / "clinica.db")
        db.inicializar(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def item(self, preco="5,00", nome="Arroz", unidade="kg"):
        return db.salvar_item(self.path, {
            "nome": nome, "unidade": unidade, "categoria": "Gêneros alimentícios",
            "valor_unitario": preco,
        })


    def test_indices_almox_otimizam_saldo_e_listagem_de_movimentos(self):
        db.inicializar(self.path)
        with closing(sqlite3.connect(self.path)) as conn:
            indices = {linha[1] for linha in conn.execute("PRAGMA index_list(Almox_Movimentos)")}
            self.assertIn("ix_almox_mov_saldo_item", indices)
            self.assertIn("ix_almox_mov_ordenacao", indices)
            self.assertIn("ix_almox_mov_item_ordenacao", indices)
            plano_saldo = " ".join(
                str(linha[3]) for linha in conn.execute(
                    "EXPLAIN QUERY PLAN SELECT COALESCE(SUM(CASE WHEN operacao='entrada' "
                    "THEN quantidade ELSE -quantidade END),0) FROM Almox_Movimentos WHERE id_item=?",
                    (1,),
                )
            )
            plano_movimentos = " ".join(
                str(linha[3]) for linha in conn.execute(
                    "EXPLAIN QUERY PLAN SELECT * FROM Almox_Movimentos WHERE id_item=? "
                    "ORDER BY data DESC,hora DESC,id_movimento DESC LIMIT ?",
                    (1, 500),
                )
            )
            self.assertIn("ix_almox_mov_saldo_item", plano_saldo)
            self.assertIn("ix_almox_mov_item_ordenacao", plano_movimentos)

        # A inicialização repetida precisa manter os índices idempotentes.
        db.inicializar(self.path)
        with closing(sqlite3.connect(self.path)) as conn:
            indices = {linha[1] for linha in conn.execute("PRAGMA index_list(Almox_Movimentos)")}
        self.assertIn("ix_almox_mov_saldo_item", indices)
        self.assertIn("ix_almox_mov_item_ordenacao", indices)

    def test_obter_item_consulta_diretamente_um_unico_produto(self):
        alvo = self.item("5,00", "Arroz")
        self.item("8,00", "Feijão")
        db.registrar_movimento(self.path, "2026-11-22", alvo, "entrada", 3, "5,00")

        # A consulta individual não deve carregar/materializar toda a lista do estoque.
        with mock.patch.object(db, "listar_itens", side_effect=AssertionError(
                "obter_item não deve consultar a listagem completa")):
            item = db.obter_item(self.path, alvo)
            inexistente = db.obter_item(self.path, 999999)

        self.assertEqual(item["id_item"], alvo)
        self.assertEqual(item["saldo"], 3.0)
        self.assertFalse(item["tem_rotulo_nutricional"])
        self.assertIsNone(inexistente)

    def test_item_persiste_codigo_tbca(self):
        iid = db.salvar_item(self.path, {
            "nome": "Farinha de aveia", "unidade": "kg", "categoria": "Gêneros alimentícios",
            "valor_unitario": "12,00", "tbca_id": "T123",
        })
        self.assertEqual(db.obter_item(self.path, iid)["tbca_id"], "T123")
        db.salvar_item(self.path, {
            "id_item": iid, "nome": "Farinha de aveia", "unidade": "kg",
            "categoria": "Gêneros alimentícios", "valor_unitario": "12,00", "tbca_id": "T124",
        })
        self.assertEqual(db.obter_item(self.path, iid)["tbca_id"], "T124")
        db.salvar_item(self.path, {
            "id_item": iid, "nome": "Farinha de aveia", "unidade": "kg",
            "categoria": "Gêneros alimentícios", "valor_unitario": "12,00",
        })
        self.assertEqual(db.obter_item(self.path, iid)["tbca_id"], "T124")

    def test_preco_brasileiro_e_historico(self):
        iid = self.item("1.234,56")
        self.assertEqual(db.obter_item(self.path, iid)["valor_unitario"], 1234.56)
        db.salvar_item(self.path, {"id_item": iid, "nome": "Arroz", "unidade": "kg",
                                  "categoria": "Gêneros alimentícios", "valor_unitario": "1.300,00"})
        self.assertEqual([x["valor_unitario"] for x in db.historico_precos(self.path, iid)],
                         [1300.0, 1234.56])

    def test_compra_atualiza_preco_medio_sem_alterar_preco_do_movimento(self):
        iid = self.item("10,00")
        db.registrar_movimento(self.path, "2026-11-01", iid, "entrada", 10, "10,00")
        db.registrar_movimento(self.path, "2026-11-02", iid, "entrada", 10, "14,00")
        self.assertEqual(db.obter_item(self.path, iid)["saldo"], 20)
        self.assertEqual(db.obter_item(self.path, iid)["valor_unitario"], 12)
        compras = [m for m in db.listar_movimentos(self.path) if m["motivo"] == "compra"]
        self.assertEqual(sorted(m["valor_unitario"] for m in compras), [10, 14])

    def test_gasto_real_por_refeicao_dia_e_mes(self):
        iid = self.item()
        db.registrar_movimento(self.path, "2026-11-22", iid, "entrada", 10, "5,00")
        db.registrar_movimento(self.path, "2026-11-22", iid, "consumo", 2, refeicao="almoco")
        db.registrar_movimento(self.path, "2026-11-22", iid, "consumo", 1.5, refeicao="jantar")
        r = db.resumo_periodo(self.path, "2026-11-01", "2026-11-30")
        self.assertEqual({x["refeicao"]: x["total"] for x in r["realizado_refeicao"]},
                         {"almoco": 10.0, "jantar": 7.5})
        self.assertEqual({x["data"]: x["total"] for x in r["realizado_dia"]}, {"2026-11-22": 17.5})
        self.assertEqual(r["realizado_total"], 17.5)

    def test_consumo_exige_refeicao_e_estoque(self):
        iid = self.item()
        with self.assertRaisesRegex(ValueError, "refeição"):
            db.registrar_movimento(self.path, "2026-11-22", iid, "consumo", 1)
        with self.assertRaisesRegex(ValueError, "Saldo insuficiente"):
            db.registrar_movimento(self.path, "2026-11-22", iid, "consumo", 1, refeicao="almoco")

    def test_estorno_preserva_movimento_original_e_reverte_custo(self):
        iid = self.item("4,00")
        db.registrar_movimento(self.path, "2026-11-22", iid, "entrada", 5, "4,00")
        mid = db.registrar_movimento(self.path, "2026-11-22", iid, "consumo", 2, refeicao="almoco")
        estorno = db.estornar_movimento(self.path, mid, data="2026-11-22", justificativa="Lançamento duplicado")
        self.assertEqual(db.obter_item(self.path, iid)["saldo"], 5)
        rows = {m["id_movimento"]: m for m in db.listar_movimentos(self.path)}
        self.assertEqual(rows[mid]["motivo"], "consumo")
        self.assertEqual(rows[estorno]["id_estorno_de"], mid)
        self.assertEqual(db.resumo_periodo(self.path, "2026-11-22", "2026-11-22")["realizado_total"], 0)
        with self.assertRaisesRegex(ValueError, "já foi estornado"):
            db.estornar_movimento(self.path, mid)

    def test_programacao_estima_separada_e_gera_consumo_ao_realizar(self):
        iid = self.item("8,00")
        db.registrar_movimento(self.path, "2026-11-22", iid, "entrada", 20, "8,00")
        pid = db.criar_programacao(self.path, "2026-11-23", "almoco", 10)
        db.adicionar_item_programacao(self.path, pid, iid, "0,25")
        r = db.resumo_periodo(self.path, "2026-11-23", "2026-11-23")
        self.assertEqual(r["programado_total"], 20)
        self.assertEqual(r["realizado_total"], 0)
        db.alterar_status_programacao(self.path, pid, "confirmada")
        self.assertEqual(len(db.realizar_programacao(self.path, pid)), 1)
        self.assertEqual(db.obter_item(self.path, iid)["saldo"], 17.5)
        r = db.resumo_periodo(self.path, "2026-11-23", "2026-11-23")
        self.assertEqual(r["realizado_total"], 20)
        self.assertEqual(r["programado_total"], 0)

    def test_validade_busca_categoria_e_observacao_de_movimento(self):
        cedo = db.salvar_item(self.path, {"nome":"Tempero", "unidade":"g", "categoria":"Temperos e condimentos", "validade":"2026-11-30", "valor_unitario":"0,05"})
        tarde = db.salvar_item(self.path, {"nome":"Arroz", "unidade":"kg", "categoria":"Grãos e cereais", "validade":"2026-12-15", "valor_unitario":"5,00"})
        db.salvar_item(self.path, {"nome":"Feijão", "unidade":"kg", "categoria":"Grãos e cereais", "valor_unitario":"8,00"})
        ordenados = db.listar_itens(self.path)
        self.assertEqual([x["nome"] for x in ordenados], ["Tempero", "Arroz", "Feijão"])
        self.assertEqual(db.listar_itens(self.path, termo="temp")[0]["id_item"], cedo)
        self.assertEqual(ordenados[0]["categoria"], "Temperos e condimentos")
        db.registrar_movimento(self.path, "2026-11-25", tarde, "entrada", 10, "5,00", observacao="Recebimento parcial conferido")
        mov = db.listar_movimentos(self.path, id_item=tarde)[0]
        self.assertEqual(mov["observacao"], "Recebimento parcial conferido")
        ui = (Path(__file__).resolve().parents[1] / "almox_ui.py").read_text(encoding="utf-8")
        self.assertIn("def _filtrar_itens_movimento", ui)
        self.assertIn("cb_filtro_categoria", ui)
        self.assertIn("def _selecionar_tbca_item", ui)
        self.assertIn("Vincular alimento TBCA", ui)

    def test_unidades_nao_sao_convertidas_implicitamente(self):
        kg = self.item("4", "Farinha", "kg")
        g = self.item("0,004", "Farinha", "g")
        db.registrar_movimento(self.path, "2026-11-22", kg, "entrada", 1, "4")
        self.assertEqual(db.obter_item(self.path, kg)["saldo"], 1)
        self.assertEqual(db.obter_item(self.path, g)["saldo"], 0)

    def test_composicao_do_rotulo_e_tipo_pronto_preservam_estoque_e_historico(self):
        iid = db.salvar_item(self.path, {
            "nome": "Lasanha pronta", "unidade": "un", "categoria": "Gêneros alimentícios",
            "tipo_item": "preparacao_pronta", "valor_unitario": "12,00",
            "embalagem_qtd": "500", "embalagem_un": "g",
            "tbca_vinculo_definido": True,
        })
        db.registrar_movimento(self.path, "2026-12-05", iid, "entrada", 3, "12,00")
        saldo_antes = db.obter_item(self.path, iid)["saldo"]
        historico_antes = db.historico_precos(self.path, iid)

        composicao = db.salvar_composicao_embalagem(
            self.path, iid, "100", "g",
            {"kcal": "180", "carboidrato": "22", "proteina": "6",
             "lipidio": "7", "saturados": "2", "trans": "0",
             "fibra": "1,5", "sodio": "410"},
            marca="Marca teste", fonte="Rótulo da embalagem",
        )
        item = db.obter_item(self.path, iid)
        self.assertEqual(item["tipo_item"], "preparacao_pronta")
        self.assertTrue(item["tem_rotulo_nutricional"])
        self.assertEqual(composicao["porcao_qtd"], 100)
        self.assertEqual(composicao["porcao_un"], "g")
        self.assertEqual(composicao["kcal"], 180)
        self.assertEqual(db.obter_item(self.path, iid)["saldo"], saldo_antes)
        self.assertEqual(db.historico_precos(self.path, iid), historico_antes)

        db.salvar_item(self.path, {
            "id_item": iid, "nome": "Lasanha pronta", "unidade": "un",
            "categoria": "Gêneros alimentícios", "valor_unitario": "12,00",
        })
        self.assertEqual(db.obter_item(self.path, iid)["tipo_item"], "preparacao_pronta")
        self.assertTrue(db.remover_composicao_embalagem(self.path, iid))
        self.assertFalse(db.obter_item(self.path, iid)["tem_rotulo_nutricional"])

    def test_rotulo_rejeita_porcoes_ou_unidades_invalidas(self):
        iid = self.item(nome="Produto embalado", unidade="un")
        with self.assertRaisesRegex(ValueError, "porção"):
            db.salvar_composicao_embalagem(self.path, iid, "0", "g", {"kcal": "100"})
        with self.assertRaisesRegex(ValueError, "g ou ml"):
            db.salvar_composicao_embalagem(self.path, iid, "30", "un", {"kcal": "100"})
        with self.assertRaisesRegex(ValueError, "ao menos um nutriente"):
            db.salvar_composicao_embalagem(self.path, iid, "30", "g", {})


class TestMigracaoAlmox(unittest.TestCase):
    def test_migracao_9_adiciona_validade_sem_recriar_almox(self):
        with tempfile.TemporaryDirectory() as td:
            path = str(Path(td) / "clinica.db")
            c = sqlite3.connect(path)
            c.execute("CREATE TABLE Pacientes(id INTEGER PRIMARY KEY)")
            c.execute("CREATE TABLE Consultas(id INTEGER PRIMARY KEY)")
            c.commit(); c.close()
            db_migracoes.aplicar_migracoes(path, alvo=9, backup=False)
            c = sqlite3.connect(path)
            colunas = {r[1] for r in c.execute("PRAGMA table_info(Almox_Itens)")}
            versao = c.execute("SELECT MAX(versao) FROM schema_migrations").fetchone()[0]
            c.close()
            self.assertIn("validade", colunas)
            self.assertEqual(versao, 9)


    def test_migracao_13_adiciona_tbca_sem_perder_itens_existentes(self):
        with tempfile.TemporaryDirectory() as td:
            path = str(Path(td) / "clinica.db")
            c = sqlite3.connect(path)
            c.execute("CREATE TABLE Pacientes(id INTEGER PRIMARY KEY)")
            c.execute("CREATE TABLE Consultas(id INTEGER PRIMARY KEY)")
            c.commit(); c.close()
            db_migracoes.aplicar_migracoes(path, alvo=12, backup=False)
            c = sqlite3.connect(path)
            c.execute("""INSERT INTO Almox_Itens(
                nome,unidade,categoria,ativo,observacao,criado_em,atualizado_em
            ) VALUES('Arroz','kg','Gêneros alimentícios',1,'','2026-01-01','2026-01-01')""")
            c.commit(); c.close()
            db_migracoes.aplicar_migracoes(path, alvo=13, backup=False)
            c = sqlite3.connect(path)
            colunas = {r[1] for r in c.execute("PRAGMA table_info(Almox_Itens)")}
            item = c.execute("SELECT nome,tbca_id FROM Almox_Itens").fetchone()
            versao = c.execute("SELECT MAX(versao) FROM schema_migrations").fetchone()[0]
            c.close()
            self.assertIn("tbca_id", colunas)
            self.assertEqual(tuple(item), ("Arroz", None))
            self.assertEqual(versao, 13)


    def test_migracao_14_distingue_vinculo_tbca_nao_informado(self):
        with tempfile.TemporaryDirectory() as td:
            path = str(Path(td) / "clinica.db")
            c = sqlite3.connect(path)
            c.execute("CREATE TABLE Pacientes(id INTEGER PRIMARY KEY)")
            c.execute("CREATE TABLE Consultas(id INTEGER PRIMARY KEY)")
            c.commit(); c.close()
            db_migracoes.aplicar_migracoes(path, alvo=13, backup=False)
            c = sqlite3.connect(path)
            c.execute("""INSERT INTO Almox_Itens(
                nome,unidade,categoria,ativo,observacao,criado_em,atualizado_em,tbca_id
            ) VALUES('Arroz','kg','Gêneros alimentícios',1,'','2026-01-01','2026-01-01','T001')""")
            c.commit(); c.close()
            db_migracoes.aplicar_migracoes(path, alvo=14, backup=False)
            c = sqlite3.connect(path)
            row = c.execute("SELECT tbca_id,tbca_vinculo_definido FROM Almox_Itens").fetchone()
            versao = c.execute("SELECT MAX(versao) FROM schema_migrations").fetchone()[0]
            c.close()
            self.assertEqual(tuple(row), ("T001", 0))
            self.assertEqual(versao, 14)

    def test_v2_cria_tabelas_e_tem_reversao(self):
        with tempfile.TemporaryDirectory() as td:
            path = str(Path(td) / "clinica.db")
            c = sqlite3.connect(path)
            c.execute("CREATE TABLE Pacientes(id INTEGER PRIMARY KEY)")
            c.execute("CREATE TABLE Consultas(id INTEGER PRIMARY KEY)")
            c.commit()
            c.close()
            r = db_migracoes.aplicar_migracoes(path, alvo=5, backup=False)
            self.assertEqual(r.versao_final, 5)
            c = sqlite3.connect(path)
            nomes = {x[0] for x in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertTrue({"Almox_Itens", "Almox_Movimentos", "Almox_Programacoes"}.issubset(nomes))
            c.close()
            r = db_migracoes.reverter_migracoes(path, para_versao=4, backup=False)
            self.assertEqual(r.versao_final, 4)
            c = sqlite3.connect(path)
            nomes = {x[0] for x in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            c.close()
            self.assertNotIn("Almox_Itens", nomes)
            self.assertIn("Pacientes", nomes)


class TestMenuAlmox(unittest.TestCase):
    def test_menu_e_callback_desktop(self):
        raiz = Path(__file__).resolve().parents[1]
        source = (raiz / "main.py").read_text(encoding="utf-8")
        self.assertIn('("Almoxarifado", self.tela_almoxarifado)', source)
        self.assertIn("def tela_almoxarifado(self):", source)
        self.assertIn("from almox_ui import AlmoxUI", source)
        self.assertIn("self._almox_ui = AlmoxUI(self, caminho_do_banco(), get_base_path())", source)
        self.assertIn("self._almox_ui.mostrar()", source)


if __name__ == "__main__":
    unittest.main()
