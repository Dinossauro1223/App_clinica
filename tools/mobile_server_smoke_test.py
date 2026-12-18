"""Smoke test do executável standalone do servidor em ambiente de build."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mobile import servidor
from mobile_server_manager import consultar_status_servidor


def _porta_livre() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def executar(executavel: str | Path, manifesto_path: str | Path, timeout: float = 20.0) -> None:
    exe = Path(executavel).resolve()
    manifesto_arquivo = Path(manifesto_path).resolve()
    if not exe.is_file() or exe.name != "NutriLabServidor.exe":
        raise FileNotFoundError("Executável standalone ausente ou com nome inesperado: %s" % exe)
    if not manifesto_arquivo.is_file():
        raise FileNotFoundError("Manifesto standalone ausente: %s" % manifesto_arquivo)

    manifesto = json.loads(manifesto_arquivo.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(prefix="nutrilab-standalone-smoke-") as pasta:
        banco = str(Path(pasta) / "mobile.db")
        servidor.preparar_banco(banco)
        porta = _porta_livre()
        url = "http://127.0.0.1:%d" % porta
        ambiente = os.environ.copy()
        ambiente["NUTRILAB_SERVER_VERSION"] = str(manifesto["server_version"])
        ambiente["NUTRILAB_SERVER_BUILD"] = str(manifesto.get("server_build") or "unknown")

        opcoes = {
            "cwd": str(Path(pasta)),
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
            "close_fds": True,
            "env": ambiente,
        }
        if os.name == "nt":
            opcoes["creationflags"] = (
                getattr(subprocess, "CREATE_NO_WINDOW", 0)
            )
        processo = subprocess.Popen(
            [
                str(exe),
                "--porta", str(porta),
                "--db", banco,
                "--banco-preparado",
            ],
            **opcoes,
        )
        try:
            deadline = time.monotonic() + max(1.0, timeout)
            status = None
            while time.monotonic() < deadline:
                codigo = processo.poll()
                if codigo is not None:
                    raise RuntimeError(
                        "Servidor standalone encerrou antes do health-check (exit_code=%s)." % codigo
                    )
                status = consultar_status_servidor(
                    url + "/health",
                    expected_db=banco,
                    timeout=0.6,
                )
                if status.estado == "ready":
                    break
                time.sleep(0.2)
            else:
                raise TimeoutError(
                    "Servidor standalone não ficou pronto em %.1f s. Estado final: %s (%s)."
                    % (timeout, getattr(status, "estado", "desconhecido"),
                       getattr(status, "detalhe", ""))
                )

            if status.versao != manifesto["server_version"]:
                raise RuntimeError("Versão anunciada pelo executável diverge do manifesto instalado.")
            if status.build != manifesto.get("server_build"):
                raise RuntimeError("Build anunciado pelo executável diverge do manifesto instalado.")

            from urllib.request import build_opener, ProxyHandler
            opener = build_opener(ProxyHandler({}))
            with opener.open(url + "/", timeout=3) as resposta:
                pagina = resposta.read()
                if resposta.status != 200 or b"html" not in pagina[:500].lower():
                    raise RuntimeError("A página web mobile não foi servida pelo pacote standalone.")

            with opener.open(url + "/download/NutriLab-Mobile.apk", timeout=5) as resposta:
                apk = resposta.read()
                if resposta.status != 200 or len(apk) < 10_000:
                    raise RuntimeError("O APK mobile não foi servido corretamente pelo pacote standalone.")

            if processo.poll() is not None:
                raise RuntimeError("O processo standalone encerrou após responder ao health-check.")
            print(
                "Smoke test standalone OK: versão=%s build=%s porta=%d apk_bytes=%d"
                % (status.versao, status.build, porta, len(apk))
            )
        finally:
            if processo.poll() is None:
                processo.terminate()
                try:
                    processo.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    processo.kill()
                    processo.wait(timeout=5)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--executavel", required=True)
    parser.add_argument("--manifesto", required=True)
    parser.add_argument("--timeout", type=float, default=20.0)
    argumentos = parser.parse_args(argv)
    executar(argumentos.executavel, argumentos.manifesto, argumentos.timeout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
