# -*- coding: utf-8 -*-
"""Testes de persistência da sequência manual de leitos (ordem por setor)."""
import os
import tempfile
import unittest

import mapa_db as mdb


class TestReordenacaoLeitos(unittest.TestCase):
    def setUp(self):
        fd, self.db = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        mdb.inicializar(self.db)
        self.setor = mdb.listar_setores(self.db)[0]
        self.setor_id = self.setor["id_setor"]
        self.ids_originais = [x["id_leito"] for x in mdb.listar_leitos(self.db, self.setor_id)]
        self.assertGreaterEqual(len(self.ids_originais), 3)

    def tearDown(self):
        try:
            os.remove(self.db)
        except FileNotFoundError:
            pass

    def test_reordena_leitos_e_persiste_na_listagem_do_mapa(self):
        nova_ordem = list(reversed(self.ids_originais))
        self.assertTrue(mdb.reordenar_leitos(self.db, self.setor_id, nova_ordem))
        observada = [x["id_leito"] for x in mdb.listar_leitos(self.db, self.setor_id)]
        self.assertEqual(observada, nova_ordem)

    def test_nao_permita_misturar_leitos_de_outro_setor(self):
        outro_setor = mdb.criar_setor(self.db, "Setor fora da ordem")
        leito_externo = mdb.criar_leito(self.db, outro_setor, "EXT-01")
        ordem_antes = [x["id_leito"] for x in mdb.listar_leitos(self.db, self.setor_id)]
        tentativa = ordem_antes[:-1] + [leito_externo]
        with self.assertRaises(ValueError):
            mdb.reordenar_leitos(self.db, self.setor_id, tentativa)
        self.assertEqual(
            [x["id_leito"] for x in mdb.listar_leitos(self.db, self.setor_id)],
            ordem_antes,
        )

    def test_rejeita_ids_duplicados_ou_leitos_omitidos(self):
        with self.assertRaises(ValueError):
            mdb.reordenar_leitos(self.db, self.setor_id, self.ids_originais[:-1])
        repetidos = list(self.ids_originais)
        repetidos[-1] = repetidos[0]
        with self.assertRaises(ValueError):
            mdb.reordenar_leitos(self.db, self.setor_id, repetidos)


if __name__ == "__main__":
    unittest.main()
