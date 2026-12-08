"""Testes da rolagem por pixels dos painéis e formulários."""
import unittest

from ui_scroll import (
    _evento_em_scrollable_aninhado,
    _mouse_wheel_suave,
    pixels_rolagem_mouse,
    rolar_canvas_em_pixels,
)


class CanvasFalso:
    def __init__(self, scrollregion="0 0 300 1000", largura=300, altura=200, vista=(0.2, 0.4)):
        self._scrollregion = scrollregion
        self._largura = largura
        self._altura = altura
        self._vista = vista
        self.destino = None

    def cget(self, chave):
        if chave == "scrollregion":
            return self._scrollregion
        raise KeyError(chave)

    def winfo_width(self):
        return self._largura

    def winfo_height(self):
        return self._altura

    def yview(self):
        return self._vista

    def xview(self):
        return self._vista

    def yview_moveto(self, destino):
        self.destino = destino
        self._vista = (destino, destino + self._altura / 1000)

    def xview_moveto(self, destino):
        self.destino = destino


class TestVelocidadeRolagemSuave(unittest.TestCase):
    def test_windows_converte_entales_em_deslocamentos_curto_em_pixels(self):
        self.assertEqual(pixels_rolagem_mouse(120, plataforma="win32"), -96)
        self.assertEqual(pixels_rolagem_mouse(-120, plataforma="win32"), 96)
        self.assertEqual(pixels_rolagem_mouse(60, plataforma="win32"), -48)

    def test_trackpad_mac_preserva_deltas_pequenos(self):
        self.assertEqual(pixels_rolagem_mouse(1, plataforma="darwin"), -12)
        self.assertEqual(pixels_rolagem_mouse(-2, plataforma="darwin"), 24)

    def test_botoes_de_roda_x11_movem_um_deslocamento_curto(self):
        self.assertEqual(pixels_rolagem_mouse(numero=4, plataforma="linux"), -96)
        self.assertEqual(pixels_rolagem_mouse(numero=5, plataforma="linux"), 96)

    def test_delta_zero_ou_invalido_nao_move_o_canvas(self):
        self.assertEqual(pixels_rolagem_mouse(0, plataforma="win32"), 0)
        self.assertEqual(pixels_rolagem_mouse("inválido", plataforma="win32"), 0)

    def test_canvas_move_exatamente_os_pixels_solicitados(self):
        canvas = CanvasFalso(vista=(0.2, 0.4))
        self.assertTrue(rolar_canvas_em_pixels(canvas, 32))
        self.assertAlmostEqual(canvas.destino, 0.232)

    def test_canvas_nao_ultrapassa_o_fim_da_regiao(self):
        canvas = CanvasFalso(vista=(0.79, 0.99))
        self.assertTrue(rolar_canvas_em_pixels(canvas, 1000))
        self.assertAlmostEqual(canvas.destino, 0.8)

    def test_canvas_sem_conteudo_extra_nao_tenta_rolar(self):
        canvas = CanvasFalso(scrollregion="0 0 300 200", altura=200, vista=(0.0, 1.0))
        self.assertFalse(rolar_canvas_em_pixels(canvas, 32))


class TestRodaEmScrollablesAninhados(unittest.TestCase):
    def test_roda_sobre_lista_interna_nao_deve_mover_o_painel_externo(self):
        class ScrollableFalso:
            pass

        class WidgetFalso:
            def __init__(self, master=None):
                self.master = master

        canvas_externo = WidgetFalso()
        lista_interna = ScrollableFalso()
        lista_interna.master = canvas_externo
        item_da_lista = WidgetFalso(lista_interna)
        painel_externo = ScrollableFalso()

        self.assertTrue(_evento_em_scrollable_aninhado(
            item_da_lista, painel_externo, canvas_externo, ScrollableFalso
        ))

    def test_roda_na_propria_lista_nao_e_considerada_rolagem_aninhada(self):
        class ScrollableFalso:
            pass

        class WidgetFalso:
            def __init__(self, master=None):
                self.master = master

        canvas_interno = WidgetFalso()
        lista_interna = ScrollableFalso()
        lista_interna.master = canvas_interno
        item_da_lista = WidgetFalso(lista_interna)

        self.assertFalse(_evento_em_scrollable_aninhado(
            item_da_lista, lista_interna, canvas_interno, ScrollableFalso
        ))

    def test_lista_interna_so_bloqueia_painel_externo_enquanto_pode_rolar(self):
        class ScrollableFalso:
            pass

        class WidgetFalso:
            def __init__(self, master=None):
                self.master = master

        canvas_externo = WidgetFalso()
        lista_interna = ScrollableFalso()
        lista_interna.master = canvas_externo
        item_da_lista = WidgetFalso(lista_interna)
        lista_interna._parent_canvas = CanvasFalso(vista=(0.2, 0.4))

        self.assertTrue(_evento_em_scrollable_aninhado(
            item_da_lista, object(), canvas_externo, ScrollableFalso, pixels=96
        ))
        lista_interna._parent_canvas = CanvasFalso(vista=(0.8, 1.0))
        self.assertFalse(_evento_em_scrollable_aninhado(
            item_da_lista, object(), canvas_externo, ScrollableFalso, pixels=96
        ))

    def test_lista_interna_no_limite_entrega_a_roda_ao_painel_externo(self):
        class ScrollableFalso:
            def __init__(self, canvas, master=None):
                self._parent_canvas = canvas
                self.master = master
                self._shift_pressed = False

            def check_if_master_is_canvas(self, _widget):
                return True

        class WidgetFalso:
            def __init__(self, master=None):
                self.master = master

        canvas_externo = CanvasFalso(vista=(0.2, 0.4))
        painel = ScrollableFalso(canvas_externo)
        canvas_interno = CanvasFalso(vista=(0.8, 1.0))
        lista = ScrollableFalso(canvas_interno, master=object())
        alvo = WidgetFalso(lista)
        evento = type("Evento", (), {"widget": alvo, "delta": -120})()

        resultado = _mouse_wheel_suave(painel, evento, ScrollableFalso)
        self.assertEqual(resultado, "break")
        self.assertAlmostEqual(canvas_externo.destino, 0.2 + 96 / 1000)


class CanvasAnimadoFalso:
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


class TestAnimacaoRolagem(unittest.TestCase):
    def test_roda_anima_com_desaceleracao_em_vez_de_saltar(self):
        canvas = CanvasAnimadoFalso()
        inicial = canvas.posicao
        self.assertTrue(rolar_canvas_em_pixels(canvas, 96, animar=True))
        self.assertEqual(canvas.posicao, inicial)
        self.assertTrue(canvas.tarefas)
        canvas.executar_animacoes()
        self.assertAlmostEqual(canvas.posicao, inicial + 96 / 1100, places=6)

    def test_movimentos_rapidos_somam_deslocamento_e_substituem_animacao_anterior(self):
        canvas = CanvasAnimadoFalso()
        inicial = canvas.posicao
        rolar_canvas_em_pixels(canvas, 96, animar=True)
        rolar_canvas_em_pixels(canvas, 96, animar=True)
        canvas.executar_animacoes()
        self.assertAlmostEqual(canvas.posicao, inicial + 192 / 1100, places=6)

    def test_chamadas_programaticas_mantem_movimento_imediato(self):
        canvas = CanvasAnimadoFalso()
        self.assertTrue(rolar_canvas_em_pixels(canvas, 96))
        self.assertAlmostEqual(canvas.posicao, 0.1 + 96 / 1100, places=6)
        self.assertFalse(canvas.tarefas)


if __name__ == "__main__":
    unittest.main(verbosity=2)
