"""Resolução central dos caminhos do NutriLab.

Este módulo separa recursos somente leitura da instalação e dos dados persistentes.
Não consulta o diretório de trabalho atual (CWD) e depende somente da biblioteca padrão.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path


def esta_empacotado() -> bool:
    """Indica execução congelada (PyInstaller ou empacotador compatível)."""
    return bool(getattr(sys, "frozen", False))


def raiz_codigo() -> Path:
    """Encontra a raiz do código-fonte a partir deste módulo, sem depender do CWD.

    A procura por main.py + requirements.txt permite mover este módulo futuramente
    para um pacote interno (por exemplo, src/nutrilab/shared) sem alterar o contrato.
    """
    arquivo = Path(__file__).resolve()
    for candidato in (arquivo.parent, *arquivo.parents):
        if (candidato / "main.py").is_file() and (candidato / "requirements.txt").is_file():
            return candidato
    return arquivo.parent


def raiz_recursos() -> Path:
    """Raiz somente leitura dos recursos; em PyInstaller é _MEIPASS/_internal."""
    interna = getattr(sys, "_MEIPASS", None)
    if esta_empacotado():
        # Preserve exatamente a grafia do _MEIPASS fornecida pelo bootloader.
        # Em Windows, resolve() converte caminhos curtos 8.3 em nomes longos e
        # pode quebrar contratos que comparam/registram o caminho da instalação.
        return Path(interna) if interna else raiz_instalacao()
    return raiz_codigo()


def raiz_instalacao() -> Path:
    """Pasta do executável ou raiz do fonte; nunca confundir com _MEIPASS."""
    if esta_empacotado():
        return Path(sys.executable).resolve().parent
    return raiz_codigo()


def _juntar_relativo(base: Path, partes) -> Path:
    destino = base
    for parte in partes:
        item = Path(os.fspath(parte))
        if item.is_absolute() or ".." in item.parts:
            raise ValueError("O caminho relativo não pode ser absoluto nem subir acima da raiz.")
        destino = destino / item
    return destino


def caminho_recurso(*partes) -> Path:
    """Resolve um recurso incluído no código/pacote (assets, dados e catálogos)."""
    return _juntar_relativo(raiz_recursos(), partes)


def caminho_instalacao(*partes) -> Path:
    """Resolve um arquivo junto à instalação (sem usar a raiz interna do PyInstaller)."""
    return _juntar_relativo(raiz_instalacao(), partes)


def diretorio_logs() -> Path:
    """Cria logs ao lado da instalação, com fallback para a pasta temporária do usuário."""
    destino = caminho_instalacao("logs")
    try:
        destino.mkdir(parents=True, exist_ok=True)
        return destino
    except OSError:
        fallback = Path(tempfile.gettempdir()) / "NutriLab" / "logs"
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


_CATALOGOS_CANONICOS = {
    "condutas_internas": "data/catalogs/condutas_internas",
    "prescricoes_internas": "data/catalogs/prescricoes",
    "sintomas_internos": "data/catalogs/sintomas",
    "exames_internos": "data/catalogs/exames",
}


def caminho_catalogo(nome: str, base_dir=None) -> Path:
    """Resolve catálogos migrados, priorizando data/catalogs e mantendo fallback legado."""
    try:
        relativo = _CATALOGOS_CANONICOS[str(nome)]
    except KeyError as exc:
        raise ValueError(f"Catálogo não reconhecido: {nome!r}") from exc
    raiz = Path(base_dir) if base_dir is not None else raiz_recursos()
    canonico = _juntar_relativo(raiz, relativo.split("/"))
    legado = _juntar_relativo(raiz, (str(nome),))
    if canonico.is_dir():
        return canonico
    if legado.is_dir():
        return legado
    return canonico


_REGRAS_CATALOGOS = {"regras_exames_complementares.json": "data/rules/regras_exames_complementares.json"}

def caminho_regra_catalogo(nome: str, base_dir=None) -> Path:
    """Resolve regras versionadas, preservando instalações legadas."""
    try:
        relativo = _REGRAS_CATALOGOS[str(nome)]
    except KeyError as exc:
        raise ValueError(f"Regra de catálogo não reconhecida: {nome!r}") from exc
    raiz = Path(base_dir) if base_dir is not None else raiz_recursos()
    canonico = _juntar_relativo(raiz, relativo.split("/"))
    legado = _juntar_relativo(raiz, (str(nome),))
    if canonico.is_file(): return canonico
    if legado.is_file(): return legado
    return canonico


def diretorio_exportacoes() -> Path:
    """Pasta persistente das exportações, ao lado do executável/raiz do código.

    Em instalações sem permissão de escrita na pasta do programa, usa a pasta
    local do usuário e mantém a mesma subestrutura. O caminho efetivo é exibido
    pela tela Visão geral.
    """
    destino = caminho_instalacao("Exportações")
    try:
        destino.mkdir(parents=True, exist_ok=True)
        # Teste curto de escrita: a existência da pasta não garante permissão.
        teste = destino / ".nutrilab_write_test"
        with teste.open("w", encoding="utf-8") as arquivo:
            arquivo.write("ok")
        teste.unlink(missing_ok=True)
        return destino
    except OSError:
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        if base:
            fallback = Path(base) / "NutriLab" / "Exportações"
        else:
            fallback = Path.home() / "NutriLab" / "Exportações"
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback
