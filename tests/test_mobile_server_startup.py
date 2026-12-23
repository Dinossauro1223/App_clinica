"""Testes do endpoint de saúde e confirmação de inicialização do servidor Mobile."""
import json
import socket
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from urllib.request import urlopen

from mobile import servidor
import mobile_server_health


class TestHealthCheckMobile(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="nutrilab-health-")
        self.db = str(Path(self.tmp.name) / "mobile.db")
        servidor.preparar_banco(self.db)
        self.http = servidor.criar_servidor(self.db, 0, "127.0.0.1")
        self.thread = threading.Thread(target=self.http.serve_forever, daemon=True)
        self.thread.start()
        self.url = "http://127.0.0.1:%s/health" % self.http.server_address[1]

    def tearDown(self):
        self.http.shutdown()
        self.http.server_close()
        self.thread.join(timeout=1)
        self.tmp.cleanup()

    def test_health_endpoint_returns_database_ready(self):
        with urlopen(self.url, timeout=1) as response:
            data = json.loads(response.read().decode("utf-8"))
        self.assertEqual(response.status, 200)
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["database"], "ready")
        self.assertEqual(data["database_id"], mobile_server_health.database_identity(self.db))
        from mobile.server_metadata import (
            HEALTH_SCHEMA_VERSION, SERVER_VERSION, SERVICE_ID, SUPPORTED_API_VERSIONS,
        )
        self.assertEqual(data["service"], SERVICE_ID)
        self.assertEqual(data["health_schema_version"], HEALTH_SCHEMA_VERSION)
        self.assertEqual(data["server_version"], SERVER_VERSION)
        self.assertTrue(data["server_build"])
        self.assertEqual(data["api_versions"], list(SUPPORTED_API_VERSIONS))

    def test_porta_local_disponivel_distingue_listener_ativo_de_porta_livre(self):
        with closing(socket.socket(socket.AF_INET, socket.SOCK_STREAM)) as listener:
            listener.bind(("0.0.0.0", 0))
            listener.listen(1)
            porta = listener.getsockname()[1]
            self.assertFalse(
                mobile_server_health.porta_local_disponivel("0.0.0.0", porta)
            )

        self.assertTrue(
            mobile_server_health.porta_local_disponivel("0.0.0.0", porta)
        )

    def test_health_check_helper_and_wait_for_helper(self):
        self.assertTrue(mobile_server_health.check_server_health(self.url))
        self.assertTrue(mobile_server_health.wait_for_server_health(
            self.url, timeout=1.0, interval=0.05, expected_db=self.db
        ))
        self.assertFalse(mobile_server_health.check_server_health(
            self.url, expected_db=str(Path(self.tmp.name) / "other.db")
        ))

    def test_health_check_valida_versao_e_build_para_nao_aceitar_instancia_antiga(self):
        from mobile.server_metadata import metadados_health

        metadados = metadados_health()
        versao = metadados["server_version"]
        build = metadados["server_build"]

        self.assertTrue(mobile_server_health.check_server_health(
            self.url,
            expected_db=self.db,
            expected_version=versao,
            expected_build=build,
        ))
        self.assertFalse(mobile_server_health.check_server_health(
            self.url,
            expected_db=self.db,
            expected_version="0.0.0",
            expected_build=build,
        ))
        self.assertFalse(mobile_server_health.wait_for_server_health(
            self.url,
            timeout=0.1,
            interval=0.02,
            expected_db=self.db,
            expected_version=versao,
            expected_build="build-diferente",
        ))

    def test_health_endpoint_suporta_requisicoes_consecutivas_sem_reabrir_sqlite(self):
        from unittest import mock

        with mock.patch.object(
            servidor.sqlite3, "connect", side_effect=AssertionError("não deve abrir SQLite por requisição")
        ):
            for _ in range(20):
                self.assertTrue(mobile_server_health.check_server_health(
                    self.url, expected_db=self.db
                ))

    def test_health_check_rejects_non_nutrilab_http_service(self):
        self.assertFalse(mobile_server_health.check_server_health(self.url + "/not-health"))

    def test_health_check_ignora_proxies_configurados_no_ambiente(self):
        import os
        from unittest import mock

        proxies = {
            "HTTP_PROXY": "http://127.0.0.1:1",
            "http_proxy": "http://127.0.0.1:1",
            "HTTPS_PROXY": "http://127.0.0.1:1",
            "https_proxy": "http://127.0.0.1:1",
            "NO_PROXY": "",
            "no_proxy": "",
        }
        with mock.patch.dict(os.environ, proxies, clear=False):
            self.assertTrue(mobile_server_health.check_server_health(
                self.url, expected_db=self.db
            ))

    def test_database_unavailable_reports_not_ready(self):
        from urllib.error import HTTPError
        self.http.db = str(Path(self.tmp.name) / "missing.db")
        # A missing SQLite file is not a valid initialized server database.
        with self.assertRaises(HTTPError) as raised:
            urlopen(self.url, timeout=1)
        response = raised.exception
        data = json.loads(response.read().decode("utf-8"))
        self.assertEqual(response.code, 503)
        self.assertEqual(data, {"status": "error", "database": "unavailable"})


class _EncerramentoControlado:
    """Evento mínimo para testar espera/cancelamento sem atrasos reais."""

    def __init__(self, cancelar=False):
        self.cancelar = cancelar
        self.encerrado = False
        self.esperas = []

    def is_set(self):
        return self.encerrado

    def wait(self, segundos):
        self.esperas.append(segundos)
        if self.cancelar:
            self.encerrado = True
        return self.cancelar


class TestRetryInicializacaoMobile(unittest.TestCase):
    def _app_minimo(self, cancelar=False):
        import ast
        import os
        import queue
        import sys
        import types
        from datetime import datetime

        # Compila somente o método-alvo: importar main.py carregaria a interface
        # e suas dependências de desktop, alheias ao contrato do worker.
        # gráfica inteira, que não faz parte do ambiente mínimo destes testes.
        fonte = Path(__file__).resolve().parents[1] / "main.py"
        arvore = ast.parse(fonte.read_text(encoding="utf-8"))
        classe = next(n for n in arvore.body if isinstance(n, ast.ClassDef) and n.name == "AppClinica")
        metodo = next(n for n in classe.body if isinstance(n, ast.FunctionDef) and n.name == "_iniciar_servidor_mobile_worker")
        registrar = next(n for n in classe.body if isinstance(n, ast.FunctionDef) and n.name == "_registrar_progresso_servidor_mobile")
        modulo = ast.Module(body=[registrar, metodo], type_ignores=[])
        ast.fix_missing_locations(modulo)
        namespace = {
            "im": types.SimpleNamespace(caminho_mobile_db=lambda *_: "clinica.db"),
            "caminho_do_banco": lambda: "clinica.db",
            "get_base_path": lambda: ".",
            "os": os,
            "sys": sys,
            "datetime": datetime,
            "faulthandler": types.SimpleNamespace(
                dump_traceback_later=lambda *args, **kwargs: None,
                cancel_dump_traceback_later=lambda: None,
            ),
            "threading": threading,
            "socket": types.SimpleNamespace(),
            "importlib": __import__("importlib"),
            "mobile_server_health": types.SimpleNamespace(),
            "__file__": str(fonte),
        }
        exec(compile(modulo, str(fonte), "exec"), namespace)
        app = types.SimpleNamespace()
        app._mobile_encerrando = _EncerramentoControlado(cancelar=cancelar)
        app._mobile_lock = threading.Lock()
        app._mobile_resultados = queue.Queue()
        app._servidor_mobile = None
        app._thread_servidor_mobile = None
        app._registrar_progresso_servidor_mobile = types.MethodType(
            namespace["_registrar_progresso_servidor_mobile"], app
        )
        app._iniciar_servidor_mobile_worker = types.MethodType(
            namespace["_iniciar_servidor_mobile_worker"], app
        )
        return app

    def _executar_com_falha_no_banco(self, app, mensagem):
        from unittest import mock

        preparar = mock.Mock(side_effect=OSError(mensagem))
        app._iniciar_servidor_mobile_worker.__globals__["im"].caminho_mobile_db = preparar
        with mock.patch("os.makedirs"), mock.patch("builtins.open", mock.mock_open()), mock.patch("builtins.print"):
            app._iniciar_servidor_mobile_worker()
        return preparar

    def test_falha_persistente_faz_tres_tentativas_e_publica_um_erro(self):
        app = self._app_minimo()
        preparar = self._executar_com_falha_no_banco(app, "banco indisponível")

        self.assertEqual(preparar.call_count, 3)
        self.assertEqual(app._mobile_encerrando.esperas, [1.5, 3.0])
        resultado = app._mobile_resultados.get_nowait()
        self.assertEqual(resultado[0], "erro")
        self.assertIn("banco indisponível", resultado[1])
        self.assertTrue(app._mobile_resultados.empty())

    def test_fechamento_cancela_nova_tentativa(self):
        app = self._app_minimo(cancelar=True)
        preparar = self._executar_com_falha_no_banco(app, "falha transitória")

        self.assertEqual(preparar.call_count, 1)
        self.assertEqual(app._mobile_encerrando.esperas, [1.5])
        self.assertTrue(app._mobile_resultados.empty())


class TestThreadInicializacaoMobile(unittest.TestCase):
    def test_worker_importa_instancia_canonica_do_servidor_mobile(self):
        fonte = Path(__file__).resolve().parents[1] / "main.py"
        texto = fonte.read_text(encoding="utf-8")
        self.assertIn('modulo = import_module("mobile.servidor")', texto)
        self.assertNotIn('spec_from_file_location("nutrilab_servidor_mobile"', texto)
        self.assertIn("import mobile_server_manager", texto)
        self.assertIn(
            "status_servidor = mobile_server_manager.consultar_status_servidor(",
            texto,
        )
        self.assertIn('if status_servidor.estado == "ready":', texto)
        self.assertIn('elif status_servidor.estado == "legacy":', texto)
        self.assertIn(
            "mobile_server_manager.atualizar_servidor_ativo_se_necessario(",
            texto,
        )
        self.assertIn("if atualizacao_servidor.atualizacao_requerida:", texto)
        self.assertIn("if not atualizacao_servidor.servidor_parado:", texto)
        self.assertIn('self._mobile_resultados.put((\n                            "aviso",', texto)
        self.assertIn('elif tipo == "aviso":', texto)
        self.assertIn('self._mobile_resultados.put(("aviso", detalhe, None))', texto)
        self.assertIn("if atualizacao_servidor.versao_embutida is None:", texto)
        self.assertIn('self._mobile_resultados.put((\n                            "aviso",', texto)
        self.assertIn('Atualização do servidor mobile pendente', texto)
        self.assertIn(
            'mobile_server_health.porta_local_disponivel("0.0.0.0", 8765)',
            texto,
        )
        self.assertIn("import mobile_server_install", texto)
        self.assertIn(
            "executavel_servidor = mobile_server_install.obter_servidor_para_iniciar(",
            texto,
        )
        self.assertIn('comando = [str(executavel_servidor)]', texto)
        self.assertIn(
            "mobile_server_install.metadados_servidor_instalado(",
            texto,
        )

    def test_worker_nao_repete_healthcheck_apos_confirmacao_local_de_parada(self):
        fonte = Path(__file__).resolve().parents[1] / "main.py"
        texto = fonte.read_text(encoding="utf-8")
        inicio = texto.index("if atualizacao_servidor.atualizacao_requerida:")
        fim = texto.index(
            "executavel_servidor = mobile_server_install.obter_servidor_para_iniciar(",
            inicio,
        )
        trecho_atualizacao = texto[inicio:fim]

        # A parada autenticada é confirmada pelo próprio servidor depois que
        # serve_forever fecha o listener. Uma segunda consulta HTTP imediata
        # pode ter falso negativo no Windows durante o teardown do TCP.
        self.assertIn("if not atualizacao_servidor.servidor_parado:", trecho_atualizacao)
        self.assertIn("parada autenticada confirmada", trecho_atualizacao)
        self.assertNotIn("consultar_status_servidor(", trecho_atualizacao)

    def test_worker_exige_versao_e_build_esperadas_no_healthcheck_novo(self):
        fonte = Path(__file__).resolve().parents[1] / "main.py"
        texto = fonte.read_text(encoding="utf-8")
        inicio = texto.index("if not mobile_server_health.wait_for_server_health(")
        fim = texto.index("\n            ):", inicio)
        trecho_healthcheck = texto[inicio:fim]

        self.assertIn('expected_version=identidade_servidor["server_version"]', trecho_healthcheck)
        self.assertIn('expected_build=identidade_servidor["server_build"]', trecho_healthcheck)
        self.assertIn("identidade_servidor = metadados_health()", texto)

    def test_preparo_e_migracao_mobile_compartilham_lock(self):
        import ast

        raiz = Path(__file__).resolve().parents[1]
        fonte_main = (raiz / "main.py").read_text(encoding="utf-8")
        arvore = ast.parse(fonte_main)
        classe = next(
            no for no in arvore.body
            if isinstance(no, ast.ClassDef) and no.name == "AppClinica"
        )
        metodo = next(
            no for no in classe.body
            if isinstance(no, ast.FunctionDef)
            and no.name == "_iniciar_servidor_mobile_worker"
        )

        def usa_lock_do_modulo(no):
            return (
                isinstance(no, ast.Attribute)
                and isinstance(no.value, ast.Name)
                and no.value.id == "modulo"
                and no.attr == "LOCK"
            )

        def prepara_banco_do_modulo(no):
            return (
                isinstance(no, ast.Call)
                and isinstance(no.func, ast.Attribute)
                and isinstance(no.func.value, ast.Name)
                and no.func.value.id == "modulo"
                and no.func.attr == "preparar_banco"
            )

        blocos_com_lock = [
            no for no in ast.walk(metodo)
            if isinstance(no, (ast.With, ast.AsyncWith))
            and any(usa_lock_do_modulo(item.context_expr) for item in no.items)
        ]
        self.assertTrue(
            any(
                any(prepara_banco_do_modulo(item) for item in ast.walk(bloco))
                for bloco in blocos_com_lock
            ),
            "o bootstrap legado precisa executar preparar_banco dentro de modulo.LOCK",
        )

        fonte_integracao = (raiz / "integracao_mobile.py").read_text(encoding="utf-8")
        self.assertIn(
            "with sv.LOCK:\n        c = sv.conectar(mobile_db)",
            fonte_integracao,
        )
        fonte_config = (raiz / "configuracoes_ui.py").read_text(encoding="utf-8")
        # O fluxo de contas foi migrado para a API HTTP; não deve voltar
        # a abrir o mobile.db nem executar migrações pela interface de contas.
        self.assertNotIn("servidor_mobile.preparar_banco(", fonte_config)
        self.assertNotIn("servidor_mobile.conectar(", fonte_config)
        self.assertIn("api.post(", fonte_config)
        self.assertIn('"admin/usuarios"', fonte_config)


    def test_servidor_standalone_assume_migracoes_do_banco_existente(self):
        import ast

        raiz = Path(__file__).resolve().parents[1]
        fonte_main = (raiz / "main.py").read_text(encoding="utf-8")
        fonte_servidor = (raiz / "mobile" / "servidor.py").read_text(encoding="utf-8")

        self.assertIn(
            "preparar_no_desktop = mobile_server_install.precisa_preparar_banco_no_desktop(",
            fonte_main,
        )
        self.assertIn("if executavel_servidor is None:", fonte_main)
        self.assertIn('comando.append("--banco-preparado")', fonte_main)
        self.assertIn(
            "banco mobile existente; esquema e migrações serão aplicados",
            fonte_main,
        )
        self.assertIn(
            'help="não executa migrações; reservado ao fallback legado já preparado pelo desktop"',
            fonte_servidor,
        )
        arvore = ast.parse(fonte_main)
        classe = next(
            no for no in arvore.body
            if isinstance(no, ast.ClassDef) and no.name == "AppClinica"
        )
        metodo = next(
            no for no in classe.body
            if isinstance(no, ast.FunctionDef)
            and no.name == "_iniciar_servidor_mobile_worker"
        )
        opcoes_banco_preparado = [
            no.value for no in ast.walk(metodo)
            if isinstance(no, ast.Constant)
            and no.value == "--banco-preparado"
        ]
        # O sinalizador aparece uma única vez, condicionado ao fallback legado.
        self.assertEqual(opcoes_banco_preparado, ["--banco-preparado"])

    def test_estado_do_worker_e_inicializado_antes_de_iniciar_servidor(self):
        import ast

        fonte = Path(__file__).resolve().parents[1] / "main.py"
        arvore = ast.parse(fonte.read_text(encoding="utf-8"))
        classe = next(n for n in arvore.body if isinstance(n, ast.ClassDef) and n.name == "AppClinica")
        inicializador = next(n for n in classe.body if isinstance(n, ast.FunctionDef) and n.name == "__init__")

        def linha_atribuicao(nome):
            return next(
                n.lineno for n in ast.walk(inicializador)
                if isinstance(n, ast.Assign)
                and any(isinstance(alvo, ast.Attribute) and alvo.attr == nome for alvo in n.targets)
            )

        linha_inicio = next(
            n.lineno for n in ast.walk(inicializador)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and n.func.attr == "_iniciar_servidor_mobile"
        )
        for nome in ("_mobile_lock", "_mobile_resultados", "_mobile_encerrando",
                     "_servidor_mobile", "_thread_servidor_mobile"):
            self.assertLess(linha_atribuicao(nome), linha_inicio, nome)

    def test_worker_de_inicio_e_referenciado_e_aguardado_no_fechamento(self):
        fonte = Path(__file__).resolve().parents[1] / "main.py"
        texto = fonte.read_text(encoding="utf-8")
        self.assertIn('self._thread_inicializacao_mobile = worker', texto)
        self.assertIn('worker_startup.join(timeout=2.0)', texto)
        self.assertIn('self._mobile_encerrando.set()', texto)
        self.assertIn('worker_startup.is_alive()', texto)


class TestServidorHTTPWindows(unittest.TestCase):
    def test_servidor_http_silencia_desconexoes_abruptas_sem_ocultar_erros_reais(self):
        from unittest import mock
        import socketserver

        http = object.__new__(servidor.ServidorHTTP)
        endereco = ("127.0.0.1", 12345)
        with mock.patch.object(socketserver.BaseServer, "handle_error") as fallback:
            for tipo in (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
                with self.subTest(tipo=tipo.__name__):
                    try:
                        raise tipo("cliente encerrou a conexão")
                    except tipo:
                        http.handle_error(None, endereco)
            fallback.assert_not_called()

            try:
                raise RuntimeError("falha interna do handler")
            except RuntimeError:
                http.handle_error(None, endereco)
            fallback.assert_called_once()

    def test_servidor_mobile_e_iniciado_em_processo_independente_em_todos_os_sistemas(self):
        caminho_main = Path(__file__).resolve().parents[1] / "main.py"
        conteudo = caminho_main.read_text(encoding="utf-8")
        inicio_cli = conteudo.index(
            'if len(sys.argv) > 1 and sys.argv[1] == "--nutrilab-mobile-server":'
        )
        self.assertLess(inicio_cli, conteudo.index("import customtkinter as ctk"))

        inicio_worker = conteudo.index("def _iniciar_servidor_mobile_worker")
        fim_worker = conteudo.index("\n    def _processar_resultado_servidor_mobile", inicio_worker)
        worker = conteudo[inicio_worker:fim_worker]
        self.assertIn('comando = [sys.executable, "--nutrilab-mobile-server"]', worker)
        self.assertIn('"--banco-preparado"', worker)
        self.assertNotIn('"--parent-pid"', worker)
        self.assertIn('ambiente_servidor["NUTRILAB_SKIP_UPDATE"] = "1"', worker)
        self.assertIn("subprocess.Popen(comando, **opcoes_processo)", worker)
        self.assertIn('opcoes_processo["start_new_session"] = True', worker)
        self.assertIn('getattr(subprocess, "DETACHED_PROCESS"', worker)
        self.assertIn('getattr(subprocess, "CREATE_NO_WINDOW"', worker)
        self.assertIn('opcoes_processo["creationflags"]', worker)
        self.assertIn('getattr(subprocess, "DETACHED_PROCESS", 0)', worker)
        self.assertIn('getattr(subprocess, "CREATE_NO_WINDOW", 0)', worker)
        self.assertIn("self._processo_servidor_mobile = processo", worker)
        self.assertIn("mobile_server_health.wait_for_server_health", worker)

    def test_rollback_usa_versao_anterior_somente_apos_parar_o_processo_recente(self):
        fonte = Path(__file__).resolve().parents[1] / "main.py"
        conteudo = fonte.read_text(encoding="utf-8")
        inicio = conteudo.index("def _iniciar_servidor_mobile_worker")
        fim = conteudo.index("\n    def _processar_resultado_servidor_mobile", inicio)
        worker = conteudo[inicio:fim]

        self.assertIn("mobile_server_install.obter_servidor_anterior(", worker)
        self.assertIn('if status_apos_falha.estado == "stopped":', worker)
        self.assertIn('if executavel_servidor is not None and not self._mobile_encerrando.is_set():', worker)
        self.assertIn("A versão anterior (%s) foi restaurada e está pronta.", worker)
        self.assertIn("também não passou no health-check", worker)
        self.assertIn("Não existe uma versão anterior íntegra para rollback", worker)

        inicio_rollback = worker.index("health-check falhou; verificando rollback")
        parar_atual = worker.index(
            "self._parar_processo_servidor_mobile(processo)", inicio_rollback
        )
        confirmar_parada = worker.index('if status_apos_falha.estado == "stopped":')
        escolher_anterior = worker.index("mobile_server_install.obter_servidor_anterior(")
        iniciar_anterior = worker.index("comando_anterior = [str(executavel_anterior)]")
        self.assertLess(parar_atual, confirmar_parada)
        self.assertLess(confirmar_parada, escolher_anterior)
        self.assertLess(escolher_anterior, iniciar_anterior)

        sem_anterior = worker.index("if executavel_anterior is None:")
        erro_final = worker.index('self._mobile_resultados.put(("erro", motivo_falha, None))', sem_anterior)
        retorno_final = worker.index("return", erro_final)
        retry_generico = worker.index("raise RuntimeError(motivo_falha)", retorno_final)
        self.assertLess(retorno_final, retry_generico)

    def test_rollback_nao_tenta_fallback_quando_a_porta_esta_ocupada(self):
        fonte = Path(__file__).resolve().parents[1] / "main.py"
        conteudo = fonte.read_text(encoding="utf-8")
        inicio = conteudo.index("def _iniciar_servidor_mobile_worker")
        fim = conteudo.index("\n    def _processar_resultado_servidor_mobile", inicio)
        worker = conteudo[inicio:fim]
        trecho = worker.split('if status_apos_falha.estado == "stopped":', 1)[1]
        self.assertIn("executavel_anterior = None", worker.split(
            'if status_apos_falha.estado == "stopped":', 1
        )[0] + trecho)
        self.assertIn("A porta não ficou livre", worker)

    def test_fechamento_do_desktop_nao_encerra_o_servidor_http_independente(self):
        caminho_main = Path(__file__).resolve().parents[1] / "main.py"
        conteudo = caminho_main.read_text(encoding="utf-8")
        inicio = conteudo.index("def _encerrar_servidor_mobile")
        fim = conteudo.index("\n    def _encerrar_e_destruir", inicio)
        encerramento = conteudo[inicio:fim]
        self.assertNotIn("_parar_processo_servidor_mobile(processo)", encerramento)
        self.assertNotIn("processo.terminate(", encerramento)
        self.assertNotIn("processo.kill(", encerramento)
        self.assertIn("processo.poll()", encerramento)
        self.assertIn("self._processo_servidor_mobile = None", encerramento)

    def test_cli_do_servidor_pula_migracao_quando_banco_ja_esta_preparado(self):
        from unittest import mock

        srv = mock.Mock()
        srv.serve_forever.side_effect = KeyboardInterrupt
        srv.server_address = ("0.0.0.0", 8765)
        srv.database_id = "a" * 64
        controle = {"pid": 12345, "token": "t" * 43}
        caminho_controle = Path(tempfile.gettempdir()) / "nutrilab-service-test.json"
        with (
            mock.patch.object(servidor, "preparar_banco") as preparar,
            mock.patch.object(servidor, "criar_servidor", return_value=srv),
            mock.patch.object(servidor, "_registrar_log_preparo"),
            mock.patch.object(servidor, "ip_lan", return_value="127.0.0.1"),
            mock.patch.object(
                servidor.service_control, "registrar_arquivo_controle",
                return_value=(caminho_controle, controle),
            ) as registrar_controle,
            mock.patch.object(servidor.service_control, "limpar_arquivo_controle") as limpar_controle,
        ):
            servidor.main([
                "--porta", "8765",
                "--db", str(Path(tempfile.gettempdir()) / "nutrilab-ja-preparado.db"),
                "--banco-preparado",
            ])
        preparar.assert_not_called()
        registrar_controle.assert_called_once()
        limpar_controle.assert_called_once()
        srv.server_close.assert_called_once()

    def test_accept_bloqueante_windows_sobrevive_a_resets_e_aceita_novas_requisicoes(self):
        from unittest import mock
        import types
        import os
        import struct

        with tempfile.TemporaryDirectory(prefix="nutrilab-http-windows-accept-") as pasta:
            banco = str(Path(pasta) / "mobile.db")
            servidor.preparar_banco(banco)
            http = servidor.criar_servidor(banco, 0, "127.0.0.1")
            url = "http://127.0.0.1:%s/health" % http.server_address[1]

            # Exercita a implementação Windows no runner Linux, sem alterar
            # os.name globalmente para os demais módulos da biblioteca padrão.
            with mock.patch.object(servidor, "os", types.SimpleNamespace(name="nt")):
                thread = threading.Thread(target=http.serve_forever, daemon=True)
                thread.start()
                try:
                    self.assertTrue(mobile_server_health.wait_for_server_health(
                        url, timeout=3.0, interval=0.05, expected_db=banco
                    ))

                    for _ in range(1):
                        primeiro = socket.create_connection(
                            ("127.0.0.1", http.server_address[1]), timeout=2
                        )
                        segundo = socket.create_connection(
                            ("127.0.0.1", http.server_address[1]), timeout=2
                        )
                        segundo.setsockopt(
                            socket.SOL_SOCKET,
                            socket.SO_LINGER,
                            struct.pack("HH" if os.name == "nt" else "ii", 1, 0),
                        )
                        segundo.close()
                        primeiro.close()

                    for _ in range(20):
                        self.assertTrue(mobile_server_health.check_server_health(
                            url, expected_db=banco
                        ))
                finally:
                    http.shutdown()
                    http.server_close()
                    thread.join(timeout=2)

            self.assertFalse(thread.is_alive())

    def test_pyinstaller_empacota_hashlib_nativo_para_pbkdf2(self):
        raiz = Path(__file__).resolve().parents[1]
        especificacao = (raiz / "packaging" / "desktop" / "app_clinica.spec").read_text(encoding="utf-8")
        self.assertIn("_hashlib", especificacao)

    def test_servidor_http_reserva_porta_sem_reuso_ambiguo(self):
        self.assertFalse(servidor.ServidorHTTP.allow_reuse_address)
        self.assertTrue(servidor.ServidorHTTP.daemon_threads)
        self.assertFalse(servidor.ServidorHTTP.block_on_close)

    def test_criar_servidor_usa_socket_http_exclusivo(self):
        with tempfile.TemporaryDirectory(prefix="nutrilab-http-exclusive-") as pasta:
            banco = str(Path(pasta) / "mobile.db")
            servidor.preparar_banco(banco)
            http = servidor.criar_servidor(banco, 0, "127.0.0.1")
            try:
                self.assertIsInstance(http, servidor.ServidorHTTP)
                self.assertEqual(http.server_address[0], "127.0.0.1")
                self.assertGreater(http.server_address[1], 0)
                self.assertEqual(
                    http.socket.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN), 1,
                    "o socket deve estar em LISTENING imediatamente após criar_servidor",
                )
            finally:
                http.server_close()

    def test_accept_loop_processa_requisicoes_consecutivas_e_desliga(self):
        with tempfile.TemporaryDirectory(prefix="nutrilab-http-accept-") as pasta:
            banco = str(Path(pasta) / "mobile.db")
            servidor.preparar_banco(banco)
            http = servidor.criar_servidor(banco, 0, "127.0.0.1")
            # Exercita o mesmo ponto de entrada usado pela aplicação no Windows.
            thread = threading.Thread(
                target=http.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
            )
            thread.start()
            url = "http://127.0.0.1:%s/health" % http.server_address[1]
            conexao_ociosa = socket.create_connection(
                ("127.0.0.1", http.server_address[1]), timeout=2
            )
            try:
                # Um cliente que conecta e não envia HTTP não pode bloquear
                # a aceitação de outras conexões pelo servidor threaded.
                for _ in range(12):
                    with urlopen(url, timeout=2) as resposta:
                        dados = json.loads(resposta.read().decode("utf-8"))
                    self.assertEqual(resposta.status, 200)
                    self.assertEqual(dados["database"], "ready")
            finally:
                conexao_ociosa.close()
                http.shutdown()
                http.server_close()
                thread.join(timeout=2)
            self.assertFalse(thread.is_alive())


class TestBootstrapBancoMobile(unittest.TestCase):
    def test_banco_novo_e_publicado_completo_e_reabertura_preserva_dados(self):
        with tempfile.TemporaryDirectory(prefix="nutrilab-bootstrap-") as pasta:
            banco = str(Path(pasta) / "mobile.db")
            servidor.preparar_banco(banco)
            self.assertTrue(Path(banco).is_file())
            with closing(servidor.conectar(banco)) as conexao:
                tabelas = {
                    linha["name"]
                    for linha in conexao.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    )
                }
                self.assertIn("janelas", tabelas)
                self.assertIn("pedidos_estoque", tabelas)
                conexao.execute("INSERT INTO setores(nome) VALUES(?)", ("Setor preservado",))
                conexao.commit()

            servidor.preparar_banco(banco)
            with closing(servidor.conectar(banco)) as conexao:
                setor = conexao.execute(
                    "SELECT nome FROM setores WHERE nome=?", ("Setor preservado",)
                ).fetchone()
                self.assertIsNotNone(setor)
                self.assertEqual(setor["nome"], "Setor preservado")
                self.assertEqual(
                    conexao.execute("PRAGMA integrity_check").fetchone()[0], "ok"
                )
                self.assertEqual(
                    conexao.execute("PRAGMA journal_mode").fetchone()[0].lower(), "wal"
                )

    def test_commit_nao_fica_bloqueado_por_leitor_concorrente(self):
        with tempfile.TemporaryDirectory(prefix="nutrilab-wal-reader-") as pasta:
            banco = str(Path(pasta) / "mobile.db")
            servidor.preparar_banco(banco)
            with closing(servidor.conectar(banco)) as leitor:
                leitor.execute("SELECT * FROM setores").fetchall()
                with closing(servidor.conectar(banco)) as escritor:
                    escritor.execute(
                        "INSERT INTO setores(nome) VALUES(?)", ("Gravação concorrente",)
                    )
                    escritor.commit()
                # O leitor permanece aberto durante o commit; WAL deve permitir isso.
                self.assertIsNotNone(leitor.execute("SELECT 1").fetchone())
            with closing(servidor.conectar(banco)) as verificacao:
                self.assertIsNotNone(verificacao.execute(
                    "SELECT id FROM setores WHERE nome=?", ("Gravação concorrente",)
                ).fetchone())


if __name__ == "__main__":
    unittest.main(verbosity=2)
