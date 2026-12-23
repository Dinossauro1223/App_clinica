"""Navegação v4: barra lateral compacta/expansível e pilha de páginas laterais."""
from collections import OrderedDict
import tkinter as tk
from tkinter import ttk

import customtkinter as ctk
import tema
import ui_motion


class BarraLateral(ctk.CTkFrame):
    """Barra de 58 px que expande sobre o conteúdo até 250 px, com rolagem própria."""

    RECOLHIDA = 58
    EXPANDIDA = 250

    def __init__(self, app, secoes, config, rodape="", persistir=True, referencias_comando=None):
        super().__init__(app, width=self.RECOLHIDA, corner_radius=0, fg_color=tema.VERDE_ESC,
                         border_width=0)
        self.app = app
        self.rodape = rodape
        self.referencias_comando = referencias_comando
        try:
            if persistir:
                from configuracoes_ui import _ler as _ler_preferencias, _salvar as _salvar_preferencias
                self._ler_preferencias = _ler_preferencias
                self._salvar_preferencias = _salvar_preferencias
                self.fixa = bool(_ler_preferencias().get("barra_fixa", False))
            else:
                self._ler_preferencias = lambda: {}
                self._salvar_preferencias = lambda _dados: False
                self.fixa = False
        except Exception:
            self._ler_preferencias = lambda: {}
            self._salvar_preferencias = lambda _dados: False
            self.fixa = False
        self.aberta = False
        self.ativo = None
        self.itens = {}
        self.titulos = []
        self._fora = 0
        self.pack_propagate(False)
        self.place(x=0, y=0, relheight=1.0)

        topo = ctk.CTkFrame(self, fg_color="transparent", height=52)
        topo.pack(fill="x")
        topo.pack_propagate(False)
        self.btn_toggle = ctk.CTkButton(
            topo, text="☰", width=38, height=35, corner_radius=10,
            fg_color="transparent", hover_color=tema.VERDE_HOVER,
            text_color=tema.TEXTO_INVERTIDO, font=tema.fonte(18, "bold"), command=self.alternar
        )
        self.btn_toggle.pack(side="left", padx=8, pady=6)
        self.lbl_titulo = ctk.CTkLabel(
            topo, text="", font=tema.fonte(15, "bold"), text_color=tema.TEXTO_INVERTIDO
        )
        self.lbl_titulo.pack(side="left", padx=4)

        rod = ctk.CTkFrame(self, fg_color="transparent")
        rod.pack(side="bottom", fill="x")
        # Créditos e acesso às referências permanecem lado a lado no rodapé.
        self.rodape_linha = ctk.CTkFrame(rod, fg_color="transparent")
        self.rodape_linha.pack(side="bottom", fill="x", padx=4, pady=(1, 6))
        self.lbl_rodape = ctk.CTkLabel(
            self.rodape_linha, text="", font=tema.fonte(9),
            text_color=tema.TEXTO_INVERTIDO, justify="left", anchor="w", wraplength=105
        )
        self.lbl_rodape.pack(side="left", fill="x", expand=True, padx=(4, 2))
        if callable(self.referencias_comando):
            self.btn_referencias = ctk.CTkButton(
                self.rodape_linha, text="📚 Referências", width=112, anchor="center", height=32,
                corner_radius=9, fg_color="transparent", hover_color=tema.VERDE_HOVER,
                text_color=tema.TEXTO_INVERTIDO, font=tema.fonte(10, "bold"),
                command=self.referencias_comando,
            )
            self.btn_referencias.pack(side="right", padx=(2, 4))
        self._adicionar_item(rod, *config, rodape=True)

        self.rolagem = ctk.CTkScrollableFrame(
            self, fg_color="transparent", scrollbar_button_color=tema.VERDE_HOVER,
            scrollbar_button_hover_color=tema.VERDE
        )
        self.rolagem.pack(fill="both", expand=True)
        # O scrollbar ocupa 16 px mesmo quando a barra tem apenas 58 px.
        # Recolhido, ele desloca visualmente os ícones para a esquerda; ocultá-lo
        # devolve toda a largura ao conteúdo. A rolagem pelo mouse continua ativa.
        self._scrollbar_grid = {}
        barra_rolagem = getattr(self.rolagem, "_scrollbar", None)
        if barra_rolagem is not None:
            try:
                self._scrollbar_grid = barra_rolagem.grid_info()
            except tk.TclError:
                self._scrollbar_grid = {}
        for nome, itens in secoes:
            lbl = ctk.CTkLabel(
                self.rolagem, text=nome, font=tema.fonte(9, "bold"),
                text_color=tema.TEXTO_INVERTIDO, anchor="w"
            )
            lbl.pack(fill="x", padx=13, pady=(9, 3))
            self.titulos.append((lbl, nome))
            for item in itens:
                self._adicionar_item(self.rolagem, *item)
        self._largura_coluna_atual = self.EXPANDIDA if self.fixa else self.RECOLHIDA
        app.grid_columnconfigure(0, minsize=self._largura_coluna_atual)
        self.configure(width=self.EXPANDIDA if self.fixa else self.RECOLHIDA)
        app.bind("<Control-b>", self.alternar, add="+")
        app.bind("<apostrophe>", self._atalho_apostrofo, add="+")
        self._rotular(self.fixa)
        self.after(150, self._vigiar)

    def _adicionar_item(self, pai, icone, texto, comando, rodape=False):
        linha = ctk.CTkFrame(pai, fg_color="transparent", height=36)
        linha.pack(fill="x", padx=5, pady=1)
        linha.pack_propagate(False)
        marca = ctk.CTkFrame(linha, width=4, height=33, corner_radius=3, fg_color="transparent")
        marca.place(x=0, y=0, relheight=1.0)
        botao = ctk.CTkButton(
            linha, text=icone, anchor="center", height=34, corner_radius=8,
            fg_color="transparent", hover_color=tema.VERDE_HOVER,
            text_color=tema.TEXTO_INVERTIDO, font=tema.fonte(15),
            command=lambda: (self.marcar(texto), comando())
        )
        botao.pack(side="left", fill="x", expand=True)
        self.itens[texto] = (marca, botao, icone)
        if rodape:
            self._item_config = texto

    def _widgets_rotulos(self):
        widgets = [botao for _texto, (_marca, botao, _icone) in self.itens.items()]
        widgets.extend(lbl for lbl, _nome in self.titulos)
        widgets.extend((self.lbl_titulo, self.lbl_rodape))
        if hasattr(self, "btn_referencias"):
            widgets.append(self.btn_referencias)
        return widgets

    def _configurar_rotulos(self, aberta, cor_texto=None):
        for texto, (_marca, botao, icone) in self.itens.items():
            selecionado = texto == getattr(self, "ativo", None)
            opcoes = {
                "text": f"  {icone}    {texto}" if aberta else icone,
                "anchor": "w" if aberta else "center",
                "fg_color": tema.VERDE_HOVER if selecionado else "transparent",
                "font": tema.fonte(12 if aberta else 16, "bold" if selecionado else "normal"),
            }
            if cor_texto is not None:
                opcoes["text_color"] = cor_texto
            botao.configure(**opcoes)
        for lbl, nome in self.titulos:
            opcoes = {
                "text": nome if aberta else "•",
                "anchor": "w" if aberta else "center",
            }
            if cor_texto is not None:
                opcoes["text_color"] = cor_texto
            lbl.configure(**opcoes)
        opcoes_titulo = {"text": "NutriLab" if aberta else ""}
        opcoes_rodape = {"text": self.rodape if aberta else "©"}
        if cor_texto is not None:
            opcoes_titulo["text_color"] = cor_texto
            opcoes_rodape["text_color"] = cor_texto
        self.lbl_titulo.configure(**opcoes_titulo)
        self.lbl_rodape.configure(**opcoes_rodape)
        if hasattr(self, "btn_referencias"):
            opcoes_referencias = {
                "text": "📚 Referências" if aberta else "📚",
                "width": 108 if aberta else 34,
                "anchor": "center",
            }
            if cor_texto is not None:
                opcoes_referencias["text_color"] = cor_texto
            self.btn_referencias.configure(**opcoes_referencias)
            self.lbl_rodape.configure(wraplength=105 if aberta else 16)

    def _animar_cor_rotulos(self, cor_final, ao_final=None):
        widgets = self._widgets_rotulos()
        if not widgets:
            if callable(ao_final):
                ao_final()
            return
        cor_fundo = tema.cor_atual(tema.VERDE_ESC)

        def animar(widget, callback=None):
            try:
                cor_inicio = widget.cget("text_color")
                if isinstance(cor_inicio, (tuple, list)):
                    cor_inicio = tema.cor_atual(cor_inicio)
            except (tk.TclError, AttributeError):
                cor_inicio = cor_fundo if cor_final != cor_fundo else tema.cor_atual(tema.TEXTO_INVERTIDO)
            ui_motion.animar_cor_texto(
                widget, cor_inicio, cor_final,
                duracao_ms=170, passos=11, ao_final=callback
            )

        for indice, widget in enumerate(widgets):
            finaliza = ao_final if indice == len(widgets) - 1 else None
            animar(widget, finaliza)

    def _rotular(self, aberta, animar=False):
        aberta = bool(aberta)
        self.aberta = aberta
        self._rotulos_abertos = aberta
        cor_texto = tema.cor_atual(tema.TEXTO_INVERTIDO)
        cor_fundo = tema.cor_atual(tema.VERDE_ESC)

        barra_rolagem = getattr(getattr(self, "rolagem", None), "_scrollbar", None)
        if barra_rolagem is not None:
            try:
                if aberta:
                    # grid_remove() preserva a configuração original do Tk.
                    # Rechamar grid() sem parâmetros restaura essa configuração
                    # de forma portável; reaplicar o dicionário retornado por
                    # grid_info() pode falhar entre plataformas por incluir
                    # opções internas como "in".
                    if self._scrollbar_grid:
                        barra_rolagem.grid()
                else:
                    barra_rolagem.grid_remove()
            except tk.TclError:
                # Fallback explícito para versões de CustomTkinter nas quais
                # a configuração removida não seja restaurada automaticamente.
                if aberta and self._scrollbar_grid:
                    try:
                        barra_rolagem.grid(row=0, column=1, sticky="ns")
                    except tk.TclError:
                        pass

        if aberta:
            existe_fade_em_andamento = any(
                getattr(widget, "_nutrilab_animacao_cor_texto", None)
                for widget in self._widgets_rotulos()
            )
            self._configurar_rotulos(
                True, None if animar and existe_fade_em_andamento
                else cor_fundo if animar else cor_texto
            )
            if animar:
                self._animar_cor_rotulos(cor_texto)
        elif animar:
            # Mantém os nomes enquanto desaparecem gradualmente; só depois
            # substitui os textos pelos ícones do modo recolhido.
            def finalizar_recolhimento():
                self._configurar_rotulos(False, cor_texto)

            self._animar_cor_rotulos(cor_fundo, ao_final=finalizar_recolhimento)
        else:
            self._configurar_rotulos(False, cor_texto)

    def _abrir(self, aberta):
        aberta = bool(aberta)
        largura_alvo = self.EXPANDIDA if aberta else self.RECOLHIDA
        try:
            largura_atual = max(1, int(float(self.cget("width"))))
        except (tk.TclError, TypeError, ValueError):
            largura_atual = self.RECOLHIDA

        self.aberta = aberta
        self.lift()
        limite_rotulos = round(
            self.RECOLHIDA + (self.EXPANDIDA - self.RECOLHIDA) * 0.52
        )

        def atualizar_largura(largura):
            rotulos_abertos = bool(getattr(self, "_rotulos_abertos", False))
            if aberta and largura >= limite_rotulos and not rotulos_abertos:
                self._rotular(True, animar=True)
            elif not aberta and largura <= limite_rotulos and rotulos_abertos:
                self._rotular(False, animar=True)

        if largura_atual == largura_alvo:
            self.configure(width=largura_alvo)
            self._rotular(aberta)
            return
        ui_motion.animar_largura(
            self,
            largura_atual,
            largura_alvo,
            duracao_ms=320,
            passos=20,
            ao_atualizar=atualizar_largura,
            curva="ease_in_out_cubic",
        )
        self.lift()

    def _vigiar(self):
        try:
            if not self.fixa:
                px, py = self.winfo_pointerxy()
                x0, y0 = self.winfo_rootx(), self.winfo_rooty()
                dentro = x0 <= px <= x0 + self.winfo_width() and y0 <= py <= y0 + self.winfo_height()
                if dentro:
                    self._fora = 0
                    if not self.aberta:
                        self._abrir(True)
                elif self.aberta:
                    self._fora += 1
                    if self._fora >= 2:
                        self._abrir(False)
            self.after(120, self._vigiar)
        except tk.TclError:
            pass

    def definir_fixa(self, fixa):
        self.fixa = bool(fixa)
        try:
            preferencias = self._ler_preferencias()
            preferencias["barra_fixa"] = self.fixa
            self._salvar_preferencias(preferencias)
        except Exception:
            pass
        # A coluna anima em paralelo, separada da largura visual da barra. Assim,
        # ao desafixar, a barra ainda pode acompanhar o mouse sem bloquear o conteúdo.
        largura_alvo = self.EXPANDIDA if self.fixa else self.RECOLHIDA
        ui_motion.animar_coluna_grade(
            self.app,
            0,
            getattr(self, "_largura_coluna_atual", self.RECOLHIDA),
            largura_alvo,
            duracao_ms=320,
            passos=20,
            ao_atualizar=lambda largura: setattr(self, "_largura_coluna_atual", largura),
        )
        self._abrir(self.fixa)

    def alternar(self, _evento=None):
        self.definir_fixa(not self.fixa)
        return "break"

    def _atalho_apostrofo(self, _evento=None):
        try:
            foco = self.app.focus_get()
            if foco is not None and foco.winfo_class() in {"Entry", "Text", "TEntry", "TCombobox"}:
                return None
        except tk.TclError:
            return None
        return self.alternar()

    def marcar(self, texto):
        self.ativo = texto
        for nome, (marca, botao, _icone) in self.itens.items():
            ativo = nome == texto
            marca.configure(fg_color=tema.LARANJA if ativo else "transparent")
            botao.configure(
                fg_color=tema.VERDE_HOVER if ativo else "transparent",
                text_color=tema.TEXTO_INVERTIDO
            )


class PilhaAbasLaterais(ctk.CTkFrame):
    """Mantém uma pequena cache LRU de páginas para evitar reconstruções repetidas."""

    MAX_PAGINAS_CACHE = 4

    def __init__(self, master):
        super().__init__(master, fg_color="transparent", corner_radius=0)
        self._conteudo = ctk.CTkFrame(self, fg_color=tema.FUNDO, corner_radius=8)
        self._conteudo.pack(fill="both", expand=True)
        self._base = ctk.CTkFrame(self._conteudo, fg_color="transparent")
        self._base.pack(fill="both", expand=True)
        self._ativa = self._base
        self._titulo = ""
        self._paginas = OrderedDict()
        self._ultima_pagina_criada = False

    @property
    def pagina_atual(self):
        return self._ativa

    @property
    def quantidade(self):
        return int(self._ativa is not self._base)

    @property
    def ultima_pagina_criada(self):
        """Indica se abrir() precisou montar uma página ou reutilizou uma existente."""
        return bool(self._ultima_pagina_criada)

    @staticmethod
    def _widget_existe(widget):
        try:
            return widget is not None and bool(widget.winfo_exists())
        except (AttributeError, tk.TclError):
            return False

    @staticmethod
    def _notificar_ocultacao(pagina):
        callback = getattr(pagina, "_nutrilab_ao_ocultar", None)
        if callable(callback):
            try:
                callback()
            except Exception:
                pass

    @staticmethod
    def _notificar_descarte(pagina):
        callback = getattr(pagina, "_nutrilab_ao_descartar", None)
        if callable(callback):
            try:
                callback()
            except Exception:
                pass
        for atributo in (
            "_nutrilab_ao_reativar", "_nutrilab_ao_ocultar",
            "_nutrilab_ao_descartar",
        ):
            try:
                setattr(pagina, atributo, None)
            except Exception:
                pass

    def _destruir_pagina(self, pagina, *, notificar_ocultacao=False):
        if not self._widget_existe(pagina):
            return
        if notificar_ocultacao:
            self._notificar_ocultacao(pagina)
        self._notificar_descarte(pagina)
        try:
            pagina._fechando_painel = True
        except Exception:
            pass
        try:
            pagina.destroy()
        except tk.TclError:
            pass

    def _ocultar_pagina_ativa(self):
        anterior = self._ativa
        if anterior is self._base:
            return
        self._notificar_ocultacao(anterior)
        try:
            anterior.pack_forget()
        except tk.TclError:
            pass
        if not getattr(anterior, "_nutrilab_cacheada", False):
            self._destruir_pagina(anterior)

    def _limitar_cache(self):
        while len(self._paginas) > self.MAX_PAGINAS_CACHE:
            chave, antiga = self._paginas.popitem(last=False)
            if antiga is self._ativa:
                self._paginas[chave] = antiga
                continue
            self._destruir_pagina(antiga)

    def abrir(self, titulo, *, cache=True):
        """Abre página existente quando possível; telas contextuais podem ser descartáveis."""
        self._ocultar_pagina_ativa()
        chave = str(titulo)
        frame = self._paginas.get(chave) if cache else None
        criada = not self._widget_existe(frame)

        if criada:
            frame = ctk.CTkFrame(self._conteudo, fg_color="transparent")
            frame._nutrilab_cacheada = bool(cache)
            frame._nutrilab_chave_cache = chave if cache else None
            frame._nutrilab_ao_reativar = None
            frame._nutrilab_ao_ocultar = None
            frame._nutrilab_ao_descartar = None
            if cache:
                self._paginas[chave] = frame
        else:
            self._paginas.move_to_end(chave)

        frame.pack(fill="both", expand=True)
        self._ativa = frame
        self._titulo = chave
        self._ultima_pagina_criada = criada
        if cache:
            self._limitar_cache()
        return frame

    def registrar_ciclo_vida(
        self, titulo, *, ao_reativar=None, ao_ocultar=None, ao_descartar=None
    ):
        """Registra atualização, pausa e descarte sem remontar os widgets."""
        frame = self._paginas.get(str(titulo))
        if not self._widget_existe(frame):
            return False
        frame._nutrilab_ao_reativar = ao_reativar
        frame._nutrilab_ao_ocultar = ao_ocultar
        frame._nutrilab_ao_descartar = ao_descartar
        return True

    def reativar_pagina_atual(self):
        """Atualiza dados explicitamente registrados e preserva o estado visual."""
        if self._ativa is self._base:
            return False
        callback = getattr(self._ativa, "_nutrilab_ao_reativar", None)
        if callable(callback):
            callback()
        return True

    def selecionar(self, _aba):
        """Compatibilidade: não há páginas secundárias para selecionar."""
        return self._ativa

    def fechar(self, frame):
        if frame is not self._ativa or frame is self._base:
            return self._ativa
        chave = getattr(frame, "_nutrilab_chave_cache", None)
        if chave is not None and self._paginas.get(chave) is frame:
            self._paginas.pop(chave, None)
        self._destruir_pagina(frame, notificar_ocultacao=True)
        self._ativa = self._base
        self._base.pack(fill="both", expand=True)
        self._titulo = ""
        return self._ativa

    def fechar_ultima(self):
        if self._ativa is self._base:
            return self._base
        return self.fechar(self._ativa)

    def limpar(self):
        """Descarta todas as páginas e limpa seus recursos vinculados."""
        ativa = self._ativa
        if ativa is not self._base:
            self._notificar_ocultacao(ativa)
            try:
                ativa.pack_forget()
            except tk.TclError:
                pass

        paginas = tuple(self._paginas.values())
        self._paginas.clear()
        for pagina in paginas:
            self._destruir_pagina(
                pagina, notificar_ocultacao=(pagina is ativa)
            )

        if ativa is not self._base and not getattr(
            ativa, "_nutrilab_cacheada", False
        ):
            self._destruir_pagina(ativa)

        for filho in self._base.winfo_children():
            try:
                filho.destroy()
            except tk.TclError:
                pass
        self._ativa = self._base
        self._base.pack(fill="both", expand=True)
        self._titulo = ""
        self._ultima_pagina_criada = False
        return self._base
