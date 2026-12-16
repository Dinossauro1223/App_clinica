# -*- coding: utf-8 -*-
"""Testes do cliente HTTP operacional sem rede externa."""
import io
import json
import unittest
from email.message import Message
from urllib.error import HTTPError, URLError

from mobile.api_client import (
    ClienteAPI,
    ErroAPI,
    ErroRespostaAPI,
    ErroTransporte,
)


class RespostaFake:
    def __init__(self, dados, status=200, headers=None):
        self.status = status
        self.headers = Message()
        for chave, valor in (headers or {}).items():
            self.headers[chave] = valor
        self._dados = json.dumps(dados).encode("utf-8") if not isinstance(dados, bytes) else dados

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self):
        return self._dados


class TestClienteHTTPAPI(unittest.TestCase):
    def cliente_com_respostas(self, respostas, capturadas=None):
        fila = list(respostas)

        def opener(pedido, timeout):
            if capturadas is not None:
                capturadas.append((pedido, timeout))
            item = fila.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

        return ClienteAPI(
            "http://127.0.0.1:8765",
            timeout=3,
            cliente="desktop",
            versao_cliente="1.4.0",
            opener=opener,
        )

    def test_capacidades_usa_rota_v1_e_identifica_cliente(self):
        capturadas = []
        cliente = self.cliente_com_respostas(
            [RespostaFake({"api": {"supported_versions": ["legacy", "v1"]}},
                          headers={"X-Nutrilab-Api-Version": "v1"})],
            capturadas,
        )

        dados = cliente.capacidades()

        pedido, timeout = capturadas[0]
        self.assertEqual(dados["api"]["supported_versions"], ["legacy", "v1"])
        self.assertEqual(pedido.full_url, "http://127.0.0.1:8765/api/v1/capabilities")
        self.assertEqual(pedido.get_method(), "GET")
        self.assertEqual(pedido.get_header("X-nutrilab-client"), "desktop")
        self.assertEqual(pedido.get_header("X-nutrilab-client-version"), "1.4.0")
        self.assertEqual(pedido.get_header("Accept"), "application/json")
        self.assertEqual(timeout, 3)
        self.assertEqual(cliente.versao_api, "v1")
        self.assertFalse(cliente.autenticado)

    def test_login_guarda_token_em_memoria_e_envia_bearer_em_eu(self):
        capturadas = []
        cliente = self.cliente_com_respostas(
            [
                RespostaFake({"token": "token-temporario", "usuario": {"perfil": "admin"}}),
                RespostaFake({"usuario": {"id": 1, "perfil": "admin"}}),
            ],
            capturadas,
        )

        sessao = cliente.login("admin", "senha-sintetica")
        usuario = cliente.usuario_atual()

        self.assertEqual(sessao["token"], "token-temporario")
        self.assertEqual(usuario["usuario"]["perfil"], "admin")
        self.assertTrue(cliente.autenticado)
        self.assertEqual(capturadas[0][0].full_url, "http://127.0.0.1:8765/api/v1/login")
        self.assertIsNone(capturadas[0][0].get_header("Authorization"))
        self.assertEqual(
            capturadas[1][0].get_header("Authorization"), "Bearer token-temporario"
        )
        cliente.encerrar_sessao()
        self.assertFalse(cliente.autenticado)
        self.assertIsNone(cliente._token)

    def test_post_anexa_idempotencia_sem_repetir_automaticamente(self):
        capturadas = []
        cliente = self.cliente_com_respostas([RespostaFake({"ok": True})], capturadas)

        resposta = cliente.post("mapa", {"linhas": []}, operation_id="op-mapa-001")

        pedido = capturadas[0][0]
        self.assertEqual(resposta, {"ok": True})
        self.assertEqual(pedido.get_method(), "POST")
        self.assertEqual(pedido.get_header("X-nutrilab-operation-id"), "op-mapa-001")
        self.assertEqual(json.loads(pedido.data.decode("utf-8")), {"linhas": []})
        self.assertEqual(len(capturadas), 1)

    def test_http_error_preserva_status_e_mensagem_sem_expor_corpo_enviado(self):
        url = "http://127.0.0.1:8765/api/v1/admin/usuarios"
        erro_http = HTTPError(
            url,
            403,
            "Forbidden",
            Message(),
            io.BytesIO(b'{"erro":"Acesso permitido somente a administrador."}'),
        )
        cliente = self.cliente_com_respostas([erro_http])

        with self.assertRaises(ErroAPI) as contexto:
            cliente.get("admin/usuarios")

        self.assertEqual(contexto.exception.status, 403)
        self.assertIn("administrador", contexto.exception.mensagem)
        self.assertNotIn("senha", str(contexto.exception).casefold())

    def test_falha_de_rede_e_convertida_em_erro_de_transporte(self):
        cliente = self.cliente_com_respostas([URLError("conexão recusada")])
        with self.assertRaises(ErroTransporte):
            cliente.capacidades()

    def test_resposta_nao_json_e_rejeitada(self):
        cliente = self.cliente_com_respostas([RespostaFake(b"<html>erro</html>")])
        with self.assertRaises(ErroRespostaAPI):
            cliente.capacidades()

    def test_nao_permite_origem_ou_rota_arbitraria(self):
        for origem in (
            "ftp://servidor:8765",
            "http://usuario:senha@servidor:8765",
            "http://servidor:8765/outro/caminho",
            "http://servidor:8765?token=abc",
        ):
            with self.subTest(origem=origem):
                with self.assertRaises(ValueError):
                    ClienteAPI(origem)

        cliente = self.cliente_com_respostas([])
        for rota in ("https://exemplo.test", "../login", "api/v2/login", "login?x=1"):
            with self.subTest(rota=rota):
                with self.assertRaises(ValueError):
                    cliente.get(rota)

    def test_validacao_de_operation_id_e_tamanho_do_post(self):
        cliente = self.cliente_com_respostas([])
        with self.assertRaises(ValueError):
            cliente.post("mapa", {}, operation_id="")
        with self.assertRaises(ValueError):
            cliente.post("mapa", {}, operation_id="x" * 129)
        with self.assertRaises(ValueError):
            cliente.post("mapa", {"texto": "x" * 900_001})
        with self.assertRaises(ValueError):
            cliente.requisitar("GET", "eu", operation_id="id")

    def test_sessao_nao_autenticada_nao_consulta_usuario(self):
        cliente = self.cliente_com_respostas([])
        with self.assertRaises(ErroAPI) as contexto:
            cliente.usuario_atual()
        self.assertEqual(contexto.exception.status, 401)


if __name__ == "__main__":
    unittest.main(verbosity=2)
