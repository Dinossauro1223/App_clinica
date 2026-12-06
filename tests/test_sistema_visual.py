"""Regressões do sistema visual compartilhado do NutriLab."""
import unittest

import tema


class TestSistemaVisual(unittest.TestCase):
    def test_tokens_visuais_sao_compartilhados(self):
        self.assertEqual(tema.TEXTO_INVERTIDO, ("#FFFFFF", "#10251A"))
        self.assertGreaterEqual(tema.RAIO_CARTAO, 12)
        self.assertGreaterEqual(tema.RAIO_CONTROLE, 8)
        self.assertGreaterEqual(tema.ALTURA_CONTROLE, 38)
        self.assertEqual(tema.FAMILIA_FONTE, "Segoe UI")

    def test_fonte_tem_fallback_para_testes_sem_janela_tk(self):
        fonte = tema.fonte(12, "bold")
        self.assertTrue(isinstance(fonte, tuple) or hasattr(fonte, "cget"))

    def test_componentes_visuais_reutilizaveis_estao_disponiveis(self):
        self.assertTrue(callable(tema.cartao))
        self.assertTrue(callable(tema.cabecalho_pagina))
        self.assertTrue(callable(tema.botao))
        self.assertTrue(callable(tema.segmentado))

    def test_paleta_clara_e_escura_e_completa(self):
        for nome in ("BRANCO", "FUNDO", "BORDA", "VERDE_ESC", "VERDE", "VERDE_HOVER", "VERDE_CLARO"):
            cor = getattr(tema, nome)
            self.assertEqual(len(cor), 2, nome)
            self.assertNotEqual(cor[0], cor[1], nome)


if __name__ == "__main__":
    unittest.main()
