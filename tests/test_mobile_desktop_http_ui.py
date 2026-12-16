# -*- coding: utf-8 -*-
"""Contrato estático do envio HTTP na tela Mobile (Copa)."""
import ast
import unittest
from pathlib import Path


RAIZ = Path(__file__).resolve().parents[1]
ARQUIVO = RAIZ / "mobile_ui.py"


class TestMobileUIHttpAutenticado(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.texto = ARQUIVO.read_text(encoding="utf-8")
        cls.arvore = ast.parse(cls.texto, filename=str(ARQUIVO))
        cls.classe = next(
            no for no in cls.arvore.body
            if isinstance(no, ast.ClassDef) and no.name == "MobileUI"
        )
        cls.metodos = {
            no.name: no for no in cls.classe.body
            if isinstance(no, (ast.FunctionDef, ast.AsyncFunctionDef))
        }

    def _chamadas(self, no):
        return [
            ast.unparse(item.func) if isinstance(item, ast.Call) else ""
            for item in ast.walk(no)
            if isinstance(item, ast.Call)
        ]

    def test_tela_expoe_acao_http_separada_do_fluxo_legado(self):
        botoes = [
            item for item in ast.walk(self.metodos["mostrar"])
            if isinstance(item, ast.Call)
            and isinstance(item.func, ast.Name)
            and item.func.id == "_btn"
            and len(item.args) >= 3
            and isinstance(item.args[1], ast.Constant)
            and item.args[1].value == "Enviar via HTTP"
        ]
        self.assertEqual(len(botoes), 1)
        self.assertEqual(
            ast.unparse(botoes[0].args[2]),
            "self._enviar_http",
        )
        self.assertIn("def _enviar(self):", self.texto)

    def test_envio_http_usa_servico_http_e_nao_abre_banco_mobile(self):
        chamadas = self._chamadas(self.metodos["_executar_envio_http"])
        self.assertIn("enviar_mapa_http", chamadas)
        self.assertIn("ui_workers.executar_em_segundo_plano", chamadas)
        fonte = ast.get_source_segment(self.texto, self.metodos["_executar_envio_http"])
        self.assertNotIn("im._abrir_mobile", fonte)
        self.assertNotIn("im.ler_mobile", fonte)
        self.assertNotIn("im.enviar_mapa(", fonte)

    def test_login_exige_perfil_admin_e_nao_persiste_credenciais(self):
        metodo = self.metodos["_abrir_login_http"]
        chamadas = self._chamadas(metodo)
        self.assertIn("ClienteAPI", chamadas)
        self.assertIn("api.login", chamadas)
        self.assertIn("api.usuario_atual", chamadas)
        fonte = ast.get_source_segment(self.texto, metodo)
        self.assertIn('usuario.get("perfil") != "admin"', fonte)
        self.assertIn('credenciais.clear()', fonte)
        self.assertIn('ent_senha.delete(0, "end")', fonte)
        self.assertNotIn("sqlite3.connect", fonte)
        self.assertNotIn("json.dump", fonte)
        self.assertNotIn("write_text", fonte)

    def test_token_fica_em_memoria_e_expiracao_limpa_a_sessao(self):
        init = ast.get_source_segment(self.texto, self.metodos["__init__"])
        obter = ast.get_source_segment(self.texto, self.metodos["_obter_sessao_http"])
        envio = ast.get_source_segment(self.texto, self.metodos["_executar_envio_http"])
        self.assertIn("self._api_cliente = None", init)
        self.assertIn("self._api_cliente.autenticado", obter)
        self.assertIn("self._api_cliente.encerrar_sessao()", obter)
        self.assertIn("self._api_cliente.encerrar_sessao()", envio)
        self.assertNotIn("open(", init)
        self.assertNotIn("write_text", init)
        self.assertNotIn("json.dump", init)

    def test_resumo_exibe_so_quantidades_e_divergencias_da_conferencia(self):
        funcao = next(
            no for no in self.arvore.body
            if isinstance(no, ast.FunctionDef) and no.name == "_resumo_envio_http"
        )
        fonte = ast.get_source_segment(self.texto, funcao)
        for campo in ("confirmados", "divergentes", "aviso_criado"):
            self.assertIn(campo, fonte)
        self.assertIn("conferido(s)", fonte)


if __name__ == "__main__":
    unittest.main(verbosity=2)
