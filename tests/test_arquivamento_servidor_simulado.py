# -*- coding: utf-8 -*-
"""Testes de contrato do servidor simulado de arquivamento."""
import hashlib
import http.client
import json
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path

from arquivamento_servidor_simulado import criar_servidor_simulado


class TestServidorArquivoSimulado(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.token = "token-de-teste-com-mais-de-16"
        self.server = criar_servidor_simulado(self.tmp.name, self.token)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.host, self.port = self.server.server_address
        self.body = self._pacote()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.tmp.cleanup()

    def _pacote(self):
        import io
        files = {"fechamento.json": b'{"exemplo":"sintetico"}'}
        manifest = {
            "schema": "nutrilab.manifesto-fechamento", "schema_version": 1,
            "fechamento_id": "teste-fechamento-001", "data_competencia": "2026-12-14",
            "versao_fechamento": 3,
            "arquivos": {name: {"sha256": hashlib.sha256(data).hexdigest(),
                                "tamanho_bytes": len(data)} for name, data in files.items()}
        }
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as zf:
            for name, data in files.items():
                zf.writestr("pacote/" + name, data)
            zf.writestr("pacote/manifesto.json", json.dumps(manifest))
        return stream.getvalue()

    def _post(self, *, token=None, key="idempotencia-teste-0001", body=None, digest=None):
        data = self.body if body is None else body
        conn = http.client.HTTPConnection(self.host, self.port, timeout=3)
        headers = {
            "Content-Type": "application/zip",
            "Content-Length": str(len(data)),
            "Idempotency-Key": key,
            "X-Content-SHA256": digest or hashlib.sha256(data).hexdigest(),
        }
        if token is not None:
            headers["Authorization"] = "Bearer " + token
        conn.request("POST", "/v1/fechamentos", body=data, headers=headers)
        response = conn.getresponse()
        result = response.status, json.loads(response.read().decode("utf-8"))
        conn.close()
        return result

    def test_rejeita_sem_autenticacao(self):
        status, payload = self._post()
        self.assertEqual(status, 401)
        self.assertEqual(payload["erro"], "nao_autenticado")

    def test_recebe_e_devolve_recibo_com_hash(self):
        status, receipt = self._post(token=self.token)
        self.assertEqual(status, 201)
        self.assertEqual(receipt["sha256"], hashlib.sha256(self.body).hexdigest())
        self.assertEqual(receipt["estado"], "recebido_validado")
        self.assertEqual(receipt["versao_fechamento"], 3)
        self.assertEqual(len(list((Path(self.tmp.name) / "pacotes").glob("*.zip"))), 1)

    def test_reenvio_idempotente_retorna_mesmo_recibo(self):
        primeiro = self._post(token=self.token)
        segundo = self._post(token=self.token)
        self.assertEqual(primeiro[0], 201)
        self.assertEqual(segundo[0], 200)
        self.assertEqual(primeiro[1], segundo[1])

    def test_mesma_chave_com_pacote_diferente_retorna_conflito(self):
        self._post(token=self.token)
        outro = self.body + b"x"
        status, payload = self._post(token=self.token, body=outro)
        self.assertEqual(status, 409)
        self.assertEqual(payload["erro"], "chave_idempotencia_reutilizada")

    def test_hash_incorreto_e_rejeitado(self):
        status, payload = self._post(token=self.token, digest="0" * 64)
        self.assertEqual(status, 422)
        self.assertEqual(payload["erro"], "hash_nao_confere")


    def test_mesmo_pacote_com_chave_nova_nao_duplica_arquivo(self):
        primeiro = self._post(token=self.token, key="idempotencia-teste-0001")
        segundo = self._post(token=self.token, key="idempotencia-teste-0002")
        self.assertEqual(primeiro[0], 201)
        self.assertEqual(segundo[0], 200)
        self.assertEqual(primeiro[1]["id_arquivamento"], segundo[1]["id_arquivamento"])
        self.assertEqual(len(list((Path(self.tmp.name) / "pacotes").glob("*.zip"))), 1)


if __name__ == "__main__":
    unittest.main()
