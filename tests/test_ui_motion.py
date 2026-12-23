import unittest

import ui_motion


class WidgetFalso:
    def __init__(self, width=100):
        self.width = width
        self.x = 0
        self.text_color = "#000000"
        self.colors = []
        self.columns = []
        self.callbacks = {}
        self.proximo = 0
        self.cancelados = set()

    def configure(self, **kwargs):
        self.width = kwargs.get("width", self.width)
        self.text_color = kwargs.get("text_color", self.text_color)
        if "text_color" in kwargs:
            self.colors.append(self.text_color)

    def grid_columnconfigure(self, coluna, **kwargs):
        self.columns.append((coluna, kwargs.get("minsize")))

    def place_configure(self, **kwargs):
        self.x = kwargs.get("x", self.x)

    def after(self, _ms, callback):
        self.proximo += 1
        self.callbacks[self.proximo] = callback
        return self.proximo

    def after_cancel(self, ident):
        self.cancelados.add(ident)
        self.callbacks.pop(ident, None)

    def executar_todos(self):
        while self.callbacks:
            ident = min(self.callbacks)
            callback = self.callbacks.pop(ident)
            callback()


class TesteAnimacoesUI(unittest.TestCase):
    def test_animacao_termina_na_largura_alvo(self):
        widget = WidgetFalso(200)
        larguras = []
        ui_motion.animar_largura(widget, 200, 58, duracao_ms=90, passos=9,
                                 ao_atualizar=larguras.append)
        widget.executar_todos()
        self.assertEqual(widget.width, 58)
        self.assertEqual(larguras[-1], 58)
        self.assertGreater(len(larguras), 2)

    def test_nova_animacao_cancela_a_anterior(self):
        widget = WidgetFalso(200)
        ui_motion.animar_largura(widget, 200, 58, passos=8)
        primeiro = next(iter(widget.callbacks))
        ui_motion.animar_largura(widget, 200, 200, passos=4)
        self.assertIn(primeiro, widget.cancelados)
        widget.executar_todos()
        self.assertEqual(widget.width, 200)

    def test_fade_de_rotulo_termina_na_cor_alvo(self):
        widget = WidgetFalso()
        ui_motion.animar_cor_texto(
            widget, "#0F3D2E", "#FFFFFF", duracao_ms=170, passos=11
        )
        widget.executar_todos()
        self.assertEqual(widget.text_color, "#FFFFFF")
        self.assertGreater(len(widget.colors), 2)

    def test_novo_fade_cancela_o_anterior(self):
        widget = WidgetFalso()
        ui_motion.animar_cor_texto(widget, "#FFFFFF", "#0F3D2E", passos=12)
        primeiro = next(iter(widget.callbacks))
        ui_motion.animar_cor_texto(widget, "#FFFFFF", "#FFFFFF", passos=4)
        self.assertIn(primeiro, widget.cancelados)
        widget.executar_todos()
        self.assertEqual(widget.text_color, "#FFFFFF")

    def test_coluna_de_grade_anima_ate_o_valor_final(self):
        widget = WidgetFalso()
        ui_motion.animar_coluna_grade(
            widget, 0, 58, 250, duracao_ms=320, passos=20
        )
        widget.executar_todos()
        self.assertEqual(widget.columns[-1], (0, 250))
        self.assertGreater(len(widget.columns), 10)

    def test_deslizamento_termina_sem_alterar_largura(self):
        widget = WidgetFalso(640)
        ui_motion.animar_deslocamento_horizontal(
            widget, inicio=14, fim=0, duracao_ms=90, passos=6
        )
        self.assertEqual(widget.x, 14)
        widget.executar_todos()
        self.assertEqual(widget.x, 0)
        self.assertEqual(widget.width, 640)

    def test_novo_deslizamento_cancela_o_anterior(self):
        widget = WidgetFalso(640)
        ui_motion.animar_deslocamento_horizontal(widget, inicio=18, fim=0, passos=8)
        primeiro = next(iter(widget.callbacks))
        ui_motion.animar_deslocamento_horizontal(widget, inicio=8, fim=0, passos=4)
        self.assertIn(primeiro, widget.cancelados)
        widget.executar_todos()
        self.assertEqual(widget.x, 0)
