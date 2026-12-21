# -*- coding: utf-8 -*-
"""PDF e impressão das condutas de alta.

  * Folha do PACIENTE: só as condutas CONFIRMADAS, em linguagem leiga, compacta (A4, fonte 10).
  * Relatório do NUTRICIONISTA: visão integral (todas as condutas, com situação, texto técnico, lista de conferência,
    texto que vai ao paciente, motivo de "não se aplica" e referências ABNT). Uso interno.

Usa só as primitivas de desenho do FPDF que o mapa_export já usa (text, rect, line, get_string_width): a quebra de linha
e a paginação são feitas aqui, o que dá o mesmo resultado no fpdf real e no simulador dos testes. As fontes padrão do
PDF só aceitam latin-1; símbolos fora dele são trocados (ver _TROCAS). `fpdf` é importado só na hora de gerar.
"""
from __future__ import annotations

import ctypes
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
from ctypes import wintypes

import condutas_alta as ca

MARG = 14.0
LARG, ALT = 210.0, 297.0
Y_TOPO, Y_MAX, Y_RODAPE = 14.0, 281.0, 288.5
RECUO_ITEM = 3.8
VERDE, CINZA, PRETO, LARANJA = (27, 94, 32), (95, 95, 95), (0, 0, 0), (170, 80, 0)
# Fonte padrão do PDF. "Arial" é só um apelido antigo de "Helvetica": o fpdf2 (2.7.8 em diante) avisa que ele será removido.
FONTE = "Helvetica"

# estilo -> (estilo da fonte, tamanho em pt, altura da linha em mm)
_ESTILOS = {
    "paciente": {"titulo": ("B", 15, 7.0), "sub": ("", 9.5, 4.4), "h": ("B", 11, 5.6), "p": ("", 10, 4.5),
                 "li": ("", 10, 4.5), "nota": ("I", 8.5, 3.9)},
    "profissional": {"titulo": ("B", 14, 6.6), "sub": ("", 9, 4.0), "h": ("B", 10.5, 5.2), "p": ("", 9, 4.0),
                     "li": ("", 9, 4.0), "nota": ("I", 8, 3.6), "ref": ("", 7.5, 3.3), "rot": ("B", 9, 4.0)},
}
_TROCAS = {"\u2013": "-", "\u2014": "-", "\u2212": "-", "•": "-", "≥": ">=", "≤": "<=",
           "→": "->", "←": "<-", "…": "...", "‘": "'", "’": "'", "“": '"',
           "”": '"', " ": " ", "≈": "~", "✓": "ok", "☐": "( )", "☑": "(x)"}


def _l1(txt):
    """Texto compatível com as fontes padrão do PDF (latin-1)."""
    txt = "".join(_TROCAS.get(ch, ch) for ch in str(txt or ""))
    return txt.encode("latin-1", "replace").decode("latin-1")


class _U:
    """Uma linha já quebrada, pronta para desenhar."""
    __slots__ = ("tipo", "texto", "recuo", "marcador_x", "cor", "antes", "manter", "regua")

    def __init__(self, tipo, texto, recuo=0.0, marcador_x=None, cor=PRETO, antes=0.0, manter=0, regua=False):
        self.tipo, self.texto, self.recuo, self.marcador_x = tipo, texto, recuo, marcador_x
        self.cor, self.antes, self.manter, self.regua = cor, antes, manter, regua


def _quebrar(pdf, texto, largura):
    """Quebra por palavras (e por caracteres, se uma palavra sozinha não couber: links longos)."""
    linhas, atual = [], ""
    for palavra in str(texto).split():
        while pdf.get_string_width(palavra) > largura:           # palavra maior que a linha
            if atual:
                linhas.append(atual)
                atual = ""
            corte = len(palavra)
            while corte > 1 and pdf.get_string_width(palavra[:corte]) > largura:
                corte -= 1
            linhas.append(palavra[:corte])
            palavra = palavra[corte:]
        tentativa = palavra if not atual else atual + " " + palavra
        if pdf.get_string_width(tentativa) <= largura:
            atual = tentativa
        else:
            linhas.append(atual)
            atual = palavra
    if atual:
        linhas.append(atual)
    return linhas or [""]


# ------------------------------------------------------------------------------------------- montagem
class _Montador:
    def __init__(self, pdf, perfil):
        self.pdf, self.est, self.unidades = pdf, _ESTILOS[perfil], []
        self.larg = LARG - 2 * MARG

    def _fonte(self, tipo):
        e = self.est[tipo]
        self.pdf.set_font(FONTE, e[0], e[1])

    def paragrafo(self, texto, tipo="p", cor=PRETO, antes=0.0, item=False, recuo=0.0, manter=0):
        self._fonte(tipo)
        indent = recuo + (RECUO_ITEM if item else 0.0)
        for i, ln in enumerate(_quebrar(self.pdf, _l1(texto), self.larg - indent)):
            self.unidades.append(_U(tipo, ln, indent, recuo if (item and i == 0) else None, cor,
                                    antes if i == 0 else 0.0, manter if i == 0 else 0))

    def texto_livre(self, texto, tipo="p", cor=PRETO, antes=0.0):
        """Linhas do texto da nutricionista/catálogo: '- ' vira marcador; o resto é parágrafo."""
        primeiro = True
        for kind, ln in ca.linhas_do_texto(texto):
            self.paragrafo(ln, "li" if kind == "item" else tipo, cor, antes if primeiro else 0.6, item=kind == "item")
            primeiro = False

    def titulo(self, texto):
        self.paragrafo(texto, "titulo", VERDE)

    def cabecalho(self, texto, cor=VERDE, antes=3.0):
        self.paragrafo(texto, "h", cor, antes, manter=2)
        self.unidades[-1].regua = True

    def regua(self):
        self.unidades.append(_U("nota", "", antes=0.4, regua=True))


def _paginar(unidades, est):
    paginas, atual, y = [], [], Y_TOPO
    for i, u in enumerate(unidades):
        h = est[u.tipo][2]
        antes = u.antes if atual else 0.0
        precisa = antes + h + sum(est[v.tipo][2] for v in unidades[i + 1:i + 1 + u.manter])
        if atual and y + precisa > Y_MAX:
            paginas.append(atual)
            atual, y, antes = [], Y_TOPO + 8.0, 0.0                 # espaço do mini cabeçalho
        atual.append((u, y + antes))
        y += antes + h
    if atual:
        paginas.append(atual)
    return paginas


def _renderizar(pdf, paginas, est, titulo_curto, rodape_esq):
    total = len(paginas)
    for n, itens in enumerate(paginas, start=1):
        pdf.add_page()
        pdf.set_line_width(0.2)
        if n > 1:
            pdf.set_font(FONTE, "", 8)
            pdf.set_text_color(*CINZA)
            pdf.text(MARG, Y_TOPO + 3.2, _l1(titulo_curto))
            pdf.set_draw_color(*CINZA)
            pdf.line(MARG, Y_TOPO + 5.0, LARG - MARG, Y_TOPO + 5.0)
        for u, y in itens:
            e = est[u.tipo]
            if u.texto:
                pdf.set_font(FONTE, e[0], e[1])
                pdf.set_text_color(*u.cor)
                base = y + e[2] * 0.76
                pdf.text(MARG + u.recuo, base, u.texto)
                if u.marcador_x is not None:
                    pdf.set_fill_color(*u.cor)
                    pdf.rect(MARG + u.marcador_x + 0.4, base - 1.6, 1.0, 1.0, "F")
            if u.regua:
                pdf.set_draw_color(*VERDE)
                pdf.set_line_width(0.25)
                pdf.line(MARG, y + e[2] - 0.5, LARG - MARG, y + e[2] - 0.5)
        pdf.set_draw_color(*CINZA)
        pdf.set_line_width(0.2)
        pdf.line(MARG, Y_RODAPE - 3.6, LARG - MARG, Y_RODAPE - 3.6)
        pdf.set_font(FONTE, "", 8)
        pdf.set_text_color(*CINZA)
        pdf.text(MARG, Y_RODAPE, _l1(rodape_esq))
        pag = f"Página {n} de {total}"
        pdf.text(LARG - MARG - pdf.get_string_width(pag), Y_RODAPE, _l1(pag))


def _nova_pdf(pdf_factory):
    if pdf_factory is None:
        from fpdf import FPDF as pdf_factory
    pdf = pdf_factory(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(False)
    pdf.set_margins(MARG, MARG, MARG)
    return pdf


# ------------------------------------------------------------------------------------- conteúdo
def _linha_assinatura(modelo):
    nome, crn = (modelo.get("nutricionista") or "").strip(), (modelo.get("crn") or "").strip()
    return "Nutricionista: " + " ".join(x for x in (nome, f"({crn})" if crn else "") if x) if nome else "Nutrição"


def _montar_paciente(pdf, modelo):
    itens = [i for i in modelo["itens"] if i["estado"] == "confirmada"]
    if modelo.get("decisao_geral") == "nao_realizar_condutas":
        raise ca.ErroCondutasAlta("Não há folha de orientações: foi registrada a decisão de não realizar condutas.")
    if not itens:
        raise ca.ErroCondutasAlta("Não há condutas confirmadas para imprimir na folha do paciente.")
    m = _Montador(pdf, "paciente")
    m.titulo("Orientações de alta: nutrição")
    m.paragrafo(f"Paciente: {modelo['paciente'] or '______________________'}  |  Data: {modelo['data']}", "sub", PRETO)
    m.paragrafo("Siga estas orientações em casa. Se tiver dúvida ou notar algo diferente, procure o serviço de saúde.",
                "nota", CINZA, 0.6)
    m.regua()
    for it in itens:
        m.cabecalho(it["titulo_paciente"] or it["titulo"])
        m.texto_livre(it["texto_paciente"], "p", PRETO, 0.8)
    recado = ca.normalizar_texto(modelo.get("recado"))
    if recado:
        m.cabecalho("Recado da nutricionista")
        m.texto_livre(recado, "p", PRETO, 0.8)
    return m


def _rotulo_estado(it):
    if it["estado"] == "confirmada":
        return "CONFIRMADA" + (" (texto editado)" if it["editado"] else ""), VERDE
    if it["estado"] == "nao_se_aplica":
        return "NÃO SE APLICA", CINZA
    return "PENDENTE", LARANJA


def _montar_profissional(pdf, modelo):
    itens = modelo["itens"]
    m = _Montador(pdf, "profissional")
    m.titulo("Condutas de alta: visão do nutricionista")
    m.paragrafo("Uso interno, não entregar ao paciente. Cada conduta é uma sugestão do catálogo, só vale depois de "
                "confirmada pela nutricionista.", "nota", LARANJA)
    m.paragrafo(f"Paciente: {modelo['paciente'] or '-'}  |  Data: {modelo['data']}  |  Situação: "
                + ("entregue" if modelo.get("status") == "entregue" else "rascunho"), "sub", PRETO, 0.8)
    m.paragrafo(ca.frase_doencas_do_mapa(modelo["condicoes"], modelo.get("sem_registro", False)), "sub", PRETO)
    if modelo.get("decisao_geral") == "nao_realizar_condutas":
        responsavel = (modelo.get("nutricionista") or "não informado")
        data_decisao = (modelo.get("decisao_geral_em") or "")
        m.cabecalho("Decisão da nutricionista", LARANJA)
        m.paragrafo("Não realizar condutas de alta para este paciente.", "p", PRETO)
        m.paragrafo(f"Responsável: {responsavel}  |  Data da decisão: {data_decisao}", "sub", CINZA)
    cont = {k: sum(1 for i in itens if i["estado"] == k) for k in ("confirmada", "nao_se_aplica", "pendente")}
    m.paragrafo(f"Confirmadas: {cont['confirmada']}  |  Não se aplicam: {cont['nao_se_aplica']}  |  "
                f"Pendentes: {cont['pendente']}", "sub", PRETO)
    m.regua()
    for it in itens:
        rotulo, cor = _rotulo_estado(it)
        extra = " | catálogo atualizado depois da decisão" if it.get("catalogo_mudou") else ""
        m.cabecalho(f"[{it['codigo']}] {it['titulo']}", cor)
        m.paragrafo(f"Situação: {rotulo}{extra}", "rot", cor, 0.4)
        m.texto_livre(it["texto_profissional"], "p", PRETO, 0.8)
        if it["conferir"]:
            m.paragrafo("Conferir antes de confirmar:", "rot", PRETO, 1.0, manter=1)
            for c in it["conferir"]:
                m.paragrafo(c, "li", PRETO, 0.3, item=True)
        if it["estado"] == "confirmada":
            m.paragrafo("Texto que vai ao paciente:", "rot", PRETO, 1.0, manter=1)
            m.texto_livre(it["texto_paciente"], "li", CINZA, 0.3)
        elif it["estado"] == "nao_se_aplica":
            m.paragrafo("Motivo: " + (it["justificativa"] or "-"), "p", CINZA, 0.8)
    recado = ca.normalizar_texto(modelo.get("recado"))
    if recado:
        m.cabecalho("Recado ao paciente (vai na folha)")
        m.texto_livre(recado, "p", PRETO, 0.8)
    refs = sorted({r for it in itens for r in it["fontes"]}, key=lambda r: r.upper())
    if refs:
        m.cabecalho("Referências")
        for r in refs:
            m.paragrafo(r, "ref", PRETO, 0.9)
    if modelo.get("catalogo"):
        m.paragrafo("Catálogo de condutas: " + "; ".join(modelo["catalogo"]) + ".", "nota", CINZA, 2.0)
    return m


_PERFIS = {
    "paciente": (_montar_paciente, lambda md: "Orientações de alta - " + (md["paciente"] or "paciente"),
                 lambda md: _linha_assinatura(md)),
    "profissional": (_montar_profissional, lambda md: "Condutas de alta (uso interno) - " + (md["paciente"] or "paciente"),
                     lambda md: "Visão do nutricionista - uso interno"),
}


def _gerar(modelo, perfil, caminho=None, pdf_factory=None):
    pdf = _nova_pdf(pdf_factory)
    montar, titulo_curto, rodape = _PERFIS[perfil]
    montador = montar(pdf, modelo)
    paginas = _paginar(montador.unidades, montador.est)
    _renderizar(pdf, paginas, montador.est, titulo_curto(modelo), rodape(modelo))
    if caminho:
        pdf.output(caminho)
    return len(paginas)


def exportar_pdf_paciente(caminho, modelo, pdf_factory=None):
    """Grava a folha do paciente (só condutas confirmadas) e devolve o número de páginas."""
    return _gerar(modelo, "paciente", caminho, pdf_factory)


def exportar_pdf_profissional(caminho, modelo, pdf_factory=None):
    """Grava o relatório integral do nutricionista e devolve o número de páginas."""
    return _gerar(modelo, "profissional", caminho, pdf_factory)


def contar_paginas(modelo, perfil="paciente", pdf_factory=None):
    """Páginas que o PDF teria (sem gravar nada). Lança ErroCondutasAlta se a folha do paciente estiver vazia."""
    return _gerar(modelo, perfil, None, pdf_factory)


def nome_sugerido(modelo, perfil="paciente"):
    base = unicodedata.normalize("NFKD", modelo.get("paciente") or "paciente").encode("ascii", "ignore").decode()
    slug = re.sub(r"[^A-Za-z0-9]+", "_", base).strip("_")[:40] or "paciente"
    iso = "-".join(reversed((modelo.get("data") or "").split("/"))) or "sem-data"
    prefixo = "Orientacoes_de_alta" if perfil == "paciente" else "Condutas_de_alta_nutricionista"
    return f"{prefixo}_{slug}_{iso}.pdf"


# ------------------------------------------------------------------------------------- impressão
def _user32_windows():
    """Obtém user32 com assinaturas que preservam HWNDs de 64 bits."""
    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
    user32.ShowWindow.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = (wintypes.HWND,)
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.keybd_event.argtypes = (wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_void_p)
    user32.keybd_event.restype = None
    return user32


def _localizar_janela_pdf_windows(nome_arquivo):
    """Localiza a janela visível do leitor que abriu o PDF, sem escolher outra janela do usuário."""
    try:
        user32 = _user32_windows()
        callback_tipo = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        user32.IsWindowVisible.argtypes = (wintypes.HWND,)
        user32.IsWindowVisible.restype = wintypes.BOOL
        user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
        user32.GetWindowTextW.restype = ctypes.c_int
        user32.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
        user32.GetClassNameW.restype = ctypes.c_int
        user32.EnumWindows.argtypes = (callback_tipo, wintypes.LPARAM)
        user32.EnumWindows.restype = wintypes.BOOL
    except (AttributeError, OSError):
        return None
    alvo = os.path.basename(str(nome_arquivo)).casefold()
    stem = os.path.splitext(alvo)[0]
    encontradas = []

    def visitar(hwnd, _parametro):
        if not user32.IsWindowVisible(hwnd):
            return True
        titulo_buf = ctypes.create_unicode_buffer(1024)
        classe_buf = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, titulo_buf, len(titulo_buf))
        titulo = titulo_buf.value.strip()
        normalizado = titulo.casefold()
        if titulo and (alvo in normalizado or (stem and stem in normalizado)):
            user32.GetClassNameW(hwnd, classe_buf, len(classe_buf))
            encontradas.append((hwnd, titulo, classe_buf.value))
            return False
        return True

    callback = callback_tipo(visitar)
    user32.EnumWindows(callback, 0)
    return encontradas[0] if encontradas else None


def _acionar_atalho_impressao_windows(hwnd, classe, *, user32=None, aguardar=None):
    """Põe a janela do PDF em primeiro plano e abre a interface de impressão do leitor."""
    user32 = user32 if user32 is not None else _user32_windows()
    aguardar = aguardar or time.sleep
    try:
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        if user32.GetForegroundWindow() != hwnd and not user32.SetForegroundWindow(hwnd):
            return False
        aguardar(0.25)
        # Nunca envia Ctrl+P para a janela errada se o Windows não conceder foco.
        if user32.GetForegroundWindow() != hwnd:
            return False
        # Em Edge/Chrome, Ctrl+Shift+P abre o diálogo de impressão do sistema Windows.
        # Em leitores como Adobe Reader, Ctrl+P abre o diálogo próprio com impressora/páginas.
        teclas = [0x11]  # VK_CONTROL
        if "chrome_widgetwin" in str(classe or "").casefold():
            teclas.append(0x10)  # VK_SHIFT
        teclas.append(0x50)  # VK_P
        for tecla in teclas:
            user32.keybd_event(tecla, 0, 0, 0)
        for tecla in reversed(teclas):
            user32.keybd_event(tecla, 0, 0x0002, 0)  # KEYEVENTF_KEYUP
        return True
    except (AttributeError, OSError):
        return False


def imprimir_pdf(caminho, *, plataforma=None, startfile=None, executar=None, localizar=None,
                 localizar_janela=None, acionar_atalho=None, aguardar=None, tempo_limite=8.0):
    """Abre a janela de impressão para o usuário escolher impressora, páginas e cópias.

    Windows: abre o PDF no leitor padrão e solicita o diálogo de impressão. Para Edge/Chrome
    usa Ctrl+Shift+P (diálogo do sistema); nos outros leitores usa Ctrl+P.
    Linux/macOS: usa `lp` (CUPS) se existir; senão abre o arquivo.
    Devolve (estado, mensagem); abrir o diálogo não significa que o usuário já confirmou a impressão.
    """
    plataforma = plataforma or sys.platform
    executar = executar or subprocess.run
    localizar = localizar or shutil.which
    if not os.path.exists(caminho):
        return "erro", "O arquivo PDF não foi encontrado."
    try:
        if plataforma.startswith("win"):
            abrir = startfile or os.startfile
            abrir(caminho)  # "print" envia em silêncio à impressora padrão; não usar esse verbo.
            localizar = localizar_janela or _localizar_janela_pdf_windows
            acionar = acionar_atalho or _acionar_atalho_impressao_windows
            aguardar = aguardar or time.sleep
            limite = time.monotonic() + max(0.0, float(tempo_limite))
            janela = None
            while time.monotonic() <= limite:
                janela = localizar(os.path.basename(caminho))
                if janela:
                    hwnd, _titulo, classe = janela
                    if acionar(hwnd, classe):
                        return "dialogo", (
                            "Janela de impressão solicitada. Selecione a impressora, as páginas e as cópias, "
                            "depois confirme a impressão."
                        )
                    break
                aguardar(0.25)
            return "aberto", (
                "O PDF foi aberto no leitor padrão, mas não foi possível acionar o diálogo automaticamente. "
                "Use Ctrl+P no leitor para selecionar a impressora e as páginas."
            )
        lp = localizar("lp")
        if lp and executar([lp, caminho], capture_output=True, timeout=30).returncode == 0:
            return "impresso", "Enviado para a impressora padrão do computador."
        abridor = localizar("open" if plataforma == "darwin" else "xdg-open")
        if abridor:
            executar([abridor, caminho], capture_output=True, timeout=30)
            return "aberto", "O PDF foi aberto: use o comando de imprimir do leitor."
    except (OSError, subprocess.SubprocessError, ValueError) as erro:
        return "erro", f"Não foi possível abrir a impressão ({type(erro).__name__}). O PDF continua salvo."
    return "erro", "Nenhum programa de impressão foi encontrado. O PDF continua salvo."
