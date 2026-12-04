"""Testes da rolagem rápida e suave dos CTkScrollableFrame."""
import unittest

import ui_scroll


class CanvasFalso:
    def __init__(self):
        self.posicao = 0.1
        self.tarefas = {}
        self.proxima_tarefa = 0

    def cget(self, chave):
        if chave == "scrollregion":
            return "0 0 100 1100"
        raise KeyError(chave)

    def winfo_width(self):
        return 100

    def winfo_height(self):
        return 100

    def xview(self):
        return (0.0, 0.1)

    def yview(self):
        return (self.posicao, self.posicao + 100 / 1100)

    def xview_moveto(self, destino):
        self.posicao = destino

    def yview_moveto(self, destino):
        self.posicao = destino

    def after(self, _atraso, callback):
        self.proxima_tarefa += 1
        identificador = self.proxima_tarefa
        self.tarefas[identificador] = callback
        return identificador

    def after_cancel(self, identificador):
        self.tarefas.pop(identificador, None)

    def executar_animacoes(self, limite=100):
        passos = 0
        while self.tarefas and passos < limite:
            identificador = min(self.tarefas)
            callback = self.tarefas.pop(identificador)
            callback()
            passos += 1
        if self.tarefas:
            raise AssertionError("A animação não terminou dentro do limite de passos.")


class TestRolagemSuave(unittest.TestCase):
    def test_um_entalhe_tem_deslocamento_rapido_mas_controlado(self):
        self.assertEqual(ui_scroll.pixels_rolagem_mouse(delta=120, plataforma="win32"), -96)
        self.assertEqual(ui_scroll.pixels_rolagem_mouse(delta=-120, plataforma="win32"), 96)
        self.assertEqual(ui_scroll.pixels_rolagem_mouse(numero=4), -96)
        self.assertEqual(ui_scroll.pixels_rolagem_mouse(numero=5), 96)

    def test_roda_anima_em_vez_de_saltar_diretamente_para_o_destino(self):
        canvas = CanvasFalso()
        inicial = canvas.posicao
        self.assertTrue(ui_scroll.rolar_canvas_em_pixels(canvas, 96, animar=True))
        self.assertEqual(canvas.posicao, inicial)
        self.assertTrue(canvas.tarefas)
        canvas.executar_animacoes()
        self.assertAlmostEqual(canvas.posicao, inicial + 96 / 1100, places=6)

    def test_eventos_seguidos_somam_destino_sem_perder_a_animacao(self):
        canvas = CanvasFalso()
        inicial = canvas.posicao
        ui_scroll.rolar_canvas_em_pixels(canvas, 96, animar=True)
        ui_scroll.rolar_canvas_em_pixels(canvas, 96, animar=True)
        canvas.executar_animacoes()
        self.assertAlmostEqual(canvas.posicao, inicial + 192 / 1100, places=6)

    def test_chamadas_programaticas_continuam_imediatas(self):
        canvas = CanvasFalso()
        self.assertTrue(ui_scroll.rolar_canvas_em_pixels(canvas, 96))
        self.assertAlmostEqual(canvas.posicao, 0.1 + 96 / 1100, places=6)
        self.assertFalse(canvas.tarefas)


if __name__ == "__main__":
    unittest.main(verbosity=2)
