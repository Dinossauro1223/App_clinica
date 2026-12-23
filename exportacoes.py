# -*- coding: utf-8 -*-
"""Gerenciamento centralizado dos documentos exportados pelo NutriLab.

Cada função gera em uma subpasta de Exportações. O nome final é estável:
exportar novamente o mesmo documento substitui atomicamente o arquivo anterior.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Callable

import caminhos_app


CATEGORIAS_PADRAO = {
    "Mapas / Visitas nutricionais": "Mapas/Visitas nutricionais",
    "Mapas / Copeiras": "Mapas/Copeiras",
    "Almoxarifado / Movimentações": "Almoxarifado/Movimentações",
    "Almoxarifado / Análises": "Almoxarifado/Análises",
    "Fichas técnicas": "Fichas técnicas",
    "Cardápios": "Cardápios",
    "Condutas de alta": "Condutas de alta",
    "Consultas e prontuários": "Consultas e prontuários",
    "Consultas e prontuários / Anexos de condutas": "Consultas e prontuários/Anexos de condutas",
    "Fechamentos diários": "Fechamentos diários",
    "Refeições e consumo": "Refeições e consumo",
    "Backups": "Backups",
    "Outros": "Outros",
}


def raiz_exportacoes(raiz=None) -> Path:
    """Retorna a pasta raiz e garante que ela exista."""
    destino = Path(raiz) if raiz is not None else caminhos_app.diretorio_exportacoes()
    destino.mkdir(parents=True, exist_ok=True)
    return destino


def _categoria_segura(categoria) -> Path:
    original = str(categoria or "Outros").strip()
    separador_windows = chr(92)
    if original.startswith("/") or original.startswith(separador_windows) or (
        len(original) >= 2 and original[1] == ":"
    ):
        raise ValueError("Categoria de exportação precisa ser relativa à pasta Exportações.")
    texto = original.replace(separador_windows, "/")
    partes = [parte.strip() for parte in texto.split("/") if parte.strip()]
    if not partes:
        partes = ["Outros"]
    if any(parte in (".", "..") or ":" in parte or chr(0) in parte for parte in partes):
        raise ValueError("Categoria de exportação inválida.")
    return Path(*partes)

def _nome_seguro(nome_arquivo) -> str:
    original = str(nome_arquivo or "").strip()
    if (
        not original
        or original in (".", "..")
        or "\x00" in original
        or "/" in original
        or "\\" in original
        or Path(original).name != original
    ):
        raise ValueError("O nome do arquivo exportado precisa ser simples, sem caminhos.")
    return original


def _validar_xlsx(caminho) -> None:
    """Confirma que um arquivo .xlsx contém uma pasta de trabalho OOXML íntegra.

    A extensão, sozinha, não transforma um arquivo XLS antigo em XLSX. A
    validação evita gravar ou distribuir bytes de um formato incompatível com
    o nome .xlsx.
    """
    try:
        with zipfile.ZipFile(caminho, "r") as pacote:
            nomes = set(pacote.namelist())
            obrigatorios = {"[Content_Types].xml", "xl/workbook.xml"}
            ausentes = obrigatorios - nomes
            if ausentes:
                raise ValueError(
                    "Estrutura OOXML incompleta: " + ", ".join(sorted(ausentes))
                )
            corrompido = pacote.testzip()
            if corrompido:
                raise ValueError("Parte corrompida dentro da pasta de trabalho: " + corrompido)
    except (OSError, ValueError, zipfile.BadZipFile, RuntimeError) as exc:
        raise OSError(
            "O arquivo solicitado como .xlsx não é uma planilha XLSX válida. "
            "A exportação foi cancelada para impedir que um XLS antigo ou outro "
            "formato seja salvo com a extensão XLSX."
        ) from exc


def validar_xlsx(caminho) -> Path:
    """Valida publicamente um arquivo XLSX antes de registrá-lo ou abri-lo."""
    arquivo = Path(caminho)
    if arquivo.suffix.lower() != ".xlsx":
        raise ValueError("A validação XLSX exige a extensão .xlsx.")
    _validar_xlsx(arquivo)
    return arquivo


def destino_exportacao(categoria, nome_arquivo, raiz=None) -> Path:
    """Resolve o destino canônico de uma exportação."""
    base = raiz_exportacoes(raiz)
    pasta = (base / _categoria_segura(categoria)).resolve()
    if base.resolve() not in pasta.parents and pasta != base.resolve():
        raise ValueError("A categoria não pode sair da pasta Exportações.")
    pasta.mkdir(parents=True, exist_ok=True)
    destino = pasta / _nome_seguro(nome_arquivo)
    if destino.resolve().parent != pasta:
        raise ValueError("O arquivo não pode sair da pasta da categoria.")
    return destino


def gerar_exportacao(categoria, nome_arquivo, gerador: Callable[[str], object], raiz=None) -> Path:
    """Gera primeiro num temporário e substitui o destino somente após sucesso."""
    destino = destino_exportacao(categoria, nome_arquivo, raiz=raiz)
    descritor, nome_temp = tempfile.mkstemp(
        prefix="." + destino.stem + ".",
        suffix=destino.suffix or ".tmp",
        dir=str(destino.parent),
    )
    os.close(descritor)
    temporario = Path(nome_temp)
    try:
        gerador(str(temporario))
        if not temporario.is_file() or temporario.stat().st_size <= 0:
            raise OSError("O gerador não produziu um arquivo válido.")
        if destino.suffix.lower() == ".xlsx":
            _validar_xlsx(temporario)
        os.replace(temporario, destino)
        return destino
    finally:
        try:
            temporario.unlink(missing_ok=True)
        except OSError:
            pass


def registrar_exportacao(categoria, nome_arquivo, arquivo_origem, raiz=None) -> Path:
    """Registra uma exportação já criada, copiando-a com substituição atômica."""
    origem = Path(arquivo_origem)
    if not origem.is_file() or origem.stat().st_size <= 0:
        raise OSError("O arquivo de origem da exportação não existe ou está vazio.")
    destino = destino_exportacao(categoria, nome_arquivo, raiz=raiz)
    if origem.resolve() == destino.resolve():
        if destino.suffix.lower() == ".xlsx":
            _validar_xlsx(destino)
        return destino
    descritor, nome_temp = tempfile.mkstemp(
        prefix="." + destino.stem + ".",
        suffix=destino.suffix or ".tmp",
        dir=str(destino.parent),
    )
    os.close(descritor)
    temporario = Path(nome_temp)
    try:
        shutil.copy2(origem, temporario)
        if destino.suffix.lower() == ".xlsx":
            _validar_xlsx(temporario)
        os.replace(temporario, destino)
        return destino
    finally:
        try:
            temporario.unlink(missing_ok=True)
        except OSError:
            pass


def categorias_disponiveis(raiz=None) -> list[tuple[str, str]]:
    """Lista categorias conhecidas e novas subpastas criadas por módulos."""
    base = raiz_exportacoes(raiz)
    itens = dict(CATEGORIAS_PADRAO)
    for pasta in sorted((p for p in base.rglob("*") if p.is_dir()), key=lambda p: str(p).casefold()):
        try:
            tem_arquivos = any(item.is_file() and not item.is_symlink() for item in pasta.iterdir())
            tem_subpastas = any(item.is_dir() and not item.is_symlink() for item in pasta.iterdir())
        except OSError:
            continue
        # Não mostrar níveis-pai vazios (por exemplo, "Mapas") como uma
        # função selecionável; mostrar categorias finais e pastas com arquivos.
        if tem_subpastas and not tem_arquivos:
            continue
        relativo = pasta.relative_to(base).as_posix()
        rotulo = relativo.replace("/", " / ")
        itens.setdefault(rotulo, relativo)
    return sorted(itens.items(), key=lambda item: item[0].casefold())


def listar_arquivos(categoria, raiz=None) -> list[dict]:
    """Lista apenas os arquivos da subpasta selecionada, mais recentes primeiro."""
    base = raiz_exportacoes(raiz)
    pasta = (base / _categoria_segura(categoria)).resolve()
    if base.resolve() not in pasta.parents:
        raise ValueError("Categoria inválida.")
    if not pasta.is_dir():
        return []
    arquivos = []
    from datetime import datetime
    for caminho in pasta.iterdir():
        try:
            if not caminho.is_file() or caminho.is_symlink():
                continue
            info = caminho.stat()
            arquivos.append({
                "nome": caminho.name,
                "caminho": str(caminho.resolve()),
                "extensao": caminho.suffix.lower(),
                "modificado_em": datetime.fromtimestamp(info.st_mtime).strftime("%d/%m/%Y %H:%M"),
                "tamanho": info.st_size,
                "_ordenacao": info.st_mtime,
            })
        except OSError:
            continue
    arquivos.sort(key=lambda item: item["_ordenacao"], reverse=True)
    for item in arquivos:
        item.pop("_ordenacao", None)
    return arquivos


def _obter_caminho_curto_windows(caminho: str) -> str | None:
    """Obtém o nome curto 8.3 quando o volume Windows o disponibiliza."""
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        get_short_path = kernel32.GetShortPathNameW
        get_short_path.argtypes = (
            wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD,
        )
        get_short_path.restype = wintypes.DWORD
        necessario = get_short_path(caminho, None, 0)
        if not necessario:
            return None
        buffer = ctypes.create_unicode_buffer(necessario + 1)
        escrito = get_short_path(caminho, buffer, len(buffer))
        if not escrito:
            return None
        return buffer.value or None
    except (AttributeError, OSError, TypeError, ValueError):
        return None


def _caminho_curto_windows(caminho, *, resolver=None) -> str:
    """Usa o alias 8.3 para contornar limites de caminho/URI de leitores no Windows."""
    original = os.path.abspath(os.fspath(caminho))
    pasta, nome_arquivo = os.path.split(original)
    if not nome_arquivo:
        return original
    if resolver is None:
        if os.name != "nt":
            return original
        resolver = _obter_caminho_curto_windows
    try:
        # Encurta somente os diretórios. O GetShortPathNameW aplicado ao caminho
        # completo também converte a extensão .xlsx em .xls (formato 8.3), fazendo
        # o Windows abrir a planilha como um arquivo Excel antigo.
        pasta_curta = resolver(pasta)
    except (OSError, TypeError, ValueError):
        pasta_curta = None
    if pasta_curta and len(pasta_curta) < len(pasta):
        # Preserva o nome e a extensão reais do arquivo (.xlsx, .pdf etc.).
        return os.path.join(pasta_curta, nome_arquivo)
    return original


def _progid_associacao_windows(extensao: str) -> str | None:
    """Lê a associação atual do Windows sem modificar o Registro."""
    try:
        import winreg
    except ImportError:
        return None

    candidatos = (
        (
            winreg.HKEY_CURRENT_USER,
            rf"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\{extensao}\UserChoice",
            "ProgId",
        ),
        (winreg.HKEY_CLASSES_ROOT, extensao, None),
    )
    for raiz, subchave, nome_valor in candidatos:
        try:
            with winreg.OpenKey(raiz, subchave) as chave:
                valor, _tipo = winreg.QueryValueEx(chave, nome_valor)
            if isinstance(valor, str) and valor.strip():
                return valor.strip()
        except OSError:
            continue
    return None


def _executavel_excel_xlsx_windows() -> str | None:
    """Localiza o manipulador XLSX nativo do Excel, quando instalado."""
    try:
        import re
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CLASSES_ROOT,
            r"Excel.Sheet.12\shell\Open\command",
        ) as chave:
            comando, _tipo = winreg.QueryValueEx(chave, None)
    except (ImportError, OSError, TypeError, ValueError):
        return None

    texto = os.path.expandvars(str(comando or "").strip())
    correspondencia = re.match(
        r'^\s*"([^"]+?\.exe)"|^\s*([^\s"]+?\.exe)',
        texto,
        flags=re.IGNORECASE,
    )
    if not correspondencia:
        return None
    executavel = correspondencia.group(1) or correspondencia.group(2)
    return executavel if os.path.isfile(executavel) else None


def _abrir_xlsx_com_excel_compatibilidade_windows(caminho: str) -> bool:
    """Evita enviar XLSX ao ProgID legado Excel.Sheet.8 quando há handler XLSX instalado.

    O Windows guarda a associação .xlsx por usuário. Se ela estiver apontando
    para o tipo Excel 97–2003, usa-se o manipulador Excel.Sheet.12 já instalado,
    sem alterar o Registro nem a associação escolhida pelo usuário.
    """
    progid = _progid_associacao_windows(".xlsx")
    if str(progid or "").strip().casefold() != "excel.sheet.8":
        return False

    executavel = _executavel_excel_xlsx_windows()
    if not executavel:
        raise OSError(
            "O arquivo foi validado como XLSX, mas o Windows está associando "
            ".xlsx ao manipulador legado Excel.Sheet.8 (XLS 97–2003). "
            "Não foi encontrado um manipulador XLSX moderno do Excel. "
            "Altere o aplicativo padrão para arquivos .xlsx nas Configurações "
            "do Windows ou instale um leitor compatível com XLSX."
        )
    subprocess.Popen([executavel, caminho])
    return True


def abrir_arquivo(caminho) -> bool:
    """Abre documentos e valida XLSX antes de encaminhá-los ao aplicativo do sistema."""
    extensao = Path(os.fspath(caminho)).suffix.lower()
    if os.name == "nt":
        # Resolve o alias curto antes do teste de existência: caminhos com mais de
        # MAX_PATH podem falhar no is_file() quando o executável não é longPathAware.
        caminho_absoluto = os.path.abspath(os.fspath(caminho))
        caminho_sistema = _caminho_curto_windows(caminho_absoluto)
        if not os.path.isfile(caminho_sistema):
            raise FileNotFoundError("O arquivo exportado não foi encontrado.")
        if extensao == ".xlsx":
            # Nunca abrir um XLS binário com nome .xlsx nem um alias 8.3 terminado em .xls.
            if Path(caminho_sistema).suffix.lower() != ".xlsx":
                raise OSError(
                    "O caminho de abertura alterou a extensão .xlsx. "
                    "A planilha não foi encaminhada ao Windows."
                )
            _validar_xlsx(caminho_sistema)
            if _abrir_xlsx_com_excel_compatibilidade_windows(caminho_sistema):
                return True
        # ShellExecute recebe o caminho local, nunca uma URL file:// montada manualmente.
        os.startfile(caminho_sistema)
    else:
        arquivo = Path(caminho).resolve()
        if not arquivo.is_file():
            raise FileNotFoundError("O arquivo exportado não foi encontrado.")
        if extensao == ".xlsx":
            _validar_xlsx(arquivo)
        if sys.platform == "darwin":
            subprocess.Popen(["open", str(arquivo)])
        else:
            subprocess.Popen(["xdg-open", str(arquivo)])
    return True


def abrir_pasta(categoria=None, raiz=None) -> bool:
    """Abre a pasta raiz ou a categoria selecionada no gerenciador de arquivos."""
    base = raiz_exportacoes(raiz)
    pasta = base
    if categoria:
        pasta = (base / _categoria_segura(categoria)).resolve()
        if pasta == base.resolve() or base.resolve() not in pasta.parents:
            raise ValueError("Categoria inválida.")
        pasta.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        os.startfile(str(pasta))
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(pasta)])
    else:
        subprocess.Popen(["xdg-open", str(pasta)])
    return True
