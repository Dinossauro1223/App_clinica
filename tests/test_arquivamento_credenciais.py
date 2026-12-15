# -*- coding: utf-8 -*-
"""Testes do vínculo de tokens ao Gerenciador de Credenciais."""
import unittest
from unittest import mock

import arquivamento_credenciais as credenciais


class CofreFalso:
    def __init__(self):
        self.itens = {}

    def gravar(self, alvo, segredo):
        self.itens[alvo] = segredo

    def ler(self, alvo):
        return self.itens.get(alvo)

    def apagar(self, alvo):
        return self.itens.pop(alvo, None) is not None


class TestCredenciaisArquivamento(unittest.TestCase):
    def setUp(self):
        self.api = CofreFalso()
        self.endpoint = "https://arquivo.hospital.example/api"

    def test_salva_e_recupera_sem_expor_token_no_identificador(self):
        token = "segredo-institucional-sintetico"
        credenciais.salvar_token(self.endpoint, token, api=self.api)
        self.assertEqual(credenciais.obter_token(self.endpoint, api=self.api), token)
        self.assertNotIn(token, " ".join(self.api.itens.keys()))

    def test_credenciais_ficam_isoladas_por_endpoint(self):
        credenciais.salvar_token(self.endpoint, "token-a", api=self.api)
        credenciais.salvar_token("https://outro.hospital.example/api", "token-b", api=self.api)
        self.assertEqual(credenciais.obter_token(self.endpoint, api=self.api), "token-a")
        self.assertEqual(
            credenciais.obter_token("https://outro.hospital.example/api", api=self.api),
            "token-b",
        )

    def test_remocao_nao_afeta_outro_endpoint(self):
        credenciais.salvar_token(self.endpoint, "token-a", api=self.api)
        credenciais.salvar_token("https://outro.hospital.example/api", "token-b", api=self.api)
        self.assertTrue(credenciais.remover_token(self.endpoint, api=self.api))
        self.assertIsNone(credenciais.obter_token(self.endpoint, api=self.api))
        self.assertEqual(
            credenciais.obter_token("https://outro.hospital.example/api", api=self.api),
            "token-b",
        )

    def test_recusa_token_vazio_e_endpoint_invalido(self):
        with self.assertRaises(credenciais.ErroCredencial):
            credenciais.salvar_token(self.endpoint, " ", api=self.api)
        with self.assertRaises(credenciais.ErroCredencial):
            credenciais.obter_token("", api=self.api)

    def test_cofre_real_recusa_sistemas_nao_windows(self):
        with mock.patch.object(credenciais.sys, "platform", "linux"):
            with self.assertRaises(credenciais.ErroCredencial):
                credenciais._WindowsCredentialApi()


if __name__ == "__main__":
    unittest.main()
