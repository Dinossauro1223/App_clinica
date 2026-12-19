"""Testes do controle local autenticado do processo servidor mobile."""
import http.client
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest import mock

from mobile import servidor, service_control
from mobile.server_metadata import metadados_health
from mobile_server_health import wait_for_server_health
import mobile_server_manager
from mobile_server_manager import (
    StatusServidorMobile, parar_servidor_controlado, consultar_status_servidor,
)


class TestParadaControladaServidorMobile(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="nutrilab-service-control-")
        self.raiz = Path(self.temp.name)
        self.db = str(self.raiz / "mobile.db")
        self.raiz_controle = self.raiz / "estado-privado"
        servidor.preparar_banco(self.db)
        self.http = servidor.criar_servidor(self.db, 0, "127.0.0.1")
        self.url = "http://127.0.0.1:%d" % self.http.server_address[1]
        metadados = metadados_health()
        self.control_path, self.controle = service_control.registrar_arquivo_controle(
            self.db,
            self.http.server_address[1],
            self.http.database_id,
            metadados["server_version"],
            metadados["server_build"],
            raiz=self.raiz_controle,
        )
        self.http.service_control_token = self.controle["token"]

        def servir_ate_encerrar():
            try:
                self.http.serve_forever()
            finally:
                # O CLI real executa server_close() no finally após shutdown().
                self.http.server_close()

        self.thread = threading.Thread(target=servir_ate_encerrar, daemon=True)
        self.thread.start()

    def tearDown(self):
        if self.thread.is_alive():
            self.http.shutdown()
        self.http.server_close()
        self.thread.join(timeout=2)
        self.temp.cleanup()

    def test_parada_autenticada_encerra_somente_o_servidor_que_possui_o_token(self):
        resultado = parar_servidor_controlado(
            self.url + "/health",
            expected_db=self.db,
            timeout=12,
            raiz_controle=self.raiz_controle,
        )
        self.assertTrue(
            self.http.service_stop_event.is_set(),
            "O endpoint aceitou a parada, mas não marcou o evento local. "
            f"estado_evento={self.http.service_stop_event.is_set()}",
        )
        self.assertTrue(
            self.http.service_loop_stopped.wait(timeout=1),
            "O evento foi marcado, mas o loop HTTP não saiu. "
            f"thread_alive={self.thread.is_alive()} "
            f"socket_fd={self.http.socket.fileno()}",
        )
        self.thread.join(timeout=1)
        self.assertFalse(
            self.thread.is_alive(),
            "O loop marcou saída, mas a thread principal não terminou.",
        )
        self.assertEqual(
            self.http.socket.fileno(),
            -1,
            "A thread terminou, mas o socket HTTP continua aberto.",
        )
        estado_final = consultar_status_servidor(
            self.url + "/health", expected_db=self.db, timeout=0.8
        )
        self.assertEqual(
            estado_final.estado,
            "stopped",
            "O listener foi fechado, mas o health-check não classificou a porta como parada: "
            f"estado={estado_final.estado}; detalhe={estado_final.detalhe}",
        )
        self.assertTrue(resultado.encerrado, resultado.detalhe)
        self.assertEqual(resultado.estado, "stopped")
        self.assertFalse(self.control_path.exists())

    def test_aguarda_indisponibilidade_transitoria_ate_health_confirmar_parada(self):
        consultar_original = mobile_server_manager.consultar_status_servidor
        chamadas = {"quantidade": 0}

        def simular_queda_transitoria(*args, **kwargs):
            chamadas["quantidade"] += 1
            if chamadas["quantidade"] == 2:
                return StatusServidorMobile(
                    estado="unavailable",
                    url=self.url + "/health",
                    acessivel=True,
                    versao=self.controle["server_version"],
                    build=self.controle["server_build"],
                    banco_compativel=True,
                    detalhe="listener encerrando",
                )
            return consultar_original(*args, **kwargs)

        with mock.patch.object(
            mobile_server_manager,
            "consultar_status_servidor",
            side_effect=simular_queda_transitoria,
        ):
            resultado = parar_servidor_controlado(
                self.url + "/health",
                expected_db=self.db,
                timeout=12,
                raiz_controle=self.raiz_controle,
            )

        self.assertTrue(resultado.encerrado, resultado.detalhe)
        self.assertEqual(resultado.estado, "stopped")
        self.thread.join(timeout=1)
        self.assertFalse(self.thread.is_alive())
        self.assertGreaterEqual(chamadas["quantidade"], 3)

    def test_token_incorreto_e_rejeitado_e_nao_derruba_servidor(self):
        conexao = http.client.HTTPConnection("127.0.0.1", self.http.server_address[1], timeout=2)
        try:
            conexao.request(
                "POST",
                "/_nutrilab/service/stop",
                body=b"",
                headers={
                    "Content-Length": "0",
                    "X-NutriLab-Service-Token": "token-invalido",
                },
            )
            resposta = conexao.getresponse()
            resposta.read()
            self.assertEqual(resposta.status, 403)
        finally:
            conexao.close()

        status = consultar_status_servidor(
            self.url + "/health", expected_db=self.db, timeout=1
        )
        self.assertEqual(status.estado, "ready")
        self.assertTrue(self.thread.is_alive())

    def test_recusa_parar_pelo_endereco_da_rede(self):
        resultado = parar_servidor_controlado(
            "http://192.0.2.10:%d/health" % self.http.server_address[1],
            expected_db=self.db,
            raiz_controle=self.raiz_controle,
        )
        self.assertEqual(resultado.estado, "not_loopback")
        self.assertFalse(resultado.encerrado)
        self.assertTrue(self.thread.is_alive())

    def test_nao_usa_token_de_controle_quando_o_banco_nao_corresponde(self):
        outro_db = str(self.raiz / "outro.db")
        resultado = parar_servidor_controlado(
            self.url + "/health",
            expected_db=outro_db,
            timeout=1,
            raiz_controle=self.raiz_controle,
        )
        self.assertEqual(resultado.estado, "database_mismatch")
        self.assertFalse(resultado.encerrado)
        self.assertTrue(self.thread.is_alive())

    def test_cli_registra_e_remove_arquivo_de_controle_automaticamente(self):
        raiz_estado = self.raiz / "controle-cli"
        banco = str(self.raiz / "cli.db")
        servidor.preparar_banco(banco)
        servidor_real = servidor.criar_servidor
        criado = {}

        def criar(*args, **kwargs):
            instancia = servidor_real(*args, **kwargs)
            criado["servidor"] = instancia
            return instancia

        with (
            mock.patch.object(
                servidor.service_control,
                "diretorio_controle",
                side_effect=lambda _db, _raiz=None: raiz_estado / service_control.identidade_banco(_db),
            ),
            mock.patch.object(servidor, "criar_servidor", side_effect=criar),
            mock.patch.object(servidor, "_registrar_log_preparo"),
            mock.patch.object(servidor, "ip_lan", return_value="127.0.0.1"),
        ):
            thread = threading.Thread(
                target=servidor.main,
                args=(["--porta", "0", "--db", banco, "--banco-preparado"],),
                daemon=True,
            )
            thread.start()
            prazo = time.monotonic() + 5
            while "servidor" not in criado and time.monotonic() < prazo:
                time.sleep(0.02)
            self.assertIn("servidor", criado, "o CLI não criou a instância HTTP")
            http = criado["servidor"]
            url = "http://127.0.0.1:%d/health" % http.server_address[1]
            caminho = service_control.caminho_arquivo_controle(banco, raiz_estado)
            try:
                self.assertTrue(
                    wait_for_server_health(
                        url, timeout=3, interval=0.05, expected_db=banco
                    )
                )
                self.assertTrue(caminho.is_file())
                controle = service_control.ler_arquivo_controle(banco, raiz_estado)
                self.assertEqual(controle["pid"], os.getpid())
                self.assertEqual(controle["port"], http.server_address[1])

                resultado = parar_servidor_controlado(
                    url, expected_db=banco, timeout=12, raiz_controle=raiz_estado
                )
                self.assertTrue(resultado.encerrado, resultado.detalhe)
                thread.join(timeout=3)
                self.assertFalse(thread.is_alive())
                self.assertFalse(caminho.exists())
            finally:
                if thread.is_alive():
                    try:
                        http.shutdown()
                    except Exception:
                        pass
                    thread.join(timeout=2)
                http.server_close()

    def test_loop_http_usa_evento_e_fecha_listener_antes_da_confirmacao(self):
        import inspect

        fonte_loop = inspect.getsource(servidor.ServidorHTTP.serve_forever)
        fonte_parada = inspect.getsource(servidor.ServidorHTTP.shutdown)
        self.assertIn("self.service_loop_stopped.clear()", fonte_loop)
        self.assertIn("self.service_loop_started.set()", fonte_loop)
        self.assertIn("select.select([self.socket]", fonte_loop)
        self.assertIn("self.service_stop_event.is_set()", fonte_loop)
        self.assertIn("self._handle_request_noblock()", fonte_loop)
        self.assertIn("self.server_close()", fonte_loop)
        self.assertLess(
            fonte_loop.index("self.server_close()"),
            fonte_loop.index("self.service_loop_stopped.set()"),
        )
        self.assertIn("self.service_loop_stopped.set()", fonte_loop)
        self.assertIn("self.service_stop_event.set()", fonte_parada)
        self.assertIn("self.service_loop_stopped.wait(timeout=5.0)", fonte_parada)
        self.assertNotIn("_BaseServer__shutdown_request", fonte_loop)
        self.assertNotIn("super().serve_forever", fonte_loop)
        self.assertNotIn("super().shutdown", fonte_parada)

        fonte_handler = inspect.getsource(servidor.Manipulador._parar_servico_local)
        self.assertIn("with servidor.service_stop_lock", fonte_handler)
        self.assertLess(fonte_handler.index("self.wfile.flush()"), fonte_handler.index("servidor.service_stop_event.set()"))
        self.assertNotIn("threading.Thread(", fonte_handler)
        self.assertNotIn("servidor.server_close()", fonte_handler)

    def test_arquivo_de_controle_so_e_removido_pelo_pid_e_token_corretos(self):
        removido = service_control.limpar_arquivo_controle(
            self.db,
            self.controle["pid"] + 1,
            self.controle["token"],
            raiz=self.raiz_controle,
        )
        self.assertFalse(removido)
        self.assertTrue(self.control_path.is_file())

        removido = service_control.limpar_arquivo_controle(
            self.db,
            self.controle["pid"],
            "token-errado",
            raiz=self.raiz_controle,
        )
        self.assertFalse(removido)
        self.assertTrue(self.control_path.is_file())

        removido = service_control.limpar_arquivo_controle(
            self.db,
            self.controle["pid"],
            self.controle["token"],
            raiz=self.raiz_controle,
        )
        self.assertTrue(removido)
        self.assertFalse(self.control_path.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
