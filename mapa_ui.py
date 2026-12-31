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
        self.e_data = ctk.CTkEntry(linha_filtros, width=108, justify="center", height=28)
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
        it = next((linha for linha in self.linhas
                   if id_leito is not None and str(linha["leito"]["id_leito"]) == str(id_leito)), None)
        if it is None:
            it = self._selecionado()
        if not it:
            return
        titulo = f"Leito {it['leito']['codigo']} — {mdb.iso_para_br(self.data.isoformat())}"
        # A edição abre em janela modal própria. A tela de fundo permanece intacta.
        janela = ctk.CTkToplevel(self.app)
        janela.title(titulo)
        try:
            largura = max(720, min(1260, int(janela.winfo_screenwidth()) - 80))
            altura = max(600, min(900, int(janela.winfo_screenheight()) - 90))
        except (tk.TclError, TypeError, ValueError):
            largura, altura = 1000, 760
        janela.geometry(f"{largura}x{altura}+40+30")
        janela.transient(self.app)
        janela.grab_set()
        try:
            formulario = FormRegistro(self, it, janela_modal=janela)
            janela.protocol("WM_DELETE_WINDOW", formulario._fechar_com_salvamento)
            janela.bind("<Escape>", formulario._atalho_fechar, add="+")
            janela.lift()
            formulario.focus_force()
        except Exception as erro:
            try:
                janela.grab_release()
                janela.destroy()
            except tk.TclError:
                pass
            messagebox.showerror(
                "Edição do leito", f"Não foi possível abrir o formulário: {erro}",
                parent=self.app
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
            self._janela_modal = janela_modal
            self._painel_frame = None
            self._painel_externo = False
            pai = janela_modal
        elif painel_ja_aberto and self.app is not None:
            self._janela_modal = None
            self._painel_frame = getattr(self.app, "_painel_edicao_frame", None)
            self._painel_externo = self._painel_frame is not None
            pai = self._painel_frame or self.app
        elif painel_modal and self.app is not None and hasattr(self.app, "abrir_painel_modal"):
            self._janela_modal = None
            self._painel_externo = True
            self._painel_frame = self.app.abrir_painel_modal(
                titulo, lambda: None, largura=largura
            )
            pai = self._painel_frame
        else:
            self._janela_modal = None
            self._painel_externo = bool(self.app and hasattr(self.app, "abrir_painel_lateral"))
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
            ctk.CTkLabel(linha_data, text="Início da progressão (AAAA-MM-DD)", width=220, anchor="w").pack(side="left")
            self.e_data_inicio = ctk.CTkEntry(linha_data, width=130)
            data_inicio_salva = str(item.get("data_inicio_evolucao") or formulario.data_iso)[:10]
            volume_inicial_salvo = nc.parse_num(item.get("volume_inicial_ml"))
            if item.get("progressao_autorizada") and volume_inicial_salvo is not None and self.volume_anterior > volume_inicial_salvo + 0.01:
                data_inicio_salva = formulario.data_iso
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
                    datetime.strptime(data_inicio, "%Y-%m-%d")
                except ValueError:
                    messagebox.showwarning("Progressão enteral",
                        "Informe a data inicial no formato AAAA-MM-DD.", parent=self)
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
            corpo, text=f"{self.nome} · {self.data}",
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
        ctk.CTkLabel(linha, text="Entrada (AAAA-MM-DD HH:MM)", width=190, anchor="w").pack(side="left")
        self.e_inicio = ctk.CTkEntry(linha, width=190, placeholder_text="Data e hora da admissão")
        self.e_inicio.pack(side="left", padx=4)
        linha = ctk.CTkFrame(q, fg_color="transparent")
        linha.pack(fill="x", padx=10, pady=4)
        ctk.CTkLabel(linha, text="Saída/alta (AAAA-MM-DD HH:MM)", width=190, anchor="w").pack(side="left")
        self.e_fim = ctk.CTkEntry(linha, width=190, placeholder_text="Deixe vazio enquanto internado")
        self.e_fim.pack(side="left", padx=4)
        if self.permanencia:
            _set_entry(self.e_inicio, self.permanencia.get("inicio_em"))
            _set_entry(self.e_fim, self.permanencia.get("fim_em") or "")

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

class DialogAdministracaoEnteral(_Janela):
    """Registro factual da administração enteral, separado da prescrição do mapa."""

    def __init__(self, parent, db, id_paciente, id_registro_mapa=None):
        super().__init__(parent, "Administração enteral real", "760x720")
        self.db = db
        self.id_paciente = int(id_paciente)
        self.id_registro_mapa = id_registro_mapa
        self._campos = {}
        self._construir()
        self._atualizar_lista()

    def _campo(self, pai, chave, rotulo, valor="", largura=130):
        linha = ctk.CTkFrame(pai, fg_color="transparent")
        linha.pack(fill="x", padx=12, pady=3)
        ctk.CTkLabel(linha, text=rotulo, width=190, anchor="w").pack(side="left")
        e = ctk.CTkEntry(linha, width=largura)
        e.insert(0, str(valor))
        e.pack(side="left")
        self._campos[chave] = e
        return e

    def _construir(self):
        corpo = ctk.CTkScrollableFrame(self, fg_color=FUNDO)
        corpo.pack(fill="both", expand=True, padx=6, pady=6)
        ctk.CTkLabel(corpo, text="ADMINISTRAÇÃO REAL",
                     font=ctk.CTkFont(size=18, weight="bold"), text_color=VERDE_ESC).pack(
                         anchor="w", padx=12, pady=(8, 2))
        ctk.CTkLabel(corpo,
                     text="Registre o que foi efetivamente administrado. O sistema não preenche taxa, volume ou fator de gotas por estimativa.",
                     text_color=tema.SUAVE, wraplength=680, justify="left").pack(anchor="w", padx=12, pady=(0, 8))
        agora = datetime.now().replace(second=0, microsecond=0)
        self._campo(corpo, "inicio", "Início (AAAA-MM-DD HH:MM)", agora.strftime("%Y-%m-%d %H:%M"))
        self._campo(corpo, "fim", "Fim (AAAA-MM-DD HH:MM)", "", 150)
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
        self._campo(corpo, "fator", "Fator de gotas (mL/gota)", "", 120)
        ctk.CTkLabel(corpo, text="Para via gravitacional, informe o fator do equipo se quiser calcular gotas/min. Sem fator, o sistema mantém o dado como não informado.",
                     text_color=tema.SUAVE, wraplength=680, justify="left").pack(anchor="w", padx=12, pady=(0, 6))
        self._campo(corpo, "obs", "Observações", "", 300)
        acoes = ctk.CTkFrame(corpo, fg_color="transparent")
        acoes.pack(fill="x", padx=12, pady=8)
        _btn(acoes, "Salvar administração", self._salvar, 180).pack(side="left")
        _btn(acoes, "Limpar", self._limpar, 100, CINZA_BTN, CINZA_HOVER).pack(side="left", padx=8)
        _btn(acoes, "Fechar", self.destroy, 100, CINZA_BTN, CINZA_HOVER).pack(side="right")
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
        self._campos["inicio"].insert(0, datetime.now().replace(second=0, microsecond=0).strftime("%Y-%m-%d %H:%M"))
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
        messagebox.showinfo("Administração registrada", f"Administração #{adm} registrada.", parent=self)

    def _atualizar_lista(self):
        try:
            registros = monitoramento_enteral.listar_administracoes(self.db, self.id_paciente)
        except Exception as exc:
            messagebox.showerror("Administração enteral", str(exc), parent=self)
            return
        self.tabela.delete(*self.tabela.get_children())
        for r in registros[-20:][::-1]:
            gpm = monitoramento_enteral.gotas_por_minuto(r.get("taxa_ml_h"), r.get("fator_gotas_ml"))
            self.tabela.insert("", "end", values=(
                str(r.get("inicio_em",""))[:16].replace("T"," "),
                "Em andamento · pendente" if not r.get("fim_em") else str(r.get("fim_em"))[:16].replace("T"," "),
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
                  ("consultado_em", "Data de consulta da ficha (AAAA-MM-DD ou DD/MM/AAAA)", 260),
                  ("versao_ficha", "Versão/revisão da ficha", 180),
                  ("preco_fonte", "Fonte do preço (NF/fornecedor/orçamento)", 280),
                  ("preco_vigente_em", "Data de vigência do preço (AAAA-MM-DD ou DD/MM/AAAA)", 260),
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
            self.e[chave] = ctk.CTkEntry(quadro, width=larg)
            self.e[chave].grid(row=linha, column=1, sticky="w", pady=4)
            campos_texto = {"nome", "rotulo_medida", "fabricante", "apresentacao", "fonte_ficha",
                            "url_ficha", "consultado_em", "versao_ficha", "preco_fonte", "preco_vigente_em"}
            _set_entry(
                self.e[chave],
                self.sup.get(chave) if chave in campos_texto
                else _fmt(self.sup.get(chave), 2).replace(",00", "")
            )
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
        self._fechar_com_salvamento()
        return "break"

    def _alteracoes_na_edicao(self):
        """Identifica os campos alterados desde a abertura do formulário."""
        try:
            atual = self._coletar(validar=False, processar_recalculo=False)
            inicial = getattr(self, "_estado_inicial_edicao", {})
        except (ValueError, TypeError, AttributeError, tk.TclError):
            return ["campos do formulário"]
        alterados = []
        def comparar(a, b, caminho=""):
            if isinstance(a, dict) and isinstance(b, dict):
                for chave in sorted(set(a) | set(b)):
                    comparar(a.get(chave), b.get(chave), f"{caminho}.{chave}" if caminho else str(chave))
            elif isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
                if len(a) != len(b):
                    alterados.append(caminho)
                else:
                    for i, (x, y) in enumerate(zip(a, b)):
                        comparar(x, y, f"{caminho}[{i}]")
            elif a != b:
                alterados.append(caminho or "formulário")
        comparar(inicial, atual)
        nomes = {
            "nome_paciente": "nome do paciente", "idade_anos": "idade",
            "peso_kg": "peso", "altura_cm": "altura", "aj_cm": "AJ",
            "pb_cm": "PB", "pp_cm": "PP", "imc": "IMC",
            "tipo_dm": "tipo de diabetes", "modalidade_drc": "tratamento da DRC",
            "data_reavaliacao": "data de reavaliação", "condicoes": "condições clínicas",
            "via": "via de alimentação", "consistencia": "consistência",
            "meta_kcal": "meta energética", "meta_ptn": "meta proteica",
        }
        unicos = []
        for item in alterados:
            chave = item.rsplit(".", 1)[-1].split("[", 1)[0]
            rotulo = nomes.get(chave, chave.replace("_", " "))
            if rotulo and rotulo not in unicos:
                unicos.append(rotulo)
        return unicos

    def _fechar_com_salvamento(self):
        """Fecha sem salvar; exige confirmação quando existem alterações."""
        self._cancelar_salvamento_automatico()
        alteracoes = [] if self.somente_leitura else self._alteracoes_na_edicao()
        if alteracoes:
            exibidas = "\n".join(f"• {item}" for item in alteracoes[:12])
            if len(alteracoes) > 12:
                exibidas += f"\n• e mais {len(alteracoes) - 12} alterações"
            confirmar = messagebox.askyesno(
                "Cancelar edição do leito",
                "Foram realizadas alterações nesta edição:\n\n"
                f"{exibidas}\n\n"
                "Deseja descartá-las e fechar o editor?\n"
                "Escolha “Não” para continuar editando.",
                parent=self,
            )
            if not confirmar:
                return
        self._cancelar_recalculo_agendado()
        self.destroy()

    def destroy(self):
        """Fecha o formulário e a janela modal, sem alterar a tela subjacente."""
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
        janela = getattr(self, "_janela_modal", None)
        resultado = super().destroy()
        if janela is not None:
            try:
                if janela.winfo_exists():
                    janela.grab_release()
                    janela.destroy()
            except (tk.TclError, AttributeError):
                pass
        return resultado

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

    def _dados_adicionais_evolucao_pep(self):
        """Reúne observações, conduta e equipe do PEP para a única evolução da etapa 8."""
        editor = getattr(self, "_editor_evolucao_embutido", None)
        try:
            dados = dict((self.reg or {}).get("evolucao") or {})
        except (TypeError, ValueError):
            dados = {}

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
                    def _id_formula_enteral(registro_formula):
                        formulas = [
                            item for item in (registro_formula.get("suplementos") or [])
                            if str(item.get("unidade") or "").strip().casefold() == "ml"
                            and item.get("qtd_dia") not in (None, "")
                        ]
                        return formulas[0].get("id_suplemento") if len(formulas) == 1 else None
                    if registro_atual_salvo and registro_atual_salvo.get("id_registro"):
                        formula_atual = _id_formula_enteral(reg)
                        formula_salva = _id_formula_enteral(registro_atual_salvo)
                        if formula_atual not in (None, "") and str(formula_atual) == str(formula_salva):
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
                condicoes_nomes=condicoes,
                caracteristicas_recomendacoes=mdb.recomendacoes_caracteristicas(
                    self.ui.db, reg
                ),
            ).replace("**", "")
            dados_pep = self._dados_adicionais_evolucao_pep()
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
