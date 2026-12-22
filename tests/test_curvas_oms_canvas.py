# -*- coding: utf-8 -*-
"""Testes do renderer Canvas das curvas OMS com tabelas LMS sintéticas."""
import unittest

import curvas_oms_canvas as curvas


class TabelaFalsa:
    def curva(self, indicador, sexo, referencia):
        if referencia == "oms_2006":
            idades = (0, 30.4375, 1826.25)  # nascimento, 1 mês e cerca de 60 meses
        elif indicador == "peso_idade":
            idades = (60, 120, 121)
        else:
            idades = (60, 120, 228, 229)
        return [
            {
                "idade": idade,
                "z_menos3": 8.0 + i,
                "z_menos2": 9.0 + i,
                "z_zero": 10.0 + i,
                "z_mais2": 11.0 + i,
                "z_mais3": 12.0 + i,
            }
            for i, idade in enumerate(idades)
        ]


class CanvasFalso:
    def __init__(self, largura=900, altura=660):
        self.largura = largura
        self.altura = altura
        self.chamadas = []

    def delete(self, *args):
        self.chamadas.append(("delete", args))

    def winfo_width(self):
        return self.largura

    def winfo_height(self):
        return self.altura

    def create_text(self, *args, **kwargs):
        self.chamadas.append(("text", args, kwargs))

    def create_line(self, *args, **kwargs):
        self.chamadas.append(("line", args, kwargs))

    def create_oval(self, *args, **kwargs):
        self.chamadas.append(("oval", args, kwargs))


class TestCurvasOmsCanvas(unittest.TestCase):
    def setUp(self):
        self.tabela = TabelaFalsa()

    def test_limites_oficiais_de_faixa_etaria_sao_preservados(self):
        peso = curvas.preparar_grafico(self.tabela, "H", "peso_idade")
        r2006, r2007 = peso["referencias"]
        self.assertEqual([x for x, _ in r2006["series"][0]["pontos"]], [0.0, 1 / 12])
        self.assertEqual([x for x, _ in r2007["series"][0]["pontos"]], [5.0, 10.0])

        estatura = curvas.preparar_grafico(self.tabela, "M", "estatura_idade")
        pontos_2007 = estatura["referencias"][1]["series"][0]["pontos"]
        self.assertEqual([x for x, _ in pontos_2007], [5.0, 10.0, 19.0])
        self.assertNotIn(229 / 12, [x for x, _ in pontos_2007])

    def test_indicador_desconhecido_e_rejeitado(self):
        with self.assertRaisesRegex(ValueError, "Indicador de curva OMS"):
            curvas.preparar_grafico(self.tabela, "H", "indicador_inexistente")

    def test_canvas_desenha_series_oficiais_e_marca_paciente(self):
        indicadores = ("imc_idade", "peso_idade", "estatura_idade")
        graficos = [
            curvas.preparar_grafico(self.tabela, "H", indicador)
            for indicador in indicadores
        ]
        canvas = CanvasFalso()
        curvas.desenhar(
            canvas,
            graficos,
            {"imc_idade": 16.2, "peso_idade": 52.0, "estatura_idade": 165.0},
            180,
        )
        tipos = [x[0] for x in canvas.chamadas]
        self.assertEqual(tipos[0], "delete")
        self.assertGreater(tipos.count("line"), 30)
        self.assertEqual(tipos.count("oval"), 2)  # peso/idade não marca paciente aos 15 anos
        titulos = [x[2].get("text") for x in canvas.chamadas if x[0] == "text"]
        for titulo in ("IMC/idade", "Peso/idade", "Estatura/idade"):
            self.assertIn(titulo, titulos)

    def test_peso_idade_nao_marca_paciente_apos_dez_anos(self):
        graficos = [
            curvas.preparar_grafico(self.tabela, "H", indicador)
            for indicador in ("imc_idade", "peso_idade", "estatura_idade")
        ]
        canvas = CanvasFalso()
        curvas.desenhar(
            canvas,
            graficos,
            {"imc_idade": 16.2, "peso_idade": 52.0, "estatura_idade": 165.0},
            150,
        )
        # IMC e estatura aceitam idade até 19 anos; peso/idade não cria ponto após 10.
        self.assertEqual(
            sum(1 for x in canvas.chamadas if x[0] == "oval"),
            2,
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
