# -*- coding: utf-8 -*-
"""Leitura validada do payload reversível dos mapas XLSX do NutriLab."""
from __future__ import annotations

import json
import os
import zipfile
from datetime import datetime

FORMATO_XLSX = "nutrilab.mapa-xlsx"
VERSAO_XLSX = 1
TAMANHO_MAXIMO = 50 * 1024 * 1024
TAMANHO_DESCOMPACTADO_MAXIMO = 200 * 1024 * 1024
TAMANHO_PARTE = 30000


class ErroImportacaoXLSX(ValueError):
    """Arquivo XLSX inválido, incompatível ou inseguro para importação."""


def _validar_container(caminho):
    try:
        tamanho = os.path.getsize(caminho)
    except OSError as erro:
        raise ErroImportacaoXLSX(f"Não foi possível acessar a planilha: {erro}") from erro
    if tamanho <= 0 or tamanho > TAMANHO_MAXIMO:
        raise ErroImportacaoXLSX("O arquivo está vazio ou excede o limite de 50 MB.")
    try:
        with zipfile.ZipFile(caminho) as arquivo:
            nomes = arquivo.namelist()
            if any(nome.startswith("xl/externalLinks/") for nome in nomes):
                raise ErroImportacaoXLSX("Planilhas com vínculos externos não são aceitas.")
            if any(nome.lower().endswith("vbaproject.bin") for nome in nomes):
                raise ErroImportacaoXLSX("Planilhas com macros não são aceitas. Use o formato .xlsx sem macros.")
            total = sum(item.file_size for item in arquivo.infolist())
            if total > TAMANHO_DESCOMPACTADO_MAXIMO:
                raise ErroImportacaoXLSX("O conteúdo descompactado excede o limite de segurança.")
            if not any(nome == "xl/workbook.xml" for nome in nomes):
                raise ErroImportacaoXLSX("O arquivo não contém uma estrutura XLSX válida.")
    except zipfile.BadZipFile as erro:
        raise ErroImportacaoXLSX("O arquivo não é uma planilha XLSX válida.") from erro


def ler_pacote_xlsx(caminho):
    """Lê somente a aba técnica _NutriLab e retorna metadados + registros portáveis.

    A aba oculta é um contrato de intercâmbio, não uma barreira de segurança.
    Todos os valores são validados novamente antes de serem gravados no banco.
    """
    _validar_container(caminho)
    try:
        from openpyxl import load_workbook
        wb = load_workbook(caminho, read_only=True, data_only=False, keep_links=False)
    except Exception as erro:
        raise ErroImportacaoXLSX(f"Não foi possível interpretar a planilha: {type(erro).__name__}.") from erro
    try:
        if "_NutriLab" not in wb.sheetnames:
            raise ErroImportacaoXLSX(
                "Esta planilha não contém os dados estruturados de intercâmbio do NutriLab. "
                "Abra e exporte novamente usando uma versão compatível do programa."
            )
        ws = wb["_NutriLab"]
        if ws.sheet_state not in ("hidden", "veryHidden"):
            raise ErroImportacaoXLSX("A aba técnica do arquivo está em estado inesperado.")
        metadados = {}
        for chave, valor in ws.iter_rows(min_row=1, max_row=5, min_col=1, max_col=2, values_only=True):
            if chave:
                metadados[str(chave)] = valor
        if metadados.get("formato") != FORMATO_XLSX:
            raise ErroImportacaoXLSX("O formato desta planilha não é reconhecido pelo NutriLab.")
        if metadados.get("versao") != VERSAO_XLSX:
            raise ErroImportacaoXLSX(
                f"Versão de intercâmbio não compatível: {metadados.get('versao')!r}."
            )
        data_mapa = metadados.get("data_mapa")
        try:
            datetime.strptime(str(data_mapa), "%Y-%m-%d")
        except (TypeError, ValueError) as erro:
            raise ErroImportacaoXLSX("A data de origem do mapa é inválida.") from erro

        partes_por_registro = {}
        for linha in ws.iter_rows(min_row=8, min_col=1, max_col=4):
            if not any(celula.value is not None for celula in linha):
                continue
            if any(celula.data_type == "f" for celula in linha):
                raise ErroImportacaoXLSX("A aba técnica contém fórmulas; importe uma exportação original do NutriLab.")
            indice, parte, total, trecho = (celula.value for celula in linha)
            if not all(isinstance(v, int) and not isinstance(v, bool) for v in (indice, parte, total)):
                raise ErroImportacaoXLSX("A planilha contém índices de registros inválidos.")
            if indice < 1 or parte < 1 or total < 1 or parte > total or not isinstance(trecho, str):
                raise ErroImportacaoXLSX("A planilha contém partes de registro inválidas.")
            if len(trecho) > TAMANHO_PARTE:
                raise ErroImportacaoXLSX("Uma parte de dados excede o tamanho permitido.")
            registro = partes_por_registro.setdefault(indice, {"total": total, "partes": {}})
            if registro["total"] != total or parte in registro["partes"]:
                raise ErroImportacaoXLSX("A planilha contém partes duplicadas ou inconsistentes.")
            registro["partes"][parte] = trecho

        pacotes = []
        for indice in sorted(partes_por_registro):
            registro = partes_por_registro[indice]
            if len(registro["partes"]) != registro["total"]:
                raise ErroImportacaoXLSX(f"O registro {indice} está incompleto.")
            texto = "".join(registro["partes"][n] for n in range(1, registro["total"] + 1))
            try:
                pacote = json.loads(texto)
            except (TypeError, ValueError) as erro:
                raise ErroImportacaoXLSX(f"O registro {indice} contém JSON inválido.") from erro
            if not isinstance(pacote, dict) or pacote.get("formato") != "nutrilab.registro-leito" or pacote.get("versao") != 1:
                raise ErroImportacaoXLSX(f"O registro {indice} não usa um formato clínico compatível.")
            origem = pacote.get("origem")
            dados = pacote.get("registro")
            if not isinstance(origem, dict) or not isinstance(dados, dict):
                raise ErroImportacaoXLSX(f"O registro {indice} está incompleto.")
            campos = dados.get("campos")
            suplementos = dados.get("suplementos", [])
            if not isinstance(campos, dict) or not isinstance(suplementos, list):
                raise ErroImportacaoXLSX(f"O registro {indice} possui campos ou suplementos inválidos.")
            if not str(campos.get("nome_paciente") or "").strip():
                raise ErroImportacaoXLSX(f"O registro {indice} não possui identificação do paciente.")
            pacotes.append(pacote)

        return {
            "formato": FORMATO_XLSX,
            "versao": VERSAO_XLSX,
            "data_origem": str(data_mapa),
            "setor_origem": str(metadados.get("setor") or ""),
            "gerado_em": str(metadados.get("gerado_em") or ""),
            "registros": pacotes,
        }
    finally:
        wb.close()
