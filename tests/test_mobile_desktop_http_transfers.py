# -*- coding: utf-8 -*-
"""Integração HTTP para histórico de transferências Almoxarifado → Cozinha."""
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path

import integracao_mobile as im
from mobile import servidor as sv
from mobile.api_client import ClienteAPI
from mobile.desktop_http_transfers import importar_movimentos_cozinha_http


class TestDesktopHttpTransfers(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="nutrilab-http-transfers-")
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.server_db = str(root / "mobile.db")
        self.desktop_db = str(root / "clinica.db")
        self.senha_admin = sv.preparar_banco(self.server_db)

        self.server = sv.criar_servidor(self.server_db, 0, "127.0.0.1")
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._parar_servidor)
        self.base = "http://127.0.0.1:%d" % self.server.server_address[1]

        self.api = ClienteAPI(self.base, timeout=5, cliente="desktop", versao_cliente="1.0.0")
        self.api.login("admin", self.senha_admin)
        self.data = sv.hoje()
        self.id_item = self._seed_movements()

    def _parar_servidor(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def _seed_movements(self):
        admin = self.api.get("eu")["usuario"]["id"]
        with sv.LOCK:
            conn = sv.conectar(self.server_db)
            try:
                cur = conn.execute(
                    """INSERT INTO itens
                       (nome,unidade,preco_unitario,embalagem_qtd,embalagem_un,
                        tbca_id,categoria,validade)
                       VALUES(?,?,?,?,?,?,?,?)""",
                    ("Insumo HTTP sintético", "kg", 12.5, 1000, "g", None,
                     "Gêneros alimentícios", None),
                )
                item_id = int(cur.lastrowid)
                rows = [
                    (self.data, "08:10:00", "almox", "cozinha", item_id,
                     4.0, admin, 0, 10.0, 40.0, "Snapshot histórico"),
                    (self.data, "09:20:00", "almox", "cozinha", item_id,
                     2.0, admin, 1, 11.0, 22.0, "Divergência conferida"),
                    (self.data, "10:30:00", "cozinha", "almox", item_id,
                     -1.0, admin, 0, None, None, "Devolução sem snapshot"),
                ]
                conn.executemany(
                    """INSERT INTO movimentos
                       (data,hora,origem,destino,id_item,qtd,por_usuario,divergente,
                        preco_unitario_snapshot,custo_snapshot,observacao)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                    rows,
                )
                conn.commit()
            finally:
                conn.close()
        return item_id

    def test_endpoint_tem_paginacao_estavel_e_preserva_snapshots(self):
        primeira = self.api.get(
            "admin/movimentos/transferencias",
            parametros={
                "inicio": self.data, "fim": self.data, "limite": 2, "offset": 0
            },
        )
        segunda = self.api.get(
            "admin/movimentos/transferencias",
            parametros={
                "inicio": self.data, "fim": self.data, "limite": 2, "offset": 2
            },
        )
        self.assertEqual(primeira["total"], 3)
        self.assertTrue(primeira["mais"])
        self.assertEqual(len(primeira["movimentos"]), 2)
        self.assertFalse(segunda["mais"])
        self.assertEqual(len(segunda["movimentos"]), 1)
        primeiro = primeira["movimentos"][0]
        self.assertEqual(primeiro["origem"], "almox")
        self.assertEqual(primeiro["destino"], "cozinha")
        self.assertEqual(primeiro["por_usuario"], self.api.get("eu")["usuario"]["id"])
        self.assertEqual(primeiro["preco_unitario_snapshot"], 10.0)
        self.assertEqual(primeiro["custo_snapshot"], 40.0)
        self.assertEqual(primeiro["observacao"], "Snapshot histórico")

    def test_importa_paginas_idempotente_preservando_id_usuario_e_preco(self):
        primeira = importar_movimentos_cozinha_http(
            self.desktop_db, self.api, self.data, self.data, limite=2
        )
        segunda = importar_movimentos_cozinha_http(
            self.desktop_db, self.api, self.data, self.data, limite=2
        )
        self.assertEqual(primeira["importados"], 3)
        self.assertEqual(primeira["consultados_no_servidor"], 3)
        self.assertEqual(primeira["retiradas_cozinha"], 2)
        self.assertEqual(segunda["importados"], 3)
        self.assertEqual(segunda["retiradas_cozinha"], 2)

        with closing(im.mdb.conectar(self.desktop_db)) as conn:
            rows = [dict(r) for r in conn.execute(
                """SELECT data,id_mobile,origem,destino,qtd,por_usuario,
                          valor_unitario_snapshot,custo_snapshot,observacao
                   FROM Mobile_Movimentos ORDER BY id_mobile"""
            )]
        self.assertEqual(len(rows), 3)
        self.assertEqual([r["id_mobile"] for r in rows], [1, 2, 3])
        self.assertEqual(rows[0]["valor_unitario_snapshot"], 10.0)
        self.assertEqual(rows[0]["custo_snapshot"], 40.0)
        self.assertEqual(rows[1]["por_usuario"], self.api.get("eu")["usuario"]["id"])
        self.assertIsNone(rows[2]["valor_unitario_snapshot"])
        self.assertIsNone(rows[2]["custo_snapshot"])
        self.assertEqual(rows[2]["observacao"], "Devolução sem snapshot")

    def test_endpoint_exige_administrador(self):
        setor = self.api.post(
            "admin/setores",
            {"nome": "Setor Transferências", "codigos": ["TR01"]},
        )
        self.api.post(
            "admin/usuarios",
            {
                "login": "copa_transferencias",
                "nome": "Copa transferências",
                "perfil": "copa",
                "id_setor": setor["id"],
                "senha": "senha-transferencias",
            },
        )
        copa = ClienteAPI(self.base, timeout=5, cliente="desktop", versao_cliente="1.0.0")
        copa.login("copa_transferencias", "senha-transferencias")
        with self.assertRaises(Exception):
            copa.get(
                "admin/movimentos/transferencias",
                parametros={"inicio": self.data, "fim": self.data},
            )

    def test_rejeita_paginacao_invalida(self):
        with self.assertRaises(Exception):
            self.api.get(
                "admin/movimentos/transferencias",
                parametros={
                    "inicio": self.data, "fim": self.data, "limite": 1001, "offset": 0
                },
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
