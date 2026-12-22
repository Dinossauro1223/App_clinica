# -*- coding: utf-8 -*-
"""Contratos que impedem o retorno de acesso local ao mobile.db."""

import ast
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def method_source(path, class_name, method_name):
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            matches = [
                item for item in node.body
                if isinstance(item, ast.FunctionDef) and item.name == method_name
            ]
            if len(matches) != 1:
                raise AssertionError(
                    "%s.%s deve ter exatamente uma definição; encontradas=%d"
                    % (class_name, method_name, len(matches))
                )
            return ast.get_source_segment(source, matches[0])
    raise AssertionError("Classe não encontrada: " + class_name)


class TestDesktopSemSQLiteOperacionalMobile(unittest.TestCase):
    def test_sincronizacao_periodica_exige_sessao_http_e_nao_abre_banco_mobile(self):
        metodo = method_source(
            ROOT / "main.py", "AppClinica", "_sincronizar_mobile_periodicamente"
        )
        self.assertIn("sessao_http", metodo)
        self.assertIn("sincronizar_automaticamente_http", metodo)
        self.assertNotIn("im.sincronizar_automaticamente(", metodo)
        self.assertNotIn("im.caminho_mobile_db(", metodo)
        self.assertNotIn("sqlite3.connect(", metodo)
        self.assertNotIn("mobile.servidor", metodo)

    def test_configuracao_de_janelas_e_local_com_publicacao_mobile_opcional(self):
        metodo = method_source(
            ROOT / "configuracoes_ui.py", "ConfiguracoesUI", "_refeicoes"
        )
        self.assertIn("db_path = self._banco_refeicoes_local()", metodo)
        self.assertIn("rdb.listar_janelas(db_path)", metodo)
        self.assertIn("rdb.salvar_janela(db_path", metodo)
        self.assertIn("rdb.remover_janela(db_path", metodo)
        self.assertIn("Publicar no Mobile (opcional)", metodo)
        self.assertIn("salvar_janela_refeicao_http", metodo)
        self.assertIn("abrir_dialogo_conexao_http", metodo)
        self.assertNotIn("_mobile_db_path(", metodo)
        self.assertNotIn("sqlite3.connect(", metodo)
        self.assertNotIn("servidor_mobile.conectar(", metodo)

    def test_configuracao_de_custos_e_local_com_publicacao_mobile_opcional(self):
        metodo = method_source(
            ROOT / "configuracoes_ui.py", "ConfiguracoesUI", "_precos_refeicoes"
        )
        self.assertIn("db_path = self._banco_refeicoes_local()", metodo)
        self.assertIn("rdb.listar_precos_refeicoes(db_path)", metodo)
        self.assertIn("rdb.salvar_preco_refeicao(db_path", metodo)
        self.assertIn("rdb.remover_preco_refeicao(db_path", metodo)
        self.assertIn("Publicar no Mobile (opcional)", metodo)
        self.assertIn("salvar_preco_refeicao_http", metodo)
        self.assertIn("abrir_dialogo_conexao_http", metodo)
        self.assertNotIn("_mobile_db_path(", metodo)
        self.assertNotIn("sqlite3.connect(", metodo)
        self.assertNotIn("servidor_mobile.conectar(", metodo)


if __name__ == "__main__":
    unittest.main(verbosity=2)
