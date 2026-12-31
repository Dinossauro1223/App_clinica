# -*- coding: utf-8 -*-
"""Testes de normalização de datas para o padrão brasileiro."""
import unittest
from datetime import datetime

import almox_db
import ficha_dieta_clinica
import gestao_alimentar_db
import monitoramento_enteral
import refeicoes_db
import tema


class TestDatasFormatoBrasileiro(unittest.TestCase):
    def test_converte_data_entre_iso_e_brasileiro(self):
        self.assertEqual(tema.data_para_iso("31/12/2026"), "2026-12-31")
        self.assertEqual(tema.data_para_iso("2026-12-31"), "2026-12-31")
        self.assertEqual(tema.data_para_br("2026-12-31"), "31/12/2026")
        self.assertEqual(tema.data_para_br("31/12/2026"), "31/12/2026")

    def test_mascara_aceita_data_iso_colada(self):
        self.assertEqual(tema.CampoData.formatar("2026-12-31"), "31/12/2026")
        self.assertEqual(tema.CampoData.formatar("31122026"), "31/12/2026")

    def test_mascara_pode_ser_aplicada_a_entrada_existente(self):
        class EntradaFalsa:
            def __init__(self):
                self.valor = ""
                self.bindings = {}
                self.configuracao = {}

            def bind(self, evento, callback, add=None):
                self.bindings[evento] = callback

            def get(self):
                return self.valor

            def delete(self, inicio, fim):
                self.valor = ""

            def insert(self, indice, valor):
                self.valor = self.valor[:indice] + str(valor) + self.valor[indice:]

            def index(self, indice):
                return len(self.valor)

            def icursor(self, indice):
                self.cursor = indice

            def configure(self, **kwargs):
                self.configuracao.update(kwargs)

        entrada = EntradaFalsa()
        self.assertIs(tema.aplicar_mascara_data(entrada), entrada)
        entrada.valor = "2026-12-31"
        entrada.bindings["<KeyRelease>"]()
        self.assertEqual(entrada.get(), "31/12/2026")

    def test_data_e_hora_entre_iso_e_brasileiro(self):
        esperado = "31/12/2026 14:35"
        self.assertEqual(tema.data_hora_para_br("2026-12-31T14:35:00"), esperado)
        self.assertEqual(tema.data_hora_para_br("31/12/2026 14:35:20"), esperado)
        self.assertEqual(
            tema.data_hora_para_iso(esperado), "2026-12-31T14:35:00"
        )
        self.assertEqual(
            tema.CampoDataHora.formatar("2026-12-31 14:35:00"), esperado
        )
        self.assertEqual(
            tema.CampoDataHora.formatar("311220261435"), esperado
        )

    def test_camadas_de_persistencia_aceitam_dd_mm_aaaa(self):
        self.assertEqual(ficha_dieta_clinica._data_iso("31/12/2026"), "2026-12-31")
        self.assertEqual(gestao_alimentar_db._data_iso("31/12/2026"), "2026-12-31")
        self.assertEqual(almox_db._data("31/12/2026"), "2026-12-31")

    def test_camadas_de_persistencia_aceitam_data_hora_brasileira(self):
        esperado = datetime(2026, 12, 31, 14, 35)
        self.assertEqual(
            monitoramento_enteral._dt("31/12/2026 14:35", "início"), esperado
        )
        self.assertEqual(
            refeicoes_db._instante_iso("31/12/2026 14:35", "início"),
            "2026-12-31T14:35:00",
        )


if __name__ == "__main__":
    unittest.main()
