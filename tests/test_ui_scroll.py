"""Testes da rolagem acelerada dos painéis CustomTkinter."""
import unittest

from ui_scroll import (
    _evento_em_scrollable_aninhado,
    unidades_rolagem_mouse,
)


class TestVelocidadeRolagemMouse(unittest.TestCase):
    def test_windows_usa_tres_vezes_o_deslocamento_padrao_do_customtkinter(self):
        # CustomTkinter 5.2.2 usa delta / 6 no Windows: 120 -> 20 unidades.
        self.assertEqual(unidades_rolagem_mouse(120, plataforma="win32", fator=1), -20)
        self.assertEqual(unidades_rolagem_mouse(120, plataforma="win32"), -60)
        self.assertEqual(unidades_rolagem_mouse(-120, plataforma="win32"), 60)

    def test_macos_e_linux_multiplicam_o_delta_por_tres(self):
        self.assertEqual(unidades_rolagem_mouse(1, plataforma="darwin"), -3)
        self.assertEqual(unidades_rolagem_mouse(-1, plataforma="linux"), 3)
        self.assertEqual(unidades_rolagem_mouse(120, plataforma="linux"), -360)

    def test_botoes_de_roda_x11_movem_tres_unidades(self):
        self.assertEqual(unidades_rolagem_mouse(numero=4, plataforma="linux"), -3)
        self.assertEqual(unidades_rolagem_mouse(numero=5, plataforma="linux"), 3)

    def test_delta_pequeno_nao_fica_sem_resposta(self):
        self.assertEqual(unidades_rolagem_mouse(1, plataforma="win32"), -1)
        self.assertEqual(unidades_rolagem_mouse(-1, plataforma="win32"), 1)

    def test_delta_ausente_ou_invalido_nao_move_o_canvas(self):
        self.assertEqual(unidades_rolagem_mouse(0, plataforma="win32"), 0)
        self.assertEqual(unidades_rolagem_mouse("inválido", plataforma="win32"), 0)

    def test_canvas_nativo_da_sidebar_tambem_fica_tres_vezes_mais_rapido(self):
        from ui_scroll import unidades_rolagem_canvas_nativo

        self.assertEqual(unidades_rolagem_canvas_nativo(120), -3)
        self.assertEqual(unidades_rolagem_canvas_nativo(-120), 3)
        self.assertEqual(unidades_rolagem_canvas_nativo(numero=4), -3)
        self.assertEqual(unidades_rolagem_canvas_nativo(numero=5), 3)
        self.assertEqual(unidades_rolagem_canvas_nativo(0), 0)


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


if __name__ == "__main__":
    unittest.main(verbosity=2)
