"""Abertura automática do NutriLab: marca, créditos e entrada na Visão geral."""

from __future__ import annotations

from pathlib import Path
import tkinter as tk

import customtkinter as ctk
from PIL import Image, ImageOps, ImageTk

import caminhos_app
import tema


class TelaAbertura:
    """Apresentação curta e não interativa antes da abertura da Visão geral.

    O primeiro quadro usa o arquivo visual fornecido para o projeto. Em seguida,
    os créditos entram em fade, com a assinatura institucional em escala reduzida.
    Ao terminar, a tela chama automaticamente o callback recebido.
    """

    INTERVALO_MS = 16
    DURACAO_FADE_IMAGEM = 820
    DURACAO_FADE_CREDITOS = 620
    TEMPO_IMAGEM_MS = 1700
    TEMPO_CREDITOS_MS = 2300

    def __init__(self, master, ao_concluir):
        # Resolve a paleta após o aplicativo configurar o modo claro/escuro.
        self.cor_branco = tema.cor_atual(tema.BRANCO)
        self.cor_verde = tema.cor_atual(tema.VERDE_ESC)
        self.cor_cinza = tema.cor_atual(tema.SUAVE)
        self.frame = ctk.CTkFrame(master, fg_color=self.cor_branco, corner_radius=0)
        self.canvas = tk.Canvas(
            self.frame, bg=self.cor_branco, highlightthickness=0, bd=0
        )
        self.canvas.pack(fill="both", expand=True)

        self._ao_concluir = ao_concluir
        self._ativo = True
        self._concluido = False
        self._timer = None
        self._fase = "imagem"
        self._alpha = 0.0
        self._largura = 1
        self._altura = 1
        self._imagem_tk = None
        self._logo_tk = None
        self._imagem_base = self._carregar_imagem(
            (
                caminhos_app.caminho_recurso(
                    "assets", "images", "tela_inicial", "nutrilab_splash.jpg"
                ),
                Path(__file__).resolve().parent / "assets" / "images" / "tela_inicial" / "nutrilab_splash.jpg",
            ),
            (1280, 720),
            self.cor_branco,
        )
        self._logo_base = self._carregar_imagem(
            (
                caminhos_app.caminho_recurso(
                    "identidade_camadas", "facisa_ufrn.png"
                ),
                caminhos_app.caminho_recurso(
                    "assets", "branding", "identidade", "renderizados", "facisa_ufrn.png"
                ),
                Path(__file__).resolve().parent / "assets" / "branding" / "identidade" / "renderizados" / "facisa_ufrn.png",
            ),
            (650, 130),
            self.cor_branco,
        ).convert("RGBA")
        self.canvas.bind("<Configure>", self._redimensionar, add="+")
        self.frame.after(60, self._iniciar)

    @staticmethod
    def _carregar_imagem(candidatos, tamanho, fundo):
        for candidato in candidatos:
            try:
                caminho = Path(candidato)
                if caminho.is_file():
                    with Image.open(caminho) as imagem:
                        return imagem.convert("RGB").copy()
            except (OSError, TypeError, ValueError):
                continue
        return Image.new("RGB", tamanho, fundo)

    @staticmethod
    def _suavizar(valor):
        valor = max(0.0, min(1.0, float(valor)))
        return valor * valor * (3.0 - 2.0 * valor)

    @staticmethod
    def _misturar_cor(inicio, fim, alpha):
        alpha = max(0.0, min(1.0, float(alpha)))
        inicio = tuple(int(inicio[i:i + 2], 16) for i in (1, 3, 5))
        fim = tuple(int(fim[i:i + 2], 16) for i in (1, 3, 5))
        rgb = tuple(round(a + (b - a) * alpha) for a, b in zip(inicio, fim))
        return "#{:02X}{:02X}{:02X}".format(*rgb)

    def _iniciar(self):
        if not self._ativo:
            return
        self._fase = "imagem"
        self._animar_alpha(0.0, 1.0, self.DURACAO_FADE_IMAGEM, self._manter_imagem)

    def _agendar(self, atraso, callback):
        if not self._ativo:
            return
        self._cancelar_timer()
        self._timer = self.frame.after(max(1, int(atraso)), callback)

    def _cancelar_timer(self):
        if self._timer is not None:
            try:
                self.frame.after_cancel(self._timer)
            except (tk.TclError, AttributeError):
                pass
            self._timer = None

    def _animar_alpha(self, inicio, fim, duracao, ao_final):
        if not self._ativo:
            return
        self._cancelar_timer()
        passos = max(1, round(float(duracao) / self.INTERVALO_MS))
        intervalo = max(1, round(float(duracao) / passos))
        indice = 0

        def quadro():
            nonlocal indice
            if not self._ativo:
                return
            progresso = self._suavizar(indice / passos)
            self._alpha = inicio + (fim - inicio) * progresso
            self._renderizar()
            if indice >= passos:
                self._timer = None
                ao_final()
                return
            indice += 1
            self._timer = self.frame.after(intervalo, quadro)

        quadro()

    def _manter_imagem(self):
        self._agendar(
            self.TEMPO_IMAGEM_MS,
            lambda: self._animar_alpha(
                1.0, 0.0, self.DURACAO_FADE_IMAGEM, self._mostrar_creditos
            ),
        )

    def _mostrar_creditos(self):
        if not self._ativo:
            return
        self._fase = "creditos"
        self._animar_alpha(
            0.0, 1.0, self.DURACAO_FADE_CREDITOS, self._manter_creditos
        )

    def _manter_creditos(self):
        self._agendar(
            self.TEMPO_CREDITOS_MS,
            lambda: self._animar_alpha(
                1.0, 0.0, self.DURACAO_FADE_CREDITOS, self._concluir
            ),
        )

    def _concluir(self):
        if not self._ativo or self._concluido:
            return
        self._concluido = True
        self._cancelar_timer()
        callback = self._ao_concluir
        self._ao_concluir = None
        if callable(callback):
            callback()

    def _redimensionar(self, evento=None):
        if evento is not None:
            largura = int(getattr(evento, "width", 0))
            altura = int(getattr(evento, "height", 0))
            if largura > 1 and altura > 1:
                self._largura, self._altura = largura, altura
                self._renderizar()

    def _renderizar(self):
        if not self._ativo or self._largura <= 1 or self._altura <= 1:
            return
        self.canvas.delete("all")
        if self._fase == "imagem":
            imagem = ImageOps.fit(
                self._imagem_base,
                (self._largura, self._altura),
                method=Image.Resampling.LANCZOS,
            )
            fundo = Image.new("RGB", imagem.size, self.cor_branco)
            quadro = Image.blend(fundo, imagem, self._alpha)
            self._imagem_tk = ImageTk.PhotoImage(quadro)
            self.canvas.create_image(0, 0, image=self._imagem_tk, anchor="nw")
            return

        alpha = self._alpha
        self.canvas.create_text(
            self._largura / 2,
            self._altura * 0.355,
            text="Thiago",
            fill=self._misturar_cor(self.cor_branco, self.cor_verde, alpha),
            font=("Segoe UI", max(22, round(self._altura * 0.044)), "bold"),
            anchor="center",
        )
        self.canvas.create_text(
            self._largura / 2,
            self._altura * 0.435,
            text="neis",
            fill=self._misturar_cor(self.cor_branco, self.cor_verde, alpha),
            font=("Segoe UI", max(21, round(self._altura * 0.041)), "bold"),
            anchor="center",
        )
        self.canvas.create_text(
            self._largura / 2,
            self._altura * 0.525,
            text="Todos os direitos reservados.",
            fill=self._misturar_cor(self.cor_branco, self.cor_cinza, alpha),
            font=("Segoe UI", max(13, round(self._altura * 0.021))),
            anchor="center",
        )

        largura_logo = min(270, max(180, round(self._largura * 0.23)))
        altura_logo = max(36, round(largura_logo * self._logo_base.height / self._logo_base.width))
        logo = self._logo_base.copy()
        logo.thumbnail((largura_logo, altura_logo), Image.Resampling.LANCZOS)
        cor_fundo_rgb = tuple(
            int(self.cor_branco[i:i + 2], 16) for i in (1, 3, 5)
        )
        fundo_logo = Image.new("RGBA", logo.size, (*cor_fundo_rgb, 255))
        logo = Image.alpha_composite(fundo_logo, logo)
        logo_rgb = Image.new("RGB", logo.size, self.cor_branco)
        logo_rgb.paste(logo.convert("RGB"))
        logo_final = Image.blend(
            Image.new("RGB", logo_rgb.size, self.cor_branco), logo_rgb, alpha
        )
        self._logo_tk = ImageTk.PhotoImage(logo_final)
        self.canvas.create_image(
            self._largura / 2,
            self._altura * 0.665,
            image=self._logo_tk,
            anchor="center",
        )

    def parar(self):
        """Cancela qualquer callback pendente antes de remover a tela."""
        self._ativo = False
        self._cancelar_timer()
        self._ao_concluir = None
