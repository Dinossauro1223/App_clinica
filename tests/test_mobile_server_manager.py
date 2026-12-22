"""Testes do contrato versionado do health-check e leitura do estado do servidor."""
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import tempfile

import mobile_server_health
import mobile_server_manager
from mobile.server_metadata import SERVER_VERSION, SERVICE_ID, metadados_health
from mobile_server_health import database_identity


class _HealthHandler(BaseHTTPRequestHandler):
    payload = {}
    status_code = 200

    def do_GET(self):
        corpo = json.dumps(self.payload).encode("utf-8")
        self.send_response(self.status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    def log_message(self, *_args):
        pass


class TestGerenciadorEstadoServidorMobile(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="nutrilab-server-status-")
        self.db = str(Path(self.temp.name) / "mobile.db")
        self.payload_base = {
            "status": "ok",
            "database": "ready",
            "database_id": database_identity(self.db),
            **metadados_health(),
        }
        self.http = None
        self.thread = None

    def tearDown(self):
        if self.http is not None:
            self.http.shutdown()
            self.http.server_close()
        if self.thread is not None:
            self.thread.join(timeout=1)
        self.temp.cleanup()

    def _servir(self, payload=None, status_code=200):
        handler = type(
            "HealthHandler",
            (_HealthHandler,),
            {
                "payload": dict(payload if payload is not None else self.payload_base),
                "status_code": status_code,
            },
        )
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.thread = threading.Thread(target=self.http.serve_forever, daemon=True)
        self.thread.start()
        return "http://127.0.0.1:%s/health" % self.http.server_address[1]

    def test_identifica_servidor_atual_pronto_e_banco_compativel(self):
        url = self._servir()
        status = mobile_server_manager.consultar_status_servidor(
            url, expected_db=self.db
        )
        self.assertEqual(status.estado, "ready")
        self.assertTrue(status.pronto)
        self.assertTrue(status.acessivel)
        self.assertTrue(status.banco_compativel)
        self.assertEqual(status.versao, SERVER_VERSION)
        self.assertTrue(status.build)
        self.assertEqual(status.versoes_api, ("legacy", "v1"))

    def test_identifica_servico_parado_sem_tentar_encerrar_outro_processo(self):
        from unittest import mock
        from mobile_server_health import ErroHealthServidor

        with mock.patch.object(
            mobile_server_manager,
            "obter_health_servidor",
            side_effect=ErroHealthServidor("stopped", "porta sem listener"),
        ):
            status = mobile_server_manager.consultar_status_servidor(
                "http://127.0.0.1:8765/health",
                expected_db=self.db,
                timeout=0.2,
            )
        self.assertEqual(status.estado, "stopped")
        self.assertFalse(status.acessivel)
        self.assertFalse(status.pronto)

    def test_classifica_winerror_10061_como_servidor_parado(self):
        from unittest import mock
        from mobile_server_health import ErroHealthServidor, obter_health_servidor

        class ConexaoSemListener:
            def request(self, *_args, **_kwargs):
                erro = OSError("No connection could be made")
                erro.winerror = 10061
                raise erro

            def close(self):
                pass

        with mock.patch.object(
            mobile_server_health.http.client,
            "HTTPConnection",
            return_value=ConexaoSemListener(),
        ):
            with self.assertRaises(ErroHealthServidor) as erro:
                obter_health_servidor("http://127.0.0.1:8765/health")
        self.assertEqual(erro.exception.estado, "stopped")

    def test_rejeita_servidor_apontando_para_outro_banco(self):
        payload = dict(self.payload_base, database_id=database_identity("outro-banco.db"))
        status = mobile_server_manager.consultar_status_servidor(
            self._servir(payload), expected_db=self.db
        )
        self.assertEqual(status.estado, "database_mismatch")
        self.assertFalse(status.pronto)
        self.assertFalse(status.banco_compativel)

    def test_classifica_health_antigo_como_legado_sem_fingir_que_esta_versionado(self):
        payload = {
            "status": "ok",
            "database": "ready",
            "database_id": database_identity(self.db),
        }
        status = mobile_server_manager.consultar_status_servidor(
            self._servir(payload), expected_db=self.db
        )
        self.assertEqual(status.estado, "legacy")
        self.assertTrue(status.acessivel)
        self.assertFalse(status.pronto)

    def test_identifica_servico_que_nao_e_o_nutrilab_operacional(self):
        payload = dict(self.payload_base, service="outro.servico")
        status = mobile_server_manager.consultar_status_servidor(
            self._servir(payload), expected_db=self.db
        )
        self.assertEqual(status.estado, "foreign_service")
        self.assertFalse(status.pronto)

    def test_identifica_api_nao_suportada_pelo_servidor(self):
        payload = dict(self.payload_base, api_versions=["legacy"])
        status = mobile_server_manager.consultar_status_servidor(
            self._servir(payload), expected_db=self.db
        )
        self.assertEqual(status.estado, "incompatible_api")
        self.assertFalse(status.pronto)

    def test_compara_versao_minima_sem_confundir_com_versao_do_apk(self):
        url = self._servir()
        atual = mobile_server_manager.consultar_status_servidor(
            url, expected_db=self.db, versao_minima=SERVER_VERSION
        )
        desatualizado = mobile_server_manager.consultar_status_servidor(
            url, expected_db=self.db, versao_minima="999.0.0"
        )
        self.assertEqual(atual.estado, "ready")
        self.assertEqual(desatualizado.estado, "outdated")
        self.assertEqual(desatualizado.versao, SERVER_VERSION)

    def test_atualiza_servidor_ativo_quando_pacote_publica_versao_superior(self):
        from types import SimpleNamespace
        from unittest import mock

        status = SimpleNamespace(estado="ready", versao="1.0.0")
        parada = mobile_server_manager.ResultadoParadaServidor(
            "stopped", True, versao="1.0.0", build="build-antigo",
            detalhe="parada local autenticada",
        )
        with (
            mock.patch(
                "mobile_server_install.obter_versao_pacote_embutido",
                return_value="1.1.0",
            ),
            mock.patch(
                "mobile_server_manager.parar_servidor_controlado",
                return_value=parada,
            ) as parar,
        ):
            resultado = mobile_server_manager.atualizar_servidor_ativo_se_necessario(
                status,
                "http://127.0.0.1:8765/health",
                self.db,
                self.temp.name,
            )
        self.assertTrue(resultado.atualizacao_requerida)
        self.assertTrue(resultado.servidor_parado)
        self.assertEqual(resultado.versao_embutida, "1.1.0")
        parar.assert_called_once()

    def test_nao_interrompe_servidor_quando_versao_publicada_nao_e_superior(self):
        from types import SimpleNamespace
        from unittest import mock

        for versao_pacote in ("1.0.0", "0.9.9"):
            with (
                mock.patch(
                    "mobile_server_install.obter_versao_pacote_embutido",
                    return_value=versao_pacote,
                ),
                mock.patch(
                    "mobile_server_manager.parar_servidor_controlado",
                    side_effect=AssertionError("não deve parar servidor sem atualização"),
                ),
            ):
                resultado = mobile_server_manager.atualizar_servidor_ativo_se_necessario(
                    SimpleNamespace(estado="ready", versao="1.0.0"),
                    "http://127.0.0.1:8765/health",
                    self.db,
                    self.temp.name,
                )
            self.assertFalse(resultado.atualizacao_requerida)
            self.assertFalse(resultado.servidor_parado)

    def test_preserva_servidor_ativo_quando_parada_nao_e_autorizada(self):
        from types import SimpleNamespace
        from unittest import mock

        parada = mobile_server_manager.ResultadoParadaServidor(
            "control_unsupported", False, versao="1.0.0",
            detalhe="sem token de controle",
        )
        with (
            mock.patch(
                "mobile_server_install.obter_versao_pacote_embutido",
                return_value="1.1.0",
            ),
            mock.patch(
                "mobile_server_manager.parar_servidor_controlado",
                return_value=parada,
            ) as parar,
        ):
            resultado = mobile_server_manager.atualizar_servidor_ativo_se_necessario(
                SimpleNamespace(estado="ready", versao="1.0.0"),
                "http://127.0.0.1:8765/health",
                self.db,
                self.temp.name,
            )
        self.assertTrue(resultado.atualizacao_requerida)
        self.assertFalse(resultado.servidor_parado)
        self.assertIn("mantida em execução", resultado.detalhe)
        parar.assert_called_once()

    def test_nao_tenta_atualizar_servidor_legado_sem_versao_comprovada(self):
        from types import SimpleNamespace
        from unittest import mock

        with (
            mock.patch(
                "mobile_server_install.obter_versao_pacote_embutido",
                side_effect=AssertionError("não deve comparar versão sem metadados"),
            ),
            mock.patch(
                "mobile_server_manager.parar_servidor_controlado",
                side_effect=AssertionError("não deve encerrar servidor legado"),
            ),
        ):
            resultado = mobile_server_manager.atualizar_servidor_ativo_se_necessario(
                SimpleNamespace(estado="legacy", versao=None),
                "http://127.0.0.1:8765/health",
                self.db,
                self.temp.name,
            )
        self.assertFalse(resultado.atualizacao_requerida)
        self.assertFalse(resultado.servidor_parado)

    def test_retorno_http_de_erro_nao_e_considerado_pronto(self):
        status = mobile_server_manager.consultar_status_servidor(
            self._servir(status_code=503), expected_db=self.db
        )
        self.assertEqual(status.estado, "unavailable")
        self.assertFalse(status.pronto)


if __name__ == "__main__":
    unittest.main(verbosity=2)
