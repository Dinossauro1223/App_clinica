"""Testes de diagnóstico HTTP seguro do servidor mobile."""
import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest import mock

from mobile import servidor


class TestDiagnosticoHTTPMobile(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="nutrilab-http-log-")
        self.db = str(Path(self.tmp.name) / "mobile.db")
        servidor.preparar_banco(self.db)
        self.log = Path(self.tmp.name) / "servidor_mobile.log"
        self.log_anterior = servidor._HTTP_LOG_PATH
        servidor._HTTP_LOG_PATH = self.log
        self.http = servidor.criar_servidor(self.db, 0, "127.0.0.1")
        self.thread = threading.Thread(target=self.http.serve_forever, daemon=True)
        self.thread.start()
        self.url = "http://127.0.0.1:%s/api/login" % self.http.server_address[1]

    def tearDown(self):
        self.http.shutdown()
        self.http.server_close()
        self.thread.join(timeout=1)
        servidor._HTTP_LOG_PATH = self.log_anterior
        self.tmp.cleanup()

    def test_excecao_registra_traceback_request_id_e_status_sem_credenciais(self):
        senha = "SEGREDO_TESTE_NAO_REGISTRAR"
        login = "USUARIO_PRIVADO_NAO_REGISTRAR"
        corpo = json.dumps({"login": login, "senha": senha}).encode("utf-8")
        pedido = Request(self.url, data=corpo, headers={"Content-Type": "application/json"}, method="POST")

        with mock.patch.object(servidor, "rotear", side_effect=RuntimeError("falha simulada do banco")):
            with self.assertRaises(HTTPError) as capturado:
                urlopen(pedido, timeout=2)

        resposta = capturado.exception
        self.assertEqual(resposta.code, 500)
        self.assertEqual(json.loads(resposta.read().decode("utf-8")), {"erro": "Erro interno do servidor."})
        request_id = resposta.headers.get("X-Request-ID")
        self.assertTrue(request_id)

        registro = self.log.read_text(encoding="utf-8")
        self.assertIn("request_id=" + request_id, registro)
        self.assertIn("metodo=POST", registro)
        self.assertIn("rota=/api/login", registro)
        self.assertIn("status=500", registro)
        self.assertIn("Traceback (most recent call last)", registro)
        self.assertIn("RuntimeError: falha simulada do banco", registro)
        self.assertNotIn(senha, registro)
        self.assertNotIn(login, registro)
        self.assertNotIn("Authorization", registro)
        self.assertNotIn("Bearer ", registro)


if __name__ == "__main__":
    unittest.main()
