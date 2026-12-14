# -*- coding: utf-8 -*-
"""Testes da listagem de fechamentos exibida pela interface."""
import json
import os
import sqlite3
import tempfile
import unittest
import hashlib

import fechamento_diario
import fechamento_historico


class TestListarFechamentos(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.raiz = os.path.join(self.tmp.name, "historico")
        self.db = os.path.join(self.tmp.name, "nutrilab.db")
        conn = sqlite3.connect(self.db)
        conn.execute("CREATE TABLE Mapa_Registros (id_registro INTEGER, data TEXT, nome_paciente TEXT)")
        conn.execute("INSERT INTO Mapa_Registros VALUES (1, '2026-12-13', 'Paciente Sintético')")
        conn.commit()
        conn.close()
        self.snapshot = fechamento_diario.criar_snapshot_diario(
            self.db, "2026-12-13", gerado_em="2026-12-14T10:00:00-03:00"
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_lista_metadados_sem_expor_registros_clinicos(self):
        self.assertEqual(fechamento_historico.listar_fechamentos(self.raiz), [])
        fechamento_historico.registrar_fechamento(self.raiz, self.snapshot)
        itens = fechamento_historico.listar_fechamentos(self.raiz)
        self.assertEqual(len(itens), 1)
        self.assertEqual(itens[0]["data_competencia"], "2026-12-13")
        self.assertNotIn("Paciente Sintético", json.dumps(itens, ensure_ascii=False))

    def test_ordena_por_data_decrescente(self):
        fechamento_historico.registrar_fechamento(self.raiz, self.snapshot)
        outro = dict(self.snapshot)
        outro["fechamento_id"] = "d14a5c2d-7e11-4e7a-9b1d-11e8e5d72e7a"
        outro["data_competencia"] = "2026-12-14"
        doc = dict(outro)
        doc.pop("sha256_conteudo", None)
        outro["sha256_conteudo"] = hashlib.sha256(
            json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        fechamento_historico.registrar_fechamento(self.raiz, outro)
        itens = fechamento_historico.listar_fechamentos(self.raiz)
        self.assertEqual([i["data_competencia"] for i in itens], ["2026-12-14", "2026-12-13"])


if __name__ == "__main__":
    unittest.main()
