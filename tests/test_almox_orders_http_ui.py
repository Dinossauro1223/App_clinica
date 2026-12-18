# -*- coding: utf-8 -*-
"""Contrato estático da integração HTTP da aba Reposição do Almoxarifado."""
import ast
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "almox_ui.py"


class TestAlmoxOrdersHTTPUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = UI.read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.source)

    def test_aba_reposicao_exibe_estado_http_e_botao_de_sincronizacao(self):
        self.assertIn("Sincronizar pedidos/recebimentos HTTP", self.source)
        self.assertIn("Sincronização", self.source)
        self.assertIn("status_pedidos_almox_http(self.db)", self.source)

    def test_pedido_e_recebimento_sao_salvos_localmente_antes_do_envio(self):
        self.assertIn("arep.solicitar(", self.source)
        self.assertIn("arep.receber(", self.source)
        self.assertIn("self._sincronizar_pedidos_http(silencioso=True)", self.source)
        self.assertIn("O saldo só será atualizado no recebimento", self.source)

    def test_envio_http_usa_worker_e_cliente_da_sessao_administrador(self):
        self.assertIn("api=self._sessao_api_mobile()", self.source)
        self.assertIn("sincronizar_pedidos_almox_http(self.db,api)", self.source)
        self.assertIn('nome="almox-pedidos-recebimentos-http"', self.source)
        self.assertIn("ui_workers.executar_em_segundo_plano(", self.source)

    def test_interface_explica_que_registro_local_continua_disponivel_offline(self):
        self.assertIn(
            "Os pedidos permanecem locais até haver uma sessão Administrador HTTP.",
            self.source,
        )
        self.assertIn("os pedidos permanecem locais até haver uma sessão administrador http", self.source.casefold())

    def test_modulo_permanece_sintaticamente_valido(self):
        ast.parse(self.source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
