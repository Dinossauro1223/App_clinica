# -*- coding: utf-8 -*-
"""Testes da Gestão alimentar (Fichas). Só usa bases e planilhas sintéticas."""
import hashlib
import io
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

import db_service
import gestao_alimentar_db as ga
import nutrientes_ui
import almox_db as adb
from PIL import Image

try:
    import openpyxl
except ImportError:  # pragma: no cover
    openpyxl = None




class TestPainelNutrientes(unittest.TestCase):
    def test_painel_exibe_todos_os_nutrientes_fixos_da_base(self):
        self.assertEqual(set(nutrientes_ui.CAMPOS_NUTRIENTES_FIXOS), set(ga.NUTRIENTES))


@unittest.skipIf(openpyxl is None, "openpyxl não instalado")
class TestGestaoAlimentar(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.db = str(self.dir / "nutrilab.db")
        ga.inicializar(self.db)

    def test_conectar_usa_fabrica_compartilhada_com_fk_e_timeout(self):
        with patch.object(db_service, "conectar", wraps=db_service.conectar) as abrir:
            conn = ga.conectar(self.db)
        try:
            abrir.assert_called_once_with(self.db, timeout=15, foreign_keys=True)
            self.assertIs(conn.row_factory, sqlite3.Row)
            self.assertEqual(conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            self.assertEqual(conn.execute("PRAGMA busy_timeout").fetchone()[0], 15000)
        finally:
            conn.close()

    @staticmethod
    def imagem_teste(formato):
        arquivo = io.BytesIO()
        Image.new("RGB", (4, 4), (120, 80, 40)).save(arquivo, format=formato)
        return arquivo.getvalue()

    def planilha_tbca(self):
        caminho = self.dir / "tbca_teste.xlsx"
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "TBCA (2024)"
        ws.append([
            "ID", "TIPO", "NPU", "Fator de correção (FC) - Alimentos Per Capita (1997)",
            "FC - menucontrol.com", "Medida caseira (MD)", "PER CAPITA", "ALIMENTO",
            "Kcal", "Proteína", "Carboidrato", "Lipídio", "Ácidos graxos saturados",
            "Ácidos graxos polinsaturados", "Ácidos graxos monoinsaturados", "Ácidos graxos trans",
            "Colesterol", "Fibra alimentar", "Sódio", "Ferro", "Vitamina C", "Equivalente de folato",
            "Umidade g", "Selênio", "Cobre", "Potássio", "Fósforo", "Magnésio", "Vitamina D",
            "Tiamina", "Riboflavina", "Niacina", "Vitamina B6", "Alfa0tocoferol (Vitamina E)",
            "Zinco", "Cálcio", "Vitamina A (RE)", "Vitamina A (RAE)", "Vitamina B12",
            "Manganês (mg)", "Açúcares totais (g)", "Boro (mg)",
        ])
        ws.append(["T001", "Alimento", 70, 1.2, 1.1, "1 colher", 100, "Alimento teste",
                   350, 7, 80, 1, 0.2, 0.3, 0.4, 0, 0, 2, 5, 1, 0, 10, 12, 2, 3, 4,
                   50, 20, 0, 0.1, 0.2, 1, 0.1, 0.3, 2, 15, 9, 8, 0, 0.35, 4.5, "Traços"])
        wb.save(caminho)
        return str(caminho)

    def test_checksum_tbca_e_cacheado_e_invalidado_quando_arquivo_muda(self):
        arquivo = self.dir / "tbca_checksum.csv.gz"
        arquivo.write_bytes(b"catalogo-versao-1")
        ga._limpar_cache_checksum_tbca()

        primeiro = ga._checksum_arquivo_cacheado(arquivo)
        self.assertEqual(ga._checksum_arquivo_cacheado(arquivo), primeiro)
        self.assertEqual(len(ga._CACHE_CHECKSUM_ARQUIVOS), 1)

        arquivo.write_bytes(b"catalogo-versao-2-com-conteudo-alterado")
        stat = arquivo.stat()
        os.utime(arquivo, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000))
        segundo = ga._checksum_arquivo_cacheado(arquivo)
        self.assertNotEqual(primeiro, segundo)
        self.assertEqual(len(ga._CACHE_CHECKSUM_ARQUIVOS), 1)

    def test_busca_resumida_tbca_devolve_apenas_campos_da_lista(self):
        arquivo = self.planilha_tbca()
        ga.importar_tbca_excel(self.db, arquivo)
        por_prefixo = ga.buscar_alimentos_tbca_resumo(self.db, "Alim", limite=20)
        por_codigo = ga.buscar_alimentos_tbca_resumo(self.db, "T001", limite=1)
        self.assertEqual(len(por_prefixo), 1)
        self.assertEqual(len(por_codigo), 1)
        esperado = {
            "id_tbca": "T001", "alimento": "Alimento teste", "kcal": 350.0,
            "proteina": 7.0, "carboidrato": 80.0, "lipidio": 1.0,
        }
        self.assertEqual(por_prefixo[0], esperado)
        self.assertEqual(por_codigo[0], esperado)
        self.assertNotIn("nutrientes_adicionais", por_prefixo[0])
        with sqlite3.connect(self.db) as conn:
            indices = {linha[1] for linha in conn.execute(
                f"PRAGMA index_list({ga.TABELA_TBCA})"
            )}
        self.assertIn("idx_ga_tbca_alimento_nocase", indices)

    def test_gestao_alimentar_monta_abas_sob_demanda(self):
        fonte = (Path(__file__).resolve().parents[1] / "gestao_alimentar_ui.py").read_text(encoding="utf-8")
        inicio = fonte.split("    def mostrar(self):", 1)[1].split("    def _selecionar_aba(", 1)[0]
        for chamada in (
            "self._montar_tab_fichas()", "self._montar_tab_cardapios()",
            "self._montar_tab_programacao()", "self._montar_tab_almox()",
            "self._montar_tab_tbca()", "self._montar_tab_consumo()",
            "self._montar_tab_refeicoes()", "self.carregar_fichas()",
            "self.carregar_produtos()", "self.carregar_tbca_count()",
            "self._carregar_refeicoes_servidas()",
        ):
            self.assertNotIn(chamada, inicio)
        self.assertIn("command=self._montar_aba_selecionada", inicio)
        self.assertIn("self._garantir_aba_montada(self.tabs.get())", inicio)
        self.assertIn("self._selecionar_aba(destino)", inicio)
        self.assertIn("def _garantir_aba_montada(self, nome):", fonte)
        self.assertIn('if nome == "Fichas técnicas":', fonte)
        self.assertIn('elif nome == "Refeições servidas":', fonte)
        self.assertIn("self._abas_montadas.add(nome)", fonte)

    def test_lista_tbca_atualiza_linhas_incrementalmente_por_codigo(self):
        fonte = (Path(__file__).resolve().parents[1] / "gestao_alimentar_ui.py").read_text(encoding="utf-8")
        bloco = fonte.split("    def buscar_tbca(self):", 1)[1].split("    def mostrar_composicao_tbca(", 1)[0]
        self.assertNotIn("self.tbca_tree.delete(*self.tbca_tree.get_children())", bloco)
        self.assertIn('iid = "tbca:" + codigo', bloco)
        self.assertIn("self.tbca_tree.item(iid, values=valores, tags=(tag,))", bloco)
        self.assertIn('self.tbca_tree.move(iid, "", indice)', bloco)
        self.assertIn("self.tbca_tree.selection_set(*encontrados)", bloco)

    def test_busca_tbca_na_interface_agrupa_teclas_e_cancela_agendamento(self):
        fonte = (Path(__file__).resolve().parents[1] / "gestao_alimentar_ui.py").read_text(encoding="utf-8")
        self.assertIn('busca.bind("<KeyRelease>", self._agendar_busca_tbca)', fonte)
        self.assertIn("self.app.after(180, self._executar_busca_tbca_agendada)", fonte)
        self.assertIn("self.app.after_cancel(identificador)", fonte)
        bloco = fonte.split("    def buscar_tbca(self):", 1)[1].split("    def mostrar_composicao_tbca(", 1)[0]
        self.assertIn("self._cancelar_busca_tbca_pendente()", bloco)
        self.assertIn("ga.buscar_alimentos_tbca_resumo", bloco)

    def test_importa_cabecalhos_da_planilha_tbca_e_nutrientes_adicionais(self):
        arquivo = self.planilha_tbca()
        self.assertEqual(ga.importar_tbca_excel(self.db, arquivo), 1)
        item = ga.listar_alimentos(self.db, "T001")[0]
        self.assertEqual(item["alimento"], "Alimento teste")
        self.assertEqual(item["fc_referencia"], 1.2)
        self.assertEqual(item["kcal"], 350)
        self.assertEqual(item["proteina"], 7)
        self.assertEqual(item["calcio"], 15)
        self.assertEqual(item["vitamina_a_re"], 9)
        self.assertEqual(item["vitamina_b12"], 0)
        adicionais = {x["rotulo"]: x for x in item["nutrientes_adicionais"]}
        self.assertEqual(adicionais["Manganês (mg)"]["valor"], 0.35)
        self.assertEqual(adicionais["Manganês (mg)"]["unidade"], "mg")
        self.assertEqual(adicionais["Açúcares totais (g)"]["valor"], 4.5)
        self.assertEqual(adicionais["Açúcares totais (g)"]["unidade"], "g")
        self.assertEqual(adicionais["Boro (mg)"]["valor"], "Traços")



    def test_base_tbca_legada_reprocessa_extras_sem_sobrescrever_nutrientes_fixos(self):
        arquivo = self.planilha_tbca()
        ga.importar_tbca_excel(self.db, arquivo)
        digest = hashlib.sha256(Path(arquivo).read_bytes()).hexdigest()
        with sqlite3.connect(self.db) as conn:
            conn.execute(
                f"UPDATE {ga.TABELA_TBCA} SET nutrientes_adicionais_json='{{}}', kcal=999 WHERE id_tbca='T001'"
            )
            conn.execute("DELETE FROM GA_TBCA_Nutrientes_Extras")
            conn.execute(
                "INSERT INTO GA_TBCA_Metadata(chave,valor,atualizado_em) VALUES('excel_sha256',?,'2026-12-06') "
                "ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor",
                (digest,),
            )
            conn.execute("DELETE FROM GA_TBCA_Metadata WHERE chave='excel_extras_version'")
            conn.commit()

        with patch("gestao_alimentar_db.caminho_tbca_nativa", return_value=None):
            total = ga.carregar_tbca_excel_local(self.db, arquivo)

        self.assertEqual(total, 1)
        item = ga.listar_alimentos(self.db, "T001")[0]
        self.assertEqual(item["kcal"], 999)  # correção fixa anterior é preservada
        adicionais = {x["rotulo"]: x["valor"] for x in item["nutrientes_adicionais"]}
        self.assertEqual(adicionais["Manganês (mg)"], 0.35)
        self.assertEqual(adicionais["Boro (mg)"], "Traços")

    def test_nao_permite_vincular_ingrediente_a_produto_com_outro_id_tbca(self):
        ga.importar_tbca_excel(self.db, self.planilha_tbca())
        ga.sincronizar_produtos_almox(self.db, [{
            "id_item": 8, "nome": "Produto com TBCA diferente", "unidade": "pacote",
            "preco_unitario": 10, "embalagem_qtd": 1000, "embalagem_un": "g",
            "tbca_id": "OUTRO",
        }])
        with self.assertRaisesRegex(ValueError, "mesmo ID TBCA"):
            ga.salvar_ficha(self.db, "Ficha divergente", "Acompanhamento", 1, [{
                "nome": "Alimento teste", "tbca_id": "T001", "id_produto_mobile": 8,
                "unidade": "g", "qtd_per_capita": 100,
            }])

    def test_calcula_fc_custo_por_porcao_e_nutrientes(self):
        ga.importar_tbca_excel(self.db, self.planilha_tbca())
        ga.sincronizar_produtos_almox(self.db, [{
            "id_item": 7, "nome": "Pacote alimento", "unidade": "pacote",
            "preco_unitario": 10.0, "embalagem_qtd": 1000, "embalagem_un": "g",
            "tbca_id": "T001", "qtd": 3, "data_base": "2026-11-22",
        }])
        ficha_id = ga.salvar_ficha(self.db, "Preparação teste", "Acompanhamento", 2, [{
            "nome": "Alimento teste", "tbca_id": "T001", "id_produto_mobile": 7,
            "unidade": "g", "qtd_per_capita": 100, "fator_correcao": 1.2,
        }])
        resultado = ga.calcular_ficha(self.db, ficha_id)
        self.assertAlmostEqual(resultado["linhas"][0]["qtd_bruta_total"], 240)
        self.assertAlmostEqual(resultado["custo_total"], 2.4)
        self.assertAlmostEqual(resultado["custo_por_porcao"], 1.2)
        self.assertAlmostEqual(resultado["nutrientes_per_capita"]["kcal"], 350)
        self.assertAlmostEqual(resultado["nutrientes_per_capita"]["extra_manganesmg"], 0.35)
        self.assertAlmostEqual(resultado["nutrientes_per_capita"]["extra_acucarestotaisg"], 4.5)
        self.assertAlmostEqual(resultado["nutrientes_total"]["extra_manganesmg"], 0.7)
        self.assertEqual(resultado["nutrientes_faltantes"]["extra_boromg"], 1)
        self.assertTrue(resultado["linhas"][0]["estoque_suficiente"])
        self.assertEqual(resultado["custos_faltantes"], 0)

    def test_nao_converte_volume_em_gramas_sem_densidade(self):
        ga.importar_tbca_excel(self.db, self.planilha_tbca())
        ficha_id = ga.salvar_ficha(self.db, "Suco", "Suco", 1, [{
            "nome": "Alimento teste", "tbca_id": "T001", "unidade": "ml", "qtd_per_capita": 100,
            "fator_correcao": 1,
        }])
        resultado = ga.calcular_ficha(self.db, ficha_id)
        self.assertIsNone(resultado["linhas"][0]["nutrientes_per_capita"]["kcal"])
        self.assertEqual(resultado["nutrientes_faltantes"]["kcal"], 1)

    def test_custo_fica_incompleto_sem_produto_vinculado(self):
        ficha_id = ga.salvar_ficha(self.db, "Salada", "Salada", 4, [{
            "nome": "Alface", "unidade": "g", "qtd_per_capita": 30, "fator_correcao": 1.1,
        }])
        resultado = ga.calcular_ficha(self.db, ficha_id)
        self.assertIsNone(resultado["custo_total"])
        self.assertEqual(resultado["custos_faltantes"], 1)

    def test_compara_estoque_mesmo_quando_preco_nao_foi_cadastrado(self):
        ga.sincronizar_produtos_almox(self.db, [{
            "id_item": 10, "nome": "Arroz", "unidade": "pacote",
            "preco_unitario": None, "embalagem_qtd": 1000, "embalagem_un": "g",
            "qtd": 1, "data_base": "2026-11-22",
        }])
        ficha_id = ga.salvar_ficha(self.db, "Arroz", "Acompanhamento", 2, [{
            "nome": "Arroz", "unidade": "g", "qtd_per_capita": 100, "id_produto_mobile": 10,
        }])
        resultado = ga.calcular_ficha(self.db, ficha_id)
        self.assertIsNone(resultado["custo_total"])
        self.assertTrue(resultado["linhas"][0]["estoque_suficiente"])
        self.assertEqual(resultado["custos_faltantes"], 1)

    def test_nao_calcula_custo_entre_dimensoes_incompativeis(self):
        ga.sincronizar_produtos_almox(self.db, [{
            "id_item": 8, "nome": "Garrafa", "unidade": "un", "preco_unitario": 5,
            "embalagem_qtd": 500, "embalagem_un": "ml", "qtd": 10,
        }])
        ficha_id = ga.salvar_ficha(self.db, "Massa", "Outra", 1, [{
            "nome": "Farinha", "unidade": "g", "qtd_per_capita": 100,
            "id_produto_mobile": 8,
        }])
        resultado = ga.calcular_ficha(self.db, ficha_id)
        self.assertIsNone(resultado["custo_total"])
        self.assertEqual(resultado["custos_faltantes"], 1)

    def test_persiste_medida_caseira_e_npu_da_ficha(self):
        ficha_id = ga.salvar_ficha(self.db, "Purê", "Guarnição", 12, [{
            "nome": "Batata", "unidade": "g", "qtd_per_capita": 80,
            "medida_caseira": "1 unidade média", "npu": 70,
        }])
        ingrediente = ga.obter_ficha(self.db, ficha_id)["ingredientes"][0]
        self.assertEqual(ingrediente["medida_caseira"], "1 unidade média")
        self.assertEqual(ingrediente["npu"], 70)

    def test_numero_rejeita_nan_e_infinito(self):
        self.assertIsNone(ga._numero(float("nan")))
        self.assertIsNone(ga._numero(float("inf")))
        self.assertIsNone(ga._numero(float("-inf")))

    def test_estoque_sem_lancamento_nao_e_tratado_como_zero_conhecido(self):
        ga.sincronizar_produtos_almox(self.db, [{
            "id_item": 9, "nome": "Farinha", "unidade": "pacote",
            "preco_unitario": 5.0, "embalagem_qtd": 1000, "embalagem_un": "g",
            "qtd": None, "data_base": None,
        }])
        ficha_id = ga.salvar_ficha(self.db, "Bolo", "Preparação", 1, [{
            "nome": "Farinha", "unidade": "g", "qtd_per_capita": 100, "id_produto_mobile": 9,
        }])
        resultado = ga.calcular_ficha(self.db, ficha_id)
        self.assertEqual(resultado["estoque_incompleto"], 1)
        self.assertIsNone(resultado["linhas"][0]["estoque_suficiente"])

    def test_edita_e_inativa_ficha_sem_apagar_historico(self):
        ficha_id = ga.salvar_ficha(self.db, "Arroz", "Acompanhamento", 10, [
            {"nome": "Arroz", "unidade": "g", "qtd_per_capita": 50}
        ])
        ga.salvar_ficha(self.db, "Arroz integral", "Acompanhamento", 8, [
            {"nome": "Arroz integral", "unidade": "g", "qtd_per_capita": 55}
        ], id_ficha=ficha_id)
        self.assertEqual(ga.obter_ficha(self.db, ficha_id)["nome"], "Arroz integral")
        self.assertTrue(ga.inativar_ficha(self.db, ficha_id))
        self.assertEqual(ga.listar_fichas(self.db), [])
        self.assertEqual(ga.listar_fichas(self.db, incluir_inativas=True)[0]["id_ficha"], ficha_id)



    def test_migracao_marca_fichas_antigas_com_publico_pendente(self):
        banco_antigo = str(self.dir / "banco_antigo.db")
        with sqlite3.connect(banco_antigo) as c:
            c.execute("""CREATE TABLE GA_Fichas (
                id_ficha INTEGER PRIMARY KEY AUTOINCREMENT, nome TEXT NOT NULL, categoria TEXT,
                porcoes REAL NOT NULL DEFAULT 1, descricao TEXT, ativa INTEGER NOT NULL DEFAULT 1,
                criado_em TEXT NOT NULL, atualizado_em TEXT NOT NULL
            )""")
            c.execute("INSERT INTO GA_Fichas(nome,categoria,porcoes,criado_em,atualizado_em) "
                      "VALUES('Ficha antiga','Acompanhamento',1,'2026-01-01','2026-01-01')")
        ga.inicializar(banco_antigo)
        ficha = ga.obter_ficha(banco_antigo, 1)
        self.assertEqual(ficha["publico"], "revisar")


    def test_ficha_de_paciente_sem_sal_rejeita_sal_adicionado(self):
        with self.assertRaisesRegex(ValueError, "não pode conter sal adicionado"):
            ga.salvar_ficha(self.db, "Arroz com sal", "Acompanhamento", 10, [
                {"nome": "Arroz", "unidade": "g", "qtd_per_capita": 50},
                {"nome": "Sal, refinado", "unidade": "g", "qtd_per_capita": 0.3},
            ], publico="paciente_sem_sal")
        ficha = ga.salvar_ficha(self.db, "Arroz normal", "Acompanhamento", 10, [
            {"nome": "Arroz", "unidade": "g", "qtd_per_capita": 50},
            {"nome": "Sal, refinado", "unidade": "g", "qtd_per_capita": 0.3},
        ], publico="funcionario_normal")
        self.assertEqual(ga.obter_ficha(self.db, ficha)["publico"], "funcionario_normal")

    def test_classificacao_publico_da_ficha_e_persistida(self):
        ficha = ga.salvar_ficha(self.db, "Arroz sem sal", "Acompanhamento", 10, [
            {"nome": "Arroz", "unidade": "g", "qtd_per_capita": 50}
        ], publico="paciente_sem_sal")
        normal = ga.salvar_ficha(self.db, "Arroz normal", "Acompanhamento", 10, [
            {"nome": "Arroz", "unidade": "g", "qtd_per_capita": 50}
        ], publico="funcionario_normal")
        self.assertEqual(ga.obter_ficha(self.db, ficha)["publico"], "paciente_sem_sal")
        self.assertEqual(ga.obter_ficha(self.db, normal)["publico"], "funcionario_normal")
        ga.salvar_ficha(self.db, "Arroz revisado", "Acompanhamento", 8, [
            {"nome": "Arroz", "unidade": "g", "qtd_per_capita": 55}
        ], id_ficha=ficha, publico="funcionario_normal")
        self.assertEqual(ga.obter_ficha(self.db, ficha)["publico"], "funcionario_normal")
        with self.assertRaisesRegex(ValueError, "Classificação"):
            ga.salvar_ficha(self.db, "Inválida", "Acompanhamento", 1, [
                {"nome": "Arroz", "unidade": "g", "qtd_per_capita": 50}
            ], publico="ambos")

    def test_adequacao_oral_desconta_alimentacao_da_meta_de_suplementacao(self):
        ga.importar_tbca_excel(self.db, self.planilha_tbca())
        ficha = ga.salvar_ficha(self.db, "Arroz do almoço", "Acompanhamento", 1, [
            {"nome": "Alimento teste", "tbca_id": "T001", "unidade": "g", "qtd_per_capita": 50}
        ])
        resultado = ga.calcular_adequacao_oral(self.db, [{"id_ficha": ficha, "porcoes": 2}],
                                               meta_kcal=1000, meta_proteina=40)
        self.assertAlmostEqual(resultado["energia"]["oferta_alimentacao"], 350)
        self.assertAlmostEqual(resultado["energia"]["percentual_meta"], 35)
        self.assertAlmostEqual(resultado["energia"]["meta_restante_suplementacao"], 650)
        self.assertAlmostEqual(resultado["proteina"]["oferta_alimentacao"], 7)
        self.assertAlmostEqual(resultado["proteina"]["percentual_meta"], 17.5)
        self.assertAlmostEqual(resultado["proteina"]["meta_restante_suplementacao"], 33)


    def test_adequacao_oral_fica_indisponivel_se_o_produto_de_almox_divergir_da_tbca(self):
        ga.importar_tbca_excel(self.db, self.planilha_tbca())
        ga.sincronizar_produtos_almox(self.db, [{
            "id_item": 7, "nome": "Produto correto", "unidade": "pacote",
            "preco_unitario": 10, "embalagem_qtd": 1000, "embalagem_un": "g", "tbca_id": "T001",
        }])
        ficha = ga.salvar_ficha(self.db, "Ficha teste", "Acompanhamento", 1, [{
            "nome": "Alimento teste", "tbca_id": "T001", "id_produto_mobile": 7,
            "unidade": "g", "qtd_per_capita": 100,
        }])
        with sqlite3.connect(self.db) as c:
            c.execute("UPDATE GA_Produtos_Almox SET tbca_id='OUTRO' WHERE id_mobile=7")
        resultado = ga.calcular_adequacao_oral(self.db, [{"id_ficha": ficha, "porcoes": 1}],
                                               meta_kcal=1000, meta_proteina=50)
        self.assertIsNone(resultado["energia"]["oferta_alimentacao"])
        self.assertFalse(resultado["energia"]["completo"])
        self.assertEqual(resultado["fichas"][0]["vinculos_tbca_incompativeis"], 1)

    def test_adequacao_oral_nao_inventa_composicao_ausente(self):
        ficha = ga.salvar_ficha(self.db, "Preparação sem TBCA", "Acompanhamento", 1, [
            {"nome": "Ingrediente sem composição", "unidade": "g", "qtd_per_capita": 100}
        ])
        resultado = ga.calcular_adequacao_oral(self.db, [{"id_ficha": ficha, "porcoes": 1}],
                                               meta_kcal=1000, meta_proteina=50)
        self.assertIsNone(resultado["energia"]["oferta_alimentacao"])
        self.assertIsNone(resultado["energia"]["meta_restante_suplementacao"])
        self.assertFalse(resultado["energia"]["completo"])

    def test_cria_fichas_demo_almoco_com_duas_classificacoes_e_vinculos_tbca_almox(self):
        caminho = self.dir / "tbca_almoco.xlsx"
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "TBCA (2024)"
        ws.append([
            "ID", "TIPO", "NPU", "Fator de correção (FC) - Alimentos Per Capita (1997)",
            "FC - menucontrol.com", "Medida caseira (MD)", "PER CAPITA", "ALIMENTO",
            "Kcal", "Proteína", "Carboidrato", "Lipídio",
        ])
        nomes = [
            "Arroz, tipo 1, cru", "Feijão, carioca, cru", "Frango, peito, sem pele, cru",
            "Abóbora, cabotiá, crua", "Alface, crespa, crua", "Tomate, com semente, cru",
            "Cebola, crua", "Alho, cru", "Óleo de soja", "Sal, refinado",
        ]
        for i, nome in enumerate(nomes, 1):
            ws.append([f"TB{i:03d}", "Alimento", 70, 1.0, 1.0, "", 100, nome, 100, 10, 10, 2])
        wb.save(caminho)
        ga.importar_tbca_excel(self.db, str(caminho))
        ga.sincronizar_produtos_almox(self.db, [{
            "id_item": i, "nome": nome, "unidade": "pacote", "preco_unitario": 10.0,
            "embalagem_qtd": 1000, "embalagem_un": "g", "tbca_id": f"TB{i:03d}",
            "qtd": 10, "data_base": "2026-12-01",
        } for i, nome in enumerate(nomes, 1)])
        resultado = ga.criar_fichas_modelo_almoco(self.db)
        self.assertEqual(resultado["criados"], 10)
        fichas = ga.listar_fichas(self.db)
        paciente = ga.obter_ficha(self.db, next(f["id_ficha"] for f in fichas
            if f["nome"] == "Arroz branco (Paciente — sem sal)"))
        normal = ga.obter_ficha(self.db, next(f["id_ficha"] for f in fichas
            if f["nome"] == "Arroz branco (Funcionário/acompanhante — normal)"))
        self.assertEqual(paciente["publico"], "paciente_sem_sal")
        self.assertEqual(normal["publico"], "funcionario_normal")
        self.assertFalse(any("Sal" in x["nome"] for x in paciente["ingredientes"]))
        self.assertTrue(any("Sal" in x["nome"] for x in normal["ingredientes"]))
        self.assertTrue(all(x["id_produto_mobile"] is not None for x in paciente["ingredientes"] + normal["ingredientes"]))
        segunda = ga.criar_fichas_modelo_almoco(self.db)
        self.assertEqual(segunda["criados"], 0)
        self.assertEqual(len(segunda["ignoradas_existentes"]), 10)


    def test_cria_fichas_demo_almoco_com_tbca_sem_exigir_produtos_almox(self):
        caminho = self.dir / "tbca_almoco_sem_estoque.xlsx"
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "TBCA (2024)"
        ws.append([
            "ID", "TIPO", "NPU", "Fator de correção (FC) - Alimentos Per Capita (1997)",
            "FC - menucontrol.com", "Medida caseira (MD)", "PER CAPITA", "ALIMENTO",
            "Kcal", "Proteína", "Carboidrato", "Lipídio",
        ])
        nomes = [
            "Arroz, tipo 1, cru", "Feijão, carioca, cru", "Frango, peito, sem pele, cru",
            "Abóbora, cabotiá, crua", "Alface, crespa, crua", "Tomate, com semente, cru",
            "Cebola, crua", "Alho, cru", "Óleo de soja", "Sal, refinado",
        ]
        for i, nome in enumerate(nomes, 1):
            ws.append([f"TB{i:03d}", "Alimento", 70, 1.0, 1.0, "", 100, nome, 100, 10, 10, 2])
        wb.save(caminho)
        ga.importar_tbca_excel(self.db, str(caminho))

        # Nenhum produto é cadastrado/sincronizado no Almoxarifado.
        self.assertEqual(ga.listar_produtos_almox(self.db), [])
        resultado = ga.criar_fichas_modelo_almoco(self.db)
        self.assertEqual(resultado["criados"], 10)
        self.assertEqual(resultado["pendencias_vinculo"], [])
        self.assertTrue(resultado["pendencias_almoxarifado"])

        fichas = ga.listar_fichas(self.db)
        paciente = ga.obter_ficha(self.db, next(
            f["id_ficha"] for f in fichas
            if f["nome"] == "Arroz branco (Paciente — sem sal)"
        ))
        self.assertTrue(paciente["ingredientes"])
        self.assertTrue(all(x["tbca_id"] for x in paciente["ingredientes"]))
        self.assertTrue(all(x["id_produto_mobile"] is None for x in paciente["ingredientes"]))

        calculo = ga.calcular_ficha(self.db, paciente["id_ficha"])
        self.assertGreater(calculo["nutrientes_per_capita"]["kcal"], 0)
        self.assertGreater(calculo["nutrientes_per_capita"]["proteina"], 0)
        self.assertGreater(calculo["custos_faltantes"], 0)
        self.assertGreater(calculo["estoque_incompleto"], 0)

    def criar_movimento_mobile(self, hora="12:00", qtd=2):
        with ga._conexao(self.db) as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS Mobile_Movimentos(
                data TEXT NOT NULL,id_mobile INTEGER NOT NULL,hora TEXT,origem TEXT,destino TEXT,
                item TEXT,unidade TEXT,qtd REAL,divergente INTEGER,id_item_mobile INTEGER,
                por_usuario TEXT,valor_unitario_snapshot REAL,custo_snapshot REAL,
                PRIMARY KEY(data,id_mobile))""")
            conn.execute("""INSERT INTO Mobile_Movimentos(
                data,id_mobile,hora,origem,destino,item,unidade,qtd,divergente,id_item_mobile,
                por_usuario,valor_unitario_snapshot,custo_snapshot)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                ("2026-11-24", 501, hora, "almox", "cozinha", "Pacote alimento",
                 "pacote", qtd, 0, 7, "almoxarife", 10.0, qtd * 10.0))


    def test_necessidades_cardapio_multiplica_porcoes_e_aplica_fator_de_correcao(self):
        ficha_id = ga.salvar_ficha(
            self.db, "Arroz para produção", "Acompanhamento", 10,
            [{"nome": "Arroz", "unidade": "g", "qtd_per_capita": 50, "fator_correcao": 1.2}],
        )
        ga.salvar_preparacoes_dia(self.db, "2027-01-01", "almoco", [{
            "nome": "Arroz para produção",
            "id_ficha": ficha_id,
            "porcoes_previstas": 25,
            "categoria": "acompanhamento",
        }])

        resultado = ga.calcular_necessidades_cardapio(self.db, "2027-01-01")
        self.assertEqual(resultado["preparacoes_validas"], 1)
        self.assertEqual(resultado["preparacoes"][0]["situacao"], "Calculado")
        self.assertEqual(len(resultado["itens"]), 1)
        item = resultado["itens"][0]
        # 50 g por porção × FC 1,2 × 25 porções planejadas.
        self.assertAlmostEqual(item["qtd_necessaria"], 1500)
        self.assertEqual(item["unidade_base"], "g")
        self.assertTrue(item["sem_vinculo_almox"])
        self.assertEqual(item["preparacoes"], ["Arroz para produção"])

    def test_registro_producao_registra_falta_e_desperdicio_por_cuba(self):
        ficha_id = ga.salvar_ficha(self.db, "Feijão carioca", "acompanhamento", 50,
            [{"nome": "Feijão", "qtd_per_capita": 80, "unidade": "g",
              "fator_correcao": 1.0, "id_produto_mobile": None}])
        with ga._conexao(self.db) as conn:
            cur = conn.execute("""INSERT INTO GA_Preparacoes_Dia(
                data,refeicao,nome,porcoes_previstas,id_ficha,ativa,criado_em,atualizado_em)
                VALUES(?,?,?,?,?,1,?,?)""",
                ("2026-11-26", "almoco", "Feijão", 50, ficha_id, "2026-11-26", "2026-11-26"))
            id_dia = cur.lastrowid
        registro = ga.salvar_registro_producao(
            self.db, id_dia, "2026-11-26", "almoco", 50,
            porcoes_produzidas=45, porcoes_faltantes=5, faltou_preparacao=False,
            peso_por_porcao_g=160,
            cubas=[
                {"identificacao": "Cuba 1", "peso_desperdicio_kg": 0.3, "peso_sobra_kg": 0.5},
                {"identificacao": "Cuba 2", "peso_desperdicio_kg": 0.1, "peso_sobra_kg": 0.2},
            ], observacao="Reposição solicitada", usuario="cozinha")
        self.assertEqual(registro["nome_preparacao_snapshot"], "Feijão carioca")
        self.assertEqual(registro["porcoes_faltantes"], 5)
        self.assertEqual(len(registro["cubas"]), 2)
        self.assertAlmostEqual(sum(c["peso_desperdicio_kg"] for c in registro["cubas"]), 0.4)
        self.assertAlmostEqual(sum(c["peso_sobra_kg"] for c in registro["cubas"]), 0.7)
        atualizado = ga.salvar_registro_producao(
            self.db, id_dia, "2026-11-26", "almoco", 50,
            porcoes_produzidas=48, porcoes_faltantes=2,
            peso_por_porcao_g=160, cubas=[
                {"identificacao": "Cuba 1", "peso_desperdicio_kg": 0.2, "peso_sobra_kg": 0.1}
            ])
        self.assertEqual(atualizado["id_registro"], registro["id_registro"])
        self.assertEqual(len(atualizado["cubas"]), 1)
        self.assertEqual(len(ga.listar_registros_producao(
            self.db, "2026-11-26", "2026-11-26", ficha_id)), 1)

    def test_registro_producao_rejeita_pesos_negativos_e_preparacao_fora_do_menu(self):
        with self.assertRaises(ValueError):
            ga.salvar_registro_producao(self.db, 999, "2026-11-26", "almoco", 10,
                                        cubas=[{"identificacao": "Cuba", "peso_sobra_kg": -1}])
        ficha_id = ga.salvar_ficha(self.db, "Arroz", "acompanhamento", 10,
            [{"nome": "Arroz", "qtd_per_capita": 50, "unidade": "g"}])
        with self.assertRaises(ValueError):
            ga.salvar_registro_producao(self.db, 999, "2026-11-26", "almoco", 10,
                                        porcoes_produzidas=10)

    def test_gera_ficha_rascunho_com_base_no_horario_e_vinculo_tbca(self):
        ga.importar_tbca_excel(self.db, self.planilha_tbca())
        ga.sincronizar_produtos_almox(self.db, [{
            "id_item": 7, "nome": "Pacote alimento", "unidade": "pacote",
            "preco_unitario": 10.0, "embalagem_qtd": 500, "embalagem_un": "g",
            "tbca_id": "T001", "qtd": 4, "data_base": "2026-11-24",
        }])
        with ga._conexao(self.db) as conn:
            conn.execute("""INSERT INTO GA_Preparacoes_Dia(
                data,refeicao,nome,porcoes_previstas,id_ficha,ativa,criado_em,atualizado_em)
                VALUES(?,?,?,?,NULL,1,?,?)""",
                ("2026-11-24", "almoco", "Preparação do almoço", 10, "2026-11-24", "2026-11-24"))
        self.criar_movimento_mobile()
        movimentos = ga.listar_movimentos_cozinha(self.db, "2026-11-24", "2026-11-24")
        resultado = ga.gerar_rascunhos_por_horario(
            self.db, "2026-11-24", movimentos,
            {"almoco": {"abre": "11:00", "fecha": "14:00"}}
        )
        self.assertEqual(resultado["alocadas"], 1)
        self.assertEqual(resultado["rascunhos"], 1)
        preparacao = ga.listar_preparacoes_dia(self.db, "2026-11-24")[0]
        self.assertIsNotNone(preparacao["id_ficha"])
        ficha = ga.obter_ficha(self.db, preparacao["id_ficha"])
        ingrediente = ficha["ingredientes"][0]
        self.assertEqual(ingrediente["tbca_id"], "T001")
        self.assertEqual(ingrediente["unidade"], "g")
        self.assertAlmostEqual(ingrediente["qtd_per_capita"], 100)
        self.assertAlmostEqual(ingrediente["fator_correcao"], 1.2)
        self.assertEqual(ingrediente["npu"], 70)
        movimentos = ga.listar_movimentos_cozinha(self.db, "2026-11-24", "2026-11-24")
        segunda = ga.gerar_rascunhos_por_horario(
            self.db, "2026-11-24", movimentos,
            {"almoco": {"abre": "11:00", "fecha": "14:00"}}
        )
        self.assertEqual(segunda["rascunhos"], 0)

    def test_nao_aloca_automaticamente_quando_houver_duas_preparacoes_na_refeicao(self):
        with ga._conexao(self.db) as conn:
            conn.execute("""CREATE TABLE Mobile_Movimentos(
                data TEXT NOT NULL,id_mobile INTEGER NOT NULL,hora TEXT,origem TEXT,destino TEXT,
                item TEXT,unidade TEXT,qtd REAL,divergente INTEGER,id_item_mobile INTEGER,
                por_usuario TEXT,valor_unitario_snapshot REAL,custo_snapshot REAL,
                PRIMARY KEY(data,id_mobile))""")
            for nome in ("Preparação A", "Preparação B"):
                conn.execute("""INSERT INTO GA_Preparacoes_Dia(
                    data,refeicao,nome,porcoes_previstas,id_ficha,ativa,criado_em,atualizado_em)
                    VALUES(?,?,?,?,NULL,1,?,?)""",
                    ("2026-11-24", "almoco", nome, 10, "2026-11-24", "2026-11-24"))
            conn.execute("""INSERT INTO Mobile_Movimentos(
                data,id_mobile,hora,origem,destino,item,unidade,qtd,divergente,id_item_mobile,
                por_usuario,valor_unitario_snapshot,custo_snapshot)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                ("2026-11-24", 502, "12:00", "almox", "cozinha", "Arroz",
                 "pacote", 1, 0, 99, "almoxarife", 5.0, 5.0))
        movimentos = ga.listar_movimentos_cozinha(self.db, "2026-11-24", "2026-11-24")
        resultado = ga.gerar_rascunhos_por_horario(
            self.db, "2026-11-24", movimentos,
            {"almoco": {"abre": "11:00", "fecha": "14:00"}}
        )
        self.assertEqual(resultado["varias_preparacoes"], 1)
        self.assertEqual(resultado["alocadas"], 0)


    def test_categorias_respeitam_tipo_de_refeicao_e_sao_persistidas(self):
        ga.salvar_preparacoes_dia(self.db, "2026-11-26", "almoco", [
            {"nome": "Salada verde", "categoria": "salada", "porcoes_previstas": 20},
            {"nome": "Frango assado", "categoria": "prato_principal", "porcoes_previstas": 20},
            {"nome": "Arroz", "categoria": "acompanhamento", "porcoes_previstas": 20},
        ])
        itens = ga.listar_preparacoes_dia(self.db, "2026-11-26", "almoco")
        self.assertEqual({item["categoria"] for item in itens},
                         {"salada", "prato_principal", "acompanhamento"})
        ga.salvar_preparacoes_dia(self.db, "2026-11-26", "jantar", [
            {"nome": "Sopa", "categoria": "entrada"}
        ])
        ga.salvar_preparacoes_dia(self.db, "2026-11-26", "desjejum", [
            {"nome": "Pão", "categoria": "geral"}
        ])
        with self.assertRaises(ValueError):
            ga.salvar_preparacoes_dia(self.db, "2026-11-26", "jantar", [
                {"nome": "Arroz", "categoria": "geral"}
            ])
        with self.assertRaises(ValueError):
            ga.salvar_preparacoes_dia(self.db, "2026-11-26", "colacao", [
                {"nome": "Salada", "categoria": "salada"}
            ])

    def test_categoria_do_menu_fica_registrada_no_snapshot_de_producao(self):
        ga.salvar_preparacoes_dia(self.db, "2026-11-26", "almoco", [
            {"nome": "Feijão", "categoria": "acompanhamento", "porcoes_previstas": 10}
        ])
        preparacao = ga.listar_preparacoes_dia(self.db, "2026-11-26", "almoco")[0]
        registro = ga.salvar_registro_producao(
            self.db, preparacao["id_preparacao_dia"], "2026-11-26", "almoco", 10,
            porcoes_produzidas=10
        )
        self.assertEqual(registro["categoria_snapshot"], "acompanhamento")



    def test_conteudo_visual_ficha_persiste_etapas_e_duas_imagens(self):
        ficha_id = ga.salvar_ficha(self.db, "Arroz", "Acompanhamento", 10, [
            {"nome": "Arroz", "unidade": "g", "qtd_per_capita": 50}
        ])
        png = self.imagem_teste("PNG")
        webp = self.imagem_teste("WEBP")
        ficha = ga.salvar_conteudo_visual_ficha(
            self.db, ficha_id, modo_preparo="Lavar, refogar e cozinhar.",
            etapas=["Lavar o arroz.", "Refogar.", "Adicionar água."],
            imagens={"porcao_individual": png, "recipiente_cheio": webp})
        self.assertEqual([x["ordem"] for x in ficha["etapas_preparo"]], [1, 2, 3])
        self.assertEqual(ficha["modo_preparo"], "Lavar, refogar e cozinhar.")
        self.assertEqual({x["tipo"] for x in ficha["imagens"]},
                         {"porcao_individual", "recipiente_cheio"})
        foto = ga.obter_imagem_ficha(self.db, ficha_id, "porcao_individual")
        self.assertEqual(foto["mime_type"], "image/png")
        self.assertEqual(foto["conteudo"], png)
        self.assertEqual(ga.obter_ficha(self.db, ficha_id)["ingredientes"][0]["nome"], "Arroz")

    def test_conteudo_visual_ficha_valida_tipo_e_tamanho_da_imagem(self):
        ficha_id = ga.salvar_ficha(self.db, "Feijão", "Acompanhamento", 5, [
            {"nome": "Feijão", "unidade": "g", "qtd_per_capita": 60}])
        with self.assertRaisesRegex(ValueError, "Formato de imagem"):
            ga.salvar_conteudo_visual_ficha(self.db, ficha_id,
                imagens={"porcao_individual": b"nao e imagem"})
        with self.assertRaisesRegex(ValueError, "5 MB"):
            ga.salvar_conteudo_visual_ficha(self.db, ficha_id,
                imagens={"porcao_individual": b"\x89PNG\r\n\x1a\n" + b"x" * (5 * 1024 * 1024)})
        png_truncado = b"\x89PNG\r\n\x1a\n" + b"conteudo-de-teste"
        with self.assertRaisesRegex(ValueError, "inválido ou corrompido"):
            ga.salvar_conteudo_visual_ficha(self.db, ficha_id,
                imagens={"porcao_individual": png_truncado})
        self.assertEqual(ga.obter_ficha(self.db, ficha_id)["imagens"], [])

    def test_conteudo_visual_ficha_remove_foto_sem_apagar_outra(self):
        ficha_id = ga.salvar_ficha(self.db, "Purê", "Acompanhamento", 5, [
            {"nome": "Batata", "unidade": "g", "qtd_per_capita": 100}])
        png = self.imagem_teste("PNG")
        ga.salvar_conteudo_visual_ficha(self.db, ficha_id, etapas=["Cozinhar."],
            imagens={"porcao_individual": png, "recipiente_cheio": png})
        ficha = ga.salvar_conteudo_visual_ficha(self.db, ficha_id, etapas=["Cozinhar.", "Amassar."],
            imagens={"porcao_individual": None})
        self.assertEqual([x["instrucao"] for x in ficha["etapas_preparo"]],
                         ["Cozinhar.", "Amassar."])
        self.assertEqual([x["tipo"] for x in ficha["imagens"]], ["recipiente_cheio"])
        self.assertIsNone(ga.obter_imagem_ficha(self.db, ficha_id, "porcao_individual"))


    def test_consultas_resumidas_e_individuais_de_produtos_almox(self):
        ga.sincronizar_produtos_almox(self.db, [{
            "id_item": 73, "nome": "Produto sintético", "unidade": "pacote",
            "preco_unitario": 9.5, "embalagem_qtd": 400, "embalagem_un": "g",
            "tbca_id": "T001", "qtd": 2, "data_base": "2026-12-08",
        }])

        # A busca individual precisa consultar somente a chave solicitada.
        with patch.object(ga, "listar_produtos_almox", side_effect=AssertionError(
                "A consulta individual não deve materializar todo o catálogo")):
            produto = ga.obter_produto_almox(self.db, 73)
            inexistente = ga.obter_produto_almox(self.db, 999999)

        self.assertEqual(produto["id_mobile"], 73)
        self.assertEqual(produto["nome"], "Produto sintético")
        self.assertIsNone(inexistente)

        resumo = ga.listar_produtos_almox_resumo(self.db)
        completo = ga.listar_produtos_almox(self.db)
        self.assertEqual(len(resumo), 1)
        self.assertEqual(resumo[0]["id_mobile"], 73)
        self.assertNotIn("rotulo_kcal", resumo[0])
        self.assertIn("rotulo_kcal", completo[0])

    def test_listar_fichas_resumo_retorna_apenas_campos_da_tabela(self):
        ga.salvar_ficha(self.db, "Preparação sintética", "Acompanhamento", 2, [{
            "nome": "Aveia", "unidade": "g", "qtd_per_capita": 30,
        }])
        resumo = ga.listar_fichas_resumo(self.db)
        completo = ga.listar_fichas(self.db)
        self.assertEqual(len(resumo), 1)
        self.assertEqual(
            set(resumo[0]),
            {"id_ficha", "nome", "publico", "porcoes"},
        )
        self.assertIn("descricao", completo[0])
        self.assertIn("ingredientes", ga.obter_ficha(self.db, resumo[0]["id_ficha"]))

    def test_listas_de_produtos_e_fichas_usam_resumos_e_atualizacao_incremental(self):
        fonte = (Path(__file__).resolve().parents[1] / "gestao_alimentar_ui.py").read_text(encoding="utf-8")
        produtos = fonte.split("    def carregar_produtos(self):", 1)[1].split(
            "    # ------------------------------------------------------ consumo observado", 1
        )[0]
        self.assertIn("ga.listar_produtos_almox_resumo(self.db)", produtos)
        self.assertIn("self.produtos_tree.item(", produtos)
        self.assertIn("self.produtos_tree.insert(", produtos)
        self.assertIn("self.produtos_tree.delete(*removidos)", produtos)
        self.assertIn("self.produtos_tree.move(", produtos)
        self.assertNotIn("listar_produtos_almox(self.db)", produtos)

        fichas = fonte.split("    def carregar_fichas(self):", 1)[1].split(
            "    def criar_modelos_almoco(self):", 1
        )[0]
        self.assertIn("ga.listar_fichas_resumo(self.db)", fichas)
        self.assertIn("self.fichas_tree.item(", fichas)
        self.assertIn("self.fichas_tree.insert(", fichas)
        self.assertIn("self.fichas_tree.delete(*removidos)", fichas)
        self.assertIn("self.fichas_tree.move(", fichas)
        self.assertIn("selecao_anterior", fichas)
        self.assertNotIn("ga.listar_fichas(self.db)", fichas)

        editor = fonte.split("    def _editar_produto_almox(self, novo=False):", 1)[1].split(
            "    def _mobile_db_path(self):", 1
        )[0]
        self.assertIn("ga.obter_produto_almox(self.db, id_item)", editor)
        pedido = fonte.split("    def _novo_pedido_almox(self, id_item, parent=None):", 1)[1].split(
            "    def ", 1
        )[0]
        self.assertIn("ga.obter_produto_almox(self.db, id_item)", pedido)

        dialogo = fonte.split("class PreparacoesDiaDialog:", 1)[1].split(
            "    def _montar(self):", 1
        )[0]
        self.assertIn("ga.listar_fichas_resumo(db_path)", dialogo)


    def test_produto_de_almoxarifado_persiste_vinculo_tbca(self):
        ga.importar_tbca_excel(self.db, self.planilha_tbca())
        ga.sincronizar_produtos_almox(self.db, [{
            "id_item": 22, "nome": "Farinha vinculada", "unidade": "pacote",
            "preco_unitario": 7.0, "embalagem_qtd": 500, "embalagem_un": "g",
            "tbca_id": "T001", "qtd": 3, "data_base": "2026-11-24",
        }])
        produto = ga.listar_produtos_almox(self.db)[0]
        self.assertEqual(produto["tbca_id"], "T001")
        self.assertEqual(produto["tbca_alimento"], "Alimento teste")

    def test_calcula_composicao_por_porção_do_rotulo_sem_vinculo_tbca(self):
        adb.inicializar(self.db)
        id_desktop = adb.salvar_item(self.db, {
            "nome": "Lasanha pronta", "unidade": "un", "categoria": "Gêneros alimentícios",
            "tipo_item": "preparacao_pronta", "valor_unitario": "10,00",
            "embalagem_qtd": "500", "embalagem_un": "g",
            "tbca_vinculo_definido": True,
        })
        adb.salvar_composicao_embalagem(
            self.db, id_desktop, "100", "g",
            {"kcal": "180", "carboidrato": "22", "proteina": "6",
             "lipidio": "7", "saturados": "2", "trans": "0",
             "fibra": "1", "sodio": "400"},
            marca="Marca teste",
        )
        ga.sincronizar_produtos_almox(self.db, [{
            "id_item": 91, "id_item_desktop": id_desktop, "nome": "Lasanha pronta",
            "unidade": "un", "preco_unitario": 10, "embalagem_qtd": 500,
            "embalagem_un": "g", "tipo_item": "preparacao_pronta",
            "qtd": 3, "data_base": "2026-12-05",
        }])
        produto = ga.listar_produtos_almox(self.db)[0]
        self.assertEqual(produto["id_item_desktop"], id_desktop)
        self.assertEqual(produto["tipo_item"], "preparacao_pronta")
        self.assertEqual(produto["rotulo_porcao_qtd"], 100)
        ficha_id = ga.salvar_ficha(self.db, "Porção de lasanha pronta", "Prato principal", 1, [{
            "nome": "Lasanha pronta", "id_produto_mobile": 91,
            "unidade": "g", "qtd_per_capita": 50, "fator_correcao": 1,
        }])
        ficha = ga.obter_ficha(self.db, ficha_id)
        self.assertTrue(ficha["ingredientes"][0]["produto_com_rotulo"])
        self.assertEqual(ficha["ingredientes"][0]["tipo_produto"], "preparacao_pronta")
        calculo = ga.calcular_ficha(self.db, ficha_id)
        self.assertEqual(calculo["linhas"][0]["origem_composicao"], "Rótulo da embalagem")
        self.assertAlmostEqual(calculo["nutrientes_per_capita"]["kcal"], 90)
        self.assertAlmostEqual(calculo["nutrientes_per_capita"]["proteina"], 3)
        self.assertAlmostEqual(calculo["custo_total"], 1)

if __name__ == "__main__":
    unittest.main()
