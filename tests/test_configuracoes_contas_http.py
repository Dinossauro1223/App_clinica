# -*- coding: utf-8 -*-
"""Contrato da tela Configurações ao usar a sessão HTTP compartilhada."""
import ast
import unittest
from pathlib import Path


RAIZ = Path(__file__).resolve().parents[1]
FONTE = RAIZ / "configuracoes_ui.py"


class TestConfiguracoesContasHTTP(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = FONTE.read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.source)
        cls.classe = next(
            node for node in cls.tree.body
            if isinstance(node, ast.ClassDef) and node.name == "ConfiguracoesUI"
        )
        cls.metodos_ast = {
            node.name: node
            for node in cls.classe.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        cls.metodos = {
            nome: ast.get_source_segment(cls.source, node)
            for nome, node in cls.metodos_ast.items()
        }

    def _ramo_sessao_http(self, nome):
        metodo = self.metodos_ast[nome]
        for node in metodo.body:
            if (
                isinstance(node, ast.If)
                and ast.unparse(node.test) == "sessao is not None and sessao.conectada"
            ):
                return ast.get_source_segment(self.source, node)
        self.fail(f"O método {nome} não possui o ramo esperado para sessão HTTP ativa.")

    def test_configuracoes_reutilizam_a_mesma_sessao_http_da_tela_mobile(self):
        metodo = self.metodos["_sessao_api_mobile"]
        self.assertIn('getattr(self.app, "_sessao_api_mobile", None)', metodo)
        self.assertIn("SessaoDesktopAPI", metodo)
        self.assertIn('setattr(self.app, "_sessao_api_mobile", sessao)', metodo)

    def test_listagem_http_filtra_as_contas_operacionais_no_servico(self):
        metodo = self.metodos["_atualizar_contas_compartilhadas"]
        self.assertIn("sessao.conectada", metodo)
        self.assertIn("contas_http.listar_contas_compartilhadas(api)", metodo)
        self.assertIn("ui_workers", self.source)
        self.assertIn("self._renderizar_contas_compartilhadas(contas)", metodo)

    def test_criar_conta_usa_post_http_quando_sessao_estiver_ativa(self):
        metodo = self.metodos["_criar_conta_compartilhada"]
        self.assertIn("sessao.conectada", metodo)
        self.assertIn("contas_http.criar_conta_compartilhada(", metodo)
        self.assertIn("self._executar_conta_http(", metodo)

    def test_ativar_desativar_e_redefinir_senha_usam_http(self):
        estado = self.metodos["_alterar_estado_conta"]
        senha = self.metodos["_redefinir_senha_conta"]
        self.assertIn("contas_http.alterar_estado_conta_compartilhada", estado)
        self.assertIn("contas_http.redefinir_senha_conta_compartilhada", senha)
        self.assertIn("self._executar_conta_http(", estado)
        self.assertIn("self._executar_conta_http(", senha)

    def test_ramo_http_nao_contem_acesso_sqlite_local_ou_fallback(self):
        for nome in (
            "_atualizar_contas_compartilhadas",
            "_criar_conta_compartilhada",
            "_alterar_estado_conta",
            "_redefinir_senha_conta",
        ):
            with self.subTest(metodo=nome):
                trecho_http = self._ramo_sessao_http(nome)
                self.assertNotIn("servidor_mobile.conectar(", trecho_http)
                self.assertNotIn("servidor_mobile.preparar_banco(", trecho_http)
                self.assertNotIn("self._mobile_db_path()", trecho_http)
                self.assertIn("return", trecho_http)

    def test_tela_configuracoes_permanece_sintaticamente_valida(self):
        ast.parse(self.source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
