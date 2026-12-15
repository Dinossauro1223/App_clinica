# -*- coding: utf-8 -*-
"""Testes de integração do cliente com o simulador local de arquivamento."""
import hashlib
import json
import sqlite3
import contextlib
import datetime as dt
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
import arquivamento_cliente
import arquivamento_servidor_simulado
import fechamento_fila

class TestClienteArquivamento(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.token = "token-integracao-local-com-mais-de-16"
        self.server = arquivamento_servidor_simulado.criar_servidor_simulado(
            self.root / "servidor", self.token
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.host, self.port = self.server.server_address
        self.base_url = "http://127.0.0.1:%s" % self.port
        self.db = self.root / "fila.sqlite"
        self.spool = self.root / "spool"
        self.zip_path = self.root / "fechamento.zip"
        self._criar_pacote()
        self.item = fechamento_fila.enfileirar_pacote(self.db, self.spool, self.zip_path)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        with contextlib.closing(sqlite3.connect(self.db)) as db:
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        for sufixo in ("-wal", "-shm"):
            auxiliar = Path(str(self.db) + sufixo)
            if auxiliar.exists():
                auxiliar.unlink()
        self.tmp.cleanup()

    def _criar_pacote(self):
        arquivos = {"fechamento.json": b'{"dados":"sinteticos"}'}
        manifesto = {
            "schema": "nutrilab.manifesto-fechamento",
            "schema_version": 1,
            "fechamento_id": "d14a5c2d-7e11-4e7a-9b1d-11e8e5d72e7a",
            "data_competencia": "2026-12-14",
            "versao_fechamento": 1,
            "arquivos": {
                nome: {"sha256": hashlib.sha256(conteudo).hexdigest(),
                       "tamanho_bytes": len(conteudo)}
                for nome, conteudo in arquivos.items()
            },
        }
        with zipfile.ZipFile(self.zip_path, "w", zipfile.ZIP_DEFLATED) as pacote:
            for nome, conteudo in arquivos.items():
                pacote.writestr("pacote/" + nome, conteudo)
            pacote.writestr("pacote/manifesto.json", json.dumps(manifesto))

    def test_envio_real_ao_simulador_confirma_recibo(self):
        resultado = arquivamento_cliente.enviar_fechamento(
            self.db, self.item["id"], self.base_url, self.token
        )
        atual = fechamento_fila.listar_fila(self.db)[0]
        self.assertEqual(resultado["estado"], "confirmado")
        self.assertEqual(resultado["sha256"], self.item["sha256_pacote"])
        self.assertEqual(atual["estado"], "confirmado")
        self.assertEqual(atual["sha256_confirmado"], self.item["sha256_pacote"])
        self.assertTrue(atual["id_arquivamento_servidor"])

    def test_timeout_apos_recebimento_preserva_fila_e_reenvio_e_idempotente(self):
        chamadas = {"n": 0}
        def resposta_perdida(url, headers, caminho, timeout):
            chamadas["n"] += 1
            resposta = arquivamento_cliente._post_http(url, headers, caminho, timeout)
            if chamadas["n"] == 1:
                raise TimeoutError("resposta perdida após recebimento")
            return resposta
        with self.assertRaises(arquivamento_cliente.ErroClienteArquivamento):
            arquivamento_cliente.enviar_fechamento(
                self.db, self.item["id"], self.base_url, self.token, transport=resposta_perdida
            )
        pendente = fechamento_fila.listar_fila(self.db)[0]
        self.assertEqual(pendente["estado"], "falha_recuperavel")
        self.assertEqual(pendente["tentativas"], 1)
        with contextlib.closing(sqlite3.connect(self.db)) as db:
            db.execute("UPDATE fechamento_fila SET proxima_tentativa_em=?",
                       ((dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=1)).isoformat(),))
            db.commit()
        resultado = arquivamento_cliente.enviar_fechamento(
            self.db, self.item["id"], self.base_url, self.token
        )
        confirmado = fechamento_fila.listar_fila(self.db)[0]
        self.assertEqual(resultado["http_status"], 200)
        self.assertEqual(resultado["estado"], "confirmado")
        self.assertEqual(confirmado["tentativas"], 2)
        self.assertEqual(len(list((self.root / "servidor" / "pacotes").glob("*.zip"))), 1)

    def test_recibo_com_hash_divergente_nao_confirma(self):
        def resposta_invalida(url, headers, caminho, timeout):
            status, cabecalhos, corpo = arquivamento_cliente._post_http(
                url, headers, caminho, timeout
            )
            recibo = json.loads(corpo.decode("utf-8"))
            recibo["sha256"] = "0" * 64
            return status, cabecalhos, json.dumps(recibo).encode("utf-8")
        with self.assertRaises(arquivamento_cliente.ErroClienteArquivamento):
            arquivamento_cliente.enviar_fechamento(
                self.db, self.item["id"], self.base_url, self.token, transport=resposta_invalida
            )
        atual = fechamento_fila.listar_fila(self.db)[0]
        self.assertEqual(atual["estado"], "falha_permanente")
        self.assertIsNone(atual["id_arquivamento_servidor"])

    def test_recibo_com_versao_divergente_nao_confirma(self):
        def resposta_versao_invalida(url, headers, caminho, timeout):
            status, cabecalhos, corpo = arquivamento_cliente._post_http(
                url, headers, caminho, timeout
            )
            recibo = json.loads(corpo.decode("utf-8"))
            recibo["versao_fechamento"] = 2
            return status, cabecalhos, json.dumps(recibo).encode("utf-8")
        with self.assertRaises(arquivamento_cliente.ErroClienteArquivamento):
            arquivamento_cliente.enviar_fechamento(
                self.db, self.item["id"], self.base_url, self.token, transport=resposta_versao_invalida
            )
        atual = fechamento_fila.listar_fila(self.db)[0]
        self.assertEqual(atual["estado"], "falha_permanente")
        self.assertIsNone(atual["id_arquivamento_servidor"])

    def test_bloqueia_http_fora_de_localhost(self):
        with self.assertRaises(arquivamento_cliente.ErroClienteArquivamento):
            arquivamento_cliente.enviar_fechamento(
                self.db, self.item["id"], "http://arquivo.hospital.example/api", self.token
            )
        self.assertEqual(fechamento_fila.listar_fila(self.db)[0]["estado"], "pendente")

    def test_token_ausente_nao_altera_fila(self):
        with self.assertRaises(arquivamento_cliente.ErroClienteArquivamento):
            arquivamento_cliente.enviar_fechamento(
                self.db, self.item["id"], self.base_url, ""
            )
        self.assertEqual(fechamento_fila.listar_fila(self.db)[0]["estado"], "pendente")

if __name__ == "__main__":
    unittest.main()
