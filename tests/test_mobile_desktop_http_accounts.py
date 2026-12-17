# -*- coding: utf-8 -*-
"""Testes HTTP da gestão de contas compartilhadas, sem SQLite remoto no cliente."""
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError

from mobile import servidor as servidor_mobile
from mobile.api_client import ClienteAPI
from mobile import desktop_http_accounts as contas_http


class TestContasCompartilhadasHTTP(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="nutrilab-contas-http-")
        self.addCleanup(self.tmp.cleanup)
        self.mobile_db = str(Path(self.tmp.name) / "mobile.db")
        self.senha_admin = servidor_mobile.preparar_banco(self.mobile_db)
        self.server = servidor_mobile.criar_servidor(self.mobile_db, 0, "127.0.0.1")
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._parar_servidor)

        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]
        self.api = ClienteAPI(self.url, timeout=5, cliente="desktop", versao_cliente="1.0.0")
        self.api.login("admin", self.senha_admin)

    def _parar_servidor(self):
        self.api.encerrar_sessao()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def test_lista_filtra_perfis_compartilhados_sem_expor_administrador(self):
        for indice, perfil in enumerate(sorted(contas_http.PERFIS_COMPARTILHADOS), 1):
            contas_http.criar_conta_compartilhada(
                self.api, "conta_%d" % indice, "Equipe %d" % indice,
                perfil, "senha-sintetica",
            )

        contas = contas_http.listar_contas_compartilhadas(self.api)

        self.assertEqual(len(contas), 3)
        self.assertEqual({item["perfil"] for item in contas}, contas_http.PERFIS_COMPARTILHADOS)
        self.assertTrue(all(item["id"] > 0 for item in contas))
        self.assertNotIn("admin", {item["login"] for item in contas})

    def test_criar_desativar_e_reativar_copa_cozinha_e_almoxarifado(self):
        criadas = {}
        for indice, perfil in enumerate(sorted(contas_http.PERFIS_COMPARTILHADOS), 1):
            login = "operador_%d" % indice
            contas_http.criar_conta_compartilhada(
                self.api, login, "Operador %d" % indice, perfil, "senha-inicial"
            )
            conta = next(item for item in contas_http.listar_contas_compartilhadas(self.api)
                         if item["login"] == login)
            criadas[perfil] = conta

        for perfil, conta in criadas.items():
            contas_http.alterar_estado_conta_compartilhada(self.api, conta["id"], False)
            desativada = next(item for item in contas_http.listar_contas_compartilhadas(self.api)
                              if item["id"] == conta["id"])
            self.assertFalse(desativada["ativo"], perfil)

            contas_http.alterar_estado_conta_compartilhada(self.api, conta["id"], True)
            reativada = next(item for item in contas_http.listar_contas_compartilhadas(self.api)
                             if item["id"] == conta["id"])
            self.assertTrue(reativada["ativo"], perfil)

    def test_redefinir_senha_tem_efeito_no_login_do_servidor(self):
        contas_http.criar_conta_compartilhada(
            self.api, "copa_senha", "Copa Senha", "copa", "senha-antiga"
        )
        conta = next(item for item in contas_http.listar_contas_compartilhadas(self.api)
                     if item["login"] == "copa_senha")

        contas_http.redefinir_senha_conta_compartilhada(
            self.api, conta["id"], "senha-nova"
        )

        novo_cliente = ClienteAPI(self.url, timeout=5, cliente="mobile-web")
        resposta = novo_cliente.login("copa_senha", "senha-nova")
        self.assertTrue(resposta.get("token"))
        novo_cliente.encerrar_sessao()

        cliente_antigo = ClienteAPI(self.url, timeout=5, cliente="mobile-web")
        with self.assertRaises(Exception):
            cliente_antigo.login("copa_senha", "senha-antiga")

    def test_operacoes_exigem_autenticacao_administrativa(self):
        contas_http.criar_conta_compartilhada(
            self.api, "copa_permissao", "Copa Permissão", "copa", "senha-copa"
        )
        conta = next(item for item in contas_http.listar_contas_compartilhadas(self.api)
                     if item["login"] == "copa_permissao")

        copa = ClienteAPI(self.url, timeout=5, cliente="mobile-web")
        copa.login("copa_permissao", "senha-copa")
        with self.assertRaises(Exception):
            contas_http.listar_contas_compartilhadas(copa)
        with self.assertRaises(Exception):
            contas_http.alterar_estado_conta_compartilhada(copa, conta["id"], False)
        copa.encerrar_sessao()

    def test_validacao_local_bloqueia_perfil_ou_senha_invalidos(self):
        for perfil in ("admin", "nutricionista", "funcionario"):
            with self.subTest(perfil=perfil), self.assertRaises(ValueError):
                contas_http.criar_conta_compartilhada(
                    self.api, "login", "Nome", perfil, "senha-valida"
                )
        with self.assertRaises(ValueError):
            contas_http.criar_conta_compartilhada(
                self.api, "login", "Nome", "copa", "123"
            )
        with self.assertRaises(ValueError):
            contas_http.alterar_estado_conta_compartilhada(self.api, 1, 1)
        with self.assertRaises(ValueError):
            contas_http.redefinir_senha_conta_compartilhada(self.api, 0, "senha-valida")


if __name__ == "__main__":
    unittest.main(verbosity=2)
