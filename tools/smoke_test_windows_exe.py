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
from urllib.error import HTTPError, URLError
from urllib.request import urlopen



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


def main() -> int:
    if len(sys.argv) != 2:
        raise SystemExit("Uso: python tools/smoke_test_windows_exe.py caminho\\NutriLab.exe")
    exe = Path(sys.argv[1]).resolve()
    if not exe.is_file():
        raise SystemExit(f"Executável ausente: {exe}")

    diagnosticar_esquema_sqlite()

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
    processo = subprocess.Popen([str(exe)], cwd=str(exe.parent), env=ambiente)
    try:
        limite = time.monotonic() + 30
        ultima_resposta = "nenhuma tentativa HTTP concluída"
        tentativas = 0
        while time.monotonic() < limite:
            tentativas += 1
            if processo.poll() is not None:
                raise RuntimeError(f"NutriLab.exe encerrou durante a inicialização (código {processo.returncode}).")
            try:
                with urlopen("http://127.0.0.1:8765/health", timeout=1.5) as resposta:
                    codigo, corpo = resposta.status, resposta.read()
                    ultima_resposta = "HTTP %d: %r" % (codigo, corpo[:300])
            except HTTPError as erro:
                codigo, corpo = erro.code, erro.read()
                ultima_resposta = "HTTPError %d: %r" % (codigo, corpo[:300])
            except (URLError, TimeoutError, OSError) as erro:
                ultima_resposta = "%s: %s" % (type(erro).__name__, erro)
                # O servidor pode aceitar o socket antes de terminar o bootstrap do banco.
                # Timeout de leitura também é transitório: continue sondando até o limite
                # global de 30 s para então anexar os logs reais de inicialização.
                time.sleep(.5)
                continue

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
                    trechos.append("--- %s ---\\n%s" % (
                        log.name, log.read_text(encoding="utf-8", errors="replace")[-5000:]
                    ))
                except OSError:
                    trechos.append("--- %s ---\\n(não foi possível ler o log)" % log.name)
        detalhe = "\\n".join(trechos)
        raise RuntimeError(
            "NutriLab.exe abriu, mas o servidor mobile não respondeu em 30 segundos."
            + "\\nTentativas HTTP: %d; última observação: %s" % (tentativas, ultima_resposta)
            + ("\\nDiagnóstico de inicialização:\\n" + detalhe if detalhe else "")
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


if __name__ == "__main__":
    raise SystemExit(main())
