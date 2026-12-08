import unittest
import threading

import ui_workers


class JanelaFalsa:
    def __init__(self):
        self.callbacks = []
        self.viva = True

    def after(self, _ms, callback):
        self.callbacks.append(callback)

    def winfo_exists(self):
        return self.viva


class TesteTarefasUI(unittest.TestCase):
    def _executar_e_entregar(self, trabalho, **callbacks):
        janela = JanelaFalsa()
        thread = ui_workers.executar_em_segundo_plano(janela, trabalho, **callbacks)
        thread.join(timeout=2)
        self.assertFalse(thread.is_alive(), "A tarefa de teste não terminou")
        self.assertEqual(len(janela.callbacks), 1)
        janela.callbacks.pop(0)()
        return janela

    def test_entrega_resultado_no_callback(self):
        resultados = []
        finalizou = []
        self._executar_e_entregar(lambda: 42, ao_sucesso=resultados.append,
                                  ao_finalizar=lambda: finalizou.append(True))
        self.assertEqual(resultados, [42])
        self.assertEqual(finalizou, [True])

    def test_entrega_excecao_sem_perder_finalizacao(self):
        erros = []
        finalizou = []
        def falhar():
            raise ValueError("falha simulada")
        self._executar_e_entregar(falhar, ao_erro=erros.append,
                                  ao_finalizar=lambda: finalizou.append(True))
        self.assertEqual(len(erros), 1)
        self.assertIsInstance(erros[0], ValueError)
        self.assertEqual(finalizou, [True])

    def test_pool_limita_o_numero_de_tarefas_simultaneas(self):
        lock = threading.Lock()
        liberar = threading.Event()
        trabalhadores_prontos = threading.Event()
        ativos = 0
        max_ativos = 0
        ids_trabalhadores = set()
        janela = JanelaFalsa()

        def trabalho():
            nonlocal ativos, max_ativos
            with lock:
                ativos += 1
                max_ativos = max(max_ativos, ativos)
                ids_trabalhadores.add(threading.get_ident())
                if ativos >= ui_workers.MAX_TRABALHADORES:
                    trabalhadores_prontos.set()
            try:
                liberar.wait(3)
            finally:
                with lock:
                    ativos -= 1

        handles = [
            ui_workers.executar_em_segundo_plano(janela, trabalho, nome=f"pool-teste-{i}")
            for i in range(9)
        ]
        try:
            self.assertTrue(trabalhadores_prontos.wait(2), "O pool não iniciou os trabalhadores esperados")
            with lock:
                self.assertEqual(max_ativos, ui_workers.MAX_TRABALHADORES)
                self.assertLessEqual(len(ids_trabalhadores), ui_workers.MAX_TRABALHADORES)
        finally:
            liberar.set()

        for handle in handles:
            handle.join(timeout=3)
        self.assertTrue(all(not handle.is_alive() for handle in handles))
        self.assertLessEqual(len(ids_trabalhadores), ui_workers.MAX_TRABALHADORES)

    def test_janela_fechada_descarta_callback(self):
        janela = JanelaFalsa()
        chamados = []
        thread = ui_workers.executar_em_segundo_plano(
            janela, lambda: "resultado", ao_sucesso=chamados.append)
        thread.join(timeout=2)
        janela.viva = False
        janela.callbacks.pop(0)()
        self.assertEqual(chamados, [])
