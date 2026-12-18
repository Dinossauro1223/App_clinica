# -*- coding: utf-8 -*-
"""Contrato da sincronização periódica exclusivamente pela API HTTP autenticada."""
import ast
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MAIN = ROOT / "main.py"


class TestMainPeriodicHttpSync(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = MAIN.read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.source)
        cls.classe = next(
            node for node in cls.tree.body
            if isinstance(node, ast.ClassDef)
            and any(
                isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                and item.name == "_sincronizar_mobile_periodicamente"
                for item in node.body
            )
        )
        cls.metodo = next(
            item for item in cls.classe.body
            if isinstance(item, ast.FunctionDef)
            and item.name == "_sincronizar_mobile_periodicamente"
        )
        cls.codigo_metodo = ast.get_source_segment(cls.source, cls.metodo)

    def test_sincronizacao_exige_sessao_admin_http(self):
        self.assertIn('getattr(self, "_sessao_api_mobile", None)', self.codigo_metodo)
        self.assertIn('getattr(sessao_http, "conectada", False)', self.codigo_metodo)
        self.assertIn("if sessao_http is None", self.codigo_metodo)
        self.assertIn("sincronizar_automaticamente_http(", self.codigo_metodo)

    def test_sincronizacao_periodica_nao_tem_fallback_sqlite_ou_http_anonimo(self):
        proibidos = (
            "im.caminho_mobile_db(",
            "im.sincronizar_automaticamente(",
            "urllib.request.urlopen(",
            "sqlite3.connect(",
        )
        for trecho in proibidos:
            with self.subTest(trecho=trecho):
                self.assertNotIn(trecho, self.codigo_metodo)

    def test_falha_http_nao_e_capturada_para_tentar_transporte_local(self):
        trabalho = next(
            node for node in ast.walk(self.metodo)
            if isinstance(node, ast.FunctionDef) and node.name == "trabalho"
        )
        chamada_http = next(
            node for node in ast.walk(trabalho)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "sincronizar_automaticamente_http"
        )
        mapa = {}
        for node in ast.walk(trabalho):
            for child in ast.iter_child_nodes(node):
                mapa.setdefault(id(child), []).append(node)
        pilha = [chamada_http]
        vistos = set()
        while pilha:
            atual = pilha.pop()
            if id(atual) in vistos:
                continue
            vistos.add(id(atual))
            for pai in mapa.get(id(atual), []):
                self.assertFalse(
                    isinstance(pai, ast.Try),
                    "Falha HTTP não pode acionar fallback SQLite/local.",
                )
                pilha.append(pai)

    def test_sincronizacao_periodica_continua_em_worker(self):
        self.assertIn("ui_workers.executar_em_segundo_plano(", self.codigo_metodo)
        self.assertIn('nome="nutrilab-sincronizacao-automatica"', self.codigo_metodo)


if __name__ == "__main__":
    unittest.main(verbosity=2)
