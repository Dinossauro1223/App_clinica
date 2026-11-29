"""Smoke test of the packaged Windows desktop executable and its embedded mobile server."""
from __future__ import annotations

import ast
import json
import os
import sqlite3
import tempfile
import subprocess
import sys
import time
from pathlib import Path
import socket



def diagnosticar_esquema_sqlite() -> None:
    """Isola o DDL do mobile no Python do runner antes de testar o executável."""
    raiz = Path(__file__).resolve().parents[1]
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


def main() -> int:
    if len(sys.argv) != 2:
        raise SystemExit("Uso: python tools/smoke_test_windows_exe.py caminho\\NutriLab.exe")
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
    # O runner Windows pode filtrar conexões recebidas pelo executável compilado.
    # Libera somente a porta TCP do smoke test para distinguir firewall de falha do listener.
    nome_regra_firewall = "NutriLab CI smoke test TCP 8765"
    regra_firewall_criada = False
    resultado_firewall = subprocess.run(
        [
            "netsh", "advfirewall", "firewall", "add", "rule",
            "name=" + nome_regra_firewall,
            "dir=in", "action=allow", "program=" + str(exe),
            "protocol=TCP", "localport=8765", "profile=any", "enable=yes",
        ],
        capture_output=True, text=True, timeout=10, check=False,
    )
    regra_firewall_criada = resultado_firewall.returncode == 0
    print(
        "Smoke test: regra temporária de firewall %s; %s"
        % ("criada" if regra_firewall_criada else "não criada",
           (resultado_firewall.stdout + resultado_firewall.stderr).strip()[-500:])
    )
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
            ("firewall", ["netsh", "advfirewall", "firewall", "show", "rule",
                          "name=" + nome_regra_firewall, "verbose"]),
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
        if banco_mobile_teste is not None:
            for sufixo in ("", "-wal", "-shm", "-journal"):
                candidato = Path(str(banco_mobile_teste) + sufixo)
                if candidato.exists():
                    candidato.unlink()
        if regra_firewall_criada:
            subprocess.run(
                ["netsh", "advfirewall", "firewall", "delete", "rule",
                 "name=" + nome_regra_firewall],
                capture_output=True, text=True, timeout=10, check=False,
            )


if __name__ == "__main__":
    raise SystemExit(main())
