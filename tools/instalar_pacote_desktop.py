"""Instala com segurança a pasta gerada pelo PyInstaller no Windows.

A instalação é preparada em uma pasta temporária no mesmo volume do destino.
Somente depois da cópia e da validação o diretório atual é renomeado para backup
e o novo pacote é publicado. Se a publicação falhar, o pacote anterior é
restaurado para o caminho original.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import sys
import time


class ErroInstalacao(RuntimeError):
    """Falha recuperável ou bloqueio durante a publicação do pacote."""


def _existe(caminho: Path) -> bool:
    return caminho.exists() or caminho.is_symlink()


def _remover(caminho: Path) -> None:
    if caminho.is_symlink() or caminho.is_file():
        caminho.unlink()
    elif caminho.exists():
        shutil.rmtree(caminho)


def _validar_pacote(pasta: Path) -> None:
    executavel = pasta / "NutriLab.exe"
    biblioteca = pasta / "_internal" / "python312.dll"
    ausentes = [str(p) for p in (executavel, biblioteca) if not p.is_file()]
    if ausentes:
        raise ErroInstalacao(
            "O pacote compilado está incompleto. Arquivo(s) ausente(s): "
            + ", ".join(ausentes)
        )



# O Windows Defender e outros indexadores podem manter arquivos do pacote
# abertos por alguns instantes após a cópia. Nesses casos, MoveFileEx/os.replace
# retorna WinError 5 (ou 32/33). Repetir a troca evita transformar um bloqueio
# transitório em falha de atualização.
_TENTATIVAS_RENOMEACAO = 6
_INTERVALO_RENOMEACAO_INICIAL = 0.4
_INTERVALO_RENOMEACAO_MAXIMO = 1.2


def _substituir_com_retentativas(origem: Path, destino: Path) -> None:
    """Renomeia atomicamente e repete erros de permissão/bloqueio transitórios."""
    for tentativa in range(1, _TENTATIVAS_RENOMEACAO + 1):
        try:
            os.replace(origem, destino)
            return
        except OSError as exc:
            winerror = getattr(exc, "winerror", None)
            bloqueio_transitorio = isinstance(exc, PermissionError) or winerror in (5, 32, 33)
            if not bloqueio_transitorio or tentativa >= _TENTATIVAS_RENOMEACAO:
                raise
            espera = min(
                _INTERVALO_RENOMEACAO_INICIAL * (2 ** (tentativa - 1)),
                _INTERVALO_RENOMEACAO_MAXIMO,
            )
            print(
                "AVISO: o Windows ainda está usando arquivos da instalação; "
                f"nova tentativa de publicação {tentativa + 1}/"
                f"{_TENTATIVAS_RENOMEACAO} em {espera:.1f}s. "
                f"Detalhe: {exc}"
            )
            time.sleep(espera)


def instalar_pacote(origem: str | Path, destino: str | Path) -> Path:
    """Copia, valida e publica o pacote sem destruir a versão anterior em caso de falha."""
    fonte = Path(origem).expanduser().resolve()
    saida = Path(destino).expanduser().absolute()
    pai = saida.parent
    temporaria = saida.with_name(saida.name + ".__novo")
    backup = saida.with_name(saida.name + ".__anterior")

    if not fonte.is_dir():
        raise ErroInstalacao(f"A pasta de origem da compilação não existe: {fonte}")
    if fonte == saida or fonte in saida.parents or saida in fonte.parents:
        raise ErroInstalacao("A origem e o destino da instalação não podem se sobrepor.")

    pai.mkdir(parents=True, exist_ok=True)

    # Recupera uma instalação interrompida antes de iniciar outra.
    if _existe(backup) and not _existe(saida):
        print(f"Recuperando pacote anterior de: {backup}")
        try:
            _substituir_com_retentativas(backup, saida)
        except OSError as exc:
            raise ErroInstalacao(
                f"Não foi possível recuperar a pasta anterior '{backup}': {exc}"
            ) from exc

    # Remove somente resíduos de tentativas anteriores, nunca o pacote ativo.
    try:
        if _existe(temporaria):
            _remover(temporaria)
        if _existe(backup):
            _remover(backup)
    except OSError as exc:
        raise ErroInstalacao(
            "Não foi possível limpar uma pasta temporária de instalação. "
            "Verifique se algum arquivo está aberto e consulte o log. "
            f"Detalhe: {exc}"
        ) from exc

    print(f"Copiando pacote compilado para a área temporária: {temporaria}")
    try:
        shutil.copytree(fonte, temporaria, copy_function=shutil.copy2)
        _validar_pacote(temporaria)
    except Exception:
        try:
            if _existe(temporaria):
                _remover(temporaria)
        except OSError:
            pass
        raise

    destino_anterior_existe = _existe(saida)
    if destino_anterior_existe:
        print(f"Preservando a instalação atual temporariamente: {backup}")
        try:
            _substituir_com_retentativas(saida, backup)
        except OSError as exc:
            try:
                _remover(temporaria)
            except OSError:
                pass
            raise ErroInstalacao(
                "O Windows não permitiu substituir a pasta atual do NutriLab. "
                "Feche todas as janelas do programa, verifique se o antivírus "
                "não está examinando os arquivos e execute o BAT novamente. "
                f"Detalhe do Windows: {exc}"
            ) from exc

    try:
        _substituir_com_retentativas(temporaria, saida)
    except OSError as exc:
        if destino_anterior_existe and _existe(backup):
            try:
                _substituir_com_retentativas(backup, saida)
            except OSError as erro_retorno:
                raise ErroInstalacao(
                    "A publicação do novo pacote falhou e o Windows também "
                    "impediu a restauração automática da versão anterior. "
                    f"A versão anterior foi preservada em '{backup}'. "
                    f"Falha na publicação: {exc}. Falha na restauração: {erro_retorno}"
                ) from erro_retorno
        try:
            if _existe(temporaria):
                _remover(temporaria)
        except OSError:
            pass
        raise ErroInstalacao(
            "Não foi possível publicar o novo pacote na pasta final mesmo após "
            f"{_TENTATIVAS_RENOMEACAO} tentativas. A versão anterior foi restaurada, "
            "quando existia. Feche o NutriLab e as janelas do Explorador abertas "
            "nessa pasta; aguarde a verificação do antivírus terminar e execute "
            f"o BAT novamente. Detalhe do Windows: {exc}"
        ) from exc

    _validar_pacote(saida)
    if _existe(backup):
        try:
            _remover(backup)
        except OSError as exc:
            # A instalação já está validada. Um backup residual não deve
            # converter uma atualização concluída em falso erro.
            print(
                f"AVISO: a nova instalação foi concluída, mas o backup "
                f"não pôde ser removido: {backup}. Detalhe: {exc}",
                file=sys.stderr,
            )

    print(f"Pacote instalado e validado em: {saida}")
    return saida


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Instala com segurança a saída do PyInstaller."
    )
    parser.add_argument("--origem", required=True, help="Pasta dist/NutriLab")
    parser.add_argument("--destino", required=True, help="Pasta Executavel do programa")
    args = parser.parse_args(argv)

    try:
        instalar_pacote(args.origem, args.destino)
    except (ErroInstalacao, OSError, shutil.Error) as exc:
        print(f"ERRO NA INSTALAÇÃO DO EXECUTÁVEL: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
