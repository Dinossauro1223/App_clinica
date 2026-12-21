# -*- coding: utf-8 -*-
"""Compilação de documentos de condutas em DOCX na alta hospitalar.

PDFs podem ser convertidos para conteúdo editável ou inseridos como páginas visuais
protegidas. A seleção do modo é congelada no instante em que a conduta é aplicada.
"""
from __future__ import annotations

import csv
import io
import os
import re
import shutil
import subprocess
import tempfile
import unicodedata
import zipfile
from pathlib import Path

import condutas_paciente as cp


class ErroGeracaoDocx(ValueError):
    """Falha explícita na compilação/conversão dos anexos de condutas."""


def _slug(texto):
    normalizado = unicodedata.normalize("NFKD", str(texto or "paciente"))
    ascii_texto = "".join(c for c in normalizado if not unicodedata.combining(c))
    valor = re.sub(r"[^A-Za-z0-9]+", "_", ascii_texto).strip("_")
    return (valor[:48] or "paciente")


def _abrir_pdf_com_texto(caminho):
    try:
        import pdfplumber
        with pdfplumber.open(str(caminho)) as pdf:
            if not pdf.pages:
                raise ErroGeracaoDocx("O PDF anexado não contém páginas.")
            sem_texto = [
                pagina.page_number
                for pagina in pdf.pages
                if len((pagina.extract_text() or "").strip()) < 8
            ]
    except ErroGeracaoDocx:
        raise
    except Exception as erro:
        raise ErroGeracaoDocx(f"Não foi possível ler o PDF: {erro}") from erro
    if sem_texto:
        paginas = ", ".join(str(n) for n in sem_texto[:12])
        sufixo = "…" if len(sem_texto) > 12 else ""
        raise ErroGeracaoDocx(
            "O PDF contém página(s) sem camada de texto recuperável "
            f"({paginas}{sufixo}). Para evitar erros de OCR em informação clínica, "
            "cadastre esse documento como congelado ou gere uma versão pesquisável "
            "e revise a conversão antes de anexá-la."
        )


def _converter_pdf_editavel(caminho_pdf, caminho_docx):
    _abrir_pdf_com_texto(caminho_pdf)
    try:
        from pdf2word_pro import Config, pdf_to_docx
        configuracao = Config(
            keep_page_breaks=True,
            strip_header_footer=False,
            image_dpi=240,
            jobs=1,
        )
        resultado = pdf_to_docx(str(caminho_pdf), str(caminho_docx), configuracao)
    except ErroGeracaoDocx:
        raise
    except Exception as erro:
        raise ErroGeracaoDocx(
            "A conversão editável do PDF não foi concluída. O documento original "
            f"foi preservado; detalhe técnico: {erro}"
        ) from erro
    if not Path(caminho_docx).is_file():
        if resultado and Path(str(resultado)).is_file():
            shutil.copy2(str(resultado), caminho_docx)
        else:
            raise ErroGeracaoDocx("O conversor não produziu um arquivo DOCX.")
    try:
        with zipfile.ZipFile(caminho_docx) as pacote:
            if "word/document.xml" not in pacote.namelist():
                raise ErroGeracaoDocx("O resultado da conversão não é um DOCX válido.")
    except (OSError, zipfile.BadZipFile) as erro:
        raise ErroGeracaoDocx(f"O DOCX convertido está inválido: {erro}") from erro


def _docx_pdf_congelado(caminho_pdf):
    """Converte um PDF em páginas rasterizadas mantendo a proporção e orientação."""
    try:
        import pypdfium2 as pdfium
        from docx import Document
        from docx.enum.section import WD_SECTION
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.shared import Inches
    except ImportError as erro:
        raise ErroGeracaoDocx(f"Biblioteca necessária para congelar PDF indisponível: {erro}") from erro

    try:
        pdf = pdfium.PdfDocument(str(caminho_pdf))
    except Exception as erro:
        raise ErroGeracaoDocx(f"Não foi possível abrir o PDF para preservação visual: {erro}") from erro

    try:
        quantidade = len(pdf)
        if quantidade < 1:
            raise ErroGeracaoDocx("O PDF anexado não contém páginas.")
        if quantidade > 200:
            raise ErroGeracaoDocx(
                "O PDF tem mais de 200 páginas. Divida o material antes de anexá-lo."
            )
        documento = Document()
        for indice, pagina in enumerate(pdf):
            largura_pt, altura_pt = pagina.get_size()
            if largura_pt <= 0 or altura_pt <= 0:
                raise ErroGeracaoDocx("O PDF contém uma página com dimensões inválidas.")
            if indice:
                secao = documento.add_section(WD_SECTION.NEW_PAGE)
            else:
                secao = documento.sections[0]
            largura_in, altura_in = largura_pt / 72.0, altura_pt / 72.0
            secao.page_width = Inches(largura_in)
            secao.page_height = Inches(altura_in)
            margem = min(0.18, largura_in * 0.025, altura_in * 0.025)
            secao.left_margin = secao.right_margin = Inches(margem)
            secao.top_margin = secao.bottom_margin = Inches(margem)
            secao.header_distance = secao.footer_distance = Inches(max(0.08, margem / 2))
            area_largura = largura_in - (2 * margem)
            area_altura = altura_in - (2 * margem)
            escala = min(area_largura / largura_in, area_altura / altura_in)
            imagem = pagina.render(scale=240 / 72).to_pil()
            buffer = io.BytesIO()
            imagem.save(buffer, format="PNG", optimize=True)
            buffer.seek(0)
            paragrafo = documento.add_paragraph()
            paragrafo.alignment = WD_ALIGN_PARAGRAPH.CENTER
            paragrafo.paragraph_format.space_before = Inches(0)
            paragrafo.paragraph_format.space_after = Inches(0)
            paragrafo.paragraph_format.line_spacing = 1
            paragrafo.add_run().add_picture(
                buffer,
                width=Inches(largura_in * escala),
                height=Inches(altura_in * escala),
            )
        saida = io.BytesIO()
        documento.save(saida)
        return saida.getvalue()
    except ErroGeracaoDocx:
        raise
    except Exception as erro:
        raise ErroGeracaoDocx(f"Falha ao preservar a aparência original do PDF: {erro}") from erro
    finally:
        pdf.close()


def _docx_imagem_congelada(caminho_imagem):
    try:
        from PIL import Image
        from docx import Document
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.shared import Inches
    except ImportError as erro:
        raise ErroGeracaoDocx(f"Biblioteca necessária para inserir imagem indisponível: {erro}") from erro
    try:
        with Image.open(caminho_imagem) as imagem:
            largura_px, altura_px = imagem.size
        largura_in, altura_in = 8.27, 11.69
        if largura_px > altura_px:
            largura_in, altura_in = 11.69, 8.27
        margem = 0.25
        escala = min((largura_in - 2 * margem) / largura_px, (altura_in - 2 * margem) / altura_px)
        doc = Document()
        secao = doc.sections[0]
        secao.page_width = Inches(largura_in)
        secao.page_height = Inches(altura_in)
        secao.left_margin = secao.right_margin = Inches(margem)
        secao.top_margin = secao.bottom_margin = Inches(margem)
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.add_run().add_picture(
            str(caminho_imagem), width=Inches(largura_px * escala), height=Inches(altura_px * escala)
        )
        saida = io.BytesIO()
        doc.save(saida)
        return saida.getvalue()
    except Exception as erro:
        raise ErroGeracaoDocx(f"Não foi possível inserir a imagem congelada: {erro}") from erro


def _docx_texto_ou_csv(caminho, extensao):
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    doc = Document()
    try:
        texto = Path(caminho).read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        texto = Path(caminho).read_text(encoding="cp1252", errors="replace")
    if extensao == ".csv":
        amostra = texto[:4096]
        try:
            dialeto = csv.Sniffer().sniff(amostra, delimiters=";,\t|")
        except csv.Error:
            dialeto = csv.excel
        linhas = list(csv.reader(io.StringIO(texto), dialeto))
        if linhas:
            colunas = max(len(linha) for linha in linhas)
            tabela = doc.add_table(rows=0, cols=colunas)
            tabela.style = "Table Grid"
            for linha in linhas:
                celulas = tabela.add_row().cells
                for i, celula in enumerate(celulas):
                    celula.text = linha[i] if i < len(linha) else ""
    else:
        for linha in texto.splitlines() or [""]:
            doc.add_paragraph(linha)
    saida = io.BytesIO()
    doc.save(saida)
    return saida.getvalue()


def _converter_outros_para_pdf(caminho, diretorio):
    executavel = shutil.which("soffice") or shutil.which("libreoffice")
    if not executavel:
        raise ErroGeracaoDocx(
            f"O formato {Path(caminho).suffix.upper()} depende do LibreOffice para conversão. "
            "Instale o LibreOffice ou anexe esse material como PDF/DOCX."
        )
    try:
        proc = subprocess.run(
            [
                executavel, "--headless", "--convert-to", "pdf", "--outdir",
                str(diretorio), str(caminho),
            ],
            capture_output=True, text=True, timeout=120, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as erro:
        raise ErroGeracaoDocx(f"Não foi possível converter o anexo para PDF: {erro}") from erro
    pdf = Path(diretorio) / (Path(caminho).stem + ".pdf")
    if proc.returncode or not pdf.is_file():
        detalhe = (proc.stderr or proc.stdout or "LibreOffice não gerou o PDF.").strip()
        raise ErroGeracaoDocx(f"Falha ao preparar {Path(caminho).name}: {detalhe}")
    return pdf


def _converter_anexo(anexo, diretorio):
    nome = anexo.get("arquivo_nome_snapshot") or "documento"
    extensao = Path(nome).suffix.lower()
    modo = (anexo.get("arquivo_modo_snapshot") or "editavel").lower()
    if modo not in cp.MODOS_DOCUMENTO:
        raise ErroGeracaoDocx(f"Modo de documento desconhecido no anexo {nome!r}.")
    dados = bytes(anexo.get("arquivo_conteudo_snapshot") or b"")
    if not dados:
        raise ErroGeracaoDocx(f"O anexo {nome!r} não contém dados.")
    caminho = Path(diretorio) / f"anexo_{int(anexo['id_aplicacao'])}{extensao}"
    caminho.write_bytes(dados)

    if extensao == ".docx":
        try:
            from docx import Document
            Document(str(caminho))
            return caminho
        except Exception as erro:
            raise ErroGeracaoDocx(f"O DOCX {nome!r} está inválido ou protegido: {erro}") from erro

    if extensao == ".pdf":
        saida = Path(diretorio) / f"anexo_{int(anexo['id_aplicacao'])}.docx"
        if modo == "congelado":
            saida.write_bytes(_docx_pdf_congelado(caminho))
            return saida
        _converter_pdf_editavel(caminho, saida)
        return saida

    if extensao in {".png", ".jpg", ".jpeg"}:
        if modo != "congelado":
            raise ErroGeracaoDocx(
                f"A imagem {nome!r} não possui conteúdo textual editável. "
                "Cadastre-a como documento congelado."
            )
        saida = Path(diretorio) / f"anexo_{int(anexo['id_aplicacao'])}.docx"
        saida.write_bytes(_docx_imagem_congelada(caminho))
        return saida

    if extensao in {".txt", ".csv"}:
        return _docx_texto_ou_csv(caminho, extensao)

    pdf = _converter_outros_para_pdf(caminho, diretorio)
    saida = Path(diretorio) / f"anexo_{int(anexo['id_aplicacao'])}.docx"
    if modo == "congelado":
        saida.write_bytes(_docx_pdf_congelado(pdf))
    else:
        _converter_pdf_editavel(pdf, saida)
    return saida


def _copiar_layout_ultima_secao(destino, origem):
    """Transfere o layout da seção final do anexo para a seção final do documento mestre.

    docxcompose preserva seções intermediárias, mas não copia o sectPr final do
    documento anexado. Sem esta etapa, uma última página em paisagem ou em papel
    personalizado poderia herdar o layout do documento anterior.
    """
    from copy import deepcopy
    from docx.oxml.ns import qn

    tags_layout = {
        qn("w:pgSz"), qn("w:pgMar"), qn("w:paperSrc"),
        qn("w:pgBorders"), qn("w:lnNumType"), qn("w:cols"),
        qn("w:formProt"), qn("w:vAlign"), qn("w:noEndnote"),
        qn("w:titlePg"), qn("w:textDirection"), qn("w:bidi"),
        qn("w:rtlGutter"), qn("w:docGrid"), qn("w:printerSettings"),
    }
    origem_sectpr = origem.sections[-1]._sectPr
    destino_sectpr = destino.sections[-1]._sectPr
    for filho in list(destino_sectpr):
        if filho.tag in tags_layout:
            destino_sectpr.remove(filho)
    for filho in origem_sectpr:
        if filho.tag in tags_layout:
            destino_sectpr.append(deepcopy(filho))


def _marcar_intervalo_editavel(documento, elementos, identificador):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    body = documento.element.body
    elementos = [e for e in elementos if e.tag in {qn("w:p"), qn("w:tbl")}]
    if not elementos:
        return
    inicio = OxmlElement("w:permStart")
    inicio.set(qn("w:id"), str(identificador))
    inicio.set(qn("w:edGrp"), "everyone")
    fim = OxmlElement("w:permEnd")
    fim.set(qn("w:id"), str(identificador))
    body.insert(body.index(elementos[0]), inicio)
    body.insert(body.index(elementos[-1]) + 1, fim)


def _configurar_numero_pagina(documento, secoes_primeira_por_conduta):
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    inicios = set(secoes_primeira_por_conduta)
    for indice, secao in enumerate(documento.sections):
        tipo = secao._sectPr.find(qn("w:pgNumType"))
        if tipo is not None:
            secao._sectPr.remove(tipo)
        if indice in inicios:
            tipo = OxmlElement("w:pgNumType")
            tipo.set(qn("w:start"), "1")
            secao._sectPr.append(tipo)

        secao.footer.is_linked_to_previous = False
        paragrafo = secao.footer.paragraphs[0]
        paragrafo.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = paragrafo.add_run("Página ")
        inicio = OxmlElement("w:fldChar")
        inicio.set(qn("w:fldCharType"), "begin")
        instrucao = OxmlElement("w:instrText")
        instrucao.set(qn("xml:space"), "preserve")
        instrucao.text = " PAGE "
        separador = OxmlElement("w:fldChar")
        separador.set(qn("w:fldCharType"), "separate")
        texto = OxmlElement("w:t")
        texto.text = "1"
        fim = OxmlElement("w:fldChar")
        fim.set(qn("w:fldCharType"), "end")
        for elemento in (inicio, instrucao, separador, texto, fim):
            run._r.append(elemento)


def _proteger_congelados(documento, existem_congelados):
    if not existem_congelados:
        return
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    settings = documento.settings.element
    protecao = settings.find(qn("w:documentProtection"))
    if protecao is None:
        protecao = OxmlElement("w:documentProtection")
        settings.append(protecao)
    protecao.set(qn("w:edit"), "readOnly")
    protecao.set(qn("w:enforcement"), "1")


def gerar_docx_condutas_internacao(db_path, id_registro):
    """Devolve DOCX compilado apenas com anexos aplicados na internação atual.

    Retorno: None quando não há anexo de conduta; caso contrário, dicionário com
    nome_arquivo, conteudo, quantidade_documentos e titulos.
    """
    try:
        from docx import Document
        from docx.enum.section import WD_SECTION
        from docxcompose.composer import Composer
    except ImportError as erro:
        raise ErroGeracaoDocx(f"Bibliotecas DOCX indisponíveis: {erro}") from erro

    aplicadas = cp.listar_aplicadas_internacao_atual(db_path, id_registro)
    documentos = [item for item in aplicadas if item.get("arquivo_nome_snapshot")]
    if not documentos:
        return None

    with tempfile.TemporaryDirectory(prefix="nutrilab_condutas_") as pasta_temp:
        diretorio = Path(pasta_temp)
        preparados = []
        for item in documentos:
            anexo = cp.obter_anexo_aplicado(
                db_path, item["id_aplicacao"], id_paciente=item["id_paciente"],
            )
            anexo.update({
                "id_aplicacao": item["id_aplicacao"],
                "titulo_snapshot": item["titulo_snapshot"],
                "arquivo_modo_snapshot": item.get("arquivo_modo_snapshot") or "editavel",
            })
            preparado = _converter_anexo(anexo, diretorio)
            preparados.append((item, preparado, anexo["arquivo_modo_snapshot"]))

        mestre = None
        compositor = None
        secoes_primeira_por_conduta = []
        intervalos_editaveis = []
        for indice, (item, caminho_docx, modo) in enumerate(preparados):
            if mestre is None:
                mestre = Document(str(caminho_docx))
                compositor = Composer(mestre, preserve_styles=True)
                inicio_secao = 0
                corpo = mestre.element.body
                elementos_novos = [
                    e for e in corpo.iterchildren()
                    if e.tag in {
                        "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p",
                        "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}tbl",
                    }
                ]
            else:
                mestre.add_section(WD_SECTION.NEW_PAGE)
                corpo = mestre.element.body
                anteriores = set(corpo.iterchildren())
                inicio_secao = len(mestre.sections) - 1
                documento_origem = Document(str(caminho_docx))
                compositor.append(documento_origem)
                _copiar_layout_ultima_secao(mestre, documento_origem)
                elementos_novos = [
                    e for e in corpo.iterchildren()
                    if e not in anteriores
                    and e.tag in {
                        "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p",
                        "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}tbl",
                    }
                ]
            secoes_primeira_por_conduta.append(inicio_secao)
            if modo == "editavel":
                intervalos_editaveis.append(elementos_novos)
            if not elementos_novos:
                raise ErroGeracaoDocx(
                    f"Não foi possível delimitar o conteúdo editável da conduta "
                    f"{item.get('titulo_snapshot') or indice + 1!r}."
                )

        _configurar_numero_pagina(mestre, secoes_primeira_por_conduta)
        identificador = 1
        for elementos in intervalos_editaveis:
            _marcar_intervalo_editavel(mestre, elementos, identificador)
            identificador += 1
        _proteger_congelados(
            mestre,
            any(modo == "congelado" for _, _, modo in preparados),
        )
        propriedades = mestre.core_properties
        propriedades.title = "Documentos das condutas aplicadas na alta"
        propriedades.subject = "Compilação de anexos de condutas da internação atual"

        saida = io.BytesIO()
        mestre.save(saida)
        docx_bytes = saida.getvalue()

    nome_paciente = ""
    try:
        import mapa_db as mdb
        atual = mdb.obter_registro(
            db_path,
            str(documentos[-1].get("data_registro") or "")[:10],
            next(
                (x.get("id_leito") for x in mdb.historico_paciente(
                    db_path, id_paciente=documentos[-1]["id_paciente"]
                ) if int(x.get("id_registro") or 0) == int(id_registro)),
                None,
            ),
        )
        if atual:
            nome_paciente = atual.get("nome_paciente") or ""
    except Exception:
        nome_paciente = ""
    data = str(documentos[-1].get("data_registro") or "sem-data")
    nome = f"Condutas_{_slug(nome_paciente or 'paciente')}_{data}.docx"
    titulos = [str(item.get("titulo_snapshot") or "Conduta") for item in documentos]
    return {
        "nome_arquivo": nome,
        "conteudo": docx_bytes,
        "quantidade_documentos": len(documentos),
        "titulos": titulos,
    }


def salvar_docx_condutas(pasta_destino, compilacao, *, sufixo=None):
    """Salva o DOCX fora do bundle e usa substituição atômica para evitar arquivo parcial."""
    if not compilacao or not compilacao.get("conteudo"):
        return None
    destino_dir = Path(pasta_destino)
    destino_dir.mkdir(parents=True, exist_ok=True)
    nome = Path(compilacao.get("nome_arquivo") or "Condutas_na_alta.docx").name
    if sufixo:
        nome = f"{Path(nome).stem}_{_slug(sufixo)}.docx"
    destino = destino_dir / nome
    temporario = None
    try:
        fd, temporario = tempfile.mkstemp(prefix=".nutrilab_condutas_", suffix=".docx", dir=destino_dir)
        with os.fdopen(fd, "wb") as arquivo:
            arquivo.write(bytes(compilacao["conteudo"]))
            arquivo.flush()
            os.fsync(arquivo.fileno())
        os.replace(temporario, destino)
    except OSError as erro:
        if temporario and os.path.exists(temporario):
            try:
                os.remove(temporario)
            except OSError:
                pass
        raise ErroGeracaoDocx(f"Não foi possível gravar o DOCX em {destino_dir}: {erro}") from erro
    return str(destino)
