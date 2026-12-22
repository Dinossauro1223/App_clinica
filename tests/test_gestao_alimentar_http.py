# -*- coding: utf-8 -*-
"""Contratos da integração HTTP entre Gestão Alimentar e servidor Mobile."""
import ast
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "gestao_alimentar_ui.py"


class TestGestaoAlimentarHTTP(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = UI.read_text(encoding="utf-8")
        ast.parse(cls.source)

    def trecho(self, inicio, fim):
        a = self.source.index(inicio)
        b = self.source.index(fim, a)
        return self.source[a:b]

    def test_sessao_http_e_servicos_de_catalogo_e_transferencia_importados(self):
        self.assertIn('getattr(self.app, "_sessao_api_mobile", None)', self.source)
        self.assertIn("return sessao.cliente", self.source)
        self.assertIn("from mobile.desktop_http_almox import sincronizar_catalogo_almox_http", self.source)
        self.assertIn("from mobile.desktop_http_transfers import importar_movimentos_cozinha_http", self.source)
        self.assertIn("from mobile.desktop_http_refeicoes import carregar_relatorio_refeicoes_http", self.source)

    def test_sincronizacao_de_catalogo_nao_abre_sqlite_mobile(self):
        metodo = self.trecho(
            "    def sincronizar(self, silencioso=False):",
            "    def _widgets_disponiveis(self):",
        )
        self.assertIn("self._sessao_api_mobile()", metodo)
        self.assertIn("sincronizar_catalogo_almox_http(self.db, api)", metodo)
        self.assertNotIn("im.caminho_mobile_db(", metodo)
        self.assertNotIn("im.ler_produtos_almox(", metodo)

    def test_edicao_de_produto_e_saldo_inicial_usam_endpoints_http(self):
        metodo = self.trecho(
            "    def _editar_produto_almox(self, novo=False):",
            "    def _novo_pedido_almox(self, id_item, parent=None):",
        )
        self.assertIn('api.get("admin/almox/catalogo")', metodo)
        self.assertIn('api.post(rota, payload, operation_id=operation_id)', metodo)
        self.assertIn('"admin/itens"', metodo)
        self.assertIn('"estoque"', metodo)
        self.assertIn("sincronizar_catalogo_almox_http(self.db, api)", metodo)
        self.assertNotIn("im.salvar_produto_almox(", metodo)
        self.assertNotIn("im.prazo_medio_produto(", metodo)

    def test_pedidos_recebimentos_e_prazos_usam_api_http(self):
        novo = self.trecho(
            "    def _novo_pedido_almox(self, id_item, parent=None):",
            "    def _abrir_pedidos_almox(self):",
        )
        pedidos = self.trecho(
            "    def _abrir_pedidos_almox(self):",
            "    def _abrir_prazos_almox(self):",
        )
        prazos = self.trecho(
            "    def _abrir_prazos_almox(self):",
            "    def carregar_produtos(self):",
        )
        self.assertIn('"admin/almox/pedidos"', novo)
        self.assertIn('"admin/almox/pedidos/%d/receber"', pedidos)
        self.assertIn('api.get("admin/almox/pedidos")', pedidos)
        self.assertIn('api.get("admin/almox/prazos")', prazos)
        self.assertNotIn("im.criar_pedido_almox(", self.source)
        self.assertNotIn("im.listar_pedidos_almox(", self.source)
        self.assertNotIn("im.receber_pedido_almox(", self.source)
        self.assertNotIn("im.listar_prazos_almox(", self.source)

    def test_importacao_e_rascunhos_por_horario_usam_transferencias_http(self):
        gerar = self.trecho(
            "    def gerar_rascunhos_por_horario(self):",
            "    def _periodo_consumo(self):",
        )
        importar = self.trecho(
            "    def importar_retiradas(self):",
            "    def carregar_consumo(self):",
        )
        self.assertIn("importar_movimentos_cozinha_http(self.db, api, inicio, fim)", gerar)
        self.assertIn('api.get("admin/refeicoes")', gerar)
        self.assertIn("ga.gerar_rascunhos_por_horario(", gerar)
        self.assertIn("importar_movimentos_cozinha_http(self.db, api, inicio, fim)", importar)
        self.assertNotIn("im.importar_movimentos_cozinha(", self.source)
        self.assertNotIn("im.ler_janelas_refeicoes(", self.source)

    def test_publicacao_menu_e_historico_producao_usam_api_http(self):
        publicar = self.trecho(
            "    def publicar_menu_mobile(self):",
            "    def abrir_registro_producao(self):",
        )
        historico = self.trecho(
            "    def abrir_historico_producao(self):",
            "    def alocar_retirada(self):",
        )
        self.assertIn("self._exigir_api_mobile(", publicar)
        self.assertIn("publicar_menu_dia_http(self.db, api, data)", publicar)
        self.assertNotIn("im.publicar_menu_dia(", publicar)
        self.assertNotIn("self.mobile_db", publicar)
        self.assertIn("self._sessao_api_mobile()", historico)
        self.assertIn("importar_registros_producao_http(self.db, api, inicio, fim)", historico)
        self.assertNotIn("im.importar_registros_producao_mobile(", historico)
        self.assertNotIn("self.mobile_db", historico)
    def test_relatorio_de_refeicoes_usa_banco_local_por_padrao(self):
        carregar = self.trecho(
            "    def _carregar_refeicoes_servidas(self):",
            "    def _consultar_refeicoes_mobile(self):",
        )
        mobile = self.trecho(
            "    def _consultar_refeicoes_mobile(self):",
            "    def _exibir_relatorio_refeicoes(self, resultado, inicio, fim, cache=False, fonte=None):",
        )
        self.assertIn("rdb.listar_refeicoes_servidas(self.db, inicio, fim)", carregar)
        self.assertIn("rdb.resumo_custos(self.db, inicio, fim)", carregar)
        self.assertIn("rdb.listar_autorizacoes_acompanhante(", carregar)
        self.assertNotIn("_exigir_api_mobile", carregar)
        self.assertIn("carregar_relatorio_refeicoes_http(api, inicio, fim)", mobile)
        self.assertIn("ao_conectar=lambda *_: self._consultar_refeicoes_mobile()", mobile)
        self.assertIn('fonte = "Banco local do computador"', carregar)
        self.assertIn("if not resultado[\"servicos\"]:", carregar)
        self.assertIn("ga.obter_cache_relatorio_refeicoes(self.db, inicio, fim)", carregar)
        self.assertIn('fonte = "Cache local do Mobile"', carregar)

    def test_autorizacao_local_nao_exige_servidor_http(self):
        alterar = self.trecho(
            "    def _alterar_autorizacao_refeicao(self, situacao):",
            "    def _cancelar_autorizacao_refeicao(self):",
        )
        self.assertIn('getattr(self, "_refeicoes_fonte", "computador") != "mobile"', alterar)
        self.assertIn("rdb.encerrar_autorizacao_acompanhante(", alterar)
        self.assertIn("abrir_dialogo_conexao_http", self.source)
        self.assertNotIn("tela_mobile", self.source)

    def test_login_administrativo_da_gestao_abre_janela_no_desktop(self):
        exigir = self.trecho(
            "    def _exigir_api_mobile(self, titulo, ao_conectar=None):",
            "    def sincronizar(self, silencioso=False):",
        )
        self.assertIn("abrir_dialogo_conexao_http(", exigir)
        self.assertNotIn("tela_mobile", exigir)


if __name__ == "__main__":
    unittest.main(verbosity=2)
