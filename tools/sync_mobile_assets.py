"""Sincroniza cópias mobile a partir de imagens e dados canônicos do repositório.

Os arquivos em mobile/static mantêm seus nomes e URLs por compatibilidade com o
servidor LAN e com o APK offline. As fontes ficam em assets/ e data/references/.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import tempfile
from pathlib import Path
from typing import Iterable


PARES_ASSETS = (
    ("assets/images/diluicao_enteral/01-medir-agua.png",
     "mobile/static/orientacoes/etapa-1-agua.png"),
    ("assets/images/diluicao_enteral/02-adicionar-suplemento.png",
     "mobile/static/orientacoes/etapa-2-adicionar-suplemento.png"),
    ("assets/images/diluicao_enteral/03-misturar.png",
     "mobile/static/orientacoes/etapa-3-misturar.png"),
    ("assets/images/escalas_visita/escala_aceitacao_alimentar.jpeg",
     "mobile/static/escala_aceitacao_alimentar.jpeg"),
    ("assets/images/escalas_visita/escala_bristol.jpeg",
     "mobile/static/escala_bristol.jpeg"),
    ("assets/images/escalas_visita/escala_urina_armstrong.png",
     "mobile/static/escala_urina_armstrong.png"),
)

PARES_REFERENCIAS = (
    ("data/references/oms/oms_lms_pediatricos.csv",
     "mobile/static/oms_lms_pediatricos.csv"),
)

PARES_MOBILE = PARES_ASSETS + PARES_REFERENCIAS


def sha256(caminho: Path) -> str:
    """Calcula SHA-256 em blocos, sem carregar imagens inteiras na memória."""
    digest = hashlib.sha256()
    with caminho.open("rb") as arquivo:
        for bloco in iter(lambda: arquivo.read(1024 * 1024), b""):
            digest.update(bloco)
    return digest.hexdigest()


def verificar(raiz: Path, pares: Iterable[tuple[str, str]] = PARES_MOBILE) -> list[str]:
    """Retorna divergências sem alterar qualquer arquivo."""
    raiz = Path(raiz)
    problemas = []
    for origem_rel, destino_rel in pares:
        origem = raiz / origem_rel
        destino = raiz / destino_rel
        if not origem.is_file():
            problemas.append(f"Origem canônica ausente: {origem_rel}")
            continue
        if not destino.is_file():
            problemas.append(f"Cópia mobile ausente: {destino_rel}")
            continue
        if sha256(origem) != sha256(destino):
            problemas.append(f"Conteúdo divergente: {origem_rel} -> {destino_rel}")
    return problemas


def sincronizar(raiz: Path, pares: Iterable[tuple[str, str]] = PARES_MOBILE) -> list[str]:
    """Copia origem -> destino atomicamente; não modifica origens nem URLs mobile."""
    raiz = Path(raiz)
    problemas = []
    for origem_rel, destino_rel in pares:
        origem = raiz / origem_rel
        destino = raiz / destino_rel
        if not origem.is_file():
            problemas.append(f"Origem canônica ausente: {origem_rel}")
            continue
        if destino.is_file() and sha256(origem) == sha256(destino):
            continue
        destino.parent.mkdir(parents=True, exist_ok=True)
        temporario = None
        try:
            fd, nome_temporario = tempfile.mkstemp(
                prefix=f".{destino.name}.", suffix=".tmp", dir=str(destino.parent)
            )
            os.close(fd)
            temporario = Path(nome_temporario)
            shutil.copy2(origem, temporario)
            if sha256(origem) != sha256(temporario):
                raise OSError(f"Falha de verificação após cópia de {origem_rel}")
            os.replace(temporario, destino)
        except OSError as exc:
            problemas.append(f"Não foi possível sincronizar {destino_rel}: {exc}")
            if temporario is not None:
                try:
                    temporario.unlink()
                except OSError:
                    pass
    return problemas or verificar(raiz, pares)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    grupo = parser.add_mutually_exclusive_group()
    grupo.add_argument("--check", action="store_true", help="apenas confere existência e SHA-256 (padrão)")
    grupo.add_argument("--write", action="store_true", help="atualiza cópias mobile a partir de assets/")
    args = parser.parse_args(argv)
    raiz = Path(__file__).resolve().parents[1]
    problemas = sincronizar(raiz) if args.write else verificar(raiz)
    if problemas:
        for problema in problemas:
            print(f"[ERRO] {problema}")
        return 1
    acao = "Sincronização concluída" if args.write else "Cópias mobile conferidas"
    print(f"[OK] {acao}: {len(PARES_MOBILE)} pares de recursos; SHA-256 idênticos.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
