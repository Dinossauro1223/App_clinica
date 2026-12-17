"""Smoke test of the packaged Windows desktop executable and its embedded mobile server."""
from __future__ import annotations

import ast
import json
import os
import re
import signal
import sqlite3
import tempfile
import subprocess
import sys
import time
from pathlib import Path
import socket
import struct



def diagnosticar_esquema_sqlite() -> None:
    """Isola o DDL do mobile no Python do runner antes de testar o executável."""
    raiz = Path(__file__).resolve().parents[2]
    arvore = ast.parse((raiz / "mobile" / "servidor.py").read_text(encoding="utf-8"))
    no_esquema = next(
        no for no in arvore.body
        if isinstance(no, ast.Assign)
        and any(isinstance(alvo, ast.Name) and alvo.id == "ESQUEMA" for alvo in no.targets)
    )
    esquema = ast.literal_eval(no_esquema.value)
    comandos = [comando.strip() for comando in esquema.split(";") if comando.strip()]
    print("SQLite diagnóstico: versão %s; %d instruções DDL." % (sqlite3.sqlite_version, len(comandos)), flush=True)
    with tempfile.TemporaryDirectory(prefix="nutrilab-sqlite-smoke-") as pasta:
        banco = Path(pasta) / "mobile-diagnostico.db"
        conexao = sqlite3.connect(str(banco), timeout=5.0)
        try:
            for indice, comando in enumerate(comandos, start=1):
                inicio = time.monotonic()
                conexao.execute(comando)
                conexao.commit()
                print(
                    "SQLite diagnóstico: DDL %d/%d concluído em %.3fs; arquivo=%d bytes."
                    % (indice, len(comandos), time.monotonic() - inicio, banco.stat().st_size),
                    flush=True,
                )
            integridade = conexao.execute("PRAGMA integrity_check").fetchone()[0]
            if integridade != "ok":
                raise RuntimeError("Integridade do banco de diagnóstico falhou: %s" % integridade)
        finally:
            conexao.close()


def diagnosticar_pbkdf2_python() -> None:
    """Compara PBKDF2 no Python do runner com o mesmo algoritmo dentro do EXE."""
    codigo = (
        "import hashlib,time; "
        "t=time.perf_counter(); "
        "hashlib.pbkdf2_hmac('sha256', b'123456789', bytes.fromhex('00'*16), 200000); "
        "print('PBKDF2 Python externo: %.3fs' % (time.perf_counter()-t))"
    )
    try:
        resultado = subprocess.run(
            [sys.executable, "-c", codigo],
            capture_output=True,
            text=True,
            timeout=8,
            check=True,
        )
    except subprocess.TimeoutExpired as erro:
        raise RuntimeError(
            "PBKDF2 também excedeu 8 segundos no Python do runner; "
            "o problema não é exclusivo do executável empacotado."
        ) from erro
    print(resultado.stdout.strip(), flush=True)



def validar_accept_apos_resets(porta: int, processo=None, log_path=None) -> None:
    """Reproduz clientes que abortam enquanto aguardam na fila de AcceptEx."""
    for _ in range(1):
        primeiro = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        segundo = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        primeiro.settimeout(1.0)
        segundo.settimeout(1.0)
        try:
            primeiro.connect(("127.0.0.1", porta))
            segundo.connect(("127.0.0.1", porta))
            # SO_LINGER {on=1, linger=0}: fecha com RST, não com FIN.
            segundo.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("HH", 1, 0))
        except OSError:
            pass
        finally:
            segundo.close()
            primeiro.close()

    try:
        with socket.create_connection(("127.0.0.1", porta), timeout=3.0) as conexao:
            conexao.settimeout(3.0)
            conexao.sendall(
                b"GET /health HTTP/1.1\r\n"
                b"Host: 127.0.0.1\r\n"
                b"Connection: close\r\n\r\n"
            )
            partes = []
            while True:
                bloco = conexao.recv(4096)
                if not bloco:
                    break
                partes.append(bloco)
        resposta = b"".join(partes)
        cabecalho, separador, corpo = resposta.partition(b"\r\n\r\n")
        try:
            dados = json.loads(corpo.decode("utf-8")) if separador else {}
        except (UnicodeDecodeError, ValueError):
            dados = {}
        status_ok = (
            b"HTTP/1.1 200" in cabecalho or b"HTTP/1.0 200" in cabecalho
        )
        if not status_ok or dados.get("database") != "ready":
            raise RuntimeError("Resposta HTTP inválida após os resets: %r" % resposta[:500])
    except (OSError, RuntimeError) as erro:
        log = ""
        if log_path is not None and Path(log_path).is_file():
            log = Path(log_path).read_text(encoding="utf-8", errors="replace")[-7000:]
        estado_processo = processo.poll() if processo is not None else None
        raise RuntimeError(
            "O servidor não se recuperou após um par TCP com reset; "
            "processo=%r; erro=%s: %s\nLog do servidor:\n%s"
            % (estado_processo, type(erro).__name__, erro, log)
        ) from erro
    print("OK: servidor continuou atendendo após um par TCP com reset.", flush=True)



def obter_pid_servidor_mobile(log_path: Path) -> int | None:
    """Obtém o PID anunciado pela instância iniciada neste smoke test."""
    try:
        conteudo = log_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    encontrados = re.findall(
        r"processo servidor mobile iniciado; pid=(\d+); parent_pid=None;",
        conteudo,
    )
    return int(encontrados[-1]) if encontrados else None


def aguardar_porta_ativa(porta: int, timeout: float = 5.0) -> bool:
    """Confirma que a API continua ativa depois do fechamento do desktop."""
    limite = time.monotonic() + timeout
    while time.monotonic() < limite:
        try:
            with socket.create_connection(("127.0.0.1", porta), timeout=0.3):
                return True
        except OSError:
            time.sleep(0.1)
    return False


def aguardar_porta_liberada(porta: int, timeout: float = 8.0) -> bool:
    """Espera o processo servidor filho encerrar após o executável pai."""
    limite = time.monotonic() + timeout
    while time.monotonic() < limite:
        try:
            conexao = socket.create_connection(("127.0.0.1", porta), timeout=0.2)
        except OSError:
            return True
        else:
            conexao.close()
            time.sleep(0.2)
    return False


def main() -> int:
    if len(sys.argv) != 2:
        raise SystemExit("Uso: python tools/quality/smoke_test_windows_exe.py caminho\\NutriLab.exe")
    exe = Path(sys.argv[1]).resolve()
    if not exe.is_file():
        raise SystemExit(f"Executável ausente: {exe}")

    diagnosticar_esquema_sqlite()
    diagnosticar_pbkdf2_python()

    # O smoke test precisa simular abertura normal, nunca herdar flags/caminhos de testes.
    ambiente = os.environ.copy()
    for chave in ("NUTRILAB_MODO_TESTE", "NUTRILAB_DB_PATH", "NUTRILAB_DATA_DIR"):
        ambiente.pop(chave, None)
    banco_mobile_teste = None
    if ambiente.get("CI", "").lower() == "true" and ambiente.get("LOCALAPPDATA"):
        banco_mobile_teste = Path(ambiente["LOCALAPPDATA"]) / "NutriLab" / "mobile" / "mobile.db"
        for sufixo in ("", "-wal", "-shm", "-journal"):
            candidato = Path(str(banco_mobile_teste) + sufixo)
            if candidato.exists():
                candidato.unlink()
        print("Smoke test: banco mobile de CI limpo em %s." % banco_mobile_teste)
    print("Smoke test: modo de testes e caminhos de banco externos removidos do ambiente.")
    # Não alterar o Firewall do runner: netsh pode bloquear ou exigir privilégios.
    # O diagnóstico de portas abaixo coleta evidências sem modificar regras do sistema.
    processo = subprocess.Popen([str(exe)], cwd=str(exe.parent), env=ambiente)
    try:
        limite = time.monotonic() + 30
        ultima_resposta = "nenhuma tentativa HTTP concluída"
        tentativas = 0
        while time.monotonic() < limite:
            tentativas += 1
            if processo.poll() is not None:
                raise RuntimeError(f"NutriLab.exe encerrou durante a inicialização (código {processo.returncode}).")
            conexao = None
            etapa = "conexão TCP"
            try:
                conexao = socket.create_connection(("127.0.0.1", 8765), timeout=1.5)
                conexao.settimeout(1.5)
                etapa = "envio HTTP"
                conexao.sendall(
                    b"GET /health HTTP/1.1\r\n"
                    b"Host: 127.0.0.1:8765\r\n"
                    b"Accept: application/json\r\n"
                    b"Connection: close\r\n\r\n"
                )
                etapa = "leitura da resposta HTTP"
                partes = []
                while True:
                    bloco = conexao.recv(4096)
                    if not bloco:
                        break
                    partes.append(bloco)
                resposta_bruta = b"".join(partes)
                cabecalho, _, corpo = resposta_bruta.partition(b"\r\n\r\n")
                linha_status = cabecalho.split(b"\r\n", 1)[0].decode("ascii", "replace")
                campos_status = linha_status.split()
                codigo = int(campos_status[1]) if len(campos_status) > 1 else 0
                ultima_resposta = "%s: %r" % (linha_status, corpo[:300])
            except (TimeoutError, OSError, ValueError) as erro:
                ultima_resposta = "%s (%s): %s" % (etapa, type(erro).__name__, erro)
                time.sleep(.5)
                continue
            finally:
                if conexao is not None:
                    conexao.close()

            if codigo == 200:
                try:
                    dados = json.loads(corpo.decode("utf-8"))
                except (UnicodeDecodeError, ValueError):
                    dados = {}
                if dados.get("status") == "ok" and dados.get("database") == "ready":
                    validar_accept_apos_resets(8765, processo, exe.parent / "logs" / "servidor_mobile.log")
                    print("OK: NutriLab.exe permaneceu aberto e iniciou o servidor mobile saudável na porta 8765.")
                    return 0
            if codigo not in (0, 404, 503):
                raise RuntimeError(f"Servidor na porta 8765 respondeu inesperadamente: HTTP {codigo}: {corpo[:300]!r}")
            time.sleep(.5)
        pasta_logs = exe.parent / "logs"
        logs = (
            pasta_logs / "servidor_mobile.log",
            pasta_logs / "mobile_server_startup.log",
        )
        trechos = []
        for log in logs:
            if log.is_file():
                try:
                    trechos.append("--- %s ---\n%s" % (
                        log.name, log.read_text(encoding="utf-8", errors="replace")[-5000:]
                    ))
                except OSError:
                    trechos.append("--- %s ---\n(não foi possível ler o log)" % log.name)
        comandos_diagnostico = [
            ("netstat", ["netstat", "-ano", "-p", "tcp"]),
            ("processos", ["tasklist", "/fi", "imagename eq NutriLab.exe"]),
            ("portas PowerShell", [
                "powershell", "-NoProfile", "-Command",
                "Get-NetTCPConnection -LocalPort 8765 -ErrorAction SilentlyContinue | "
                "Format-Table -AutoSize | Out-String"
            ]),
        ]
        for nome, comando in comandos_diagnostico:
            try:
                resultado = subprocess.run(
                    comando, capture_output=True, text=True, timeout=8, check=False,
                )
                saida = (resultado.stdout + resultado.stderr).strip()
                if nome == "netstat":
                    saida = "\n".join(
                        linha for linha in saida.splitlines() if ":8765" in linha
                    ) or "nenhuma entrada para 8765"
                trechos.append("--- diagnóstico %s (rc=%s) ---\n%s" % (
                    nome, resultado.returncode, saida[-2500:]
                ))
            except (OSError, subprocess.SubprocessError) as erro:
                trechos.append("--- diagnóstico %s indisponível: %s ---" % (nome, erro))
        detalhe = "\n".join(trechos)
        raise RuntimeError(
            "NutriLab.exe abriu, mas o servidor mobile não respondeu em 30 segundos."
            + "\nTentativas HTTP: %d; última observação: %s" % (tentativas, ultima_resposta)
            + ("\nDiagnóstico de inicialização:\n" + detalhe if detalhe else "")
        )
    finally:
        if processo.poll() is None:
            processo.terminate()
            try:
                processo.wait(timeout=8)
            except subprocess.TimeoutExpired:
                processo.kill()
                processo.wait(timeout=5)

        # O servidor é deliberadamente independente da interface desktop.
        # Verifica essa propriedade e, em seguida, encerra somente o PID
        # publicado pela instância criada neste smoke test para liberar a porta
        # e permitir a limpeza segura do banco sintético.
        log_servidor = exe.parent / "logs" / "servidor_mobile.log"
        pid_servidor = obter_pid_servidor_mobile(log_servidor)
        if pid_servidor is not None:
            if pid_servidor == processo.pid:
                raise RuntimeError("O PID do servidor independente não pode ser o PID do desktop.")
            if not aguardar_porta_ativa(8765, timeout=5.0):
                raise RuntimeError(
                    "O servidor mobile não permaneceu ativo após o fechamento do NutriLab.exe."
                )
            try:
                os.kill(pid_servidor, signal.SIGTERM)
            except ProcessLookupError:
                pass
            except OSError as erro:
                raise RuntimeError(
                    "Não foi possível encerrar o PID do servidor criado pelo smoke test (%s): %s"
                    % (pid_servidor, erro)
                ) from erro

        if not aguardar_porta_liberada(8765, timeout=8.0):
            raise RuntimeError(
                "O servidor mobile de teste permaneceu ativo após o encerramento explícito do PID criado."
            )
        if banco_mobile_teste is not None:
            for sufixo in ("", "-wal", "-shm", "-journal"):
                candidato = Path(str(banco_mobile_teste) + sufixo)
                if candidato.exists():
                    candidato.unlink()


if __name__ == "__main__":
    raise SystemExit(main())
