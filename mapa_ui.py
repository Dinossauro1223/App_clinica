# -*- coding: utf-8 -*-
"""Telas do Mapa Nutricional (CustomTkinter): mapa do dia, registro por leito, histórico,
leitos, suplementos (ficha técnica) e gráficos mensais.

A lógica (cálculos, banco, exportação, gráficos) fica nos módulos nutri_calculos, mapa_db,
mapa_export e mapa_graficos; aqui só há interface. mapa_export e mapa_graficos são
importados na hora de usar (openpyxl, fpdf e matplotlib não atrasam a abertura do programa).
"""
import os
import json
import sqlite3
import importlib.util
import weakref

import perf_monitor
import image_cache
from datetime import date, datetime, timedelta
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk, messagebox, filedialog, simpledialog

import customtkinter as ctk

from ui_textbox import AutoGrowTextbox
import nutri_calculos as nc
import nrs2002 as nrs
import suplementos_calculos as sc
import monitoramento_pressao as monitoramento_pa
import avaliacao_nutri as avaliacao
import mapa_db as mdb
import midias_usuario
import condutas_alta as ca
import graficos_layout as gl
import tema
import pediatria_oms as oms
import integracao_mobile as im
import ui_workers
import ui_layout
import monitoramento_enteral as monitoramento_enteral
import refeicoes_db as refeicoes_status_db
import gestao_alimentar_db as ga
import ambulatorial as amb
import evolucao_nutricional as evolucao
from ui_scroll import pixels_rolagem_mouse, rolar_canvas_em_pixels, _canvas_pode_rolar

VERDE_ESC, VERDE, VERDE_HOVER, FUNDO = tema.VERDE_ESC, tema.VERDE, tema.VERDE_HOVER, tema.FUNDO
CINZA_BTN, CINZA_HOVER = tema.SUAVE, tema.SUAVE
VERMELHO, VERMELHO_HOVER, LARANJA = tema.ERRO, tema.ERRO_HOVER, tema.LARANJA
ESTILO_TREE = "Mapa.Treeview"


def _estilo_tree():
    st = ttk.Style()
    st.configure(ESTILO_TREE, font=("Segoe UI", 10), rowheight=28)


def _btn(master, texto, comando, largura=140, cor=VERDE, hover=VERDE_HOVER, altura=tema.ALTURA_CONTROLE):
    return ctk.CTkButton(
        master, text=texto, command=comando, width=largura, height=altura,
        corner_radius=tema.RAIO_CONTROLE, fg_color=cor, hover_color=hover,
        text_color=tema.BRANCO, font=tema.fonte(12, "bold")
    )


def _organizar_botoes_responsivos(
    container, botoes, *, largura_minima=150, max_colunas=10, expandir=True,
):
    """Reorganiza ações sem deformar os botões que precisam respeitar o texto."""
    botoes = tuple(botoes)
    if not botoes:
        return

    estado = {"chave": None}

    def largura_natural(botao):
        try:
            texto = str(botao.cget("text") or "")
        except (AttributeError, tk.TclError):
            texto = ""
        # O rótulo é medido com a mesma família/tamanho usados por _btn.
        # O acréscimo cobre as margens internas do CTkButton.
        try:
            fonte = tkfont.Font(root=container, family="Segoe UI", size=12, weight="bold")
            medida = int(fonte.measure(texto))
        except (AttributeError, TypeError, ValueError, tk.TclError):
            medida = len(texto) * 7
        try:
            obter_escala = getattr(ctk, "get_widget_scaling", None)
            escala = float(obter_escala()) if callable(obter_escala) else 1.0
        except (TypeError, ValueError, RuntimeError):
            escala = 1.0
        largura_texto = int(round(medida * max(0.8, min(2.0, escala)))) + 30
        return max(largura_texto, 54)

    def colunas_por_largura(largura, larguras, espacamento):
        """Escolhe a maior grade cujas colunas naturais cabem sem uniformizar os botões."""
        limite = min(max_colunas, len(larguras))
        for quantidade in range(limite, 0, -1):
            larguras_colunas = [
                max(larguras[indice] for indice in range(coluna, len(larguras), quantidade))
                for coluna in range(quantidade)
            ]
            necessario = sum(larguras_colunas) + espacamento * quantidade
            if necessario <= largura:
                return quantidade
        return 1

    def reorganizar(evento=None):
        try:
            largura = int(getattr(evento, "width", 0) or container.winfo_width())
            if largura <= 1:
                return
            espacamento = 8
            if expandir:
                colunas = ui_layout.colunas_responsivas(
                    largura,
                    largura_minima=largura_minima,
                    espacamento=espacamento,
                    max_colunas=max_colunas,
                )
                largura_botao = ui_layout.largura_coluna_responsiva(
                    largura, colunas, espacamento=espacamento,
                    largura_minima=largura_minima,
                )
                larguras = ()
            else:
                larguras = tuple(largura_natural(botao) for botao in botoes)
                colunas = colunas_por_largura(largura, larguras, espacamento)
                largura_botao = None

            chave = (largura, colunas, largura_botao, larguras)
            if estado["chave"] == chave:
                return

            for coluna in range(max_colunas):
                ativa = coluna < colunas
                container.grid_columnconfigure(
                    coluna,
                    weight=1 if expandir and ativa else 0,
                    uniform="mapa_acoes_responsivas" if expandir and ativa else "",
                    minsize=0,
                )

            for indice, botao in enumerate(botoes):
                linha, coluna = divmod(indice, colunas)
                if expandir:
                    botao.configure(width=largura_botao, height=max(42, tema.ALTURA_CONTROLE))
                else:
                    botao.configure(width=larguras[indice])
                botao.grid(
                    row=linha, column=coluna,
                    sticky="ew" if expandir else "w",
                    padx=(4, 4), pady=(3, 3),
                )

            estado["chave"] = chave
        except (AttributeError, tk.TclError, TypeError, ValueError):
            return

    container.bind("<Configure>", reorganizar, add="+")
    try:
        container.after_idle(reorganizar)
    except (AttributeError, tk.TclError):
        pass


def _titulo(master, texto):
    return ctk.CTkLabel(master, text=texto, font=ctk.CTkFont(size=24, weight="bold"), text_color=VERDE_ESC)


def _set_entry(entry, texto):
    entry.delete(0, "end")
    if texto not in (None, ""):
        entry.insert(0, str(texto))


def _fmt(v, casas=1):
    return nc.fmt_num(v, casas, vazio="")


def registro_precisa_visita(registro):
    """Indica se faltam dados essenciais da avaliação presencial do leito."""
    if not registro:
        return False
    if registro.get("peso_kg") in (None, "") or registro.get("altura_cm") in (None, ""):
        return True
    if registro.get("fi_estado") not in ("P", "A"):
        return True
    try:
        escalas = json.loads(registro.get("escalas_visita_json") or "{}")
    except (TypeError, ValueError):
        escalas = {}
    return any(not str(escalas.get(chave) or "").strip()
               for chave in ("bristol", "urina", "aceitacao"))


def idade_aplica_curvas_oms(idade_meses):
    """A referência OMS de crescimento é apresentada somente antes dos 20 anos."""
    try:
        return 0 <= int(idade_meses) < 240
    except (TypeError, ValueError):
        return False


def status_visual_leito(registro, sincronizacao_pendente=False):
    """Leito vazio é neutro; em leitos ocupados, sincronização pendente tem prioridade."""
    if registro is None:
        return "vago"
    if sincronizacao_pendente:
        return "sync_pendente"
    return "visita" if registro_precisa_visita(registro) else "completo"


# Um único despacho global atende a roda do mouse nas sidebars ativas.
# Isso evita centenas de chamadas bind() síncronas em cada widget interno do CTk.
_FORMULARIOS_ROLAGEM = weakref.WeakSet()
_RAIZES_ROLAGEM_REGISTRADAS = weakref.WeakKeyDictionary()


def _widget_descende_de(widget, raiz):
    atual = widget
    while atual is not None:
        if atual is raiz:
            return True
        atual = getattr(atual, "master", None)
    return False


def _scrollable_ancestral(widget, raiz_formulario):
    atual = widget
    while atual is not None and atual is not raiz_formulario:
        if isinstance(atual, ctk.CTkScrollableFrame):
            return atual
        atual = getattr(atual, "master", None)
    return None


def _widget_tem_scrollable_ancestral(widget, raiz_formulario):
    return _scrollable_ancestral(widget, raiz_formulario) is not None


def _despachar_rolagem_formularios(evento):
    """Encaminha a roda somente ao formulário sob o ponteiro do mouse."""
    alvo = getattr(evento, "widget", None)
    if alvo is None:
        return None
    for formulario in tuple(_FORMULARIOS_ROLAGEM):
        try:
            if not formulario.winfo_exists():
                continue
            corpo = formulario.corpo
            canvas = formulario._canvas_form
            if not (_widget_descende_de(alvo, corpo) or _widget_descende_de(alvo, canvas)):
                continue
            # A lista interna tem prioridade enquanto ainda consegue se mover.
            # Quando chega ao início/fim, a roda continua no formulário externo.
            interno = _scrollable_ancestral(alvo, corpo)
            if interno is not None:
                pixels = pixels_rolagem_mouse(
                    getattr(evento, "delta", 0), numero=getattr(evento, "num", None)
                )
                canvas_interno = getattr(interno, "_parent_canvas", None)
                if not pixels or canvas_interno is None or _canvas_pode_rolar(
                    canvas_interno, pixels, eixo="y"
                ):
                    return None
            return formulario._rolar_canvas_formulario(evento)
        except (AttributeError, tk.TclError, TypeError):
            continue
    return None


def _registrar_rolagem_formulario(formulario):
    """Registra o formulário sem percorrer nem vincular individualmente seus filhos."""
    try:
        raiz = formulario._root()
        if raiz not in _RAIZES_ROLAGEM_REGISTRADAS:
            for sequencia in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                raiz.bind_all(sequencia, _despachar_rolagem_formularios, add="+")
            _RAIZES_ROLAGEM_REGISTRADAS[raiz] = True
        _FORMULARIOS_ROLAGEM.add(formulario)
        return True
    except (AttributeError, NotImplementedError, tk.TclError, TypeError):
        _FORMULARIOS_ROLAGEM.discard(formulario)
        return False


def _tornar_modal(janela):
    try:
        janela.lift()
        janela.focus_force()
        janela.grab_set()
    except tk.TclError:
        pass


def _agrupar_linhas_por_setor(linhas):
    """Agrupa leitos na ordem recebida, mantendo o setor como unidade visual."""
    grupos = {}
    for item in linhas or ():
        leito = item.get("leito") or {}
        setor_id = leito.get("id_setor")
        chave = ("id", str(setor_id)) if setor_id is not None else (
            "nome", str(leito.get("setor") or "Setor não identificado"),
            str(leito.get("sigla_setor") or ""), str(leito.get("grupo_setor") or "Outros")
        )
        if chave not in grupos:
            grupos[chave] = {
                "chave": str(setor_id) if setor_id is not None else "_".join(chave[1:]),
                "nome": leito.get("setor") or "Setor não identificado",
                "sigla": leito.get("sigla_setor") or "",
                "grupo": leito.get("grupo_setor") or "Outros",
                "linhas": [],
            }
        grupos[chave]["linhas"].append(item)
    return list(grupos.values())

class MapaUI:
    """Ponto de entrada usado pelo main.py: mostrar_mapa, mostrar_graficos e mostrar_suplementos."""

    def __init__(self, app, db_path, base_dir):
        self.app, self.db, self.base_dir = app, db_path, base_dir
        self.data = date.today()
        self.id_setor = None
        self.lms = None  # tabelas LMS para avaliação nutricional geral.
        for pasta in (os.path.dirname(os.path.abspath(db_path)), base_dir):
            self.lms = self.lms or nc.TabelaLMS.carregar_padrao(pasta)
        self.tabela_oms = None
        self.erro_tabela_oms = None
        for pasta in (base_dir, os.path.dirname(os.path.abspath(db_path))):
            if not pasta:
                continue
            try:
                self.tabela_oms = self.tabela_oms or oms.TabelaReferenciaOMS.carregar_padrao(pasta)
            except (OSError, ValueError, TypeError) as exc:
                self.erro_tabela_oms = str(exc)
        self._imagens = []
        self._grupos = None
        self._grupos_png = None
        self._painel = None
        self._ritmo = None
        self._status_sync_pendentes = set()
        self._sync_status_em_andamento = False
        self._sync_timer = None
        self._pagina_visivel = True
        self._arraste_leito = None
        self._formulario_edicao_ativo = None
        self._painel_resumo_edicao = None
        self._resumo_edicao_labels = {}

    # ------------------------------------------------------------------ configurações
    @property
    def criterio_idoso(self):
        return mdb.obter_config(self.db, "criterio_idoso", "lipschitz")

    @property
    def metodo_altura_idoso(self):
        return mdb.obter_config(self.db, "metodo_altura_idoso", "chumlea1985")

    @property
    def estilo_graficos(self):
        return gl.estilo_valido(mdb.obter_config(self.db, gl.CHAVE_ESTILO, gl.ESTILO_ANIMADO))

    @property
    def disposicao_graficos(self):
        """Como a tela de gráficos mostra cada grupo: lado a lado (arrastar) ou de cima para baixo."""
        return gl.disposicao_valida(mdb.obter_config(self.db, gl.CHAVE_CONFIG, gl.DISPOSICAO_LADO_A_LADO))

    @property
    def desempenho_graficos(self):
        """Quanta animação os gráficos usam: automático (padrão), completo ou econômico (sem animação)."""
        return gl.desempenho_valido(mdb.obter_config(self.db, gl.CHAVE_DESEMPENHO, gl.DESEMPENHO_AUTOMATICO))

    @property
    def ritmo_graficos(self):
        """Um só ritmo enquanto o programa está aberto: o que ele aprende sobre o computador vale para todas as telas
        de gráficos que forem abertas depois."""
        if self._ritmo is None:
            self._ritmo = gl.Ritmo.do_sistema(self.desempenho_graficos)
        return self._ritmo

    def _preparar_area(self):
        """Prepara a área sem forçar uma largura maior que a tela do usuário."""
        self.app.limpar_area_principal()
        _estilo_tree()
        return self.app.area_principal

    # =========================================================================== MAPA
    @perf_monitor.medir_funcao()
    def mostrar_mapa(self):
        area_base = self._preparar_area()
        self._area_base_mapa = area_base
        self._formulario_edicao_ativo = None
        self.setores = mdb.listar_setores(self.db)
        if self.id_setor not in [s["id_setor"] for s in self.setores]:
            self.id_setor = None

        # Cabeçalho permanente em três áreas: título à esquerda, controles no
        # centro e ações administrativas à direita. A lista rola separadamente.
        cabecalho = ctk.CTkFrame(area_base, fg_color="transparent")
        cabecalho.pack(fill="x", padx=18, pady=(3, 2))
        self._cabecalho_fixo_mapa = cabecalho

        linha_superior = ctk.CTkFrame(cabecalho, fg_color="transparent")
        linha_superior.pack(fill="x")
        self._linha_superior_cabecalho_mapa = linha_superior

        titulo_area = ctk.CTkFrame(linha_superior, fg_color="transparent")
        titulo_area.pack(side="left", fill="y", anchor="w")
        self._titulo_area_mapa = titulo_area
        ctk.CTkLabel(
            titulo_area, text="NUTRILAB  /  ASSISTÊNCIA NUTRICIONAL",
            font=ctk.CTkFont(size=9, weight="bold"), text_color=tema.VERDE,
        ).pack(anchor="w")
        _titulo(titulo_area, "Mapa Nutricional").pack(anchor="w", pady=(0, 0))
        ctk.CTkLabel(
            titulo_area, text="Acompanhamento diário dos pacientes e leitos",
            font=ctk.CTkFont(size=11), text_color=tema.SUAVE,
        ).pack(anchor="w", pady=(0, 0))

        # Mantém os cinco botões administrativos em uma coluna à direita,
        # preservando rótulos, dimensões e ordem.
        acoes_cabecalho = ctk.CTkFrame(linha_superior, fg_color="transparent")
        acoes_cabecalho.pack(side="right", anchor="e", padx=(8, 0))
        self._acoes_cabecalho_mapa = acoes_cabecalho
        botoes_cabecalho = [
            _btn(acoes_cabecalho, "+ Adicionar leitos", self._abrir_adicionar_leitos, 140, tema.VERDE_ESC, tema.VERDE_HOVER, 30),
            _btn(acoes_cabecalho, "Gerenciar setores", self._abrir_leitos, 130, tema.VERDE_ESC, tema.VERDE_HOVER, 30),
            _btn(acoes_cabecalho, "Ordem do mapa geral", self._abrir_ordem_setores, 145, CINZA_BTN, CINZA_HOVER, 30),
            _btn(acoes_cabecalho, "Configurações", self._abrir_config, 120, CINZA_BTN, CINZA_HOVER, 30),
            _btn(acoes_cabecalho, "Sincronização mobile", self._abrir_sincronizacao_mobile, 150, tema.AZUL, tema.AZUL_HOVER, 30),
        ]
        _organizar_botoes_responsivos(
            acoes_cabecalho, botoes_cabecalho,
            largura_minima=110, max_colunas=5, expandir=False,
        )

        # O cartão permanece na mesma linha do título e da coluna administrativa.
        # A área central se expande, enquanto os cinco botões ocupam a lateral direita.
        filtros = ctk.CTkFrame(
            linha_superior, fg_color=tema.BRANCO, corner_radius=10,
            border_width=1, border_color=tema.BORDA
        )
        filtros.pack(side="left", fill="both", expand=True, padx=(8, 8), pady=0)
        self._filtros_mapa = filtros
        linha_filtros = ctk.CTkFrame(filtros, fg_color="transparent")
        linha_filtros.pack(fill="x", padx=8, pady=(4, 1))
        ctk.CTkLabel(
            linha_filtros, text="PERÍODO", font=ctk.CTkFont(size=9, weight="bold"),
            text_color=tema.SUAVE
        ).pack(side="left", padx=(5, 5), pady=3)
        _btn(linha_filtros, "‹", lambda: self._mudar_dia(-1), 30, CINZA_BTN, CINZA_HOVER, 28).pack(side="left", padx=2, pady=2)
        self.e_data = ctk.CTkEntry(
            linha_filtros, width=108, justify="center", height=28,
            placeholder_text="DD/MM/AAAA"
        )
        tema.aplicar_mascara_data(self.e_data)
        self.e_data.pack(side="left", padx=3, pady=2)
        self.e_data.bind("<Return>", lambda e: self._aplicar_data())
        _btn(linha_filtros, "›", lambda: self._mudar_dia(1), 30, CINZA_BTN, CINZA_HOVER, 28).pack(side="left", padx=2, pady=2)
        _btn(linha_filtros, "Hoje", self._ir_hoje, 54, tema.VERDE_CLARO, tema.VERDE_CLARO, 28).pack(side="left", padx=(3, 10), pady=2)
        ctk.CTkFrame(linha_filtros, width=1, height=24, fg_color=tema.BORDA).pack(side="left", padx=(0, 10), pady=2)
        ctk.CTkLabel(
            linha_filtros, text="SETOR", font=ctk.CTkFont(size=9, weight="bold"),
            text_color=tema.SUAVE
        ).pack(side="left", padx=(0, 5), pady=3)
        self.cb_setor = ctk.CTkComboBox(
            linha_filtros,
            values=["Visão geral (Internos e Externos)"] + [mdb.rotulo_setor(s) for s in self.setores],
            width=235, height=28, state="readonly", command=self._trocar_setor
        )
        self.cb_setor.pack(side="left", padx=(0, 5), pady=2)
        self.cb_setor.set(next(
            (mdb.rotulo_setor(s) for s in self.setores if s["id_setor"] == self.id_setor),
            "Visão geral (Internos e Externos)"
        ))

        acoes = ctk.CTkFrame(filtros, fg_color="transparent")
        acoes.pack(fill="x", padx=4, pady=(0, 2))
        grupos_acoes = (
            (
                ("+ Preencher leito", self._editar, 136, VERDE, VERDE_HOVER),
                ("Histórico", self._historico, 84, CINZA_BTN, CINZA_HOVER),
                ("Sugestões de alta", self._condutas_alta, 120, LARANJA, tema.LARANJA),
                ("Aplicar condutas", self._aplicar_condutas_paciente, 118, tema.VERDE, tema.VERDE_HOVER),
                ("Modelos de conduta", self._gerenciar_modelos_conduta, 126, CINZA_BTN, CINZA_HOVER),
            ),
            (
                ("Copiar último mapa", self._copiar_ultimo, 126, CINZA_BTN, CINZA_HOVER),
                ("Remover", self._remover, 76, VERMELHO, VERMELHO_HOVER),
                ("Imprimir", self._abrir_impressao, 86, tema.AZUL, tema.AZUL_HOVER),
                ("PDF", self._exportar_pdf, 56, tema.AZUL, tema.AZUL_HOVER),
            ),
            (
                ("Excel · Copeiras", self._exportar_excel_copeiras, 120, tema.VERDE, tema.VERDE_HOVER),
                ("Excel · Visita", self._exportar_excel, 102, tema.AZUL, tema.AZUL_HOVER),
                ("Importar XLSX", self._importar_excel, 104, tema.VERDE_ESC, tema.VERDE_HOVER),
                ("Importar dados de teste", self._importar_exemplo_visitas, 166, CINZA_BTN, CINZA_HOVER),
            ),
        )
        linhas_acoes = []
        botoes_acoes = []
        for indice_linha, grupo in enumerate(grupos_acoes):
            linha = ctk.CTkFrame(acoes, fg_color="transparent")
            linha.pack(fill="x", pady=(0, 1 if indice_linha < 2 else 0))
            botoes_linha = [
                _btn(linha, texto, comando, largura, cor, hover, 30)
                for texto, comando, largura, cor, hover in grupo
            ]
            _organizar_botoes_responsivos(
                linha, botoes_linha,
                largura_minima=82, max_colunas=len(botoes_linha), expandir=False,
            )
            linhas_acoes.append(linha)
            botoes_acoes.extend(botoes_linha)
        self._linhas_acoes_mapa = tuple(linhas_acoes)
        self._botoes_acoes_mapa = tuple(botoes_acoes)

        # A legenda acompanha os controles, sem intervalo vazio até a lista.
        self.lbl_status_sync = ctk.CTkLabel(
            filtros,
            text="Legenda dos leitos: amarelo = atualização mobile/web pendente · verde = avaliação completa · laranja = precisa de visita.",
            text_color=tema.SUAVE, font=ctk.CTkFont(size=9), anchor="w", justify="left"
        )
        self.lbl_status_sync.pack(fill="x", padx=12, pady=(0, 4))

        # Apenas avisos, tabela e detalhes clínicos rolam; os controles permanecem fixos.
        area = ctk.CTkScrollableFrame(
            area_base, fg_color="transparent", corner_radius=0
        )
        area.pack(fill="both", expand=True)
        self._area_scroll_mapa = area

        avisos = ctk.CTkFrame(area, fg_color="transparent")
        self._avisos_mapa = avisos
        self._avisos_mapa_visivel = False
        self.lbl_aviso = ctk.CTkLabel(
            avisos, text="", text_color=LARANJA,
            font=ctk.CTkFont(size=10, weight="bold"), anchor="w"
        )
        self.lbl_aviso.pack(fill="x", anchor="w")
        self.lbl_condutas = ctk.CTkLabel(
            avisos, text="", text_color=LARANJA,
            font=ctk.CTkFont(size=10, weight="bold"), anchor="w", justify="left"
        )
        self.lbl_condutas.pack(fill="x", anchor="w")

        quadro = ctk.CTkFrame(
            area, fg_color=tema.BRANCO, corner_radius=10,
            border_width=1, border_color=tema.BORDA
        )
        quadro.pack(fill="x", padx=18, pady=(0, 5))
        cab_tabela = ctk.CTkFrame(quadro, fg_color="transparent")
        cab_tabela.pack(fill="x", padx=10, pady=(5, 1))
        linha_titulo_tabela = ctk.CTkFrame(cab_tabela, fg_color="transparent")
        linha_titulo_tabela.pack(fill="x")
        ctk.CTkLabel(
            linha_titulo_tabela, text="PACIENTES E LEITOS",
            font=ctk.CTkFont(size=10, weight="bold"), text_color=tema.VERDE_ESC,
        ).pack(side="left", anchor="w")
        ctk.CTkLabel(
            linha_titulo_tabela,
            text="Duplo clique edita · Ctrl+C copia · Ctrl+X move · Ctrl+V cola · arraste para reordenar",
            font=ctk.CTkFont(size=9), text_color=tema.SUAVE,
            anchor="e", justify="right",
        ).pack(side="right", anchor="e")
        area_tabela = ctk.CTkFrame(quadro, fg_color="transparent")
        area_tabela.pack(fill="x", expand=False, padx=8, pady=(1, 0))
        self.colunas_mapa = [
            ("leito", "Leito", 60, "center"), ("grupo", "Grupo", 85, "center"),
            ("setor", "Setor", 180, "w"), ("acomp", "Acomp.", 60, "center"),
            ("paciente", "Paciente", 220, "w"), ("idade", "Idade", 50, "center"),
            ("imc", "IMC (classificação)", 170, "w"), ("via", "Via", 70, "center"),
            ("consist", "Consistência", 85, "center"),
            ("supl", "Terapia nutricional", 210, "w"), ("fi", "Função intestinal", 110, "center"),
            ("condutas", "Condutas de alta", 120, "center"),
        ]
        colunas = self.colunas_mapa
        self._colunas_visiveis = self._carregar_colunas_visiveis()
        self.tree = ttk.Treeview(
            area_tabela, columns=[c[0] for c in colunas], show="tree headings",
            style=ESTILO_TREE, selectmode="browse", height=8
        )
        self.tree.heading("#0", text="SETOR / GRUPO")
        self.tree.column("#0", width=235, minwidth=170, stretch=True, anchor="w")
        for chave, titulo, larg, anc in colunas:
            self.tree.heading(chave, text=titulo)
            self.tree.column(chave, width=larg, anchor=anc, stretch=chave in ("paciente", "supl", "setor"))
        self._aplicar_colunas_visiveis()
        self.tree.tag_configure(
            "setor_header", background=tema.cor_atual(tema.FUNDO),
            foreground=tema.cor_atual(tema.VERDE_ESC), font=("Segoe UI", 9, "bold")
        )
        self.tree.tag_configure("vago", foreground=tema.cor_atual(tema.SUAVE))
        self.tree.tag_configure("condpend", font=("Segoe UI", 9, "bold"))
        self.tree.tag_configure(
            "sync_pendente", background=tema.cor_atual(tema.STATUS_SYNC_PENDENTE),
            foreground=tema.cor_atual(tema.STATUS_SYNC_PENDENTE_TEXTO)
        )
        self.tree.tag_configure(
            "completo", background=tema.cor_atual(tema.STATUS_COMPLETO),
            foreground=tema.cor_atual(tema.STATUS_COMPLETO_TEXTO)
        )
        self.tree.tag_configure(
            "visita", background=tema.cor_atual(tema.STATUS_VISITA),
            foreground=tema.cor_atual(tema.STATUS_VISITA_TEXTO)
        )
        rolagem_x = ttk.Scrollbar(area_tabela, orient="horizontal", command=self.tree.xview)
        self.tree.configure(xscrollcommand=rolagem_x.set)
        self.tree.pack(side="top", fill="x", expand=False)
        rolagem_x.pack(side="bottom", fill="x")
        self.tree.bind("<ButtonPress-1>", self._iniciar_arraste_leito, add="+")
        self.tree.bind("<B1-Motion>", self._mover_arraste_leito, add="+")
        self.tree.bind("<ButtonRelease-1>", self._finalizar_arraste_leito, add="+")
        self.tree.bind("<Double-1>", self._duplo_clique_leito)
        self.tree.bind("<Button-3>", self._menu_contextual_leito, add="+")
        self.tree.bind("<Return>", self._atalho_editar)
        self.tree.bind("<F2>", self._atalho_editar)
        self.tree.bind("<Control-h>", self._atalho_historico)
        self.tree.bind("<Control-H>", self._atalho_historico)
        self.tree.bind("<Control-c>", self._atalho_copiar_leito)
        self.tree.bind("<Control-C>", self._atalho_copiar_leito)
        self.tree.bind("<Control-x>", self._atalho_mover_leito)
        self.tree.bind("<Control-X>", self._atalho_mover_leito)
        self.tree.bind("<Control-v>", self._atalho_colar_leito)
        self.tree.bind("<Control-V>", self._atalho_colar_leito)
        self.tree.bind("<<TreeviewSelect>>", self._atualizar_detalhes)
        self.tree.bind("<<TreeviewOpen>>", self._agendar_ajuste_altura_treeview, add="+")
        self.tree.bind("<<TreeviewClose>>", self._agendar_ajuste_altura_treeview, add="+")

        # O resumo clínico continua acessível, mas acompanha a lista na rolagem da página.
        self.painel_detalhes = ctk.CTkFrame(quadro, fg_color=tema.FUNDO, corner_radius=8)
        self.painel_detalhes.pack(fill="x", padx=8, pady=(2, 4))
        self.lbl_detalhe_identificacao = ctk.CTkLabel(
            self.painel_detalhes,
            text="Selecione um paciente para ver o resumo clínico completo.",
            anchor="w", justify="left", wraplength=1100,
            text_color=tema.TEXTO, font=ctk.CTkFont(size=9, weight="bold")
        )
        self.lbl_detalhe_identificacao.pack(fill="x", padx=8, pady=(4, 2))
        grade_detalhes = ctk.CTkFrame(self.painel_detalhes, fg_color="transparent")
        grade_detalhes.pack(fill="x", padx=4, pady=(0, 3))
        self.lbl_detalhe_antropometria = ctk.CTkLabel(
            grade_detalhes, text="", anchor="nw", justify="left", wraplength=540,
            text_color=tema.TEXTO, font=ctk.CTkFont(size=9)
        )
        self.lbl_detalhe_antropometria.grid(row=0, column=0, sticky="nsew", padx=4, pady=2)
        self.lbl_detalhe_terapia = ctk.CTkLabel(
            grade_detalhes, text="", anchor="nw", justify="left", wraplength=540,
            text_color=tema.TEXTO, font=ctk.CTkFont(size=9)
        )
        self.lbl_detalhe_terapia.grid(row=0, column=1, sticky="nsew", padx=4, pady=2)
        self.lbl_detalhe_intestinal = ctk.CTkLabel(
            grade_detalhes, text="", anchor="nw", justify="left", wraplength=540,
            text_color=tema.TEXTO, font=ctk.CTkFont(size=9)
        )
        self.lbl_detalhe_intestinal.grid(row=1, column=0, sticky="nsew", padx=4, pady=2)
        self.lbl_detalhe_preferencias = ctk.CTkLabel(
            grade_detalhes, text="", anchor="nw", justify="left", wraplength=540,
            text_color=tema.TEXTO, font=ctk.CTkFont(size=9)
        )
        self.lbl_detalhe_preferencias.grid(row=1, column=1, sticky="nsew", padx=4, pady=2)
        configurar_colunas = getattr(grade_detalhes, "grid_columnconfigure", None)
        if callable(configurar_colunas):
            configurar_colunas(0, weight=1)
            configurar_colunas(1, weight=1)

        self.lbl_resumo = ctk.CTkLabel(
            area, text="", font=ctk.CTkFont(size=10, weight="bold"),
            text_color=tema.TEXTO
        )
        self.lbl_resumo.pack(fill="x", padx=22, pady=(0, 5), anchor="w")
        self._recarregar()
        self._montar_painel_resumo_edicao(area_base)

    def _carregar_colunas_visiveis(self):
        """Preferência persistida; Grupo fica oculto inicialmente porque Leito + Setor identificam o local."""
        padrao = [c[0] for c in self.colunas_mapa if c[0] != "grupo"]
        try:
            salvo = json.loads(mdb.obter_config(self.db, "mapa_colunas_visiveis", json.dumps(padrao)))
            validas = {c[0] for c in self.colunas_mapa}
            resultado = [c for c in salvo if c in validas]
            return resultado or padrao
        except (TypeError, ValueError):
            return padrao

    def _aplicar_colunas_visiveis(self):
        """Atualiza a visualização sem remover os dados das linhas."""
        if not hasattr(self, "tree"):
            return
        self.tree.configure(displaycolumns=self._colunas_visiveis)

    def _menu_colunas(self):
        menu = tk.Menu(self.tree, tearoff=False)
        variaveis = {}
        for chave, titulo, _larg, _anc in self.colunas_mapa:
            var = tk.BooleanVar(value=chave in self._colunas_visiveis)
            variaveis[chave] = var
            menu.add_checkbutton(label=titulo, variable=var,
                                 command=lambda: self._salvar_colunas_visiveis(variaveis))
        menu.add_separator()
        menu.add_command(label="Restaurar padrão", command=self._restaurar_colunas_padrao)
        try:
            menu.tk_popup(self.winfo_pointerx(), self.winfo_pointery())
        finally:
            menu.grab_release()

    def _salvar_colunas_visiveis(self, variaveis):
        escolhidas = [c[0] for c in self.colunas_mapa if variaveis[c[0]].get()]
        if not escolhidas:
            messagebox.showinfo("Colunas", "Mantenha ao menos uma coluna visível.")
            return
        self._colunas_visiveis = escolhidas
        mdb.salvar_config(self.db, "mapa_colunas_visiveis", json.dumps(escolhidas, ensure_ascii=False))
        self._aplicar_colunas_visiveis()

    def _restaurar_colunas_padrao(self):
        self._colunas_visiveis = [c[0] for c in self.colunas_mapa if c[0] != "grupo"]
        mdb.salvar_config(self.db, "mapa_colunas_visiveis", json.dumps(self._colunas_visiveis))
        self._aplicar_colunas_visiveis()

    def _iniciar_arraste_leito(self, evento):
        """Inicia o gesto apenas sobre uma linha de leito, nunca sobre o cabeçalho do setor."""
        try:
            iid = self.tree.identify_row(evento.y)
            pai = self.tree.parent(iid) if iid else ""
        except (AttributeError, tk.TclError):
            self._arraste_leito = None
            return
        if not iid or not pai:
            self._arraste_leito = None
            return
        self._arraste_leito = {"iid": str(iid), "pai": str(pai), "y": int(evento.y), "moveu": False}

    def _mover_arraste_leito(self, evento):
        """Marca o gesto como arraste após sair da tolerância de um clique simples."""
        estado = self._arraste_leito
        if estado and abs(int(evento.y) - estado["y"]) >= 6:
            estado["moveu"] = True

    def _finalizar_arraste_leito(self, evento):
        """Solta o leito acima/abaixo de outro, persistindo a ordem apenas no mesmo setor."""
        estado, self._arraste_leito = self._arraste_leito, None
        if not estado or not estado.get("moveu"):
            return
        try:
            destino_iid = self.tree.identify_row(evento.y)
            pai_destino = self.tree.parent(destino_iid) if destino_iid else ""
            caixa = self.tree.bbox(destino_iid) if destino_iid else ()
        except (AttributeError, tk.TclError):
            return
        origem_iid = estado["iid"]
        if (not destino_iid or not pai_destino or str(pai_destino) != estado["pai"]
                or str(destino_iid) == origem_iid or len(caixa) < 4):
            return
        por_id = {str(item["leito"]["id_leito"]): item for item in self.linhas}
        origem, destino = por_id.get(origem_iid), por_id.get(str(destino_iid))
        if not origem or not destino:
            return
        setor_id = origem["leito"].get("id_setor")
        if (setor_id is None or str(setor_id) != str(destino["leito"].get("id_setor"))
                or origem["leito"].get("ativo", 1) != 1 or destino["leito"].get("ativo", 1) != 1):
            return
        ids = [
            str(item["leito"]["id_leito"]) for item in self.linhas
            if str(item["leito"].get("id_setor")) == str(setor_id)
            and item["leito"].get("ativo", 1) == 1
        ]
        if origem_iid not in ids or str(destino_iid) not in ids:
            return
        ids.remove(origem_iid)
        indice = ids.index(str(destino_iid))
        abaixo = int(evento.y) >= int(caixa[1]) + int(caixa[3]) // 2
        ids.insert(indice + (1 if abaixo else 0), origem_iid)
        try:
            mdb.reordenar_leitos(self.db, setor_id, ids)
        except (ValueError, sqlite3.Error) as erro:
            messagebox.showwarning("Ordem dos leitos", str(erro), parent=self.app)
            return
        self._recarregar()
        try:
            self.tree.selection_set(origem_iid)
            self.tree.focus(origem_iid)
        except (AttributeError, tk.TclError):
            pass
        return "break"

    def _duplo_clique_leito(self, evento):
        """Seleciona a linha sob o ponteiro antes de abrir o formulário correspondente."""
        iid = self.tree.identify_row(evento.y)
        if not iid or not self.tree.parent(iid):
            return "break"
        self.tree.selection_set(iid)
        self.tree.focus(iid)
        self._editar(id_leito=iid)
        return "break"

    def _trocar_setor(self, nome):
        self.id_setor = next((s["id_setor"] for s in self.setores if mdb.rotulo_setor(s) == nome), None)
        self._recarregar()

    def _mudar_dia(self, delta):
        self.data += timedelta(days=delta)
        self._recarregar()

    def _ir_hoje(self):
        self.data = date.today()
        self._recarregar()

    def _aplicar_data(self):
        try:
            self.data = datetime.strptime(self.e_data.get().strip(), "%d/%m/%Y").date()
        except ValueError:
            messagebox.showwarning("Data inválida", "Use o formato DD/MM/AAAA.")
        self._recarregar()

    def _recarregar(self):
        _set_entry(self.e_data, self.data.strftime("%d/%m/%Y"))
        hoje = date.today()
        if self.data == hoje:
            self.lbl_aviso.configure(text="")
        else:
            rel = "dia anterior" if self.data < hoje else "dia futuro"
            self.lbl_aviso.configure(text=f"Você está no mapa de {self.data.strftime('%d/%m/%Y')} ({rel}). "
                                          "As alterações ficam gravadas nessa data.")
        data_sync = self.data.isoformat()
        if getattr(self, "_sync_status_data", None) != data_sync:
            self._status_sync_pendentes = set()
            self._sync_status_data = data_sync
        self.linhas = mdb.mapa_do_dia(self.db, data_sync, self.id_setor)
        resumo = self._resumo_condutas()
        # Cada setor funciona como um grupo recolhível, semelhante aos cartões do mobile.
        def todos_ids(pai=""):
            encontrados = []
            for iid in self.tree.get_children(pai):
                encontrados.append(iid)
                encontrados.extend(todos_ids(iid))
            return encontrados

        ids_anteriores = todos_ids()
        ids_existentes = set(ids_anteriores)
        selecao_anterior = tuple(self.tree.selection())
        ids_desejados = []
        raizes_desejadas = []
        ocupados = past = acomp = sup_oral = oral_sem = enteral = com_pendencia = 0
        self._leitos_condutas_pendentes = set()
        grupos = _agrupar_linhas_por_setor(self.linhas)
        valores_vazios = tuple("" for _ in self.colunas_mapa)

        for grupo in grupos:
            itens_setor = grupo["linhas"]
            qtd_ocupados = sum(1 for item in itens_setor if item.get("registro"))
            identificacao = f"{grupo['grupo']} · {grupo['nome']}" + (f" ({grupo['sigla']})" if grupo["sigla"] else "")
            titulo_setor = f"{identificacao}   ·   {qtd_ocupados}/{len(itens_setor)} ocupados"
            iid_setor = "setor_" + grupo["chave"]
            raizes_desejadas.append(iid_setor)
            ids_desejados.append(iid_setor)
            aberto = bool(self.tree.item(iid_setor, "open")) if iid_setor in ids_existentes else True
            if iid_setor in ids_existentes:
                self.tree.item(iid_setor, text=titulo_setor, values=valores_vazios,
                               tags=("setor_header",), open=aberto)
            else:
                self.tree.insert("", "end", iid=iid_setor, text=titulo_setor,
                                 values=valores_vazios, tags=("setor_header",), open=True)

            ids_leitos_setor = []
            for it in itens_setor:
                l, r = it["leito"], it["registro"]
                cond = {}
                if r is None:
                    vals = (l["codigo"], l.get("grupo_setor") or "Outros",
                            f"{l.get('setor', '')} - {l.get('sigla_setor')}" if l.get("sigla_setor") else l.get("setor", ""),
                            "", "— vago —", "", "", "", "", "", "", "")
                    tag = ("vago",)
                else:
                    ocupados += 1
                    past += r.get("consistencia") == "Pastosa"
                    acomp += bool(r.get("acompanhante"))
                    if r.get("via") == "Enteral":
                        enteral += 1
                    elif r.get("via") == "Oral":
                        if r.get("suplementos"):
                            sup_oral += 1
                        else:
                            oral_sem += 1
                    imc = f"{_fmt(r.get('imc'))} ({r['imc_class']})" if r.get("imc") and r.get("imc_class") else _fmt(r.get("imc"))
                    cond = resumo.get(r.get("id_paciente"), {})
                    itens_terapia = ", ".join(s["nome"] + (" (batido com fruta)" if s.get("batido_fruta") else "")
                                               for s in r["suplementos"])
                    if r.get("via") == "Enteral":
                        itens_terapia = "Dieta enteral" + (": " + itens_terapia if itens_terapia else " (fórmula não informada)")
                    elif r.get("via") == "Zero":
                        itens_terapia = "Via zero"
                    elif itens_terapia:
                        itens_terapia = "Suplementação oral: " + itens_terapia
                    vals = (l["codigo"], r.get("grupo_setor") or "Outros",
                            f"{r.get('setor', '')} - {r.get('sigla_setor')}" if r.get("sigla_setor") else r.get("setor", ""),
                            "Sim" if r.get("acompanhante") else "Não", r["nome_paciente"],
                            "" if r.get("idade_anos") is None else r["idade_anos"], imc, r.get("via") or "",
                            r.get("consistencia") or "", itens_terapia, self._fi_txt(r), cond.get("texto", ""))
                    com_pendencia += cond.get("estado") == "pendente"
                    if cond.get("estado") == "pendente":
                        self._leitos_condutas_pendentes.add(str(l["id_leito"]))
                chave_sync = self._chave_status_sync(l.get("setor") or (r or {}).get("setor"), l.get("codigo"))
                tag = status_visual_leito(r, chave_sync in self._status_sync_pendentes)
                tags = (tag, "condpend") if cond.get("estado") == "pendente" else (tag,)
                iid = str(l["id_leito"])
                ids_leitos_setor.append(iid)
                ids_desejados.append(iid)
                if iid in ids_existentes:
                    self.tree.item(iid, text="", values=vals, tags=tags)
                else:
                    self.tree.insert(iid_setor, "end", iid=iid, text="", values=vals, tags=tags)
            if list(self.tree.get_children(iid_setor)) != ids_leitos_setor:
                for indice, iid in enumerate(ids_leitos_setor):
                    self.tree.move(iid, iid_setor, indice)

        ids_desejados_set = set(ids_desejados)
        removidos = set(ids_anteriores) - ids_desejados_set
        excluir = [iid for iid in removidos if self.tree.parent(iid) not in removidos]
        for iid in excluir:
            self.tree.delete(iid)
        if list(self.tree.get_children("")) != raizes_desejadas:
            for indice, iid in enumerate(raizes_desejadas):
                self.tree.move(iid, "", indice)
        self._ajustar_altura_treeview()
        self._mostrar_aviso_condutas(com_pendencia)
        self._aplicar_tags_status()
        self._atualizar_status_sync()
        selecionaveis = [str(it["leito"]["id_leito"]) for it in self.linhas if it.get("registro")]
        if selecionaveis:
            # Preserva a seleção atual se o registro ainda estiver no mapa.
            # Na primeira abertura (ou após alta/remoção), mantém o padrão de
            # selecionar automaticamente o primeiro paciente ocupado.
            atual = next((iid for iid in selecao_anterior if iid in selecionaveis), None)
            self.tree.selection_set(atual or selecionaveis[0])
        elif selecao_anterior:
            self.tree.selection_remove(*selecao_anterior)
        self._atualizar_detalhes()
        total = len(self.linhas)
        if not total:
            self.lbl_resumo.configure(text="Nenhum leito cadastrado neste setor. Use '+ Adicionar leitos' para começar.")
        else:
            self.lbl_resumo.configure(
                text=f"{ocupados} de {total} leitos com registro  ·  {past} em dieta pastosa  ·  "
                     f"{acomp} com acompanhante  ·  {ocupados - sup_oral - enteral} em via oral sem suplemento  ·  "
                     f"{sup_oral} com suplementação oral  ·  {enteral} em dieta enteral")

    def _agendar_ajuste_altura_treeview(self, _evento=None):
        """Recalcula a altura depois que o Treeview abre ou recolhe um setor."""
        try:
            self.tree.after(1, self._ajustar_altura_treeview)
        except (AttributeError, tk.TclError):
            self._ajustar_altura_treeview()

    def _ajustar_altura_treeview(self):
        """Dimensiona a lista por todas as linhas atualmente visíveis."""
        try:
            altura = 0
            for iid_setor in self.tree.get_children(""):
                altura += 1
                if self.tree.item(iid_setor, "open"):
                    altura += len(self.tree.get_children(iid_setor))
            self.tree.configure(height=max(1, altura))
        except (AttributeError, tk.TclError, TypeError, ValueError):
            pass

    @staticmethod
    def _chave_status_sync(setor, leito):
        return (str(setor or "").strip().casefold(), str(leito or "").strip().casefold())

    def _aplicar_tags_status(self):
        if not hasattr(self, "tree") or not self.tree.winfo_exists():
            return
        for item in self.linhas:
            leito, registro = item["leito"], item["registro"]
            chave = self._chave_status_sync(leito.get("setor") or (registro or {}).get("setor"),
                                             leito.get("codigo"))
            tag = status_visual_leito(registro, chave in self._status_sync_pendentes)
            iid = str(leito["id_leito"])
            tags = (tag, "condpend") if iid in getattr(self, "_leitos_condutas_pendentes", set()) else (tag,)
            try:
                self.tree.item(iid, tags=tags)
            except (tk.TclError, AttributeError, TypeError):
                continue

    def pausar_atualizacoes(self):
        """Pausa o polling do mapa enquanto a página está oculta."""
        self._pagina_visivel = False
        identificador = self._sync_timer
        self._sync_timer = None
        if identificador is not None:
            try:
                self.app.after_cancel(identificador)
            except (AttributeError, tk.TclError, ValueError):
                pass

    def reativar_cache(self):
        """Retoma a página preservada e sincroniza somente os dados da lista."""
        self._pagina_visivel = True
        if hasattr(self, "tree") and self.tree.winfo_exists():
            self._recarregar()

    def _agendar_verificacao_sync(self):
        try:
            if self._sync_timer is not None:
                self.app.after_cancel(self._sync_timer)
            if self._pagina_visivel and hasattr(self, "tree") and self.tree.winfo_exists():
                self._sync_timer = self.app.after(30000, self._atualizar_status_sync)
            else:
                self._sync_timer = None
        except (AttributeError, tk.TclError):
            self._sync_timer = None

    def _atualizar_status_sync(self):
        """Consulta automaticamente propostas do servidor mobile sem bloquear a tela do mapa."""
        if (not self._pagina_visivel or self._sync_status_em_andamento
                or not hasattr(self, "tree") or not self.tree.winfo_exists()
                or not callable(getattr(self.app, "after", None))):
            return
        self._sync_status_em_andamento = True
        data_iso = self.data.isoformat()
        mobile_db = im.caminho_mobile_db(self.db, self.base_dir)

        def trabalho():
            if not os.path.isfile(mobile_db):
                return set()
            exportado = im.ler_mobile(mobile_db, data_iso)
            propostas = im.propostas_mapa(self.db, exportado)
            return {self._chave_status_sync(p.get("setor"), p.get("leito")) for p in propostas}

        def sucesso(pendentes):
            if not self._pagina_visivel or data_iso != self.data.isoformat():
                return
            chaves_leitos_ocupados = {
                self._chave_status_sync(
                    item["leito"].get("setor") or (item.get("registro") or {}).get("setor"),
                    item["leito"].get("codigo"),
                )
                for item in getattr(self, "linhas", ())
                if item.get("registro") is not None
            }
            # Propostas antigas associadas a um leito que voltou a ficar vazio
            # não devem pintar a linha nem inflar a contagem de pendências.
            self._status_sync_pendentes = set(pendentes or ()) & chaves_leitos_ocupados
            self._aplicar_tags_status()
            qtd = len(self._status_sync_pendentes)
            texto = ("Amarelo: atualização mobile/web pendente · Verde: avaliação completa · "
                     "Laranja: precisa de visita. " +
                     (f"{qtd} leito(s) aguardando conferência. " if qtd else "Nenhuma atualização pendente. ") +
                     "Verificação automática a cada 30 segundos.")
            self.lbl_status_sync.configure(text=texto, text_color=tema.cor_atual(tema.LARANJA_TEXTO))

        def erro(exc):
            if (self._pagina_visivel and hasattr(self, "lbl_status_sync")
                    and self.lbl_status_sync.winfo_exists()):
                self.lbl_status_sync.configure(
                    text="Não foi possível consultar a sincronização mobile: " + str(exc),
                    text_color=tema.ERRO)

        def finalizar():
            self._sync_status_em_andamento = False
            if not self._pagina_visivel:
                return
            if data_iso != self.data.isoformat():
                self._atualizar_status_sync()
            else:
                self._agendar_verificacao_sync()

        return ui_workers.executar_em_segundo_plano(
            self.app, trabalho, ao_sucesso=sucesso, ao_erro=erro, ao_finalizar=finalizar,
            nome="nutrilab-status-sincronizacao-leitos")

    def _abrir_sincronizacao_mobile(self):
        if getattr(self.app, "_modo_testes", False):
            messagebox.showinfo("Sincronização mobile", "A sincronização está desativada nesta cópia de testes.")
            return
        from mobile_ui import MobileUI
        MobileUI(self.app, self.db, self.base_dir).mostrar()

    def _atualizar_detalhes(self, _evento=None):
        """Exibe o resumo clínico completo do leito selecionado sem criar novas colunas."""
        import mapa_apresentacao as mpa

        selecao = self.tree.selection() if hasattr(self, "tree") else ()
        item = next((x for x in self.linhas if selecao and str(x["leito"]["id_leito"]) == selecao[0]), None)
        if not item or not item.get("registro"):
            for campo in (self.lbl_detalhe_antropometria, self.lbl_detalhe_terapia,
                          self.lbl_detalhe_intestinal, self.lbl_detalhe_preferencias):
                campo.configure(text="")
            self.lbl_detalhe_identificacao.configure(text="Selecione um paciente para ver o resumo clínico completo.")
            return
        r, leito = item["registro"], item["leito"]
        resumo = mpa.montar_apresentacao(r, self.db)
        idade = str(r.get("idade_anos")) if r.get("idade_anos") is not None else "idade não informada"
        if r.get("idade_meses"):
            idade += f" a {r['idade_meses']} m"
        acompanhante = "com acompanhante" if r.get("acompanhante") else "sem acompanhante"
        identificacao = (
            f"LEITO {leito.get('codigo')} · {r.get('nome_paciente') or 'Paciente sem nome'} · "
            f"{idade} · {acompanhante} · {r.get('via') or 'via não informada'}"
        )
        if r.get("data_reavaliacao"):
            identificacao += f" · Reavaliação: {mdb.iso_para_br(r.get('data_reavaliacao'))}"
        antropometria = ["ANTROPOMETRIA E METAS"] + resumo["antropometria"] + resumo["metas"]
        dieta = [
            f"Via: {r.get('via') or 'não informada'}",
            f"Consistência: {r.get('consistencia') or 'não informada'}",
        ]
        try:
            caracteristicas = mdb.caracteristicas_selecionadas(self.db, r)
            if caracteristicas:
                dieta.append("Características: " + ", ".join(
                    str(item.get("sigla") or item.get("nome") or "")
                    for item in caracteristicas if item.get("sigla") or item.get("nome")
                ))
        except (sqlite3.Error, ValueError, TypeError):
            pass
        if r.get("consistencia"):
            dieta.append("Consistência: " + str(r["consistencia"]))
        dieta += resumo["suplementos"] or (["Sem suplementação cadastrada"] if r.get("via") == "Oral" else [])
        dieta += resumo["adequacao"].get("linhas") or []
        if resumo["adequacao"].get("mensagem"):
            dieta.append("Nota: " + resumo["adequacao"]["mensagem"])
        intestinal = ["ACOMPANHAMENTO INTESTINAL", resumo["funcao_intestinal"]]
        if r.get("condicoes"):
            intestinal.append("Condições: " + ", ".join(mdb.nomes_condicoes(r.get("condicoes"))))
        preferencias = ["PREFERÊNCIAS ALIMENTARES"] + resumo["preferencias"]
        if not resumo["preferencias"]:
            preferencias.append("Não informado")
        self.lbl_detalhe_identificacao.configure(text=identificacao)
        self.lbl_detalhe_antropometria.configure(text="\n".join(antropometria))
        self.lbl_detalhe_terapia.configure(text="\n".join(dieta))
        self.lbl_detalhe_intestinal.configure(text="\n".join(intestinal))
        self.lbl_detalhe_preferencias.configure(text="\n".join(preferencias))

    def _montar_painel_resumo_edicao(self, area_base):
        """Cria o painel lateral persistente que substitui o cabeçalho do mapa durante a edição."""
        if self._painel_resumo_edicao is not None:
            try:
                if self._painel_resumo_edicao.winfo_exists():
                    self._painel_resumo_edicao.destroy()
            except (AttributeError, tk.TclError):
                pass

        painel = ctk.CTkFrame(area_base, fg_color="transparent")
        self._painel_resumo_edicao = painel
        cabecalho = ctk.CTkFrame(
            painel, fg_color=tema.BRANCO, border_width=1,
            border_color=tema.BORDA, corner_radius=12,
        )
        cabecalho.pack(fill="x", padx=14, pady=(12, 8))
        ctk.CTkLabel(
            cabecalho, text="RESUMO DO LEITO EM PREENCHIMENTO",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color=tema.VERDE_ESC, anchor="w",
        ).pack(fill="x", padx=14, pady=(10, 2))
        self.lbl_cabecalho_resumo_edicao = ctk.CTkLabel(
            cabecalho, text="Aguardando identificação do paciente.",
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color=tema.TEXTO, anchor="w", justify="left",
            wraplength=700,
        )
        self.lbl_cabecalho_resumo_edicao.pack(fill="x", padx=14, pady=(0, 10))

        conteudo = ctk.CTkScrollableFrame(
            painel, fg_color="transparent", corner_radius=0,
        )
        conteudo.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        self._conteudo_resumo_edicao = conteudo
        self._resumo_edicao_labels = {}
        secoes = (
            ("identificacao", "1 · IDENTIFICAÇÃO"),
            ("antropometria", "2 · ANTROPOMETRIA E METAS"),
            ("triagem", "3 · TRIAGEM NUTRICIONAL — NRS-2002"),
            ("dieta", "4 · DIETA, CONDIÇÕES CLÍNICAS E METAS"),
            ("suplementacao", "5 · SUPLEMENTAÇÃO / DIETA ENTERAL"),
            ("acompanhamento", "6 · ACOMPANHAMENTO E ESCALAS"),
            ("observacoes", "7 · OBSERVAÇÕES DA NUTRIÇÃO"),
            ("evolucao", "8 · EVOLUÇÃO NUTRICIONAL"),
        )
        for chave, titulo in secoes:
            cartao = ctk.CTkFrame(
                conteudo, fg_color=tema.BRANCO, border_width=1,
                border_color=tema.BORDA, corner_radius=10,
            )
            cartao.pack(fill="x", padx=4, pady=4)
            ctk.CTkLabel(
                cartao, text=titulo, font=ctk.CTkFont(size=10, weight="bold"),
                text_color=tema.VERDE_ESC, anchor="w",
            ).pack(fill="x", padx=10, pady=(7, 2))
            rotulo = ctk.CTkLabel(
                cartao, text="Ainda não informado.",
                font=ctk.CTkFont(size=10), text_color=tema.TEXTO,
                anchor="nw", justify="left", wraplength=700,
            )
            rotulo.pack(fill="x", padx=10, pady=(0, 8))
            self._resumo_edicao_labels[chave] = rotulo
        self._ajustar_wrap_resumo_edicao()

    def _ajustar_wrap_resumo_edicao(self, _evento=None):
        """Ajusta a quebra de linha ao espaço real da metade esquerda da tela."""
        try:
            largura = int(self._painel_resumo_edicao.winfo_width())
            if largura <= 1:
                return
            wrap = max(260, largura - 68)
            self.lbl_cabecalho_resumo_edicao.configure(wraplength=wrap)
            for rotulo in self._resumo_edicao_labels.values():
                rotulo.configure(wraplength=wrap)
        except (AttributeError, tk.TclError, TypeError, ValueError):
            return

    def ativar_resumo_edicao(self, formulario):
        """Troca o cabeçalho e os controles do mapa pelo resumo sempre visível do leito ativo."""
        if self._painel_resumo_edicao is None:
            return
        self._formulario_edicao_ativo = formulario
        try:
            self._cabecalho_fixo_mapa.pack_forget()
            self._area_scroll_mapa.pack_forget()
            self._painel_resumo_edicao.pack(fill="both", expand=True)
            self._ajustar_wrap_resumo_edicao()
        except (AttributeError, tk.TclError):
            return
        self.atualizar_resumo_edicao(formulario)

    def desativar_resumo_edicao(self, formulario):
        """Restaura o mapa normal quando o formulário de preenchimento é fechado."""
        if self._formulario_edicao_ativo is not formulario:
            return
        self._formulario_edicao_ativo = None
        try:
            self._painel_resumo_edicao.pack_forget()
            self._cabecalho_fixo_mapa.pack(fill="x", padx=18, pady=(3, 2))
            self._area_scroll_mapa.pack(fill="both", expand=True)
            self._atualizar_detalhes()
        except (AttributeError, tk.TclError):
            return

    def atualizar_resumo_edicao(self, formulario):
        """Atualiza as oito etapas com o que está digitado, mesmo antes do salvamento."""
        if (
            self._formulario_edicao_ativo is not formulario
            or self._painel_resumo_edicao is None
            or not self._resumo_edicao_labels
        ):
            return
        try:
            import json
            import mapa_apresentacao as mpa

            registro = formulario._coletar(validar=False, processar_recalculo=False)
            registro = dict(registro)
            registro["data_exibicao"] = formulario.data_iso
            peso_calculo = getattr(formulario, "_peso_ajustado_calculo", None)
            altura = nc.parse_num(formulario.e_altura.get())
            imc = nc.calcular_imc(peso_calculo, altura)
            registro["imc"] = imc
            classificacao = str(formulario.lbl_class.cget("text") or "").strip().strip("()")
            registro["imc_class"] = classificacao
            apresentacao = mpa.montar_apresentacao(registro, self.db)

            idade = (
                f"{registro.get('idade_anos')} ano(s)"
                if registro.get("idade_anos") is not None else "idade não informada"
            )
            if registro.get("idade_meses"):
                idade += f" e {registro['idade_meses']} mês(es)"
            sexo = {"H": "Homem", "M": "Mulher"}.get(registro.get("sexo"), "não informado")
            cor = {"B": "Branca", "N": "Negra"}.get(registro.get("cor"), "não informada")
            acompanhante = "Sim" if registro.get("acompanhante") else "Não"
            setor = formulario.leito.get("setor") or "Setor não informado"
            nome = registro.get("nome_paciente") or "Paciente sem nome"
            data = mdb.iso_para_br(formulario.data_iso)
            self.lbl_cabecalho_resumo_edicao.configure(
                text=f"Leito {formulario.leito.get('codigo')} · {nome}\n{setor} · {data}"
            )
            identificacao = [
                f"Paciente: {nome}",
                f"Idade: {idade}",
                f"Sexo: {sexo} · Cor: {cor}",
                f"Acompanhante: {acompanhante}",
                f"Via de alimentação: {registro.get('via') or 'não informada'}",
                f"Reavaliação: {mdb.iso_para_br(registro.get('data_reavaliacao')) if registro.get('data_reavaliacao') else 'não definida'}",
            ]

            antropometria = list(apresentacao["antropometria"]) + list(apresentacao["metas"])
            if imc is not None:
                antropometria.append(
                    f"IMC calculado: {nc.fmt_num(imc, 1)} kg/m²"
                    + (f" ({classificacao})" if classificacao else "")
                )
            if peso_calculo is not None:
                antropometria.append(
                    f"Peso considerado nos cálculos: {nc.fmt_num(peso_calculo, 1)} kg"
                )
            if registro.get("meta_fibras_g") is not None:
                antropometria.append(
                    f"Meta de fibras: {nc.fmt_num(registro['meta_fibras_g'], 1)} g/dia"
                )
            hidrica = formulario._dados_meta_hidrica()
            if hidrica.get("meta_ml_dia") is not None:
                antropometria.append(
                    f"Meta hídrica: {nc.fmt_num(hidrica['meta_ml_dia'], 0)} mL/dia"
                )
            if registro.get("antropometria_nao_realizada"):
                antropometria.append(
                    "Antropometria não realizada: "
                    + (registro.get("motivo_antropometria_nao_realizada") or "motivo ainda não informado")
                )
            if not antropometria:
                antropometria.append("Dados antropométricos ainda não informados.")

            nrs = getattr(formulario, "_resultado_nrs", {}) or {}
            triagem = []
            rotulo_nrs = nrs.get("rotulo") or nrs.get("classificacao")
            estado_nrs = nrs.get("estado") or nrs.get("status")
            if rotulo_nrs:
                triagem.append(f"Classificação: {rotulo_nrs}")
            if nrs.get("pontuacao") is not None:
                triagem.append(f"Pontuação: {nrs['pontuacao']}")
            elif nrs.get("score") is not None:
                triagem.append(f"Pontuação: {nrs['score']}")
            if estado_nrs:
                triagem.append(f"Estado: {estado_nrs}")
            if not triagem:
                triagem.append("Triagem em preenchimento ou aguardando dados antropométricos.")

            condicoes = mdb.nomes_condicoes(registro.get("condicoes")) if registro.get("condicoes") else []
            tipo_dm = {"tipo1": "Tipo 1", "tipo2": "Tipo 2"}.get(registro.get("tipo_dm"))
            modalidade_drc = {
                "nao_informada": "Não informada",
                "conservador": "Tratamento conservador",
                "hemodialise": "Hemodiálise",
                "peritoneal": "Diálise peritoneal",
            }.get(registro.get("modalidade_drc"))
            dieta = [
                f"Via: {registro.get('via') or 'não informada'}",
                f"Consistência: {registro.get('consistencia') or 'não informada'}",
                f"Drogas vasoativas: {'Sim' if registro.get('dva') else 'Não'}",
                "Condições: " + (", ".join(condicoes) if condicoes else "nenhuma selecionada"),
                "Diabetes mellitus: " + (tipo_dm or "subtipo não selecionado") if registro.get("dm") else "Diabetes mellitus: não selecionado",
                "DRC: " + (modalidade_drc or "modalidade não selecionada") if registro.get("drc") else "DRC: não selecionada",
                "Meta energética: " + (f"{nc.fmt_num(registro.get('meta_kcal'), 0)} kcal/dia" if registro.get("meta_kcal") is not None else "pendente"),
                "Meta proteica: " + (f"{nc.fmt_num(registro.get('meta_proteina_g'), 1)} g/dia" if registro.get("meta_proteina_g") is not None else "pendente"),
            ]
            try:
                caracteristicas = mdb.caracteristicas_selecionadas(self.db, registro)
                siglas = [
                    str(item.get("sigla") or item.get("nome") or "")
                    for item in caracteristicas if item.get("sigla") or item.get("nome")
                ]
                if siglas:
                    dieta.append("Características: " + ", ".join(siglas))
            except (sqlite3.Error, ValueError, TypeError):
                pass

            suplementacao = list(apresentacao["suplementos"])
            suplementacao += list(apresentacao["adequacao"].get("linhas") or [])
            if apresentacao["adequacao"].get("mensagem"):
                suplementacao.append("Nota: " + apresentacao["adequacao"]["mensagem"])
            if not suplementacao:
                suplementacao.append("Nenhum suplemento ou fórmula enteral cadastrado.")

            try:
                escalas = json.loads(registro.get("escalas_visita_json") or "{}")
            except (TypeError, ValueError):
                escalas = {}
            acompanhamento = [
                "Função intestinal: " + apresentacao["funcao_intestinal"],
                "Escala de Bristol: " + (escalas.get("bristol") or "não preenchida"),
                "Coloração da urina: " + (escalas.get("urina") or "não preenchida"),
                "Aceitação alimentar: " + (escalas.get("aceitacao") or "não preenchida"),
            ]

            observacoes = list(apresentacao["preferencias"])
            if registro.get("alergias_intolerancias"):
                observacoes.append("Alergias/intolerâncias: " + str(registro["alergias_intolerancias"]))
            if not observacoes:
                observacoes.append("Preferências, aversões e alergias ainda não informadas.")
            try:
                extras = formulario._dados_adicionais_evolucao_pep()
                for chave, rotulo in (("observacoes", "Observações"), ("conduta", "Conduta")):
                    texto = str(extras.get(chave) or "").strip()
                    if texto:
                        observacoes.append(f"{rotulo}: {texto}")
            except (AttributeError, TypeError, ValueError, tk.TclError):
                pass

            evolucao = ""
            campo_evolucao = getattr(formulario, "txt_evolucao_auto", None)
            if campo_evolucao is not None:
                try:
                    evolucao = campo_evolucao.get("1.0", "end-1c").strip()
                except (AttributeError, TypeError, tk.TclError):
                    evolucao = ""
            if not evolucao:
                evolucao = "A evolução será consolidada automaticamente com os dados clínicos preenchidos."
            textos = {
                "identificacao": "\n".join(identificacao),
                "antropometria": "\n".join(antropometria),
                "triagem": "\n".join(triagem),
                "dieta": "\n".join(dieta),
                "suplementacao": "\n".join(suplementacao),
                "acompanhamento": "\n".join(acompanhamento),
                "observacoes": "\n".join(observacoes),
                "evolucao": evolucao,
            }
            for chave, texto in textos.items():
                rotulo = self._resumo_edicao_labels.get(chave)
                if rotulo is not None:
                    rotulo.configure(text=texto)
            self._ajustar_wrap_resumo_edicao()
        except (AttributeError, KeyError, TypeError, ValueError, sqlite3.Error, tk.TclError) as exc:
            for rotulo in self._resumo_edicao_labels.values():
                rotulo.configure(text=f"Resumo sendo atualizado: {exc}")

    # ------------------------------------------------------------------ condutas de alta
    def _catalogo_condutas(self):
        if getattr(self, "_cat_condutas", None) is None:
            self._cat_condutas = ca.carregar_catalogo()     # ErroCatalogo se algum arquivo estiver inválido
        return self._cat_condutas

    def _resumo_condutas(self):
        """{id_paciente: resumo} das condutas de alta dos registros do dia. Se o módulo falhar (catálogo inválido,
        banco sem a migração), o Mapa continua funcionando e a falha aparece em vermelho acima da lista."""
        self._erro_condutas = ""
        try:
            return ca.resumo_por_registro(self.db, [it["registro"] for it in self.linhas if it["registro"]],
                                          self._catalogo_condutas())
        except ca.ErroCondutasAlta as erro:
            self._erro_condutas = " ".join(str(erro).split("\n")[:2])
        except sqlite3.Error as erro:
            self._erro_condutas = f"erro no banco de dados ({erro})"
        return {}

    def _mostrar_aviso_condutas(self, com_pendencia):
        if self._erro_condutas:
            self.lbl_condutas.configure(text="Condutas de alta indisponíveis: " + self._erro_condutas,
                                        text_color=VERMELHO)
        elif com_pendencia:
            self.lbl_condutas.configure(
                text=f"{com_pendencia} {'paciente' if com_pendencia == 1 else 'pacientes'} com sugestões de condutas de alta "
                     "aguardando revisão. A alta hospitalar é independente; a revisão é opcional.", text_color=LARANJA)
        else:
            self.lbl_condutas.configure(text="")
        self._atualizar_visibilidade_avisos_mapa()

    def _atualizar_visibilidade_avisos_mapa(self):
        """Remove a faixa de avisos do layout quando não há mensagem para exibir."""
        try:
            tem_aviso = any(
                str(widget.cget("text") or "").strip()
                for widget in (self.lbl_aviso, self.lbl_condutas)
            )
            if tem_aviso and not self._avisos_mapa_visivel:
                self._avisos_mapa.pack(fill="x", padx=20, pady=(0, 1))
                self._avisos_mapa_visivel = True
            elif not tem_aviso and self._avisos_mapa_visivel:
                self._avisos_mapa.pack_forget()
                self._avisos_mapa_visivel = False
        except (AttributeError, tk.TclError):
            return

    def _pendencias_condutas(self, r):
        """Quantas condutas de alta sugeridas ainda esperam decisão para este registro (0 se o módulo falhar)."""
        try:
            res = ca.resumo_por_registro(self.db, [r], self._catalogo_condutas())
        except (ca.ErroCondutasAlta, sqlite3.Error):
            return 0
        return res.get(r.get("id_paciente"), {}).get("pendentes", 0)

    def _aplicar_condutas_paciente(self):
        """Abre o catálogo de modelos e aplicações, sem interferir no fluxo de alta."""
        it = self._selecionado()
        if not it:
            return
        registro = it.get("registro")
        if not registro:
            messagebox.showinfo("Aplicar condutas", "Selecione um leito com paciente registrado.", parent=self.app)
            return
        if not registro.get("id_registro") or not registro.get("id_paciente"):
            messagebox.showwarning(
                "Aplicar condutas", "Este registro ainda não está vinculado a um paciente cadastrado.",
                parent=self.app,
            )
            return
        from condutas_paciente_ui import DialogAplicarCondutas
        DialogAplicarCondutas(self.app, self.db, registro, it["leito"])

    def _gerenciar_modelos_conduta(self):
        from condutas_paciente_ui import DialogGerenciarCondutas
        DialogGerenciarCondutas(self.app, self.db)

    def _condutas_alta(self):
        it = self._selecionado()
        if not it:
            return
        if not it["registro"]:
            messagebox.showinfo("Condutas de alta", "Este leito não tem paciente registrado neste dia.")
            return
        self._abrir_condutas(it)

    def _criar_painel_alertas(self, master):
        painel = ctk.CTkFrame(master, fg_color=tema.BRANCO, border_width=1,
                              border_color=tema.BORDA, corner_radius=10)
        painel.pack(fill="x", padx=24, pady=(0, 8))
        topo = ctk.CTkFrame(painel, fg_color="transparent")
        topo.pack(fill="x", padx=10, pady=(6, 2))
        ctk.CTkLabel(topo, text="Painel de avisos nutricionais",
                     font=ctk.CTkFont(size=13, weight="bold"), text_color=VERDE_ESC).pack(side="left")
        self.lbl_resumo_alertas = ctk.CTkLabel(topo, text="", font=ctk.CTkFont(size=10),
                                               text_color=tema.SUAVE)
        self.lbl_resumo_alertas.pack(side="right")
        corpo = ctk.CTkFrame(painel, fg_color="transparent")
        corpo.pack(fill="x", padx=8, pady=(0, 8))
        self.alerta_lists = {}
        # Reaproveita cartões e controles entre atualizações: o mapa pode atualizar
        # alertas várias vezes durante uma sessão sem reconstruir toda a árvore Tk.
        self._alerta_widgets = {}
        self._alerta_vazios = {}
        grupos = (
            ("evoluiram", "Evoluíram automaticamente"),
            ("nao_evoluiram", "Não evoluíram automaticamente"),
            ("abaixo_meta", "Abaixo da meta energética"),
        )
        for chave, titulo in grupos:
            coluna = ctk.CTkFrame(corpo, fg_color=tema.FUNDO, corner_radius=8)
            coluna.pack(side="left", fill="both", expand=True, padx=3)
            ctk.CTkLabel(coluna, text=titulo, font=ctk.CTkFont(size=11, weight="bold"),
                         text_color=tema.TEXTO).pack(anchor="w", padx=8, pady=(6, 2))
            lista = ctk.CTkScrollableFrame(coluna, height=104, fg_color="transparent")
            lista.pack(fill="both", expand=True, padx=4, pady=(0, 4))
            self.alerta_lists[chave] = lista
            self._alerta_widgets[chave] = []
            vazio = ctk.CTkLabel(
                lista, text="Nenhum paciente nesta condição.",
                font=ctk.CTkFont(size=10), text_color=tema.SUAVE,
                wraplength=220, justify="left"
            )
            self._alerta_vazios[chave] = vazio

    def _abrir_leito_alerta(self, id_leito):
        if id_leito is None:
            return
        iid = str(id_leito)
        if self.tree.exists(iid):
            self.tree.selection_set(iid)
            self.tree.focus(iid)
            self._editar()

    @perf_monitor.medir_funcao()
    def _atualizar_painel_alertas(self):
        if not hasattr(self, "alerta_lists"):
            return
        import evolucao_nutricional as evolucao
        grupos = evolucao.gerar_alertas_mapa(self.linhas, self.data.isoformat())
        self.lbl_resumo_alertas.configure(
            text=f"{len(grupos['evoluiram'])} evoluíram · {len(grupos['nao_evoluiram'])} sem evolução · {len(grupos['abaixo_meta'])} abaixo da meta")
        for chave, lista in self.alerta_lists.items():
            pool = self._alerta_widgets.setdefault(chave, [])
            vazio = self._alerta_vazios[chave]
            # Oculta os controles existentes; eles serão atualizados e reposicionados,
            # em vez de destruídos e recriados a cada refresh.
            for linha_existente in pool:
                linha_existente["frame"].pack_forget()
            vazio.pack_forget()
            itens = grupos.get(chave, [])
            if not itens:
                vazio.pack(anchor="w", padx=4, pady=4)
                continue
            for indice, item in enumerate(itens):
                nome = item.get("nome") or "Paciente sem nome"
                leito = item.get("leito") or "Leito"
                if chave == "evoluiram":
                    detalhe = (f"{evolucao.formatar_numero_pt(item.get('volume_anterior_ml', 0))} → "
                               f"{evolucao.formatar_numero_pt(item.get('volume_atual_ml', 0))} mL/dia "
                               f"(+{evolucao.formatar_numero_pt(item.get('incremento_ml', 0))} mL); "
                               f"meta {evolucao.formatar_numero_pt(item.get('volume_meta_ml', 0))} mL/dia")
                    if item.get("adequacao_kcal_pct") is not None:
                        detalhe += (f" · Adeq. {evolucao.formatar_numero_pt(item['adequacao_kcal_pct'], 1)}% kcal"
                                    f" / {evolucao.formatar_numero_pt(item.get('adequacao_proteina_pct') or 0, 1)}% PTN")
                elif chave == "nao_evoluiram":
                    detalhe = item.get("motivo", "sem progressão")
                    if item.get("volume_atual_ml") is not None:
                        detalhe += f" · {evolucao.formatar_numero_pt(item['volume_atual_ml'])} mL/dia"
                    if item.get("adequacao_kcal_pct") is not None:
                        detalhe += (f" · Adeq. {evolucao.formatar_numero_pt(item['adequacao_kcal_pct'], 1)}% kcal"
                                    f" / {evolucao.formatar_numero_pt(item.get('adequacao_proteina_pct') or 0, 1)}% PTN")
                else:
                    detalhe = (f"{evolucao.formatar_numero_pt(item.get('kcal_atual', 0))}/"
                               f"{evolucao.formatar_numero_pt(item.get('meta_kcal', 0))} kcal/dia · "
                               f"{evolucao.formatar_numero_pt(item.get('adequacao_kcal_pct', 0), 1)}% · "
                               f"Déficit {evolucao.formatar_numero_pt(item.get('deficit_kcal', 0))} kcal · "
                               f"+{evolucao.formatar_numero_pt(item.get('volume_adicional_ml', 0))} mL")
                if indice >= len(pool):
                    linha = ctk.CTkFrame(lista, fg_color=tema.BRANCO, corner_radius=6)
                    texto = ctk.CTkLabel(
                        linha, text="", font=ctk.CTkFont(size=10), text_color=tema.TEXTO,
                        wraplength=205, justify="left"
                    )
                    texto.pack(side="left", fill="x", expand=True, padx=6, pady=5)
                    botao = ctk.CTkButton(
                        linha, text="Abrir", width=48, height=25,
                        fg_color=tema.VERDE, hover_color=tema.VERDE_HOVER
                    )
                    botao.pack(side="right", padx=4, pady=4)
                    pool.append({"frame": linha, "texto": texto, "botao": botao})
                linha = pool[indice]
                linha["texto"].configure(text=f"{leito} — {nome}\n{detalhe}")
                linha["botao"].configure(
                    command=lambda mid=item.get("id_leito"): self._abrir_leito_alerta(mid)
                )
                linha["frame"].pack(fill="x", padx=2, pady=2)

    def _abrir_condutas(self, it):
        from condutas_alta_ui import abrir_condutas_alta        # na hora de usar: evita importação circular
        r = it["registro"]
        if not r.get("id_paciente"):             # registro antigo/solto: sem paciente não há onde guardar a folha
            messagebox.showinfo("Condutas de alta", ca.MSG_SEM_PACIENTE)
            return
        pasta = getattr(self.app, "pasta_condutas_alta", None)
        abrir_condutas_alta(self.app, self.db, r["id_paciente"], r["nome_paciente"],
                            pasta(r["id_paciente"]) if pasta else None, ao_fechar=self._recarregar)

    @staticmethod
    def _fi_txt(r):
        if r.get("fi_estado") == "P":
            return f"Presente ({_fmt(r.get('fi_freq')).replace(',0', '') or '?'}x/d)"
        if r.get("fi_estado") == "A":
            return f"Ausente ({r.get('fi_dias_ausente') if r.get('fi_dias_ausente') is not None else '?'} d)"
        return "Não informado"

    def _importar_exemplo_visitas(self):
        """Importa uma linha do tempo de pacientes fictícios em setor separado."""
        arquivo = os.path.join(self.base_dir, "exemplo_visitas", "importar_exemplo.py")
        pai = getattr(self.app, "area_principal", None)
        if not os.path.isfile(arquivo):
            messagebox.showerror(
                "Demonstração indisponível",
                "A pasta exemplo_visitas não foi encontrada nesta instalação. Reinstale o pacote atualizado.",
                parent=pai,
            )
            return
        dias = simpledialog.askinteger(
            "Duração da demonstração",
            "Quantos dias consecutivos deseja preencher?\n\n"
            "Padrão: 5 dias. Dois pacientes recebem alta durante a linha do tempo.",
            initialvalue=5, minvalue=2, maxvalue=60, parent=pai,
        )
        if dias is None:
            return
        confirma = messagebox.askyesno(
            "Importar dados de teste",
            f"Serão criados/atualizados seis leitos fictícios no setor separado "
            "'DEMONSTRAÇÃO — NÃO UTILIZAR EM ATENDIMENTO', por {dias} dias consecutivos "
            "a partir da data selecionada.\n\n"
            "Dois pacientes terão alta durante o período. Os registros anteriores permanecem "
            "no histórico; a partir da data da alta, o paciente deixa de aparecer no mapa.\n\n"
            "Nenhum setor assistencial ou registro real será substituído. Deseja continuar?",
            parent=pai,
        )
        if not confirma:
            return
        try:
            spec = importlib.util.spec_from_file_location("_nutrilab_importador_visitas_demo", arquivo)
            if spec is None or spec.loader is None:
                raise RuntimeError("Não foi possível carregar o importador demonstrativo.")
            modulo = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(modulo)
            setor_nome, registros, resumo = modulo.importar(self.db, self.data, dias=dias)
            setor = next((x for x in mdb.listar_setores(self.db, apenas_ativos=False)
                          if x["nome"] == setor_nome), None)
            if not setor:
                raise RuntimeError("O setor demonstrativo não foi encontrado após a importação.")
            self.id_setor = setor["id_setor"]
            self.mostrar_mapa()
            altas = ", ".join(f"{leito}: {data}" for leito, data in resumo.get("altas", [])) or "Nenhuma"
            messagebox.showinfo(
                "Dados de teste importados",
                f"{len(registros)} pacientes/leitos fictícios preparados.\n"
                f"Período: {resumo['data_inicio']} a {resumo['data_fim']} "
                f"({resumo['dias']} dias).\n"
                f"Registros diários: {resumo['registros_diarios']}.\n"
                f"Altas: {altas}.\n\n"
                "Use os controles de data do Mapa Nutricional para navegar pelos dias da internação.",
                parent=pai,
            )
        except Exception as erro:
            messagebox.showerror(
                "Falha ao carregar demonstração",
                f"Não foi possível importar os leitos fictícios.\n\n{type(erro).__name__}: {erro}",
                parent=pai,
            )

    def _selecionado(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("Mapa", "Selecione um leito na lista.")
            return None
        return next((it for it in self.linhas if str(it["leito"]["id_leito"]) == sel[0]), None)

    def _menu_contextual_leito(self, evento):
        """Abre as ações disponíveis para a linha de leito clicada com o botão direito."""
        iid = self.tree.identify_row(evento.y)
        if not iid or not self.tree.parent(iid):
            return
        item = next(
            (linha for linha in self.linhas
             if str(linha["leito"]["id_leito"]) == str(iid)),
            None,
        )
        if item is None:
            return
        self.tree.selection_set(iid)
        self.tree.focus(iid)
        ocupado = bool(item.get("registro"))
        menu = tk.Menu(self.tree, tearoff=False)
        menu.add_command(
            label="Copiar paciente",
            command=self._atalho_copiar_leito,
            state="normal" if ocupado else "disabled",
        )
        menu.add_command(
            label="Recortar / mover paciente",
            command=self._atalho_mover_leito,
            state="normal" if ocupado else "disabled",
        )
        menu.add_command(label="Colar paciente neste leito", command=self._atalho_colar_leito)
        menu.add_command(
            label="Aplicar condutas ao paciente",
            command=self._aplicar_condutas_paciente,
            state="normal" if ocupado else "disabled",
        )
        menu.add_separator()
        menu.add_command(
            label="Dar alta / transferir paciente",
            command=self._remover,
            state="normal" if ocupado else "disabled",
        )
        menu.add_separator()
        menu.add_command(
            label="Excluir leito (somente quando estiver vazio)",
            command=self._excluir_leito_contexto,
            state="disabled" if ocupado else "normal",
        )
        try:
            menu.tk_popup(evento.x_root, evento.y_root)
        finally:
            try:
                menu.grab_release()
            except tk.TclError:
                pass
        return "break"

    def _excluir_leito_contexto(self):
        """Exclui cadastro vazio ou arquiva leito histórico, preservando registros clínicos."""
        item = self._selecionado()
        if not item:
            return
        leito = item["leito"]
        if item.get("registro"):
            messagebox.showwarning(
                "Leito ocupado",
                "A exclusão só está disponível quando o leito estiver vazio.",
                parent=self.app,
            )
            return
        if not messagebox.askyesno(
            "Excluir leito vazio",
            f"Deseja retirar o leito {leito['codigo']} do mapa?\n\n"
            "Esta ação só pode ser feita quando o leito estiver vazio nesta data. "
            "Se já houver histórico de pacientes, o cadastro será arquivado para "
            "preservar os registros antigos.",
            parent=self.app,
        ):
            return
        try:
            excluido = mdb.remover_leito(self.db, leito["id_leito"])
        except ValueError as erro:
            messagebox.showwarning("Leito em uso", str(erro), parent=self.app)
            return
        if excluido:
            messagebox.showinfo("Leito", f"Leito {leito['codigo']} excluído do cadastro.", parent=self.app)
        else:
            messagebox.showinfo(
                "Leito", f"Leito {leito['codigo']} arquivado. O histórico clínico foi preservado.",
                parent=self.app,
            )
        self._recarregar()

    def _editar(self, id_leito=None):
        """Abre a edição no painel lateral compartilhado, preservando o resumo à esquerda."""
        it = next((linha for linha in self.linhas
                   if id_leito is not None and str(linha["leito"]["id_leito"]) == str(id_leito)), None)
        if it is None:
            it = self._selecionado()
        if not it:
            return
        try:
            # A edição do mapa precisa ativar a divisão real 50/50 antes de criar
            # o painel; sem isso, o painel herdava a largura fixa dos diálogos comuns.
            entrar_modo_editor = getattr(self.app, "_entrar_modo_editor_mapa", None)
            if callable(entrar_modo_editor):
                entrar_modo_editor()
            # FormRegistro usa _Janela: sem janela_modal, ocupa o painel direito
            # existente no aplicativo, em vez de criar um CTkToplevel sobre o mapa.
            formulario = FormRegistro(self, it)
            self._formulario_edicao_ativo = formulario
            botao_fechar = getattr(self.app, "_painel_edicao_botao_fechar", None)
            if botao_fechar is not None and botao_fechar.winfo_exists():
                botao_fechar.configure(command=formulario._fechar_com_salvamento)
            # FormRegistro já registra o atalho Escape em seu construtor.
            formulario.lift()
            formulario.focus_force()
        except Exception as erro:
            try:
                painel = getattr(self.app, "_painel_edicao_frame", None)
                if painel is not None:
                    self.app.fechar_painel_lateral(painel)
            except (tk.TclError, AttributeError):
                pass
            messagebox.showerror(
                "Edição do leito",
                f"Não foi possível abrir o formulário: {erro}",
                parent=self.app,
            )

    def _atalho_editar(self, _evento=None):
        """Abre o formulário do leito selecionado (Enter/F2)."""
        self._editar()
        return "break"

    def _atalho_historico(self, _evento=None):
        """Abre o histórico do paciente selecionado (Ctrl+H)."""
        self._historico()
        return "break"

    def _gravar_area_transferencia(self, texto):
        """Grava JSON como texto puro para permitir o uso da área de transferência entre PCs."""
        self.tree.clipboard_clear()
        self.tree.clipboard_append(texto)
        self.tree.update_idletasks()
        if self.tree.clipboard_get() != texto:
            raise RuntimeError("O conteúdo não pôde ser confirmado na área de transferência.")

    def _atalho_copiar_leito(self, _evento=None):
        it = self._selecionado()
        if not it:
            return "break"
        registro = it.get("registro")
        if not registro:
            messagebox.showinfo("Copiar leito", "O leito selecionado está vazio.", parent=self.app)
            return "break"
        try:
            texto = mdb.exportar_registro_portavel(
                self.db, registro["data"], it["leito"]["id_leito"],
                data_mapa_iso=self.data.isoformat(),
            )
            pacote = json.loads(texto)
            pacote["operacao"] = "copiar"
            self._gravar_area_transferencia(json.dumps(
                pacote, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
            ))
        except (ValueError, TypeError, RuntimeError, sqlite3.Error, tk.TclError) as erro:
            messagebox.showerror("Copiar leito", str(erro), parent=self.app)
            return "break"
        messagebox.showinfo(
            "Leito copiado",
            f"Registro de {registro.get('nome_paciente') or 'paciente'} copiado. "
            "Selecione o leito de destino e use Ctrl+V, inclusive em outro PC quando "
            "a sincronização da área de transferência estiver habilitada.\n\n"
            "O conteúdo inclui a ficha do mapa, suplementos e evolução do mapa. "
            "Use somente computadores e áreas de transferência autorizados pela instituição.",
            parent=self.app,
        )
        return "break"

    def _atalho_mover_leito(self, _evento=None):
        it = self._selecionado()
        if not it:
            return "break"
        registro = it.get("registro")
        if not registro:
            messagebox.showinfo("Mover leito", "O leito selecionado está vazio.", parent=self.app)
            return "break"
        nome = registro.get("nome_paciente") or "paciente"
        codigo = it["leito"].get("codigo") or "selecionado"
        confirma = messagebox.askyesno(
            "Mover registro do leito",
            f"Recortar o registro de {nome} do leito {codigo}?\n\n"
            f"O registro será colocado na área de transferência e o leito de origem "
            f"será marcado como transferência interna a partir de {self.data.strftime('%d/%m/%Y')}. "
            "O histórico anterior será preservado.\n\n"
            "Depois, selecione o leito de destino e use Ctrl+V. Se não conseguir colar, "
            "selecione novamente o leito de origem e use Ctrl+V para restaurar o registro.",
            parent=self.app,
        )
        if not confirma:
            return "break"
        try:
            texto = mdb.exportar_registro_portavel(
                self.db, registro["data"], it["leito"]["id_leito"],
                data_mapa_iso=self.data.isoformat(),
            )
            pacote = json.loads(texto)
            pacote["operacao"] = "mover"
            texto = json.dumps(
                pacote, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
            )
            self._gravar_area_transferencia(texto)
            por = os.environ.get("USERNAME") or os.environ.get("USER") or "usuário local"
            quando = f"{self.data.isoformat()} {datetime.now().strftime('%H:%M:%S')}"
            mdb.registrar_alta(
                self.db, registro, por=por,
                motivo="transferência interna por Ctrl+X",
                quando=quando,
            )
            self._recarregar()
        except (ValueError, TypeError, RuntimeError, sqlite3.Error, tk.TclError) as erro:
            messagebox.showerror("Mover leito", str(erro), parent=self.app)
            return "break"
        messagebox.showinfo(
            "Registro recortado",
            "O leito de origem foi marcado como transferência interna. "
            "Cole o registro no leito de destino com Ctrl+V. "
            "Os dados continuam disponíveis na área de transferência até a colagem.",
            parent=self.app,
        )
        return "break"

    def _atalho_colar_leito(self, _evento=None):
        destino = self._selecionado()
        if not destino:
            return "break"
        try:
            texto = self.tree.clipboard_get()
            if len(texto) > 10 * 1024 * 1024:
                raise ValueError("O conteúdo da área de transferência excede o limite de 10 MB.")
            pacote = json.loads(texto)
            registro_pacote = pacote.get("registro") if isinstance(pacote, dict) else None
            campos = registro_pacote.get("campos") if isinstance(registro_pacote, dict) else None
            if (
                not isinstance(pacote, dict)
                or pacote.get("formato") != "nutrilab.registro-leito"
                or pacote.get("versao") != 1
                or not isinstance(campos, dict)
            ):
                raise ValueError("A área de transferência não contém um registro NutriLab válido.")
        except (tk.TclError, TypeError, ValueError):
            messagebox.showwarning(
                "Colar leito", "A área de transferência não contém um registro NutriLab válido.",
                parent=self.app,
            )
            return "break"
        nome = str(campos.get("nome_paciente") or "paciente").strip()
        leito = destino["leito"]
        registro_atual = destino.get("registro")
        substituir = bool(registro_atual)
        atual = (
            f"\n\nO registro atual de {registro_atual.get('nome_paciente') or 'paciente sem nome'} "
            "será substituído." if registro_atual else ""
        )
        confirma = messagebox.askyesno(
            "Confirmar colagem",
            f"Colar o registro de {nome} no leito {leito.get('codigo')} — "
            f"{leito.get('setor') or 'setor não identificado'} em {self.data.strftime('%d/%m/%Y')}?"
            f"{atual}\n\n"
            "Serão importados os dados da ficha do mapa, suplementos e evolução do mapa. "
            "O histórico longitudinal do PEP e arquivos externos não são transferidos por este atalho.",
            parent=self.app,
        )
        if not confirma:
            return "break"
        try:
            id_registro = mdb.importar_registro_portavel(
                self.db, texto, leito["id_leito"], self.data.isoformat(),
                substituir=substituir,
            )
            self._recarregar()
            if pacote.get("operacao") == "mover":
                try:
                    self.tree.clipboard_clear()
                    self.tree.update_idletasks()
                except tk.TclError:
                    pass
        except (ValueError, TypeError, sqlite3.Error, tk.TclError) as erro:
            messagebox.showerror("Colar leito", str(erro), parent=self.app)
            return "break"
        messagebox.showinfo(
            "Leito atualizado",
            f"Registro de {nome} colado no leito {leito.get('codigo')}. "
            f"Identificador do registro local: {id_registro}.",
            parent=self.app,
        )
        return "break"

    def _historico(self):
        it = self._selecionado()
        if not it:
            return
        if not it["registro"]:
            messagebox.showinfo("Histórico", "Este leito não tem paciente registrado neste dia.")
            return
        DialogHistorico(self, it["registro"])

    def _remover(self):
        it = self._selecionado()
        if not it:
            return
        if not it["registro"]:
            messagebox.showinfo("Mapa", "Este leito já está vago neste dia.")
            return
        r = it["registro"]
        tipo_saida = messagebox.askyesnocancel(
            "Liberar leito",
            f"O que deseja registrar para {r['nome_paciente']} no leito {it['leito']['codigo']}?\n\n"
            "Sim: transferência interna para outro leito (não exige condutas de alta)\n"
            "Não: alta hospitalar (encerra a internação no hospital)\n"
            "Cancelar: voltar ao mapa",
            parent=self.app,
        )
        if tipo_saida is None:
            return
        transferencia = bool(tipo_saida)
        acao = "transferir" if transferencia else "dar alta"
        destino = "transferência interna" if transferencia else "alta hospitalar"
        if messagebox.askyesno(
            "Confirmar saída",
            f"Deseja {acao} {r['nome_paciente']} do leito {it['leito']['codigo']} em "
            f"{self.data.strftime('%d/%m/%Y')}?\n\n"
            f"Motivo registrado: {destino}. O histórico será preservado e o leito não "
            "voltará a herdar este paciente nos próximos dias.",
            parent=self.app,
        ):
            por = os.environ.get("USERNAME") or os.environ.get("USER") or "usuário local"
            quando = f"{self.data.isoformat()} {datetime.now().strftime('%H:%M:%S')}"
            motivo = "transferência interna" if transferencia else "alta hospitalar"
            mdb.registrar_alta(self.db, r, por=por, motivo=motivo, quando=quando)
            self._recarregar()

    def _copiar_ultimo(self):
        anterior = mdb.ultima_data_com_registros(self.db, self.data.isoformat(), self.id_setor)
        if not anterior:
            messagebox.showinfo("Copiar mapa", "Não há mapa anterior a esta data neste setor.")
            return
        if not messagebox.askyesno(
                "Copiar mapa",
                f"Copiar os pacientes do mapa de {mdb.iso_para_br(anterior)} para {self.data.strftime('%d/%m/%Y')}?\n\n"
                "Leitos que já têm registro neste dia não são alterados. Depois, ajuste o que mudou "
                "e remova quem teve alta."):
            return
        n = mdb.copiar_mapa(self.db, anterior, self.data.isoformat(), self.id_setor)
        self._recarregar()
        messagebox.showinfo("Copiar mapa", f"{n} registro(s) copiado(s).")

    # ------------------------------------------------------------------- exportações
    def _nome_setor(self):
        return next((mdb.rotulo_setor(s) for s in self.setores if s["id_setor"] == self.id_setor), "Todos_os_setores")

    def _exportar(self, extensao, rotulo, funcao, nome_arquivo=None, linhas=None, categoria=None,
                  abrir_automaticamente=False):
        import exportacoes
        linhas_exportacao = self.linhas if linhas is None else linhas
        if not linhas_exportacao:
            messagebox.showinfo("Exportar", "Não há leitos para exportar.")
            return
        if nome_arquivo:
            nome = nome_arquivo
        elif extensao.lower() == ".pdf":
            # O nome do setor já aparece dentro do PDF e pode ser muito longo.
            # Manter o nome do arquivo curto evita ultrapassar MAX_PATH no Windows.
            nome = f"Mapa_{self.data.strftime('%Y-%m-%d')}.pdf"
        else:
            nome = (
                f"Mapa_Nutricional_{self._nome_setor().replace(' ', '_')}_"
                f"{self.data.strftime('%Y-%m-%d')}{extensao}"
            )
        if categoria is None:
            categoria = "Mapas/Copeiras" if "Copeiras" in rotulo else "Mapas/Visitas nutricionais"
        try:
            caminho = exportacoes.gerar_exportacao(categoria, nome, funcao)
        except ImportError as e:
            messagebox.showerror("Biblioteca ausente", f"{e}\n\nInstale com:  pip install openpyxl fpdf2")
            return
        except OSError as e:
            messagebox.showerror("Exportar", f"Não foi possível gravar o arquivo:\n{e}")
            return
        except Exception as e:
            messagebox.showerror("Exportar", f"Erro ao gerar o arquivo:\n{type(e).__name__}: {e}")
            return
        if abrir_automaticamente or messagebox.askyesno(
            "Exportar",
            f"Arquivo salvo em Exportações:\n{caminho}\n\nDeseja abri-lo agora?",
            parent=self.app,
        ):
            try:
                exportacoes.abrir_arquivo(caminho)
            except Exception as exc:
                messagebox.showerror("Abrir exportação", str(exc), parent=self.app)

    def _exportar_pdf(self):
        import mapa_export as mex
        incluir_vagos = self.data >= date.today()
        if self.data == date.today():
            somente_ocupados = messagebox.askyesno(
                "Exportar PDF",
                "Deseja gerar o PDF somente com os leitos preenchidos?\n\n"
                "Sim: somente leitos com pacientes\nNão: todos os leitos",
                parent=self.app,
            )
            incluir_vagos = not somente_ocupados
        self._exportar(
            ".pdf", "PDF",
            lambda c: mex.exportar_pdf(
                c, self.linhas, self.data.isoformat(), self._nome_setor(),
                incluir_vagos=incluir_vagos, db_path=self.db
            ),
            categoria="Mapas/Visitas nutricionais",
        )

    def _importar_excel(self):
        caminho = filedialog.askopenfilename(
            parent=self.app,
            title="Selecionar planilha NutriLab",
            filetypes=[("Planilhas Excel", "*.xlsx")],
        )
        if not caminho:
            return
        try:
            from mapa_importacao_ui import abrir_previa_importacao

            def atualizar_mapa_apos_importacao(data_importada):
                if data_importada:
                    self.data = date.fromisoformat(str(data_importada))
                self._recarregar()

            abrir_previa_importacao(
                self.app, self.db, caminho, self.data.isoformat(),
                on_success=atualizar_mapa_apos_importacao,
            )
        except ImportError as exc:
            messagebox.showerror(
                "Importar XLSX",
                f"Não foi possível carregar a interface de importação: {exc}",
                parent=self.app,
            )
        except Exception as exc:
            messagebox.showerror(
                "Importar XLSX",
                f"Falha ao abrir a prévia: {type(exc).__name__}: {exc}",
                parent=self.app,
            )

    def _exportar_excel(self):
        """Exportação clínica usada pelo nutricionista durante a visita."""
        import mapa_export as mex
        incluir_vagos = self.data >= date.today()
        nome = (
            f"Mapa_Visita_Nutricional_{self._nome_setor().replace(' ', '_')}_"
            f"{self.data.strftime('%Y-%m-%d')}.xlsx"
        )
        self._exportar(
            ".xlsx", "Excel · Visita Nutricional",
            lambda c: mex.exportar_excel(
                c, self.linhas, self.data.isoformat(), self._nome_setor(),
                incluir_vagos=incluir_vagos, db_path=self.db
            ),
            nome_arquivo=nome,
            categoria="Mapas/Visitas nutricionais",
        )

    def _exportar_excel_copeiras(self):
        """Exporta todos os setores em uma única folha operacional da copa."""
        import mapa_export as mex
        data_iso = self.data.isoformat()
        linhas_copeiras = mdb.mapa_do_dia(self.db, data_iso, None)
        setor_exportado = "Todos_os_setores"
        incluir_vagos = self.data >= date.today()
        nome = (
            f"Mapa_Copeiras_Todos_os_setores_{self.data.strftime('%Y-%m-%d')}.xlsx"
        )
        self._exportar(
            ".xlsx", "Excel · Mapa das Copeiras",
            lambda c: mex.exportar_excel_copeiras(
                c, linhas_copeiras, data_iso, setor_exportado,
                incluir_vagos=incluir_vagos, db_path=self.db
            ),
            nome_arquivo=nome,
            linhas=linhas_copeiras,
            categoria="Mapas/Copeiras",
            abrir_automaticamente=True,
        )

    def _abrir_impressao(self):
        """Abre opções explícitas de setor, ocupação, papel e destino do PDF."""
        painel_existente = getattr(self, "_painel_impressao", None)
        if painel_existente is not None and painel_existente.winfo_exists():
            self._fechar_painel_impressao()
            return

        painel = ctk.CTkFrame(self.app.area_principal, fg_color=tema.BRANCO,
                              corner_radius=10, border_width=1)
        painel.pack(fill="x", padx=20, pady=(4, 10))
        self._painel_impressao = painel

        cabecalho = ctk.CTkFrame(painel, fg_color="transparent")
        cabecalho.pack(fill="x", padx=16, pady=(12, 4))
        _titulo(cabecalho, "Preparar impressão").pack(side="left")
        _btn(cabecalho, "Fechar", self._fechar_painel_impressao, 80,
             CINZA_BTN, CINZA_HOVER).pack(side="right")

        ctk.CTkLabel(
            painel, text="Selecione o recorte do mapa. A grade clínica continua com as mesmas colunas.",
            text_color=tema.SUAVE
        ).pack(anchor="w", padx=18, pady=(0, 6))

        self._grupo_impressao = tk.StringVar(master=painel, value="Todos")
        self._incluir_outros_impressao = tk.BooleanVar(master=painel, value=True)
        self._ocupacao_impressao = tk.StringVar(master=painel, value=("Ocupados" if self.data < date.today() else "Todos"))
        self._papel_impressao = tk.StringVar(master=painel, value="A4")

        rotulo_setor = ctk.CTkFrame(painel, fg_color="transparent")
        rotulo_setor.pack(fill="x", padx=16, pady=(2, 0))
        ctk.CTkLabel(rotulo_setor, text="Setores", font=ctk.CTkFont(size=11, weight="bold"),
                     text_color=tema.TEXTO).pack(side="left")
        linha_setor = ctk.CTkFrame(painel, fg_color="transparent")
        linha_setor.pack(fill="x", padx=16, pady=(2, 2))
        for rotulo, valor in (
            ("Todos os setores", "Todos"), ("Internos", "Internos"),
            ("Externos", "Externos"), ("Outros", "Outros"), ("Setor atual", "Setor atual")
        ):
            ctk.CTkRadioButton(
                linha_setor, text=rotulo, variable=self._grupo_impressao,
                value=valor
            ).pack(side="left", padx=(0, 12), pady=3)
        ctk.CTkCheckBox(
            painel, text='Incluir setores classificados como "Outros" quando o recorte for Todos',
            variable=self._incluir_outros_impressao
        ).pack(anchor="w", padx=18, pady=(2, 6))

        ctk.CTkLabel(painel, text="Ocupação", font=ctk.CTkFont(size=11, weight="bold"),
                     text_color=tema.TEXTO).pack(anchor="w", padx=18, pady=(2, 0))
        if self.data < date.today():
            ctk.CTkLabel(
                painel,
                text="Data anterior: somente leitos preenchidos selecionados por padrão. "
                     "Você pode alterar o filtro abaixo.",
                text_color=tema.SUAVE,
            ).pack(anchor="w", padx=18, pady=(0, 3))
        linha_ocupacao = ctk.CTkFrame(painel, fg_color="transparent")
        linha_ocupacao.pack(fill="x", padx=16, pady=(0, 4))
        for rotulo, valor in (
            ("Todos os leitos", "Todos"), ("Somente ocupados", "Ocupados"),
            ("Somente vazios", "Vazios")
        ):
            ctk.CTkRadioButton(
                linha_ocupacao, text=rotulo, variable=self._ocupacao_impressao,
                value=valor
            ).pack(side="left", padx=(0, 14), pady=3)

        ctk.CTkLabel(painel, text="Papel", font=ctk.CTkFont(size=11, weight="bold"),
                     text_color=tema.TEXTO).pack(anchor="w", padx=18, pady=(2, 0))
        linha_papel = ctk.CTkFrame(painel, fg_color="transparent")
        linha_papel.pack(fill="x", padx=16, pady=(0, 4))
        for rotulo, valor in (("A4 paisagem", "A4"), ("A3 paisagem", "A3")):
            ctk.CTkRadioButton(
                linha_papel, text=rotulo, variable=self._papel_impressao,
                value=valor
            ).pack(side="left", padx=(0, 14), pady=3)

        ctk.CTkLabel(
            painel,
            text=("Pré-visualizar abre o PDF; Salvar PDF grava uma cópia escolhida por você. "
                  "Imprimir no Windows aciona o leitor padrão. A abertura do leitor não confirma "
                  "que a impressora concluiu a impressão; confira a fila de impressão."),
            text_color=tema.SUAVE, wraplength=980, justify="left"
        ).pack(anchor="w", padx=18, pady=(4, 8))

        acoes = ctk.CTkFrame(painel, fg_color="transparent")
        acoes.pack(fill="x", padx=16, pady=(0, 12))
        _btn(acoes, "Pré-visualizar PDF", self._previsualizar_impressao, 150,
             CINZA_BTN, CINZA_HOVER).pack(side="left", padx=(0, 7))
        _btn(acoes, "Salvar PDF", self._salvar_pdf_impressao, 120,
             CINZA_BTN, CINZA_HOVER).pack(side="left", padx=7)
        _btn(acoes, "Imprimir no Windows", self._preparar_impressao, 190).pack(side="right")

    def _fechar_painel_impressao(self):
        painel = getattr(self, "_painel_impressao", None)
        if painel is not None:
            try:
                painel.destroy()
            except tk.TclError:
                pass
        self._painel_impressao = None

    def _linhas_filtro_impressao(self, mex):
        grupo = self._grupo_impressao.get()
        todas_linhas = mdb.mapa_do_dia(self.db, self.data.isoformat(), None)
        id_setor = self.id_setor if grupo == "Setor atual" else None
        return mex.filtrar_para_impressao(
            todas_linhas,
            grupo=grupo,
            incluir_vagos=True,
            id_setor=id_setor,
            incluir_outros=self._incluir_outros_impressao.get(),
            ocupacao=self._ocupacao_impressao.get(),
        )

    def _nome_exportacao_impressao(self):
        grupo = self._grupo_impressao.get()
        if grupo == "Setor atual":
            return self._nome_setor()
        if grupo == "Todos":
            return "Todos_os_setores"
        return "Grupo_" + grupo.replace(" ", "_")

    def _executar_exportacao_impressao(self, acao):
        import tempfile
        import mapa_export as mex
        import exportacoes

        linhas = self._linhas_filtro_impressao(mex)
        if not linhas:
            messagebox.showinfo(
                "Impressão do mapa",
                "Não há leitos que correspondam aos filtros selecionados.",
                parent=self.app,
            )
            return

        # A categoria já diferencia o tipo de mapa; não incluir o nome extenso
        # do setor no arquivo, pois pode ultrapassar o limite de caminho do Windows.
        nome_base = f"Mapa_{self.data.strftime('%Y-%m-%d')}.pdf"

        def gerar(caminho):
            mex.exportar_pdf(
                caminho, linhas, self.data.isoformat(),
                self._nome_exportacao_impressao(),
                incluir_vagos=True, db_path=self.db,
                formato_papel=self._papel_impressao.get(),
            )

        if acao == "salvar":
            nome = "Imp_" + self.data.strftime('%Y-%m-%d') + ".pdf"
            try:
                caminho = exportacoes.gerar_exportacao(
                    "Mapas/Visitas nutricionais", nome, gerar
                )
                if messagebox.askyesno(
                    "Mapa exportado",
                    f"PDF salvo em Exportações:\n{caminho}\n\nDeseja abri-lo agora?",
                    parent=self.app,
                ):
                    exportacoes.abrir_arquivo(caminho)
            except Exception as erro:
                messagebox.showerror(
                    "Exportar mapa",
                    f"Não foi possível gravar o PDF:\n{type(erro).__name__}: {erro}",
                    parent=self.app,
                )
            return

        fd, caminho = tempfile.mkstemp(prefix="NutriLab_Mapa_", suffix=".pdf")
        os.close(fd)
        try:
            gerar(caminho)
            self._arquivo_impressao = caminho
            abrir = getattr(os, "startfile", None)
            if acao == "imprimir" and abrir is not None:
                try:
                    abrir(caminho, "print")
                    messagebox.showinfo(
                        "Impressão do mapa",
                        "O PDF foi encaminhado ao comando de impressão do leitor padrão. "
                        "Verifique a fila da impressora para confirmar o envio físico.",
                        parent=self.app,
                    )
                except OSError:
                    abrir(caminho)
                    messagebox.showinfo(
                        "Impressão do Windows",
                        "O leitor padrão abriu o PDF, mas não iniciou a impressão. "
                        "Pressione Ctrl+P e confirme a impressora.",
                        parent=self.app,
                    )
            else:
                # Entrega o caminho Unicode diretamente ao shell do sistema.
                # Não montar file:// manualmente: nomes com acentos, travessão e
                # caracteres fora do ASCII devem ser resolvidos pelo Windows.
                exportacoes.abrir_arquivo(caminho)
                if acao == "imprimir":
                    messagebox.showinfo(
                        "Impressão",
                        "O PDF foi aberto. Use a função de impressão do visualizador para enviar à impressora.",
                        parent=self.app,
                    )
        except Exception as erro:
            try:
                os.remove(caminho)
            except OSError:
                pass
            messagebox.showerror(
                "Imprimir mapa",
                f"Não foi possível preparar o PDF:\n{type(erro).__name__}: {erro}",
                parent=self.app,
            )

    def _previsualizar_impressao(self):
        self._executar_exportacao_impressao("preview")

    def _salvar_pdf_impressao(self):
        self._executar_exportacao_impressao("salvar")

    def _preparar_impressao(self):
        """Aciona o visualizador/leitor padrão com comando de impressão."""
        self._executar_exportacao_impressao("imprimir")

    # ----------------------------------------------------------------------- diálogos
    def _abrir_leitos(self):
        DialogLeitos(self)

    def _abrir_adicionar_leitos(self):
        DialogAdicionarLeitos(self)

    def _abrir_ordem_setores(self):
        DialogOrdemSetores(self)

    def _abrir_config(self):
        DialogConfig(self)

    # ======================================================================= GRÁFICOS
    def mostrar_graficos(self):
        try:
            import mapa_graficos as mgr
        except ImportError as e:
            messagebox.showerror("Biblioteca ausente", f"{e}\n\nInstale com:  pip install matplotlib")
            return
        area = self._preparar_area()
        self.setores = mdb.listar_setores(self.db)
        meses = mdb.meses_com_dados(self.db)
        hoje = date.today()
        ano, mes = meses[0] if meses else (hoje.year, hoje.month)

        _titulo(area, "Gráficos do Mês").pack(anchor="w", padx=20, pady=(15, 5))
        barra = ctk.CTkFrame(area, fg_color="transparent")
        barra.pack(fill="x", padx=20, pady=4)
        self._mgr = mgr
        ctk.CTkLabel(barra, text="Mês:").pack(side="left")
        self.cb_mes = ctk.CTkComboBox(barra, values=[m.capitalize() for m in mgr.MESES], width=130, state="readonly")
        self.cb_mes.pack(side="left", padx=6)
        self.cb_mes.set(mgr.MESES[mes - 1].capitalize())
        ctk.CTkLabel(barra, text="Ano:").pack(side="left", padx=(8, 0))
        anos = sorted({a for a, _ in meses} | {hoje.year}, reverse=True)
        self.cb_ano = ctk.CTkComboBox(barra, values=[str(a) for a in anos], width=80, state="readonly")
        self.cb_ano.pack(side="left", padx=6)
        self.cb_ano.set(str(ano))
        ctk.CTkLabel(barra, text="Setor:").pack(side="left", padx=(8, 0))
        self.cb_setor_g = ctk.CTkComboBox(barra, values=["Visão geral (Internos e Externos)"] + [mdb.rotulo_setor(s) for s in self.setores],
                                          width=180, state="readonly")
        self.cb_setor_g.pack(side="left", padx=6)
        self.cb_setor_g.set("Visão geral (Internos e Externos)")
        _btn(barra, "Gerar", self._gerar_graficos, 90).pack(side="left", padx=(10, 6))
        _btn(barra, "Salvar imagens", self._salvar_graficos, 130, CINZA_BTN, CINZA_HOVER).pack(side="left")
        _btn(barra, "Configurações", self._abrir_config, 120, CINZA_BTN, CINZA_HOVER).pack(side="right")

        self.quadro_kpi = ctk.CTkFrame(area, fg_color="transparent")
        self.quadro_kpi.pack(fill="x", padx=20, pady=(8, 2))
        self.quadro_graf = ctk.CTkScrollableFrame(area, fg_color=tema.BRANCO)
        self.quadro_graf.pack(fill="both", expand=True, padx=20, pady=(4, 12))
        self._agg = self._grupos = self._grupos_png = self._painel = None
        self._gerar_graficos()

    def pausar_graficos(self):
        """Suspende animações de gráficos enquanto a página mensal está oculta."""
        painel = getattr(self, "_painel", None)
        if painel is not None:
            pausar = getattr(painel, "pausar", None)
            if callable(pausar):
                pausar()

    def descartar_graficos(self):
        """Libera painel, imagens e dados agregados quando a página mensal é removida."""
        self.pausar_graficos()
        self._painel = None
        self._imagens = []
        self._agg = None
        self._grupos = None
        self._grupos_png = None
        for atributo in ("quadro_graf", "quadro_kpi", "cb_mes", "cb_ano", "cb_setor_g"):
            setattr(self, atributo, None)

    def reativar_graficos(self):
        """Retoma a cena gráfica mantida em memória, sem gerar novamente os dados."""
        painel = getattr(self, "_painel", None)
        if painel is not None:
            retomar = getattr(painel, "retomar", None)
            if callable(retomar):
                retomar()

    def _parametros_graficos(self):
        mes = [m.capitalize() for m in self._mgr.MESES].index(self.cb_mes.get()) + 1
        ano = int(self.cb_ano.get())
        nome = self.cb_setor_g.get()
        id_setor = next((s["id_setor"] for s in self.setores if mdb.rotulo_setor(s) == nome), None)
        return ano, mes, id_setor

    def _gerar_graficos(self):
        for w in list(self.quadro_graf.winfo_children()) + list(self.quadro_kpi.winfo_children()):
            w.destroy()
        self._imagens = []
        ctk.CTkLabel(self.quadro_graf, text="Gerando gráficos...").pack(pady=20)
        self.app.update_idletasks()
        ano, mes, id_setor = self._parametros_graficos()
        regs = mdb.registros_do_mes(self.db, ano, mes, id_setor)
        self._agg = self._mgr.agregar_mes(regs, ano, mes)
        k = self._agg["kpis"]
        cartoes = [("Atendimentos", f"{k['atendimentos']}"), ("Pacientes diferentes", f"{k['pacientes_unicos']}"),
                   ("Média por dia", f"{k['media_por_dia']:.1f}".replace(".", ",")),
                   ("Dieta pastosa", f"{k['pastosa']} ({k['pastosa_pct']:.0f}%)"),
                   ("Com acompanhante", f"{k['acompanhante']} ({k['acompanhante_pct']:.0f}%)"),
                   ("Oral sem suplemento", f"{k['oral_sem_suplemento']} ({k['oral_sem_suplemento_pct']:.0f}%)"),
                   ("Oral com suplemento", f"{k['oral_com_suplemento']} ({k['oral_com_suplemento_pct']:.0f}%)"),
                   ("Dieta enteral", f"{k['enteral']} ({k['enteral_pct']:.0f}%)")]
        for rot, val in cartoes:
            cx = ctk.CTkFrame(self.quadro_kpi, fg_color=tema.BRANCO, corner_radius=8)
            cx.pack(side="left", padx=4, ipadx=8, ipady=4)
            ctk.CTkLabel(cx, text=val, font=ctk.CTkFont(size=18, weight="bold"), text_color=VERDE_ESC).pack(padx=8)
            ctk.CTkLabel(cx, text=rot, font=ctk.CTkFont(size=11), text_color=tema.SUAVE).pack(padx=8)
        self._grupos = self._mgr.especificar_por_grupo(self._agg)
        self._grupos_png = None
        self._montar_painel()

    def _grupos_para_o_estilo(self):
        if self.estilo_graficos == gl.ESTILO_ANIMADO:
            return self._grupos or []
        if self._grupos_png is None:
            try:
                self._grupos_png = self._mgr.renderizar_grupos(self._grupos or [])
            except ImportError as e:
                messagebox.showwarning("Imagens simples", f"{e}\n\nEste estilo precisa de:  pip install matplotlib\n"
                                                          "Mostrando os gráficos animados.")
                return self._grupos or []
        return self._grupos_png

    def _montar_painel(self):
        import graficos_ui
        for w in self.quadro_graf.winfo_children():
            w.destroy()
        self._painel = graficos_ui.PainelGraficos(
            self.quadro_graf, self._grupos_para_o_estilo(), self.disposicao_graficos, ritmo=self.ritmo_graficos
        )
        self._imagens = self._painel.imagens

    def aplicar_config_graficos(self):
        """Depois de salvar as Configurações: se a tela de gráficos está aberta, redesenha no novo jeito.

        Não gera os gráficos de novo (é a parte demorada): só reorganiza os que já existem.
        """
        self.ritmo_graficos.modo = self.desempenho_graficos      # vale já, mesmo com a tela de gráficos fechada
        quadro = getattr(self, "quadro_graf", None)
        try:
            aberta = quadro is not None and bool(quadro.winfo_exists()) and self._grupos is not None
        except tk.TclError:
            aberta = False
        if aberta:
            self._montar_painel()

    def _salvar_graficos(self):
        if not self._agg:
            return
        pasta = filedialog.askdirectory(title="Escolha a pasta para salvar as imagens")
        if not pasta:
            return
        try:
            caminhos = self._mgr.salvar_graficos(self._agg, pasta)
        except ImportError as e:
            messagebox.showerror("Biblioteca ausente", f"{e}\n\nInstale com:  pip install matplotlib")
            return
        except OSError as e:
            messagebox.showerror("Salvar imagens", f"Não foi possível gravar:\n{e}")
            return
        messagebox.showinfo("Salvar imagens", f"{len(caminhos)} imagens salvas em:\n{pasta}")

    # ===================================================================== SUPLEMENTOS
    def mostrar_suplementos(self):
        area = self._preparar_area()
        _titulo(area, "Suplementos (ficha técnica)").pack(anchor="w", padx=20, pady=(15, 2))
        ctk.CTkLabel(area, text="Valores por 100 mL ou 100 g, conforme a ficha técnica. O módulo define o agrupamento "
                                "da lista suspensa do mapa e dos gráficos.", text_color=tema.SUAVE).pack(anchor="w", padx=22)
        barra = ctk.CTkFrame(area, fg_color="transparent")
        barra.pack(fill="x", padx=20, pady=8)
        _btn(barra, "Novo", self._novo_suplemento, 80).pack(side="left", padx=(0, 6))
        _btn(barra, "Configurar módulos", self._configurar_modulos, 145, tema.AZUL, tema.AZUL_HOVER).pack(side="left", padx=(0, 10))
        _btn(barra, "Editar", self._editar_suplemento, 80, CINZA_BTN, CINZA_HOVER).pack(side="left", padx=(0, 6))
        _btn(barra, "Ativar/Desativar", self._alternar_suplemento, 140, CINZA_BTN, CINZA_HOVER).pack(side="left", padx=(0, 6))
        _btn(barra, "Excluir", self._excluir_suplemento, 80, VERMELHO, VERMELHO_HOVER).pack(side="left", padx=(0, 12))
        self.var_inativos = tk.IntVar(value=0)
        ctk.CTkCheckBox(barra, text="Mostrar inativos", variable=self.var_inativos,
                        command=self._recarregar_suplementos).pack(side="left")
        barra_candidatos = ctk.CTkFrame(area, fg_color="transparent")
        barra_candidatos.pack(fill="x", padx=20, pady=(0, 8))
        _btn(barra_candidatos, "Revisar candidatos das planilhas",
             self._revisar_candidatos_suplementos, 220, CINZA_BTN, CINZA_HOVER).pack(side="left")
        ctk.CTkLabel(
            barra_candidatos,
            text="Nomes ainda sem identidade/apresentação confirmadas; não são fichas liberadas.",
            text_color=tema.SUAVE, wraplength=430, justify="left",
        ).pack(side="left", padx=10)
        quadro = ctk.CTkFrame(
            area, fg_color=tema.BRANCO, border_width=1,
            border_color=tema.BORDA, corner_radius=14
        )
        quadro.pack(fill="both", expand=True, padx=20, pady=(0, 12))
        cols = [("nome", "Nome", 200, "w"), ("modulo", "Módulo", 190, "w"), ("emb", "Embalagem", 90, "center"),
                ("kcal", "kcal/100", 65, "center"), ("ptn", "ptn/100", 65, "center"), ("lip", "lip/100", 65, "center"),
                ("carb", "carb/100", 70, "center"), ("sod", "sód/100", 70, "center"), ("preco", "Preço (R$)", 80, "center"),
                ("sit", "Situação", 70, "center")]
        self.tree_sup = ttk.Treeview(quadro, columns=[c[0] for c in cols], show="headings", style=ESTILO_TREE,
                                     selectmode="browse")
        for chave, titulo, larg, anc in cols:
            self.tree_sup.heading(chave, text=titulo)
            self.tree_sup.column(chave, width=larg, anchor=anc, stretch=chave in ("nome", "modulo"))
        self.tree_sup.tag_configure("inativo", foreground=tema.cor_atual(tema.SUAVE))
        rol = ttk.Scrollbar(quadro, orient="vertical", command=self.tree_sup.yview)
        self.tree_sup.configure(yscrollcommand=rol.set)
        self.tree_sup.pack(side="left", fill="both", expand=True, padx=(6, 0), pady=6)
        self.lbl_sup_vazio = ctk.CTkLabel(
            quadro,
            text="Nenhum suplemento com dados técnicos cadastrados para exibir.",
            text_color=tema.SUAVE, font=ctk.CTkFont(size=12),
        )
        rol.pack(side="right", fill="y", pady=6)
        self.tree_sup.bind("<Double-1>", lambda e: self._editar_suplemento())
        self._recarregar_suplementos()

    def _recarregar_suplementos(self):
        self.tree_sup.delete(*self.tree_sup.get_children())
        self._sups = [
            s for s in mdb.listar_suplementos(
                self.db, apenas_ativos=not self.var_inativos.get()
            )
            if mdb.suplemento_tem_dados(s)
        ]
        if self._sups:
            # Esvaziar o texto também funciona com widgets/fakes que não
            # implementam place_forget; o rótulo deixa de ficar visível.
            self.lbl_sup_vazio.configure(text="")
            if hasattr(self.lbl_sup_vazio, "place_forget"):
                self.lbl_sup_vazio.place_forget()
        else:
            self.lbl_sup_vazio.configure(
                text="Nenhum suplemento com dados técnicos cadastrados para exibir."
            )
            self.lbl_sup_vazio.place(relx=0.5, rely=0.5, anchor="center")
        for s in self._sups:
            emb = f"{_fmt(s['emb_qtd']).replace(',0', '')} {s['emb_un']}" if s["emb_qtd"] else ""
            self.tree_sup.insert("", "end", iid=str(s["id_suplemento"]), tags=() if s["ativo"] else ("inativo",),
                                 values=(s["nome"], s["modulo"] or "", emb, _fmt(s["kcal_100"]), _fmt(s["ptn_100"]),
                                         _fmt(s["lip_100"]), _fmt(s["carb_100"]), _fmt(s["sod_100"]),
                                         _fmt(s["preco"], 2), "Ativo" if s["ativo"] else "Inativo"))

    def _sup_selecionado(self):
        sel = self.tree_sup.selection()
        if not sel:
            messagebox.showinfo("Suplementos", "Selecione um suplemento na lista.")
            return None
        return next((s for s in self._sups if str(s["id_suplemento"]) == sel[0]), None)

    def _novo_suplemento(self):
        DialogSuplemento(self, None)

    def _revisar_candidatos_suplementos(self):
        DialogCandidatosSuplementos(self)

    def _configurar_modulos(self):
        DialogModulosSuplementos(self)

    def _editar_suplemento(self):
        s = self._sup_selecionado()
        if s:
            DialogSuplemento(self, s)

    def _alternar_suplemento(self):
        s = self._sup_selecionado()
        if s:
            mdb.alterar_suplemento_ativo(self.db, s["id_suplemento"], not s["ativo"])
            self._recarregar_suplementos()

    def _excluir_suplemento(self):
        s = self._sup_selecionado()
        if not s:
            return
        if messagebox.askyesno("Excluir", f"Excluir '{s['nome']}'?\n\nSe já foi usado em algum mapa "
                                          "ou estiver vinculado a uma denominação/alias das planilhas, ele será apenas "
                                          "desativado, para preservar os vínculos e o histórico."):
            apagou = mdb.remover_suplemento(self.db, s["id_suplemento"])
            if not apagou:
                messagebox.showinfo("Suplementos", "O cadastro tem histórico de uso ou vínculo com candidato/alias e foi apenas desativado para preservar essas referências.")
            self._recarregar_suplementos()


# =============================================================================== DIÁLOGOS
class _Janela(ctk.CTkFrame):
    """Conteúdo de uma guia lateral; não cria janela Toplevel nem captura o foco."""

    def __init__(self, ui, titulo, geometria, largura=520, painel_ja_aberto=False,
                 painel_modal=False, janela_modal=None):
        self.ui = ui
        self.app = getattr(ui, "app", None)
        if self.app is None and hasattr(ui, "ui"):
            self.app = getattr(ui.ui, "app", None)
        if janela_modal is not None:
            self._janela_modal=janela_modal;self._painel_frame=None;self._painel_externo=False;pai=janela_modal
        elif painel_ja_aberto and self.app is not None:
            self._janela_modal=None;self._painel_frame=getattr(self.app,"_painel_edicao_frame",None)
            self._painel_externo=self._painel_frame is not None;pai=self._painel_frame or self.app
        elif painel_modal and self.app is not None and hasattr(self.app,"abrir_painel_modal"):
            self._janela_modal=None;self._painel_externo=True
            self._painel_frame=self.app.abrir_painel_modal(titulo,lambda:None,largura=largura);pai=self._painel_frame
        else:
            self._janela_modal=None;self._painel_externo=bool(self.app and hasattr(self.app,"abrir_painel_lateral"))
            if self._painel_externo:
                self._painel_frame = self.app.abrir_painel_lateral(
                    titulo, lambda: None, largura=largura
                )
                pai = self._painel_frame
            else:
                self._painel_frame = None
                pai = self.app or ui
        super().__init__(pai, fg_color="transparent")
        self.pack(fill="both", expand=True)

    def title(self, *_args):
        return None

    def geometry(self, *_args):
        return None

    def attributes(self, *_args, **_kwargs):
        return None

    def transient(self, *_args):
        return None

    def grab_set(self):
        return None

    def protocol(self, *_args):
        return None

    def resizable(self, *_args):
        return None

    def destroy(self):
        if getattr(self, "_destroy_em_progresso", False):
            return super().destroy()
        if self._painel_externo and self._painel_frame is not None:
            try:
                if getattr(self._painel_frame, "_fechando_painel", False):
                    return super().destroy()
                self._destroy_em_progresso = True
                self.app.fechar_painel_lateral(self._painel_frame)
                return
            except (tk.TclError, AttributeError):
                pass
        return super().destroy()


class DialogConfig(_Janela):
    def __init__(self, ui):
        super().__init__(ui, "Configurações do Mapa", "600x680")
        ctk.CTkLabel(self, text="Critério de IMC para idosos (60 anos ou mais):").pack(anchor="w", padx=20, pady=(20, 2))
        self.cb_imc = ctk.CTkComboBox(self, values=list(nc.CRITERIOS_IMC_IDOSO.values()), width=500, state="readonly")
        self.cb_imc.pack(padx=20)
        self.cb_imc.set(nc.CRITERIOS_IMC_IDOSO.get(ui.criterio_idoso, nc.CRITERIOS_IMC_IDOSO["lipschitz"]))
        ctk.CTkLabel(self, text="Equação de altura a partir da altura do joelho, 60 anos ou mais:").pack(
            anchor="w", padx=20, pady=(16, 2))
        self.cb_alt = ctk.CTkComboBox(self, values=list(nc.METODOS_ALTURA_IDOSO.values()), width=500, state="readonly")
        self.cb_alt.pack(padx=20)
        self.cb_alt.set(nc.METODOS_ALTURA_IDOSO.get(ui.metodo_altura_idoso, nc.METODOS_ALTURA_IDOSO["chumlea1985"]))
        ctk.CTkLabel(self, text="Vale para os próximos registros e cálculos. Registros antigos não mudam.",
                     text_color=tema.SUAVE).pack(anchor="w", padx=20, pady=(12, 0))
        ctk.CTkLabel(self, text="Gráficos do mês (os gráficos ficam agrupados por assunto):").pack(
            anchor="w", padx=20, pady=(16, 2))
        self.cb_graf = ctk.CTkComboBox(self, values=list(gl.ROTULOS_DISPOSICAO.values()), width=500, state="readonly")
        self.cb_graf.pack(padx=20)
        self.cb_graf.set(gl.ROTULOS_DISPOSICAO[ui.disposicao_graficos])
        ctk.CTkLabel(self, text="Estilo dos gráficos:").pack(anchor="w", padx=20, pady=(16, 2))
        self.cb_estilo = ctk.CTkComboBox(self, values=list(gl.ROTULOS_ESTILO.values()), width=500, state="readonly")
        self.cb_estilo.pack(padx=20)
        self.cb_estilo.set(gl.ROTULOS_ESTILO[ui.estilo_graficos])
        ctk.CTkLabel(self, text="Animação dos gráficos (para computadores mais lentos):").pack(
            anchor="w", padx=20, pady=(16, 2))
        self.cb_desempenho = ctk.CTkComboBox(self, values=list(gl.ROTULOS_DESEMPENHO.values()), width=500,
                                             state="readonly", command=self._atualizar_texto_ritmo)
        self.cb_desempenho.pack(padx=20)
        self.cb_desempenho.set(gl.ROTULOS_DESEMPENHO[ui.desempenho_graficos])
        self.lb_ritmo = ctk.CTkLabel(self, text="", text_color=tema.SUAVE, wraplength=500, justify="left")
        self.lb_ritmo.pack(anchor="w", padx=20, pady=(4, 0))
        self._atualizar_texto_ritmo()
        ctk.CTkLabel(
            self, text="Fórmulas nutricionais enterais",
            font=tema.fonte(13, "bold"), text_color=tema.VERDE_ESC,
        ).pack(anchor="w", padx=20, pady=(12, 2))
        ctk.CTkLabel(
            self,
            text="Cadastre a ficha técnica da fórmula com os valores por 100 mL. Depois, adicione "
                 "a fórmula à suplementação do leito; no PEP, o volume-alvo será calculado "
                 "pelo peso nutricional e pelas metas de energia e proteína.",
            text_color=tema.SUAVE, wraplength=540, justify="left",
        ).pack(anchor="w", padx=20, pady=(0, 6))
        _btn(
            self, "Adicionar fórmula nutricional",
            self._adicionar_formula_nutricional, 230,
        ).pack(anchor="w", padx=20, pady=(0, 8))
        _btn(self, "Salvar", self._salvar, 120).pack(pady=16)

    def _adicionar_formula_nutricional(self):
        """Abre o cadastro como modal sobre as configurações, preservando a tela pai."""
        dados_iniciais = {
            "modulo": "Fórmula enteral",
            "emb_un": "ml",
            "tipo_formula": "nao_informado",
            "classificacao_nutricional": "nao_informado",
            "grau_hidrolise": "nao_informado",
            "tipo_fibra": "nao_informado",
        }
        if self.app is not None and hasattr(self.app, "abrir_painel_modal"):
            self.app.abrir_painel_modal(
                "Cadastrar fórmula enteral",
                lambda: DialogSuplemento(
                    self.ui, dados_iniciais, painel_ja_aberto=True
                ),
                largura=760,
            )
        else:
            DialogSuplemento(self.ui, dados_iniciais)

    def _atualizar_texto_ritmo(self, *_):
        """Diz, em frase simples, o que o modo escolhido faz. No automático mostra o que o programa está fazendo
        agora neste computador (ele pode ter reduzido a animação por conta própria)."""
        modo = gl.rotulo_para_desempenho(self.cb_desempenho.get())
        ritmo = self.ui.ritmo_graficos
        if ritmo.modo != modo:            # o modo escolhido ainda não foi salvo: mostra como ele começaria
            ritmo = gl.Ritmo.do_sistema(modo)
        texto = ritmo.descricao()
        if modo == gl.DESEMPENHO_AUTOMATICO and ritmo.nivel != gl.NIVEL_COMPLETO:
            texto += " Para tentar de novo com a animação completa, escolha Completo."
        self.lb_ritmo.configure(text=texto)

    def _salvar(self):
        for chave, rot in nc.CRITERIOS_IMC_IDOSO.items():
            if rot == self.cb_imc.get():
                mdb.salvar_config(self.ui.db, "criterio_idoso", chave)
        for chave, rot in nc.METODOS_ALTURA_IDOSO.items():
            if rot == self.cb_alt.get():
                mdb.salvar_config(self.ui.db, "metodo_altura_idoso", chave)
        mdb.salvar_config(self.ui.db, gl.CHAVE_CONFIG, gl.rotulo_para_disposicao(self.cb_graf.get()))
        mdb.salvar_config(self.ui.db, gl.CHAVE_ESTILO, gl.rotulo_para_estilo(self.cb_estilo.get()))
        mdb.salvar_config(self.ui.db, gl.CHAVE_DESEMPENHO, gl.rotulo_para_desempenho(self.cb_desempenho.get()))
        self.destroy()
        self.ui.aplicar_config_graficos()


class DialogLeitos(_Janela):
    def __init__(self, ui):
        super().__init__(ui, "Leitos e setores", "560x600")
        self.setores = mdb.listar_setores(ui.db)
        topo = ctk.CTkFrame(self, fg_color="transparent")
        topo.pack(fill="x", padx=16, pady=(14, 4))
        ctk.CTkLabel(topo, text="Setor:").pack(side="left")
        self.cb_setor = ctk.CTkComboBox(topo, values=[mdb.rotulo_setor(s) for s in self.setores], width=200, state="readonly",
                                        command=lambda v: self._recarregar())
        self.cb_setor.pack(side="left", padx=6)
        atual = next((mdb.rotulo_setor(s) for s in self.setores if s["id_setor"] == ui.id_setor),
                      mdb.rotulo_setor(self.setores[0]))
        self.cb_setor.set(atual)
        self._mostrar_inativos = False
        self.chk_mostrar_inativos = ctk.CTkCheckBox(
            self, text="Mostrar leitos arquivados/inativos",
            command=self._alternar_mostrar_inativos,
        )
        self.chk_mostrar_inativos.pack(anchor="w", padx=20, pady=(2, 4))
        self.e_novo_setor = ctk.CTkEntry(topo, width=130, placeholder_text="Novo setor")
        self.e_novo_setor.pack(side="left", padx=(12, 4))
        _btn(topo, "Criar", self._criar_setor, 60, CINZA_BTN, CINZA_HOVER).pack(side="left")

        quadro = ctk.CTkFrame(self, fg_color=tema.BRANCO)
        quadro.pack(fill="both", expand=True, padx=16, pady=6)
        self.tree = ttk.Treeview(quadro, columns=("codigo", "situacao"), show="headings", style=ESTILO_TREE,
                                 selectmode="browse", height=10)
        self.tree.heading("codigo", text="Leito")
        self.tree.heading("situacao", text="Situação")
        self.tree.column("codigo", width=300, anchor="w")
        self.tree.column("situacao", width=120, anchor="center")
        self.tree.tag_configure("inativo", foreground=tema.SUAVE)
        self.tree.pack(fill="both", expand=True, padx=6, pady=6)

        um = ctk.CTkFrame(self, fg_color="transparent")
        um.pack(fill="x", padx=16, pady=2)
        self.e_codigo = ctk.CTkEntry(um, width=150, placeholder_text="Código do leito")
        self.e_codigo.pack(side="left")
        _btn(um, "Adicionar", self._adicionar, 100).pack(side="left", padx=6)
        _btn(um, "Ativar/Desativar", self._alternar, 130, CINZA_BTN, CINZA_HOVER).pack(side="left")
        _btn(um, "Excluir/arquivar", self._remover, 125, VERMELHO, VERMELHO_HOVER).pack(side="left", padx=6)

        seq = ctk.CTkFrame(self, fg_color="transparent")
        seq.pack(fill="x", padx=16, pady=(8, 14))
        ctk.CTkLabel(seq, text="Gerar sequência:").pack(side="left")
        self.e_pref = ctk.CTkEntry(seq, width=60, placeholder_text="Prefixo")
        self.e_pref.pack(side="left", padx=4)
        self.e_de = ctk.CTkEntry(seq, width=50, placeholder_text="de")
        self.e_de.pack(side="left", padx=2)
        self.e_ate = ctk.CTkEntry(seq, width=50, placeholder_text="até")
        self.e_ate.pack(side="left", padx=2)
        _btn(seq, "Gerar", self._gerar, 70, CINZA_BTN, CINZA_HOVER).pack(side="left", padx=6)
        _btn(self, "Fechar", self._fechar, 100, CINZA_BTN, CINZA_HOVER).pack(pady=(0, 12))
        self.protocol("WM_DELETE_WINDOW", self._fechar)
        self._recarregar()

    def _id_setor(self):
        return next(s["id_setor"] for s in self.setores if mdb.rotulo_setor(s) == self.cb_setor.get())

    def _alternar_mostrar_inativos(self):
        self._mostrar_inativos = not self._mostrar_inativos
        self._recarregar()

    def _recarregar(self):
        self.tree.delete(*self.tree.get_children())
        mostrar_inativos = self._mostrar_inativos
        self.leitos = mdb.listar_leitos(
            self.ui.db, self._id_setor(), apenas_ativos=not mostrar_inativos
        )
        for l in self.leitos:
            self.tree.insert("", "end", iid=str(l["id_leito"]), values=(l["codigo"], "Ativo" if l["ativo"] else "Inativo"),
                             tags=() if l["ativo"] else ("inativo",))

    def _fechar(self):
        """Atualiza a tela do mapa (leitos/setores mudaram) e fecha."""
        self.ui.id_setor = self._id_setor()
        self.destroy()
        self.ui.mostrar_mapa()

    def _criar_setor(self):
        try:
            mdb.criar_setor(self.ui.db, self.e_novo_setor.get())
        except ValueError as e:
            messagebox.showwarning("Setor", str(e), parent=self)
            return
        self.setores = mdb.listar_setores(self.ui.db)
        self.cb_setor.configure(values=[mdb.rotulo_setor(s) for s in self.setores])
        self.cb_setor.set(self.e_novo_setor.get().strip())
        _set_entry(self.e_novo_setor, "")
        self._recarregar()

    def _adicionar(self):
        try:
            mdb.criar_leito(self.ui.db, self._id_setor(), self.e_codigo.get())
        except ValueError as e:
            messagebox.showwarning("Leito", str(e), parent=self)
            return
        _set_entry(self.e_codigo, "")
        self._recarregar()

    def _gerar(self):
        de, ate = nc.parse_num(self.e_de.get()), nc.parse_num(self.e_ate.get())
        if de is None or ate is None:
            messagebox.showwarning("Sequência", "Informe os números inicial e final.", parent=self)
            return
        try:
            n = mdb.criar_leitos_sequencia(self.ui.db, self._id_setor(), self.e_pref.get().strip(), int(de), int(ate))
        except ValueError as e:
            messagebox.showwarning("Sequência", str(e), parent=self)
            return
        messagebox.showinfo("Sequência", f"{n} leito(s) criado(s).", parent=self)
        self._recarregar()

    def _leito_sel(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("Leitos", "Selecione um leito.", parent=self)
            return None
        return next(l for l in self.leitos if str(l["id_leito"]) == sel[0])

    def _alternar(self):
        l = self._leito_sel()
        if l:
            mdb.alterar_leito_ativo(self.ui.db, l["id_leito"], not l["ativo"])
            self._recarregar()

    def _remover(self):
        l = self._leito_sel()
        if not l:
            return
        pergunta = (
            f"Retirar o leito {l['codigo']} do cadastro ativo?\n\n"
            "Se nunca teve histórico, o cadastro será excluído. "
            "Se já teve pacientes, será arquivado para preservar os registros antigos. "
            "Leitos arquivados ficam ocultos; marque 'Mostrar leitos arquivados/inativos' para consultá-los."
        )
        if not messagebox.askyesno("Excluir/arquivar leito", pergunta, parent=self):
            return
        try:
            excluido = mdb.remover_leito(self.ui.db, l["id_leito"])
        except ValueError as erro:
            messagebox.showwarning("Leito em uso", str(erro), parent=self)
            return
        if excluido:
            messagebox.showinfo("Leitos", f"Leito {l['codigo']} excluído do cadastro.", parent=self)
        else:
            messagebox.showinfo(
                "Leitos", f"Leito {l['codigo']} arquivado. O histórico clínico foi preservado.",
                parent=self,
            )
        self._recarregar()


class DialogAdicionarLeitos(_Janela):
    """Cadastro de leitos em vários intervalos e com setores personalizados."""
    def __init__(self, ui):
        super().__init__(ui, "Adicionar leitos", "620x650")
        self.setores = mdb.listar_setores(ui.db)
        self.linhas_intervalos = []

        ctk.CTkLabel(
            self, text="Escolha ou informe o setor onde os leitos serão adicionados.",
            font=ctk.CTkFont(size=14, weight="bold")
        ).pack(anchor="w", padx=22, pady=(18, 4))
        ctk.CTkLabel(self, text="Setor").pack(anchor="w", padx=22, pady=(10, 2))
        self.cb_setor = ctk.CTkComboBox(
            self, values=[mdb.rotulo_setor(x) for x in self.setores],
            width=560, state="normal"
        )
        self.cb_setor.pack(padx=22, anchor="w")
        atual = next(
            (mdb.rotulo_setor(x) for x in self.setores if x["id_setor"] == ui.id_setor),
            None,
        )
        self.cb_setor.set(atual or (mdb.rotulo_setor(self.setores[0]) if self.setores else ""))

        ctk.CTkLabel(
            self, text="Cadastre todos os intervalos deste setor. Você pode pular numerações.",
            font=ctk.CTkFont(size=12, weight="bold")
        ).pack(anchor="w", padx=22, pady=(16, 4))
        self.intervalos_scroll = ctk.CTkScrollableFrame(
            self, height=260, fg_color="transparent"
        )
        self.intervalos_scroll.pack(fill="both", expand=True, padx=16, pady=(0, 4))
        self._adicionar_intervalo()
        # Compatibilidade com integrações e testes que ainda preenchem o
        # primeiro intervalo pelo contrato antigo do diálogo.
        self.e_de = self.linhas_intervalos[0]["de"]
        self.e_ate = self.linhas_intervalos[0]["ate"]

        _btn(
            self, "＋ Adicionar outro intervalo", self._adicionar_intervalo,
            220, CINZA_BTN, CINZA_HOVER
        ).pack(anchor="w", padx=22, pady=(4, 6))
        ctk.CTkLabel(
            self,
            text="Para cadastrar um único leito, repita o número nos campos “Do leito” e “Até o leito”. "
                 "Intervalos já existentes serão preservados.",
            text_color=tema.SUAVE, wraplength=560, justify="left"
        ).pack(anchor="w", padx=22, pady=(2, 8))
        _btn(self, "Adicionar leitos", self._adicionar, 180).pack(pady=(8, 6))
        _btn(self, "Cancelar", self._fechar, 100, CINZA_BTN, CINZA_HOVER).pack(pady=(0, 12))
        self.protocol("WM_DELETE_WINDOW", self._fechar)

    def _renumerar_intervalos(self):
        for indice, item in enumerate(self.linhas_intervalos, 1):
            item["rotulo"].configure(text=f"Intervalo {indice}")

    def _adicionar_intervalo(self):
        linha = ctk.CTkFrame(self.intervalos_scroll, fg_color=tema.BRANCO,
                             corner_radius=10, border_width=1,
                             border_color=tema.BORDA)
        linha.pack(fill="x", padx=4, pady=4)
        rotulo = ctk.CTkLabel(
            linha, text="", width=95,
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color=tema.VERDE_ESC,
        )
        rotulo.pack(side="left", padx=(10, 4), pady=10)
        ctk.CTkLabel(linha, text="Do leito").pack(side="left", padx=(3, 2))
        e_de = ctk.CTkEntry(linha, width=82, placeholder_text="Ex.: 10")
        e_de.pack(side="left", padx=(2, 8), pady=8)
        ctk.CTkLabel(linha, text="Até o leito").pack(side="left", padx=(2, 2))
        e_ate = ctk.CTkEntry(linha, width=82, placeholder_text="Ex.: 15")
        e_ate.pack(side="left", padx=(2, 6), pady=8)
        item = {"frame": linha, "rotulo": rotulo, "de": e_de, "ate": e_ate}
        self.linhas_intervalos.append(item)
        if len(self.linhas_intervalos) > 1:
            _btn(
                linha, "Remover", lambda alvo=item: self._remover_intervalo(alvo),
                75, VERMELHO, VERMELHO_HOVER
            ).pack(side="right", padx=8, pady=6)
        self._renumerar_intervalos()
        return item

    def _remover_intervalo(self, item):
        if len(self.linhas_intervalos) <= 1:
            return
        self.linhas_intervalos.remove(item)
        item["frame"].destroy()
        self._renumerar_intervalos()

    def _fechar(self):
        self.destroy()

    def _obter_intervalos(self):
        intervalos = []
        for indice, item in enumerate(self.linhas_intervalos, 1):
            bruto_de = item["de"].get().strip()
            bruto_ate = item["ate"].get().strip()
            if not bruto_de and not bruto_ate:
                continue
            de, ate = nc.parse_num(bruto_de), nc.parse_num(bruto_ate)
            if (
                de is None or ate is None or int(de) != de or int(ate) != ate
                or de < 1 or ate < de or ate - de + 1 > 500
            ):
                raise ValueError(
                    f"Confira o intervalo {indice}: use números inteiros positivos, "
                    "com início menor ou igual ao fim e até 500 leitos por intervalo."
                )
            intervalos.append((int(de), int(ate)))
        if not intervalos:
            raise ValueError("Informe pelo menos um intervalo de leitos.")
        return intervalos

    def _adicionar(self):
        try:
            intervalos = self._obter_intervalos()
        except (TypeError, ValueError) as erro:
            messagebox.showwarning("Adicionar leitos", str(erro), parent=self)
            return

        nome_setor = " ".join(self.cb_setor.get().split())
        if not nome_setor:
            messagebox.showwarning(
                "Adicionar leitos", "Selecione um setor ou digite o nome de um novo setor.",
                parent=self,
            )
            return
        chave = nome_setor.casefold()
        setor = next(
            (s for s in self.setores
             if mdb.rotulo_setor(s).strip().casefold() == chave
             or str(s.get("nome") or "").strip().casefold() == chave),
            None,
        )
        try:
            id_setor = setor["id_setor"] if setor else mdb.criar_setor(self.ui.db, nome_setor)
            total = mdb.criar_leitos_intervalos(self.ui.db, id_setor, intervalos)
        except ValueError as erro:
            messagebox.showwarning("Adicionar leitos", str(erro), parent=self)
            return
        self.ui.id_setor = id_setor
        messagebox.showinfo(
            "Leitos adicionados",
            f"{total} novo(s) leito(s) adicionado(s) ao setor “{nome_setor}”.",
            parent=self,
        )
        self.destroy()
        self.ui.mostrar_mapa()


class DialogOrdemSetores(_Janela):
    """Permite ordenar setores dentro dos grupos Internos e Externos para o mapa geral e impressão."""
    def __init__(self, ui):
        super().__init__(ui, "Ordem do mapa geral e impressão", "560x560")
        ctk.CTkLabel(self, text="Organize a ordem em que os setores aparecem no mapa geral e nos arquivos PDF/Excel.",
                     wraplength=510, justify="left").pack(anchor="w", padx=20, pady=(18, 8))
        ctk.CTkLabel(self, text="A ordem é ajustada dentro de cada grupo: Internos e Externos.",
                     text_color=tema.SUAVE).pack(anchor="w", padx=20, pady=(0, 8))
        quadro = ctk.CTkFrame(self, fg_color=tema.BRANCO)
        quadro.pack(fill="both", expand=True, padx=20, pady=6)
        self.tree = ttk.Treeview(quadro, columns=("grupo", "setor"), show="headings",
                                 style=ESTILO_TREE, selectmode="browse", height=12)
        self.tree.heading("grupo", text="Grupo")
        self.tree.heading("setor", text="Setor")
        self.tree.column("grupo", width=110, anchor="center")
        self.tree.column("setor", width=330, anchor="w")
        self.tree.pack(fill="both", expand=True, padx=6, pady=6)
        acoes = ctk.CTkFrame(self, fg_color="transparent")
        acoes.pack(fill="x", padx=20, pady=8)
        _btn(acoes, "↑ Subir", self._subir, 110, CINZA_BTN, CINZA_HOVER).pack(side="left", padx=4)
        _btn(acoes, "↓ Descer", self._descer, 110, CINZA_BTN, CINZA_HOVER).pack(side="left", padx=4)
        _btn(acoes, "Fechar", self._fechar, 100, CINZA_BTN, CINZA_HOVER).pack(side="right", padx=4)
        self.protocol("WM_DELETE_WINDOW", self._fechar)
        self._recarregar()

    def _recarregar(self, selecionar=None):
        self.setores = mdb.listar_setores(self.ui.db)
        self.tree.delete(*self.tree.get_children())
        for setor in self.setores:
            grupo = setor.get("grupo") or "Outros"
            self.tree.insert("", "end", iid=str(setor["id_setor"]),
                             values=(grupo, mdb.rotulo_setor(setor)))
        if selecionar and any(str(x["id_setor"]) == str(selecionar) for x in self.setores):
            self.tree.selection_set(str(selecionar))

    def _mover(self, direcao):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("Ordem dos setores", "Selecione um setor para mover.", parent=self)
            return
        id_setor = int(sel[0])
        mdb.alterar_ordem_setor(self.ui.db, id_setor, direcao)
        self._recarregar(id_setor)

    def _subir(self):
        self._mover(-1)

    def _descer(self):
        self._mover(1)

    def _fechar(self):
        self.destroy()
        self.ui.mostrar_mapa()



class DialogPreparacoesSuplemento(ctk.CTkToplevel):
    REFEICOES = ("Desjejum", "Colação", "Almoço", "Lanche da tarde", "Jantar", "Ceia")

    def __init__(self, formulario, indice, item, ao_salvar=None):
        super().__init__(formulario.winfo_toplevel())
        self.formulario, self.indice, self.item = formulario, indice, dict(item)
        self.ao_salvar = ao_salvar
        self.title("Preparações e diluições")
        self.geometry("900x680")
        self.minsize(820, 480)
        self.resizable(True, True)
        self.transient(formulario.winfo_toplevel())
        self.grab_set()
        self.enteral = formulario.seg_via.get() == "Enteral" and str(item.get("unidade") or "").lower() == "ml"
        try:
            from suplementos_planejamento import volume_atual_por_oferta
            self.volume_anterior = volume_atual_por_oferta(item, formulario.data_iso) or 0.0
        except Exception:
            self.volume_anterior = item.get("ml_oferta") or item.get("volume_inicial_ml") or 0.0
        ctk.CTkLabel(self, text=f"Distribuição de {item.get('nome', 'suplemento')} por preparação",
                     font=tema.fonte(16, "bold"), text_color=tema.VERDE).pack(anchor="w", padx=16, pady=(14, 4))
        ctk.CTkLabel(self, text=(
            "Marque cada refeição e informe a dose e os volumes de água. Campo de água em branco significa "
            "não informado; digite 0 quando confirmar que não houve adição/oferta."
        ), wraplength=710, justify="left", text_color=tema.SUAVE).pack(anchor="w", padx=16, pady=(0, 10))
        if str(item.get("unidade") or "").lower() == "g" and item.get("gramas_por_medida"):
            medida = float(item["gramas_por_medida"])
            rotulo_medida = item.get("rotulo_medida") or "medida"
            ctk.CTkLabel(self, text=f"Referência do cadastro: 1 {rotulo_medida} = {_fmt(medida, 2)} g. "
                           "As doses digitadas em gramas serão apresentadas também em medidas.",
                wraplength=710, justify="left", text_color=tema.SUAVE
            ).pack(anchor="w", padx=16, pady=(0, 8))
        self.var_batido_fruta = tk.IntVar(value=int(bool(item.get("batido_fruta"))))
        ctk.CTkCheckBox(
            self, text="Bater com fruta", variable=self.var_batido_fruta,
        ).pack(anchor="w", padx=18, pady=(0, 8))
        cab = ctk.CTkFrame(self, fg_color="transparent")
        cab.pack(fill="x", padx=16)
        for texto, largura in (("Refeição", 145), ("Dose por administração (" + str(item.get("unidade") or "un.") + ")", 145),
                               ("Água da dose (mL)", 115), ("Água separada (mL)", 115), ("Horário", 80)):
            ctk.CTkLabel(cab, text=texto, width=largura, anchor="w").pack(side="left", padx=2)
        aliases_refeicao = {
            "desjejum": "Desjejum", "colacao": "Colação", "colação": "Colação", "lanche da manhã": "Colação",
            "almoco": "Almoço", "almoço": "Almoço", "lanche": "Lanche da tarde",
            "jantar": "Jantar", "ceia": "Ceia",
        }
        existentes = {
            aliases_refeicao.get(str(p.get("refeicao") or "").strip().casefold(), str(p.get("refeicao"))): p
            for p in item.get("preparacoes", [])
        }
        self.linhas = []
        for refeicao in self.REFEICOES:
            linha = ctk.CTkFrame(self, fg_color="transparent")
            linha.pack(fill="x", padx=16, pady=2)
            var = tk.IntVar(value=int(refeicao in existentes))
            ctk.CTkCheckBox(linha, text=refeicao, variable=var, width=150,
                            command=self._atualizar_total).pack(side="left", padx=3)
            prep = existentes.get(refeicao, {})
            campos = []
            for chave, largura in (("dose", 105), ("agua_adicionada_ml", 125), ("agua_separada_ml", 125), ("horario", 90)):
                ent = ctk.CTkEntry(linha, width=largura, placeholder_text="HH:MM" if chave == "horario" else "")
                ent.pack(side="left", padx=2)
                valor = prep.get(chave)
                if chave == "dose" and self.enteral and item.get("progressao_autorizada"):
                    valor = self.volume_anterior
                if valor not in (None, ""):
                    ent.insert(0, str(valor).replace(".", ",") if chave != "horario" else str(valor))
                ent.bind("<KeyRelease>", lambda _e: self._atualizar_total())
                campos.append(ent)
            self.linhas.append((refeicao, var, *campos))
        self.frm_progressao = None
        self.var_progressao = None
        self.e_meta_ml = None
        self.cb_incremento = None
        self.e_data_inicio = None
        self.lbl_previsao = None
        self.lbl_motivo_regressao = None
        self.t_motivo_regressao = None
        if self.enteral:
            self.frm_progressao = ctk.CTkFrame(self, fg_color="transparent")
            self.frm_progressao.pack(fill="x", padx=16, pady=(4, 2))
            self.var_progressao = tk.IntVar(value=int(bool(item.get("progressao_autorizada"))))
            ctk.CTkCheckBox(self.frm_progressao, text="Registrar plano de progressão enteral",
                            variable=self.var_progressao, command=self._atualizar_total).pack(anchor="w", pady=(0, 4))
            linha_meta = ctk.CTkFrame(self.frm_progressao, fg_color="transparent")
            linha_meta.pack(fill="x", pady=2)
            ctk.CTkLabel(linha_meta, text="Meta por oferta (mL)", width=155, anchor="w").pack(side="left")
            meta_salva = nc.parse_num(item.get("meta_ml_oferta"))
            meta_atual = max(meta_salva or 0, float(self.volume_anterior or 0)) or ""
            self.e_meta_ml = ctk.CTkEntry(linha_meta, width=100)
            if meta_atual not in (None, ""):
                self.e_meta_ml.insert(0, str(meta_atual).replace(".", ","))
            self.e_meta_ml.pack(side="left", padx=(0, 12))
            ctk.CTkLabel(linha_meta, text="Acréscimo por oferta/dia").pack(side="left", padx=(0, 5))
            self.cb_incremento = ctk.CTkComboBox(
                linha_meta, values=["Selecione", "30", "40"], width=95, state="readonly"
            )
            incremento_salvo = item.get("incremento_diario_ml") if item.get("progressao_autorizada") else None
            self.cb_incremento.set(str(incremento_salvo) if incremento_salvo in (30, 40, "30", "40") else "Selecione")
            self.cb_incremento.pack(side="left")
            linha_data = ctk.CTkFrame(self.frm_progressao, fg_color="transparent")
            linha_data.pack(fill="x", pady=2)
            ctk.CTkLabel(linha_data, text="Início da progressão (DD/MM/AAAA)", width=220, anchor="w").pack(side="left")
            self.e_data_inicio = tema.CampoData(linha_data, width=130, placeholder_text="DD/MM/AAAA")
            data_inicio_salva = tema.data_para_br(item.get("data_inicio_evolucao") or formulario.data_iso)
            volume_inicial_salvo = nc.parse_num(item.get("volume_inicial_ml"))
            if item.get("progressao_autorizada") and volume_inicial_salvo is not None and self.volume_anterior > volume_inicial_salvo + 0.01:
                data_inicio_salva = tema.data_para_br(formulario.data_iso)
            self.e_data_inicio.insert(0, data_inicio_salva)
            self.e_data_inicio.pack(side="left")
            self.lbl_previsao = ctk.CTkLabel(self.frm_progressao, text="", text_color=tema.SUAVE,
                                            wraplength=710, justify="left")
            self.lbl_previsao.pack(anchor="w", pady=(3, 2))
            self.lbl_motivo_regressao = ctk.CTkLabel(self, text="Motivo da regressão da dieta enteral:",
                                                    text_color=tema.TEXTO)
            self.t_motivo_regressao = AutoGrowTextbox(self, width=700, height=64, wrap="word")
            if item.get("motivo_regressao"):
                self.t_motivo_regressao.insert("1.0", str(item.get("motivo_regressao")))
            self.lbl_motivo_regressao.pack_forget()
            self.t_motivo_regressao.pack_forget()
        self.lbl_total = ctk.CTkLabel(self, text="", text_color=tema.TEXTO)
        self.lbl_total.pack(anchor="w", padx=18, pady=10)
        botoes = ctk.CTkFrame(self, fg_color="transparent")
        botoes.pack(fill="x", padx=16, pady=(0, 14))
        ctk.CTkButton(botoes, text="Salvar preparações", command=self._salvar).pack(side="left")
        ctk.CTkButton(botoes, text="Cancelar", fg_color="gray", command=self.destroy).pack(side="left", padx=8)
        self._atualizar_total()

    def _coletar(self):
        preparacoes = []
        for refeicao, var, dose_e, agua_e, separada_e, horario_e in self.linhas:
            if not var.get():
                continue
            dose_txt = dose_e.get().strip()
            dose = nc.parse_num(dose_txt)
            agua_txt = agua_e.get().strip()
            separada_txt = separada_e.get().strip()
            agua = nc.parse_num(agua_txt) if agua_txt else None
            separada = nc.parse_num(separada_txt) if separada_txt else None
            if dose is None or dose <= 0:
                raise ValueError(f"Informe uma dose positiva para {refeicao}.")
            if ((agua is not None and agua < 0)
                    or (separada is not None and separada < 0)
                    or (agua_txt and agua is None)
                    or (separada_txt and separada is None)):
                raise ValueError(f"Água inválida em {refeicao}.")
            horario = horario_e.get().strip()
            if horario and not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", horario):
                raise ValueError(f"Horário inválido em {refeicao}; use HH:MM.")
            preparacoes.append({"refeicao": refeicao, "dose": dose,
                                "agua_adicionada_ml": agua, "agua_separada_ml": separada,
                                "horario": horario or None})
        if not preparacoes:
            raise ValueError("Marque ao menos uma refeição e informe sua dose.")
        return preparacoes

    def _atualizar_total(self):
        try:
            preparacoes = self._coletar()
            total = sum(p["dose"] for p in preparacoes)

            agua = sc.somar_agua_preparacoes(preparacoes, "agua_adicionada_ml")
            separada = sc.somar_agua_preparacoes(preparacoes, "agua_separada_ml")
            texto_agua = _fmt(agua) if agua is not None else "não informada"
            texto_separada = _fmt(separada) if separada is not None else "não informada"
            texto_total = (f"Total: {_fmt(total)} {self.item.get('unidade') or ''} · "
                           f"água misturada: {texto_agua} mL · água separada: {texto_separada} mL")
            unidade = str(self.item.get("unidade") or "").lower()
            gramas_medida = nc.parse_num(self.item.get("gramas_por_medida"))
            if unidade == "g" and gramas_medida and gramas_medida > 0:
                rotulo = self.item.get("rotulo_medida") or "medida"
                doses_medidas = [
                    f"{_fmt(p['dose'] / gramas_medida, 2).rstrip('0').rstrip(',')} {rotulo}(s) ({_fmt(p['dose'], 1)} g) — {p['refeicao']}"
                    for p in preparacoes
                ]
                texto_total += "\nSugestão de medidas: " + "; ".join(doses_medidas)
            # Referência técnica cadastrada: o mL calculado é o volume final equivalente,
            # nunca água adicional. Só aparece para doses expressas em gramas.
            if unidade == "g":
                from suplementos_planejamento import ml_equivalente_faltante
                dose_referencia = self.item.get("dose_ref")
                faltantes = []
                for prep in preparacoes:
                    volume_faltante = ml_equivalente_faltante(
                        prep["dose"], dose_referencia, self.item.get("unidade_dose_ref"),
                        self.item.get("volume_final_ref_ml"),
                    )
                    if volume_faltante is not None and volume_faltante > 0:
                        faltantes.append(
                            f"{_fmt(volume_faltante, 1)} mL para alcançar "
                            f"{_fmt(dose_referencia, 1)} g na {prep['refeicao']}"
                        )
                if faltantes:
                    texto_total += (
                        "\nVolume final equivalente que falta: " + "; ".join(faltantes)
                        + ". Não representa água adicional."
                    )
            self.lbl_total.configure(text=texto_total)
            if self.enteral:
                doses = [float(p["dose"]) for p in preparacoes]
                atual = doses[0] if doses else 0.0
                anterior = float(self.volume_anterior or 0)
                if anterior > 0 and atual < anterior - 0.01:
                    self.lbl_motivo_regressao.pack(anchor="w", padx=16, pady=(4, 2))
                    self.t_motivo_regressao.pack(fill="x", padx=16, pady=(0, 5))
                else:
                    self.lbl_motivo_regressao.pack_forget()
                    self.t_motivo_regressao.pack_forget()
                if self.var_progressao.get():
                    iguais = bool(doses) and all(abs(x - doses[0]) < 0.01 for x in doses)
                    meta = nc.parse_num(self.e_meta_ml.get())
                    incremento = nc.parse_num(self.cb_incremento.get())
                    if not iguais:
                        previsao = "O plano exige o mesmo volume por administração em todas as refeições selecionadas."
                    elif incremento not in (30, 40):
                        previsao = "Selecione explicitamente o acréscimo de 30 ou 40 mL por oferta/dia."
                    elif meta is None or meta < atual:
                        previsao = "Informe uma meta por oferta igual ou superior ao volume atual e acréscimo de 30 ou 40 mL/dia."
                    else:
                        n_ofertas = len(doses)
                        previsao = (f"Previsão: amanhã {_fmt(min(meta, atual + incremento) * n_ofertas)} mL/dia; "
                                    f"depois de amanhã {_fmt(min(meta, atual + 2 * incremento) * n_ofertas)} mL/dia. "
                                    f"Faltam {_fmt(max(0, meta - atual) * n_ofertas)} mL/dia para a meta.")
                else:
                    previsao = "Plano de progressão não registrado; os volumes futuros não serão projetados."
                self.lbl_previsao.configure(text=previsao)
        except ValueError:
            self.lbl_total.configure(text="Preencha as doses das refeições marcadas.")
            if self.enteral and self.lbl_previsao:
                self.lbl_previsao.configure(text="Preencha as doses para calcular a previsão.")

    def _salvar(self):
        try:
            preparacoes = self._coletar()
        except ValueError as exc:
            messagebox.showwarning("Preparações", str(exc), parent=self)
            return
        novo = dict(self.item)
        novo["batido_fruta"] = bool(self.var_batido_fruta.get())
        novo["preparacoes"] = preparacoes
        novo["refeicoes"] = [p["refeicao"] for p in preparacoes]
        novo["qtd_dia"] = round(sum(p["dose"] for p in preparacoes), 4)

        novo["agua_ml"] = sc.somar_agua_preparacoes(preparacoes, "agua_adicionada_ml")
        novo["agua_separada_ml"] = sc.somar_agua_preparacoes(preparacoes, "agua_separada_ml")
        if self.enteral:
            doses = [float(p["dose"]) for p in preparacoes]
            atual = doses[0] if doses else 0.0
            anterior = float(self.volume_anterior or 0)
            regrediu = anterior > 0 and atual < anterior - 0.01
            if regrediu:
                motivo = self.t_motivo_regressao.get("1.0", "end-1c").strip()
                if not motivo:
                    messagebox.showwarning("Justificativa obrigatória",
                        "Informe o motivo da redução do volume da dieta enteral.", parent=self)
                    return
                novo["volume_anterior_ml"] = anterior
                novo["motivo_regressao"] = motivo
            else:
                novo["volume_anterior_ml"] = None
                novo["motivo_regressao"] = ""
            if self.var_progressao.get():
                if not all(abs(x - doses[0]) < 0.01 for x in doses):
                    messagebox.showwarning("Progressão enteral",
                        "Para projetar o plano de 30 ou 40 mL por oferta, todas as refeições precisam ter o mesmo volume.",
                        parent=self)
                    return
                meta = nc.parse_num(self.e_meta_ml.get())
                incremento = nc.parse_num(self.cb_incremento.get())
                if meta is None or meta < atual or incremento not in (30, 40):
                    messagebox.showwarning("Progressão enteral",
                        "Informe uma meta válida e um acréscimo de 30 ou 40 mL por dia.", parent=self)
                    return
                data_inicio = self.e_data_inicio.get().strip()
                try:
                    data_inicio = tema.data_para_iso(data_inicio)
                except ValueError:
                    messagebox.showwarning("Progressão enteral",
                        "Informe a data inicial no formato DD/MM/AAAA.", parent=self)
                    return
                novo.update(progressao_autorizada=True, ml_oferta=atual, volume_inicial_ml=atual,
                            meta_ml_oferta=meta, incremento_diario_ml=incremento,
                            data_inicio_evolucao=data_inicio)
            else:
                novo.update(progressao_autorizada=False, ml_oferta=atual, volume_inicial_ml=atual,
                            meta_ml_oferta=atual, incremento_diario_ml=None,
                            data_inicio_evolucao=self.formulario.data_iso)
        if self.ao_salvar:
            self.ao_salvar(novo)
        else:
            self.formulario._suplementos[self.indice] = novo
            self.formulario._atualizar_sup()
            self.formulario._recalcular_oferta()
        self.destroy()




class DialogRefeicoesPacienteDia(_Janela):
    """Registro factual das seis refeições orais por paciente, data e episódio."""

    ROTULOS = {
        "ofertada": "Ofertada — consumo não informado",
        "consumida": "Consumida",
        "nao_realizada": "Não realizada — ofertada, sem consumo",
        "nao_ofertada": "Não ofertada/não aplicável",
        "pendente": "Pendente/não informado",
        "fora_periodo": "Fora do período de internação",
    }

    def __init__(self, formulario):
        self.formulario = formulario
        self.db = formulario.ui.db
        self.id_paciente = str(formulario._id_paciente)
        self.data = formulario.data_iso
        self.nome = formulario.e_nome.get().strip()
        super().__init__(
            formulario, f"Refeições orais — {self.nome}", "820x690",
            largura=820, painel_modal=True
        )
        refeicoes_status_db.inicializar(self.db)

        permanencias = refeicoes_status_db.listar_permanencias_paciente(self.db, self.id_paciente)
        registros_dia = refeicoes_status_db.listar_status_refeicoes_paciente_data(
            self.db, self.id_paciente, self.data
        )
        permanencia_na_data = next(
            (x for x in permanencias
             if str(x.get("inicio_em") or "")[:10] <= self.data
             and (not x.get("fim_em") or str(x["fim_em"])[:10] >= self.data)),
            None,
        )
        if registros_dia:
            self.id_episodio = registros_dia[0]["id_episodio"]
            self.permanencia = next(
                (x for x in permanencias if x["id_episodio"] == self.id_episodio), None
            )
        elif permanencia_na_data:
            self.id_episodio = permanencia_na_data["id_episodio"]
            self.permanencia = permanencia_na_data
        else:
            self.id_episodio = f"patient:{self.id_paciente}:{self.data}"
            self.permanencia = None

        existentes = refeicoes_status_db.listar_status_refeicoes_paciente(
            self.db, self.id_paciente, self.data, self.id_episodio
        )
        por_refeicao = {x["refeicao"]: x for x in existentes}
        corpo = ctk.CTkScrollableFrame(self, fg_color="transparent")
        corpo.pack(fill="both", expand=True, padx=10, pady=10)
        ctk.CTkLabel(
            corpo, text=f"{self.nome} · {tema.data_para_br(self.data)}",
            font=tema.fonte(16, "bold"), text_color=tema.VERDE
        ).pack(anchor="w", padx=10, pady=(4, 2))
        ctk.CTkLabel(
            corpo,
            text="Registre o que ocorreu em cada refeição. Oferta não comprova consumo; "
                 "ausência de registro permanece pendente e não será convertida em refeição não realizada.",
            wraplength=740, justify="left", text_color=tema.SUAVE,
        ).pack(anchor="w", padx=10, pady=(0, 8))

        q = self._secao(corpo, "Permanência na unidade")
        linha = ctk.CTkFrame(q, fg_color="transparent")
        linha.pack(fill="x", padx=10, pady=4)
        ctk.CTkLabel(linha, text="Entrada (DD/MM/AAAA HH:MM)", width=190, anchor="w").pack(side="left")
        self.e_inicio = tema.CampoDataHora(linha, width=190, placeholder_text="DD/MM/AAAA HH:MM")
        self.e_inicio.pack(side="left", padx=4)
        linha = ctk.CTkFrame(q, fg_color="transparent")
        linha.pack(fill="x", padx=10, pady=4)
        ctk.CTkLabel(linha, text="Saída/alta (DD/MM/AAAA HH:MM)", width=190, anchor="w").pack(side="left")
        self.e_fim = tema.CampoDataHora(linha, width=190, placeholder_text="DD/MM/AAAA HH:MM ou vazio")
        self.e_fim.pack(side="left", padx=4)
        if self.permanencia:
            _set_entry(self.e_inicio, tema.data_hora_para_br(self.permanencia.get("inicio_em")))
            _set_entry(self.e_fim, tema.data_hora_para_br(self.permanencia.get("fim_em")))

        q = self._secao(corpo, "Registro individual por refeição")
        self.campos = {}
        for refeicao in refeicoes_status_db.REFEICOES:
            atual = por_refeicao.get(refeicao, {})
            linha = ctk.CTkFrame(q, fg_color="transparent")
            linha.pack(fill="x", padx=8, pady=4)
            ctk.CTkLabel(
                linha, text={"lanche": "Lanche da tarde"}.get(refeicao, refeicao.capitalize()), width=115, anchor="w",
                font=tema.fonte(11, "bold")
            ).pack(side="left")
            cb = ctk.CTkComboBox(
                linha, values=list(self.ROTULOS.values()), width=250, state="readonly"
            )
            cb.set(self.ROTULOS.get(atual.get("status"), self.ROTULOS["pendente"]))
            cb.pack(side="left", padx=4)
            pct = ctk.CTkEntry(linha, width=90, placeholder_text="Consumo %")
            if atual.get("consumo_percentual") is not None:
                _set_entry(pct, atual["consumo_percentual"])
            pct.pack(side="left", padx=4)
            obs = ctk.CTkEntry(linha, width=210, placeholder_text="Observação opcional")
            if atual.get("observacao"):
                _set_entry(obs, atual["observacao"])
            obs.pack(side="left", padx=4)
            self.campos[refeicao] = (cb, pct, obs)

        acoes = ctk.CTkFrame(corpo, fg_color="transparent")
        acoes.pack(fill="x", padx=10, pady=10)
        _btn(acoes, "Salvar refeições", self._salvar, 160, VERDE_ESC, tema.VERDE_HOVER).pack(side="left")
        _btn(acoes, "Cancelar", self.destroy, 110, CINZA_BTN, CINZA_HOVER).pack(side="right")

    def _secao(self, pai, titulo):
        quadro = tema.cartao(pai, corner_radius=12)
        quadro.pack(fill="x", padx=4, pady=6)
        ctk.CTkLabel(quadro, text=titulo, font=tema.fonte(13, "bold"),
                     text_color=tema.VERDE).pack(anchor="w", padx=10, pady=(8, 4))
        return quadro

    def _salvar(self):
        inicio = self.e_inicio.get().strip()
        fim = self.e_fim.get().strip()
        if fim and not inicio:
            messagebox.showwarning("Permanência", "Informe a entrada antes da saída/alta.", parent=self)
            return
        try:
            if inicio:
                self.permanencia = refeicoes_status_db.salvar_permanencia_paciente(
                    self.db, id_paciente=self.id_paciente, id_episodio=self.id_episodio,
                    inicio_em=inicio, fim_em=fim or None, nome_paciente=self.nome,
                )
            elif fim:
                raise ValueError("Informe a entrada antes da saída/alta.")
            for refeicao, (cb, pct, obs) in self.campos.items():
                status = next(k for k, v in self.ROTULOS.items() if v == cb.get())
                refeicoes_status_db.salvar_status_refeicao_paciente(
                    self.db, id_paciente=self.id_paciente, id_episodio=self.id_episodio,
                    data_refeicao=self.data, refeicao=refeicao, status=status,
                    nome_paciente=self.nome, consumo_percentual=pct.get().strip() or None,
                    observacao=obs.get().strip(), leito=self.formulario.leito.get("codigo"),
                )
        except (ValueError, sqlite3.Error) as exc:
            messagebox.showwarning("Refeições", str(exc), parent=self)
            return
        messagebox.showinfo("Refeições", "Os registros das refeições foram salvos para este paciente e data.", parent=self)
        self.destroy()

class DialogAdministracaoEnteral(ctk.CTkFrame):
    """Registro factual da administração enteral embutido na etapa de suplementação."""

    def __init__(self, parent, db, id_paciente, id_registro_mapa=None, ao_salvar=None):
        super().__init__(parent, fg_color="transparent")
        self.db = db
        self.ao_salvar = ao_salvar
        self.id_paciente = int(id_paciente)
        self.id_registro_mapa = id_registro_mapa
        self._campos = {}
        self.pack(fill="x", expand=True)
        self._construir()
        self._atualizar_lista()

    def _campo(self, pai, chave, rotulo, valor="", largura=130):
        linha = ctk.CTkFrame(pai, fg_color="transparent")
        linha.pack(fill="x", padx=12, pady=3)
        ctk.CTkLabel(linha, text=rotulo, width=190, anchor="w").pack(side="left")
        e = tema.CampoDataHora(linha, width=largura) if chave in {"inicio", "fim"} else ctk.CTkEntry(linha, width=largura)
        if chave in {"inicio", "fim"}:
            valor = tema.data_hora_para_br(valor)
        e.insert(0, str(valor))
        e.pack(side="left")
        self._campos[chave] = e
        return e

    def _construir(self):
        corpo = ctk.CTkFrame(self, fg_color="transparent")
        corpo.pack(fill="x", expand=True, padx=6, pady=6)
        ctk.CTkLabel(corpo, text="ADMINISTRAÇÃO REAL",
                     font=ctk.CTkFont(size=18, weight="bold"), text_color=VERDE_ESC).pack(
                         anchor="w", padx=12, pady=(8, 2))
        ctk.CTkLabel(corpo,
                     text="Registre o que foi efetivamente administrado. O sistema não preenche taxa, volume ou fator de gotas por estimativa.",
                     text_color=tema.SUAVE, wraplength=680, justify="left").pack(anchor="w", padx=12, pady=(0, 8))
        agora = datetime.now().replace(second=0, microsecond=0)
        self._campo(corpo, "inicio", "Início (DD/MM/AAAA HH:MM)", agora.strftime("%d/%m/%Y %H:%M"))
        self._campo(corpo, "fim", "Fim (DD/MM/AAAA HH:MM)", "", 150)
        self._campo(corpo, "prescrito", "Volume prescrito (mL)", "", 110)
        self._campo(corpo, "administrado", "Volume administrado (mL)", "", 110)
        self._campo(corpo, "taxa", "Taxa real (mL/h)", "", 110)
        self._campo(corpo, "pausa", "Pausa acumulada (min)", "0", 110)
        linha = ctk.CTkFrame(corpo, fg_color="transparent")
        linha.pack(fill="x", padx=12, pady=3)
        ctk.CTkLabel(linha, text="Via de administração", width=190, anchor="w").pack(side="left")
        self.cb_via = ctk.CTkComboBox(linha, values=["bomba", "gravitacional", "manual"], width=150, state="readonly")
        self.cb_via.set("bomba")
        self.cb_via.pack(side="left")
        self._campo(corpo, "fator", "Fator do equipo (gotas/mL)", "", 120)
        ctk.CTkLabel(corpo, text="Para via gravitacional, informe o fator do equipo em gotas/mL se quiser calcular gotas/min. Valores antigos no padrão mL/gota continuam compatíveis.",
                     text_color=tema.SUAVE, wraplength=680, justify="left").pack(anchor="w", padx=12, pady=(0, 6))
        self._campo(corpo, "obs", "Observações", "", 300)
        acoes = ctk.CTkFrame(corpo, fg_color="transparent")
        acoes.pack(fill="x", padx=12, pady=8)
        _btn(acoes, "Salvar administração", self._salvar, 180).pack(side="left")
        _btn(acoes, "Limpar", self._limpar, 100, CINZA_BTN, CINZA_HOVER).pack(side="left", padx=8)
        ctk.CTkLabel(corpo, text="Administrações registradas", font=ctk.CTkFont(size=13, weight="bold"),
                     text_color=VERDE_ESC).pack(anchor="w", padx=12, pady=(8, 2))
        self.tabela = ttk.Treeview(corpo, columns=("inicio","fim","vol","taxa","via","gpm"), show="headings", height=7)
        for col,tit,w in (("inicio","Início",125),("fim","Fim",125),("vol","Administrado (mL)",120),
                          ("taxa","mL/h",80),("via","Via",100),("gpm","gotas/min",100)):
            self.tabela.heading(col,text=tit); self.tabela.column(col,width=w,anchor="w")
        self.tabela.pack(fill="x", padx=12, pady=(2,10))

    def _limpar(self):
        for chave, campo in self._campos.items():
            campo.delete(0, "end")
        self._campos["inicio"].insert(0, datetime.now().replace(second=0, microsecond=0).strftime("%d/%m/%Y %H:%M"))
        self._campos["pausa"].insert(0, "0")
        self.cb_via.set("bomba")

    def _salvar(self):
        try:
            def valor(chave):
                return self._campos[chave].get().strip()
            adm = monitoramento_enteral.salvar_administracao(
                self.db, self.id_paciente, valor("inicio"), valor("fim") or None,
                volume_prescrito_ml=valor("prescrito") or None,
                volume_administrado_ml=valor("administrado") or None,
                taxa_ml_h=valor("taxa") or None,
                pausado_min=valor("pausa") or 0,
                via_administracao=self.cb_via.get(),
                fator_gotas_ml=valor("fator") or None,
                observacoes=valor("obs"),
                id_registro_mapa=self.id_registro_mapa,
            )
        except Exception as exc:
            messagebox.showerror("Administração enteral inválida", str(exc), parent=self)
            return
        self._atualizar_lista()
        messagebox.showinfo("Administração registrada", f"Administração #{adm} registrada.", parent=self.winfo_toplevel())
        if callable(self.ao_salvar):
            self.ao_salvar()

    def _atualizar_lista(self):
        try:
            registros = monitoramento_enteral.listar_administracoes(self.db, self.id_paciente)
            if self.id_registro_mapa is not None:
                registros = [
                    item for item in registros
                    if str(item.get("id_registro_mapa") or "") == str(self.id_registro_mapa)
                ]
        except Exception as exc:
            messagebox.showerror("Administração enteral", str(exc), parent=self)
            return
        self.tabela.delete(*self.tabela.get_children())
        for r in registros[-20:][::-1]:
            gpm = monitoramento_enteral.gotas_por_minuto(r.get("taxa_ml_h"), r.get("fator_gotas_ml"))
            self.tabela.insert("", "end", values=(
                tema.data_hora_para_br(r.get("inicio_em")),
                "Em andamento · pendente" if not r.get("fim_em") else tema.data_hora_para_br(r.get("fim_em")),
                "—" if r.get("volume_administrado_ml") is None else f'{r["volume_administrado_ml"]:g}',
                "—" if r.get("taxa_ml_h") is None else f'{r["taxa_ml_h"]:g}',
                r.get("via_administracao") or "—",
                "—" if gpm is None else f"{gpm:.1f}",
            ))


class DialogSubstituirSuplemento(ctk.CTkToplevel):
    def __init__(self, formulario, indice, atual):
        super().__init__(formulario.winfo_toplevel())
        self.formulario, self.indice, self.atual = formulario, indice, dict(atual)
        self.novo = None
        self.comparacao = None
        self.title("Substituir suplemento — comparação prévia")
        self.geometry("900x860")
        self.minsize(720, 620)
        self.resizable(True, True)
        self.transient(formulario.winfo_toplevel())
        self.grab_set()
        ctk.CTkLabel(self, text="Comparar antes de substituir",
                     font=tema.fonte(17, "bold"), text_color=tema.VERDE).pack(anchor="w", padx=16, pady=(14, 4))
        ctk.CTkLabel(self, text=f"Atual: {atual.get('nome')} · {atual.get('qtd_dia')} {atual.get('unidade')}",
                     text_color=tema.TEXTO).pack(anchor="w", padx=16, pady=(0, 8))
        catalogo = [s for s in formulario._catalogo if s.get("id_suplemento") != atual.get("id_suplemento")]
        self.por_nome = {s["nome"]: s for s in catalogo}
        self.cb = ctk.CTkComboBox(self, values=list(self.por_nome), width=420, state="readonly",
                                  command=lambda _v: self._selecionado())
        self.cb.pack(anchor="w", padx=16, pady=4)
        if catalogo:
            self.cb.set(catalogo[0]["nome"])
        ctk.CTkLabel(self, text="Defina a dose e a água de cada administração nas seis refeições disponíveis.",
                     text_color=tema.SUAVE, wraplength=760).pack(anchor="w", padx=16, pady=(4, 6))
        self.t_motivo_substituicao = AutoGrowTextbox(self, width=760, height=64, wrap="word")
        self.t_motivo_regressao = AutoGrowTextbox(self, width=760, height=64, wrap="word")
        if self.formulario.seg_via.get() == "Enteral":
            ctk.CTkLabel(self, text="Motivo da substituição da dieta enteral (obrigatório):",
                         text_color=tema.TEXTO).pack(anchor="w", padx=16, pady=(2, 2))
            self.t_motivo_substituicao.pack(fill="x", padx=16, pady=(0, 5))
            ctk.CTkLabel(self, text="Motivo da regressão do volume, se também houver redução:",
                         text_color=tema.TEXTO).pack(anchor="w", padx=16, pady=(2, 2))
            self.t_motivo_regressao.pack(fill="x", padx=16, pady=(0, 5))
        self.btn_preps = ctk.CTkButton(self, text="Definir doses por refeição",
                                      command=self._preparacoes, fg_color="gray")
        self.btn_preps.pack(anchor="w", padx=16, pady=4)
        self.btn_comparar = ctk.CTkButton(self, text="Calcular comparação", command=self._comparar)
        self.btn_comparar.pack(anchor="w", padx=16, pady=4)
        self.resultado = AutoGrowTextbox(self, width=780, height=390, wrap="word")
        self.resultado.pack(fill="both", expand=True, padx=16, pady=8)
        self.btn_confirmar = ctk.CTkButton(self, text="Confirmar substituição", command=self._confirmar,
                                           state="disabled")
        self.btn_confirmar.pack(anchor="e", padx=16, pady=(0, 8))
        self.btn_cancelar = ctk.CTkButton(self, text="Cancelar", command=self.destroy, fg_color="gray")
        self.btn_cancelar.pack(anchor="e", padx=16, pady=(0, 14))
        self._selecionado()

    def _selecionado(self):
        produto = self.por_nome.get(self.cb.get())
        if not produto:
            return
        self.novo = {k: v for k, v in produto.items()}
        self.novo["unidade"] = self.novo.get("emb_un") or "ml"
        self.novo["qtd_dia"] = 0.0
        self.novo["agua_ml"] = 0.0
        self.novo["agua_separada_ml"] = 0.0
        self.novo["preparacoes"] = []
        self.btn_confirmar.configure(state="disabled")
        self.resultado.delete("1.0", "end")
        self.resultado.insert("end", "Informe a dose e a diluição do substituto para comparar.")

    def _preparacoes(self):
        if not self.novo:
            return
        DialogPreparacoesSuplemento(self.formulario, self.indice, self.novo,
                                    ao_salvar=self._preparacoes_salvas)

    def _preparacoes_salvas(self, novo):
        self.novo = novo
        self._comparar()

    def _comparar(self):
        try:
            preparacoes = self.novo.get("preparacoes") or []
            if not preparacoes:
                raise ValueError("Defina ao menos uma dose por refeição antes de comparar.")
            qtd = sum(float(p.get("dose") or 0) for p in preparacoes)
            agua = sc.somar_agua_preparacoes(preparacoes, "agua_adicionada_ml")
            separada = sc.somar_agua_preparacoes(preparacoes, "agua_separada_ml")
            if qtd <= 0:
                raise ValueError("Informe doses positivas para o suplemento substituto.")
            self.novo = {**self.novo, "qtd_dia": qtd, "unidade": self.novo.get("emb_un") or "ml",
                         "agua_ml": agua, "agua_separada_ml": separada}
            self.comparacao = sc.comparar_substituicao(
                self.formulario._suplementos, self.atual.get("id_suplemento"), self.novo,
                peso_kg=nc.parse_num(self.formulario.e_peso.get()),
                meta_kcal=nc.parse_num(self.formulario.e_meta_kcal.get()),
                meta_proteina_g=nc.parse_num(self.formulario.e_meta_ptn.get()),
                meta_fibras_g=nc.parse_num(self.formulario.e_meta_fibras.get()))
            linhas = []
            for chave, rotulo, unidade in (
                ("energia_kcal_dia", "Energia total", "kcal/dia"),
                ("energia_kcal_kg_dia", "Energia por peso", "kcal/kg/dia"),
                ("proteina_g_dia", "Proteína total", "g/dia"),
                ("proteina_g_kg_dia", "Proteína por peso", "g/kg/dia"),
                ("percentual_meta_energetica", "Adequação energética", "%"),
                ("percentual_meta_proteica", "Adequação proteica", "%"),
                ("custo_estimado_dia", "Custo referencial dos suplementos", "R$/dia"),
                ("volume_produto_ml_dia", "Volume de produto", "mL/dia"),
                ("volume_preparacao_final_ml_dia", "Volume final preparado", "mL/dia"),
                ("sodio_mg_dia", "Sódio", "mg/dia"),
                ("fibras_g_dia", "Fibras totais", "g/dia"),
                ("percentual_meta_fibras", "Adequação de fibras", "%"),
            ):
                comp = self.comparacao["comparacoes"][chave]
                atual_v, novo_v, delta = comp["atual"], comp["substituto"], comp["diferenca"]
                if atual_v is None or novo_v is None:
                    linhas.append(f"{rotulo}: não calculável com os dados disponíveis.")
                else:
                    sinal = "+" if delta > 0 else ""
                    linhas.append(f"{rotulo}: {atual_v:g} → {novo_v:g} {unidade} ({sinal}{delta:g}; "
                                  f"{comp['diferenca_percentual'] if comp['diferenca_percentual'] is not None else '—'}%).")
            custo_atual = self.comparacao["custo_atual"]
            custo_novo = self.comparacao["custo_substituto"]
            origem_atual = sorted({x["origem_preco"] for x in custo_atual["itens"]})
            origem_nova = sorted({x["origem_preco"] for x in custo_novo["itens"]})
            linhas.append("Base do custo atual: " + (", ".join(origem_atual) or "sem dados") + ".")
            linhas.append("Base do custo substituto: " + (", ".join(origem_nova) or "sem dados") + ".")
            for rotulo, chave in (("Água misturada", "agua_misturada_ml_dia"),
                                  ("Água separada", "agua_separada_ml_dia")):
                comp = self.comparacao[chave]
                atual_agua = comp.get("atual")
                nova_agua = comp.get("substituto")
                diferenca_agua = comp.get("diferenca")
                if atual_agua is None or nova_agua is None or diferenca_agua is None:
                    linhas.append(
                        f"{rotulo}: comparação indisponível — volume não informado em pelo menos uma preparação."
                    )
                else:
                    linhas.append(f"{rotulo}: {atual_agua:g} → {nova_agua:g} mL/dia "
                                  f"(diferença {diferenca_agua:+g} mL).")
            for rotulo, chave in (("Osmolaridade atual", "osmolaridade_atual"),
                                  ("Osmolaridade substituta", "osmolaridade_substituto")):
                resumo = self.comparacao[chave]
                if resumo["status"] == "calculada":
                    valores = ", ".join(f"{p['valor']:g} mOsm/L" for p in resumo["preparacoes"])
                    linhas.append(f"{rotulo}: {valores} (por preparação).")
                else:
                    linhas.append(f"{rotulo}: não calculável — {resumo.get('mensagem') or 'dados de cada preparação incompletos'}.")
            def resumo_fibra(item):
                dose = nc.parse_num(item.get("qtd_dia"))
                teor = nc.parse_num(item.get("fibra_g_100"))
                if dose is None or teor is None:
                    return "não informado"
                tipo = item.get("tipo_fibra") or "tipo não informado"
                descricao = f" — {item['descricao_fibra']}" if item.get("descricao_fibra") else ""
                return f"{teor * dose / 100:.2f} g/dia · {tipo}{descricao}"
            linhas.append(f"Fibra do produto atual: {resumo_fibra(self.atual)}")
            linhas.append(f"Fibra do substituto: {resumo_fibra(self.novo)}")
            linhas.extend(self.comparacao["alertas"])
            if not self.comparacao["aporte_completo"]:
                linhas.append("Atenção: existem dados de composição incompletos; confira as pendências da ficha técnica.")
            self.resultado.delete("1.0", "end")
            self.resultado.insert("end", "\n".join(linhas))
            self.btn_confirmar.configure(state="normal")
        except (ValueError, TypeError, KeyError) as exc:
            self.btn_confirmar.configure(state="disabled")
            messagebox.showwarning("Comparação", str(exc), parent=self)

    def _confirmar(self):
        if not self.comparacao or not self.novo:
            return
        motivo_substituicao = self.t_motivo_substituicao.get("1.0", "end-1c").strip()
        if self.formulario.seg_via.get() == "Enteral" and not motivo_substituicao:
            messagebox.showwarning("Justificativa obrigatória",
                "Informe por que a dieta enteral está sendo substituída.", parent=self)
            return
        self.novo["motivo_substituicao"] = motivo_substituicao
        self.novo["suplemento_anterior"] = self.atual.get("nome")
        if self.formulario.seg_via.get() == "Enteral":
            anterior_preps = self.atual.get("preparacoes") or []
            novo_preps = self.novo.get("preparacoes") or []
            volume_anterior = float((anterior_preps[0].get("dose") if anterior_preps else self.atual.get("ml_oferta") or 0) or 0)
            volume_novo = float((novo_preps[0].get("dose") if novo_preps else self.novo.get("ml_oferta") or 0) or 0)
            if volume_anterior > 0 and volume_novo < volume_anterior - 0.01:
                motivo_regressao = self.t_motivo_regressao.get("1.0", "end-1c").strip()
                if not motivo_regressao:
                    messagebox.showwarning("Justificativa obrigatória",
                        "A substituição também reduz o volume. Informe o motivo da regressão.", parent=self)
                    return
                self.novo["volume_anterior_ml"] = volume_anterior
                self.novo["motivo_regressao"] = motivo_regressao
        id_paciente = self.formulario._id_paciente
        if id_paciente:
            try:
                catalogo = {int(x.get("id_suplemento")): x for x in self.formulario._catalogo
                            if x.get("id_suplemento") is not None}
                atual_base = catalogo.get(int(self.atual.get("id_suplemento") or 0), {})
                novo_base = catalogo.get(int(self.novo.get("id_suplemento") or 0), {})
                snapshot_atual = {**atual_base, **self.atual}
                snapshot_novo = {**novo_base, **self.novo}
                quando = datetime.now().strftime("%Y-%m-%d %H:%M")
                monitoramento_pa.registrar_substituicao(
                    self.formulario.ui.db, id_paciente, quando,
                    self.atual.get("nome"), self.novo.get("nome"),
                    id_suplemento_anterior=self.atual.get("id_suplemento"),
                    id_suplemento_novo=self.novo.get("id_suplemento"),
                    snapshot_anterior=snapshot_atual, snapshot_novo=snapshot_novo)
            except Exception as exc:
                messagebox.showerror("Substituição", 
                    "Não foi possível registrar a troca no histórico clínico. A substituição não foi aplicada.\\n\\n"
                    + str(exc), parent=self)
                return
        else:
            messagebox.showwarning("Substituição sem vínculo",
                "O leito não está vinculado a um cadastro de paciente. A troca será aplicada ao mapa, "
                "mas não poderá entrar na comparação clínica de HGT e pressão arterial.", parent=self)
        self.formulario._suplementos[self.indice] = self.novo
        self.formulario._atualizar_sup()
        self.formulario._recalcular_oferta()
        self.destroy()


class DialogSuplemento(_Janela):
    def __init__(self, ui, sup, *, painel_ja_aberto=False):
        self.sup = sup or {}
        titulo = (
            "Fórmula nutricional"
            if str(self.sup.get("modulo") or "").strip().casefold() == "fórmula enteral"
            else "Suplemento"
        )
        super().__init__(
            ui, titulo, "760x900", painel_ja_aberto=painel_ja_aberto
        )
        self.e = {}
        quadro = ctk.CTkScrollableFrame(self, fg_color="transparent")
        quadro.pack(fill="both", expand=True, padx=20, pady=14)
        campos = [("nome", "Nome", 330), ("preco", "Preço da embalagem (R$)", 120), ("emb_qtd", "Conteúdo da embalagem", 120),
                  ("fabricante", "Fabricante", 220),
                  ("apresentacao", "Apresentação comercial (ex.: lata 400 g)", 330),
                  ("fonte_ficha", "Fonte da ficha técnica", 260),
                  ("url_ficha", "URL da ficha/rótulo oficial", 330),
                  ("consultado_em", "Data de consulta da ficha (DD/MM/AAAA)", 260),
                  ("versao_ficha", "Versão/revisão da ficha", 180),
                  ("preco_fonte", "Fonte do preço (NF/fornecedor/orçamento)", 280),
                  ("preco_vigente_em", "Data de vigência do preço (DD/MM/AAAA)", 260),
                  ("kcal_100", "kcal por 100", 120), ("ptn_100", "Proteína (g) por 100", 120),
                  ("lip_100", "Lipídio (g) por 100", 120), ("carb_100", "Carboidrato (g) por 100", 120),
                  ("sod_100", "Sódio (mg) por 100", 120),
                  ("fibra_g_100", "Fibra total (g) por 100 mL/g", 145),
                  ("osmolaridade_ref", "Osmolaridade da ficha", 120),
                  ("dose_ref", "Dose da referência", 120),
                  ("gramas_por_medida", "Peso de uma medida dosadora (g)", 145),
                  ("rotulo_medida", "Nome da medida (ex.: medida dosadora)", 230),
                  ("volume_final_ref_ml", "Volume final de preparo (mL)", 140),
                  ("agua_recomendada_ml", "Água recomendada (mL)", 140)]
        linha = 0
        modulo_atual = (self.sup.get("modulo") or "").strip()
        if modulo_atual and modulo_atual not in mdb.listar_modulos(ui.db):
            # Compatibilidade com bancos antigos que tenham uma categoria fora do catálogo.
            mdb.garantir_modulo(ui.db, modulo_atual)
        self.modulos = mdb.listar_modulos(ui.db)
        ctk.CTkLabel(quadro, text="Módulo / categoria *").grid(row=linha, column=0, sticky="w", pady=4)
        # ComboBox editável: permite selecionar uma categoria existente ou digitar outra.
        self.cb_mod = ctk.CTkComboBox(quadro, values=self.modulos, width=330)
        self.cb_mod.grid(row=linha, column=1, sticky="w", pady=4)
        self.cb_mod.set(modulo_atual)
        linha += 1
        ctk.CTkLabel(
            quadro,
            text="Selecione uma categoria existente ou digite uma nova. Ao salvar, a nova categoria será "
                 "adicionada automaticamente ao catálogo e ficará disponível em Configurar módulos.",
            text_color=tema.SUAVE, wraplength=430, justify="left"
        ).grid(row=linha, column=1, sticky="w", pady=(0, 6))
        linha += 1
        for chave, rotulo, larg in campos:
            ctk.CTkLabel(quadro, text=rotulo).grid(row=linha, column=0, sticky="w", pady=4, padx=(0, 10))
            self.e[chave] = (
                tema.CampoData(quadro, width=larg, placeholder_text="DD/MM/AAAA")
                if chave in {"consultado_em", "preco_vigente_em"}
                else ctk.CTkEntry(quadro, width=larg)
            )
            self.e[chave].grid(row=linha, column=1, sticky="w", pady=4)
            campos_texto = {"nome", "rotulo_medida", "fabricante", "apresentacao", "fonte_ficha",
                            "url_ficha", "consultado_em", "versao_ficha", "preco_fonte", "preco_vigente_em"}
            valor_campo = self.sup.get(chave) if chave in campos_texto else _fmt(self.sup.get(chave), 2).replace(",00", "")
            if chave in {"consultado_em", "preco_vigente_em"}:
                valor_campo = tema.data_para_br(valor_campo)
            _set_entry(self.e[chave], valor_campo)
            if chave == "emb_qtd":
                self.cb_un = ctk.CTkComboBox(quadro, values=["ml", "g"], width=70, state="readonly")
                self.cb_un.grid(row=linha, column=2, padx=6)
                self.cb_un.set(self.sup.get("emb_un") or "ml")
            linha += 1
        ctk.CTkLabel(quadro, text="Tipo de fibra").grid(row=linha, column=0, sticky="w", pady=4)
        self.cb_tipo_fibra = ctk.CTkComboBox(quadro, values=["Solúvel", "Insolúvel", "Mista", "Prebiótica", "Outra", "Não informado"], width=200, state="readonly")
        self.cb_tipo_fibra.grid(row=linha, column=1, sticky="w", pady=4)
        tipo_atual = self.sup.get("tipo_fibra") or "nao_informado"
        self.cb_tipo_fibra.set({"soluvel":"Solúvel","insoluvel":"Insolúvel","mista":"Mista","prebiotica":"Prebiótica","outra":"Outra","nao_informado":"Não informado"}.get(tipo_atual,"Não informado"))
        linha += 1
        for chave, rotulo in (("descricao_fibra", "Fibra específica (ex.: inulina, FOS, psyllium)"),
                              ("fonte_fibra", "Fonte do teor de fibras (fabricante/ficha)")):
            ctk.CTkLabel(quadro, text=rotulo).grid(row=linha, column=0, sticky="w", pady=4)
            self.e[chave] = ctk.CTkEntry(quadro, width=330)
            self.e[chave].grid(row=linha, column=1, sticky="w", pady=4)
            _set_entry(self.e[chave], self.sup.get(chave) or "")
            linha += 1
        ctk.CTkLabel(quadro, text="Unidade da osmolaridade").grid(row=linha, column=0, sticky="w", pady=4)
        self.cb_un_osm = ctk.CTkComboBox(quadro, values=["mOsm/L", "mOsm/kg"], width=140, state="readonly")
        self.cb_un_osm.grid(row=linha, column=1, sticky="w", pady=4)
        self.cb_un_osm.set(self.sup.get("unidade_osmolaridade") or "mOsm/L")
        linha += 1
        ctk.CTkLabel(quadro, text="Unidade da dose de referência").grid(row=linha, column=0, sticky="w", pady=4)
        self.cb_un_dose = ctk.CTkComboBox(quadro, values=["g", "ml"], width=140, state="readonly")
        self.cb_un_dose.grid(row=linha, column=1, sticky="w", pady=4)
        self.cb_un_dose.set(self.sup.get("unidade_dose_ref") or (self.sup.get("emb_un") or "ml"))
        linha += 1
        ctk.CTkLabel(quadro, text="Fonte da osmolaridade (fabricante/ficha)").grid(row=linha, column=0, sticky="w", pady=4)
        self.e_fonte_osm = ctk.CTkEntry(quadro, width=330)
        self.e_fonte_osm.grid(row=linha, column=1, sticky="w", pady=4)
        _set_entry(self.e_fonte_osm, self.sup.get("fonte_osmolaridade") or "")
        linha += 1
        opcoes = [
            ("classificacao_nutricional", "Classificação nutricional", [("polimerica", "Polimérica"), ("oligomerica", "Oligomérica / semi-elementar"), ("elementar", "Elementar"), ("modulo_nutriente", "Módulo de nutrientes"), ("formula_especifica", "Fórmula específica"), ("nao_informado", "Não informado")]),
            ("grau_hidrolise", "Grau de hidrólise proteica", [("proteina_intacta", "Proteína intacta"), ("parcialmente_hidrolisada", "Parcialmente hidrolisada"), ("extensamente_hidrolisada", "Extensamente hidrolisada"), ("aminoacidos_livres", "Aminoácidos livres"), ("mista", "Mista"), ("nao_informado", "Não informado")]),
            ("tipo_formula", "Apresentação da fórmula", [("fechada", "Fechada"), ("aberta", "Aberta / modular"), ("nao_informado", "Não informado")]),
        ]
        self.cb_classificacoes = {}
        for chave, rotulo, opcoes_campo in opcoes:
            ctk.CTkLabel(quadro, text=rotulo).grid(row=linha, column=0, sticky="w", pady=4)
            cb = ctk.CTkComboBox(quadro, values=[rotulo for _, rotulo in opcoes_campo], width=330, state="readonly")
            cb.grid(row=linha, column=1, sticky="w", pady=4)
            atual = self.sup.get(chave) or "nao_informado"
            rotulo_atual = next((rotulo for valor, rotulo in opcoes_campo if valor == atual), opcoes_campo[-1][1])
            cb.set(rotulo_atual)
            self.cb_classificacoes[chave] = (cb, opcoes_campo)
            linha += 1
        ctk.CTkLabel(quadro, text="Proteínas hidrolisadas (fonte/tipo)").grid(row=linha, column=0, sticky="w", pady=4)
        self.e_proteinas_hidrolisadas = ctk.CTkEntry(quadro, width=330)
        self.e_proteinas_hidrolisadas.grid(row=linha, column=1, sticky="w", pady=4)
        _set_entry(self.e_proteinas_hidrolisadas, self.sup.get("proteinas_hidrolisadas") or "")
        linha += 1
        ctk.CTkLabel(quadro, text="Fonte da classificação (fabricante/ficha)").grid(row=linha, column=0, sticky="w", pady=4)
        self.e_fonte_classificacao = ctk.CTkEntry(quadro, width=330)
        self.e_fonte_classificacao.grid(row=linha, column=1, sticky="w", pady=4)
        _set_entry(self.e_fonte_classificacao, self.sup.get("fonte_classificacao") or "")
        linha += 1
        ctk.CTkLabel(quadro, text="Observações").grid(row=linha, column=0, sticky="nw", pady=4)
        self.t_obs = AutoGrowTextbox(quadro, width=330, height=70)
        self.t_obs.grid(row=linha, column=1, sticky="w", pady=4)
        self.t_obs.insert("1.0", self.sup.get("observacao") or "")
        _btn(self, "Salvar", self._salvar, 120).pack(pady=(0, 14))

    def _salvar(self):
        modulo = self.cb_mod.get().strip()
        if not modulo:
            messagebox.showwarning(
                "Categoria obrigatória",
                "Selecione um módulo existente ou digite o nome de uma nova categoria.",
                parent=self,
            )
            return
        d = {k: e.get().strip() for k, e in self.e.items()}
        d.update(modulo=modulo, emb_un=self.cb_un.get(),
                 unidade_osmolaridade=self.cb_un_osm.get(), unidade_dose_ref=self.cb_un_dose.get(),
                 fonte_osmolaridade=self.e_fonte_osm.get().strip(),
                 tipo_fibra={"Solúvel":"soluvel","Insolúvel":"insoluvel","Mista":"mista","Prebiótica":"prebiotica","Outra":"outra","Não informado":"nao_informado"}.get(self.cb_tipo_fibra.get(),"nao_informado"),
                 observacao=self.t_obs.get("1.0", "end-1c").strip(), id_suplemento=self.sup.get("id_suplemento"),
                 proteinas_hidrolisadas=self.e_proteinas_hidrolisadas.get().strip(),
                 fonte_classificacao=self.e_fonte_classificacao.get().strip())
        for chave, (cb, opcoes_campo) in self.cb_classificacoes.items():
            rotulo = cb.get()
            d[chave] = next((valor for valor, nome in opcoes_campo if nome == rotulo), "nao_informado")
        try:
            mdb.salvar_suplemento(self.ui.db, d)
        except ValueError as e:
            messagebox.showwarning("Suplemento", str(e), parent=self)
            return
        self.ui._recarregar_suplementos()
        self.destroy()


class DialogModulosSuplementos(_Janela):
    """Cadastro e renomeação do catálogo de categorias dos suplementos."""

    def __init__(self, ui):
        super().__init__(ui, "Configurar módulos de suplementos", "540x390", largura=540)
        self.ui = ui
        ctk.CTkLabel(
            self,
            text="Gerencie as categorias usadas no cadastro dos suplementos. Ao renomear, "
                 "os suplementos do catálogo serão atualizados; registros históricos serão preservados.",
            wraplength=490, justify="left", text_color=tema.SUAVE,
        ).pack(anchor="w", padx=18, pady=(16, 12))

        ctk.CTkLabel(self, text="Módulo existente").pack(anchor="w", padx=18, pady=(4, 3))
        self.cb_mod = ctk.CTkComboBox(self, values=[], width=490, state="readonly")
        self.cb_mod.pack(padx=18, pady=(0, 12), anchor="w")

        ctk.CTkLabel(self, text="Nome do módulo").pack(anchor="w", padx=18, pady=(4, 3))
        self.e_nome = ctk.CTkEntry(
            self, width=490, placeholder_text="Digite o nome da nova categoria ou o novo nome"
        )
        self.e_nome.pack(padx=18, pady=(0, 12), anchor="w")

        botoes = ctk.CTkFrame(self, fg_color="transparent")
        botoes.pack(fill="x", padx=18, pady=(4, 14))
        _btn(botoes, "Adicionar módulo", self._adicionar, 150).pack(side="left", padx=(0, 8))
        _btn(botoes, "Renomear selecionado", self._renomear, 180, CINZA_BTN, CINZA_HOVER).pack(side="left")
        self._atualizar_lista()

    def _atualizar_lista(self, selecionado=None):
        modulos = mdb.listar_modulos(self.ui.db)
        self.cb_mod.configure(values=modulos)
        if selecionado in modulos:
            self.cb_mod.set(selecionado)
        elif modulos:
            self.cb_mod.set(modulos[0])
        else:
            self.cb_mod.set("")

    def _limpar_nome(self):
        self.e_nome.delete(0, "end")

    def _adicionar(self):
        nome = self.e_nome.get().strip()
        try:
            mdb.adicionar_modulo(self.ui.db, nome)
        except ValueError as erro:
            messagebox.showwarning("Módulos", str(erro), parent=self)
            return
        self._atualizar_lista(nome)
        self._limpar_nome()
        self.ui._recarregar_suplementos()

    def _renomear(self):
        atual = self.cb_mod.get().strip()
        novo = self.e_nome.get().strip()
        try:
            nome = mdb.renomear_modulo(self.ui.db, atual, novo)
        except ValueError as erro:
            messagebox.showwarning("Módulos", str(erro), parent=self)
            return
        self._atualizar_lista(nome)
        self._limpar_nome()
        self.ui._recarregar_suplementos()


class DialogCandidatosSuplementos(_Janela):
    """Revisão explícita de nomes encontrados nas planilhas de cálculo."""

    def __init__(self, ui):
        super().__init__(ui, "Candidatos das planilhas", "700x560")
        self.ui = ui
        ctk.CTkLabel(
            self,
            text=(
                "As denominações abaixo foram transcritas do inventário das planilhas. "
                "O nome, sozinho, não confirma fabricante, variante ou apresentação. "
                "Cadastros criados aqui ficam inativos até o preenchimento e a conferência da ficha."
            ),
            wraplength=470, justify="left", text_color=tema.SUAVE,
        ).pack(anchor="w", padx=16, pady=(14, 10))

        quadro = ctk.CTkFrame(self, fg_color=tema.BRANCO, border_width=1, border_color=tema.BORDA)
        quadro.pack(fill="both", expand=True, padx=14, pady=4)
        colunas = (
            ("nome", "Nome original", 205, "w"),
            ("situacao", "Situação", 110, "center"),
            ("vinculado", "Cadastro relacionado", 185, "w"),
        )
        self.tree = ttk.Treeview(
            quadro, columns=tuple(c[0] for c in colunas), show="headings",
            style=ESTILO_TREE, selectmode="browse", height=11,
        )
        for chave, rotulo, largura, ancora in colunas:
            self.tree.heading(chave, text=rotulo)
            self.tree.column(chave, width=largura, anchor=ancora, stretch=chave != "situacao")
        rol = ttk.Scrollbar(quadro, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=rol.set)
        self.tree.pack(side="left", fill="both", expand=True, padx=(5, 0), pady=5)
        rol.pack(side="right", fill="y", pady=5)
        self.tree.bind("<<TreeviewSelect>>", self._mostrar_origem)

        self.lbl_origem = ctk.CTkLabel(
            self, text="Selecione um candidato para consultar a origem.", wraplength=480,
            justify="left", text_color=tema.SUAVE,
        )
        self.lbl_origem.pack(anchor="w", padx=16, pady=(7, 4))

        ctk.CTkLabel(self, text="Cadastro existente para vincular como alias (opcional):").pack(
            anchor="w", padx=16, pady=(5, 3)
        )
        self.cb_produto = ctk.CTkComboBox(self, values=[], width=470, state="readonly")
        self.cb_produto.pack(anchor="w", padx=16, pady=(0, 8))

        botoes = ctk.CTkFrame(self, fg_color="transparent")
        botoes.pack(fill="x", padx=16, pady=(4, 14))
        _btn(botoes, "Criar ficha pendente", self._criar_ficha_pendente, 190).pack(side="left", padx=(0, 8))
        _btn(botoes, "Vincular como alias", self._vincular_alias, 180, CINZA_BTN, CINZA_HOVER).pack(side="left")
        self._carregar()

    def _carregar(self):
        self._candidatos = mdb.listar_candidatos_suplementos(self.ui.db)
        self.tree.delete(*self.tree.get_children())
        situacoes = {
            "pendente": "Pendente",
            "ficha_pendente": "Ficha pendente",
            "alias_vinculado": "Alias vinculado",
        }
        for item in self._candidatos:
            self.tree.insert(
                "", "end", iid=str(item["id_candidato"]),
                values=(
                    item["nome_origem"], situacoes.get(item["situacao"], item["situacao"]),
                    item.get("nome_vinculado") or "",
                ),
            )
        self._produtos = mdb.listar_suplementos(self.ui.db, apenas_ativos=False)
        self._produto_por_rotulo = {
            f'{item["id_suplemento"]} | {item["nome"]}': item["id_suplemento"]
            for item in self._produtos
        }
        valores = list(self._produto_por_rotulo)
        self.cb_produto.configure(values=valores)
        if valores and self.cb_produto.get() not in self._produto_por_rotulo:
            self.cb_produto.set(valores[0])
        elif not valores:
            self.cb_produto.set("")

    def _selecionado(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("Candidatos", "Selecione uma denominação da lista.", parent=self)
            return None
        return next(
            (item for item in self._candidatos if str(item["id_candidato"]) == sel[0]),
            None,
        )

    def _mostrar_origem(self, _evento=None):
        item = self._selecionado_sem_aviso()
        if not item:
            return
        self.lbl_origem.configure(
            text=(
                f'Origem: {item["fonte_documento"]}. {item["local_origem"]} '
                f'Referência: {item["referencia_origem"]}.'
            )
        )

    def _selecionado_sem_aviso(self):
        sel = self.tree.selection()
        if not sel:
            return None
        return next(
            (item for item in self._candidatos if str(item["id_candidato"]) == sel[0]),
            None,
        )

    def _criar_ficha_pendente(self):
        item = self._selecionado()
        if not item:
            return
        try:
            identificador = mdb.criar_suplemento_pendente_por_candidato(
                self.ui.db, item["id_candidato"]
            )
        except ValueError as erro:
            messagebox.showwarning("Ficha pendente", str(erro), parent=self)
            return
        messagebox.showinfo(
            "Ficha criada",
            f'“{item["nome_origem"]}” foi criado como cadastro inativo (ID {identificador}). '
            "Preencha fabricante, apresentação e ficha técnica antes de ativá-lo.",
            parent=self,
        )
        self.ui.var_inativos.set(1)
        self.ui._recarregar_suplementos()
        self._carregar()

    def _vincular_alias(self):
        item = self._selecionado()
        if not item:
            return
        rotulo = self.cb_produto.get()
        id_produto = self._produto_por_rotulo.get(rotulo)
        if not id_produto:
            messagebox.showinfo("Vincular alias", "Selecione um cadastro existente.", parent=self)
            return
        if not messagebox.askyesno(
            "Confirmar identidade",
            "Você está declarando que a denominação da planilha e o cadastro selecionado "
            "representam o mesmo produto e a mesma apresentação. Faça isso somente após "
            "conferir rótulo/ficha oficial; nomes semelhantes não bastam.\n\n"
            f'Planilha: {item["nome_origem"]}\nCadastro: {rotulo}',
            parent=self,
        ):
            return
        try:
            mdb.vincular_candidato_suplemento(
                self.ui.db, item["id_candidato"], id_produto
            )
        except ValueError as erro:
            messagebox.showwarning("Vincular alias", str(erro), parent=self)
            return
        self._carregar()


class DialogBuscarPaciente(_Janela):
    """Pesquisa pacientes cadastrados e exibe a contagem de episódios hospitalares."""

    def __init__(self, ui, ao_escolher):
        super().__init__(ui, "Buscar paciente cadastrado", "1040x520")
        self.ao_escolher = ao_escolher
        topo = ctk.CTkFrame(self, fg_color="transparent")
        topo.pack(fill="x", padx=16, pady=(14, 4))
        self.e_busca = ctk.CTkEntry(topo, width=420, placeholder_text="Parte do nome")
        self.e_busca.pack(side="left")
        self.e_busca.bind("<KeyRelease>", lambda e: self._buscar())
        ctk.CTkLabel(
            topo, text="Duplo clique no paciente para consultar as internações.",
            text_color=tema.SUAVE,
        ).pack(side="left", padx=12)

        quadro = ctk.CTkFrame(self, fg_color=tema.BRANCO)
        quadro.pack(fill="both", expand=True, padx=16, pady=6)
        colunas = (
            ("id", "ID", 50), ("nome", "Nome", 245), ("nasc", "Nascimento", 92),
            ("sexo", "Sexo", 65), ("internacoes", "Internações", 85),
            ("diagnostico", "Diagnóstico da última internação", 390),
        )
        self.tree = ttk.Treeview(
            quadro, columns=tuple(c[0] for c in colunas), show="headings",
            style=ESTILO_TREE, selectmode="browse",
        )
        for chave, titulo, largura in colunas:
            self.tree.heading(chave, text=titulo)
            self.tree.column(chave, width=largura, anchor="w" if chave in ("nome", "diagnostico") else "center")
        self.tree.pack(fill="both", expand=True, padx=6, pady=6)
        self.tree.bind("<Double-1>", self._abrir_historico)
        self.tree.bind("<Return>", self._atalho_escolher)
        self.e_busca.bind("<Escape>", self._atalho_fechar)
        self.e_busca.bind("<Control-f>", self._atalho_focar_busca)
        self.e_busca.bind("<Control-F>", self._atalho_focar_busca)
        self.tree.bind("<Escape>", self._atalho_fechar)
        self.tree.bind("<Control-f>", self._atalho_focar_busca)
        self.tree.bind("<Control-F>", self._atalho_focar_busca)

        rodape = ctk.CTkFrame(self, fg_color="transparent")
        rodape.pack(fill="x", padx=16, pady=(4, 14))
        _btn(rodape, "Histórico de internações", self._abrir_historico, 205,
             CINZA_BTN, CINZA_HOVER, 30).pack(side="left")
        _btn(rodape, "Usar este paciente", self._escolher, 180).pack(side="right")
        self._buscar()
        self.after(250, self.e_busca.focus_set)

    def _atalho_escolher(self, _evento=None):
        self._escolher()
        return "break"

    def _atalho_fechar(self, _evento=None):
        self.destroy()
        return "break"

    def _atalho_focar_busca(self, _evento=None):
        self.e_busca.focus_set()
        self.e_busca.icursor("end")
        return "break"

    def _buscar(self):
        self.tree.delete(*self.tree.get_children())
        self.pacs = mdb.listar_pacientes(self.ui.db, self.e_busca.get())
        self.resumos = mdb.resumos_internacoes_pacientes(
            self.ui.db, [p["id_paciente"] for p in self.pacs]
        )
        for paciente in self.pacs:
            resumo = self.resumos.get(paciente["id_paciente"], {})
            diagnostico = resumo.get("diagnostico_ultima_internacao") or "Não informado"
            self.tree.insert(
                "", "end", iid=str(paciente["id_paciente"]),
                values=(paciente["id_paciente"], paciente["nome"],
                        paciente["data_nascimento"] or "", paciente["sexo"] or "",
                        resumo.get("total_internacoes", 0), diagnostico),
            )

    def _paciente_selecionado(self, evento=None):
        if evento is not None and hasattr(self.tree, "identify_row"):
            item = self.tree.identify_row(getattr(evento, "y", 0))
            if item:
                self.tree.selection_set(item)
        selecao = self.tree.selection()
        if not selecao:
            return None
        return next(
            (p for p in self.pacs if str(p["id_paciente"]) == str(selecao[0])),
            None,
        )

    def _abrir_historico(self, evento=None):
        paciente = self._paciente_selecionado(evento)
        if not paciente:
            return "break" if evento is not None else None
        DialogHistoricoInternacoes(self.ui, paciente)
        return "break" if evento is not None else None

    def _escolher(self):
        paciente = self._paciente_selecionado()
        if not paciente:
            return
        self.ao_escolher(paciente)
        self.destroy()


class DialogHistoricoInternacoes(_Janela):
    """Histórico resumido por internação, sem contar transferências como readmissões."""

    def __init__(self, ui, paciente):
        super().__init__(ui, "Histórico de internações", "1120x500")
        self.ui = ui
        self.paciente = dict(paciente)
        self.internacoes = mdb.historico_internacoes_paciente(
            ui.db, self.paciente["id_paciente"]
        )
        ctk.CTkLabel(
            self, text=self.paciente["nome"],
            font=ctk.CTkFont(size=18, weight="bold"), text_color=VERDE_ESC,
        ).pack(anchor="w", padx=16, pady=(14, 0))
        ctk.CTkLabel(
            self,
            text=f"Total registrado: {len(self.internacoes)} internação(ões). Datas consecutivas e trocas de leito integram o mesmo episódio.",
            text_color=tema.SUAVE,
        ).pack(anchor="w", padx=16, pady=(2, 8))
        quadro = ctk.CTkFrame(self, fg_color=tema.BRANCO)
        quadro.pack(fill="both", expand=True, padx=16, pady=6)
        colunas = (
            ("inicio", "Admissão", 100), ("fim", "Último dia no mapa", 120),
            ("leitos", "Leito(s) utilizados", 215), ("diagnostico", "Diagnóstico da internação", 570),
        )
        self.tree = ttk.Treeview(
            quadro, columns=tuple(c[0] for c in colunas), show="headings",
            style=ESTILO_TREE, selectmode="browse",
        )
        for chave, titulo, largura in colunas:
            self.tree.heading(chave, text=titulo)
            self.tree.column(chave, width=largura, anchor="w" if chave in ("leitos", "diagnostico") else "center")
        self.tree.pack(fill="both", expand=True, padx=6, pady=6)
        for indice, episodio in enumerate(self.internacoes):
            self.tree.insert(
                "", "end", iid=str(indice),
                values=(mdb.iso_para_br(episodio.get("data_inicio")),
                        mdb.iso_para_br(episodio.get("data_fim")),
                        episodio.get("leitos_texto") or "—",
                        episodio.get("diagnostico") or "Não informado"),
            )
        rodape = ctk.CTkFrame(self, fg_color="transparent")
        rodape.pack(fill="x", padx=16, pady=(4, 14))
        _btn(rodape, "Histórico diário completo", self._abrir_historico_diario, 210,
             CINZA_BTN, CINZA_HOVER, 30).pack(side="left")
        _btn(rodape, "Fechar", self.destroy, 110, CINZA_BTN, CINZA_HOVER, 30).pack(side="right")

    def _abrir_historico_diario(self):
        DialogHistorico(self.ui, {
            "id_paciente": self.paciente["id_paciente"],
            "nome_paciente": self.paciente["nome"],
        })




class DialogHistorico(_Janela):
    def __init__(self, ui, reg):
        super().__init__(ui, "Histórico do paciente", "1100x480")
        self.reg = reg
        ctk.CTkLabel(self, text=reg["nome_paciente"], font=ctk.CTkFont(size=18, weight="bold"),
                     text_color=VERDE_ESC).pack(anchor="w", padx=16, pady=(14, 0))
        ctk.CTkLabel(self, text="Duplo clique (ou o botão abaixo) abre o registro do dia, somente para consulta.",
                     text_color=tema.SUAVE).pack(anchor="w", padx=16)
        quadro = ctk.CTkFrame(self, fg_color=tema.BRANCO)
        quadro.pack(fill="both", expand=True, padx=16, pady=8)
        cols = [("data", "Data", 90), ("leito", "Leito", 60), ("peso", "Peso (kg)", 80), ("imc", "IMC", 150),
                ("via", "Via", 70), ("consist", "Consist.", 80), ("supl", "Suplementos", 220), ("reav", "Reav.", 90), ("oms", "OMS pediatria", 170)]
        self.tree = ttk.Treeview(quadro, columns=[c[0] for c in cols], show="headings", style=ESTILO_TREE,
                                 selectmode="browse")
        for c, t, w in cols:
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor="w" if c in ("supl", "imc") else "center")
        self.tree.pack(fill="both", expand=True, padx=6, pady=6)
        self.tree.bind("<Double-1>", lambda e: self._abrir())
        self.itens = mdb.historico_paciente(ui.db, reg.get("id_paciente"), reg["nome_paciente"])
        for r in self.itens:
            imc = f"{_fmt(r.get('imc'))} ({r['imc_class']})" if r.get("imc") and r.get("imc_class") else _fmt(r.get("imc"))
            try:
                oms_salvo = json.loads(r.get("pediatria_oms_json") or "{}")
            except (TypeError, ValueError):
                oms_salvo = {}
            imc_oms = (oms_salvo.get("resultados") or {}).get("imc_idade") or {}
            if imc_oms.get("status") == "calculado":
                oms_txt = f"{imc_oms.get('classificacao')} (z={imc_oms.get('escore_z'):+.2f})"
            elif imc_oms.get("status") == "pendente":
                oms_txt = "Pendente"
            elif imc_oms.get("status") == "fora_faixa":
                oms_txt = "Fora da faixa"
            else:
                oms_txt = ""
            self.tree.insert("", "end", iid=str(r["id_registro"]), values=(
                mdb.iso_para_br(r["data"]), r["leito_codigo"], _fmt(r.get("peso_kg")), imc, r.get("via") or "",
                r.get("consistencia") or "", ", ".join(s["nome"] + (" (batido com fruta)" if s.get("batido_fruta") else "") for s in r["suplementos"]),
                mdb.iso_para_br(r.get("data_reavaliacao")), oms_txt))
        _btn(self, "Abrir registro", self._abrir, 140).pack(pady=(0, 14))

    def _abrir(self):
        sel = self.tree.selection()
        if not sel:
            return
        r = next(x for x in self.itens if str(x["id_registro"]) == sel[0])
        leito = {"id_leito": r["id_leito"], "codigo": r["leito_codigo"], "setor": r["setor"]}
        FormRegistro(self.ui, {"leito": leito, "registro": r}, somente_leitura=True, data_iso=r["data"])


# ================================================================== FORMULÁRIO DO REGISTRO
class FormRegistro(_Janela):
    """Registro de um leito num dia (a anamnese do mapa num só lugar)."""

    @perf_monitor.medir_funcao()
    def __init__(self, ui, item, somente_leitura=False, data_iso=None, painel_ja_aberto=False, janela_modal=None):
        titulo = f"Leito {item['leito']['codigo']} — {mdb.iso_para_br(data_iso or ui.data.isoformat())}"
        super().__init__(ui,titulo,"860x780",largura=760,painel_ja_aberto=painel_ja_aberto,janela_modal=janela_modal)
        self.ui = ui
        self.leito = item["leito"]
        self.reg = item["registro"] or {}
        self.somente_leitura = somente_leitura
        self.data_iso = data_iso or ui.data.isoformat()
        self.title(f"Leito {self.leito['codigo']}  -  {mdb.iso_para_br(self.data_iso)}"
                   + ("  (somente consulta)" if somente_leitura else ""))
        self.geometry("860x780")
        self.attributes("-topmost", True)
        self._widgets = []
        self._secoes = []
        self._id_paciente = self.reg.get("id_paciente")
        self._historico_anterior_chave = None
        self._historico_anterior_cache = None
        self._editor_evolucao_embutido = None
        self._data_nascimento = None
        paciente_vinculado = mdb.obter_paciente(ui.db, self._id_paciente)
        if paciente_vinculado:
            self._data_nascimento = paciente_vinculado.get("data_nascimento")
        self._nome_original = self.reg.get("nome_paciente") or ""
        self._vinculo_manual = False
        self._altura_metodo = self.reg.get("altura_metodo")
        self._peso_metodo = self.reg.get("peso_metodo")
        self._suplementos = [dict(s) for s in self.reg.get("suplementos", [])]
        self._catalogo = mdb.listar_suplementos(ui.db)
        self._catalogo_visivel = list(self._catalogo)
        self._via_anterior = None
        self._resultado_nrs = {}
        self._resultado_avaliacao = {}
        self._resultado_pediatria = {}
        # A avaliação antropométrica também é executada durante _preencher(),
        # antes da primeira atualização dos controles de meta energética.
        self._meta_kcal_metodo_codigo = "manual"
        self._descricao_metodo_energetico = ""
        self._metodo_energetico_escolhido_usuario = False
        self._metodo_energetico_existente = bool(self.reg.get("meta_kcal_metodo") or self.reg.get("meta_kcal") is not None)
        self._escalas_visita = {"bristol": "", "urina": "", "aceitacao": ""}
        self._imagens_escala = []
        try:
            recipiente_layout = janela_modal or getattr(self, "_painel_frame", None)
            if recipiente_layout is not None:
                recipiente_layout.update_idletasks()
            else:
                self.update_idletasks()
        except (tk.TclError, AttributeError):
            pass
        self._largura_conteudo_fixa = self._calcular_largura_conteudo_fixa()
        # Margens internas da barra, canvas e scrollbar são descontadas uma
        # única vez; a janela do Canvas nunca ultrapassa a área visível.
        self._wraplength_fixo = max(300, self._largura_conteudo_fixa - 50)
        self._wraplength_controles = self._wraplength_fixo
        self._linhas_layout_fixo = []
        self._nrs_auto_respostas = {}
        # Histórico resumido para a NRS: evita reconstruir histórico clínico completo
        # (suplementos/evoluções) a cada atualização do formulário.
        self._historico_pesos_nrs = None
        self._historico_pesos_nrs_chave = None
        self._data_reav_auto = None
        self._autosave_timer = None
        self._recalculo_after_id = None
        self._resumo_after_id = None
        self._finalizando_form = False
        self._autosave_ativo = False
        self._montar()
        self.bind("<Control-s>", self._atalho_salvar)
        self.bind("<Control-S>", self._atalho_salvar)
        self.bind("<Escape>", self._atalho_fechar)
        self._preencher()
        self._atualizar_opcoes_metodos_energeticos()
        self._recalcular()
        self._iniciar_controle_antropometria()
        self._autosave_ativo = False
        self.protocol("WM_DELETE_WINDOW", self._fechar_com_salvamento)
        if somente_leitura:
            self._travar()
        else:
            try:
                self._estado_inicial_edicao = self._coletar(
                    validar=False, processar_recalculo=False
                )
            except (ValueError, TypeError, AttributeError, tk.TclError):
                self._estado_inicial_edicao = dict(self.reg or {})
        # A coluna esquerda continua mostrando a identificação e o resumo clínico.
        # O fechamento restaura a tabela sem reconstruir a página do mapa.
        try:
            self.ui.ativar_resumo_edicao(self)
        except (AttributeError, tk.TclError):
            pass

    def _calcular_largura_conteudo_fixa(self):
        """Dimensiona a área interna pela largura real do painel, não pela tela inteira."""
        for recipiente in (
            getattr(self, "_janela_modal", None),
            getattr(self, "_painel_frame", None),
        ):
            try:
                largura = int(recipiente.winfo_width()) if recipiente is not None else 0
                if largura > 1:
                    return max(300, min(1180, largura - 36))
            except (AttributeError, tk.TclError, TypeError, ValueError):
                continue
        try:
            return max(320, min(1180, int(self.app.winfo_screenwidth()) - 120))
        except (AttributeError, tk.TclError, TypeError, ValueError):
            return 520

    # ----------------------------------------------------------------- construção
    def _reg(self, w):
        self._widgets.append(w)
        # Alguns widgets do CustomTkinter (ex.: CTkSegmentedButton)
        # sobrescrevem bind() e lançam NotImplementedError. O salvamento
        # desses controles já é acionado pelo próprio command do widget.
        for sequencia in ("<FocusOut>", "<ButtonRelease-1>", "<KeyRelease>"):
            try:
                w.bind(
                    sequencia,
                    lambda _e: (
                        self._agendar_salvamento_automatico(),
                        self._agendar_atualizacao_resumo(),
                    ),
                    add="+",
                )
            except (tk.TclError, AttributeError, NotImplementedError):
                continue
        return w

    def _cancelar_recalculo_agendado(self):
        identificador = getattr(self, "_recalculo_after_id", None)
        self._recalculo_after_id = None
        if identificador is not None:
            try:
                self.after_cancel(identificador)
            except (tk.TclError, AttributeError, ValueError):
                pass

    def _agendar_recalculo(self, _evento=None):
        """Agrupa teclas rápidas em um único recálculo clínico."""
        self._cancelar_recalculo_agendado()
        try:
            self._recalculo_after_id = self.after(100, self._executar_recalculo_agendado)
        except (tk.TclError, AttributeError):
            self._recalculo_after_id = None
            self._recalcular()

    def _executar_recalculo_agendado(self):
        self._recalculo_after_id = None
        try:
            if not self.winfo_exists():
                return
        except (tk.TclError, AttributeError):
            return
        self._recalcular()

    def _processar_recalculo_pendente(self):
        """Garante indicadores atualizados antes de coletar ou salvar o registro."""
        if getattr(self, "_recalculo_after_id", None) is None:
            return
        self._cancelar_recalculo_agendado()
        self._recalcular()

    def _agendar_atualizacao_resumo(self, _evento=None):
        """Atualiza o resumo lateral apenas no modo legado; modal preserva o mapa de fundo."""
        if self.somente_leitura or getattr(self, "_janela_modal", None) is not None:
            return
        if self._resumo_after_id is not None:
            try:
                self.after_cancel(self._resumo_after_id)
            except (tk.TclError, AttributeError, ValueError):
                pass
            self._resumo_after_id = None
        agendar = getattr(self, "after", None)
        if callable(agendar):
            try:
                self._resumo_after_id = agendar(180, self._executar_atualizacao_resumo)
                return
            except (tk.TclError, AttributeError):
                self._resumo_after_id = None
        self._executar_atualizacao_resumo()

    def _agendar_atualizacao_resumo_pep(self, _evento=None):
        """Marca os textos livres do PEP como alterados e atualiza resumo/evolução."""
        self._evolucao_pep_resumo_pendente = True
        self._agendar_atualizacao_resumo()

    def _conectar_editor_pep_ao_resumo(self, editor):
        """Vincula os textos livres do PEP ao resumo persistente sem substituir bindings existentes."""
        for atributo in ("t_observacoes", "t_conduta"):
            campo = getattr(editor, atributo, None)
            texto = getattr(campo, "_textbox", None)
            bind = getattr(texto, "bind", None)
            if not callable(bind):
                continue
            for sequencia in ("<KeyRelease>", "<<Paste>>", "<<Cut>>"):
                try:
                    bind(sequencia, self._agendar_atualizacao_resumo_pep, add="+")
                except (tk.TclError, AttributeError, NotImplementedError):
                    continue

    def _executar_atualizacao_resumo(self):
        self._resumo_after_id = None
        if self.somente_leitura or getattr(self, "_janela_modal", None) is not None:
            return
        try:
            if not self.winfo_exists():
                return
        except (tk.TclError, AttributeError):
            return
        if getattr(self, "_evolucao_pep_resumo_pendente", False):
            self._evolucao_pep_resumo_pendente = False
            self._atualizar_evolucao_automatica()
        atualizar = getattr(self.ui, "atualizar_resumo_edicao", None)
        if callable(atualizar):
            atualizar(self)

    def _agendar_salvamento_automatico(self, _evento=None):
        """Agenda a atualização do resumo lateral e o salvamento silencioso após a edição."""
        self._agendar_atualizacao_resumo()
        if not self._autosave_ativo or self.somente_leitura:
            return
        if self._autosave_timer is not None:
            cancelar = getattr(self, "after_cancel", None)
            if callable(cancelar):
                try:
                    cancelar(self._autosave_timer)
                except (tk.TclError, ValueError):
                    pass
        agendar = getattr(self, "after", None)
        if not callable(agendar):
            self._autosave_timer = None
            return
        self._autosave_timer = agendar(500, self._salvar_automaticamente)

    def _salvar_automaticamente(self):
        self._autosave_timer = None
        if not self._autosave_ativo or self.somente_leitura or not self.winfo_exists():
            return
        try:
            reg = self._coletar()
            if self._id_paciente:
                reg["id_paciente"] = self._id_paciente
            mdb.salvar_registro(self.ui.db, reg, self.ui.criterio_idoso, self.ui.lms)
            self.reg = mdb.obter_registro(self.ui.db, self.data_iso, self.leito["id_leito"]) or reg
            self._id_paciente = self.reg.get("id_paciente")
            self._nome_original = self.reg.get("nome_paciente") or self._nome_original
            self._persistir_motivos_tne()
            self._atualizar_evolucao_automatica()
            self.ui._recarregar()
        except (ValueError, sqlite3.Error, tk.TclError):
            return

    def _cancelar_salvamento_automatico(self):
        if self._autosave_timer is not None:
            cancelar = getattr(self, "after_cancel", None)
            if callable(cancelar):
                try:
                    cancelar(self._autosave_timer)
                except (tk.TclError, ValueError):
                    pass
            self._autosave_timer = None

    def _secao(self, titulo):
        destino = getattr(self, "_etapa_container", self.corpo)
        ctk.CTkLabel(destino, text=titulo, font=ctk.CTkFont(size=14, weight="bold"), text_color=VERDE_ESC
                     ).pack(anchor="w", padx=14, pady=(12, 2))
        quadro = ctk.CTkFrame(
            destino, fg_color=tema.BRANCO, border_width=1,
            border_color=tema.BORDA, corner_radius=14
        )
        quadro.pack(fill="x", padx=12, pady=(4, 8))
        self._secoes.append((titulo, quadro))
        self._etapas_secoes.setdefault(getattr(self, "_etapa_montagem", 0), []).append((titulo, quadro))
        return quadro

    def _ir_para_secao(self, titulo):
        """Seleciona uma etapa; mantém compatibilidade com chamadas pelo nome de seção."""
        try:
            indice = self._nomes_etapas.index(titulo)
        except (AttributeError, ValueError):
            secao = next((q for nome, q in self._secoes if nome == titulo), None)
            indice = next(
                (i for i, container in enumerate(self._etapas_containers)
                 if secao is not None and secao.master is container),
                None
            )
        if indice is not None:
            self._mostrar_etapa(indice)

    def _mostrar_etapa(self, indice):
        indice = max(0, min(int(indice), len(self._etapas_containers) - 1))
        self._etapa_atual = indice
        for container in self._etapas_containers:
            container.pack_forget()
        self._etapas_containers[indice].pack(fill="both", expand=True)
        titulo = self._nomes_etapas[indice]
        self.lbl_etapa_atual.configure(
            text=f"Etapa {indice + 1} de {len(self._nomes_etapas)} — {titulo}"
        )
        self.progresso_etapas.set((indice + 1) / len(self._nomes_etapas))
        self.cb_secao.set(titulo)
        self.lbl_orientacao_etapa.configure(text=self._orientacoes_etapas[indice])
        self.btn_etapa_anterior.configure(state="normal" if indice > 0 else "disabled")
        self.btn_etapa_proxima.configure(
            state="disabled" if indice == len(self._etapas_containers) - 1 else "normal"
        )
        if indice in (3, 6) and not self.somente_leitura:
            self._garantir_editor_evolucao_embutida()
        elif indice == 7:
            self._atualizar_evolucao_automatica()
        self._agendar_rolagem_formulario()
        self._agendar_atualizacao_resumo()

    def _etapa_anterior(self):
        if self._etapa_atual > 0:
            self._mostrar_etapa(self._etapa_atual - 1)

    def _proxima_etapa(self):
        if self._etapa_atual == 0 and not self.e_nome.get().strip():
            messagebox.showwarning(
                "Identificação do paciente",
                "Informe o nome do paciente ou vincule um cadastro antes de avançar.",
                parent=self
            )
            self.e_nome.focus_set()
            return
        if self._etapa_atual < len(self._etapas_containers) - 1:
            self._mostrar_etapa(self._etapa_atual + 1)

    def _dados_meta_hidrica(self):
        calculo = getattr(self, "_resultado_meta_hidrica", {}) or {}
        return {
            "metodo": calculo.get("metodo"),
            "fator_ml_kg": calculo.get("fator_ml_kg"),
            "meta_ml_dia": calculo.get("meta_ml_dia"),
            "peso_considerado_kg": calculo.get("peso_considerado_kg"),
            "diurese_24h_ml": nc.parse_num(self.e_diurese_24h.get()),
            "referencia": calculo.get("referencia"),
            "drc": bool(self.var_carac.get("drc") and self.var_carac["drc"].get()),
        }

    def _atualizar_meta_hidrica(self, *_args):
        if not hasattr(self, "e_diurese_24h"):
            return

        drc = bool(self.var_carac.get("drc") and self.var_carac["drc"].get())
        idade_meses, _dias, _meses_decimais, erro_idade = self._idade_para_oms()
        idade_anos = (idade_meses / 12.0) if idade_meses is not None else None

        if drc:
            if self._linha_fator_hidrico_visivel:
                self.linha_fator_hidrico.pack_forget()
                self._linha_fator_hidrico_visivel = False
            if not self._linha_diurese_visivel:
                self.linha_diurese.pack(fill="x", padx=10, pady=4, before=self.frame_outras_condicoes)
                self._linha_diurese_visivel = True
        else:
            if self._linha_diurese_visivel:
                self.linha_diurese.pack_forget()
                self._linha_diurese_visivel = False
            _set_entry(self.e_diurese_24h, "")
            menor_de_idade = idade_anos is not None and idade_anos < 18
            if menor_de_idade:
                if self._linha_fator_hidrico_visivel:
                    self.linha_fator_hidrico.pack_forget()
                    self._linha_fator_hidrico_visivel = False
            elif not self._linha_fator_hidrico_visivel:
                self.linha_fator_hidrico.pack(fill="x", padx=10, pady=4)
                self._linha_fator_hidrico_visivel = True

        peso = getattr(self, "_peso_ajustado_calculo", None)
        diurese = nc.parse_num(self.e_diurese_24h.get()) if drc else None

        try:
            if drc:
                calculo = avaliacao.calcular_meta_hidrica_automatica(
                    peso_kg=peso, idade_anos=idade_anos, drc=True,
                    diurese_24h_ml=diurese,
                )
            elif idade_anos is not None and idade_anos < 18:
                calculo = {
                    "meta_ml_dia": None, "fator_ml_kg": None,
                    "metodo": "Pediatria — individualizar",
                    "referencia": "Não aplicar automaticamente fatores de adultos/idosos a menores de 18 anos; individualize pela referência pediátrica.",
                }
            else:
                metodo = self.cb_meta_hidrica_ml_kg.get().strip()
                if not metodo and idade_anos is not None:
                    metodo = avaliacao.metodo_hidrico_automatico_por_idade(idade_anos) or ""
                    if metodo in avaliacao.FAIXAS_META_HIDRICA:
                        self.cb_meta_hidrica_ml_kg.set(metodo)
                if not metodo:
                    calculo = {
                        "meta_ml_dia": None, "fator_ml_kg": None,
                        "metodo": "Pendente",
                        "referencia": "Selecione a referência hídrica em mL/kg/dia.",
                    }
                else:
                    calculo = avaliacao.calcular_meta_hidrica(
                        peso_kg=peso, metodo=metodo,
                    )
                    calculo["peso_considerado_kg"] = peso
        except ValueError as exc:
            calculo = {"meta_ml_dia": None, "metodo": "Pendente", "erro": str(exc)}

        if calculo.get("peso_considerado_kg") is None:
            calculo["peso_considerado_kg"] = peso if not drc else None
        self._resultado_meta_hidrica = calculo
        self._meta_hidrica_ml = calculo.get("meta_ml_dia")

        if drc:
            if diurese is None:
                texto = "Informe a diurese medida nas últimas 24 horas para estimar o volume hídrico."
            else:
                texto = (
                    f"Meta hídrica estimada: {self._meta_hidrica_ml} mL/dia "
                    f"(500 mL + {diurese:g} mL de diurese)."
                )
            aviso = (
                "DRC marcada: 500 mL + diurese é uma referência descrita para hemodiálise, "
                "não um limite universal para toda DRC. Confirme a meta com a nefrologia, "
                "considerando diurese residual, edema, perdas e balanço hídrico. "
                "O seletor de mL/kg/dia não se aplica neste caso."
            )
        elif idade_anos is not None and idade_anos < 18:
            texto = (
                "Meta hídrica pediátrica: individualizar conforme idade, peso, condição clínica "
                "e referência pediátrica. Não foi aplicada a tabela de adultos/idosos."
            )
            aviso = ""
        elif self._meta_hidrica_ml is None:
            texto = "Meta hídrica pendente. " + (
                calculo.get("referencia") or erro_idade or "Informe idade, peso e selecione mL/kg/dia."
            )
            aviso = ""
        else:
            fator = calculo.get("fator_ml_kg")
            texto = (
                f"Meta hídrica estimada: {self._meta_hidrica_ml} mL/dia "
                f"({fator:g} mL/kg/dia × {nc.fmt_num(peso, 1)} kg; peso corrigido)."
            )
            aviso = (
                "A meta representa o volume hídrico total diário: contabilize água da dieta, "
                "diluições, lavagens e soluções/soros."
            )
        self.lbl_meta_hidrica_resultado.configure(text=texto)
        self.lbl_meta_hidrica_aviso.configure(text=aviso)



    def _agendar_rolagem_formulario(self, _evento=None):
        """Agenda a medição do conteúdo sem depender de atributos privados do CustomTkinter."""
        if not self._rolagem_canvas_nativa:
            return
        if getattr(self, "_rolagem_agendada", False):
            return
        self._rolagem_agendada = True
        try:
            self.after(60, self._executar_atualizacao_rolagem)
        except (tk.TclError, AttributeError):
            self._rolagem_agendada = False
            self._atualizar_rolagem_formulario()

    def _executar_atualizacao_rolagem(self):
        self._rolagem_agendada = False
        self._atualizar_rolagem_formulario()

    def _rolar_canvas_formulario(self, evento):
        """Move o formulário em pequenos deslocamentos de pixels, sem saltos de tela."""
        if not self._rolagem_canvas_nativa:
            return None
        try:
            pixels = pixels_rolagem_mouse(
                getattr(evento, "delta", 0),
                numero=getattr(evento, "num", None),
            )
            if not pixels:
                return None
            # Não captura a roda se o formulário já chegou ao limite.
            return "break" if rolar_canvas_em_pixels(
                self._canvas_form, pixels, eixo="y"
            ) else None
        except (AttributeError, tk.TclError, TypeError, ValueError):
            return None

    def _configurar_rolagem_formulario(self):
        """Configura uma área rolável independente, sem acessar widgets internos do CTk."""
        if not self._rolagem_canvas_nativa:
            return
        try:
            self._canvas_form.configure(yscrollcommand=self._barra_rolagem_form.set)
            self._barra_rolagem_form.configure(command=self._canvas_form.yview)
            self._corpo_form.bind("<Configure>", self._agendar_rolagem_formulario, add="+")
            # O Canvas e o conteúdo usam a largura fixa calculada na abertura.
            # Só a região vertical é atualizada quando o conteúdo da etapa muda.
            _registrar_rolagem_formulario(self)
            self._atualizar_rolagem_formulario()
            # O editor de leito tem largura fixa de 50%; uma medição após a montagem
            # é suficiente. Repetir medições em 120/350/800 ms causava churn de geometria
            # justamente durante a abertura da sidebar.
        except (AttributeError, tk.TclError, TypeError, ValueError):
            return

    def _atualizar_rolagem_formulario(self):
        """Atualiza a altura total rolável depois da construção ou redimensionamento."""
        if not self._rolagem_canvas_nativa:
            return
        try:
            caixa = self._canvas_form.bbox(self._janela_corpo_form)
            if caixa:
                self._canvas_form.configure(scrollregion=caixa)
        except (AttributeError, tk.TclError, TypeError, ValueError):
            return

    def _linha(self, quadro):
        f = ctk.CTkFrame(quadro, fg_color="transparent")
        f.pack(fill="x", padx=10, pady=4)
        f._meta_linha_visivel = True
        f._layout_vertical = False
        self._linhas_layout_fixo.append(f)
        return f

    def _aplicar_layout_fixo_linhas(self):
        """Define uma vez a composição de cada linha para a largura 50/50 da ficha."""
        largura_linha = max(360, self._largura_conteudo_fixa - 46)
        for linha in self._linhas_layout_fixo:
            try:
                if not getattr(linha, "_nutrilab_visivel", True):
                    linha.pack_forget()
                    continue
                filhos = linha.winfo_children()
                if not filhos:
                    continue
                requerida = sum(
                    max(1, int(widget.winfo_reqwidth())) for widget in filhos
                ) + max(0, len(filhos) - 1) * 12
                vertical = requerida > largura_linha
                linha._layout_vertical = vertical
                for widget in filhos:
                    widget.pack_forget()
                    if vertical:
                        widget.pack(side="top", anchor="w", fill="x", padx=(0, 8), pady=2)
                    else:
                        widget.pack(side="left", padx=(0, 12), pady=0)
            except (AttributeError, tk.TclError, TypeError, ValueError):
                continue

    def _entrada(self, pai, rotulo, largura=80, **kw):
        ctk.CTkLabel(
            pai, text=rotulo, anchor="w", justify="left", wraplength=self._wraplength_controles
        ).pack(side="left", padx=(0, 4))
        e = self._reg(ctk.CTkEntry(pai, width=largura, **kw))
        e.pack(side="left", padx=(0, 12))
        e.bind("<KeyRelease>", lambda _ev: (self._agendar_recalculo(), self._agendar_salvamento_automatico()))
        return e

    def _seg(self, pai, rotulo, valores, cmd=None):
        if rotulo:
            ctk.CTkLabel(
                pai, text=rotulo, anchor="w", justify="left", wraplength=self._wraplength_controles
            ).pack(side="left", padx=(0, 4))
        # CTkSegmentedButton usa uma faixa cinza por padrão. No formulário branco
        # do leito, essa faixa ficava visível atrás dos segmentos e desalinhada
        # com a altura dos botões. Definimos explicitamente a superfície e os estados.
        s = self._reg(tema.segmentado(
            pai,
            values=valores,
            command=lambda v: (
                cmd(v) if cmd else None,
                self._recalcular(),
                self._agendar_salvamento_automatico(),
            ),
            fg_color=tema.BRANCO,
            selected_color=tema.VERDE_CLARO,
            selected_hover_color=tema.SELECAO_HOVER,
            unselected_color=tema.BRANCO,
            unselected_hover_color=tema.VERDE_CLARO,
            text_color=tema.TEXTO,
            text_color_disabled=tema.SUAVE,
            corner_radius=tema.RAIO_CONTROLE,
            height=32,
            font=tema.fonte(11, "bold"),
        ))
        s.pack(side="left", padx=(0, 12), pady=1)
        return s

    def _montar(self):
        self._nomes_etapas = [
            "Identificação",
            "Antropometria",
            "Triagem nutricional — NRS-2002",
            "Dieta e metas",
            "Suplementação / dieta enteral",
            "Acompanhamento e escalas",
            "Observações da Nutrição",
            "Evolução Nutricional",
        ]
        self._orientacoes_etapas = [
            ("Confirme o nome do paciente e, quando possível, use Buscar cadastrado para vincular o histórico correto. "
             "Informe idade, sexo, cor e se há acompanhante."),
            ("Registre as medidas e informe se foram referidas pelo paciente ou aferidas pela equipe. "
             "Quando usar estimativa automática por AJ, PP ou PB, o sistema identifica o método. "
             "Edema, ascite e amputações corrigem o peso usado no IMC e nas metas."),
            ("Responda à NRS-2002 após conferir a antropometria. Revise estado nutricional e gravidade da doença "
             "para concluir a classificação e a data de reavaliação."),
            ("Defina via, dieta, consistência e metas energética, proteica, de fibras e hídrica. "
             "Escolha uma referência hídrica ou informe um total manual. Em DRC, não aplique 500 mL/dia automaticamente."),
            ("Cadastre suplementos ou fórmula enteral, dose diária, diluição, água e horários/preparações. "
             "Confira o aporte energético, proteico e de fibras."),
            ("Registre preferências, aversões, funcionamento intestinal e as escalas de Bristol, urina e aceitação. "
             "Use as imagens de apoio e confira os dados registrados."),
            ("Esta etapa não possui uma segunda evolução. A evolução nutricional única é consolidada "
             "com os dados do mapa e revisada na etapa 8."),
            ("Revise a evolução nutricional gerada a partir dos dados do mapa. "
             "Confira comparações, cálculos e referências antes de copiar para o prontuário."),
        ]
        barra_secoes = ctk.CTkFrame(self, fg_color="transparent")
        barra_secoes.pack(fill="x", padx=10, pady=(5, 1))
        self.lbl_etapa_atual = ctk.CTkLabel(
            barra_secoes, text="", font=ctk.CTkFont(size=12, weight="bold"), text_color=VERDE_ESC
        )
        self.lbl_etapa_atual.pack(anchor="w", padx=2, pady=(0, 2))
        self.progresso_etapas = ctk.CTkProgressBar(barra_secoes, height=7)
        self.progresso_etapas.pack(fill="x", padx=2, pady=(0, 4))
        ctk.CTkLabel(barra_secoes, text="Ir para etapa:", text_color=tema.SUAVE).pack(
            side="left", padx=(2, 8)
        )
        self.cb_secao = ctk.CTkComboBox(
            barra_secoes, values=self._nomes_etapas, width=260, state="readonly",
            command=self._ir_para_secao
        )
        self.cb_secao.pack(side="left", fill="x", expand=True)
        self.cb_secao.set(self._nomes_etapas[0])
        # A sidebar do mapa usa Canvas/Scrollbar nativos. Isso evita depender de
        # atributos internos do CTkScrollableFrame, cuja geometria varia entre versões.
        self._corpo_form = ctk.CTkFrame(self, fg_color="transparent")
        self._corpo_form.pack(fill="both", expand=True, padx=6, pady=(2, 0))
        self._canvas_form = tk.Canvas(
            self._corpo_form, background=tema.cor_atual(tema.FUNDO), borderwidth=0,
            highlightthickness=0, relief="flat"
        )
        self._rolagem_canvas_nativa = callable(getattr(self._canvas_form, "create_window", None))
        self._janela_corpo_form = None
        if self._rolagem_canvas_nativa:
            self._barra_rolagem_form = ttk.Scrollbar(
                self._corpo_form, orient="vertical", command=self._canvas_form.yview
            )
            self._canvas_form.configure(yscrollcommand=self._barra_rolagem_form.set)
            self._canvas_form.pack(side="left", fill="both", expand=True)
            self._barra_rolagem_form.pack(side="right", fill="y", padx=(3, 0))
            self.corpo = ctk.CTkFrame(self._canvas_form, fg_color=FUNDO, corner_radius=0)
            self._janela_corpo_form = self._canvas_form.create_window(
                (0, 0), window=self.corpo, anchor="nw",
                width=self._largura_conteudo_fixa,
            )
        else:
            # Alguns hosts de teste encapsulam Canvas sem suporte a create_window.
            # Neles, mantém a construção funcional com o scrollable frame público
            # do CustomTkinter; a execução normal utiliza o Canvas nativo acima.
            self._canvas_form.destroy()
            self._corpo_form.destroy()
            self.corpo = ctk.CTkScrollableFrame(
                self, fg_color=FUNDO, scrollbar_button_color=VERDE,
                scrollbar_button_hover_color=VERDE_HOVER, height=560
            )
            self.corpo.pack(fill="both", expand=True, padx=6, pady=(2, 0))
            self._barra_rolagem_form = None
        # Uma página por etapa evita mostrar todos os campos de uma só vez.
        self._etapas_containers = [
            ctk.CTkFrame(self.corpo, fg_color="transparent") for _ in self._nomes_etapas
        ]
        self._etapas_secoes = {i: [] for i in range(len(self._nomes_etapas))}
        self._etapa_atual = 0
        self._etapa_montagem = 0
        self._etapa_container = self._etapas_containers[0]

        # A medição é atualizada após construir todas as seções e a cada resize.

        q = self._secao(f"Identificação  -  Leito {self.leito['codigo']}")
        l = self._linha(q)
        ctk.CTkLabel(l, text="Paciente").pack(side="left", padx=(0, 4))
        self.e_nome = self._reg(ctk.CTkEntry(l, width=420, font=ctk.CTkFont(size=13, weight="bold"),
                                             placeholder_text="Nome completo do paciente"))
        self.e_nome.pack(side="left", padx=(0, 8), fill="x", expand=True)
        self.b_buscar = self._reg(_btn(l, "Buscar cadastrado", self._buscar_paciente, 150, CINZA_BTN, CINZA_HOVER, 28))
        self.b_buscar.pack(side="left")
        l = self._linha(q)
        self.seg_acomp = self._seg(l, "Acompanhante?", ["Sim", "Não"])
        self.e_idade = self._entrada(l, "Idade (anos)", 60)
        self.lbl_meses_idade = ctk.CTkLabel(l, text="Meses adicionais:")
        self.lbl_meses_idade.pack(side="left", padx=(0, 4))
        self.e_meses = self._reg(ctk.CTkEntry(l, width=45))
        self.e_meses.pack(side="left", padx=(0, 12))
        self.e_meses.bind("<KeyRelease>", lambda _e: (self._recalcular(), self._atualizar_visibilidade_oms()), add="+")
        self.e_idade.bind("<KeyRelease>", lambda _e: self._atualizar_visibilidade_oms(), add="+")
        l = self._linha(q)
        self.seg_sexo = self._seg(l, "Sexo", ["Homem", "Mulher"], cmd=self._sexo_mudou)
        self.seg_cor = self._seg(l, "Cor", ["Branco", "Negro"])

        self._etapa_montagem = 1
        self._etapa_container = self._etapas_containers[1]
        q = self._secao("Antropometria")
        self.var_antropometria_nao_realizada = tk.IntVar(value=0)
        self.chk_antropometria_nao_realizada = self._reg(ctk.CTkCheckBox(
            q, text="Não foi possível realizar a antropometria nesta avaliação",
            variable=self.var_antropometria_nao_realizada,
            command=self._alternar_antropometria_nao_realizada,
        ))
        self.chk_antropometria_nao_realizada.pack(anchor="w", padx=12, pady=(4, 2))
        self.t_motivo_antropometria = self._reg(AutoGrowTextbox(
            q, height=58, wrap="word", border_width=1, border_color=tema.BORDA,
        ))
        self.t_motivo_antropometria.pack(fill="x", padx=12, pady=(0, 8))
        self.t_motivo_antropometria.configure(state="disabled")
        l = self._linha(q)
        self.e_aj = self._entrada(l, "AJ - altura do joelho (cm)", 70)
        self.e_aj.bind("<KeyRelease>",self._atualizar_visibilidade_checkbox_antropometria,add="+")
        self.e_pp = self._entrada(l, "PP - panturrilha (cm)", 70)
        self.e_pb = self._entrada(l, "PB - braço (cm)", 70)
        for campo in (self.e_pp, self.e_pb):
            campo.bind("<KeyRelease>", self._atualizar_visibilidade_checkbox_antropometria, add="+")
        l = self._linha(q)
        self.e_altura = self._entrada(l, "Altura (cm)", 80)
        self.e_altura.bind("<KeyRelease>", self._atualizar_visibilidade_checkbox_antropometria, add="+")
        self.seg_alt=self._seg(l,"Origem da altura:",["Estimada","Aferida","Referida","Real (legado)"],cmd=self._origem_altura_mudou)
        self.b_alt = self._reg(_btn(l, "Estimar pela AJ", self._estimar_altura, 130, CINZA_BTN, CINZA_HOVER, 28))
        self.b_alt.pack(side="left")
        l = self._linha(q)
        self.e_peso = self._entrada(l, "Peso (kg)", 80)
        self.e_peso.bind("<KeyRelease>", self._atualizar_visibilidade_checkbox_antropometria, add="+")
        self.seg_peso=self._seg(l,"Origem do peso:",["Estimado","Aferido","Referido","Real (legado)"],cmd=self._origem_peso_mudou)
        self.b_peso = self._reg(_btn(l, "Estimar por AJ + PB", self._estimar_peso, 150, CINZA_BTN, CINZA_HOVER, 28))
        self.b_peso.pack(side="left")

        # Edema, ascite e amputações integram a antropometria porque alteram o peso
        # utilizado no IMC e no cálculo das metas por kg.
        l = self._linha(q)
        ctk.CTkLabel(l, text="Edema:").pack(side="left", padx=(0, 4))
        self.cb_av_edema = self._reg(ctk.CTkComboBox(
            l, values=list(avaliacao.EDEMA), width=190, state="readonly",
            command=lambda _v: self._recalcular()))
        self.cb_av_edema.set("Ausente")
        self.cb_av_edema.pack(side="left", padx=(0, 14))
        ctk.CTkLabel(l, text="Ascite:").pack(side="left", padx=(0, 4))
        self.cb_av_ascite = self._reg(ctk.CTkComboBox(
            l, values=list(avaliacao.ASCITE), width=180, state="readonly",
            command=lambda _v: self._recalcular()))
        self.cb_av_ascite.set("Ausente")
        self.cb_av_ascite.pack(side="left")

        l = self._linha(q)
        ctk.CTkLabel(l, text="Amputação de membros:", font=ctk.CTkFont(weight="bold")).pack(side="left", padx=(0, 8))
        ctk.CTkLabel(
            l, text="Informe a quantidade em cada nível: 0 = nenhuma; 1 = unilateral; 2 = bilateral.",
            text_color=tema.SUAVE, font=ctk.CTkFont(size=10)
        ).pack(side="left")
        self.av_amputacoes={};niveis=list(avaliacao.AMPUTACOES)
        for grupo in (niveis[:3],niveis[3:]):
            l=self._linha(q)
            for nivel in grupo:
                box=ctk.CTkFrame(l,fg_color="transparent");box.pack(side="left",padx=(0,12),pady=2)
                ctk.CTkLabel(box,text=nivel,anchor="w").pack(anchor="w")
                seg=self._reg(ctk.CTkSegmentedButton(box, values=["0", "1", "2"], width=112, command=lambda _v: self._recalcular()))
                seg.set("0");seg.pack(anchor="w");self.av_amputacoes[nivel]=seg

        self.lbl_peso_corrigido = ctk.CTkLabel(
            q, text="Peso considerado nos cálculos: informe o peso ou as medidas necessárias à estimativa.",
            text_color=tema.SUAVE, wraplength=self._wraplength_fixo, justify="left",
            font=ctk.CTkFont(size=11, weight="bold")
        )
        self.lbl_peso_corrigido.pack(anchor="w", padx=12, pady=(2, 2))
        self.lbl_avaliacao_classificacao = ctk.CTkLabel(
            q, text="Classificação antropométrica: informe os dados necessários.",
            font=ctk.CTkFont(size=12, weight="bold"), text_color=VERDE_ESC, anchor="w"
        )
        self.lbl_avaliacao_classificacao.pack(anchor="w", padx=12, pady=(0, 6))

        l = self._linha(q)
        ctk.CTkLabel(l, text="Horário da pesagem aferida (HH:MM; opcional):").pack(side="left", padx=(0, 8))
        self.e_hora_peso = self._entrada(l, "HH:MM", 75)
        l = self._linha(q)
        ctk.CTkLabel(l, text="IMC (kg/m²):").pack(side="left")
        self.lbl_imc = ctk.CTkLabel(l, text="-", font=ctk.CTkFont(size=14, weight="bold"))
        self.lbl_imc.pack(side="left", padx=6)
        self.lbl_class = ctk.CTkLabel(l, text="", text_color=tema.ERRO, font=ctk.CTkFont(size=14, weight="bold"))
        self.lbl_class.pack(side="left")
        self.lbl_info = ctk.CTkLabel(q, text="", text_color=tema.SUAVE, wraplength=self._wraplength_fixo, justify="left",
                                     font=ctk.CTkFont(size=11))
        self.lbl_info.pack(anchor="w", padx=12, pady=(0, 6))
        self.lbl_oms_pediatria = ctk.CTkLabel(
            q, text="OMS pediatria: informe idade, sexo, peso e altura; o resultado exige tabela oficial.",
            text_color=tema.SUAVE, wraplength=self._wraplength_fixo, justify="left", font=ctk.CTkFont(size=11))
        self.lbl_oms_pediatria.pack(anchor="w", padx=12, pady=(0, 2))
        self.lbl_oms_instrucao = ctk.CTkLabel(
            q, text="Medida OMS: comprimento deitado antes de 24 meses; estatura em pé a partir de 24 meses.",
            text_color=tema.SUAVE, wraplength=self._wraplength_fixo, justify="left", font=ctk.CTkFont(size=10)
        )
        self.lbl_oms_instrucao.pack(anchor="w", padx=12, pady=(0, 4))
        linha_curvas = self._linha(q)
        self.b_curvas_oms = self._reg(_btn(linha_curvas, "Ver curvas OMS", self._abrir_curvas_oms,
                                            130, CINZA_BTN, CINZA_HOVER, 28))
        self.b_curvas_oms.pack(side="left")

        self._etapa_montagem = 3
        self._etapa_container = self._etapas_containers[3]
        q = self._secao("Dieta")
        l = self._linha(q)
        self.seg_via = self._seg(l, "Via", mdb.VIAS, cmd=self._via_mudou)
        l = self._linha(q)
        self.seg_cons = self._seg(l, "Consistência", mdb.CONSISTENCIAS,
                                  cmd=lambda _v: self._recalcular_oferta())
        self.frame_tne_motivos = ctk.CTkFrame(q, fg_color="transparent")
        self.frame_tne_motivos.pack(fill="x", padx=12, pady=(0, 4))
        self._tne_motivos_visivel = True
        self.tne_vars = {}
        for chave, rotulo in (
            ("retrolimentação", "Retroalimentação"),
            ("vômitos", "Vômitos"),
            ("diarreia", "Diarreia"),
        ):
            variavel = tk.IntVar(value=0)
            self._reg(ctk.CTkCheckBox(
                self.frame_tne_motivos, text=rotulo, variable=variavel,
                command=self._agendar_salvamento_automatico,
            )).pack(side="left", padx=(0, 14))
            self.tne_vars[chave] = variavel
        self.frame_tne_motivos.pack_forget()
        self._tne_motivos_visivel = False

        l = self._linha(q)
        self.seg_dva = self._seg(l, "DVA (Drogas vasoativas)", ["Sim", "Não"])
        self.seg_dva.set("Não")
        ctk.CTkLabel(q, text="Características nutricionais:", font=ctk.CTkFont(size=12, weight="bold")).pack(
            anchor="w", padx=12, pady=(6, 2)
        )
        ctk.CTkLabel(
            q, text="Selecione todas as condições e características aplicáveis. As orientações, faixas por idade e fontes aparecem logo abaixo para conferência.",
            text_color=tema.SUAVE, wraplength=self._wraplength_fixo, justify="left",
            font=ctk.CTkFont(size=10)
        ).pack(anchor="w", padx=12, pady=(0, 3))
        self._caracteristicas_catalogo = mdb.listar_caracteristicas_nutricionais(
            self.ui.db, apenas_ativas=False
        )
        self.var_carac = {}
        linha_carac = None
        colunas_carac = 0
        for item_carac in self._caracteristicas_catalogo:
            codigo_carac = item_carac["codigo"]
            self.var_carac[codigo_carac] = tk.IntVar(value=0)
            if not item_carac.get("ativo"):
                continue
            if linha_carac is None or colunas_carac >= 2:
                linha_carac = self._linha(q)
                colunas_carac = 0
            self._reg(ctk.CTkCheckBox(
                linha_carac, text=f'{item_carac["sigla"]} — {item_carac["nome"]}',
                variable=self.var_carac[codigo_carac], width=20,
                command=lambda codigo=codigo_carac: self._caracteristica_mudou(codigo)
            )).pack(side="left", padx=(0, 16))
            colunas_carac += 1

        self.frame_condicoes_especificas = ctk.CTkFrame(q, fg_color="transparent")
        self.frame_condicoes_especificas.pack(fill="x", padx=12, pady=(0, 4))
        self.linha_tipo_dm = ctk.CTkFrame(self.frame_condicoes_especificas, fg_color="transparent")
        ctk.CTkLabel(self.linha_tipo_dm, text="Tipo de diabetes:", width=150, anchor="w").pack(side="left")
        self.cb_tipo_dm=self._reg(ctk.CTkComboBox(self.linha_tipo_dm,values=["Tipo 2","Tipo 1","Gestacional"],width=150,state="readonly",command=lambda _v:self._caracteristica_mudou("dm")))
        self.cb_tipo_dm.set("Tipo 2")
        self.cb_tipo_dm.pack(side="left")
        self.linha_tipo_dm.pack(fill="x", pady=2)
        self.linha_modalidade_drc = ctk.CTkFrame(self.frame_condicoes_especificas, fg_color="transparent")
        ctk.CTkLabel(self.linha_modalidade_drc, text="Tratamento da DRC:", width=150, anchor="w").pack(side="left")
        self.cb_modalidade_drc = self._reg(ctk.CTkComboBox(
            self.linha_modalidade_drc,
            values=["Não informado", "Tratamento conservador", "Hemodiálise", "Diálise peritoneal"],
            width=220, state="readonly",
            command=lambda _v: self._caracteristica_mudou("drc"),
        ))
        self.cb_modalidade_drc.set("Não informado")
        self.cb_modalidade_drc.pack(side="left")
        self.linha_modalidade_drc.pack(fill="x", pady=2)
        self._atualizar_campos_condicoes_especificas()

        self.frame_recomendacoes_caracteristicas = ctk.CTkFrame(
            q, fg_color="transparent"
        )
        self.frame_recomendacoes_caracteristicas.pack(
            fill="x", padx=12, pady=(0, 6)
        )
        self._labels_recomendacoes_caracteristicas = []
        self.e_idade.bind(
            "<KeyRelease>",
            lambda _evento: self._atualizar_recomendacoes_caracteristicas(),
            add="+",
        )
        self.e_meses.bind(
            "<KeyRelease>",
            lambda _evento: self._atualizar_recomendacoes_caracteristicas(),
            add="+",
        )
        self.e_idade.bind("<KeyRelease>", lambda _evento: self._atualizar_opcoes_metodos_energeticos(), add="+")
        self.e_meses.bind("<KeyRelease>", lambda _evento: self._atualizar_opcoes_metodos_energeticos(), add="+")
        # A diurese aparece junto aos dados da DRC, antes das metas.
        self.linha_diurese = self._linha(q)
        ctk.CTkLabel(
            self.linha_diurese, text="Diurese das últimas 24 horas (mL):"
        ).pack(side="left", padx=(0, 6))
        self.e_diurese_24h = self._reg(ctk.CTkEntry(
            self.linha_diurese, width=125, placeholder_text="Ex.: 400"
        ))
        self.e_diurese_24h.pack(side="left", padx=(0, 8))
        self.e_diurese_24h.bind(
            "<KeyRelease>",
            lambda _e: (self._atualizar_meta_hidrica(), self._agendar_salvamento_automatico()),
            add="+"
        )
        self.linha_diurese.pack_forget()
        self._linha_diurese_visivel = False

        self.frame_outras_condicoes = self._linha(q)
        l = self.frame_outras_condicoes
        ctk.CTkLabel(l, text="Outras doenças relatadas:").pack(side="left", padx=(0, 6))
        self.var_cond = {}
        for codigo, nome in mdb.CONDICOES:
            self.var_cond[codigo] = tk.IntVar(value=0)
            self._reg(ctk.CTkCheckBox(l, text=nome, variable=self.var_cond[codigo], width=20)).pack(side="left", padx=6)
        ctk.CTkLabel(l, text="(com as marcações acima, escolhem as condutas de alta)", text_color=tema.SUAVE,
                     font=ctk.CTkFont(size=11)).pack(side="left", padx=8)
        l = self._linha(q)
        self.btn_refeicoes_dia = self._reg(_btn(
            l, "Registrar refeições orais do dia", self._abrir_refeicoes_dia,
            230, VERDE_ESC, tema.VERDE_HOVER, 28
        ))
        self.btn_refeicoes_dia.pack(side="left", padx=(0, 8))
        ctk.CTkLabel(
            l, text="Registro por paciente e data; oferta e consumo são situações diferentes.",
            text_color=tema.SUAVE, font=ctk.CTkFont(size=10)
        ).pack(side="left")
        l = self._linha(q)
        ctk.CTkLabel(q, text="1. Meta energética", font=ctk.CTkFont(size=13, weight="bold"),
                     text_color=VERDE_ESC).pack(anchor="w", padx=12, pady=(8, 2))
        ctk.CTkLabel(q, text="1) Escolha o método. 2) Preencha somente os dados solicitados para esse método. 3) Confira a conta e o total antes de salvar.",
                     text_color=tema.SUAVE, wraplength=self._wraplength_fixo, justify="left",
                     font=ctk.CTkFont(size=11)).pack(anchor="w", padx=12, pady=(0, 5))
        self.lbl_meta_peso_ref = ctk.CTkLabel(
            q, text="Peso de referência para as metas: informe a antropometria.",
            text_color=tema.SUAVE, font=ctk.CTkFont(size=11), anchor="w")
        self.lbl_meta_peso_ref.pack(anchor="w", padx=12, pady=(0, 4))
        ctk.CTkLabel(l, text="Método energético:").pack(side="left", padx=(0, 5))
        self.cb_meta_kcal_metodo = self._reg(ctk.CTkComboBox(
            l, values=["Manual", "Fórmula de bolso", "Harris-Benedict (1919)", "Mifflin-St Jeor (1990)", "Cunningham (1980)", "DRI 2023 (EER)"],
            width=250, state="readonly", command=self._metodo_energetico_mudou
        ))
        self.cb_meta_kcal_metodo.set("Manual")
        self.cb_meta_kcal_metodo.pack(side="left", padx=(0, 8))
        linha_meta_kcal_total = self._linha(q)
        ctk.CTkLabel(linha_meta_kcal_total, text="Meta energética calculada / prescrita:").pack(side="left", padx=(0, 6))
        self.e_meta_kcal = self._entrada(linha_meta_kcal_total, "Total (kcal/dia)", 150)
        self.e_meta_kcal.bind(
            "<KeyRelease>", self._meta_kcal_editada_manualmente, add="+"
        )

        self.frame_meta_dinamica = ctk.CTkFrame(q, fg_color="transparent")
        self.frame_meta_dinamica.pack(fill="x")
        self.linha_meta_kcal_fator = self._linha(self.frame_meta_dinamica)
        l = self.linha_meta_kcal_fator
        ctk.CTkLabel(l, text="Fator energético:").pack(side="left", padx=(0, 5))
        self.cb_meta_kcal_kg = self._reg(ctk.CTkComboBox(
            l, values=["25", "30", "35"], width=76, state="readonly",
            command=lambda _v: self._atualizar_meta_energetica()
        ))
        self.cb_meta_kcal_kg.set("30")
        self.cb_meta_kcal_kg.pack(side="left", padx=(0, 5))
        ctk.CTkLabel(l, text="kcal/kg/dia").pack(side="left", padx=(0, 8))

        self.linha_tmb_fator = self._linha(self.frame_meta_dinamica)
        l = self.linha_tmb_fator
        ctk.CTkLabel(l, text="Fator de atividade/estresse informado:").pack(side="left", padx=(0, 5))
        self.e_fator_tmb = self._reg(ctk.CTkEntry(l, width=100, placeholder_text="ex.: 1,2"))
        self.e_fator_tmb.pack(side="left", padx=(0, 6))
        self.e_fator_tmb.bind("<KeyRelease>", lambda _e: self._atualizar_meta_energetica(), add="+")
        self.linha_tmb_gordura = self._linha(self.frame_meta_dinamica)
        l = self.linha_tmb_gordura
        ctk.CTkLabel(l, text="% de gordura corporal (para Cunningham):").pack(side="left", padx=(0, 5))
        self.e_gordura_tmb = self._reg(ctk.CTkEntry(l, width=100, placeholder_text="% gordura"))
        self.e_gordura_tmb.pack(side="left", padx=(0, 6))
        self.e_gordura_tmb.bind("<KeyRelease>", lambda _e: self._atualizar_meta_energetica(), add="+")
        self.linha_dri_pal = self._linha(self.frame_meta_dinamica)
        l = self.linha_dri_pal
        ctk.CTkLabel(l, text="NAF (Nível de Atividade Física):").pack(side="left", padx=(0, 5))
        self.cb_dri_pal = self._reg(ctk.CTkComboBox(
            l, values=["Inativo", "Pouco ativo", "Ativo", "Muito ativo"],
            width=150, state="readonly", command=lambda _v: self._atualizar_meta_energetica()
        ))
        self.cb_dri_pal.set("Inativo")
        self.cb_dri_pal.pack(side="left", padx=(0, 8))


        self.linha_dri_condicao = self._linha(self.frame_meta_dinamica)
        l = self.linha_dri_condicao
        ctk.CTkLabel(l, text="Condição reprodutiva:").pack(side="left", padx=(0, 5))
        self.cb_dri_condicao = self._reg(ctk.CTkComboBox(
            l, values=["Selecione", "Não se aplica", "Gestante", "Lactante"],
            width=170, state="readonly", command=lambda _v: self._atualizar_meta_energetica()
        ))
        self.cb_dri_condicao.set("Selecione")
        self.cb_dri_condicao.pack(side="left")

        self.linha_dri_semanas = self._linha(self.frame_meta_dinamica)
        l = self.linha_dri_semanas
        ctk.CTkLabel(l, text="Semanas de gestação:").pack(side="left", padx=(0, 6))
        self.e_dri_semanas = self._reg(ctk.CTkEntry(l, width=95, placeholder_text="Semanas"))
        self.e_dri_semanas.pack(side="left", padx=(0, 6))
        self.e_dri_semanas.bind("<KeyRelease>", lambda _e: self._atualizar_meta_energetica(), add="+")

        self.linha_dri_imc_pre = self._linha(self.frame_meta_dinamica)
        l = self.linha_dri_imc_pre
        ctk.CTkLabel(l, text="IMC pré-gestacional (2º/3º trimestre):").pack(side="left", padx=(0, 6))
        self.cb_dri_imc_pre = self._reg(ctk.CTkComboBox(
            l, values=["—", "Baixo peso", "Eutrofia", "Sobrepeso", "Obesidade"],
            width=130, state="readonly", command=lambda _v: self._atualizar_meta_energetica()
        ))
        self.cb_dri_imc_pre.set("—")
        self.cb_dri_imc_pre.pack(side="left")

        self.linha_dri_meses_posparto = self._linha(self.frame_meta_dinamica)
        l = self.linha_dri_meses_posparto
        ctk.CTkLabel(l, text="Meses pós-parto:").pack(side="left", padx=(0, 6))
        self.e_dri_meses_posparto = self._reg(ctk.CTkEntry(l, width=95, placeholder_text="Meses"))
        self.e_dri_meses_posparto.pack(side="left")
        self.e_dri_meses_posparto.bind("<KeyRelease>", lambda _e: self._atualizar_meta_energetica(), add="+")

        self.linha_dri_amamentacao = self._linha(self.frame_meta_dinamica)
        l = self.linha_dri_amamentacao
        ctk.CTkLabel(l, text="Padrão de amamentação:").pack(side="left", padx=(0, 6))
        self.cb_dri_amamentacao = self._reg(ctk.CTkComboBox(
            l, values=["—", "Exclusiva", "Parcial"], width=115, state="readonly",
            command=lambda _v: self._atualizar_meta_energetica()
        ))
        self.cb_dri_amamentacao.set("—")
        self.cb_dri_amamentacao.pack(side="left")

        self.lbl_dri_resultado = ctk.CTkLabel(
            self.frame_meta_dinamica, text="Selecione o método energético.",
            text_color=tema.SUAVE, wraplength=self._wraplength_fixo, justify="left", font=ctk.CTkFont(size=11)
        )
        self.lbl_dri_resultado.pack(anchor="w", padx=12, pady=(0, 4))
        self.lbl_dri_orientacao = ctk.CTkLabel(
            self.frame_meta_dinamica,
            text=("DRI 2023 (EER): disponível para adultos a partir de 19 anos; exige idade, sexo, peso corrigido, "
                  "altura e NAF (Nível de Atividade Física). Para mulheres, selecione gestante, lactante ou não se aplica. "
                  "Gestação e lactação exibem somente os campos complementares pertinentes."),
            text_color=tema.SUAVE, wraplength=self._wraplength_fixo, justify="left", font=ctk.CTkFont(size=10))
        self.lbl_dri_orientacao.pack(anchor="w", padx=12, pady=(0, 4))
        self.lbl_dri_orientacao._meta_linha_visivel = True
        self.linhas_dri = [self.linha_dri_pal, self.linha_dri_condicao, self.linha_dri_semanas,
                           self.linha_dri_imc_pre, self.linha_dri_meses_posparto, self.linha_dri_amamentacao]
        self.linhas_tmb = [self.linha_tmb_fator, self.linha_tmb_gordura]

        ctk.CTkLabel(q, text="2. Meta proteica", font=ctk.CTkFont(size=13, weight="bold"),
                     text_color=VERDE_ESC).pack(anchor="w", padx=12, pady=(8, 2))
        ctk.CTkLabel(q, text="Selecione o fator em g/kg/dia para calcular o total com o peso de referência corrigido. Se preferir, informe diretamente o total em gramas por dia.",
                     text_color=tema.SUAVE, wraplength=self._wraplength_fixo, justify="left",
                     font=ctk.CTkFont(size=11)).pack(anchor="w", padx=12, pady=(0, 5))
        l = self._linha(q)
        ctk.CTkLabel(l, text="Fator proteico (— = manual):").pack(side="left", padx=(0, 5))
        self.cb_meta_ptn_kg = self._reg(ctk.CTkComboBox(
            l, values=["—", "0,8", "1,0", "1,2", "1,4", "1,6", "1,8", "2,0", "2,2"],
            width=100, state="normal", command=lambda _v: self._recalcular()
        ))
        self.cb_meta_ptn_kg.set("—")
        self.cb_meta_ptn_kg.pack(side="left", padx=(0, 5))
        self.cb_meta_ptn_kg.bind(
            "<KeyRelease>", lambda _e: self._recalcular(), add="+"
        )
        ctk.CTkLabel(l, text="g/kg/dia").pack(side="left", padx=(0, 8))
        self.e_meta_ptn = self._entrada(l, "Total (g/dia)", 100)
        self.lbl_meta_ptn_resultado = ctk.CTkLabel(
            q, text="Escolha um fator g/kg/dia ou informe o total manualmente.",
            text_color=tema.SUAVE, wraplength=self._wraplength_fixo, justify="left", font=ctk.CTkFont(size=11))
        self.lbl_meta_ptn_resultado.pack(anchor="w", padx=12, pady=(0, 4))
        self.e_meta_fibras = self._entrada(l, "Meta de fibras (g/dia)", 100)

        self.linha_fator_hidrico = self._linha(q)
        ctk.CTkLabel(
            self.linha_fator_hidrico, text="Meta hídrica (mL/kg/dia):"
        ).pack(side="left", padx=(0, 6))
        self.cb_meta_hidrica_ml_kg = self._reg(ctk.CTkComboBox(
            self.linha_fator_hidrico,
            values=list(avaliacao.FAIXAS_META_HIDRICA),
            width=220, state="readonly",
            command=lambda _v: (
                self._atualizar_meta_hidrica(),
                self._agendar_salvamento_automatico(),
            ),
        ))
        self.cb_meta_hidrica_ml_kg.set("35 mL/kg/dia — adulto")

        self.lbl_meta_hidrica_resultado = ctk.CTkLabel(
            q, text="A meta será calculada automaticamente após informar idade e peso.",
            text_color=tema.VERDE_ESC, wraplength=self._wraplength_fixo, justify="left",
            font=ctk.CTkFont(size=12, weight="bold")
        )
        self.lbl_meta_hidrica_resultado.pack(anchor="w", padx=12, pady=(5, 3))

        self._linha_fator_hidrico_visivel = True
        self._meta_hidrica_ml = None
        self._resultado_meta_hidrica = {}

        self.lbl_meta_hidrica_aviso = ctk.CTkLabel(
            q, text="", text_color=tema.LARANJA_TEXTO, wraplength=self._wraplength_fixo, justify="left",
            font=ctk.CTkFont(size=11, weight="bold")
        )
        self.lbl_meta_hidrica_aviso.pack(anchor="w", padx=12, pady=(0, 5))
        ctk.CTkLabel(
            q,
            text=("Selecione a referência hídrica em mL/kg/dia para pacientes sem DRC. As opções seguem o protocolo "
                  "HU-UFGD/EBSERH (25, 30 e 35 mL/kg/dia) e incluem 40 mL/kg/dia para jovem ativo, "
                  "quando clinicamente aplicável. O cálculo utiliza o peso corrigido por edema, ascite e amputações. "
                  "Para menores de 18 anos, individualize pela referência pediátrica. "
                  "A meta total inclui água da dieta, diluições, lavagens e soluções/soros. "
                  "Em DRC, use a avaliação hídrica renal e a diurese, sem aplicar o seletor."),
            text_color=tema.SUAVE, wraplength=self._wraplength_fixo, justify="left", font=ctk.CTkFont(size=10)
        ).pack(anchor="w", padx=12, pady=(0, 5))
        ctk.CTkLabel(
            q, text="Referências: HUPAA/UFAL, POP.UMULTI.NUT.003 (2023); HU-UFGD/EBSERH, PRT.EMTN.001, v. 2 (2024), p. 6.",
            text_color=tema.SUAVE, wraplength=self._wraplength_fixo, justify="left", font=ctk.CTkFont(size=10)
        ).pack(anchor="w", padx=12, pady=(0, 5))

        self.frame_detalhes_via = ctk.CTkFrame(q, fg_color="transparent")
        self.frame_detalhes_via.pack(fill="x", padx=0, pady=(0, 4))

        self._etapa_montagem = 4
        self._etapa_container = self._etapas_containers[4]
        q = self._secao("Suplementação oral / dieta enteral")
        self.lbl_sup_tipo = ctk.CTkLabel(q, text="Suplementação oral: complemento da alimentação por via oral",
                                         text_color=tema.SUAVE, wraplength=self._wraplength_fixo, justify="left")
        self.lbl_sup_tipo.pack(anchor="w", padx=12, pady=(0, 4))
        self.lbl_alimentacao_oral = ctk.CTkLabel(
            q, text="Alimentação oral: o aporte será calculado a partir das fichas do cardápio diário para pacientes (sem sal).",
            text_color=tema.SUAVE, wraplength=self._wraplength_fixo, justify="left")
        self.lbl_alimentacao_oral.pack(anchor="w", padx=12, pady=(0, 5))
        l = self._linha(q)
        self.cb_mod = self._reg(ctk.CTkComboBox(l, values=["Todos os módulos"] + mdb.listar_modulos(self.ui.db), width=210,
                                                state="readonly", command=lambda v: self._filtrar_sup()))
        self.cb_mod.pack(side="left", padx=(0, 6))
        self.cb_mod.set("Todos os módulos")
        self.cb_sup = self._reg(ctk.CTkComboBox(
            l, values=[s["nome"] for s in self._catalogo], width=230, state="readonly"
        ))
        self.cb_sup.pack(side="left", padx=(0, 6))
        # Além da seta do próprio ComboBox, o campo inteiro abre a lista ao clique.
        # CTkComboBox 5.2.2 aceita bind(..., add="+") no Entry interno, preservando
        # os binds originais de foco/seleção e a compatibilidade dos outros métodos.
        self.cb_sup.bind("<Button-1>", self._abrir_lista_suplementos, add="+")
        self.cb_sup.set("")
        ctk.CTkLabel(q, text="Selecione o suplemento e clique em Adicionar. Na próxima janela, marque cada refeição e informe a dose e a água daquela administração.",
                     text_color=tema.SUAVE, wraplength=self._wraplength_fixo, justify="left").pack(anchor="w", padx=12, pady=(0, 4))
        self._reg(_btn(l, "Adicionar e definir doses", self._add_sup, 190, VERDE, VERDE_HOVER, 28)).pack(side="left")
        self.tree_sup = ttk.Treeview(
            q, columns=("mod", "nome", "qtd", "kcal", "meta_kcal", "ptn", "meta_ptn"),
            show="headings", style=ESTILO_TREE, height=4, selectmode="browse")
        for c, t, w, anchor in (
            ("mod", "Módulo", 105, "w"), ("nome", "Suplemento", 150, "w"),
            ("qtd", "Total/dia", 75, "center"), ("kcal", "kcal/dia", 72, "center"),
            ("meta_kcal", "% meta kcal", 78, "center"), ("ptn", "PTN g/dia", 78, "center"),
            ("meta_ptn", "% meta PTN", 82, "center"),
        ):
            self.tree_sup.heading(c, text=t)
            self.tree_sup.column(c, width=w, minwidth=62, anchor=anchor, stretch=True)
        self.tree_sup.pack(fill="x", expand=True, padx=8, pady=(2, 2))
        linha_acoes_sup = ctk.CTkFrame(q, fg_color="transparent")
        linha_acoes_sup.pack(anchor="w", padx=10, pady=(0, 4))
        self._reg(_btn(linha_acoes_sup, "Editar preparações", self._editar_preparacoes_sup,
                       150, CINZA_BTN, CINZA_HOVER, 26)).pack(side="left", padx=(0, 6))
        self._reg(_btn(linha_acoes_sup, "Substituir suplemento", self._substituir_sup,
                       165, CINZA_BTN, CINZA_HOVER, 26)).pack(side="left", padx=(0, 6))
        self._reg(_btn(linha_acoes_sup, "Remover selecionado", self._rem_sup,
                       160, VERMELHO, VERMELHO_HOVER, 26)).pack(side="left")
        self.lbl_oferta = ctk.CTkLabel(q, text="Aporte calculado: informe dose e metas.",
                                       text_color=tema.TEXTO, wraplength=self._wraplength_fixo, justify="left")
        self.lbl_oferta.pack(anchor="w", padx=12, pady=(0, 8))

        ctk.CTkLabel(
            q, text="Prescrição enteral, infusão e progressão",
            font=ctk.CTkFont(size=13, weight="bold"), text_color=VERDE_ESC,
        ).pack(anchor="w", padx=12, pady=(6, 2))
        self.frame_sup_enteral = ctk.CTkFrame(q, fg_color="transparent")
        self.frame_sup_enteral.pack(fill="x", padx=4, pady=(0, 6))

        self.btn_admin_enteral = self._reg(_btn(
            q, "Registrar administração enteral real", self._abrir_administracao_enteral,
            250, VERDE, VERDE_HOVER, 28
        ))
        self.btn_admin_enteral.pack(anchor="w", padx=10, pady=(0, 6))
        self.frame_admin_enteral = ctk.CTkFrame(q, fg_color="transparent")
        self.frame_admin_enteral.pack_forget()
        self._admin_enteral_visivel = False
        self._editor_admin_enteral = None

        self._etapa_montagem = 5
        self._etapa_container = self._etapas_containers[5]
        q = self._secao("Observações")
        for attr, rot in (("t_sim", "Preferências:"), ("t_nao", "Aversões:"),
                          ("t_alergias", "Alergias e intolerâncias:")):
            l = self._linha(q)
            ctk.CTkLabel(l, text=rot, width=190, anchor="w").pack(side="left")
            t = self._reg(AutoGrowTextbox(
                l, width=max(220, self._largura_conteudo_fixa - 280),
                height=54 if attr == "t_alergias" else 44, wrap="word",
            ))
            t.pack(side="left")
            setattr(self, attr, t)

        q = self._secao("Função intestinal")
        l = self._linha(q)
        ctk.CTkLabel(
            l, text="Evacuação nas últimas 24 horas:",
            font=ctk.CTkFont(size=12, weight="bold"), width=220, anchor="w"
        ).pack(side="left", padx=(0, 6))
        self.seg_fi = self._seg(l, "Estado da função intestinal:", ["Presente", "Ausente"], cmd=self._fi_mudou)
        self.linha_fi_freq = self._linha(q)
        ctk.CTkLabel(self.linha_fi_freq, text="Frequência de evacuações:", width=220, anchor="w").pack(side="left")
        self.e_fi_freq = self._reg(ctk.CTkEntry(self.linha_fi_freq, width=70))
        self.e_fi_freq.pack(side="left", padx=(0, 6))
        ctk.CTkLabel(self.linha_fi_freq, text="vezes por dia").pack(side="left")
        self.linha_fi_freq._nutrilab_visivel = False
        self.linha_fi_freq.pack_forget()
        self.linha_fi_dias = self._linha(q)
        ctk.CTkLabel(self.linha_fi_dias, text="Dias consecutivos sem evacuar:", width=220, anchor="w").pack(side="left")
        self.e_fi_dias = self._reg(ctk.CTkEntry(self.linha_fi_dias, width=70))
        self.e_fi_dias.pack(side="left", padx=(0, 6))
        ctk.CTkLabel(self.linha_fi_dias, text="dias").pack(side="left")
        self.linha_fi_dias._nutrilab_visivel = False
        self.linha_fi_dias.pack_forget()

        # Triagem NRS-2002 integra a terceira etapa, após a antropometria.
        self._etapa_montagem = 2
        self._etapa_container = self._etapas_containers[2]
        q = self._secao("Triagem nutricional — NRS-2002")
        self.nrs_respostas = {}
        for codigo, pergunta in nrs.PERGUNTAS:
            l = self._linha(q)
            ctk.CTkLabel(l, text=pergunta, width=340, anchor="w").pack(side="left")
            cb = self._reg(ctk.CTkComboBox(l, values=["—", "Não", "Sim"], width=150, state="readonly",
                                           command=lambda _v: self._recalcular_nrs()))
            cb.set("—")
            cb.pack(side="left")
            self.nrs_respostas[codigo] = cb
        l = self._linha(q)
        ctk.CTkLabel(l, text="Estado nutricional").pack(side="left", padx=(0, 6))
        self.cb_nrs_estado = self._reg(ctk.CTkComboBox(
            l, values=["—"] + [nrs.ESTADO[i] for i in range(4)], width=180, state="readonly",
            command=lambda _v: self._recalcular_nrs()))
        self.cb_nrs_estado.set("—")
        self.cb_nrs_estado.pack(side="left", padx=(0, 14))
        ctk.CTkLabel(l, text="Gravidade da doença").pack(side="left", padx=(0, 6))
        self.cb_nrs_gravidade = self._reg(ctk.CTkComboBox(
            l, values=["—"] + [nrs.GRAVIDADE[i] for i in range(4)], width=180, state="readonly",
            command=lambda _v: self._recalcular_nrs()))
        self.cb_nrs_gravidade.set("—")
        self.cb_nrs_gravidade.pack(side="left")
        self.lbl_nrs_estado_dica = ctk.CTkLabel(
            q, text=nrs.ESTADO_DICA, text_color=tema.SUAVE, anchor="w",
            justify="left", wraplength=self._wraplength_fixo, font=ctk.CTkFont(size=11)
        )
        self.lbl_nrs_estado_dica.pack(anchor="w", padx=12, pady=(0, 8))
        self.lbl_nrs_classificacao = ctk.CTkLabel(
            q, text="Classificação NRS-2002: não preenchida", font=ctk.CTkFont(size=13, weight="bold"),
            text_color=VERDE_ESC, anchor="w")
        self.lbl_nrs_classificacao.pack(anchor="w", padx=12, pady=(2, 4))
        l = self._linha(q)
        self.e_reav = self._entrada(l, "Próxima reavaliação (DD/MM/AAAA)", 110)
        self.lbl_reav_info = ctk.CTkLabel(
            q, text="A data será sugerida após a conclusão da triagem NRS-2002.",
            text_color=tema.SUAVE, wraplength=self._wraplength_fixo, justify="left",
            font=ctk.CTkFont(size=11)
        )
        self.lbl_reav_info.pack(anchor="w", padx=12, pady=(0, 8))

        # As escalas retornam à etapa final de acompanhamento.
        self._etapa_montagem = 5
        self._etapa_container = self._etapas_containers[5]
        # Escalas ilustradas para avaliação durante a visita; respostas ficam no registro do dia.
        q = self._secao("Escalas de apoio à visita")
        l = self._linha(q)
        self._adicionar_previa_escala(q, "bristol")
        ctk.CTkLabel(l, text="Escala de Bristol").pack(side="left", padx=(0, 6))
        self.cb_bristol = self._reg(ctk.CTkComboBox(
            l, values=["—"] + [f"{i} — {rot}" for i, rot in enumerate((
                "Muito dura", "Dura e encostada", "Como salsicha", "Suave e macia (ideal)",
                "Pequenas bolas com bordas", "Paposa", "Totalmente líquida"), 1)],
            width=260, state="readonly"))
        self.cb_bristol.set("—")
        self.cb_bristol.pack(side="left", padx=(0, 8))
        l = self._linha(q)
        self._adicionar_previa_escala(q, "urina")
        ctk.CTkLabel(l, text="Coloração da urina").pack(side="left", padx=(0, 6))
        self.cb_urina = self._reg(ctk.CTkComboBox(
            l, values=["—"] + [f"{i} — {rot}" for i, rot in enumerate((
                "Muito clara", "Clara", "Amarelo claro", "Amarelo", "Amarelo escuro",
                "Âmbar", "Âmbar escuro", "Marrom"), 1)],
            width=260, state="readonly"))
        self.cb_urina.set("—")
        self.cb_urina.pack(side="left", padx=(0, 8))
        l = self._linha(q)
        self._adicionar_previa_escala(q, "aceitacao")
        ctk.CTkLabel(l, text="Preferências e aversões alimentares").pack(side="left", padx=(0, 6))
        self.cb_aceitacao = self._reg(ctk.CTkComboBox(
            l, values=["—", "0%", "25%", "50%", "75%", "100%"], width=130, state="readonly"))
        self.cb_aceitacao.set("—")
        self.cb_aceitacao.pack(side="left", padx=(0, 8))
        ctk.CTkLabel(q, text="As imagens permanecem visíveis durante o preenchimento para facilitar a escolha da resposta.",
                     text_color=tema.SUAVE, font=ctk.CTkFont(size=11)).pack(anchor="w", padx=12, pady=(0, 8))

        # Etapa 7: campos editáveis de observações, conduta e equipe responsável.
        # A prévia textual da evolução não é exibida aqui; fica concentrada na etapa 8.
        self._etapa_montagem = 6
        self._etapa_container = self._etapas_containers[6]
        q = self._secao("Observações da Nutrição")
        ctk.CTkLabel(
            q,
            text=(
                "Registre as observações clínicas, a conduta nutricional e a equipe responsável. "
                "A evolução completa para revisão e cópia aparece uma única vez, na etapa 8."
            ),
            text_color=tema.SUAVE, wraplength=self._wraplength_fixo, justify="left",
        ).pack(anchor="w", padx=12, pady=(2, 8))
        self.lbl_editor_evolucao_status = ctk.CTkLabel(
            q, text="O formulário de observações e conduta será carregado ao entrar nesta etapa.",
            text_color=tema.SUAVE, wraplength=self._wraplength_fixo, justify="left",
        )
        self.lbl_editor_evolucao_status.pack(anchor="w", padx=12, pady=(0, 6))
        self.frame_editor_evolucao = ctk.CTkFrame(q, fg_color="transparent")
        self.frame_editor_evolucao.pack(fill="both", expand=True, padx=4, pady=(0, 8))

        # Etapa 8: evolução nutricional única, completa, para revisão e cópia para o prontuário/SUS.
        self._etapa_montagem = 7
        self._etapa_container = self._etapas_containers[7]
        q = self._secao("Evolução Nutricional — revisar e copiar")
        self.lbl_evolucao_status = ctk.CTkLabel(
            q, text="O resumo será atualizado conforme os campos do leito.",
            text_color=tema.SUAVE, wraplength=self._wraplength_fixo, justify="left",
            font=ctk.CTkFont(size=11)
        )
        self.lbl_evolucao_status.pack(anchor="w", padx=12, pady=(2, 4))
        self.txt_evolucao_auto = self._reg(AutoGrowTextbox(
            q, height=190, wrap="word", font=ctk.CTkFont(size=11),
            fg_color=tema.BRANCO, text_color=tema.TEXTO,
            border_width=1, border_color=tema.BORDA
        ))
        self.txt_evolucao_auto.pack(fill="x", expand=False, padx=10, pady=(2, 5))
        # A roda sobre o texto deve rolar o próprio conteúdo, não apenas o
        # Canvas externo do formulário. Isso permite subir e descer na evolução.
        try:
            self.txt_evolucao_auto._textbox.bind(
                "<MouseWheel>", self._rolar_texto_evolucao, add="+"
            )
            self.txt_evolucao_auto._textbox.bind(
                "<Button-4>", self._rolar_texto_evolucao, add="+"
            )
            self.txt_evolucao_auto._textbox.bind(
                "<Button-5>", self._rolar_texto_evolucao, add="+"
            )
        except (AttributeError, tk.TclError):
            pass
        acoes_evolucao = self._linha(q)
        self._reg(_btn(
            acoes_evolucao, "Atualizar resumo", self._atualizar_evolucao_automatica,
            145, CINZA_BTN, CINZA_HOVER, 28
        )).pack(side="left", padx=(0, 6))
        self._reg(_btn(
            acoes_evolucao, "Copiar evolução", self._copiar_evolucao_automatica,
            145, VERDE_ESC, tema.VERDE_HOVER, 28
        )).pack(side="left")
        ctk.CTkLabel(
            q, text="O texto é uma síntese dos dados registrados, não uma assinatura ou validação clínica. "
                   "Revise antes de inserir no sistema utilizado pelo hospital.",
            text_color=tema.SUAVE, wraplength=self._wraplength_fixo, justify="left",
            font=ctk.CTkFont(size=10)
        ).pack(anchor="w", padx=12, pady=(0, 6))

        rodape_etapas = ctk.CTkFrame(self, fg_color="transparent")
        rodape_etapas.pack(fill="x", side="bottom", padx=10, pady=(2, 6))
        legenda = ctk.CTkFrame(rodape_etapas, fg_color=tema.FUNDO, corner_radius=7)
        legenda.pack(fill="x", pady=(0, 5))
        ctk.CTkLabel(
            legenda, text="O que fazer nesta etapa",
            font=ctk.CTkFont(size=10, weight="bold"), text_color=VERDE_ESC
        ).pack(anchor="w", padx=9, pady=(4, 0))
        self.lbl_orientacao_etapa = ctk.CTkLabel(
            legenda, text="", justify="left", anchor="w", wraplength=self._wraplength_fixo,
            font=ctk.CTkFont(size=10)
        )
        self.lbl_orientacao_etapa.pack(fill="x", padx=9, pady=(1, 5))
        navegacao = ctk.CTkFrame(rodape_etapas, fg_color="transparent")
        navegacao.pack(fill="x", pady=(0, 5))
        self.btn_etapa_anterior = _btn(
            navegacao, "Etapa anterior", self._etapa_anterior, 125, CINZA_BTN, CINZA_HOVER
        )
        self.btn_etapa_anterior.pack(side="left")
        self.btn_etapa_proxima = _btn(
            navegacao, "Próxima etapa", self._proxima_etapa, 125
        )
        self.btn_etapa_proxima.pack(side="right")
        rodape = ctk.CTkFrame(rodape_etapas, fg_color="transparent")
        rodape.pack(fill="x")
        self.b_alta = _btn(rodape, "Dar alta", self._dar_alta, 120, VERMELHO, VERMELHO_HOVER)
        self.b_alta.pack(side="left", padx=(0, 8))
        self.b_salvar = _btn(rodape, "Salvar", self._salvar, 130)
        self.b_salvar.pack(side="right")
        _btn(rodape,"Fechar" if self.somente_leitura else "Cancelar",
             self.destroy if self.somente_leitura else self._fechar_com_salvamento,
             110,CINZA_BTN,CINZA_HOVER).pack(side="right",padx=8)
        if self.somente_leitura:
            self.b_salvar.pack_forget()
            self.b_alta.pack_forget()

        # A distribuição horizontal/vertical é definida uma única vez.
        # Não existem callbacks de largura que reorganizem os controles durante o uso.
        self._aplicar_layout_fixo_linhas()
        self._mostrar_etapa(0)
        self._atualizar_visibilidade_meta_energetica()
        self._atualizar_campos_dri_reprodutivos()
        self._atualizar_visibilidade_oms()
        self._configurar_rolagem_formulario()

    # ------------------------------------------------------------- preencher/coletar
    def _preencher(self):
        r = self.reg
        _set_entry(self.e_nome, r.get("nome_paciente"))
        if r.get("acompanhante") is not None and r:
            self.seg_acomp.set("Sim" if r["acompanhante"] else "Não")
        _set_entry(self.e_idade, r.get("idade_anos"))
        _set_entry(self.e_meses, r.get("idade_meses"))
        if r.get("sexo"):
            self.seg_sexo.set({"H": "Homem", "M": "Mulher"}[r["sexo"]])
            self._sexo_mudou(self.seg_sexo.get())
        else:
            self.cb_dri_condicao.configure(state="readonly")
        if r.get("sexo") in ("H", "M"):
            self.cb_dri_condicao.set("Não se aplica")
        else:
            self.cb_dri_condicao.set("Selecione")
        if r.get("cor"):
            self.seg_cor.set({"B": "Branco", "N": "Negro"}[r["cor"]])
        for chave, campo in (("aj_cm", self.e_aj), ("pp_cm", self.e_pp), ("pb_cm", self.e_pb),
                             ("altura_cm", self.e_altura), ("peso_kg", self.e_peso)):
            _set_entry(campo, _fmt(r.get(chave)).replace(",0", "") if r.get(chave) is not None else "")
        if r.get("altura_origem"):
            self.seg_alt.set({"E": "Estimada", "A": "Aferida", "I": "Referida", "F": "Referida", "R": "Real (legado)"}.get(r["altura_origem"], ""))
            if r["altura_origem"] == "E" and not self._altura_metodo:
                self._altura_metodo = "Estimativa anterior (método não registrado)"
        if r.get("peso_origem"):
            self.seg_peso.set({"E": "Estimado", "A": "Aferido", "I": "Referido", "F": "Referido", "R": "Real (legado)"}.get(r["peso_origem"], ""))
            if r["peso_origem"] == "E" and not self._peso_metodo:
                self._peso_metodo = "Estimativa anterior (método não registrado)"
        hora_peso = str(r.get("peso_medido_em") or "").replace("T", " ")
        if len(hora_peso) >= 16 and ":" in hora_peso:
            _set_entry(self.e_hora_peso, hora_peso[11:16])
        _set_entry(self.e_reav, mdb.iso_para_br(r.get("data_reavaliacao")))
        self._data_reav_auto = None
        if r.get("via"):
            self.seg_via.set(r["via"])
        dva_salva = r.get("dva")
        self.seg_dva.set("Sim" if dva_salva == 1 else "Não")
        _set_entry(self.e_meta_kcal, _fmt(r.get("meta_kcal")).replace(",0", "") if r.get("meta_kcal") is not None else "")
        metodo_salvo = {
            "manual": "Manual", "bolso": "Fórmula de bolso",
            "harris1919": "Harris-Benedict (1919)", "mifflin1990": "Mifflin-St Jeor (1990)",
            "cunningham1980": "Cunningham (1980)", "dri2023": "DRI 2023 (EER)",
        }.get(r.get("meta_kcal_metodo") or "")
        if metodo_salvo:
            self.cb_meta_kcal_metodo.set(metodo_salvo)
        elif r.get("meta_kcal") is not None:
            # Registros legados sem método mantêm a meta manual até revisão do nutricionista.
            self.cb_meta_kcal_metodo.set("Manual")
        _set_entry(self.e_fator_tmb, r.get("meta_kcal_fator"))
        _set_entry(self.e_gordura_tmb, r.get("meta_kcal_percentual_gordura"))
        pal_salvo = {
            "inativo": "Inativo", "pouco_ativo": "Pouco ativo",
            "ativo": "Ativo", "muito_ativo": "Muito ativo",
        }.get(r.get("dri_pal") or "")
        if pal_salvo:
            self.cb_dri_pal.set(pal_salvo)
        cond_salva = {
            "nao_se_aplica": "Não se aplica", "gestante": "Gestante", "lactante": "Lactante",
        }.get(r.get("dri_condicao_reprodutiva") or "")
        if cond_salva:
            self.cb_dri_condicao.set(cond_salva)
        if r.get("dri_semanas_gestacao") is not None:
            _set_entry(self.e_dri_semanas, r.get("dri_semanas_gestacao"))
        imc_pre_salvo = {
            "baixo_peso": "Baixo peso", "eutrofia": "Eutrofia",
            "sobrepeso": "Sobrepeso", "obesidade": "Obesidade",
        }.get(r.get("dri_imc_pre_gestacional") or "")
        if imc_pre_salvo:
            self.cb_dri_imc_pre.set(imc_pre_salvo)
        if r.get("dri_meses_posparto") is not None:
            _set_entry(self.e_dri_meses_posparto, r.get("dri_meses_posparto"))
        amamentacao_salva = {"exclusiva": "Exclusiva", "parcial": "Parcial"}.get(
            r.get("dri_tipo_amamentacao") or ""
        )
        if amamentacao_salva:
            self.cb_dri_amamentacao.set(amamentacao_salva)
        _set_entry(self.e_meta_ptn, _fmt(r.get("meta_proteina_g")).replace(",0", "") if r.get("meta_proteina_g") is not None else "")
        _set_entry(self.e_meta_fibras, _fmt(r.get("meta_fibras_g")).replace(",0", "") if r.get("meta_fibras_g") is not None else "")
        self._via_mudou(r.get("via") or "Oral", preservar=True)
        try:
            selecionadas_json = r.get("caracteristicas_json") or "[]"
            selecionadas_custom = set(
                str(c).strip().lower() for c in (
                    json.loads(selecionadas_json) if isinstance(selecionadas_json, str)
                    else selecionadas_json
                ) if str(c).strip()
            )
        except (TypeError, ValueError):
            selecionadas_custom = set()
        for item_carac in self._caracteristicas_catalogo:
            campo_legado = item_carac.get("campo_legado")
            marcada = bool(r.get(campo_legado)) if campo_legado else item_carac["codigo"] in selecionadas_custom
            self.var_carac[item_carac["codigo"]].set(1 if marcada else 0)
        self.cb_tipo_dm.set({"tipo1":"Tipo 1","tipo2":"Tipo 2","gestacional":"Gestacional"}.get(str(r.get("tipo_dm") or "").casefold(),"Tipo 2"))
        self.cb_modalidade_drc.set({
            "conservador": "Tratamento conservador", "hemodialise": "Hemodiálise",
            "peritoneal": "Diálise peritoneal",
        }.get(str(r.get("modalidade_drc") or "").casefold(), "Não informado"))
        self._atualizar_campos_condicoes_especificas()
        ativas = mdb.codigos_condicoes(r.get("condicoes"))
        for codigo, var in self.var_cond.items():
            var.set(1 if codigo in ativas else 0)
        if r.get("consistencia"):
            self.seg_cons.set(r["consistencia"])
        self._atualizar_recomendacoes_caracteristicas()
        # Revalida após carregar campos legados; mantém a evolução histórica intacta.
        self._atualizar_campos_dieta_oral()
        self.t_sim.insert("1.0", r.get("obs_sim") or "")
        self.t_nao.insert("1.0", r.get("obs_nao") or "")
        self.t_alergias.insert("1.0", r.get("alergias_intolerancias") or "")
        if r.get("fi_estado"):
            self.seg_fi.set({"P": "Presente", "A": "Ausente"}[r["fi_estado"]])
        _set_entry(self.e_fi_freq, _fmt(r.get("fi_freq")).replace(",0", "") if r.get("fi_freq") is not None else "")
        _set_entry(self.e_fi_dias, r.get("fi_dias_ausente"))
        self._atualizar_visibilidade_funcao_intestinal()
        self._atualizar_sup()
        self._atualizar_visibilidade_oms()
        salvo_av = {}
        try:
            salvo_escalas = json.loads(r.get("escalas_visita_json") or "{}")
            self.cb_bristol.set(salvo_escalas.get("bristol") or "—")
            self.cb_urina.set(salvo_escalas.get("urina") or "—")
            self.cb_aceitacao.set(salvo_escalas.get("aceitacao") or "—")
            salvo_nrs = json.loads(r.get("nrs2002_json") or "{}")
            for codigo, valor in (salvo_nrs.get("respostas") or {}).items():
                if codigo in self.nrs_respostas:
                    self.nrs_respostas[codigo].set("—" if valor is None else "Sim" if valor else "Não")
            if salvo_nrs.get("estado") is not None:
                self.cb_nrs_estado.set(nrs.ESTADO[int(salvo_nrs["estado"])])
            if salvo_nrs.get("gravidade") is not None:
                self.cb_nrs_gravidade.set(nrs.GRAVIDADE[int(salvo_nrs["gravidade"])])
            salvo_av = json.loads(r.get("avaliacao_json") or "{}")
            dados_av = salvo_av.get("dados") or {}
            dados_hidrica = salvo_av.get("meta_hidrica") or {}
            fator_hidrico_salvo = nc.parse_num(dados_hidrica.get("fator_ml_kg"))
            if fator_hidrico_salvo is not None:
                metodo_hidrico_salvo = next((
                    metodo for metodo, fator in avaliacao.FAIXAS_META_HIDRICA.items()
                    if abs(fator - fator_hidrico_salvo) < 0.001
                ), None)
                if metodo_hidrico_salvo:
                    self.cb_meta_hidrica_ml_kg.set(metodo_hidrico_salvo)
            elif dados_hidrica.get("metodo") in avaliacao.FAIXAS_META_HIDRICA:
                self.cb_meta_hidrica_ml_kg.set(dados_hidrica["metodo"])
            else:
                idade_meses_hidrica, _dias_hidrica, _decimais_hidrica, _erro_hidrica = self._idade_para_oms()
                idade_anos_hidrica = (
                    idade_meses_hidrica / 12.0 if idade_meses_hidrica is not None else None
                )
                metodo_hidrico_default = avaliacao.metodo_hidrico_automatico_por_idade(
                    idade_anos_hidrica
                )
                if metodo_hidrico_default in avaliacao.FAIXAS_META_HIDRICA:
                    self.cb_meta_hidrica_ml_kg.set(metodo_hidrico_default)
            _set_entry(self.e_diurese_24h, dados_hidrica.get("diurese_24h_ml"))
            if dados_av.get("edema") in avaliacao.EDEMA:
                self.cb_av_edema.set(dados_av["edema"])
            if dados_av.get("ascite") in avaliacao.ASCITE:
                self.cb_av_ascite.set(dados_av["ascite"])
            for nivel, cb in self.av_amputacoes.items():
                cb.set(str((dados_av.get("amputacoes") or {}).get(nivel, 0)))
        except (TypeError, ValueError, KeyError):
            pass

        self.var_antropometria_nao_realizada.set(
            int(bool(r.get("antropometria_nao_realizada")))
        )
        self.t_motivo_antropometria.configure(state="normal")
        self.t_motivo_antropometria.insert(
            "1.0", r.get("motivo_antropometria_nao_realizada") or ""
        )
        self.t_motivo_antropometria.configure(
            state="normal" if self.var_antropometria_nao_realizada.get() else "disabled"
        )

        # Primeiro recupera os ajustes de peso. Só depois identifica os fatores
        # originalmente usados nas metas, tomando como base o peso sem correção.
        self._recalcular_avaliacao()
        fatores_salvos = salvo_av.get("fatores_metas") or {}
        fator_kcal_salvo = fatores_salvos.get("kcal")
        fator_ptn_salvo = fatores_salvos.get("proteina_g_kg")
        if fator_kcal_salvo not in (None, "", "—"):
            self.cb_meta_kcal_kg.set(str(fator_kcal_salvo))
            if not r.get("meta_kcal_metodo"):
                self.cb_meta_kcal_metodo.set("Fórmula de bolso")
        elif not r.get("meta_kcal_metodo"):
            # Compatibilidade com registros antigos sem o campo do método:
            # só classifica como fórmula de bolso quando a proporção é inequívoca.
            peso_original = nc.parse_num(self.e_peso.get())
            if peso_original is None:
                peso_original = nc.parse_num((salvo_av.get("resultado") or {}).get("peso"))
            meta_kcal_salva = nc.parse_num(r.get("meta_kcal"))
            if peso_original and meta_kcal_salva:
                fator = meta_kcal_salva / peso_original
                opcao = min((25, 30, 35), key=lambda x: abs(x - fator))
                if abs(opcao - fator) <= 0.6:
                    self.cb_meta_kcal_kg.set(str(opcao))
                    self.cb_meta_kcal_metodo.set("Fórmula de bolso")

        if fator_ptn_salvo not in (None, "", "—"):
            fator_num = nc.parse_num(fator_ptn_salvo)
            if fator_num is not None:
                self.cb_meta_ptn_kg.set(nc.fmt_num(fator_num, 1))
        else:
            peso_original = nc.parse_num(self.e_peso.get())
            if peso_original is None:
                peso_original = nc.parse_num((salvo_av.get("resultado") or {}).get("peso"))
            meta_ptn_salva = nc.parse_num(r.get("meta_proteina_g"))
            fatores_ptn = (0.8, 1.0, 1.2, 1.4, 1.6, 1.8, 2.0, 2.2)
            if peso_original and meta_ptn_salva:
                fator = meta_ptn_salva / peso_original
                opcao = min(fatores_ptn, key=lambda x: abs(x - fator))
                if abs(opcao - fator) <= 0.08:
                    self.cb_meta_ptn_kg.set(nc.fmt_num(opcao, 1))
        self._atualizar_meta_energetica()

    def _abrir_administracao_enteral(self):
        if not self._id_paciente:
            messagebox.showwarning(
                "Administração enteral",
                "Vincule o leito a um paciente antes de registrar a administração real.",
                parent=self,
            )
            return
        if self._admin_enteral_visivel:
            self.frame_admin_enteral.pack_forget()
            self._admin_enteral_visivel = False
            self.btn_admin_enteral.configure(text="Registrar administração enteral real")
            return
        # Persiste o registro antes de associar a administração ao identificador do leito.
        if not self._salvar(manter_aberto=True):
            return
        registro_id = (self.reg or {}).get("id_registro")
        if not registro_id:
            messagebox.showwarning(
                "Administração enteral",
                "Salve o registro do leito antes de vincular a administração enteral.",
                parent=self,
            )
            return
        self.frame_admin_enteral.pack(fill="x", padx=10, pady=(2, 8))
        self._admin_enteral_visivel = True
        self.btn_admin_enteral.configure(text="Ocultar administração enteral real")
        if self._editor_admin_enteral is None:
            self._editor_admin_enteral = DialogAdministracaoEnteral(
                self.frame_admin_enteral, self.ui.db, self._id_paciente,
                registro_id, ao_salvar=self._administracao_enteral_salva,
            )

    def _administracao_enteral_salva(self):
        self._atualizar_evolucao_automatica()
        try:
            self.ui._recarregar()
        except (AttributeError, tk.TclError):
            pass

    def _caminho_imagem_escala(self, tipo):
        arquivos = {
            "bristol": ("bristol", ("escala_bristol.webp", "escala_bristol.jpeg")),
            "urina": ("urina", ("escala_urina_armstrong.webp", "escala_urina_armstrong.png")),
            "aceitacao": ("aceitacao", ("escala_aceitacao_alimentar.webp", "escala_aceitacao_alimentar.jpeg")),
        }
        if tipo not in arquivos:
            return None
        chave, padroes = arquivos[tipo]
        personalizada = midias_usuario.resolver_imagem("escalas", chave)
        return personalizada or next(
            (os.path.join(self.ui.base_dir, "assets", "images", "escalas_visita", nome)
             for nome in padroes
             if os.path.isfile(os.path.join(self.ui.base_dir, "assets", "images", "escalas_visita", nome))),
            None
        )

    def _adicionar_previa_escala(self, quadro, tipo):
        """Reserva o espaço e carrega a miniatura depois que o painel já abriu."""
        placeholder = ctk.CTkLabel(
            quadro, text="Carregando prévia da escala…", text_color=tema.SUAVE,
            anchor="center", justify="center", height=28,
        )
        placeholder.pack(fill="x", padx=10, pady=(3, 6))
        # Distribui a leitura e a decodificação das três imagens em ciclos separados.
        ordem = {"bristol": 120, "urina": 320, "aceitacao": 520}.get(tipo, 120)
        self.after(ordem, self._carregar_previa_escala, quadro, tipo, placeholder)

    def _carregar_previa_escala(self, quadro, tipo, placeholder):
        """Carrega e redimensiona a miniatura conforme a largura interna da sidebar."""
        try:
            if not quadro.winfo_exists() or not placeholder.winfo_exists():
                return
            caminho = self._caminho_imagem_escala(tipo)
            if not caminho or not os.path.isfile(caminho):
                placeholder.configure(
                    text="Imagem não encontrada; confira Configurações > Imagens das escalas."
                )
                return
            from PIL import Image
            imagem_original = image_cache.carregar_imagem_rgb(caminho)
            if imagem_original is None:
                placeholder.configure(text="Não foi possível carregar a imagem desta escala.")
                return
            # A prévia usa a mesma largura fixa calculada para os quadros da ficha.
            # A imagem é redimensionada uma vez, sem bind de Configure nem nova
            # decodificação ao redimensionar a janela.
            largura_disponivel = max(220, self._largura_conteudo_fixa - 48)
            altura_disponivel = 210
            largura = min(largura_disponivel, imagem_original.width)
            altura = min(
                altura_disponivel,
                max(1, int(round(
                    largura * imagem_original.height / max(1, imagem_original.width)
                ))),
            )
            # thumbnail limita largura e altura sem deformar nem recortar
            # palavras ou elementos da imagem: a proporção original é preservada.
            miniatura = imagem_original.copy()
            miniatura.thumbnail((largura, altura), Image.Resampling.LANCZOS)
            foto = ctk.CTkImage(
                light_image=miniatura,
                dark_image=miniatura,
                size=miniatura.size,
            )
            placeholder.configure(
                text="", image=foto,
                height=miniatura.height + 12, width=miniatura.width + 12,
            )
            placeholder._foto_escala = foto
        except (OSError, ValueError, tk.TclError, RuntimeError, AttributeError) as erro:
            try:
                placeholder.configure(text="Prévia indisponível: %s" % erro, image=None)
            except tk.TclError:
                pass

    def _mostrar_escala(self, tipo):
        """Abre a escala em uma subguia e ajusta a imagem ao espaço disponível da sidebar."""
        if not self.somente_leitura:self._cancelar_salvamento_automatico()
        titulos = {
            "bristol": "Escala de Bristol",
            "urina": "Escala de coloração da urina",
            "aceitacao": "Escala de aceitação alimentar",
        }
        if tipo not in titulos:
            return
        titulo = titulos[tipo]
        caminho = self._caminho_imagem_escala(tipo)
        if not caminho or not os.path.isfile(caminho):
            messagebox.showerror(
                "Escala indisponível",
                "Adicione uma imagem em Configurações > Imagens das escalas e orientações.",
                parent=self,
            )
            return
        try:
            from PIL import Image
            imagem_original = image_cache.carregar_imagem_rgb(caminho)

            if self._painel_externo and callable(getattr(self.app, "abrir_painel_modal", None)):
                self.app.abrir_painel_modal(titulo, lambda: None, largura=760)
                janela = _Janela(
                    self, titulo, "1000x760", largura=760, painel_ja_aberto=True
                )
            else:
                janela = _Janela(self, titulo, "1000x760", largura=760)

            lbl = ctk.CTkLabel(janela, text="", anchor="center")
            lbl.pack(fill="both", expand=True, padx=16, pady=(16, 8))
            _btn(janela, "Fechar", janela.destroy, 100).pack(pady=(0, 14))
            ultimo_tamanho = {"valor": None}

            def ajustar_imagem(_evento=None):
                try:
                    if not janela.winfo_exists() or not lbl.winfo_exists():
                        return
                    largura = int(janela.winfo_width()) - 32
                    altura = int(janela.winfo_height()) - 96
                    if largura <= 1 or altura <= 1:
                        return
                    tamanho = (largura, altura)
                    if tamanho == ultimo_tamanho["valor"]:
                        return
                    imagem = imagem_original.copy()
                    imagem.thumbnail(tamanho, Image.Resampling.LANCZOS)
                    foto = ctk.CTkImage(
                        light_image=imagem,
                        dark_image=imagem,
                        size=imagem.size,
                    )
                    lbl.configure(image=foto, text="")
                    lbl.image = foto
                    janela._foto_escala = foto
                    ultimo_tamanho["valor"] = tamanho
                except (AttributeError, OSError, tk.TclError, RuntimeError, ValueError):
                    return

            janela.bind("<Configure>", ajustar_imagem, add="+")
            janela.after_idle(ajustar_imagem)
        except Exception as erro:
            messagebox.showerror("Erro ao abrir escala", str(erro), parent=self)

    def _atualizar_visibilidade_funcao_intestinal(self):
        """Exibe somente o campo correspondente ao estado intestinal selecionado."""
        estado = self.seg_fi.get()
        if estado == "Presente":
            _set_entry(self.e_fi_dias, "")
        elif estado == "Ausente":
            _set_entry(self.e_fi_freq, "")
        else:
            _set_entry(self.e_fi_freq, "")
            _set_entry(self.e_fi_dias, "")
        for linha, visivel in (
            (self.linha_fi_freq, estado == "Presente"),
            (self.linha_fi_dias, estado == "Ausente"),
        ):
            linha._nutrilab_visivel = bool(visivel)
            if visivel:
                linha.pack(fill="x", padx=10, pady=4)
            else:
                linha.pack_forget()

    def _fi_mudou(self, valor):
        if valor == "Presente" and not self.e_fi_freq.get().strip():
            _set_entry(self.e_fi_freq, "1")
        self._atualizar_visibilidade_funcao_intestinal()

    def _coletar(self, validar=True, processar_recalculo=True):
        if processar_recalculo:
            self._processar_recalculo_pendente()
        if validar and self.var_carac.get("dm") and self.var_carac["dm"].get() and self.cb_tipo_dm.get() not in ("Tipo 1","Tipo 2","Gestacional"):
            raise ValueError("Selecione o tipo de diabetes mellitus.")
        if validar and self.cb_meta_kcal_metodo.get() != "Manual":
            total_energetico = self._atualizar_meta_energetica()
            if (
                (total_energetico is None or nc.parse_num(self.e_meta_kcal.get()) is None)
                and self._metodo_energetico_escolhido_usuario
            ):
                # Só bloquear o salvamento quando o profissional escolheu
                # explicitamente um cálculo e deixou os parâmetros obrigatórios
                # incompletos. O resumo lateral pode exibir metas pendentes sem
                # bloquear a navegação entre etapas.
                raise ValueError(
                    self.lbl_dri_resultado.cget("text")
                    or "Não foi possível calcular a meta energética pelo método selecionado."
                )
        g = lambda e: e.get().strip()
        n = lambda e: nc.parse_num(g(e))
        idade, meses = n(self.e_idade), n(self.e_meses)
        if self._data_nascimento:
            idade_meses_oms, _, _, erro_idade = self._idade_para_oms()
            if idade_meses_oms is None:
                if validar:
                    raise ValueError(erro_idade or "Não foi possível calcular a idade pela data de nascimento.")
            else:
                idade, meses = divmod(idade_meses_oms, 12)
        elif idade is None and meses is not None and meses > 0:
            idade, meses = divmod(int(meses), 12)
        reav = None
        if g(self.e_reav):
            try:
                reav = mdb.data_br_para_iso(g(self.e_reav))
            except ValueError:
                if validar:
                    raise ValueError("Data de reavaliação inválida. Use DD/MM/AAAA.")
                reav = None
        for campo, rot in ((self.e_aj, "AJ"), (self.e_pp, "PP"), (self.e_pb, "PB"), (self.e_altura, "Altura"),
                           (self.e_peso, "Peso"), (self.e_idade, "Idade"), (self.e_fi_freq, "Frequência"),
                           (self.e_fi_dias, "Dias"), (self.e_meta_kcal, "Meta energética"),
                           (self.e_meta_ptn, "Meta proteica"), (self.e_meta_fibras, "Meta de fibras"),
                           (self.e_diurese_24h, "Diurese de 24 horas")):
            if validar and g(campo) and nc.parse_num(g(campo)) is None:
                raise ValueError(f"Valor inválido em {rot}.")
        if validar and self.var_carac.get("drc") and self.var_carac["drc"].get():
            diurese_24h = n(self.e_diurese_24h)
            if diurese_24h is not None and not 0 <= diurese_24h <= 19500:
                raise ValueError("A diurese de 24 horas deve estar entre 0 e 19.500 mL.")

        antropometria_nao_realizada = bool(self.var_antropometria_nao_realizada.get())
        motivo_antropometria = self.t_motivo_antropometria.get("1.0", "end-1c").strip()
        if validar and antropometria_nao_realizada and not motivo_antropometria:
            raise ValueError("Informe o motivo de não ter sido possível realizar a antropometria.")
        origem_a = {"Estimada": "E", "Aferida": "A", "Referida": "I", "Real (legado)": "R"}.get(self.seg_alt.get())
        origem_p = {"Estimado": "E", "Aferido": "A", "Referido": "I", "Real (legado)": "R"}.get(self.seg_peso.get())
        origem_aj="A" if n(self.e_aj) is not None else None
        origem_pp="A" if n(self.e_pp) is not None else None
        origem_pb="A" if n(self.e_pb) is not None else None
        fi = {"Presente": "P", "Ausente": "A"}.get(self.seg_fi.get())
        hora_peso = g(self.e_hora_peso)
        peso_medido_em = None
        if hora_peso:
            horario_valido = origem_p in ("A", "R") and n(self.e_peso) is not None
            if validar and not horario_valido:
                if origem_p not in ("A", "R"):
                    raise ValueError("O horário só pode ser informado para peso aferido.")
                raise ValueError("Informe o peso aferido antes de registrar o horário da pesagem.")
            try:
                datetime.strptime(f"{self.data_iso} {hora_peso}", "%Y-%m-%d %H:%M")
                if horario_valido:
                    peso_medido_em = f"{self.data_iso} {hora_peso}"
            except ValueError:
                if validar:
                    raise ValueError("Horário da pesagem inválido. Use HH:MM, de 00:00 a 23:59.")
        dias = n(self.e_fi_dias)
        return {
            "data": self.data_iso, "id_leito": self.leito["id_leito"], "id_paciente": self._id_paciente,
            "nome_paciente": g(self.e_nome), "acompanhante": 1 if self.seg_acomp.get() == "Sim" else 0,
            "sexo": {"Homem": "H", "Mulher": "M"}.get(self.seg_sexo.get()),
            "cor": {"Branco": "B", "Negro": "N"}.get(self.seg_cor.get()),
            "idade_anos": int(idade) if idade is not None else None, "idade_meses": int(meses) if meses else None,
            "aj_cm": n(self.e_aj), "pp_cm": n(self.e_pp), "pb_cm": n(self.e_pb),
            "aj_origem": origem_aj, "pp_origem": origem_pp, "pb_origem": origem_pb,
            "altura_cm": n(self.e_altura), "altura_origem": origem_a,
            "altura_metodo": self._altura_metodo if origem_a == "E" else None,
            "antropometria_nao_realizada": int(antropometria_nao_realizada),
            "motivo_antropometria_nao_realizada": motivo_antropometria if antropometria_nao_realizada else None,
            "peso_kg": n(self.e_peso), "peso_origem": origem_p,
            "peso_metodo": self._peso_metodo if origem_p == "E" else None,
            "peso_medido_em": peso_medido_em,
            "data_reavaliacao": reav, "via": self.seg_via.get() or None,
            "dva": {"Sim": 1, "Não": 0}.get(self.seg_dva.get()),
            "tipo_dm":{"Tipo 1":"tipo1","Tipo 2":"tipo2","Gestacional":"gestacional"}.get(self.cb_tipo_dm.get()) if self.var_carac.get("dm") and self.var_carac["dm"].get() else None,
            "modalidade_drc": {"Não informado": "nao_informada", "Tratamento conservador": "conservador", "Hemodiálise": "hemodialise", "Diálise peritoneal": "peritoneal"}.get(self.cb_modalidade_drc.get()) if self.var_carac.get("drc") and self.var_carac["drc"].get() else None,
            "tipo_dieta": self.reg.get("tipo_dieta"),
            "meta_kcal": n(self.e_meta_kcal),
            "meta_kcal_metodo": self._meta_kcal_metodo_codigo,
            "meta_kcal_fator": n(self.e_fator_tmb),
            "meta_kcal_percentual_gordura": n(self.e_gordura_tmb),
            "dri_pal": {
                "Inativo": "inativo", "Pouco ativo": "pouco_ativo",
                "Ativo": "ativo", "Muito ativo": "muito_ativo",
            }.get(self.cb_dri_pal.get()),
            "dri_condicao_reprodutiva": {
                "Não se aplica": "nao_se_aplica", "Gestante": "gestante", "Lactante": "lactante",
            }.get(self.cb_dri_condicao.get()),
            "dri_semanas_gestacao": n(self.e_dri_semanas),
            "dri_imc_pre_gestacional": {
                "Baixo peso": "baixo_peso", "Eutrofia": "eutrofia",
                "Sobrepeso": "sobrepeso", "Obesidade": "obesidade",
            }.get(self.cb_dri_imc_pre.get()),
            "dri_meses_posparto": int(n(self.e_dri_meses_posparto)) if n(self.e_dri_meses_posparto) is not None else None,
            "dri_tipo_amamentacao": {
                "Exclusiva": "exclusiva", "Parcial": "parcial",
            }.get(self.cb_dri_amamentacao.get()),
            "meta_proteina_g": n(self.e_meta_ptn),
            "meta_fibras_g": n(self.e_meta_fibras),
            "meta_hidrica_ml": getattr(self, "_meta_hidrica_ml", None),
            **{
                item_carac["campo_legado"]: self.var_carac[item_carac["codigo"]].get()
                for item_carac in self._caracteristicas_catalogo
                if item_carac.get("campo_legado")
            },
            "caracteristicas_json": json.dumps([
                item_carac["codigo"] for item_carac in self._caracteristicas_catalogo
                if not item_carac.get("campo_legado") and self.var_carac[item_carac["codigo"]].get()
            ], ensure_ascii=False),
            "condicoes": ",".join(c for c, var in self.var_cond.items() if var.get()) or None,
            "consistencia": (self.seg_cons.get() or None) if self.seg_via.get() == "Oral" else None,
            "obs_sim": self.t_sim.get("1.0", "end-1c").strip(),
            "obs_nao": self.t_nao.get("1.0", "end-1c").strip(),
            "alergias_intolerancias": self.t_alergias.get("1.0", "end-1c").strip() or None,
            "fi_estado": fi, "fi_freq": n(self.e_fi_freq) if fi == "P" else None,
            "fi_dias_ausente": int(dias) if (fi == "A" and dias is not None) else None,
            "suplementos": list(self._suplementos),
            "nrs2002_json": json.dumps(self._resultado_nrs, ensure_ascii=False),
            "nrs2002_classificacao": self._resultado_nrs.get("rotulo", ""),
            "avaliacao_json": json.dumps(
                {**self._resultado_avaliacao, "meta_hidrica": self._dados_meta_hidrica()},
                ensure_ascii=False
            ),
            "avaliacao_classificacao": self._resultado_avaliacao.get("classe", ""),
            "pediatria_oms_json": json.dumps(self._resultado_pediatria, ensure_ascii=False),
            "escalas_visita_json": json.dumps({
                "bristol": "" if self.cb_bristol.get() == "—" else self.cb_bristol.get(),
                "urina": "" if self.cb_urina.get() == "—" else self.cb_urina.get(),
                "aceitacao": "" if self.cb_aceitacao.get() == "—" else self.cb_aceitacao.get(),
            }, ensure_ascii=False),
            "alta_em": self.reg.get("alta_em"),
            "alta_por": self.reg.get("alta_por"),
            "alta_motivo": self.reg.get("alta_motivo"),
        }

    def _registro_caracteristicas_para_recomendacoes(self):
        """Monta apenas os dados necessários à consulta de recomendações por idade."""
        registro = {
            "idade_anos": nc.parse_num(self.e_idade.get()),
            "idade_meses": nc.parse_num(self.e_meses.get()),
            "tipo_dm":{"Tipo 1":"tipo1","Tipo 2":"tipo2","Gestacional":"gestacional"}.get(self.cb_tipo_dm.get()),
            "modalidade_drc": {"Não informado": "nao_informada", "Tratamento conservador": "conservador", "Hemodiálise": "hemodialise", "Diálise peritoneal": "peritoneal"}.get(self.cb_modalidade_drc.get()),
            "caracteristicas_json": json.dumps([
                item["codigo"] for item in self._caracteristicas_catalogo
                if not item.get("campo_legado")
                and self.var_carac[item["codigo"]].get()
            ], ensure_ascii=False),
        }
        for item in self._caracteristicas_catalogo:
            campo_legado = item.get("campo_legado")
            if campo_legado:
                registro[campo_legado] = int(bool(self.var_carac[item["codigo"]].get()))
        return registro

    def _atualizar_recomendacoes_caracteristicas(self):
        """Mostra valores, orientações e fontes na própria etapa Dieta e metas."""
        quadro = getattr(self, "frame_recomendacoes_caracteristicas", None)
        if quadro is None:
            return
        try:
            recomendacoes = mdb.recomendacoes_caracteristicas(
                self.ui.db, self._registro_caracteristicas_para_recomendacoes()
            )
        except (sqlite3.Error, ValueError, TypeError, KeyError):
            recomendacoes = []
        for widget in self._labels_recomendacoes_caracteristicas:
            try:
                widget.destroy()
            except tk.TclError:
                pass
        self._labels_recomendacoes_caracteristicas.clear()

        def adicionar(texto, *, destaque=False, fonte=False):
            label = ctk.CTkLabel(
                quadro, text=texto, anchor="w", justify="left",
                font=ctk.CTkFont(size=10 if fonte else 11,
                                 weight="bold" if destaque else "normal"),
                text_color=tema.SUAVE if fonte else tema.VERDE_ESC if destaque else tema.TEXTO,
                wraplength=max(280, self._wraplength_fixo - 12),
            )
            label.pack(fill="x", anchor="w", pady=(0, 2))
            self._labels_recomendacoes_caracteristicas.append(label)

        if not recomendacoes:
            adicionar("As recomendações por faixa etária aparecerão conforme as características forem selecionadas.")
            return
        for item in recomendacoes:
            faixa = f' · {item["faixa_etaria"]}' if item.get("faixa_etaria") else ""
            titulo = f'{item.get("sigla") or ""} — {item.get("nome") or ""}{faixa}'.strip(" —")
            adicionar(titulo, destaque=True)
            valores = item.get("valores") or {}
            if valores:
                adicionar(" · ".join(f"{chave}: {valor}" for chave, valor in valores.items()))
            orientacao = item.get("mensagem") or item.get("legenda") or ""
            if orientacao:
                adicionar(str(orientacao))
            if item.get("citacao"):
                adicionar("Fonte: " + str(item["citacao"]), fonte=True)

    def _caracteristica_mudou(self, codigo):
        """Atualiza efeitos específicos da marcação e agenda a persistência do registro."""
        if codigo == "drc":
            self._atualizar_meta_hidrica()
        if codigo in ("dm", "drc"):
            self._atualizar_campos_condicoes_especificas()
        self._atualizar_recomendacoes_caracteristicas()
        self._agendar_salvamento_automatico()
        self._atualizar_evolucao_automatica()

    # ---------------------------------------------------------------- cálculos
    def _idade_para_oms(self):
        # Quando o paciente está vinculado, a data de nascimento é a fonte principal.
        # Isso evita divergência entre a idade digitada e a idade cronológica real.
        if self._data_nascimento:
            bruto = str(self._data_nascimento).strip()
            try:
                nascimento = date.fromisoformat(bruto)
            except ValueError:
                try:
                    nascimento = datetime.strptime(bruto, "%d/%m/%Y").date()
                except ValueError:
                    return None, None, None, "Data de nascimento inválida."
            try:
                idade_dias = oms.calcular_idade_dias(nascimento.isoformat(), self.data_iso)
                idade_meses = oms.calcular_idade_meses(nascimento.isoformat(), self.data_iso)
            except ValueError as exc:
                return None, None, None, str(exc)
            return idade_meses, idade_dias, idade_dias / 30.4375, nascimento.isoformat()

        anos = nc.parse_num(self.e_idade.get())
        meses_extra = nc.parse_num(self.e_meses.get()) or 0
        if anos is None and meses_extra <= 0:
            return None, None, None, "Informe a idade ou vincule um paciente com data de nascimento."
        idade_meses = int((anos or 0) * 12 + meses_extra)
        if idade_meses < 0:
            return None, None, None, "Idade não pode ser negativa."
        # A curva OMS pediátrica termina aos 228 meses. Acima dessa faixa,
        # preservamos a idade em meses para que o avaliador sinalize "fora da faixa"
        # sem tentar consultar uma idade diária que não existe na tabela.
        if idade_meses > 228:
            return idade_meses, None, float(idade_meses), None
        # Sem data de nascimento, a idade em dias é aproximada a partir dos anos
        # e meses completos informados, permitindo consultar a curva OMS 2006.
        idade_dias_estimada = oms.estimar_idade_dias_por_meses(idade_meses)
        return idade_meses, idade_dias_estimada, idade_dias_estimada / 30.4375, None

    def _recalcular_pediatria(self, imc):
        idade_meses, idade_dias, meses_decimais, nascimento = self._idade_para_oms()
        if idade_meses is None:
            self._resultado_pediatria = {"status": "pendente", "aviso": nascimento, "resultados": {}}
            self.lbl_oms_pediatria.configure(text="OMS pediatria: " + (nascimento or "informe a idade ou vincule um paciente com data de nascimento."))
            self.lbl_class.configure(text="(classificação pediátrica pendente)")
            return
        sexo = {"Homem": "H", "Mulher": "M"}.get(self.seg_sexo.get())
        tabela = self.ui.tabela_oms
        medidas = {
            "imc_idade": imc,
            "peso_idade": getattr(self, "_peso_ajustado_calculo", None),
            "estatura_idade": nc.parse_num(self.e_altura.get()),
        }
        resultados = {
            indicador: oms.avaliar_indicador(indicador, valor, sexo, meses_decimais, tabela,
                                             idade_dias=idade_dias,
                                             idade_meses_completos=idade_meses)
            for indicador, valor in medidas.items()
        }
        self._resultado_pediatria = {
            "status": "calculado" if any(x.get("status") == "calculado" for x in resultados.values()) else "pendente",
            "data_avaliacao": self.data_iso, "data_nascimento": nascimento,
            "idade_dias": idade_dias,
            "idade_dias_estimados": bool(idade_dias is not None and not self._data_nascimento),
            "idade_meses_completos": idade_meses,
            "idade_meses_decimais": round(meses_decimais, 4), "sexo": sexo,
            "peso_kg": medidas["peso_idade"], "altura_cm": medidas["estatura_idade"],
            "imc": imc, "resultados": resultados,
            "fonte": "OMS 2006 / OMS 2007 — pacotes WHO anthro 1.1.0 e anthroplus 1.1.0",
        }
        nomes = {"imc_idade": "IMC/idade", "peso_idade": "Peso/idade", "estatura_idade": "Estatura/idade"}
        linhas = []
        for indicador, resultado in resultados.items():
            if resultado["status"] == "calculado":
                linhas.append(f"{nomes[indicador]}: z={resultado['escore_z']:+.2f} — {resultado['classificacao']}")
            elif resultado["status"] == "fora_faixa":
                linhas.append(f"{nomes[indicador]}: não aplicável nesta idade")
            else:
                linhas.append(f"{nomes[indicador]}: pendente ({resultado.get('aviso') or 'dados insuficientes'})")
        if tabela is None:
            aviso = self.ui.erro_tabela_oms or "arquivo oficial data/references/oms/oms_lms_pediatricos.csv não encontrado"
            linhas = ["Tabelas LMS oficiais OMS não carregadas: " + aviso]
        if idade_meses > 228:
            linhas.insert(0, "Faixa OMS pediátrica encerrada aos 228 meses (19 anos completos).")
        elif idade_meses <= 60 and not self._data_nascimento:
            linhas.insert(0, "Idade diária estimada a partir dos anos e meses informados; cadastre a data de nascimento para maior precisão.")
        self.lbl_oms_pediatria.configure(text="OMS pediatria — " + " | ".join(linhas))
        imc_oms = resultados["imc_idade"]
        if imc_oms["status"] == "calculado":
            self.lbl_class.configure(text=f"(OMS: {imc_oms['classificacao']} · z={imc_oms['escore_z']:+.2f})")
        elif imc_oms["status"] == "fora_faixa":
            self.lbl_class.configure(text="(fora da faixa de referência OMS)")
        else:
            self.lbl_class.configure(text="(classificação OMS pendente)")

    def _abrir_curvas_oms(self):
        if self.ui.tabela_oms is None:
            messagebox.showwarning(
                "Curvas OMS", "As tabelas LMS oficiais não foram carregadas. Confira data/references/oms/oms_lms_pediatricos.csv.",
                parent=self)
            return
        idade_meses, idade_dias, meses_decimais, _ = self._idade_para_oms()
        if idade_meses is None:
            messagebox.showinfo("Curvas OMS", "Informe a idade do paciente.", parent=self)
            return
        sexo = {"Homem": "H", "Mulher": "M"}.get(self.seg_sexo.get())
        if sexo is None:
            messagebox.showinfo("Curvas OMS", "Informe o sexo para selecionar a referência correta.", parent=self)
            return
        peso_calculo = getattr(self, "_peso_ajustado_calculo", None)
        imc = nc.calcular_imc(peso_calculo, nc.parse_num(self.e_altura.get()))
        app = getattr(self.ui, "app", None)
        area_esquerda = getattr(app, "_pagina_host", None)
        if area_esquerda is None:
            messagebox.showerror(
                "Curvas OMS", "Não foi possível localizar a área esquerda do mapa.",
                parent=self)
            return
        # A curva ocupa somente a área esquerda, por cima do mapa/leitos. O editor
        # do leito permanece aberto à direita, permitindo comparação simultânea.
        DialogCurvasOMS(
            area_esquerda, self.ui.tabela_oms, sexo, meses_decimais,
            peso_calculo, nc.parse_num(self.e_altura.get()), imc)

    def _exibir_linha_meta(self, linha, mostrar, antes=None):
        if linha is None:
            return
        gerenciador = getattr(linha, "winfo_manager", None)
        if callable(gerenciador):
            try:
                visivel = bool(gerenciador())
            except (AttributeError, tk.TclError):
                visivel = bool(getattr(linha, "_meta_linha_visivel", False))
        else:
            visivel = bool(getattr(linha, "_meta_linha_visivel", False))
        if mostrar and not visivel:
            opcoes = {"fill": "x"}
            if antes is not None:
                opcoes["before"] = antes
            linha.pack(**opcoes)
            try:
                linha._meta_linha_visivel = True
            except (AttributeError, TypeError):
                pass
        elif not mostrar and visivel:
            linha.pack_forget()
            try:
                linha._meta_linha_visivel = False
            except (AttributeError, TypeError):
                pass

    def _atualizar_visibilidade_meta_energetica(self, metodo=None):
        metodo = metodo or (self.cb_meta_kcal_metodo.get() if hasattr(self, "cb_meta_kcal_metodo") else "Manual")
        bolso = metodo == "Fórmula de bolso"
        dri = metodo == "DRI 2023 (EER)"
        fator = getattr(self, "linha_meta_kcal_fator", None)
        resultado = getattr(self, "lbl_dri_resultado", None)
        self._exibir_linha_meta(fator, bolso, resultado)
        tmb = metodo in ("Harris-Benedict (1919)", "Mifflin-St Jeor (1990)", "Cunningham (1980)")
        self._exibir_linha_meta(getattr(self, "linha_tmb_fator", None), tmb, resultado)
        self._exibir_linha_meta(getattr(self, "linha_tmb_gordura", None), metodo == "Cunningham (1980)", resultado)
        for linha in getattr(self, "linhas_dri", []):
            self._exibir_linha_meta(linha, dri, resultado)
        self._exibir_linha_meta(getattr(self, "lbl_dri_orientacao", None), True)

    def _atualizar_campos_dri_reprodutivos(self):
        """Exibe apenas os campos reprodutivos pertinentes à mulher e à condição selecionada."""
        if not hasattr(self, "cb_dri_condicao"):
            return
        metodo_dri = getattr(self, "_meta_kcal_metodo_codigo", "manual") == "dri2023"
        sexo = self.seg_sexo.get() if hasattr(self, "seg_sexo") else ""
        condicao = self.cb_dri_condicao.get()
        if sexo == "Homem":
            self.cb_dri_condicao.set("Não se aplica")
            self.cb_dri_condicao.configure(state="disabled")
            gestacao, lactacao = False, False
        elif sexo == "Mulher":
            self.cb_dri_condicao.configure(state="readonly")
            gestacao = condicao == "Gestante"
            lactacao = condicao == "Lactante"
        else:
            self.cb_dri_condicao.configure(state="disabled")
            gestacao = lactacao = False
        self.e_dri_semanas.configure(state="normal" if gestacao else "disabled")
        self.cb_dri_imc_pre.configure(state="readonly" if gestacao else "disabled")
        self.e_dri_meses_posparto.configure(state="normal" if lactacao else "disabled")
        self.cb_dri_amamentacao.configure(state="readonly" if lactacao else "disabled")
        if hasattr(self, "linha_dri_condicao"):
            antes = getattr(self, "lbl_dri_resultado", None)
            self._exibir_linha_meta(self.linha_dri_condicao, metodo_dri and sexo == "Mulher", antes)
            self._exibir_linha_meta(self.linha_dri_semanas, metodo_dri and gestacao, antes)
            self._exibir_linha_meta(self.linha_dri_imc_pre, metodo_dri and gestacao, antes)
            self._exibir_linha_meta(self.linha_dri_meses_posparto, metodo_dri and lactacao, antes)
            self._exibir_linha_meta(self.linha_dri_amamentacao, metodo_dri and lactacao, antes)

    def _sexo_mudou(self, valor):
        """Recalcula a elegibilidade reprodutiva ao trocar o sexo cadastrado."""
        if valor == "Mulher" and self.cb_dri_condicao.get() in ("", "Selecione"):
            self.cb_dri_condicao.set("Não se aplica")
        self._atualizar_campos_dri_reprodutivos()
        self._atualizar_opcoes_metodos_energeticos()
        self._atualizar_meta_energetica()

    def _atualizar_campos_condicoes_especificas(self):
        """Mostra DM1/DM2 e modalidade da DRC somente quando a condição está marcada."""
        dm = bool(self.var_carac.get("dm") and self.var_carac["dm"].get())
        drc = bool(self.var_carac.get("drc") and self.var_carac["drc"].get())
        for linha, visivel in ((self.linha_tipo_dm, dm), (self.linha_modalidade_drc, drc)):
            gerenciador = getattr(linha, "winfo_manager", None)
            if callable(gerenciador):
                esta_visivel = bool(gerenciador())
            else:
                # Alguns componentes simulados nos testes não expõem winfo_manager.
                # As duas linhas são inicialmente empacotadas em _montar().
                esta_visivel = bool(getattr(linha, "_nutrilab_condicao_visivel", True))
            if visivel and not esta_visivel:
                linha.pack(fill="x", pady=2)
                try:
                    linha._nutrilab_condicao_visivel = True
                except Exception:
                    pass
            elif not visivel and esta_visivel:
                linha.pack_forget()
                try:
                    linha._nutrilab_condicao_visivel = False
                except Exception:
                    pass

    def _idade_anos_metodos_energeticos(self):
        idade_meses, _dias, _decimais, _erro = self._idade_para_oms()
        return idade_meses / 12 if idade_meses is not None else None

    def _atualizar_opcoes_metodos_energeticos(self):
        """Esconde equações adultas/DRI em menores e escolhe o padrão por idade."""
        seletor = getattr(self, "cb_meta_kcal_metodo", None)
        if seletor is None:
            return
        idade = self._idade_anos_metodos_energeticos()
        adulto = idade is not None and idade >= 19
        opcoes = ["Manual", "Fórmula de bolso"]
        if adulto:
            opcoes.extend([
                "Harris-Benedict (1919)", "Mifflin-St Jeor (1990)",
                "Cunningham (1980)", "DRI 2023 (EER)",
            ])
        atual = seletor.get()
        if atual not in opcoes:
            atual = "DRI 2023 (EER)" if adulto else "Fórmula de bolso"
            seletor.set(atual)
        elif not self._metodo_energetico_escolhido_usuario and not self._metodo_energetico_existente:
            atual = "DRI 2023 (EER)" if adulto else "Fórmula de bolso"
            seletor.set(atual)
        seletor.configure(values=opcoes)
        if atual == "Fórmula de bolso" and not self._metodo_energetico_existente:
            self.cb_meta_kcal_kg.set("30")
        self._atualizar_visibilidade_meta_energetica(atual)
        self._atualizar_info_metodo_energetico(atual)

    def _meta_kcal_editada_manualmente(self, _evento=None):
        """Uma edição direta do total converte o método atual para entrada manual."""
        seletor = getattr(self, "cb_meta_kcal_metodo", None)
        if seletor is None or seletor.get() == "Manual" or self.somente_leitura:
            return
        seletor.set("Manual")
        self._metodo_energetico_escolhido_usuario = True
        self._meta_kcal_metodo_codigo = "manual"
        self._descricao_metodo_energetico = (
            "Meta energética informada manualmente pelo nutricionista."
        )
        self._atualizar_visibilidade_meta_energetica("Manual")
        self._atualizar_info_metodo_energetico("Manual")
        rotulo = getattr(self, "lbl_dri_resultado", None)
        if rotulo is not None:
            rotulo.configure(
                text="Meta energética manual: o valor digitado pelo nutricionista será preservado.",
                text_color=tema.SUAVE,
            )

    def _metodo_energetico_mudou(self, valor=None):
        self._metodo_energetico_escolhido_usuario = True
        # O CTkComboBox normalmente já atualiza o próprio valor antes do
        # callback; aplicar também o argumento mantém o mesmo contrato em
        # integrações e testes com widgets simulados.
        seletor = getattr(self, "cb_meta_kcal_metodo", None)
        if seletor is not None and valor:
            opcoes = (
                "Manual", "Fórmula de bolso", "Harris-Benedict (1919)",
                "Mifflin-St Jeor (1990)", "Cunningham (1980)", "DRI 2023 (EER)",
            )
            if valor in opcoes:
                seletor.set(valor)
        self._atualizar_meta_energetica()

    def _atualizar_info_metodo_energetico(self, metodo=None):
        metodo = metodo or self.cb_meta_kcal_metodo.get()
        textos = {
            "Manual": "Finalidade: registrar uma meta definida pelo nutricionista, sem cálculo automático.",
            "Fórmula de bolso": (
                "Finalidade: estimativa prática por peso. 30 kcal/kg/dia vem pré-selecionado; 25 e 35 também estão disponíveis. "
                "A ESPEN diferencia 25 kcal/kg/dia para dieta padrão e 30 kcal/kg/dia para dieta hospitalar; a escolha depende do contexto clínico. "
                "Não é uma equação preditiva individual. Em menores de 19 anos, 30 kcal/kg/dia não deve ser tratado como referência pediátrica universal: "
                "individualize por idade, crescimento e condição clínica com protocolo pediátrico. Referência: Thibault et al., 2021."
            ),
            "Harris-Benedict (1919)": (
                "Finalidade: estimar a taxa metabólica basal em adultos. O VET é obtido multiplicando a TMB pelo fator de atividade/estresse "
                "informado pelo nutricionista. Referência: Harris e Benedict, 1919."
            ),
            "Mifflin-St Jeor (1990)": (
                "Finalidade: estimar o gasto energético de repouso em adultos. O VET é obtido multiplicando a estimativa pelo fator de "
                "atividade/estresse informado pelo nutricionista. Referência: Mifflin et al., 1990."
            ),
            "Cunningham (1980)": (
                "Finalidade: estimar a TMB com base na massa livre de gordura (500 + 22 × MLG). Exige percentual de gordura corporal. "
                "O VET é obtido pelo fator de atividade/estresse informado. Referência: Cunningham, 1980."
            ),
            "DRI 2023 (EER)": (
                "Finalidade: estimar a necessidade energética (EER) para adultos a partir de 19 anos da população geral, com idade, sexo, "
                "peso, estatura e NAF. É a opção padrão para adultos elegíveis. Referência: National Academies, 2023."
            ),
        }
        label = getattr(self, "lbl_dri_orientacao", None)
        if label is not None:
            label.configure(text=textos.get(metodo, "Selecione um método energético."))

    @staticmethod
    def _metodo_energetico_codigo(rotulo):
        return {
            "Manual": "manual",
            "Fórmula de bolso": "bolso",
            "Harris-Benedict (1919)": "harris1919",
            "Mifflin-St Jeor (1990)": "mifflin1990",
            "Cunningham (1980)": "cunningham1980",
            "DRI 2023 (EER)": "dri2023",
        }.get(str(rotulo or ""), "manual")

    @perf_monitor.medir_funcao()
    def _atualizar_meta_energetica(self):
        """Atualiza meta selecionada com o peso corrigido e os dados exigidos pela equação."""
        if not hasattr(self, "e_meta_kcal"):
            return None
        atualizar_campos = getattr(self, "_atualizar_campos_dri_reprodutivos", None)
        if hasattr(self, "cb_meta_kcal_metodo"):
            metodo = self.cb_meta_kcal_metodo.get()
        elif hasattr(self, "cb_meta_kcal_kg"):
            # Compatibilidade com integrações/testes construídos antes do seletor
            # de método: a presença do fator kcal/kg representa a fórmula de bolso.
            metodo = "Fórmula de bolso"
        else:
            metodo = "Manual"
        tradutor = getattr(self, "_metodo_energetico_codigo", None)
        codigo = (
            tradutor(metodo) if callable(tradutor) else
            {
                "Manual": "manual", "Fórmula de bolso": "bolso",
                "Harris-Benedict (1919)": "harris1919",
                "Mifflin-St Jeor (1990)": "mifflin1990",
                "Cunningham (1980)": "cunningham1980",
                "DRI 2023 (EER)": "dri2023",
            }.get(metodo, "manual")
        )
        self._meta_kcal_metodo_codigo = codigo
        atualizar_visibilidade = getattr(self, "_atualizar_visibilidade_meta_energetica", None)
        if callable(atualizar_visibilidade):
            atualizar_visibilidade(metodo)
        if (
            metodo == "DRI 2023 (EER)"
            and getattr(self, "seg_sexo", None) is not None
            and self.seg_sexo.get() == "Mulher"
            and self.cb_dri_condicao.get() in ("", "Selecione")
        ):
            self.cb_dri_condicao.set("Não se aplica")
        if callable(atualizar_campos):
            atualizar_campos()
        self._descricao_metodo_energetico = ""
        atualizar_info = getattr(self, "_atualizar_info_metodo_energetico", None)
        if callable(atualizar_info):
            atualizar_info(metodo)
        rotulo_dri = getattr(self, "lbl_dri_resultado", None)
        if metodo == "Manual":
            if rotulo_dri is not None:
                rotulo_dri.configure(
                    text="Meta energética manual: o valor digitado pelo nutricionista será preservado.",
                    text_color=tema.SUAVE,
                )
            return nc.parse_num(self.e_meta_kcal.get())

        peso = getattr(self, "_peso_ajustado_calculo", None)
        if peso is None or peso <= 0:
            _set_entry(self.e_meta_kcal, "")
            mensagem = "Informe Peso e antropometria válida; o cálculo usa o peso corrigido por edema, ascite e amputação."
            self.lbl_dri_resultado.configure(text=mensagem, text_color=tema.LARANJA_TEXTO)
            return None

        if metodo == "Fórmula de bolso":
            fator = nc.parse_num(self.cb_meta_kcal_kg.get())
            if fator is None:
                _set_entry(self.e_meta_kcal, "")
                if rotulo_dri is not None:
                    rotulo_dri.configure(
                        text="Selecione 25, 30 ou 35 kcal/kg/dia.", text_color=tema.LARANJA_TEXTO
                    )
                return None
            total = amb.calcular_formula_bolso(peso, fator)
            _set_entry(self.e_meta_kcal, str(round(total)))
            self._descricao_metodo_energetico = (
                f"Fórmula de bolso: {fator:g} kcal/kg/dia × {peso:.1f} kg de peso considerado."
            )
            if rotulo_dri is not None:
                rotulo_dri.configure(
                    text=f"Meta pela fórmula de bolso: {total:.0f} kcal/dia ({fator:g} kcal/kg/dia; "
                         f"peso considerado {peso:.1f} kg).",
                    text_color=tema.TEXTO,
                )
            return total

        if metodo in ("Harris-Benedict (1919)", "Mifflin-St Jeor (1990)", "Cunningham (1980)"):
            try:
                idade_meses, _, _, erro_idade = self._idade_para_oms()
                if idade_meses is None:
                    raise amb.ErroAmbulatorial(erro_idade or "Informe a idade.")
                idade = idade_meses / 12.0
                if idade < 19:
                    raise amb.ErroAmbulatorial("As equações adultas selecionadas só ficam disponíveis a partir de 19 anos.")
                altura = nc.parse_num(self.e_altura.get())
                peso_calculo = getattr(self, "_peso_ajustado_calculo", None)
                if altura is None or altura <= 0 or peso_calculo is None or peso_calculo <= 0:
                    raise amb.ErroAmbulatorial("Informe peso e estatura válidos.")
                sexo = {"Homem": "H", "Mulher": "M"}.get(self.seg_sexo.get())
                if sexo is None:
                    raise amb.ErroAmbulatorial("Informe o sexo do paciente.")
                fator = nc.parse_num(self.e_fator_tmb.get())
                if fator is None or fator <= 0 or fator > 3:
                    raise amb.ErroAmbulatorial("Informe um fator de atividade/estresse maior que 0 e até 3.")
                if metodo == "Harris-Benedict (1919)":
                    tmb = (
                        655.0955 + 9.5634 * peso_calculo + 1.8496 * altura - 4.6756 * idade
                        if sexo == "M" else
                        66.4730 + 13.7516 * peso_calculo + 5.0033 * altura - 6.7550 * idade
                    )
                    citacao = "Harris; Benedict (1919)"
                elif metodo == "Mifflin-St Jeor (1990)":
                    tmb = (
                        10.0 * peso_calculo + 6.25 * altura - 5.0 * idade - 161.0
                        if sexo == "M" else
                        10.0 * peso_calculo + 6.25 * altura - 5.0 * idade + 5.0
                    )
                    citacao = "Mifflin; St Jeor (1990)"
                else:
                    percentual = nc.parse_num(self.e_gordura_tmb.get())
                    if percentual is None or percentual < 0 or percentual >= 100:
                        raise amb.ErroAmbulatorial("Informe percentual de gordura corporal entre 0 e menos de 100%.")
                    massa_livre_gordura = peso_calculo * (1.0 - percentual / 100.0)
                    tmb = 500.0 + 22.0 * massa_livre_gordura
                    citacao = "Cunningham (1980)"
                if not tmb > 0:
                    raise amb.ErroAmbulatorial("O resultado da TMB não é válido.")
                total = tmb * fator
                _set_entry(self.e_meta_kcal, str(round(total)))
                rotulo_base = (
                    "gasto energético de repouso (GER)"
                    if metodo == "Mifflin-St Jeor (1990)"
                    else "taxa metabólica basal (TMB)"
                )
                self._descricao_metodo_energetico = (
                    f"{metodo}: {rotulo_base} estimado em {tmb:.0f} kcal/dia × fator {fator:g} "
                    f"= {total:.0f} kcal/dia; peso considerado {peso_calculo:.1f} kg. Equação: {citacao}."
                )
                if rotulo_dri is not None:
                    rotulo_dri.configure(
                        text=f"Meta estimada: {total:.0f} kcal/dia ({rotulo_base} {tmb:.0f} kcal/dia × fator {fator:g}).",
                        text_color=tema.TEXTO,
                    )
                return total
            except (ValueError, TypeError, AttributeError) as exc:
                _set_entry(self.e_meta_kcal, "")
                if rotulo_dri is not None:
                    rotulo_dri.configure(text=str(exc), text_color=tema.LARANJA_TEXTO)
                self._descricao_metodo_energetico = ""
                return None

        try:
            idade_meses, _, _, erro_idade = self._idade_para_oms()
            if idade_meses is None:
                raise amb.ErroAmbulatorial(erro_idade or "Informe a idade.")
            idade = int(idade_meses // 12)
            altura_cm = nc.parse_num(self.e_altura.get())
            if altura_cm is None or altura_cm <= 0:
                raise amb.ErroAmbulatorial("Informe uma altura válida.")
            sexo = {"Homem": "H", "Mulher": "M"}.get(self.seg_sexo.get())
            if sexo is None:
                raise amb.ErroAmbulatorial("Informe o sexo do paciente.")
            pal = {
                "Inativo": "inativo", "Pouco ativo": "pouco_ativo",
                "Ativo": "ativo", "Muito ativo": "muito_ativo",
            }.get(self.cb_dri_pal.get())
            condicao = {
                "Não se aplica": "nao_se_aplica",
                "Gestante": "gestante", "Lactante": "lactante",
            }.get(self.cb_dri_condicao.get())
            if sexo == "H":
                condicao = "nao_se_aplica"
            elif condicao is None:
                raise amb.ErroAmbulatorial(
                    "Para mulheres, selecione a condição reprodutiva: gestante, lactante ou não se aplica."
                )
            semanas = nc.parse_num(self.e_dri_semanas.get())
            imc_pre = {
                "Baixo peso": "baixo_peso", "Eutrofia": "eutrofia",
                "Sobrepeso": "sobrepeso", "Obesidade": "obesidade",
            }.get(self.cb_dri_imc_pre.get())
            meses_posparto = nc.parse_num(self.e_dri_meses_posparto.get())
            amamentacao = {
                "Exclusiva": "exclusiva", "Parcial": "parcial",
            }.get(self.cb_dri_amamentacao.get())
            total = amb.calcular_dri_2023_ciclo_vida(
                idade, sexo, peso, altura_cm, pal,
                condicao_reprodutiva=condicao,
                semanas_gestacao=semanas,
                imc_pre_gestacional=imc_pre,
                meses_posparto=meses_posparto,
                tipo_amamentacao=amamentacao,
            )
            memoria = amb.detalhar_dri_2023_ciclo_vida(
                idade, sexo, peso, altura_cm, pal,
                condicao_reprodutiva=condicao,
                semanas_gestacao=semanas,
                imc_pre_gestacional=imc_pre,
                meses_posparto=meses_posparto,
                tipo_amamentacao=amamentacao,
            )
            entradas = memoria["entradas"]
            sexo_considerado = {
                "H": "masculino", "M": "feminino",
            }.get(entradas.get("sexo"), "não informado")
            linhas_memoria = [
                memoria["referencia"],
                memoria["equacao"],
                "Fórmula: " + memoria["formula"],
                "Substituição: " + memoria["substituicao"],
            ]
            complemento = str(memoria.get("complemento") or "").strip()
            if complemento and "conforme sexo e nível de atividade física" not in complemento.casefold():
                linhas_memoria.append(complemento)
            linhas_memoria.extend([
                f"Parâmetros específicos da equação: sexo {sexo_considerado}; "
                f"NAF (Nível de Atividade Física): {self.cb_dri_pal.get()}.",
                f"Resultado: {total:.2f} kcal/dia; meta gravada: {round(total)} kcal/dia.",
                "A equivalência em kcal/kg/dia, quando exibida, é derivada do resultado e não uma segunda equação.",
            ])
            _set_entry(self.e_meta_kcal, str(round(total)))
            self._descricao_metodo_energetico = "\n".join(linhas_memoria)
            if rotulo_dri is not None:
                rotulo_dri.configure(
                    text=self._descricao_metodo_energetico,
                    text_color=tema.TEXTO,
                )
            return total
        except (ValueError, TypeError) as exc:
            _set_entry(self.e_meta_kcal, "")
            self._descricao_metodo_energetico = ""
            if rotulo_dri is not None:
                rotulo_dri.configure(
                    text=f"DRI 2023 pendente: {exc}",
                    text_color=tema.LARANJA_TEXTO,
                )
            return None


    @perf_monitor.medir_funcao()
    def _atualizar_meta_proteica(self):
        fator_txt = self.cb_meta_ptn_kg.get() if hasattr(self, "cb_meta_ptn_kg") else "—"
        peso = getattr(self, "_peso_ajustado_calculo", None)
        fator = nc.parse_num(fator_txt)
        if fator is not None:
            if peso is not None and peso > 0:
                total = peso * fator
                _set_entry(self.e_meta_ptn, nc.fmt_num(total, 1))
                if hasattr(self, "lbl_meta_ptn_resultado"):
                    self.lbl_meta_ptn_resultado.configure(
                        text=f"Conta: {fator:g} g/kg/dia × {peso:.1f} kg de peso considerado = {total:.1f} g/dia.",
                        text_color=tema.TEXTO)
            else:
                if hasattr(self, "lbl_meta_ptn_resultado"):
                    self.lbl_meta_ptn_resultado.configure(
                        text="Informe o peso de referência corrigido para calcular o total em g/dia.",
                        text_color=tema.LARANJA_TEXTO)
        else:
            total = nc.parse_num(self.e_meta_ptn.get())
            if hasattr(self, "lbl_meta_ptn_resultado"):
                self.lbl_meta_ptn_resultado.configure(
                    text=(f"Meta proteica informada manualmente: {total:.1f} g/dia." if total is not None
                          else "Selecione um fator g/kg/dia ou informe o total manualmente."),
                    text_color=tema.SUAVE)

    @perf_monitor.medir_funcao()
    def _recalcular(self):
        self._cancelar_recalculo_agendado()
        peso_informado = nc.parse_num(self.e_peso.get())
        altura_informada = nc.parse_num(self.e_altura.get())
        medidas_auxiliares = any(nc.parse_num(c.get()) is not None for c in (self.e_aj, self.e_pb, self.e_pp))
        if altura_informada is not None and not self.seg_alt.get():
            self.seg_alt.set("Aferida")
        if peso_informado is not None and not self.seg_peso.get():
            if medidas_auxiliares:
                self._peso_metodo = getattr(self, "_peso_metodo", None) or "Estimativa automática por AJ + PB"
                self.seg_peso.set("Estimado")
            else:
                self._peso_metodo = None
                self.seg_peso.set("Aferido")
        # A correção é calculada primeiro; todos os indicadores subsequentes usam
        # a mesma massa corporal considerada (peso informado - fluidos, ajustado
        # para amputações), sem sobrescrever o valor original no campo Peso.
        self._recalcular_avaliacao()
        peso = self._peso_ajustado_calculo
        alt = nc.parse_num(self.e_altura.get())
        if hasattr(self, "lbl_meta_peso_ref"):
            self.lbl_meta_peso_ref.configure(
                text=(f"Peso considerado para as metas: {peso:.1f} kg, após correções por edema, ascite e amputação."
                      if peso is not None else "Peso de referência para as metas: informe a antropometria."),
                text_color=tema.VERDE_ESC if peso is not None else tema.LARANJA_TEXTO)
        self._atualizar_meta_energetica()
        self._atualizar_meta_proteica()
        self._atualizar_meta_hidrica()
        self._recalcular_oferta()
        idade = nc.parse_num(self.e_idade.get())
        imc = nc.calcular_imc(peso, alt)
        self.lbl_imc.configure(text=nc.fmt_num(imc, 1) if imc is not None else "-")
        idade_meses, _, _, _ = self._idade_para_oms()
        if idade_aplica_curvas_oms(idade_meses):
            self._recalcular_pediatria(imc)
        elif idade_meses is None:
            self.lbl_class.configure(text="(informe a idade para classificar)")
            self.lbl_oms_pediatria.configure(text="OMS pediatria: informe a idade.")
            self._resultado_pediatria = {"status": "pendente", "resultados": {}}
        else:
            self.lbl_oms_pediatria.configure(text="Indicadores OMS pediátricos não se aplicam a partir de 20 anos.")
            self._resultado_pediatria = {}
            if imc is None:
                self.lbl_class.configure(text="")
            else:
                idade_adulta = int(idade_meses // 12)
                cl = nc.classificar_imc(imc, idade_adulta, {"Homem": "H", "Mulher": "M"}.get(self.seg_sexo.get()),
                                        int(idade_meses % 12), self.ui.criterio_idoso, self.ui.lms)
                txt = nc.texto_classificacao(cl)
                self.lbl_class.configure(text=f"({txt})" if txt else "")
        self._atualizar_visibilidade_oms()
        self._recalcular_nrs()
        self._atualizar_evolucao_automatica()
        self._agendar_atualizacao_resumo()

    @perf_monitor.medir_funcao()
    def _recalcular_nrs(self):
        self._preencher_nrs_automaticamente()
        respostas = {codigo: (None if cb.get() == "—" else cb.get() == "Sim")
                     for codigo, cb in self.nrs_respostas.items()}
        estado_txt, gravidade_txt = self.cb_nrs_estado.get(), self.cb_nrs_gravidade.get()
        estado = int(estado_txt[0]) if estado_txt != "—" else None
        gravidade = int(gravidade_txt[0]) if gravidade_txt != "—" else None
        idade = nc.parse_num(self.e_idade.get())
        try:
            resultado = nrs.classificar(respostas, estado, gravidade, idade)
        except ValueError as exc:
            resultado = {"completo": False, "rotulo": str(exc), "grau": None, "escore": None}
        self._resultado_nrs = {
            "respostas": respostas, "estado": estado, "gravidade": gravidade,
            "idade": idade, **resultado,
        }
        self.lbl_nrs_classificacao.configure(
            text=f"Classificação NRS-2002: {resultado.get('rotulo') or 'Não preenchida'}")
        self._atualizar_data_reavaliacao(resultado)

    def _preencher_nrs_automaticamente(self):
        """Sugere IMC e perda ponderal quando há dados confiáveis; mantém edição manual."""
        # O IMC considera o peso corrigido por fluidos/amputação. Já a perda
        # ponderal compara pesos brutos sucessivos, mantendo a mesma base histórica
        # armazenada no mapa.
        peso_corrigido = getattr(self, "_peso_ajustado_calculo", None)
        imc = nc.calcular_imc(peso_corrigido, nc.parse_num(self.e_altura.get()))
        peso_atual = nc.parse_num(self.e_peso.get())
        if peso_atual is None:
            peso_atual = nc.parse_num(
                (getattr(self, "_resultado_avaliacao", {}).get("resultado") or {}).get("peso")
            )
        sugestoes = {}
        if imc is not None:
            sugestoes["imc"] = imc < 20.5
        if peso_atual is not None and peso_atual > 0:
            try:
                nome = self.e_nome.get().strip()
                chave = (self._id_paciente or None, "" if self._id_paciente else nome.casefold())
                if self._historico_pesos_nrs_chave != chave:
                    self._historico_pesos_nrs = mdb.historico_pesos_recentes(
                        self.ui.db, self.data_iso, self._id_paciente or None,
                        None if self._id_paciente else nome, dias=90
                    ) if (self._id_paciente or nome) else []
                    self._historico_pesos_nrs_chave = chave
                anteriores = []
                data_atual = date.fromisoformat(self.data_iso)
                for registro in self._historico_pesos_nrs or []:
                    try:
                        data_reg = date.fromisoformat(str(registro.get("data", ""))[:10])
                        peso = nc.parse_num(registro.get("peso_kg"))
                    except (TypeError, ValueError):
                        continue
                    dias = (data_atual - data_reg).days
                    if 1 <= dias <= 90 and peso is not None and peso > 0:
                        anteriores.append((data_reg, peso))
                if anteriores:
                    peso_anterior = max(anteriores, key=lambda item: item[0])[1]
                    sugestoes["perda"] = peso_atual < peso_anterior - 0.05
            except (sqlite3.Error, TypeError, ValueError):
                pass
        for codigo, sugestao in sugestoes.items():
            campo = self.nrs_respostas.get(codigo)
            if campo is None:
                continue
            valor_anterior = self._nrs_auto_respostas.get(codigo)
            atual = campo.get()
            if atual in ("—", valor_anterior):
                campo.set("Sim" if sugestao else "Não")
                self._nrs_auto_respostas[codigo] = campo.get()

    def _atualizar_data_reavaliacao(self, resultado):
        if not hasattr(self, "e_reav"):
            return
        atual = self.e_reav.get().strip()
        if self._data_reav_auto is not None and atual != self._data_reav_auto:
            return  # o profissional alterou manualmente a data
        if not resultado.get("completo") or not resultado.get("grau"):
            if self._data_reav_auto and atual == self._data_reav_auto:
                _set_entry(self.e_reav, "")
            self._data_reav_auto = None
            self.lbl_reav_info.configure(
                text="A data será sugerida após a conclusão da triagem NRS-2002."
            )
            return
        try:
            intervalos = nrs.ler_intervalos(self.ui.db)
        except Exception:
            intervalos = dict(nrs.DIAS_PADRAO)
        base = date.fromisoformat(self.data_iso)
        alvo = nrs.proxima_reavaliacao(base, resultado["grau"], intervalos)
        texto = alvo.strftime("%d/%m/%Y")
        _set_entry(self.e_reav, texto)
        self._data_reav_auto = texto
        dias = nrs.dias_para(resultado["grau"], intervalos)
        self.lbl_reav_info.configure(
            text=f"Sugestão automática: {dias} dias após a avaliação ({texto}). Você pode ajustar manualmente."
        )

    def _assinatura_antropometria_atual(self):
        return tuple(str(x.get() or "").strip() for x in (self.e_peso,self.e_altura,self.e_aj,self.e_pb,self.e_pp))

    def _iniciar_controle_antropometria(self):
        try:hist=mdb.historico_paciente(self.ui.db,self._id_paciente or None,None if self._id_paciente else self.e_nome.get().strip())
        except (sqlite3.Error,TypeError,ValueError):hist=[]
        anteriores=[r for r in hist if str(r.get("data") or "")[:10]<self.data_iso]
        venc=None
        for r in anteriores:
            val=str(r.get("data_reavaliacao") or "").strip()
            if not val:continue
            try:venc=date.fromisoformat(val[:10])
            except ValueError:
                try:venc=datetime.strptime(val,"%d/%m/%Y").date()
                except ValueError:continue
            break
        try:dt=date.fromisoformat(self.data_iso)
        except ValueError:dt=date.today()
        self._exibir_checkbox_antropometria=not anteriores or bool(venc and venc<=dt)
        self._antropometria_inicial=self._assinatura_antropometria_atual()
        self._atualizar_visibilidade_checkbox_antropometria()

    def _atualizar_visibilidade_checkbox_antropometria(self,_evento=None):
        if not hasattr(self,"chk_antropometria_nao_realizada"):return
        inicial=getattr(self,"_antropometria_inicial",None);atual=self._assinatura_antropometria_atual()
        if inicial is not None and atual!=inicial and any(atual):
            self._exibir_checkbox_antropometria=False
            if self.var_antropometria_nao_realizada.get():
                self.var_antropometria_nao_realizada.set(0)
                self.t_motivo_antropometria.configure(state="normal")
                self.t_motivo_antropometria.delete("1.0","end")
                self.t_motivo_antropometria.configure(state="disabled")
        if getattr(self, "_exibir_checkbox_antropometria", False):
            # pack() também reordena um widget já gerenciado; CTk não expõe
            # winfo_manager() publicamente em todos os tipos de controle.
            self.chk_antropometria_nao_realizada.pack(
                anchor="w", padx=12, pady=(4, 2), before=self.e_aj.master
            )
            self.t_motivo_antropometria.pack(
                fill="x", padx=12, pady=(0, 8), before=self.e_aj.master
            )
        else:
            self.chk_antropometria_nao_realizada.pack_forget()
            self.t_motivo_antropometria.pack_forget()

    def _alternar_antropometria_nao_realizada(self):
        """Habilita o motivo sem apagar medidas históricas do prontuário."""
        nao_realizada = bool(self.var_antropometria_nao_realizada.get())
        self.t_motivo_antropometria.configure(state="normal" if nao_realizada else "disabled")
        self._recalcular_avaliacao()
        self._atualizar_evolucao_automatica()
        self._agendar_salvamento_automatico()

    @perf_monitor.medir_funcao()
    def _recalcular_avaliacao(self):
        """Calcula o peso seco/íntegro e o compartilha com IMC, metas e oferta."""
        if bool(getattr(self, "var_antropometria_nao_realizada", None) and
                self.var_antropometria_nao_realizada.get()):
            self._peso_ajustado_calculo = None
            self.lbl_avaliacao_classificacao.configure(
                text="Antropometria não realizada nesta avaliação."
            )
            self.lbl_peso_corrigido.configure(
                text="Peso e IMC não serão calculados nem apresentados como medidas atuais."
            )
            self.lbl_imc.configure(text="—")
            self.lbl_class.configure(text="")
            return
        dados = {
            "sexo": self.seg_sexo.get(), "cor": self.seg_cor.get(),
            "idade": self.e_idade.get(), "peso": self.e_peso.get(),
            "altura": self.e_altura.get(), "aj": self.e_aj.get(), "pb": self.e_pb.get(),
            "edema": self.cb_av_edema.get(), "ascite": self.cb_av_ascite.get(),
            "amputacoes": {nivel: int(cb.get() or 0) for nivel, cb in self.av_amputacoes.items()},
        }
        self._peso_ajustado_calculo = None
        try:
            resultado = avaliacao.calcular(dados, self.ui.lms, self.ui.criterio_idoso)
            classe = resultado.get("classe") or ""
            rotulo = classe if classe else "Dados insuficientes para classificar"
            self._peso_ajustado_calculo = resultado.get("ajustado")
            seletor_metodo = getattr(self, "cb_meta_kcal_metodo", None)
            metodo_atual = (
                seletor_metodo.get() if seletor_metodo is not None
                else getattr(self, "_meta_kcal_metodo_codigo", "manual")
            )
            fatores_metas = {
                "kcal": self.cb_meta_kcal_kg.get() if metodo_atual == "Fórmula de bolso" else "—",
                "kcal_metodo": getattr(self, "_meta_kcal_metodo_codigo", "manual"),
                "proteina_g_kg": self.cb_meta_ptn_kg.get(),
            }
            self._resultado_avaliacao = {
                "dados": dados, "classe": classe, "imc": resultado.get("imc"),
                "peso_ajustado": resultado.get("ajustado"), "avisos": resultado.get("avisos", []),
                "fatores_metas": fatores_metas, "resultado": resultado,
            }

            peso_base = resultado.get("peso")
            peso_corrigido = resultado.get("ajustado")
            if peso_corrigido is None:
                texto_peso = "Peso para IMC e metas: não calculado; confira as medidas e os ajustes informados."
            else:
                if getattr(self, "_peso_metodo", None) or resultado.get("tipo_peso") == "Estimado":
                    tipo = "estimado"
                elif self.seg_peso.get() == "Aferida":
                    tipo = "aferido"
                else:
                    tipo = "referido"
                detalhes = []
                fluidos = resultado.get("fluidos") or 0
                amputacao = resultado.get("amput_pct") or 0
                if fluidos:
                    detalhes.append(f"desconto de {nc.fmt_num(fluidos, 1)} kg por edema/ascite")
                if amputacao:
                    detalhes.append(f"correção de {nc.fmt_num(amputacao, 1)}% por amputação")
                complemento = " · " + "; ".join(detalhes) if detalhes else ""
                texto_peso = (
                    f"Peso considerado no IMC e nas metas: {nc.fmt_num(peso_corrigido, 1)} kg "
                    f"({tipo}{complemento})."
                )
            avisos = resultado.get("avisos") or []
            if avisos:
                texto_peso += " Observações: " + " ".join(str(aviso) for aviso in avisos)
        except (ValueError, TypeError) as exc:
            rotulo = f"Não foi possível classificar: {exc}"
            texto_peso = "Peso para IMC e metas: não calculado; revise os dados antropométricos."
            self._peso_ajustado_calculo = None
            self._resultado_avaliacao = {"dados": dados, "classe": "", "erro": str(exc)}

        self.lbl_avaliacao_classificacao.configure(text=f"Classificação antropométrica: {rotulo}")
        self.lbl_peso_corrigido.configure(text=texto_peso)

    def _origem_altura_mudou(self, _valor):
        # Ao escolher manualmente a origem, descarta uma equação aplicada antes.
        self._altura_metodo = None

    def _origem_peso_mudou(self, _valor):
        self._peso_metodo = None
        if hasattr(self, "e_hora_peso"):
            _set_entry(self.e_hora_peso, "")

    def _atualizar_visibilidade_oms(self):
        """Mostra meses adicionais e ferramentas OMS somente para menores de 20 anos."""
        try:
            idade_meses, _dias, _decimais, _erro = self._idade_para_oms()
            menor_20 = idade_aplica_curvas_oms(idade_meses)
            idade_anos = nc.parse_num(self.e_idade.get())
            mostrar_meses = menor_20 or idade_anos is None or idade_anos < 20
            if mostrar_meses:
                if not self.lbl_meses_idade.winfo_manager():
                    self.lbl_meses_idade.pack(side="left", padx=(0, 4))
                if not self.e_meses.winfo_manager():
                    self.e_meses.pack(side="left", padx=(0, 12))
            else:
                self.lbl_meses_idade.pack_forget()
                self.e_meses.pack_forget()
                _set_entry(self.e_meses, "")
            for widget in (self.lbl_oms_pediatria, self.lbl_oms_instrucao, self.b_curvas_oms):
                if menor_20:
                    if not widget.winfo_manager():
                        if widget is self.b_curvas_oms:
                            widget.pack(side="left")
                        else:
                            widget.pack(anchor="w", padx=12, pady=(0, 4))
                else:
                    widget.pack_forget()
        except (AttributeError, tk.TclError, TypeError, ValueError):
            return

    def _estimar_altura(self):
        try:
            est = nc.estimar_altura(self.e_aj.get(), self.seg_sexo.get(), self.seg_cor.get(), self.e_idade.get(),
                                    self.ui.metodo_altura_idoso)
        except nc.EstimativaIndisponivel as e:
            messagebox.showwarning("Estimar altura", str(e), parent=self)
            return
        _set_entry(self.e_altura, nc.fmt_num(est.valor, 1))
        self.seg_alt.set("Estimada")
        self._altura_metodo = est.equacao
        self.lbl_info.configure(text="Altura: " + est.equacao + (". " + " ".join(est.avisos) if est.avisos else ""))
        self._recalcular()

    def _estimar_peso(self):
        try:
            est = nc.estimar_peso(self.e_aj.get(), self.e_pb.get(), self.seg_sexo.get(), self.seg_cor.get(),
                                  self.e_idade.get())
        except nc.EstimativaIndisponivel as e:
            messagebox.showwarning("Estimar peso", str(e), parent=self)
            return
        _set_entry(self.e_peso, nc.fmt_num(est.valor, 1))
        self.seg_peso.set("Estimado")
        self._peso_metodo = est.equacao
        self.lbl_info.configure(text="Peso: " + est.equacao + ". " + " ".join(est.avisos))
        self._recalcular()

    # --------------------------------------------------------------- suplementos
    def _via_mudou(self, via, preservar=False):
        """Separa suplemento oral de fórmula enteral; não mantém os dois tratamentos misturados."""
        if not hasattr(self, "cb_sup"):
            return
        enteral = via == "Enteral"
        zero = via == "Zero"
        nova_via = "Enteral" if enteral else "Zero" if zero else "Oral"
        if self._via_anterior != nova_via and not preservar:
            self._suplementos = []
        self._via_anterior = nova_via
        # A via classifica o paciente e o tipo de terapia no mapa; não deve esconder produtos
        # do catálogo. A indicação de uso de cada produto continua registrada no seu módulo/ficha.
        self._catalogo_visivel = list(self._catalogo)
        modulos = ["Todos os módulos"] + mdb.listar_modulos(self.ui.db)
        self.cb_mod.configure(values=modulos)
        self.cb_mod.set("Todos os módulos")
        if enteral:
            self.lbl_sup_tipo.configure(
                text="DIETA ENTERAL: paciente classificado separadamente como enteral. "
                     "A seleção de via substitui a suplementação anterior; todos os produtos permanecem "
                     "visíveis no catálogo. Confira a indicação e a via de administração na ficha técnica.")
        elif zero:
            self.lbl_sup_tipo.configure(text="VIA ZERO: paciente classificado em via zero. "
                                             "Não registre oferta enquanto essa via estiver selecionada.")
        else:
            self.lbl_sup_tipo.configure(
                text="SUPLEMENTAÇÃO ORAL: complemento da alimentação pela boca. "
                     "O paciente permanece classificado como via oral com suplementação, separado dos pacientes enterais.")
        self._filtrar_sup()
        self._atualizar_sup()
        self._atualizar_campos_dieta_oral()
        self._atualizar_visibilidade_tne()
        self._recalcular_oferta()
        if hasattr(self, "btn_refeicoes_dia"):
            self.btn_refeicoes_dia.configure(
                state="normal" if self.seg_via.get() == "Oral" else "disabled"
            )

    def _abrir_refeicoes_dia(self):
        if self.somente_leitura:
            return
        if self.seg_via.get() != "Oral":
            messagebox.showinfo(
                "Refeições orais", "O registro de refeições orais fica disponível somente quando a via atual é oral.",
                parent=self,
            )
            return
        if not self._salvar(manter_aberto=True):
            return
        if not self._id_paciente:
            messagebox.showwarning(
                "Refeições orais", "Vincule o registro a um paciente cadastrado antes de registrar as refeições.",
                parent=self,
            )
            return
        DialogRefeicoesPacienteDia(self)

    def _atualizar_visibilidade_tne(self):
        """Mostra tolerância gastrointestinal abaixo da consistência somente na via enteral."""
        via_enteral = str(self.seg_via.get() or "").casefold() == "enteral"
        if via_enteral:
            if not self._tne_motivos_visivel:
                self.frame_tne_motivos.pack(fill="x", padx=12, pady=(0, 4))
                self._tne_motivos_visivel = True
        elif self._tne_motivos_visivel:
            self.frame_tne_motivos.pack_forget()
            self._tne_motivos_visivel = False

    def _atualizar_campos_dieta_oral(self):
        """A consistência só fica disponível quando a via inclui alimentação oral."""
        via_atual = str(self.seg_via.get() or "").casefold()
        via_oral = "oral" in via_atual
        if via_oral and not self.somente_leitura:
            self.seg_cons.configure(state="normal")
        else:
            self.seg_cons.configure(state="disabled")
        if not via_oral:
            tinha_dado = bool(self.seg_cons.get())
            self.seg_cons.set("")
            self.reg["consistencia"] = None
            if tinha_dado:
                self._agendar_salvamento_automatico()

    def _abrir_lista_suplementos(self, _evento=None):
        """Abre o menu ao clicar no campo de texto do seletor, além da seta nativa."""
        abrir = getattr(self.cb_sup, "_open_dropdown_menu", None)
        if callable(abrir):
            abrir()
        return "break"

    def _filtrar_sup(self):
        modulo = self.cb_mod.get()
        catalogo = self._catalogo_visivel
        nomes = [s["nome"] for s in catalogo
                 if self.seg_via.get() == "Enteral" or modulo == "Todos os módulos" or s["modulo"] == modulo]
        self.cb_sup.configure(values=nomes)
        self.cb_sup.set(nomes[0] if len(nomes) == 1 else "")

    def _add_sup(self):
        nome = self.cb_sup.get()
        s = next((x for x in self._catalogo_visivel if x["nome"] == nome), None)
        if not s:
            messagebox.showinfo("Suplementos", "Escolha o suplemento na lista.", parent=self)
            return
        if any(x.get("id_suplemento") == s["id_suplemento"] for x in self._suplementos):
            messagebox.showinfo("Suplementos", "Este suplemento já foi adicionado.", parent=self)
            return
        unidade = str(s.get("emb_un") or "").strip().lower()
        if unidade not in ("ml", "g"):
            messagebox.showwarning("Suplementos", "A ficha técnica precisa informar a unidade em mL ou g.", parent=self)
            return
        novo = {
            "id_suplemento": s["id_suplemento"], "nome": s["nome"], "modulo": s.get("modulo"),
            "qtd_dia": 0.0, "unidade": unidade, "agua_ml": 0.0, "agua_separada_ml": 0.0,
            "refeicoes": [], "preparacoes": [],
            **{campo: s.get(campo) for campo in ("kcal_100", "ptn_100", "lip_100", "carb_100", "sod_100",
                "osmolaridade_ref", "unidade_osmolaridade", "dose_ref", "unidade_dose_ref",
                "volume_final_ref_ml", "agua_recomendada_ml", "fonte_osmolaridade",
                "gramas_por_medida", "rotulo_medida")},
            "ficha_observacao": s.get("observacao"),
        }
        self._dialog_preparacoes = DialogPreparacoesSuplemento(
            self, None, novo, ao_salvar=self._adicionar_sup_configurado
        )

    def _adicionar_sup_configurado(self, novo):
        """Inclui o suplemento somente após definir dose e água por refeição."""
        self._suplementos.append(novo)
        self._atualizar_sup()
        self._recalcular_oferta()

    def _rem_sup(self):
        sel = self.tree_sup.selection()
        if sel:
            del self._suplementos[int(sel[0])]
            self._atualizar_sup()
            self._recalcular_oferta()

    def _indice_sup_selecionado(self):
        sel = self.tree_sup.selection()
        if not sel:
            messagebox.showinfo("Suplementos", "Selecione um suplemento na lista.", parent=self)
            return None
        return int(sel[0])

    def _editar_preparacoes_sup(self):
        indice = self._indice_sup_selecionado()
        if indice is None:
            return
        DialogPreparacoesSuplemento(self, indice, self._suplementos[indice])

    def _substituir_sup(self):
        indice = self._indice_sup_selecionado()
        if indice is None:
            return
        DialogSubstituirSuplemento(self, indice, self._suplementos[indice])


    def _metas_para_suplementacao(self):
        """Para dieta oral livre, desconta primeiro a alimentação prevista nas fichas sem sal."""
        meta_kcal = nc.parse_num(self.e_meta_kcal.get())
        meta_ptn = nc.parse_num(self.e_meta_ptn.get())
        via, consistencia = self.seg_via.get(), self.seg_cons.get()
        chave_cache = (self.data_iso, meta_kcal, meta_ptn, via, consistencia)
        cache = getattr(self, "_cache_metas_suplementacao", None)
        if cache and cache[0] == chave_cache:
            return cache[1], cache[2]

        def concluir(kcal, proteina):
            self._cache_metas_suplementacao = (chave_cache, kcal, proteina)
            return kcal, proteina

        if via != "Oral" or consistencia != "Livre":
            self._aporte_oral_atual = None
            self.lbl_alimentacao_oral.configure(
                text="Alimentação oral por fichas: cálculo automático aplicado somente à via oral com consistência livre.")
            return concluir(meta_kcal, meta_ptn)
        if meta_kcal is None or meta_ptn is None or meta_kcal <= 0 or meta_ptn <= 0:
            self._aporte_oral_atual = None
            self.lbl_alimentacao_oral.configure(
                text="Alimentação oral: informe metas energética e proteica válidas para calcular a adequação.")
            return concluir(None, None)
        try:
            if not getattr(self, "_ga_menu_inicializado", False):
                ga.inicializar(self.ui.db)
                self._ga_menu_inicializado = True
            menu = ga.listar_preparacoes_dia(self.ui.db, self.data_iso)
            catalogo_fichas = {int(f["id_ficha"]): f for f in ga.listar_fichas(self.ui.db)}
            fichas, pendencias_fichas = [], []
            for preparacao in menu:
                id_ficha = preparacao.get("id_ficha")
                if not id_ficha:
                    pendencias_fichas.append(f"{preparacao.get('nome') or 'Preparação'} sem ficha técnica")
                    continue
                ficha = catalogo_fichas.get(int(id_ficha))
                if not ficha:
                    pendencias_fichas.append(f"{preparacao.get('nome') or 'Preparação'} com ficha ausente/inativa")
                    continue
                publico_ficha = ficha.get("publico", "revisar")
                if publico_ficha == "paciente_sem_sal":
                    # Uma porção individual de cada preparação do cardápio é a oferta por paciente.
                    fichas.append({"id_ficha": int(id_ficha), "porcoes": 1})
                elif publico_ficha == "revisar":
                    pendencias_fichas.append(f"{ficha.get('nome') or 'Ficha'} sem classificação de público")
                # Fichas funcionário/acompanhante são intencionalmente excluídas do aporte do paciente.
            if pendencias_fichas:
                self._aporte_oral_atual = None
                self.lbl_alimentacao_oral.configure(
                    text=f"Alimentação oral ({self.data_iso}): cálculo pendente. Corrija: " + "; ".join(pendencias_fichas[:5]))
                return concluir(None, None)
            if not fichas:
                self._aporte_oral_atual = None
                self.lbl_alimentacao_oral.configure(
                    text=f"Alimentação oral ({self.data_iso}): não há fichas técnicas de pacientes (sem sal) vinculadas ao cardápio. "
                         "A adequação da alimentação e o saldo para suplementação ficam pendentes.")
                return concluir(None, None)
            resultado = ga.calcular_adequacao_oral(self.ui.db, fichas, meta_kcal, meta_ptn)
            e, p = resultado["energia"], resultado["proteina"]

            def valor(chave, campo, unidade):
                v = chave.get(campo)
                return "não calculável" if v is None else f"{v:.1f} {unidade}"

            self._aporte_oral_atual = {"kcal": e["oferta_alimentacao"], "proteina": p["oferta_alimentacao"],
                                       "meta_kcal": meta_kcal, "meta_proteina": meta_ptn}
            texto = (f"Oferta prevista de alimentação oral ({self.data_iso}, fichas sem sal; uma porção por preparação): "
                     f"{valor(e, 'oferta_alimentacao', 'kcal')} ({valor(e, 'percentual_meta', '%')} da meta); "
                     f"proteína {valor(p, 'oferta_alimentacao', 'g')} ({valor(p, 'percentual_meta', '%')} da meta).")
            if any(x.get("vinculos_tbca_incompativeis") for x in resultado.get("fichas", [])):
                texto += " Há vínculo TBCA/Almoxarifado divergente; o aporte e o saldo não serão estimados."
            elif not e["completo"] or not p["completo"]:
                texto += " Há ingredientes sem composição/conversão suficiente na TBCA; o saldo correspondente não será estimado."
            self.lbl_alimentacao_oral.configure(text=texto)
            return concluir(e["meta_restante_suplementacao"], p["meta_restante_suplementacao"])
        except Exception as exc:
            self._aporte_oral_atual = None
            self.lbl_alimentacao_oral.configure(text=f"Alimentação oral: não foi possível calcular as fichas do cardápio ({exc}).")
            return concluir(None, None)

    @perf_monitor.medir_funcao()
    def _atualizar_sup(self):
        self.tree_sup.delete(*self.tree_sup.get_children())
        por_id = {s["id_suplemento"]: s for s in self._catalogo}
        peso = nc.parse_num(self.e_peso.get())
        meta_kcal, meta_ptn = self._metas_para_suplementacao()
        for i, item in enumerate(self._suplementos):
            s = {**por_id.get(item.get("id_suplemento"), {}), **item}
            qtd = (f"{_fmt(s.get('qtd_dia')).replace(',0', '')} {s.get('unidade') or ''}".strip()
                   if s.get("qtd_dia") else "Pendente")
            aporte = sc.calcular_oferta([s], peso_kg=peso, meta_kcal=meta_kcal,
                                        meta_proteina_g=meta_ptn)
            totais = aporte["totais"]
            kcal = _fmt(totais.get("kcal_100"), 1) if totais.get("kcal_100") is not None else "—"
            pct_kcal = (_fmt(aporte.get("percentual_meta_kcal"), 1) + "%"
                        if aporte.get("percentual_meta_kcal") is not None else "—")
            ptn = _fmt(totais.get("ptn_100"), 1) if totais.get("ptn_100") is not None else "—"
            pct_ptn = (_fmt(aporte.get("percentual_meta_proteina"), 1) + "%"
                       if aporte.get("percentual_meta_proteina") is not None else "—")
            self.tree_sup.insert(
                "", "end", iid=str(i),
                values=(s.get("modulo") or "", s.get("nome") or "Suplemento", qtd,
                        kcal, pct_kcal, ptn, pct_ptn))

    @perf_monitor.medir_funcao()
    def _recalcular_oferta(self):
        if not hasattr(self, "lbl_oferta"):
            return
        self._atualizar_sup()
        por_id = {s["id_suplemento"]: s for s in self._catalogo}
        itens = [{**por_id.get(item.get("id_suplemento"), {}), **item} for item in self._suplementos]
        meta_kcal_suplementar, meta_ptn_suplementar = self._metas_para_suplementacao()
        resultado = sc.calcular_oferta(
            itens, peso_kg=getattr(self, "_peso_ajustado_calculo", None),
            meta_kcal=meta_kcal_suplementar,
            meta_proteina_g=meta_ptn_suplementar,
            meta_fibras_g=nc.parse_num(self.e_meta_fibras.get()))
        t = resultado["totais"]
        partes = []
        if t["kcal_100"] is not None:
            partes.append(f"{t['kcal_100']:.1f} kcal/dia")
            if resultado["percentual_meta_kcal"] is not None:
                partes.append(f"{resultado['percentual_meta_kcal']:.1f}% " + ("do saldo energético" if self._aporte_oral_atual else "da meta energética"))
        else:
            partes.append("energia: ficha/dose pendente")
        if t["ptn_100"] is not None:
            partes.append(f"{t['ptn_100']:.1f} g proteína/dia")
            if resultado["percentual_meta_proteina"] is not None:
                partes.append(f"{resultado['percentual_meta_proteina']:.1f}% " + ("do saldo proteico" if self._aporte_oral_atual else "da meta proteica"))
            if resultado["proteina_g_kg"] is not None:
                partes.append(f"{resultado['proteina_g_kg']:.2f} g/kg")
        else:
            partes.append("proteína: ficha/dose pendente")
        if resultado["fibra_g_dia"] is not None:
            partes.append(f"{resultado['fibra_g_dia']:.1f} g fibras/dia")
            if resultado["percentual_meta_fibras"] is not None:
                partes.append(f"{resultado['percentual_meta_fibras']:.1f}% da meta de fibras")
        else:
            partes.append("fibras: total não calculável; há ficha técnica/dose pendente")
        fibras_itens = [f"{x['nome']}: {x['fibra_g']:.1f} g ({x.get('tipo_fibra') or 'tipo não informado'}"
                        + (f" — {x['descricao_fibra']}" if x.get("descricao_fibra") else "") + ")"
                        for x in resultado["itens"] if x.get("fibra_g") is not None]
        if fibras_itens:
            partes.append("fibras por produto: " + "; ".join(fibras_itens))
        pend = len(resultado["pendencias"])
        if pend:
            partes.append(f"{pend} item(ns) com dados incompletos")
        elif not itens:
            partes = ["Adicione itens com dose diária e informe as metas para calcular a participação."]
        if itens:
            custo = sc.calcular_custo_diario_com_catalogo(itens)
            if custo["custo_total_dia"] is not None:
                partes.append(
                    f"Custo referencial da suplementação: R$ {custo['custo_total_dia']:.2f}/dia"
                )
            else:
                partes.append(
                    f"Custo referencial pendente: {len(custo['pendencias'])} item(ns) sem "
                    "preço, embalagem ou procedência completa"
                )
        aguas_preparacoes = []
        diluicoes = []
        for item in itens:
            preparacoes = item.get("preparacoes") or []
            if preparacoes:
                resumo_diluicao = sc.resumir_osmolaridade_preparacoes(item)
                for prep in resumo_diluicao["preparacoes"]:
                    refeicao = prep.get("refeicao") or f"preparação {prep['numero']}"
                    agua_misturada = prep.get("agua_adicionada_ml")
                    agua_separada = prep.get("agua_separada_ml")
                    texto_misturada = (
                        f"{_fmt(agua_misturada)} mL" if agua_misturada not in (None, "")
                        else "não informada"
                    )
                    texto_separada = (
                        f"{_fmt(agua_separada)} mL" if agua_separada not in (None, "")
                        else "não informada"
                    )
                    aguas_preparacoes.append(
                        f"{item['nome']} — {refeicao}: água misturada {texto_misturada}; "
                        f"água separada {texto_separada}"
                    )
                    if prep.get("valor") is not None:
                        diluicoes.append(f"{item['nome']} — {refeicao}: {prep['valor']:.1f} mOsm/L estimados")
                    else:
                        diluicoes.append(f"{item['nome']} — {refeicao}: osmolaridade não calculável ({prep['mensagem']})")
                if resumo_diluicao.get("agua_adicionada_total_ml") is not None:
                    aguas_preparacoes.append(
                        f"{item['nome']}: total diário de água misturada "
                        f"{resumo_diluicao['agua_adicionada_total_ml']:g} mL"
                    )
                if resumo_diluicao.get("agua_separada_total_ml") is not None:
                    aguas_preparacoes.append(
                        f"{item['nome']}: total diário de água separada "
                        f"{resumo_diluicao['agua_separada_total_ml']:g} mL"
                    )
            elif item.get("osmolaridade_ref") is not None:
                diluicoes.append(f"{item['nome']}: osmolaridade final não calculável; distribua dose e água em cada refeição.")
            if item.get("agua_recomendada_ml") is not None:
                diluicoes.append(f"{item['nome']}: água recomendada pela ficha {item['agua_recomendada_ml']:g} mL")
        if aguas_preparacoes:
            partes.append("Água por preparo: " + "; ".join(aguas_preparacoes))
        if diluicoes:
            partes.append("Diluição: " + "; ".join(diluicoes))
        aporte_oral = getattr(self, "_aporte_oral_atual", None)
        if aporte_oral:
            meta_kcal_total = nc.parse_num(self.e_meta_kcal.get())
            meta_ptn_total = nc.parse_num(self.e_meta_ptn.get())
            if aporte_oral.get("kcal") is not None and t["kcal_100"] is not None and meta_kcal_total:
                total_kcal = aporte_oral["kcal"] + t["kcal_100"]
                partes.append(f"Total alimentação + suplementação: {total_kcal:.1f} kcal/dia ({total_kcal / meta_kcal_total * 100:.1f}% da meta total)")
            if aporte_oral.get("proteina") is not None and t["ptn_100"] is not None and meta_ptn_total:
                total_ptn = aporte_oral["proteina"] + t["ptn_100"]
                partes.append(f"Total alimentação + suplementação: {total_ptn:.1f} g proteína/dia ({total_ptn / meta_ptn_total * 100:.1f}% da meta total)")
        origem_meta = "do saldo após alimentação oral" if self.seg_via.get() == "Oral" and self.seg_cons.get() == "Livre" else "da meta total"
        self.lbl_oferta.configure(text="Aporte da suplementação (" + origem_meta + "): " + " · ".join(partes))

    # ----------------------------------------------------------------- paciente
    def _buscar_paciente(self):
        DialogBuscarPaciente(self.ui, self._paciente_escolhido)

    def _aplicar_historico_paciente(self, historico, campos):
        """Preenche somente campos vazios; nunca substitui informação já digitada."""
        entradas = {
            "idade_anos": "e_idade", "idade_meses": "e_meses",
            "aj_cm": "e_aj", "pp_cm": "e_pp", "pb_cm": "e_pb",
            "altura_cm": "e_altura", "peso_kg": "e_peso",
            "meta_kcal": "e_meta_kcal", "meta_kcal_fator": "e_fator_tmb",
            "meta_kcal_percentual_gordura": "e_gordura_tmb", "meta_proteina_g": "e_meta_ptn",
            "meta_fibras_g": "e_meta_fibras", "dri_semanas_gestacao": "e_dri_semanas",
            "dri_meses_posparto": "e_dri_meses_posparto",
            "fi_freq": "e_fi_freq", "fi_dias_ausente": "e_fi_dias",
        }
        for chave, atributo in entradas.items():
            if chave in campos and hasattr(self, atributo):
                _set_entry(getattr(self, atributo), historico.get(chave))
                self.reg[chave] = historico.get(chave)

        segmentados = {
            "sexo": ("seg_sexo", {"H": "Homem", "M": "Mulher"}),
            "cor": ("seg_cor", {"B": "Branco", "N": "Negro"}),
            "via": ("seg_via", {}),
            "consistencia": ("seg_cons", {}),
            "fi_estado": ("seg_fi", {"P": "Presente", "A": "Ausente"}),
        }
        for chave, (atributo, opcoes) in segmentados.items():
            valor = historico.get(chave)
            if chave in campos and valor not in (None, "") and hasattr(self, atributo):
                getattr(self, atributo).set(opcoes.get(valor, valor))
                if chave == "sexo":
                    self._sexo_mudou(self.seg_sexo.get())
                self.reg[chave] = valor

        combos = {
            "meta_kcal_metodo": ("cb_meta_kcal_metodo", {
                "manual": "Manual", "bolso": "Fórmula de bolso", "harris1919": "Harris-Benedict (1919)", "mifflin1990": "Mifflin-St Jeor (1990)", "cunningham1980": "Cunningham (1980)", "dri2023": "DRI 2023 (EER)"}),
            "tipo_dm":("cb_tipo_dm",{"tipo1":"Tipo 1","tipo2":"Tipo 2","gestacional":"Gestacional"}),
            "modalidade_drc": ("cb_modalidade_drc", {"nao_informada": "Não informado", "conservador": "Tratamento conservador", "hemodialise": "Hemodiálise", "peritoneal": "Diálise peritoneal"}),
            "dri_pal": ("cb_dri_pal", {
                "inativo": "Inativo", "pouco_ativo": "Pouco ativo", "ativo": "Ativo", "muito_ativo": "Muito ativo"}),
            "dri_condicao_reprodutiva": ("cb_dri_condicao", {
                "nao_se_aplica": "Não se aplica", "gestante": "Gestante", "lactante": "Lactante"}),
            "dri_imc_pre_gestacional": ("cb_dri_imc_pre", {
                "baixo_peso": "Baixo peso", "eutrofia": "Eutrofia", "sobrepeso": "Sobrepeso", "obesidade": "Obesidade"}),
            "dri_tipo_amamentacao": ("cb_dri_amamentacao", {
                "exclusiva": "Exclusiva", "parcial": "Parcial"}),
        }
        for chave, (atributo, opcoes) in combos.items():
            valor = historico.get(chave)
            if chave in campos and valor not in (None, "") and hasattr(self, atributo):
                getattr(self, atributo).set(opcoes.get(valor, valor))
                self.reg[chave] = valor

        if historico.get("meta_kcal_metodo"):
            self._metodo_energetico_existente = True
        elif "meta_kcal" in campos and historico.get("meta_kcal") is not None:
            # Meta legada sem método identificado deve continuar manual; não recalcular
            # silenciosamente com DRI ou fórmula de bolso ao recuperar o histórico.
            self._metodo_energetico_existente = True
            self.cb_meta_kcal_metodo.set("Manual")
            self._meta_kcal_metodo_codigo = "manual"

        for chave, atributo in (
            ("obs_sim", "t_sim"), ("obs_nao", "t_nao"),
            ("alergias_intolerancias", "t_alergias"),
        ):
            valor = historico.get(chave)
            if chave in campos and valor not in (None, "") and hasattr(self, atributo):
                widget = getattr(self, atributo)
                widget.delete("1.0", "end")
                widget.insert("1.0", str(valor))
                self.reg[chave] = valor

        if "antropometria_nao_realizada" in campos:
            nao_realizada = bool(historico.get("antropometria_nao_realizada"))
            self.var_antropometria_nao_realizada.set(1 if nao_realizada else 0)
            self.t_motivo_antropometria.configure(
                state="normal" if nao_realizada else "disabled"
            )
            self.reg["antropometria_nao_realizada"] = int(nao_realizada)

        if "motivo_antropometria_nao_realizada" in campos:
            motivo = str(historico.get("motivo_antropometria_nao_realizada") or "")
            self.t_motivo_antropometria.configure(state="normal")
            self.t_motivo_antropometria.delete("1.0", "end")
            self.t_motivo_antropometria.insert("1.0", motivo)
            if not bool(historico.get("antropometria_nao_realizada")):
                self.t_motivo_antropometria.configure(state="disabled")
            self.reg["motivo_antropometria_nao_realizada"] = motivo or None

        # Importa restrições e características dietéticas sem substituir escolhas
        # já feitas no registro atual.
        if "caracteristicas_json" in campos or any(
            item.get("campo_legado") in campos for item in self._caracteristicas_catalogo
        ):
            try:
                bruto = historico.get("caracteristicas_json") or "[]"
                codigos = set(
                    str(x).strip().casefold()
                    for x in (json.loads(bruto) if isinstance(bruto, str) else bruto or [])
                    if str(x).strip()
                )
            except (TypeError, ValueError):
                codigos = set()
            for item_carac in self._caracteristicas_catalogo:
                campo_legado = item_carac.get("campo_legado")
                marcada = (
                    bool(historico.get(campo_legado))
                    if campo_legado and campo_legado in campos
                    else item_carac["codigo"].casefold() in codigos
                )
                self.var_carac[item_carac["codigo"]].set(1 if marcada else 0)
                if campo_legado and campo_legado in campos:
                    self.reg[campo_legado] = historico.get(campo_legado)
            if "caracteristicas_json" in campos:
                self.reg["caracteristicas_json"] = historico.get("caracteristicas_json") or "[]"

        if "condicoes" in campos:
            ativas = mdb.codigos_condicoes(historico.get("condicoes"))
            for codigo, var in self.var_cond.items():
                var.set(1 if codigo in ativas else 0)
            self.reg["condicoes"] = historico.get("condicoes")

        if "avaliacao_json" in campos:
            try:
                avaliacao_salva = historico.get("avaliacao_json") or "{}"
                avaliacao_salva = (
                    json.loads(avaliacao_salva)
                    if isinstance(avaliacao_salva, str) else avaliacao_salva
                )
                dados_av = avaliacao_salva.get("dados") or {}
                dados_hidrica = avaliacao_salva.get("meta_hidrica") or {}
                if dados_av.get("edema") in avaliacao.EDEMA:
                    self.cb_av_edema.set(dados_av["edema"])
                if dados_av.get("ascite") in avaliacao.ASCITE:
                    self.cb_av_ascite.set(dados_av["ascite"])
                for nivel, cb in self.av_amputacoes.items():
                    cb.set(str((dados_av.get("amputacoes") or {}).get(nivel, 0)))
                diurese = dados_hidrica.get("diurese_24h_ml")
                if diurese is not None:
                    _set_entry(self.e_diurese_24h, diurese)
                self.reg["avaliacao_json"] = historico.get("avaliacao_json")
            except (TypeError, ValueError, KeyError):
                pass

        if "altura_origem" in campos:
            self._altura_metodo = historico.get("altura_metodo")
            origem = {"E": "Estimada", "A": "Aferida", "I": "Referida", "F": "Referida", "R": "Real (legado)"}
            if historico.get("altura_origem") and hasattr(self, "seg_alt"):
                self.seg_alt.set(origem.get(historico["altura_origem"], ""))
            self.reg["altura_origem"] = historico.get("altura_origem")
            self.reg["altura_metodo"] = historico.get("altura_metodo")
        if "peso_origem" in campos:
            self._peso_metodo = historico.get("peso_metodo")
            origem = {"E": "Estimado", "A": "Aferido", "I": "Referido", "F": "Referido", "R": "Real (legado)"}
            if historico.get("peso_origem") and hasattr(self, "seg_peso"):
                self.seg_peso.set(origem.get(historico["peso_origem"], ""))
            self.reg["peso_origem"] = historico.get("peso_origem")
            self.reg["peso_metodo"] = historico.get("peso_metodo")

        if "suplementos" in campos:
            self._suplementos = [dict(x) for x in historico.get("suplementos") or []]
            self.reg["suplementos"] = [dict(x) for x in self._suplementos]
            self._atualizar_sup()
        self._atualizar_campos_condicoes_especificas()
        self._atualizar_recomendacoes_caracteristicas()
        self._atualizar_opcoes_metodos_energeticos()
        self._recalcular()
        self._agendar_salvamento_automatico()

    def _paciente_escolhido(self, p):
        self._id_paciente = p["id_paciente"]
        self._data_nascimento = p.get("data_nascimento")
        self._vinculo_manual = True
        _set_entry(self.e_nome, p["nome"])
        sexo = nc.norm_sexo(p.get("sexo"))
        if sexo:
            self.seg_sexo.set({"H": "Homem", "M": "Mulher"}[sexo])
            self.reg["sexo"] = sexo
        cor = str(p.get("cor") or "").strip()
        if cor and hasattr(self, "seg_cor"):
            cor_ui = {"B": "Branco", "N": "Negro"}.get(cor, cor)
            self.seg_cor.set(cor_ui)
            self.reg["cor"] = cor
        nascimento = p.get("data_nascimento") or ""
        referencia = datetime.fromisoformat(self.data_iso).date()
        try:
            nasc = datetime.strptime(nascimento.strip(), "%d/%m/%Y").date()
            total_meses = (referencia.year - nasc.year) * 12 + referencia.month - nasc.month
            if referencia.day < nasc.day:
                total_meses -= 1
            if total_meses >= 0:
                anos, meses = divmod(total_meses, 12)
                _set_entry(self.e_idade, anos)
                _set_entry(self.e_meses, meses)
                # A idade calculada pela data de nascimento atual prevalece sobre
                # a idade registrada na internação anterior.
                self.reg["idade_anos"] = anos
                self.reg["idade_meses"] = meses
        except (ValueError, AttributeError):
            # Sem nascimento válido, preserva a idade que o profissional já informou.
            pass

        # Recuperação sempre pelo ID estável; nome/leito não são chaves de associação.
        try:
            anterior = mdb.ultimo_registro_paciente(
                self.ui.db, p["id_paciente"], self.data_iso,
                excluir_id_registro=self.reg.get("id_registro"),
            )
        except (sqlite3.Error, ValueError, TypeError):
            anterior = None
        if anterior:
            chaves = (
                "idade_anos", "idade_meses", "sexo", "cor", "tipo_dm", "modalidade_drc",
                "aj_cm", "pp_cm", "pb_cm", "altura_cm", "peso_kg",
                "altura_origem", "peso_origem", "antropometria_nao_realizada",
                "motivo_antropometria_nao_realizada",
                "via", "dva", "meta_kcal", "meta_kcal_metodo", "dri_pal",
                "dri_condicao_reprodutiva", "dri_semanas_gestacao", "dri_imc_pre_gestacional",
                "dri_meses_posparto", "dri_tipo_amamentacao", "meta_proteina_g",
                "meta_fibras_g", "consistencia", "dm", "has", "laxativa",
                "constipante", "drc", "itu", "caracteristicas_json", "condicoes",
                "avaliacao_json", "obs_sim", "obs_nao", "alergias_intolerancias",
                "fi_estado", "fi_freq", "fi_dias_ausente", "suplementos",
            )
            campos = {
                chave for chave in chaves
                if (
                    self.reg.get(chave) in (None, "")
                    or (chave == "suplementos" and not self.reg.get(chave))
                    or (chave == "caracteristicas_json" and self.reg.get(chave) in ("[]", []))
                )
                and anterior.get(chave) not in (None, "", [])
            }
            if campos:
                # A seleção do paciente cadastrado importa automaticamente os dados
                # clínicos mais recentes nos campos ainda vazios, sem sobrescrever
                # informações que já tenham sido digitadas nesta avaliação.
                self._aplicar_historico_paciente(anterior, campos)
        self._recalcular()
        self.focus_force()

    # -------------------------------------------------------------------- salvar
    def _atalho_salvar(self, _evento=None):
        if not self.somente_leitura:
            self._salvar()
        return "break"

    def _atalho_fechar(self,_evento=None):
        self._fechar_com_salvamento();return "break"

    def _alteracoes_na_edicao(self):
        try:atual=self._coletar(validar=False,processar_recalculo=False);inicial=getattr(self,"_estado_inicial_edicao",{})
        except (ValueError,TypeError,AttributeError,tk.TclError):return ["campos do formulário"]
        dif=[]
        def cmp(a,b,p=""):
            if isinstance(a,dict) and isinstance(b,dict):
                for k in sorted(set(a)|set(b)):cmp(a.get(k),b.get(k),f"{p}.{k}" if p else str(k))
            elif isinstance(a,(list,tuple)) and isinstance(b,(list,tuple)):
                if len(a)!=len(b):dif.append(p)
                else:
                    for i,(x,y) in enumerate(zip(a,b)):cmp(x,y,f"{p}[{i}]")
            elif a!=b:dif.append(p or "formulário")
        cmp(inicial,atual)
        labels={"nome_paciente":"nome do paciente","idade_anos":"idade","peso_kg":"peso","altura_cm":"altura","aj_cm":"AJ","pb_cm":"PB","pp_cm":"PP","imc":"IMC","tipo_dm":"tipo de diabetes","modalidade_drc":"tratamento da DRC","data_reavaliacao":"data de reavaliação","condicoes":"condições clínicas","via":"via de alimentação","consistencia":"consistência","meta_kcal":"meta energética","meta_ptn":"meta proteica"}
        nomes=[]
        for p in dif:
            k=p.rsplit(".",1)[-1].split("[",1)[0];v=labels.get(k,k.replace("_"," "))
            if v and v not in nomes:nomes.append(v)
        return nomes

    def _fechar_com_salvamento(self):
        self._cancelar_salvamento_automatico()
        dif=[] if self.somente_leitura else self._alteracoes_na_edicao()
        if dif:
            txt="\n".join("• "+v for v in dif[:12])
            if len(dif)>12:txt+=f"\n• e mais {len(dif)-12} alterações"
            if not messagebox.askyesno("Cancelar edição do leito","Foram realizadas alterações nesta edição:\n\n"+txt+"\n\nDeseja descartá-las e fechar?\nEscolha “Não” para continuar editando.",parent=self):return
        self._cancelar_recalculo_agendado();self.destroy()

    def destroy(self):
        if not getattr(self, "_finalizando_form", False):
            self._finalizando_form = True
            if getattr(self, "_resumo_after_id", None) is not None:
                try:
                    self.after_cancel(self._resumo_after_id)
                except (tk.TclError, AttributeError, ValueError):
                    pass
                self._resumo_after_id = None
            self._cancelar_salvamento_automatico()
            self._cancelar_recalculo_agendado()
            try:
                self.ui.desativar_resumo_edicao(self)
            except (AttributeError, tk.TclError):
                pass
        win = getattr(self, "_janela_modal", None)
        result = super().destroy()
        if win is not None:
            try:
                if win.winfo_exists():
                    win.grab_release()
                    win.destroy()
            except (tk.TclError, AttributeError):
                pass
        return result

    def _rolar_texto_evolucao(self, evento):
        """Rola o texto da evolução nos dois sentidos sem deslocar o formulário."""
        texto = getattr(getattr(self, "txt_evolucao_auto", None), "_textbox", None)
        if texto is None:
            return None
        numero = getattr(evento, "num", None)
        delta = getattr(evento, "delta", 0) or 0
        if numero == 4:
            direcao = -1
        elif numero == 5:
            direcao = 1
        elif delta:
            direcao = -1 if delta > 0 else 1
        else:
            return None
        try:
            inicio, fim = texto.yview()
            if (direcao < 0 and inicio <= 0.0) or (direcao > 0 and fim >= 1.0):
                return None
            unidades = max(1, abs(int(delta / 120))) if delta else 1
            texto.yview_scroll(direcao * unidades, "units")
            return "break"
        except (AttributeError, tk.TclError, TypeError, ValueError):
            return None

    def _persistir_motivos_tne(self):
        """Persiste a tolerância enteral no registro diário mesmo sem salvar rascunho PEP."""
        registro = self.reg or {}
        id_registro = registro.get("id_registro")
        if not id_registro:
            return False
        via_enteral = str(self.seg_via.get() or "").casefold() == "enteral"
        motivos = (
            [chave for chave, variavel in self.tne_vars.items() if variavel.get()]
            if via_enteral else []
        )
        dados = dict(registro.get("evolucao") or {})
        editor = getattr(self, "_editor_evolucao_embutido", None)
        if via_enteral and not motivos and editor is None:
            # Não apaga dados anteriores antes de os controles serem hidratados pelo PEP.
            motivos = list(dados.get("tne_motivos") or [])
        if dados.get("tne_motivos") == motivos:
            return True
        dados["tne_motivos"] = motivos
        try:
            mdb.salvar_dados_evolucao(self.ui.db, int(id_registro), dados)
        except (ValueError, TypeError, sqlite3.Error):
            return False
        self.reg["evolucao"] = dados
        return True

    def _dados_adicionais_evolucao_pep(self):
        """Reúne observações, conduta e equipe do PEP para a única evolução da etapa 8."""
        editor = getattr(self, "_editor_evolucao_embutido", None)
        try:
            dados = dict((self.reg or {}).get("evolucao") or {})
        except (TypeError, ValueError):
            dados = {}

        via_enteral = str(self.seg_via.get() or "").casefold() == "enteral"
        motivos_selecionados = [
            chave for chave, variavel in self.tne_vars.items() if variavel.get()
        ]
        if not via_enteral:
            dados["tne_motivos"] = []
        elif motivos_selecionados or editor is not None:
            # Com os controles carregados, uma lista vazia representa desmarcação intencional.
            dados["tne_motivos"] = motivos_selecionados
        else:
            # Antes de abrir o PEP, preserve os sintomas já salvos no registro.
            dados["tne_motivos"] = dados.get("tne_motivos") or []

        if editor is not None:
            try:
                if editor.winfo_exists():
                    for atributo, chave in (
                        ("t_observacoes", "observacoes"),
                        ("t_conduta", "conduta"),
                    ):
                        campo = getattr(editor, atributo, None)
                        if campo is not None and campo.winfo_exists():
                            dados[chave] = campo.get("1.0", "end-1c").strip()

                    equipe = list(getattr(editor, "equipe", []) or [])
                    ids_selecionados = {
                        int(mid)
                        for mid, variavel in getattr(editor, "colab_vars", {}).items()
                        if variavel.get()
                    }
                    membro_principal = getattr(editor, "membro_por_op", {}).get(
                        editor.cb_elaborador.get()
                    )
                    if membro_principal:
                        ids_selecionados.add(int(membro_principal["id_membro"]))

                    for chave, funcao in (
                        ("estagiarios", "estagiario"),
                        ("nutricionistas", "nutricionista"),
                        ("copeiras", "copeira"),
                    ):
                        dados[chave] = list(dict.fromkeys(
                            str(membro["nome"])
                            for membro in equipe
                            if int(membro["id_membro"]) in ids_selecionados
                            and membro.get("funcao") == funcao
                            and membro.get("nome")
                        ))
            except (AttributeError, KeyError, tk.TclError, TypeError, ValueError):
                # Os dados já salvos no registro continuam sendo usados se o editor
                # estiver sendo fechado/destruído durante a atualização da prévia.
                pass
        return dados

    @staticmethod
    def _complemento_textual_evolucao_pep(dados):
        """Formata apenas os textos livres/equipe do PEP, sem repetir a prévia antiga."""
        partes = []
        observacoes = str(dados.get("observacoes") or "").strip()
        conduta = str(dados.get("conduta") or "").strip()
        if observacoes:
            partes.append("Observações da Nutrição:\n" + observacoes)
        if conduta:
            partes.append("Conduta nutricional:\n" + conduta)

        equipe = []
        for chave, rotulo in (
            ("estagiarios", "Estagiário(s)"),
            ("nutricionistas", "Nutricionista(s)"),
            ("copeiras", "Equipe de copa"),
        ):
            nomes = dados.get(chave) or []
            if isinstance(nomes, str):
                nomes = [nomes]
            nomes = list(dict.fromkeys(str(nome).strip() for nome in nomes if str(nome).strip()))
            if nomes:
                equipe.append(rotulo + ": " + ", ".join(nomes))
        if equipe:
            partes.append("Equipe responsável:\n" + "; ".join(equipe))
        return "\n\n".join(partes)

    @perf_monitor.medir_funcao()
    def _atualizar_evolucao_automatica(self):
        """Atualiza a síntese final a partir dos dados do formulário, sem inventar achados."""
        if not hasattr(self, "txt_evolucao_auto"):
            return ""
        try:
            reg = self._coletar()
            condicoes = [
                nome for codigo, nome in mdb.CONDICOES
                if self.var_cond.get(codigo) is not None and self.var_cond[codigo].get()
            ]
            id_paciente = reg.get("id_paciente") or self._id_paciente
            chave_historico = (str(id_paciente or ""), self.data_iso)
            if chave_historico != self._historico_anterior_chave:
                anterior = None
                if id_paciente:
                    try:
                        data_anterior = (date.fromisoformat(self.data_iso) - timedelta(days=1)).isoformat()
                        anterior = mdb.registro_paciente_em_data(
                            self.ui.db, id_paciente, data_anterior
                        )
                    except (ValueError, sqlite3.Error):
                        anterior = None
                self._historico_anterior_cache = anterior
                self._historico_anterior_chave = chave_historico
            classificacao = str(self.lbl_class.cget("text") or "").strip().strip("()")
            registro_anterior = self._historico_anterior_cache
            administracao_real = None
            administracao_anterior_real = None
            if str(reg.get("via") or "").strip().casefold() == "enteral" and reg.get("id_paciente"):
                try:
                    registro_atual_salvo = mdb.obter_registro(
                        self.ui.db, self.data_iso, self.leito["id_leito"]
                    )
                    if registro_atual_salvo and registro_atual_salvo.get("id_registro"):
                        administracao_real = monitoramento_enteral.resumir_administracoes_dia(
                            self.ui.db, reg["id_paciente"], self.data_iso,
                            id_registro_mapa=registro_atual_salvo["id_registro"],
                        )
                    if (
                        registro_anterior
                        and str(registro_anterior.get("via") or "").strip().casefold() == "enteral"
                        and registro_anterior.get("id_registro")
                    ):
                        administracao_anterior_real = monitoramento_enteral.resumir_administracoes_dia(
                            self.ui.db, reg["id_paciente"],
                            (date.fromisoformat(self.data_iso) - timedelta(days=1)).isoformat(),
                            id_registro_mapa=registro_anterior["id_registro"],
                        )
                except (ValueError, TypeError, sqlite3.Error):
                    administracao_real = None
                    administracao_anterior_real = None
            dados_pep = self._dados_adicionais_evolucao_pep()
            texto = evolucao.gerar_evolucao_mapa(
                reg,
                data_iso=self.data_iso,
                historico_anterior=registro_anterior,
                registro_anterior=registro_anterior,
                administracao_real=administracao_real,
                administracao_anterior_real=administracao_anterior_real,
                criterio_idoso=getattr(self.ui, "criterio_idoso", None),
                leito_codigo=self.leito.get("codigo"),
                peso_corrigido=getattr(self, "_peso_ajustado_calculo", None),
                imc_class=classificacao,
                metodo_energetico=self.cb_meta_kcal_metodo.get(),
                descricao_metodo=getattr(self, "_descricao_metodo_energetico", ""),
                tne_motivos=dados_pep.get("tne_motivos"),
                condicoes_nomes=condicoes,
                caracteristicas_recomendacoes=mdb.recomendacoes_caracteristicas(
                    self.ui.db, reg
                ),
            ).replace("**", "")
            complemento_pep = self._complemento_textual_evolucao_pep(dados_pep)
            if complemento_pep:
                texto = texto.rstrip() + "\n\n" + complemento_pep
            status = "Resumo atualizado com os campos do Mapa, observações e conduta. Revise antes de copiar."
            cor = tema.SUAVE
        except (ValueError, TypeError, KeyError, sqlite3.Error) as exc:
            texto = (
                "EVOLUÇÃO PENDENTE\n\n"
                f"{exc}\n\n"
                "Preencha ou corrija os campos indicados e atualize o resumo."
            )
            status = "O resumo ainda não pode ser gerado."
            cor = tema.LARANJA_TEXTO
        except Exception as exc:
            texto = f"EVOLUÇÃO PENDENTE\n\nNão foi possível montar o resumo: {exc}"
            status = "O resumo ainda não pode ser gerado."
            cor = tema.LARANJA_TEXTO
        try:
            self.txt_evolucao_auto.configure(state="normal")
            self.txt_evolucao_auto.delete("1.0", "end")
            self.txt_evolucao_auto.insert("1.0", texto)
            self.txt_evolucao_auto.configure(state="disabled")
            self.lbl_evolucao_status.configure(text=status, text_color=cor)
        except tk.TclError:
            return texto
        return texto

    def _copiar_evolucao_automatica(self):
        texto = self._atualizar_evolucao_automatica()
        if not texto or texto.startswith("EVOLUÇÃO PENDENTE"):
            messagebox.showwarning(
                "Evolução nutricional", "Corrija os dados pendentes antes de copiar o resumo.", parent=self
            )
            return
        try:
            self.clipboard_clear()
            self.clipboard_append(texto)
            self.update_idletasks()
            self.lbl_evolucao_status.configure(
                text="Evolução copiada. Revise o conteúdo antes de inserir no prontuário.",
                text_color=VERDE_ESC,
            )
        except tk.TclError as exc:
            messagebox.showerror("Evolução nutricional", f"Não foi possível copiar o texto: {exc}", parent=self)

    def _garantir_editor_evolucao_embutida(self):
        """Abre os campos PEP de observações/conduta sem mostrar uma segunda prévia."""
        if self.somente_leitura:
            return
        editor = self._editor_evolucao_embutido
        if editor is not None:
            try:
                if editor.winfo_exists():
                    return
            except tk.TclError:
                self._editor_evolucao_embutido = None
        if not self._salvar(manter_aberto=True):
            self.lbl_editor_evolucao_status.configure(
                text="Revise os campos obrigatórios do leito antes de abrir observações e conduta.",
                text_color=tema.ERRO,
            )
            return
        registro = mdb.obter_registro(self.ui.db, self.data_iso, self.leito["id_leito"])
        if not registro or not registro.get("id_paciente"):
            self.lbl_editor_evolucao_status.configure(
                text="Vincule o paciente ao cadastro para registrar observações e conduta.",
                text_color=tema.LARANJA,
            )
            return
        self.reg = registro
        self._id_paciente = registro["id_paciente"]
        try:
            from pep_evolucao_ui import FormEvolucaoUI
            self.lbl_editor_evolucao_status.pack_forget()
            self._editor_evolucao_embutido = FormEvolucaoUI(
                self.ui,
                registro,
                self,
                container=self.frame_editor_evolucao,
                exibir_previa_evolucao=False,
                container_dieta=self.frame_detalhes_via,
                container_enteral=self.frame_sup_enteral,
                tne_vars=self.tne_vars,
            )
            self._conectar_editor_pep_ao_resumo(self._editor_evolucao_embutido)
        except Exception as erro:
            self.lbl_editor_evolucao_status.configure(
                text=f"Não foi possível abrir observações e conduta: {erro}",
                text_color=tema.ERRO,
            )
            self.lbl_editor_evolucao_status.pack(anchor="w", padx=12, pady=(0, 6))

    def _abrir_evolucao(self):
        """Compatibilidade: direciona para os campos clínicos da etapa 7."""
        if self.somente_leitura:
            return
        self._garantir_editor_evolucao_embutida()

    def _salvar(self, manter_aberto=False):
        try:
            reg = self._coletar()
        except ValueError as e:
            messagebox.showwarning("Registro", str(e), parent=self)
            return False
        nome = reg["nome_paciente"]
        if nome.strip().lower() != self._nome_original.strip().lower() and not self._vinculo_manual:
            reg["id_paciente"] = None  # nome mudou: é outro paciente nesse leito
            self._data_nascimento = None
            self._recalcular()
            reg["pediatria_oms_json"] = json.dumps(self._resultado_pediatria, ensure_ascii=False)
        if not reg["id_paciente"] and nome:
            iguais = [p for p in mdb.listar_pacientes(self.ui.db, nome) if p["nome"].strip().lower() == nome.lower()]
            if iguais:
                p = iguais[0]
                extra = f" (há {len(iguais)} cadastros com esse nome)" if len(iguais) > 1 else ""
                resp = messagebox.askyesnocancel(
                    "Paciente já cadastrado",
                    f"Já existe '{p['nome']}' no cadastro (nascimento: {p['data_nascimento'] or 'não informado'}){extra}.\n\n"
                    "Sim: vincular este registro a ele (histórico unificado)\n"
                    "Não: criar um novo cadastro\nCancelar: voltar", parent=self)
                if resp is None:
                    return False
                if resp:
                    reg["id_paciente"] = p["id_paciente"]
                    self._data_nascimento = p.get("data_nascimento")
                    self._recalcular()
                    reg["pediatria_oms_json"] = json.dumps(self._resultado_pediatria, ensure_ascii=False)
        if reg["idade_anos"] is None and reg["peso_kg"] and reg["altura_cm"]:
            if not messagebox.askyesno("Idade não informada",
                                       "Sem a idade, o IMC não será classificado. Salvar mesmo assim?", parent=self):
                return False
        try:
            mdb.salvar_registro(self.ui.db, reg, self.ui.criterio_idoso, self.ui.lms)
        except ValueError as e:
            messagebox.showwarning("Registro", str(e), parent=self)
            return False
        self.ui._recarregar()
        self.reg = mdb.obter_registro(self.ui.db, self.data_iso, self.leito["id_leito"]) or reg
        self._id_paciente = self.reg.get("id_paciente")
        self._persistir_motivos_tne()
        self._nome_original = self.reg.get("nome_paciente") or nome
        if not manter_aberto:
            self.destroy()
        else:
            self._atualizar_evolucao_automatica()
        return True

    def _dar_alta(self):
        if self.somente_leitura:
            return
        try:
            reg = self._coletar()
        except ValueError as e:
            messagebox.showwarning("Alta", str(e), parent=self)
            return
        if not reg.get("nome_paciente"):
            messagebox.showwarning("Alta", "Informe o paciente antes de registrar a alta.", parent=self)
            return
        if not messagebox.askyesno(
                "Dar alta",
                f"Registrar alta para {reg['nome_paciente']} no leito {self.leito['codigo']}?\n\n"
                "O paciente continuará no histórico, mas deixará de aparecer no mapa a partir desta data.",
                parent=self):
            return

        compilacao_docx = None
        erro_compilacao = None
        try:
            mdb.salvar_registro(self.ui.db, reg, self.ui.criterio_idoso, self.ui.lms)
            atual = mdb.obter_registro(self.ui.db, self.data_iso, self.leito["id_leito"])
            if atual and atual.get("id_paciente"):
                from condutas_documentos_docx import (
                    ErroGeracaoDocx, gerar_docx_condutas_internacao,
                )
                try:
                    compilacao_docx = gerar_docx_condutas_internacao(
                        self.ui.db, atual["id_registro"],
                    )
                except (ErroGeracaoDocx, OSError, ValueError, sqlite3.Error) as erro:
                    erro_compilacao = erro
                    if not messagebox.askyesno(
                        "Documento das condutas",
                        "Não foi possível reunir os documentos das condutas em um DOCX.\n\n"
                        f"Motivo: {erro}\n\n"
                        "Deseja concluir a alta mesmo sem o DOCX? "
                        "Escolha “Não” para cancelar a alta e corrigir os anexos.",
                        parent=self,
                    ):
                        return
            por = os.environ.get("USERNAME") or os.environ.get("USER") or "usuário local"
            quando = f"{self.data_iso} {datetime.now().strftime('%H:%M:%S')}"
            mdb.registrar_alta(self.ui.db, atual, por=por, quando=quando)
        except ValueError as e:
            messagebox.showwarning("Alta", str(e), parent=self)
            return

        caminho_docx = None
        erro_salvamento = None
        if compilacao_docx:
            try:
                from condutas_documentos_docx import salvar_docx_condutas
                app = getattr(self.ui, "app", None)
                pasta_saida = getattr(app, "pasta_condutas_alta", None)
                if callable(pasta_saida):
                    pasta_saida = pasta_saida(atual["id_paciente"])
                else:
                    pasta_saida = os.path.join(
                        os.path.dirname(os.path.abspath(self.ui.db)),
                        "arquivos_pacientes", f"paciente_{atual['id_paciente']}",
                    )
                caminho_docx = salvar_docx_condutas(
                    pasta_saida, compilacao_docx,
                    sufixo=datetime.now().strftime("%H%M%S"),
                )
            except (OSError, ValueError, sqlite3.Error) as erro:
                erro_salvamento = erro
                caminho_alternativo = filedialog.asksaveasfilename(
                    parent=self,
                    title="Salvar DOCX das condutas em outro local",
                    initialfile=compilacao_docx.get("nome_arquivo") or "Condutas_na_alta.docx",
                    defaultextension=".docx",
                    filetypes=[("Documento Word", "*.docx")],
                )
                if caminho_alternativo:
                    try:
                        from condutas_documentos_docx import salvar_docx_condutas
                        pasta_alternativa, nome_alternativo = os.path.split(caminho_alternativo)
                        copia = dict(compilacao_docx)
                        copia["nome_arquivo"] = nome_alternativo
                        caminho_docx = salvar_docx_condutas(pasta_alternativa, copia)
                    except (OSError, ValueError, sqlite3.Error) as erro:
                        erro_salvamento = erro

        caminho_docx_origem = caminho_docx
        caminho_docx_central = None
        if caminho_docx_origem:
            try:
                import exportacoes
                nome_central = "Condutas_Alta_Paciente_%s_%s.docx" % (
                    atual["id_paciente"], self.data_iso
                )
                caminho_docx_central = str(exportacoes.registrar_exportacao(
                    "Condutas de alta", nome_central, caminho_docx_origem
                ))
            except Exception as erro:
                erro_salvamento = erro

        self.ui._recarregar()
        self.destroy()
        if caminho_docx_central:
            messagebox.showinfo(
                "Alta registrada",
                "Alta registrada. O documento DOCX foi salvo na pasta Exportações.\n\n"
                f"Arquivo central:\n{caminho_docx_central}\n\n"
                f"Cópia vinculada ao paciente:\n{caminho_docx_origem}\n\n"
                "Os trechos marcados como editáveis podem ser individualizados no Word.",
                parent=getattr(self.ui, "app", None),
            )
        elif caminho_docx_origem:
            messagebox.showwarning(
                "Alta registrada; DOCX não centralizado",
                "A alta foi registrada e o DOCX está salvo na pasta do paciente, "
                "mas não foi possível copiá-lo para Exportações.\n\n"
                f"Arquivo do paciente:\n{caminho_docx_origem}\n\n"
                f"Motivo: {erro_salvamento}",
                parent=getattr(self.ui, "app", None),
            )
        elif compilacao_docx and erro_salvamento:
            messagebox.showwarning(
                "Alta registrada; DOCX não salvo",
                "A alta foi registrada, mas o DOCX gerado não pôde ser gravado. "
                "Os anexos originais e o conteúdo gerado não foram apagados.\n\n"
                f"Motivo: {erro_salvamento}",
                parent=getattr(self.ui, "app", None),
            )
        elif erro_compilacao:
            messagebox.showwarning(
                "Alta registrada sem DOCX",
                "A alta foi registrada conforme confirmado, mas o DOCX das condutas não foi gerado.\n\n"
                f"Motivo: {erro_compilacao}",
                parent=getattr(self.ui, "app", None),
            )

    def _travar(self):
        for w in self._widgets:
            try:
                w.configure(state="disabled")
            except (tk.TclError, ValueError, AttributeError):
                pass

class DialogCurvasOMS(ctk.CTkFrame):
    """Curvas OMS exibidas sobre a área esquerda, sem abrir uma nova janela."""

    def __init__(self, parent, tabela, sexo, idade_meses, peso, altura, imc):
        super().__init__(
            parent, fg_color=tema.FUNDO, corner_radius=0,
            border_width=1, border_color=tema.BORDA
        )
        self.place(relx=0, rely=0, relwidth=1, relheight=1)
        self.lift()
        self._canvas = None
        self._figura = None

        cabecalho = ctk.CTkFrame(self, fg_color="transparent")
        cabecalho.pack(fill="x", padx=12, pady=(8, 2))
        ctk.CTkLabel(
            cabecalho,
            text="CURVAS DE CRESCIMENTO OMS · 0–19 ANOS",
            font=ctk.CTkFont(size=17, weight="bold"),
            text_color=VERDE_ESC,
        ).pack(side="left", anchor="w")
        _btn(
            cabecalho, "Fechar curvas", self.destroy, 120,
            CINZA_BTN, CINZA_HOVER, 30
        ).pack(side="right")

        ctk.CTkLabel(
            self,
            text=(
                "Peso/idade está disponível somente até 10 anos. "
                "Comprimento deitado antes de 24 meses e estatura em pé a partir de 24 meses."
            ),
            text_color=tema.SUAVE, wraplength=900, justify="left"
        ).pack(fill="x", padx=12, pady=(0, 4))

        try:
            from matplotlib.figure import Figure
            from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
        except ImportError as exc:
            ctk.CTkLabel(
                self, text=f"Biblioteca de gráficos indisponível: {exc}",
                text_color=tema.ERRO
            ).pack(padx=16, pady=20)
            return

        figura = Figure(figsize=(8, 7), dpi=100)
        self._figura = figura
        eixos = figura.subplots(3, 1)
        configuracoes = (
            ("imc_idade", "IMC/idade", "IMC (kg/m²)", imc),
            ("peso_idade", "Peso/idade", "Peso (kg)", peso),
            ("estatura_idade", "Estatura/idade", "Comprimento/estatura (cm)", altura),
        )
        curvas_z = (
            ("z_menos3", "−3 DP", "--"),
            ("z_menos2", "−2 DP", ":"),
            ("z_zero", "Mediana", "-"),
            ("z_mais2", "+2 DP", ":"),
            ("z_mais3", "+3 DP", "--"),
        )
        for ax, (indicador, titulo, eixo_y, medida_paciente) in zip(eixos, configuracoes):
            ax.set_title(titulo, loc="left", fontsize=10, fontweight="bold")
            ax.set_xlabel("Idade (anos)")
            ax.set_ylabel(eixo_y)
            ax.grid(True, alpha=0.22)
            for referencia in ("oms_2006", "oms_2007"):
                pontos = tabela.curva(indicador, sexo, referencia)
                if not pontos:
                    continue
                xs = []
                for ponto in pontos:
                    x_meses = (
                        ponto["idade"] / 30.4375
                        if referencia == "oms_2006"
                        else ponto["idade"]
                    )
                    if referencia == "oms_2006" and x_meses >= 60:
                        continue
                    if referencia == "oms_2007" and x_meses < 60:
                        continue
                    limite_meses = 120 if indicador == "peso_idade" else 228
                    if referencia == "oms_2007" and x_meses > limite_meses:
                        continue
                    xs.append(x_meses / 12.0)
                for chave, rotulo, estilo in curvas_z:
                    ys = []
                    for ponto in pontos:
                        x_meses = (
                            ponto["idade"] / 30.4375
                            if referencia == "oms_2006"
                            else ponto["idade"]
                        )
                        if referencia == "oms_2006" and x_meses >= 60:
                            continue
                        if referencia == "oms_2007" and x_meses < 60:
                            continue
                        limite_meses = 120 if indicador == "peso_idade" else 228
                        if referencia == "oms_2007" and x_meses > limite_meses:
                            continue
                        ys.append(ponto[chave])
                    ax.plot(
                        xs, ys, linestyle=estilo,
                        linewidth=1.0 if chave != "z_zero" else 1.8,
                        label=rotulo if referencia == "oms_2006" else None
                    )
            limite_medida = 120 if indicador == "peso_idade" else 228
            if (
                medida_paciente is not None
                and idade_meses is not None
                and 0 <= idade_meses <= limite_medida
            ):
                ax.scatter(
                    [idade_meses / 12.0], [medida_paciente],
                    marker="o", s=42, edgecolors="black",
                    linewidths=0.6, zorder=5, label="Paciente"
                )
            elif (
                indicador == "peso_idade"
                and idade_meses is not None
                and idade_meses > 120
            ):
                ax.text(
                    0.02, 0.95, "Peso/idade não aplicável após 10 anos",
                    transform=ax.transAxes, va="top", fontsize=8
                )
            ax.set_xlim(0, 19)
            if indicador == "peso_idade":
                ax.axvline(10, linestyle="--", linewidth=0.8, alpha=0.5)

        eixos[0].legend(loc="best", ncol=6, fontsize=8)
        figura.tight_layout(pad=1.2)
        canvas = FigureCanvasTkAgg(figura, master=self)
        canvas.draw()
        self._canvas = canvas
        canvas.get_tk_widget().pack(fill="both", expand=True, padx=8, pady=(2, 8))

    def destroy(self):
        canvas = getattr(self, "_canvas", None)
        try:
            if canvas is not None:
                canvas.get_tk_widget().destroy()
        except (tk.TclError, AttributeError):
            pass
        figura = getattr(self, "_figura", None)
        if figura is not None:
            try:
                import matplotlib.pyplot as plt
                plt.close(figura)
            except (ImportError, RuntimeError, AttributeError):
                pass
        self._canvas = None
        self._figura = None
        return super().destroy()
