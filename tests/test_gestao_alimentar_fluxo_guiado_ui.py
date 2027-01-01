"""Regressões do fluxo guiado de preenchimento da cozinha no desktop."""
import ast
import unittest
from pathlib import Path


FONTE = (Path(__file__).resolve().parents[1] / "gestao_alimentar_ui.py").read_text(encoding="utf-8")
ARVORE = ast.parse(FONTE)


def classe(nome):
    return next(no for no in ARVORE.body if isinstance(no, ast.ClassDef) and no.name == nome)


def metodos(no_classe):
    return {
        no.name: no
        for no in no_classe.body
        if isinstance(no, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


class TestFluxoGuiadoCozinhaUI(unittest.TestCase):
    def test_ficha_tecnica_tem_quatro_etapas_e_navegacao(self):
        metodos_ficha = metodos(classe("FichaDialog"))
        for nome in ("_mostrar_etapa", "_validar_etapa", "_avancar_etapa",
                     "_voltar_etapa", "_atualizar_resumo", "salvar"):
            self.assertIn(nome, metodos_ficha)
        self.assertIn("for _ in range(4)", FONTE)
        self.assertIn("Etapa {self._etapa_atual + 1} de 4", FONTE)

    def test_ficha_tecnica_exibe_legenda_inferior_por_etapa(self):
        self.assertIn('text="O que fazer nesta etapa"', FONTE)
        self.assertIn("self.lbl_orientacao.configure(text=orientacoes[self._etapa_atual])", FONTE)
        for instrucao in (
            "quantas porções a receita rende",
            "quantidade por pessoa",
            "cada ação em uma linha",
            "oferta oral do paciente",
            "rótulo nutricional do produto",
            "porção individual",
            "PREPARAÇÃO PRONTA",
        ):
            self.assertIn(instrucao, FONTE)

    def test_ficha_tecnica_separa_publico_e_valida_ingredientes(self):
        metodos_ficha = metodos(classe("FichaDialog"))
        validar = ast.get_source_segment(FONTE, metodos_ficha["_validar_etapa"])
        self.assertIn("Paciente", validar)
        self.assertIn("Funcionário", validar)
        self.assertIn("qtd <= 0", validar)
        self.assertIn("fc <= 0", validar)
        self.assertIn("ga.salvar_ficha", ast.get_source_segment(FONTE, metodos_ficha["salvar"]))

    def test_ficha_tecnica_permite_classificacao_pendente_sem_linha_vazia(self):
        metodos_ficha = metodos(classe("FichaDialog"))
        validar = ast.get_source_segment(FONTE, metodos_ficha["_validar_etapa"])
        salvar = ast.get_source_segment(FONTE, metodos_ficha["salvar"])
        self.assertIn('"Revisar"', validar)
        self.assertIn('"revisar" if publico_ui.startswith("Revisar") else None', salvar)
        self.assertIn("_linha_ingrediente_vazia", metodos_ficha)
        self.assertIn("if self._linha_ingrediente_vazia(linha):", salvar)
        self.assertIn('if not linhas_validas and not self.publico.get().startswith("Revisar"):', validar)
        self.assertIn('if not ingredientes and publico != "revisar":', salvar)

    def test_cardapio_diario_tem_tres_etapas_e_legenda(self):
        metodos_menu = metodos(classe("PreparacoesDiaDialog"))
        for nome in ("_mostrar_etapa", "_avancar_etapa", "_voltar_etapa", "_atualizar_revisao"):
            self.assertIn(nome, metodos_menu)
        self.assertIn("for _ in range(3)", FONTE)
        self.assertIn("Etapa {self._etapa_atual + 1} de 3", FONTE)
        self.assertIn("self.lbl_orientacao.configure(text=orientacoes[self._etapa_atual])", FONTE)

    def test_cardapio_identifica_publico_da_ficha_na_lista_e_revisao(self):
        self.assertIn("[PACIENTE — SEM SAL]", FONTE)
        self.assertIn("[FUNCIONÁRIO/ACOMPANHANTE — NORMAL]", FONTE)
        self.assertIn("Público pendente — revisar", FONTE)
        self.assertIn("Não entram no cálculo da oferta oral", FONTE)
        self.assertIn("ga.salvar_preparacoes_dia(self.db,self.e_data.get().strip(),self.cb_ref.get(),self.rows)", FONTE)

    def test_etapa_preparacoes_cabe_no_painel_lateral_e_botao_fica_visivel(self):
        trecho = FONTE.split("class PreparacoesDiaDialog:", 1)[1].split("class AlocarRetiradaDialog:", 1)[0]
        self.assertIn('largura=760', trecho)
        self.assertIn('self.cb_ficha.grid(row=0, column=0, columnspan=2', trecho)
        self.assertIn('self.e_porcoes.grid(row=1, column=1', trecho)
        self.assertIn('self.cb_categoria.grid(row=2, column=1', trecho)
        self.assertIn('_btn(bloco, "Adicionar ficha ao cardápio"', trecho)
        self.assertIn("self.fichas_validas", trecho)
        self.assertNotIn("self.e_nome", trecho)
        self.assertIn('], altura=6)', trecho)
        adicionar = trecho.split("    def _adicionar(self):", 1)[1].split(
            "    def _render(self):", 1
        )[0]
        self.assertIn("self._render()", adicionar)
        self.assertIn("ficha_id = int(texto_ficha.split", adicionar)
        self.assertIn('"id_ficha": ficha_id', adicionar)
        self.assertIn("porcoes is None or porcoes <= 0", adicionar)
        self.assertIn("self._editar_preparacao_selecionada", trecho)
        self.assertIn('self.btn_avancar = _btn(acoes, "Avançar", self._avancar_etapa, 115)', trecho)

    def test_render_da_lista_atualiza_conferencia_sem_apagar_contrato(self):
        inicio = FONTE.index("class PreparacoesDiaDialog:")
        fim = FONTE.index("class AlocarRetiradaDialog:", inicio)
        trecho = FONTE[inicio:fim]
        self.assertIn('("categoria","Grupo",125,"w")', trecho)
        self.assertIn('("ficha","Ficha vinculada",220,"w")', trecho)
        self.assertIn("self._render_iniciado=True\n        self._atualizar_revisao()", trecho)


    def test_fichas_tecnicas_usam_cartoes_em_tres_colunas_e_detalhes_ao_lado(self):
        trecho = FONTE.split("def _montar_tab_fichas(self):", 1)[1].split(
            "# -------------------------------------------------------------- cardápios", 1
        )[0]
        self.assertIn("self.fichas_cards_frame = ctk.CTkScrollableFrame", trecho)
        self.assertIn("for coluna in range(3)", trecho)
        self.assertIn('uniform="fichas_detalhes"', trecho)
        self.assertIn("corner_radius=14", trecho)
        self.assertIn("self._miniatura_ficha(id_ficha)", FONTE)
        self.assertIn("self.editar_imagem_ficha(chave)", FONTE)
        self.assertIn("CUSTO / PORÇÃO", trecho)
        self.assertIn("Ingredientes — quantidade por 1 porção", trecho)
        self.assertIn("Modo de preparo — etapas", trecho)
        cards = FONTE.split("def _renderizar_cartoes_fichas", 1)[1].split(
            "def _selecionar_ficha_id", 1
        )[0]
        self.assertLess(cards.index('text="Editar foto"'), cards.index('text=ficha["nome"]'))
        self.assertLess(cards.index('text=ficha["nome"]'), len(cards))

    def test_cardapio_tem_relatorio_escrito_de_retirada_na_mesma_aba(self):
        trecho = FONTE.split("def _montar_tab_cardapios(self):", 1)[1].split(
            "def _abrir_cardapio_selecionado", 1
        )[0]
        self.assertIn("self.txt_relatorio_almox = ctk.CTkTextbox", trecho)
        self.assertIn("def _atualizar_relatorio_almox(self, data):", FONTE)
        self.assertIn("ga.calcular_necessidades_cardapio(self.db, data)", FONTE)
        self.assertIn("fator de correção", trecho)
        self.assertIn("não baixa estoque nem registra consumo", FONTE)

if __name__ == "__main__":
    unittest.main()
