# -*- coding: utf-8 -*-
"""Testes da sessão HTTP administrativa do desktop com servidor sintético."""
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path

import mapa_db
from mobile import servidor as sv
from mobile.api_client import ClienteAPI, ErroAPI
from mobile.desktop_api_session import ErroSessaoDesktop, SessaoDesktopAPI


class TestSessaoDesktopAPI(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="nutrilab-desktop-api-session-")
        self.addCleanup(self.tmp.cleanup)
        raiz = Path(self.tmp.name)
        self.clinica_db = str(raiz / "clinica.db")
        self.mobile_db = str(raiz / "mobile.db")

        mapa_db.inicializar(self.clinica_db)
        self.senha_admin = sv.preparar_banco(self.mobile_db)
        self.server = sv.criar_servidor(self.mobile_db, 0, "127.0.0.1")
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._parar_servidor)
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]

        self.sessao = SessaoDesktopAPI(self.clinica_db)

    def _parar_servidor(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def _criar_conta_copa(self):
        admin = ClienteAPI(self.url, timeout=5, cliente="desktop")
        admin.login("admin", self.senha_admin)
        setor = admin.post(
            "admin/setores",
            {"nome": "Setor Sessão HTTP", "prefixo": "SH", "inicio": 1, "fim": 1},
        )
        admin.post(
            "admin/usuarios",
            {
                "login": "copa_sessao",
                "nome": "Copa de teste",
                "perfil": "copa",
                "id_setor": setor["id"],
                "senha": "senha-copa-sintetica",
            },
        )
        admin.encerrar_sessao()

    def test_conectar_admin_guarda_somente_url_e_token_fica_em_memoria(self):
        usuario = self.sessao.conectar(
            self.url, "admin", self.senha_admin
        )

        self.assertEqual(usuario["perfil"], "admin")
        self.assertTrue(self.sessao.conectada)
        self.assertEqual(self.sessao.usuario["id"], usuario["id"])
        self.assertTrue(self.sessao.cliente.autenticado)
        self.assertEqual(mapa_db.obter_config(
            self.clinica_db, "desktop_api_url"
        ), self.url)

        with closing(mapa_db.conectar(self.clinica_db)) as conexao:
            configuracoes = conexao.execute(
                "SELECT chave,valor FROM Mapa_Config WHERE chave='desktop_api_url'"
            ).fetchall()
        self.assertEqual(len(configuracoes), 1)
        valor = configuracoes[0]["valor"]
        self.assertNotIn(self.senha_admin, valor)
        self.assertNotIn("admin", valor)
        self.assertNotIn("token", valor.casefold())

    def test_perfil_copa_e_recusado_e_token_temporario_e_descartado(self):
        self._criar_conta_copa()

        with self.assertRaises(ErroSessaoDesktop):
            self.sessao.conectar(
                self.url, "copa_sessao", "senha-copa-sintetica"
            )

        self.assertFalse(self.sessao.conectada)
        self.assertIsNone(self.sessao.usuario)
        self.assertIsNone(
            mapa_db.obter_config(self.clinica_db, "desktop_api_url")
        )

    def test_login_invalido_nao_grava_url_nem_cria_sessao(self):
        with self.assertRaises(ErroAPI):
            self.sessao.conectar(self.url, "admin", "senha-incorreta")

        self.assertFalse(self.sessao.conectada)
        self.assertIsNone(
            mapa_db.obter_config(self.clinica_db, "desktop_api_url")
        )

    def test_falha_ao_trocar_sessao_preserva_sessao_admin_anterior(self):
        self.sessao.conectar(self.url, "admin", self.senha_admin)
        cliente_anterior = self.sessao.cliente

        with self.assertRaises(ErroAPI):
            self.sessao.conectar(self.url, "admin", "senha-incorreta")

        self.assertTrue(self.sessao.conectada)
        self.assertIs(self.sessao.cliente, cliente_anterior)
        self.assertTrue(cliente_anterior.autenticado)

    def test_desconectar_apaga_token_e_identidade_da_memoria(self):
        self.sessao.conectar(self.url, "admin", self.senha_admin)
        cliente = self.sessao.cliente
        self.assertTrue(cliente.autenticado)

        self.sessao.desconectar()

        self.assertFalse(self.sessao.conectada)
        self.assertIsNone(self.sessao.usuario)
        self.assertFalse(cliente.autenticado)
        self.assertEqual(self.sessao.url_configurada, self.url)

    def test_cliente_nao_e_disponibilizado_sem_sessao(self):
        with self.assertRaises(ErroSessaoDesktop):
            _ = self.sessao.cliente

    def tearDown(self):
        self.sessao.desconectar()


if __name__ == "__main__":
    unittest.main(verbosity=2)
