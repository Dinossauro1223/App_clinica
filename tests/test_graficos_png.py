# -*- coding: utf-8 -*-
"""Regressão do renderer PNG leve: mesma cena nativa, sem Matplotlib."""
import io
import sys
import unittest
from unittest import mock

from PIL import Image

import graficos_png


class TestGraficosPng(unittest.TestCase):
    def especificacoes(self):
        comum = {"titulo": "Teste gráfico", "periodo": "dezembro de 2026"}
        return [
            {**comum, "tipo": "vazio", "mensagem": "Sem registros para exibir."},
            {
                **comum, "tipo": "barras_v",
                "x": [1, 2, 3, 4], "y": [0, 3, 7, 2],
                "dicas": ["Dia 1", "Dia 2", "Dia 3", "Dia 4"],
                "cor": "#4caf50", "rotulo_x": "Dia", "rotulo_y": "Pacientes",
            },
            {
                **comum, "tipo": "linhas",
                "x": [1, 2, 3, 4],
                "series": [
                    {"nome": "Total", "cor": "#78909c", "tracejado": True, "valores": [2, 4, 5, 7]},
                    {"nome": "Enteral", "cor": "#1565c0", "tracejado": False, "valores": [0, 1, 1, 2]},
                ],
                "rotulo_x": "Dia", "rotulo_y": "Pacientes",
            },
            {
                **comum, "tipo": "barras_h",
                "itens": [
                    {"nome": "Via oral", "valor": 8},
                    {"nome": "Dieta enteral", "valor": 3, "cor": "#1565c0"},
                ],
                "total": 10, "cor": "#4caf50", "rotulo_x": "Atendimentos",
            },
            {
                **comum, "tipo": "roscas",
                "blocos": [
                    {"nome": "Via da dieta", "itens": [
                        {"rotulo": "Oral", "valor": 7, "cor": "#4caf50"},
                        {"rotulo": "Enteral", "valor": 3, "cor": "#1565c0"},
                    ]},
                    {"nome": "Acompanhante", "itens": [
                        {"rotulo": "Sim", "valor": 6, "cor": "#4caf50"},
                        {"rotulo": "Não", "valor": 4, "cor": "#78909c"},
                    ]},
                ],
            },
        ]

    def test_todos_os_tipos_png_sem_matplotlib(self):
        with mock.patch.dict(sys.modules, {"matplotlib": None}):
            for spec in self.especificacoes():
                with self.subTest(tipo=spec["tipo"]):
                    conteudo = graficos_png.renderizar_png(spec)
                    self.assertTrue(conteudo.startswith(b"\x89PNG\r\n\x1a\n"))
                    with Image.open(io.BytesIO(conteudo)) as imagem:
                        self.assertEqual(imagem.format, "PNG")
                        self.assertGreater(imagem.width, 0)
                        self.assertGreater(imagem.height, 0)
            self.assertIsNone(sys.modules.get("matplotlib"))

    def test_largura_pode_ser_reduzida_para_exportacao(self):
        spec = self.especificacoes()[1]
        conteudo = graficos_png.renderizar_png(spec, largura=640)
        with Image.open(io.BytesIO(conteudo)) as imagem:
            self.assertEqual(imagem.width, 640)


if __name__ == "__main__":
    unittest.main(verbosity=2)
