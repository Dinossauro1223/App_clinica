"""Empacota o executável standalone do servidor com manifesto e hashes SHA-256."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile
import zipfile
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mobile.server_metadata import SERVICE_ID, metadados_health


SCHEMA = "nutrilab.mobile-server-package"
SCHEMA_VERSION = 1
EXECUTAVEL = "NutriLabServidor.exe"


def _sha256(caminho: Path) -> str:
    digest = hashlib.sha256()
    with caminho.open("rb") as arquivo:
        for bloco in iter(lambda: arquivo.read(1024 * 1024), b""):
            digest.update(bloco)
    return digest.hexdigest()


def criar_pacote(diretorio_origem: str | Path, arquivo_saida: str | Path) -> dict:
    """Cria o ZIP do servidor sem incluir dados locais ou arquivos fora da pasta de build."""
    origem = Path(diretorio_origem).resolve()
    destino = Path(arquivo_saida).resolve()
    executavel = origem / EXECUTAVEL
    if not origem.is_dir():
        raise FileNotFoundError("Pasta do servidor compilado não encontrada: %s" % origem)
    if not executavel.is_file():
        raise FileNotFoundError("Executável do servidor ausente: %s" % executavel)

    arquivos = sorted(
        caminho for caminho in origem.rglob("*")
        if caminho.is_file() and not caminho.is_symlink()
    )
    if not arquivos:
        raise ValueError("O pacote do servidor não contém arquivos.")
    manifesto = {
        "schema": SCHEMA,
        "schema_version": SCHEMA_VERSION,
        **metadados_health(),
        "executable": EXECUTAVEL,
        "files": {
            caminho.relative_to(origem).as_posix(): _sha256(caminho)
            for caminho in arquivos
        },
    }
    destino.parent.mkdir(parents=True, exist_ok=True)
    fd, temporario_nome = tempfile.mkstemp(
        prefix=destino.stem + "-", suffix=".tmp", dir=str(destino.parent)
    )
    os.close(fd)
    temporario = Path(temporario_nome)
    try:
        with zipfile.ZipFile(
            temporario, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6
        ) as pacote:
            for caminho in arquivos:
                pacote.write(caminho, caminho.relative_to(origem).as_posix())
            pacote.writestr(
                "manifest.json",
                json.dumps(manifesto, ensure_ascii=False, indent=2).encode("utf-8"),
            )
        with zipfile.ZipFile(temporario, "r") as pacote:
            corrompido = pacote.testzip()
            if corrompido is not None:
                raise zipfile.BadZipFile("Arquivo corrompido no pacote: %s" % corrompido)
            if "manifest.json" not in pacote.namelist():
                raise zipfile.BadZipFile("Manifesto ausente no pacote do servidor.")
        os.replace(temporario, destino)
    finally:
        try:
            temporario.unlink()
        except FileNotFoundError:
            pass
    return manifesto


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origem", required=True, help="Pasta dist/NutriLabServidor")
    parser.add_argument("--saida", required=True, help="ZIP versionado do servidor")
    argumentos = parser.parse_args(argv)
    manifesto = criar_pacote(argumentos.origem, argumentos.saida)
    print(
        "Pacote do servidor criado: versão=%s build=%s arquivos=%d"
        % (
            manifesto["server_version"],
            manifesto["server_build"],
            len(manifesto["files"]),
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
