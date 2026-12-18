# -*- coding: utf-8 -*-
"""Integração HTTP para publicação do Menu do Dia e histórico de produção."""
import tempfile
import threading
import unittest
import uuid
from contextlib import closing
from pathlib import Path

import gestao_alimentar_db as ga
import integracao_mobile as im
from mobile import servidor as sv
from mobile.api_client import ClienteAPI
from mobile.desktop_http_menu import publicar_menu_dia_http, importar_registros_producao_http


class TestDesktopHttpMenuProducao(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="nutrilab-http-menu-producao-")
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.server_db = str(root / "mobile.db")
        self.desktop_db = str(root / "clinica.db")
        self.senha_admin = sv.preparar_banco(self.server_db)
        ga.inicializar(self.desktop_db)

        self.server = sv.criar_servidor(self.server_db, 0, "127.0.0.1")
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._parar_servidor)
        self.base = "http://127.0.0.1:%d" % self.server.server_address[1]
        self.api = ClienteAPI(
            self.base, timeout=5, cliente="desktop", versao_cliente="1.0.0"
        )
        self.api.login("admin", self.senha_admin)
        self.data = sv.hoje()
        self.preparacoes = self._seed_preparacoes()

    def _parar_servidor(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def _seed_preparacoes(self):
        agora = ga._agora()
        ids = []
        with closing(ga.conectar(self.desktop_db)) as conn:
            for nome, porcoes in (("Preparação HTTP A", 20), ("Preparação HTTP B", 12)):
                cursor = conn.execute(
                    """INSERT INTO GA_Preparacoes_Dia(
                       data,refeicao,nome,categoria,porcoes_previstas,id_ficha,
                       ativa,criado_em,atualizado_em
                       ) VALUES(?,?,?,?,?,NULL,1,?,?)""",
                    (
                        self.data, "almoco", nome, "Prato principal",
                        porcoes, agora, agora,
                    ),
                )
                ids.append(int(cursor.lastrowid))
            conn.commit()
        return ids

    def test_publicacao_http_cria_versoes_e_repeticao_nao_duplica(self):
        primeira = publicar_menu_dia_http(
            self.desktop_db, self.api, self.data, "almoco"
        )
        segunda = publicar_menu_dia_http(
            self.desktop_db, self.api, self.data, "almoco"
        )
        self.assertEqual(primeira["total"], 1)
        self.assertTrue(primeira["publicacoes"][0]["alterado"])
        self.assertEqual(primeira["publicacoes"][0]["versao"], 1)
        self.assertFalse(segunda["publicacoes"][0]["alterado"])
        self.assertEqual(segunda["publicacoes"][0]["versao"], 1)

        menu = self.api.get("menu-dia", parametros={"data": self.data})
        self.assertTrue(menu["publicado"])
        almoco = next(x for x in menu["refeicoes"] if x["refeicao"] == "almoco")
        self.assertEqual(almoco["snapshot"]["versao"], 1)
        self.assertEqual(
            [x["id_preparacao_dia"] for x in almoco["snapshot"]["preparacoes"]],
            self.preparacoes,
        )

    def test_historico_paginado_importa_producao_e_cubas_idempotentemente(self):
        publicar_menu_dia_http(
            self.desktop_db, self.api, self.data, "almoco"
        )
        for indice, preparacao_id in enumerate(self.preparacoes, 1):
            self.api.post(
                "menu-dia/producao",
                {
                    "data": self.data,
                    "refeicao": "almoco",
                    "id_preparacao_dia": preparacao_id,
                    "porcoes_produzidas": 10 * indice,
                    "porcoes_faltantes": indice,
                    "peso_por_porcao_g": 180,
                    "observacao": "Registro de produção %d" % indice,
                    "cubas": [
                        {
                            "identificacao": "Cuba %d" % indice,
                            "peso_sobra_kg": 0.2 * indice,
                            "peso_desperdicio_kg": 0.1 * indice,
                            "observacao": "Conferida",
                        }
                    ],
                },
                operation_id=uuid.uuid4().hex,
            )

        primeira = self.api.get(
            "menu-dia/producao",
            parametros={
                "inicio": self.data, "fim": self.data, "limite": 1, "offset": 0
            },
        )
        segunda = self.api.get(
            "menu-dia/producao",
            parametros={
                "inicio": self.data, "fim": self.data, "limite": 1, "offset": 1
            },
        )
        self.assertEqual(primeira["total"], 2)
        self.assertTrue(primeira["mais"])
        self.assertEqual(len(primeira["registros"]), 1)
        self.assertFalse(segunda["mais"])
        self.assertEqual(len(segunda["registros"]), 1)
        self.assertEqual(len(primeira["registros"][0]["cubas"]), 1)
        self.assertEqual(
            primeira["registros"][0]["cubas"][0]["identificacao"], "Cuba 1"
        )

        importado = importar_registros_producao_http(
            self.desktop_db, self.api, self.data, self.data, limite=1
        )
        repetido = importar_registros_producao_http(
            self.desktop_db, self.api, self.data, self.data, limite=1
        )
        self.assertEqual(importado["importados"], 2)
        self.assertEqual(importado["consultados_no_servidor"], 2)
        self.assertEqual(repetido["importados"], 0)
        self.assertEqual(repetido["ignorados"], 2)
        with closing(ga.conectar(self.desktop_db)) as conn:
            registros = [dict(r) for r in conn.execute(
                """SELECT id_preparacao_dia,porcoes_produzidas,porcoes_faltantes,
                          peso_por_porcao_g,observacao
                   FROM GA_Producao_Preparacao ORDER BY id_preparacao_dia"""
            )]
            cubas = [dict(r) for r in conn.execute(
                """SELECT identificacao,peso_sobra_kg,peso_desperdicio_kg
                   FROM GA_Producao_Cubas ORDER BY identificacao"""
            )]
        self.assertEqual(len(registros), 2)
        self.assertEqual([x["id_preparacao_dia"] for x in registros], self.preparacoes)
        self.assertEqual(len(cubas), 2)
        self.assertEqual(cubas[0]["identificacao"], "Cuba 1")

    def test_publicacao_requer_administrador(self):
        setor = self.api.post(
            "admin/setores",
            {"nome": "Setor menu HTTP", "codigos": ["MN01"]},
        )
        self.api.post(
            "admin/usuarios",
            {
                "login": "copa_menu_http",
                "nome": "Copa menu HTTP",
                "perfil": "copa",
                "id_setor": setor["id"],
                "senha": "senha-menu-http",
            },
        )
        copa = ClienteAPI(
            self.base, timeout=5, cliente="desktop", versao_cliente="1.0.0"
        )
        copa.login("copa_menu_http", "senha-menu-http")
        with self.assertRaises(Exception):
            copa.post(
                "admin/menu-dia/publicar",
                {
                    "data": self.data,
                    "publicacoes": [{
                        "refeicao": "almoco",
                        "snapshot": {
                            "data": self.data, "refeicao": "almoco",
                            "preparacoes": [],
                        },
                    }],
                },
                operation_id=uuid.uuid4().hex,
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
