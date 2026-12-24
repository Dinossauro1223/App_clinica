"""Navegação lateral em Canvas e pilha de páginas laterais."""
from collections import OrderedDict
import tkinter as tk

import customtkinter as ctk
import tema


class BarraLateral(ctk.CTkFrame):
    """Barra compacta de 58 px que expande até 250 px sem recriar widgets."""

    RECOLHIDA = 58
    EXPANDIDA = 250
    DURACAO_ABERTURA_MS = 160
    PASSOS_ABERTURA = 10

    def __init__(
        self, app, secoes, config, rodape="", persistir=True,
        referencias_comando=None
    ):
        self.cor_fundo = tema.cor_atual(tema.VERDE_ESC)
        self.cor_texto = tema.cor_atual(tema.TEXTO_INVERTIDO)
        self.cor_hover = tema.cor_atual(tema.VERDE_HOVER)
        self.cor_ativo = tema.cor_atual(tema.LARANJA)
        super().__init__(
            app, width=self.RECOLHIDA, fg_color=self.cor_fundo,
            corner_radius=0, border_width=0
        )

        self.app = app
        self.rodape = rodape
        self.referencias_comando = referencias_comando
        self.aberta = False
        self.ativo = None
        self.fixa = False
        self.itens = {}
        self.titulos = []
        self._fora = 0
        self._hover_item = None
        self._animacao_largura_id = None
        self._animacao_alvo = None
        self._vigia_id = None
        self._largura_coluna_atual = self.RECOLHIDA
        self._rotulos_abertos = False
        self._itens_secoes = []
        self._item_config = None
        # Identificadores persistentes: os Canvas são montados uma vez e depois
        # apenas recebem novos posicionamentos e propriedades.
        self._topo_itens_canvas = {}
        self._menu_itens_canvas = []
        self._rodape_itens_canvas = {}
        self._coluna_em_animacao = False

        try:
            if persistir:
                from configuracoes_ui import (
                    _ler as _ler_preferencias,
                    _salvar as _salvar_preferencias,
                )
                self._ler_preferencias = _ler_preferencias
                self._salvar_preferencias = _salvar_preferencias
                self.fixa = bool(_ler_preferencias().get("barra_fixa", False))
            else:
                self._ler_preferencias = lambda: {}
                self._salvar_preferencias = lambda _dados: False
        except Exception:
            self._ler_preferencias = lambda: {}
            self._salvar_preferencias = lambda _dados: False

        self.pack_propagate(False)
        self.place(x=0, y=0, relheight=1.0)

        self.topo = tk.Canvas(
            self, height=52, bg=self.cor_fundo, bd=0,
            highlightthickness=0
        )
        self.topo.pack(side="top", fill="x")

        area_menu = ctk.CTkFrame(
            self, fg_color=self.cor_fundo, corner_radius=0, border_width=0
        )
        area_menu.pack(side="top", fill="both", expand=True)
        area_menu.grid_rowconfigure(0, weight=1)
        area_menu.grid_columnconfigure(0, weight=1)

        self.canvas = tk.Canvas(
            area_menu, bg=self.cor_fundo, bd=0, highlightthickness=0,
            yscrollincrement=36
        )
        self.scrollbar = tk.Scrollbar(
            area_menu, orient="vertical", command=self.canvas.yview,
            bg=self.cor_fundo, troughcolor=self.cor_fundo,
            activebackground=self.cor_hover, highlightthickness=0,
            relief="flat", bd=0, width=12
        )
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.scrollbar.grid(row=0, column=1, sticky="ns")
        # Compatibilidade com integrações que consultam a barra de rolagem.
        area_menu._scrollbar = self.scrollbar
        self.rolagem = area_menu

        self.rodape_canvas = tk.Canvas(
            self, height=88, bg=self.cor_fundo, bd=0,
            highlightthickness=0
        )
        self.rodape_canvas.pack(side="bottom", fill="x")

        for titulo, itens in secoes:
            self.titulos.append((None, titulo))
            grupo = []
            for icone, texto, comando in itens:
                item = {"icone": icone, "texto": texto, "comando": comando}
                grupo.append(item)
                self.itens[texto] = (None, None, icone)
            self._itens_secoes.append((titulo, grupo))

        icone_config, texto_config, comando_config = config
        self._item_config = {
            "icone": icone_config,
            "texto": texto_config,
            "comando": comando_config,
        }
        self.itens[texto_config] = (None, None, icone_config)

        self.topo.bind("<Button-1>", self._clique_topo)
        self.topo.bind("<Motion>", self._mover_topo)
        self.canvas.bind("<Button-1>", self._clique_menu)
        self.canvas.bind("<Motion>", self._mover_menu)
        self.canvas.bind("<Leave>", self._sair_menu)
        self.canvas.bind("<MouseWheel>", self._rolar)
        self.canvas.bind("<Button-4>", self._rolar)
        self.canvas.bind("<Button-5>", self._rolar)
        self.rodape_canvas.bind("<Button-1>", self._clique_rodape)
        self.rodape_canvas.bind("<Motion>", self._mover_rodape)
        self.rodape_canvas.bind("<Leave>", self._sair_rodape)
        self.topo.bind("<Configure>", lambda _evento: self._desenhar_topo())
        self.canvas.bind("<Configure>", lambda _evento: self._desenhar_menu())
        self.rodape_canvas.bind(
            "<Configure>", lambda _evento: self._desenhar_rodape()
        )

        largura_inicial = self.EXPANDIDA if self.fixa else self.RECOLHIDA
        self.aberta = bool(self.fixa)
        self.configure(width=largura_inicial)
        self.app.grid_columnconfigure(0, minsize=largura_inicial)
        self._largura_coluna_atual = largura_inicial
        self._rotular(self.fixa)
        self.app.bind("<Control-b>", self.alternar, add="+")
        self.app.bind("<apostrophe>", self._atalho_apostrofo, add="+")
        self._vigia_id = self.after(150, self._vigiar)

    @staticmethod
    def _texto_item(icone, texto, aberta):
        return f"{icone}    {texto}" if aberta else str(icone)

    @staticmethod
    def _calcular_largura(inicio, fim, progresso):
        """Curva ease-out de baixa latência, contínua no início e na chegada."""
        t = max(0.0, min(1.0, float(progresso)))
        suave = 1.0 - (1.0 - t) ** 3
        return round(float(inicio) + (float(fim) - float(inicio)) * suave)

    @staticmethod
    def _coordenadas_arredondado(x1, y1, x2, y2, raio):
        raio = max(1, min(int(raio), int((x2 - x1) / 2), int((y2 - y1) / 2)))
        return [
            x1 + raio, y1, x2 - raio, y1,
            x2, y1, x2, y1 + raio,
            x2, y2 - raio, x2, y2,
            x2 - raio, y2, x1 + raio, y2,
            x1, y2, x1, y2 - raio,
            x1, y1 + raio, x1, y1,
        ]

    @staticmethod
    def _arredondado(canvas, x1, y1, x2, y2, raio, **opcoes):
        return canvas.create_polygon(
            BarraLateral._coordenadas_arredondado(x1, y1, x2, y2, raio),
            smooth=True, splinesteps=16, **opcoes
        )

    def _cor_item(self, texto):
        if texto == self.ativo or texto == self._hover_item:
            return self.cor_hover
        return self.cor_fundo

    def _desenhar_topo(self):
        """Atualiza os mesmos itens do cabeçalho; nunca limpa e recria o Canvas."""
        if not self.winfo_exists():
            return
        largura = max(1, self.topo.winfo_width())
        itens = self._topo_itens_canvas
        if not itens:
            itens["fundo"] = self.topo.create_rectangle(
                0, 0, largura, 52, fill=self.cor_fundo, outline=""
            )
            itens["botao_fundo"] = self._arredondado(
                self.topo, 7, 7, 47, 45, 10,
                fill=self.cor_fundo, outline=""
            )
            itens["botao"] = self.topo.create_text(
                27, 26, text="☰", fill=self.cor_texto,
                font=("Segoe UI", 18, "bold"), tags=("toggle",)
            )
            itens["titulo"] = self.topo.create_text(
                62, 26, text="", anchor="w",
                fill=self.cor_texto, font=("Segoe UI", 15, "bold")
            )

        self.topo.coords(itens["fundo"], 0, 0, largura, 52)
        self.topo.itemconfigure(itens["fundo"], fill=self.cor_fundo)
        self.topo.coords(
            itens["botao_fundo"],
            *self._coordenadas_arredondado(7, 7, 47, 45, 10)
        )
        self.topo.itemconfigure(
            itens["botao_fundo"],
            fill=self.cor_hover if self._hover_item == "__toggle__"
            else self.cor_fundo,
        )
        self.topo.coords(itens["botao"], 27, 26)
        self.topo.itemconfigure(itens["botao"], fill=self.cor_texto)
        self.topo.coords(itens["titulo"], 62, 26)
        self.topo.itemconfigure(
            itens["titulo"],
            text="NutriLab" if self._rotulos_abertos else "",
            state="normal" if self._rotulos_abertos else "hidden",
            fill=self.cor_texto,
        )

    def _desenhar_menu(self):
        """Reposiciona itens gráficos persistentes em vez de apagar toda a cena."""
        if not self.winfo_exists():
            return
        largura = max(1, self.canvas.winfo_width())
        try:
            posicao_scroll = self.canvas.yview()[0]
        except (tk.TclError, IndexError):
            posicao_scroll = 0.0

        if not self._menu_itens_canvas:
            for indice_secao, (titulo, itens_secao) in enumerate(self._itens_secoes):
                secao = {
                    "titulo": self.canvas.create_text(
                        0, 0, text="", anchor="w",
                        fill=self.cor_texto, font=("Segoe UI", 9, "bold")
                    ),
                    "itens": [],
                }
                for item in itens_secao:
                    texto = item["texto"]
                    tags = ("item", f"item:{texto}")
                    secao["itens"].append({
                        "fundo": self._arredondado(
                            self.canvas, 5, 0, max(6, largura - 5), 35, 8,
                            fill=self.cor_fundo, outline="", tags=tags
                        ),
                        "ativo": self.canvas.create_rectangle(
                            4, 2, 8, 33, fill=self.cor_ativo,
                            outline="", state="hidden", tags=tags
                        ),
                        "texto": self.canvas.create_text(
                            0, 0, text="", anchor="center",
                            fill=self.cor_texto,
                            font=("Segoe UI Emoji", 16),
                            tags=tags,
                        ),
                    })
                self._menu_itens_canvas.append(secao)

        y = 8
        for (titulo, itens_secao), secao_canvas in zip(
            self._itens_secoes, self._menu_itens_canvas
        ):
            titulo_id = secao_canvas["titulo"]
            self.canvas.coords(
                titulo_id, largura / 2 if not self._rotulos_abertos else 13,
                y + 7
            )
            self.canvas.itemconfigure(
                titulo_id,
                text=titulo if self._rotulos_abertos else "•",
                anchor="center" if not self._rotulos_abertos else "w",
                fill=self.cor_texto,
                state="normal",
            )
            y += 20
            for item, itens_canvas in zip(itens_secao, secao_canvas["itens"]):
                texto = item["texto"]
                self.canvas.coords(
                    itens_canvas["fundo"],
                    *self._coordenadas_arredondado(5, y, max(6, largura - 5), y + 35, 8)
                )
                self.canvas.itemconfigure(
                    itens_canvas["fundo"], fill=self._cor_item(texto)
                )
                self.canvas.coords(itens_canvas["ativo"], 4, y + 2, 8, y + 33)
                self.canvas.itemconfigure(
                    itens_canvas["ativo"],
                    state="normal" if texto == self.ativo else "hidden",
                    fill=self.cor_ativo,
                )
                self.canvas.coords(
                    itens_canvas["texto"],
                    largura / 2 if not self._rotulos_abertos else 16,
                    y + 17,
                )
                self.canvas.itemconfigure(
                    itens_canvas["texto"],
                    text=self._texto_item(
                        item["icone"], texto, self._rotulos_abertos
                    ),
                    anchor="center" if not self._rotulos_abertos else "w",
                    fill=self.cor_texto,
                    font=(
                        "Segoe UI Emoji",
                        16 if not self._rotulos_abertos else 12,
                        "bold" if texto == self.ativo else "normal",
                    ),
                )
                y += 38
            y += 5

        self.canvas.configure(scrollregion=(0, 0, largura, max(y + 4, 1)))
        if posicao_scroll > 0:
            self.canvas.yview_moveto(posicao_scroll)

    def _desenhar_rodape(self):
        """Atualiza os elementos do rodapé mantendo seus identificadores."""
        if not self.winfo_exists():
            return
        largura = max(1, self.rodape_canvas.winfo_width())
        aberta = self._rotulos_abertos
        itens = self._rodape_itens_canvas
        config = self._item_config
        config_tags = ("item", f"item:{config['texto']}")
        if not itens:
            itens["config_fundo"] = self._arredondado(
                self.rodape_canvas, 5, 2, max(6, largura - 5), 38, 8,
                fill=self.cor_fundo, outline="", tags=config_tags
            )
            itens["config_texto"] = self.rodape_canvas.create_text(
                0, 20, text="", anchor="center",
                fill=self.cor_texto, font=("Segoe UI Emoji", 16, "normal"),
                tags=config_tags
            )
            itens["descricao"] = self.rodape_canvas.create_text(
                8, 48, text="", anchor="nw",
                fill=self.cor_texto, font=("Segoe UI", 9), justify="left"
            )
            if callable(self.referencias_comando):
                itens["referencias_fundo"] = self._arredondado(
                    self.rodape_canvas, 0, 49, max(6, largura - 5), 81, 8,
                    fill=self.cor_fundo, outline="", tags=("referencias",)
                )
                itens["referencias_texto"] = self.rodape_canvas.create_text(
                    0, 65, text="", fill=self.cor_texto,
                    font=("Segoe UI Emoji", 10, "bold"),
                    tags=("referencias",)
                )

        self.rodape_canvas.coords(
            itens["config_fundo"],
            *self._coordenadas_arredondado(5, 2, max(6, largura - 5), 38, 8)
        )
        self.rodape_canvas.itemconfigure(
            itens["config_fundo"], fill=self._cor_item(config["texto"])
        )
        self.rodape_canvas.coords(
            itens["config_texto"], largura / 2 if not aberta else 16, 20
        )
        self.rodape_canvas.itemconfigure(
            itens["config_texto"],
            text=self._texto_item(config["icone"], config["texto"], aberta),
            anchor="center" if not aberta else "w",
            fill=self.cor_texto,
            font=("Segoe UI Emoji", 16 if not aberta else 12, "normal"),
        )

        largura_livro = 112 if callable(self.referencias_comando) and aberta else (
            34 if callable(self.referencias_comando) else 0
        )
        descricao = (self.rodape or "©") if aberta else "©"
        self.rodape_canvas.coords(
            itens["descricao"], 8, 48 if aberta else 58
        )
        self.rodape_canvas.itemconfigure(
            itens["descricao"],
            text=descricao,
            width=max(18, largura - largura_livro - 18) if aberta else 0,
            fill=self.cor_texto,
            state="normal",
        )

        if callable(self.referencias_comando):
            livro_largura = 108 if aberta else 34
            x1 = largura - livro_largura - 5
            self.rodape_canvas.coords(
                itens["referencias_fundo"],
                *self._coordenadas_arredondado(x1, 49, max(x1 + 2, largura - 5), 81, 8)
            )
            self.rodape_canvas.itemconfigure(
                itens["referencias_fundo"],
                fill=self.cor_hover if self._hover_item == "__referencias__"
                else self.cor_fundo,
            )
            self.rodape_canvas.coords(
                itens["referencias_texto"], x1 + livro_largura / 2, 65
            )
            self.rodape_canvas.itemconfigure(
                itens["referencias_texto"],
                text="📚 Referências" if aberta else "📚",
                fill=self.cor_texto,
                font=("Segoe UI Emoji", 10 if aberta else 14, "bold"),
            )

    def _alternar_scrollbar(self, aberta):
        try:
            if aberta:
                if not self.scrollbar.winfo_manager():
                    self.scrollbar.grid()
            elif self.scrollbar.winfo_manager():
                self.scrollbar.grid_remove()
        except tk.TclError:
            pass

    def _atualizar_paleta(self):
        """Sincroniza o Canvas quando o usuário alterna entre os temas claro e escuro."""
        nova = (
            tema.cor_atual(tema.VERDE_ESC),
            tema.cor_atual(tema.TEXTO_INVERTIDO),
            tema.cor_atual(tema.VERDE_HOVER),
            tema.cor_atual(tema.LARANJA),
        )
        atual = (
            self.cor_fundo, self.cor_texto, self.cor_hover, self.cor_ativo
        )
        if nova == atual:
            return
        self.cor_fundo, self.cor_texto, self.cor_hover, self.cor_ativo = nova
        try:
            self.configure(fg_color=self.cor_fundo)
            self.rolagem.configure(fg_color=self.cor_fundo)
        except (tk.TclError, AttributeError):
            pass
        for widget in (self.topo, self.canvas, self.rodape_canvas):
            try:
                widget.configure(bg=self.cor_fundo)
            except tk.TclError:
                pass
        try:
            self.scrollbar.configure(
                bg=self.cor_fundo, troughcolor=self.cor_fundo,
                activebackground=self.cor_hover
            )
        except tk.TclError:
            pass
        self._desenhar_topo()
        self._desenhar_menu()
        self._desenhar_rodape()

    def _rotular(self, aberta, animar=False):
        """Troca apenas os rótulos do desenho; não cria nem destrói widgets."""
        del animar  # Compatibilidade; o fade independente por widget foi removido.
        self._rotulos_abertos = bool(aberta)
        self._alternar_scrollbar(self._rotulos_abertos)
        self._desenhar_topo()
        self._desenhar_menu()
        self._desenhar_rodape()

    def _abrir(self, aberta):
        aberta = bool(aberta)
        largura_alvo = self.EXPANDIDA if aberta else self.RECOLHIDA
        self.aberta = aberta
        self._animacao_alvo = aberta
        self.lift()

        if self._animacao_largura_id is not None:
            try:
                self.after_cancel(self._animacao_largura_id)
            except tk.TclError:
                pass
            self._animacao_largura_id = None

        try:
            largura_inicial = max(1, int(float(self.cget("width"))))
        except (tk.TclError, TypeError, ValueError):
            largura_inicial = self.RECOLHIDA

        largura_coluna_inicial = int(self._largura_coluna_atual)
        largura_coluna_alvo = (
            largura_alvo if self._coluna_em_animacao
            else largura_coluna_inicial
        )
        animar_largura = largura_inicial != largura_alvo
        animar_coluna = (
            self._coluna_em_animacao
            and largura_coluna_inicial != largura_coluna_alvo
        )

        if not animar_largura and not animar_coluna:
            self.configure(width=largura_alvo)
            if self._coluna_em_animacao:
                self.app.grid_columnconfigure(0, minsize=largura_coluna_alvo)
                self._largura_coluna_atual = largura_coluna_alvo
            self._coluna_em_animacao = False
            self._rotular(aberta)
            return

        limite_rotulos = round(
            self.RECOLHIDA + (self.EXPANDIDA - self.RECOLHIDA) * 0.52
        )
        passos = self.PASSOS_ABERTURA
        intervalo = max(1, self.DURACAO_ABERTURA_MS // passos)

        def quadro(indice):
            if not self.winfo_exists() or self._animacao_alvo != aberta:
                return
            progresso = indice / passos
            if animar_largura:
                largura = self._calcular_largura(
                    largura_inicial, largura_alvo, progresso
                )
                self.configure(width=largura)
                rotulos_abertos = largura >= limite_rotulos
                if rotulos_abertos != self._rotulos_abertos:
                    self._rotular(rotulos_abertos)

            if animar_coluna:
                largura_coluna = self._calcular_largura(
                    largura_coluna_inicial, largura_coluna_alvo, progresso
                )
                self.app.grid_columnconfigure(0, minsize=largura_coluna)
                self._largura_coluna_atual = largura_coluna

            if indice < passos:
                self._animacao_largura_id = self.after(
                    intervalo, lambda: quadro(indice + 1)
                )
            else:
                self._animacao_largura_id = None
                self.configure(width=largura_alvo)
                if animar_coluna:
                    self.app.grid_columnconfigure(
                        0, minsize=largura_coluna_alvo
                    )
                    self._largura_coluna_atual = largura_coluna_alvo
                self._coluna_em_animacao = False
                self._rotular(aberta)

        quadro(0)
        self.lift()

    def _item_do_evento(self, canvas):
        try:
            tags = canvas.gettags("current")
        except tk.TclError:
            return None
        for tag in tags:
            if tag.startswith("item:"):
                return tag.split(":", 1)[1]
        return None

    def _clique_topo(self, evento):
        if evento.x <= 52:
            self.alternar()
            return "break"
        return None

    def _mover_topo(self, evento):
        novo = "__toggle__" if evento.x <= 52 else None
        if novo != self._hover_item:
            self._hover_item = novo
            self._desenhar_topo()
            self._desenhar_menu()
            self._desenhar_rodape()

    def _clique_menu(self, _evento):
        texto = self._item_do_evento(self.canvas)
        if texto in self.itens:
            self.marcar(texto)
            comando = next(
                (
                    item["comando"]
                    for _titulo, itens in self._itens_secoes
                    for item in itens if item["texto"] == texto
                ),
                None,
            )
            if callable(comando):
                comando()
        return "break"

    def _clique_rodape(self, _evento):
        texto = self._item_do_evento(self.rodape_canvas)
        if texto == self._item_config["texto"]:
            self.marcar(texto)
            comando = self._item_config["comando"]
            if callable(comando):
                comando()
            return "break"
        try:
            if "referencias" in self.rodape_canvas.gettags("current"):
                if callable(self.referencias_comando):
                    self.referencias_comando()
                return "break"
        except tk.TclError:
            pass
        return None

    def _mover_menu(self, _evento):
        novo = self._item_do_evento(self.canvas)
        if novo != self._hover_item:
            self._hover_item = novo
            self._desenhar_menu()
            self._desenhar_rodape()

    def _sair_menu(self, _evento):
        if self._hover_item is not None:
            self._hover_item = None
            self._desenhar_menu()
            self._desenhar_rodape()

    def _mover_rodape(self, _evento):
        try:
            tags = self.rodape_canvas.gettags("current")
        except tk.TclError:
            tags = ()
        if "referencias" in tags:
            novo = "__referencias__"
        else:
            item = self._item_do_evento(self.rodape_canvas)
            novo = item if item == self._item_config["texto"] else None
        if novo != self._hover_item:
            self._hover_item = novo
            self._desenhar_rodape()
            self._desenhar_menu()

    def _sair_rodape(self, _evento):
        if self._hover_item in ("__referencias__", self._item_config["texto"]):
            self._hover_item = None
            self._desenhar_rodape()
            self._desenhar_menu()

    def _rolar(self, evento):
        if getattr(evento, "num", None) == 4:
            unidades = -3
        elif getattr(evento, "num", None) == 5:
            unidades = 3
        else:
            delta = int(getattr(evento, "delta", 0))
            unidades = -1 if delta > 0 else 1 if delta < 0 else 0
        if unidades:
            self.canvas.yview_scroll(unidades, "units")
        return "break"

    def _vigiar(self):
        try:
            self._atualizar_paleta()
            if not self.fixa:
                px, py = self.winfo_pointerxy()
                x0, y0 = self.winfo_rootx(), self.winfo_rooty()
                dentro = (
                    x0 <= px <= x0 + self.winfo_width()
                    and y0 <= py <= y0 + self.winfo_height()
                )
                if dentro:
                    self._fora = 0
                    if not self.aberta and self._animacao_alvo is not True:
                        self._abrir(True)
                elif self.aberta:
                    self._fora += 1
                    if self._fora >= 2 and self._animacao_alvo is not False:
                        self._abrir(False)
            self._vigia_id = self.after(150, self._vigiar)
        except tk.TclError:
            self._vigia_id = None

    def definir_fixa(self, fixa):
        self.fixa = bool(fixa)
        try:
            preferencias = self._ler_preferencias()
            preferencias["barra_fixa"] = self.fixa
            self._salvar_preferencias(preferencias)
        except Exception:
            pass

        # A coluna e a barra acompanham a mesma curva e duração, evitando
        # que o conteúdo principal salte antes da conclusão da animação.
        self._coluna_em_animacao = True
        self._abrir(self.fixa)

    def alternar(self, _evento=None):
        self.definir_fixa(not self.fixa)
        return "break"

    def _atalho_apostrofo(self, _evento=None):
        try:
            foco = self.app.focus_get()
            if foco is not None and foco.winfo_class() in {
                "Entry", "Text", "TEntry", "TCombobox"
            }:
                return None
        except tk.TclError:
            return None
        return self.alternar()

    def marcar(self, texto):
        self.ativo = texto
        self._desenhar_menu()
        self._desenhar_rodape()

    def destroy(self):
        for atributo in ("_animacao_largura_id", "_vigia_id"):
            identificador = getattr(self, atributo, None)
            if identificador is not None:
                try:
                    self.after_cancel(identificador)
                except tk.TclError:
                    pass
                setattr(self, atributo, None)
        super().destroy()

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
            # A página-base é apenas um placeholder. Mantê-la empacotada junto
            # com a primeira página real faz o pack dividir a altura disponível
            # entre os dois frames, deixando metade da tela vazia.
            try:
                anterior.pack_forget()
            except tk.TclError:
                pass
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
        paginas = tuple(self._paginas.values())
        self._paginas.clear()
        for pagina in paginas:
            self._destruir_pagina(
                pagina, notificar_ocultacao=(pagina is ativa)
            )

        if ativa is not self._base and not getattr(
            ativa, "_nutrilab_cacheada", False
        ):
            self._destruir_pagina(ativa, notificar_ocultacao=True)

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
