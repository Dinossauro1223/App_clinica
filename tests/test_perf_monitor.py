import os
import unittest
from unittest import mock

import perf_monitor


class TestMonitorDesempenho(unittest.TestCase):
    def setUp(self):
        perf_monitor.limpar()

    def test_nao_coleta_quando_desativado(self):
        with mock.patch.dict(os.environ, {"NUTRILAB_PERF_MONITOR": "0"}):
            perf_monitor.registrar_duracao("teste", 12)
        self.assertEqual(perf_monitor.snapshot(), {})

    def test_agrega_duracao_contagem_e_erros(self):
        with mock.patch.dict(os.environ, {"NUTRILAB_PERF_MONITOR": "1"}):
            perf_monitor.registrar_duracao("sqlite.conectar", 4)
            perf_monitor.registrar_duracao("sqlite.conectar", 6, erro=True)
        item = perf_monitor.snapshot()["sqlite.conectar"]
        self.assertEqual(item["contagem"], 2)
        self.assertEqual(item["erros"], 1)
        self.assertEqual(item["total_ms"], 10)
        self.assertEqual(item["max_ms"], 6)
        self.assertEqual(item["media_ms"], 5)

    def test_context_manager_registra_excecao_e_a_propaga(self):
        with mock.patch.dict(os.environ, {"NUTRILAB_PERF_MONITOR": "1"}):
            with self.assertRaisesRegex(ValueError, "teste"):
                with perf_monitor.medir("operacao.teste"):
                    raise ValueError("teste")
        self.assertEqual(perf_monitor.snapshot()["operacao.teste"]["erros"], 1)

    def test_decorador_preserva_retorno_e_mede_funcao(self):
        with mock.patch.dict(os.environ, {"NUTRILAB_PERF_MONITOR": "1"}):
            @perf_monitor.medir_funcao("tela.mapa")
            def executar(valor):
                return valor * 2
            self.assertEqual(executar(21), 42)
        self.assertEqual(perf_monitor.snapshot()["tela.mapa"]["contagem"], 1)

    def test_decorador_preserva_excecoes(self):
        with mock.patch.dict(os.environ, {"NUTRILAB_PERF_MONITOR": "1"}):
            @perf_monitor.medir_funcao("tela.erro")
            def falhar():
                raise RuntimeError("falha")
            with self.assertRaisesRegex(RuntimeError, "falha"):
                falhar()
        self.assertEqual(perf_monitor.snapshot()["tela.erro"]["erros"], 1)

    def test_limita_quantidade_de_rotulos(self):
        with mock.patch.dict(os.environ, {"NUTRILAB_PERF_MONITOR": "1"}):
            for i in range(200):
                perf_monitor.registrar_duracao(f"operacao.{i}", i)
        self.assertLessEqual(len(perf_monitor.snapshot()), 128)


if __name__ == "__main__":
    unittest.main()
