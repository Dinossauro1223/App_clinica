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
            "    def _mobile_db_path(self):",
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

    def test_recursos_nao_migrados_nao_sao_removidos_antecipadamente(self):
        # Publicação do Menu do Dia e histórico/autorizações de refeições possuem
        # contratos próprios ainda não incluídos nesta etapa.
        self.assertIn("im.publicar_menu_dia(self.db, self.mobile_db", self.source)
        self.assertIn("rdb.listar_refeicoes_servidas(self.mobile_db", self.source)
        self.assertIn("rdb.encerrar_autorizacao_acompanhante(self.mobile_db", self.source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
