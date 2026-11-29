"""Smoke test of the packaged Windows desktop executable and its embedded mobile server."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import urlopen


def main() -> int:
    if len(sys.argv) != 2:
        raise SystemExit("Uso: python tools/smoke_test_windows_exe.py caminho\\NutriLab.exe")
    exe = Path(sys.argv[1]).resolve()
    if not exe.is_file():
        raise SystemExit(f"Executável ausente: {exe}")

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
        while time.monotonic() < limite:
            if processo.poll() is not None:
                raise RuntimeError(f"NutriLab.exe encerrou durante a inicialização (código {processo.returncode}).")
            try:
                with urlopen("http://127.0.0.1:8765/health", timeout=1.5) as resposta:
                    codigo, corpo = resposta.status, resposta.read()
            except HTTPError as erro:
                codigo, corpo = erro.code, erro.read()
            except URLError:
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
