# -*- coding: utf-8 -*-
"""Contratos estruturais da interface do Almoxarifado integrado."""
import unittest
from pathlib import Path

def _bloco_metodo(fonte, nome, proximo):
    """Extrai método pelo nome, sem depender de espaços nos argumentos."""
    inicio = fonte.find(f"    def {nome}(")
    if inicio < 0:
        raise AssertionError(f"Método {nome!r} não encontrado em almox_ui.py")
    fim = fonte.find(f"    def {proximo}(", inicio + 1)
    return fonte[inicio:fim] if fim >= 0 else fonte[inicio:]


class TestAlmoxUI(unittest.TestCase):
    def test_navegacao_preserva_cadastro_analise_e_fluxo_reorganizado(self):
        fonte = (Path(__file__).resolve().parents[1] / "almox_ui.py").read_text(encoding="utf-8")
        for nome in ("Resumo e custos", "Itens", "TBCA", "Movimentações", "Reposição", "Análise e Curva ABC"):
            self.assertIn(nome, fonte)
        self.assertNotIn('"Programação":self._programacao', fonte)
        self.assertNotIn('text="Criar programação"', fonte)
        for metodo in ("def _resumo(", "def _itens_ui(", "def _movimentos(", "def _analise(", "def _analise_carregar(", "def _analise_periodo_selecionado(", "def _atualizar_resumo("):
            self.assertIn(metodo, fonte)
        for termo in ("Curva ABC dos consumíveis", "especificar_curva_abc", "Pareto dos consumíveis", 'orient="vertical", command=arvore.yview', 'orient="horizontal", command=arvore.xview', '("Estornos", _br(totais["estornos_valor"])', "meses_disponiveis", "especificar_graficos"):
            self.assertIn(termo, fonte)

    def test_almox_abre_pagina_selecionada_uma_vez_e_cacheia_inicializacao_tbca(self):
        fonte = (Path(__file__).resolve().parents[1] / "almox_ui.py").read_text(encoding="utf-8")
        trecho_mostrar = fonte.split("    def mostrar(self):", 1)[1].split("    def ir(", 1)[0]
        self.assertEqual(trecho_mostrar.count("self.ir(self.pagina)"), 1)
        trecho_atualizar = fonte.split("    def _atualizar_rotulo_tbca(self):", 1)[1].split("    def _limpar_vinculo_tbca(", 1)[0]
        self.assertNotIn("gadb.inicializar(self.db)", trecho_atualizar)
        self.assertIn("self._garantir_tbca()", trecho_atualizar)
        self.assertIn("self._tbca_nome_cache", trecho_atualizar)
        self.assertIn("def _garantir_tbca(self):", fonte)

    def test_busca_itens_tem_debounce_cancelavel_e_nao_atualiza_tela_fechada(self):
        fonte = (Path(__file__).resolve().parents[1] / "almox_ui.py").read_text(encoding="utf-8")
        self.assertIn('self.e_busca.bind("<KeyRelease>", self._agendar_carregamento_itens)', fonte)
        self.assertIn("self.app.after_cancel(identificador)", fonte)
        self.assertIn("180, self._executar_carregamento_itens_agendado", fonte)
        self.assertIn("if not self.t_itens.winfo_exists():", fonte)
        bloco_ir = _bloco_metodo(fonte, "ir", "_tree")
        self.assertIn("self._cancelar_busca_itens_pendente()", bloco_ir)

    def test_troca_de_guia_e_transacional_e_preserva_a_tela_anterior_em_falha(self):
        fonte = (Path(__file__).resolve().parents[1] / "almox_ui.py").read_text(encoding="utf-8")
        mostrar = _bloco_metodo(fonte, "mostrar", "ir")
        bloco = fonte.split("    def ir(self,p):", 1)[1].split("    def _tree(", 1)[0]
        self.assertIn("self._conteudo_host", mostrar)
        self.assertIn("self.ir(self.pagina)", mostrar)
        self.assertIn("novo.place(relx=0,rely=0,relwidth=1,relheight=1)", bloco)
        self.assertIn("construtor()", bloco)
        self.assertIn("novo.place_forget()", bloco)
        self.assertIn("anterior.destroy()", bloco)
        self.assertIn("A tela anterior foi preservada.", bloco)
        self.assertIn("self.conteudo=anterior", bloco)

    def test_combos_das_guias_nao_atualizam_widgets_ja_destruidos(self):
        fonte = (Path(__file__).resolve().parents[1] / "almox_ui.py").read_text(encoding="utf-8")
        bloco = fonte.split("    def _atualizar_combos(self):", 1)[1].split(
            "    def _sincronizar_pedidos_http", 1
        )[0]
        self.assertIn("self._widget_disponivel(widget)", bloco)
        for nome in ("cb_mov_item", "cb_prog_item", "cb_rep_item"):
            self.assertIn(nome, bloco)
        filtro = fonte.split("    def _filtrar_itens_movimento(self):", 1)[1].split(
            "    def _registrar(self):", 1
        )[0]
        self.assertIn('if not self._widget_ativo("e_mov_busca")', filtro)
        self.assertIn('or not self._widget_ativo("cb_mov_item")', filtro)

    def test_carregadores_de_movimentos_e_reposicao_ignoram_tabelas_destruidas(self):
        fonte = (Path(__file__).resolve().parents[1] / "almox_ui.py").read_text(encoding="utf-8")
        reposicao = fonte.split("    def _carregar_reposicoes(self):", 1)[1].split(
            "    def _receber_reposicao(self):", 1
        )[0]
        movimentos = fonte.split("    def _carregar_movimentos(self):", 1)[1].split(
            "    def _sincronizar_movimentos_http(self):", 1
        )[0]
        self.assertIn('if not self._widget_ativo("t_rep")', reposicao)
        self.assertIn('or not self._widget_ativo("t_prazos")', reposicao)
        self.assertIn('if not self._widget_ativo("t_mov")', movimentos)

    def test_troca_de_guia_invalida_callbacks_assincronos_da_guia_anterior(self):
        fonte = (Path(__file__).resolve().parents[1] / "almox_ui.py").read_text(encoding="utf-8")
        troca = fonte.split("    def ir(self,p):", 1)[1].split("    def _tree(", 1)[0]
        self.assertIn("nova_geracao = self._geracao_pagina + 1", troca)
        self.assertIn("self._geracao_pagina = nova_geracao", troca)
        pedidos = fonte.split("    def _sincronizar_pedidos_http", 1)[1].split(
            "    def _reposicao", 1
        )[0]
        movimentos = fonte.split("    def _sincronizar_movimentos_http", 1)[1].split(
            "    def _exportar_retiradas_pdf", 1
        )[0]
        self.assertIn("geracao_origem != self._geracao_pagina", pedidos)
        self.assertIn("geracao_origem != self._geracao_pagina", movimentos)

    def test_callbacks_de_catalogo_e_tbca_ignoram_guias_anteriores(self):
        fonte = (Path(__file__).resolve().parents[1] / "almox_ui.py").read_text(encoding="utf-8")
        for nome, proximo in (
            ("_tbca_vincular_produto", "_tbca_garantir_fichas_demo"),
            ("_tbca_criar_fichas_demo", "_tbca_criar_cardapio_demo"),
            ("_sincronizar_catalogo_mobile", "_importar_classificacao_mobile"),
            ("_importar_classificacao_mobile", "_alternar_item"),
        ):
            bloco = fonte.split(f"    def {nome}(self):", 1)[1].split(
                f"    def {proximo}", 1
            )[0]
            self.assertIn("geracao_origem = self._geracao_pagina", bloco)
            self.assertIn("geracao_origem != self._geracao_pagina", bloco)

        atualizar_tbca = fonte.split("    def _tbca_atualizar_produtos(self):", 1)[1].split(
            "    def _tbca_vincular_produto", 1
        )[0]
        self.assertIn('self._widget_ativo("cb_tbca_produto")', atualizar_tbca)

    def test_lista_de_itens_usa_atualizacao_incremental(self):
        fonte = (Path(__file__).resolve().parents[1] / "almox_ui.py").read_text(encoding="utf-8")
        bloco = fonte.split("    def _carregar_itens(self):", 1)[1].split("    def _selecionar_item(", 1)[0]
        self.assertNotIn("self.t_itens.delete(*self.t_itens.get_children())", bloco)
        self.assertIn("self.t_itens.item(iid, values=valores, tags=(tag,))", bloco)
        self.assertIn('self.t_itens.move(iid, "", indice)', bloco)
        self.assertIn("selecao_valida", bloco)

    def test_legenda_nutricional_fica_no_rodape_da_lista(self):
        fonte = (Path(__file__).resolve().parents[1] / "almox_ui.py").read_text(encoding="utf-8")
        self.assertIn('legenda.pack(side="bottom",fill="x"', fonte)
        for termo in ("TBCA", "Rótulo", "Pendente", "Sem composição"):
            self.assertIn(termo, fonte)

    def test_classificacao_nutricional_e_rotulo_permanecem_disponiveis(self):
        fonte = (Path(__file__).resolve().parents[1] / "almox_ui.py").read_text(encoding="utf-8")
        for termo in ("Não vinculados à TBCA", "Com rótulo nutricional", "Sem composição nutricional", "Preparações prontas", "Tabela nutricional da embalagem", "nutri_tbca", "nutri_rotulo"):
            self.assertIn(termo, fonte)
        self.assertIn("def _editar_composicao_embalagem(", fonte)
        self.assertIn("def _estado_nutricional_item(", fonte)

if __name__ == "__main__":
    unittest.main()
