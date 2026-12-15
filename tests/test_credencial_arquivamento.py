# -*- coding: utf-8 -*-
"""Testes do armazenamento protegido de credenciais de arquivamento."""
import unittest

from credencial_arquivamento import (
    CredencialArquivamento,
    ErroCredencialArquivamento,
    MAX_BLOB_BYTES,
)


class BackendMemoriaFake:
    def __init__(self):
        self.valores = {}

    def salvar(self, alvo, segredo):
        self.valores[alvo] = segredo

    def obter(self, alvo):
        return self.valores.get(alvo)

    def remover(self, alvo):
        self.valores.pop(alvo, None)


class TestCredencialArquivamento(unittest.TestCase):
    def setUp(self):
        self.backend = BackendMemoriaFake()
        self.cofre = CredencialArquivamento(self.backend, alvo="NutriLab/Teste")

    def test_salva_e_recupera_sem_alterar_token(self):
        token = "token-institucional-de-teste"
        self.cofre.salvar(token)
        self.assertEqual(self.cofre.obter(), token)

    def test_remove_credencial(self):
        self.cofre.salvar("segredo")
        self.cofre.remover()
        self.assertIsNone(self.cofre.obter())

    def test_nao_salva_token_vazio(self):
        for token in ("", "  ", None):
            with self.subTest(token=token):
                with self.assertRaises(ErroCredencialArquivamento):
                    self.cofre.salvar(token)

    def test_rejeita_token_acima_do_limite(self):
        with self.assertRaises(ErroCredencialArquivamento):
            self.cofre.salvar("x" * (MAX_BLOB_BYTES + 1))

    def test_token_nao_e_exposto_no_repr_da_fachada(self):
        segredo = "segredo-nao-exibir"
        self.cofre.salvar(segredo)
        self.assertNotIn(segredo, repr(self.cofre))

    def test_backend_vazio_retorna_none(self):
        self.assertIsNone(self.cofre.obter())


if __name__ == "__main__":
    unittest.main()
