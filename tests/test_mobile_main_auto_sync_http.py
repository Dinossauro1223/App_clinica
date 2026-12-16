# -*- coding: utf-8 -*-
"""Contrato da sincronização periódica do main.py com transporte HTTP preferencial."""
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

    def test_sessao_admin_conectada_prioriza_sincronizacao_http(self):
        self.assertIn('getattr(self, "_sessao_api_mobile", None)', self.codigo_metodo)
        self.assertIn('getattr(sessao_http, "conectada", False)', self.codigo_metodo)
        self.assertIn("sincronizar_automaticamente_http(", self.codigo_metodo)
        self.assertLess(
            self.codigo_metodo.index("sincronizar_automaticamente_http("),
            self.codigo_metodo.index('urllib.request.urlopen("http://127.0.0.1:8765/api/status"'),
        )

    def test_fluxo_legado_fica_condicionado_a_ausencia_de_sessao_http(self):
        self.assertIn("im.caminho_mobile_db(", self.codigo_metodo)
        self.assertIn("im.sincronizar_automaticamente(", self.codigo_metodo)
        self.assertIn("if sessao_http is not None and getattr(sessao_http, \"conectada\", False):", self.codigo_metodo)
        self.assertIn("Compatibilidade temporária para instalações ainda sem sessão HTTP.", self.codigo_metodo)

    def test_falha_http_nao_e_capturada_para_cair_no_sqlite_legado(self):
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
        pais = []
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
                pais.append(pai)
                pilha.append(pai)
        self.assertFalse(any(isinstance(node, ast.Try) for node in pais))

    def test_sincronizacao_periodica_continua_em_worker(self):
        self.assertIn("ui_workers.executar_em_segundo_plano(", self.codigo_metodo)
        self.assertIn('nome="nutrilab-sincronizacao-automatica"', self.codigo_metodo)


if __name__ == "__main__":
    unittest.main(verbosity=2)
