# -*- coding: utf-8 -*-
"""Testes do outbox HTTP do desktop com banco SQLite temporário."""
import math
import tempfile
import unittest
from pathlib import Path

from mobile import desktop_http_outbox as outbox


class TestDesktopHttpOutbox(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="nutrilab-http-outbox-")
        self.db = str(Path(self.tmp.name) / "clinica.db")

    def tearDown(self):
        self.tmp.cleanup()

    def test_repetir_mesma_operacao_pendente_reutiliza_identificador_e_payload(self):
        payload = {
            "setor": "Clínica A",
            "data": "2026-12-16",
            "linhas": [{"codigo": "A01", "nome": "Paciente Sintético"}],
        }

        primeiro = outbox.enfileirar(self.db, "desktop_map", "Clínica A|2026-12-16", payload)
        segundo = outbox.enfileirar(self.db, "desktop_map", "Clínica A|2026-12-16", payload)

        self.assertEqual(primeiro, segundo)
        operacao = outbox.obter(self.db, primeiro)
        self.assertEqual(operacao["status"], "pendente")
        self.assertEqual(operacao["payload"], payload)
        self.assertEqual(operacao["tentativas"], 0)
        self.assertEqual(outbox.resumo(self.db)["pendente"], 1)

    def test_payload_diferente_nao_substitui_operacao_pendente_anterior(self):
        chave = "Clínica A|2026-12-16"
        primeiro_payload = {"linhas": [{"codigo": "A01", "nome": "Paciente A"}]}
        segundo_payload = {"linhas": [{"codigo": "A01", "nome": "Paciente B"}]}

        primeiro = outbox.enfileirar(self.db, "desktop_map", chave, primeiro_payload)
        segundo = outbox.enfileirar(self.db, "desktop_map", chave, segundo_payload)

        self.assertNotEqual(primeiro, segundo)
        pendentes = outbox.listar_pendentes(self.db, "desktop_map", chave)
        self.assertEqual(len(pendentes), 2)
        self.assertEqual(pendentes[0]["operation_id"], primeiro)
        self.assertEqual(pendentes[0]["payload"], primeiro_payload)
        self.assertEqual(pendentes[1]["operation_id"], segundo)
        self.assertEqual(pendentes[1]["payload"], segundo_payload)

    def test_retentativa_incrementa_contador_sem_armazenar_texto_livre(self):
        operation_id = outbox.enfileirar(
            self.db, "catalogo_suplementos", "hospital",
            {"suplementos": [{"id_suplemento": 1, "nome": "Fórmula"}]},
        )

        self.assertTrue(outbox.registrar_tentativa(self.db, operation_id, "timeout_conexao"))
        self.assertTrue(outbox.registrar_tentativa(self.db, operation_id, "http_503"))
        operacao = outbox.obter(self.db, operation_id)

        self.assertEqual(operacao["tentativas"], 2)
        self.assertEqual(operacao["ultimo_erro"], "http_503")
        self.assertNotIn("senha", operacao)
        self.assertNotIn("token", operacao)

    def test_confirmar_apaga_payload_enfileirado_e_guarda_resumo_da_resposta(self):
        payload = {"linhas": [{"codigo": "A01", "nome": "Paciente Sintético"}]}
        operation_id = outbox.enfileirar(self.db, "desktop_map", "setor|data", payload)

        self.assertTrue(
            outbox.confirmar(
                self.db, operation_id,
                {"leitos_recebidos": 1, "aviso_criado": True},
            )
        )
        operacao = outbox.obter(self.db, operation_id)
        self.assertEqual(operacao["status"], "confirmada")
        self.assertIsNone(operacao["payload"])
        self.assertEqual(
            operacao["resposta"],
            {"leitos_recebidos": 1, "aviso_criado": True},
        )
        self.assertEqual(outbox.resumo(self.db)["confirmada"], 1)
        self.assertEqual(outbox.listar_pendentes(self.db), [])

    def test_rejeitar_remove_payload_e_marca_operacao_como_nao_recuperavel(self):
        operation_id = outbox.enfileirar(
            self.db, "catalogo_suplementos", "hospital",
            {"suplementos": [{"id_suplemento": 2, "nome": "Fórmula B"}]},
        )

        self.assertTrue(outbox.rejeitar(self.db, operation_id, "http_403"))
        operacao = outbox.obter(self.db, operation_id)
        self.assertEqual(operacao["status"], "rejeitada")
        self.assertIsNone(operacao["payload"])
        self.assertEqual(operacao["ultimo_erro"], "http_403")
        self.assertEqual(outbox.resumo(self.db)["rejeitada"], 1)

    def test_identificador_nao_pode_ser_reutilizado_com_outro_payload(self):
        primeiro = outbox.enfileirar(
            self.db, "desktop_map", "setor|data", {"nome": "A"},
            operation_id="operation-stable-001",
        )
        self.assertEqual(primeiro, "operation-stable-001")

        with self.assertRaises(ValueError):
            outbox.enfileirar(
                self.db, "desktop_map", "setor|data", {"nome": "B"},
                operation_id="operation-stable-001",
            )

    def test_rejeita_json_com_nan_e_limites_invalidos(self):
        with self.assertRaises(ValueError):
            outbox.enfileirar(self.db, "desktop_map", "k", {"valor": math.nan})
        with self.assertRaises(ValueError):
            outbox.enfileirar(self.db, "tipo inválido", "k", {})
        with self.assertRaises(ValueError):
            outbox.enfileirar(self.db, "desktop_map", "", {})
        with self.assertRaises(ValueError):
            outbox.listar_pendentes(self.db, limite=0)

    def test_confirmacao_repetida_nao_altera_operacao_ja_confirmada(self):
        operation_id = outbox.enfileirar(
            self.db, "desktop_map", "setor|data", {"linhas": []}
        )
        self.assertTrue(outbox.confirmar(self.db, operation_id, {"ok": True}))
        self.assertFalse(outbox.confirmar(self.db, operation_id, {"ok": False}))
        self.assertEqual(outbox.obter(self.db, operation_id)["resposta"], {"ok": True})


if __name__ == "__main__":
    unittest.main(verbosity=2)
