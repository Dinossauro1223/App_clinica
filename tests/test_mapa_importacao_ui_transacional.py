# -*- coding: utf-8 -*-
import unittest

from mapa_importacao_ui_transacional import _coletar_suplementos


class TestMapeamentosImportacaoXlsx(unittest.TestCase):
    def test_coleta_chaves_unicas_de_suplementos(self):
        previa = {
            "items": [
                {"record": {"suplementos": [
                    {"nome": "Fórmula A", "modulo": "Enteral", "id": 999},
                    {"nome": "Fórmula B", "modulo": "Oral"},
                ]}},
                {"record": {"suplementos": [
                    {"nome": "Fórmula A", "modulo": "Enteral", "id": 123, "id_suplemento": 456},
                ]}},
                {"record": None},
            ]
        }
        resultado = _coletar_suplementos(previa)
        self.assertEqual(set(resultado), {"fórmula a|enteral", "fórmula b|oral"})
        self.assertNotIn("id", resultado["fórmula a|enteral"])\n        self.assertNotIn("id_suplemento", resultado["fórmula a|enteral"])

    def test_ignora_suplemento_com_estrutura_invalida(self):
        previa = {"items": [{"record": {"suplementos": [None, "inválido"]}}]}
        self.assertEqual(_coletar_suplementos(previa), {})

    def test_aceita_previa_sem_suplementos(self):
        self.assertEqual(_coletar_suplementos({"items": [{"record": {}}]}), {})


if __name__ == "__main__":
    unittest.main()
