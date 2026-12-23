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

from mobile import servidor, service_control
from mobile_server_manager import consultar_status_servidor, parar_servidor_controlado


IMAGENS_ESTATICAS_MOBILE = (
    ("/static/diluicao.svg", "image/svg+xml", b"<svg"),
    ("/static/frutas.svg", "image/svg+xml", b"<svg"),
    ("/static/escala_aceitacao_alimentar.jpeg", "image/jpeg", bytes.fromhex("FFD8FF")),
    ("/static/escala_bristol.jpeg", "image/jpeg", bytes.fromhex("FFD8FF")),
    ("/static/escala_urina_armstrong.png", "image/png", bytes.fromhex("89504E470D0A1A0A")),
    ("/static/orientacoes/etapa-1-agua.png", "image/png", bytes.fromhex("89504E470D0A1A0A")),
    ("/static/orientacoes/etapa-2-adicionar-suplemento.png", "image/png", bytes.fromhex("89504E470D0A1A0A")),
    ("/static/orientacoes/etapa-3-misturar.png", "image/png", bytes.fromhex("89504E470D0A1A0A")),
)


def validar_imagens_estaticas_mobile(opener, base_url: str) -> None:
    """Confirma que o servidor standalone entrega as imagens fixas do mobile."""
    for caminho, mime, assinatura in IMAGENS_ESTATICAS_MOBILE:
        try:
            with opener.open(base_url + caminho, timeout=5) as resposta:
                dados = resposta.read()
                tipo_recebido = resposta.headers.get("Content-Type", "")
                valido = (
                    resposta.status == 200
                    and mime in tipo_recebido
                    and (assinatura in dados[:512] if mime == "image/svg+xml"
                         else dados.startswith(assinatura))
                )
        except Exception as exc:
            raise RuntimeError(
                "O servidor standalone não conseguiu servir a imagem %s." % caminho
            ) from exc
        if not valido:
            raise RuntimeError(
                "A imagem %s está ausente, inválida ou com MIME incorreto no servidor standalone."
                % caminho
            )


def _porta_livre() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def validar_interface_web_mobile(pagina: bytes, arquivo_html: str | Path | None = None) -> None:
    """Exige que o servidor empacotado entregue o HTML canônico desta compilação."""
    origem = Path(arquivo_html) if arquivo_html is not None else ROOT / "mobile" / "static" / "index.html"
    try:
        esperado = origem.read_bytes()
    except OSError as exc:
        raise RuntimeError("Não foi possível ler a interface mobile canônica: %s" % origem) from exc
    if pagina != esperado:
        raise RuntimeError(
            "O servidor mobile standalone está servindo uma interface diferente da fonte "
            "mobile/static/index.html desta compilação. O pacote não pode ser distribuído."
        )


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
                validar_interface_web_mobile(pagina)

            validar_imagens_estaticas_mobile(opener, url)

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
                resultado_parada = parar_servidor_controlado(
                    url + "/health",
                    expected_db=banco,
                    timeout=5.0,
                )
                if resultado_parada.encerrado:
                    # Uma parada autenticada pode devolver health=stopped pouco
                    # antes de o processo terminar o finally/fechar o socket.
                    try:
                        processo.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        processo.terminate()
                        try:
                            processo.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            processo.kill()
                            processo.wait(timeout=5)
                elif processo.poll() is None:
                    # O processo foi criado exclusivamente por este smoke test;
                    # uma inicialização travada precisa ser recolhida no runner.
                    processo.terminate()
                    try:
                        processo.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        processo.kill()
                        processo.wait(timeout=5)

                # Só remove o registro se o processo de teste realmente saiu e
                # o PID/token ainda forem os da instância criada nesta execução.
                if processo.poll() is not None:
                    try:
                        controle = service_control.ler_arquivo_controle(banco)
                        if controle is not None and controle["pid"] == processo.pid:
                            service_control.limpar_arquivo_controle(
                                banco, controle["pid"], controle["token"]
                            )
                    except (OSError, ValueError):
                        pass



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
