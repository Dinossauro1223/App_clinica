"""Testes da distribuição responsiva dos controles do NutriLab."""
import unittest

import ui_layout


class TestLayoutResponsivo(unittest.TestCase):
    def test_sempre_reserva_ao_menos_uma_coluna(self):
        for largura in (0, 1, 30, 100, 149):
            self.assertEqual(
                ui_layout.colunas_responsivas(largura, largura_minima=150),
                1,
            )

    def test_aumenta_colunas_conforme_a_largura_disponivel(self):
        self.assertEqual(ui_layout.colunas_responsivas(150), 1)
        self.assertEqual(ui_layout.colunas_responsivas(316), 1)
        self.assertEqual(ui_layout.colunas_responsivas(324), 2)
        self.assertEqual(ui_layout.colunas_responsivas(800), 5)
        self.assertEqual(ui_layout.colunas_responsivas(1680), 10)

    def test_respeita_limite_de_colunas(self):
        self.assertEqual(
            ui_layout.colunas_responsivas(3000, max_colunas=6),
            6,
        )

    def test_largura_das_celulas_cabe_no_container(self):
        for largura in (324, 500, 800, 1280, 1680):
            colunas = ui_layout.colunas_responsivas(largura)
            largura_celula = ui_layout.largura_coluna_responsiva(largura, colunas)
            ocupacao = colunas * largura_celula + (colunas + 1) * 8
            self.assertLessEqual(ocupacao, largura)
            self.assertGreaterEqual(largura_celula, 150)


if __name__ == "__main__":
    unittest.main(verbosity=2)
