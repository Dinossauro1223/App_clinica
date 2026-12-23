"""Garante que as telas operacionais usem a paleta dinâmica do tema."""
import re
import unittest
from pathlib import Path

import tema


class TestTemaGlobal(unittest.TestCase):
    def test_telas_nao_contem_cores_hex_fixas(self):
        raiz = Path(__file__).resolve().parents[1]
        modulos = (
            "main.py", "tela_abertura.py", "ambulatorial_ui.py",
            "gestao_alimentar_ui.py", "mapa_ui.py", "condutas_alta_ui.py",
            "almox_ui.py", "mobile_ui.py", "configuracoes_ui.py", "inicio_ui.py",
        )
        padrao = re.compile(r"""["']#[0-9a-fA-F]{3,8}["']""")
        for modulo in modulos:
            fonte = (raiz / modulo).read_text(encoding="utf-8")
            self.assertIsNone(padrao.search(fonte), f"{modulo} ainda contém cor fixa")

    def test_telas_nao_usam_cores_nomeadas_fixadas_em_cartoes(self):
        raiz = Path(__file__).resolve().parents[1]
        modulos = (
            "gestao_alimentar_ui.py", "mapa_ui.py", "condutas_alta_ui.py",
            "almox_ui.py",
        )
        padrao = re.compile(r"""(?:fg_color|background)\s*=\s*["'](?:white|black)["']""", re.IGNORECASE)
        for modulo in modulos:
            fonte = (raiz / modulo).read_text(encoding="utf-8")
            self.assertIsNone(padrao.search(fonte), f"{modulo} ainda fixa branco/preto")

    def test_abas_clinicas_usam_estados_compartilhados_de_selecao(self):
        fonte = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
        for trecho in (
            'kwargs.setdefault("segmented_button_selected_color", tema.VERDE_CLARO)',
            'kwargs.setdefault("segmented_button_selected_hover_color", tema.SELECAO_HOVER)',
            'kwargs.setdefault("segmented_button_unselected_color", tema.BRANCO)',
            'kwargs.setdefault("segmented_button_unselected_hover_color", tema.VERDE_CLARO)',
            'kwargs.setdefault("text_color", tema.TEXTO)',
        ):
            self.assertIn(trecho, fonte)

    @staticmethod
    def _contraste(fundo, texto):
        def luminancia(cor):
            canais = [int(cor[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            lineares = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in canais]
            return 0.2126 * lineares[0] + 0.7152 * lineares[1] + 0.0722 * lineares[2]
        claro, escuro = sorted((luminancia(fundo), luminancia(texto)), reverse=True)
        return (claro + 0.05) / (escuro + 0.05)

    def test_cores_de_selecao_tem_contraste_legivel_nos_dois_temas(self):
        for modo in (0, 1):
            fundo = tema.VERDE_CLARO[modo]
            texto = tema.TEXTO[modo]
            hover = tema.SELECAO_HOVER[modo]
            self.assertGreaterEqual(self._contraste(fundo, texto), 4.5)
            self.assertGreaterEqual(self._contraste(hover, texto), 4.5)
            self.assertGreaterEqual(
                self._contraste(tema.VERDE_ESC[modo], tema.TEXTO_INVERTIDO[modo]), 4.5
            )
            self.assertGreaterEqual(
                self._contraste(tema.VERDE[modo], tema.TEXTO_INVERTIDO[modo]), 4.5
            )
            self.assertGreaterEqual(
                self._contraste(tema.VERDE_HOVER[modo], tema.TEXTO_INVERTIDO[modo]), 4.5
            )
            self.assertGreaterEqual(
                self._contraste(tema.LARANJA[modo], tema.TEXTO_LARANJA_BOTAO[modo]), 4.5
            )
        self.assertEqual(tema.TEXTO_INVERTIDO[0], "#FFFFFF")
        self.assertNotEqual(tema.TEXTO_INVERTIDO[0], tema.TEXTO_INVERTIDO[1])

    def test_barra_lateral_usa_texto_adaptativo_sobre_superficie_verde(self):
        fonte = (Path(__file__).resolve().parents[1] / "navegacao_ui.py").read_text(encoding="utf-8")
        self.assertIn("tema.cor_atual(tema.TEXTO_INVERTIDO)", fonte)
        self.assertIn("fill=self.cor_texto", fonte)
        self.assertNotIn("text_color=tema.LARANJA_TEXTO, anchor=\"w\"", fonte)
        self.assertNotIn('text_color=tema.SUAVE, justify="left", anchor="w"', fonte)

    def test_paleta_cobre_estados_de_erro_e_informacao(self):
        for nome in ("ERRO", "ERRO_HOVER", "AZUL", "AZUL_HOVER"):
            valor = getattr(tema, nome)
            self.assertEqual(len(valor), 2)
            self.assertNotEqual(valor[0], valor[1])


if __name__ == "__main__":
    unittest.main()
