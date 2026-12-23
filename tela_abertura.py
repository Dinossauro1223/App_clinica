"""Abertura animada do NutriLab, créditos autorais e entrada na Visão geral."""

from __future__ import annotations

from pathlib import Path
import tkinter as tk

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageTk

import caminhos_app
import tema


class TelaAbertura:
    """Reproduz o GIF quadro a quadro antes de exibir os créditos."""

    INTERVALO_MS = 16
    DURACAO_FADE_IMAGEM = 820
    DURACAO_FADE_CREDITOS = 620
    TEMPO_CREDITOS_MS = 2600

    TEXTO_DIREITOS = "© Direitos autorais reservados aos desenvolvedores."

    def __init__(self, master, ao_concluir):
        self.cor_branco = tema.cor_atual(tema.BRANCO)
        self.cor_cinza = tema.cor_atual(tema.SUAVE)
        self.cor_texto = tema.cor_atual(tema.TEXTO)
        self.cor_institucional = tema.cor_atual(tema.VERDE)
        self.cor_divisor = tema.cor_atual(tema.BORDA)
        self.cor_marca_inicio = tema.cor_atual(tema.VERDE_MARCA_INICIO)
        self.cor_marca_fim = tema.cor_atual(tema.VERDE_MARCA_FIM)
        self.frame = ctk.CTkFrame(master, fg_color=self.cor_branco, corner_radius=0)
        self.canvas = tk.Canvas(
            self.frame, bg=self.cor_branco, highlightthickness=0, bd=0
        )
        self.canvas.pack(fill="both", expand=True)

        self._ao_concluir = ao_concluir
        self._ativo = True
        self._concluido = False
        self._timer = None
        self._frame_timer = None
        self._fase = "imagem"
        self._alpha = 0.0
        self._largura = 1
        self._altura = 1
        self._imagem_tk = None
        self._creditos_tk = []

        gif_candidatos = (
            caminhos_app.caminho_recurso(
                "assets", "images", "tela_inicial",
                "NUTRILAB_broto_logo_loop_HD_2segundos.gif"
            ),
            caminhos_app.caminho_recurso(
                "assets", "images", "tela_inicial", "nutrilab_splash.gif"
            ),
            caminhos_app.caminho_recurso(
                "assets", "images", "tela_inicial", "NUTRILAB_logo.gif"
            ),
            Path(__file__).resolve().parent
            / "NUTRILAB_broto_logo_loop_HD_2segundos.gif",
            Path(__file__).resolve().parent
            / "assets" / "images" / "tela_inicial" / "nutrilab_splash.gif",
            Path(__file__).resolve().parent
            / "assets" / "images" / "tela_inicial" / "NUTRILAB_logo.gif",
        )
        self._quadros = self._carregar_quadros(gif_candidatos)
        if not self._quadros:
            imagem_estatica = self._carregar_imagem(
                (
                    caminhos_app.caminho_recurso(
                        "assets", "images", "tela_inicial", "nutrilab_splash.jpg"
                    ),
                    Path(__file__).resolve().parent
                    / "assets" / "images" / "tela_inicial" / "nutrilab_splash.jpg",
                ),
                (1280, 720),
                self.cor_branco,
            )
            self._quadros = [(imagem_estatica.convert("RGBA"), 1000)]

        self._indice_quadro = 0
        self.canvas.bind("<Configure>", self._redimensionar, add="+")
        self.frame.after(60, self._iniciar)

    @staticmethod
    def _carregar_quadros(candidatos):
        """Abre GIFs com transparência, duração e todos os quadros originais."""
        for candidato in candidatos:
            try:
                caminho = Path(candidato)
                if not caminho.is_file():
                    continue
                quadros = []
                with Image.open(caminho) as animacao:
                    if getattr(animacao, "format", "").upper() != "GIF":
                        continue
                    quantidade = int(getattr(animacao, "n_frames", 1))
                    for indice in range(quantidade):
                        animacao.seek(indice)
                        quadro = animacao.convert("RGBA").copy()
                        duracao = max(20, int(animacao.info.get("duration") or 100))
                        quadros.append((quadro, duracao))
                if len(quadros) > 1:
                    return quadros
            except (OSError, TypeError, ValueError):
                continue
        return []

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
        self._iniciar_reproducao_gif()
        self._animar_alpha(
            0.0, 1.0, self.DURACAO_FADE_IMAGEM, self._manter_imagem
        )

    def _iniciar_reproducao_gif(self):
        self._cancelar_frame_timer()
        if self._fase != "imagem" or len(self._quadros) <= 1:
            return
        self._agendar_proximo_quadro()

    def _agendar_proximo_quadro(self):
        if not self._ativo or self._fase != "imagem" or len(self._quadros) <= 1:
            return
        duracao = self._quadros[self._indice_quadro][1]
        self._frame_timer = self.frame.after(
            max(20, int(duracao)), self._avancar_quadro
        )

    def _avancar_quadro(self):
        self._frame_timer = None
        if not self._ativo or self._fase != "imagem" or len(self._quadros) <= 1:
            return
        self._indice_quadro = (self._indice_quadro + 1) % len(self._quadros)
        self._renderizar()
        self._agendar_proximo_quadro()

    def _cancelar_frame_timer(self):
        if self._frame_timer is not None:
            try:
                self.frame.after_cancel(self._frame_timer)
            except (tk.TclError, AttributeError):
                pass
            self._frame_timer = None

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
            self.TEMPO_CREDITOS_MS,
            lambda: self._animar_alpha(
                1.0, 0.0, self.DURACAO_FADE_IMAGEM, self._mostrar_creditos
            ),
        )

    def _mostrar_creditos(self):
        if not self._ativo:
            return
        self._cancelar_frame_timer()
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
        self._cancelar_frame_timer()
        callback = self._ao_concluir
        self._ao_concluir = None
        if callable(callback):
            callback()

    @staticmethod
    def _fonte_gradiente(tamanho):
        candidatos = (
            "C:/Windows/Fonts/segoeuib.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
            "DejaVuSans-Bold.ttf",
        )
        for caminho in candidatos:
            try:
                return ImageFont.truetype(caminho, tamanho)
            except OSError:
                continue
        return ImageFont.load_default()

    def _criar_texto_gradiente(self, texto, tamanho, largura_maxima):
        fonte = self._fonte_gradiente(tamanho)
        caixa = fonte.getbbox(texto)
        largura = max(1, caixa[2] - caixa[0])
        altura = max(1, caixa[3] - caixa[1])
        while largura > largura_maxima and tamanho > 12:
            tamanho -= 1
            fonte = self._fonte_gradiente(tamanho)
            caixa = fonte.getbbox(texto)
            largura = max(1, caixa[2] - caixa[0])
            altura = max(1, caixa[3] - caixa[1])

        margem = max(3, round(tamanho * 0.14))
        mascara = Image.new("L", (largura + margem * 2, altura + margem * 2), 0)
        desenho = ImageDraw.Draw(mascara)
        desenho.text(
            (margem - caixa[0], margem - caixa[1]),
            texto,
            font=fonte,
            fill=255,
        )
        gradiente = Image.new("RGBA", mascara.size, (0, 0, 0, 0))
        desenho_gradiente = ImageDraw.Draw(gradiente)
        inicio = tuple(
            int(self.cor_marca_inicio[i:i + 2], 16) for i in (1, 3, 5)
        )
        fim = tuple(
            int(self.cor_marca_fim[i:i + 2], 16) for i in (1, 3, 5)
        )
        largura_gradiente = max(1, mascara.width - 1)
        for x in range(mascara.width):
            progresso = x / largura_gradiente
            cor = tuple(
                round(a + (b - a) * progresso)
                for a, b in zip(inicio, fim)
            )
            desenho_gradiente.line(
                (x, 0, x, mascara.height), fill=(*cor, 255)
            )
        gradiente.putalpha(mascara.point(lambda valor: round(valor * self._alpha)))
        return ImageTk.PhotoImage(gradiente)

    def _redimensionar(self, evento=None):
        if evento is not None:
            largura = int(getattr(evento, "width", 0))
            altura = int(getattr(evento, "height", 0))
            if largura > 1 and altura > 1:
                self._largura, self._altura = largura, altura
                self._renderizar()

    def _desenhar_linha_creditos(self, centro_x, centro_y, largura, alpha):
        """Desenha um separador fino e discreto, respeitando o fade da tela."""
        cor = self._misturar_cor(self.cor_branco, self.cor_divisor, alpha)
        self.canvas.create_line(
            centro_x - largura / 2,
            centro_y,
            centro_x + largura / 2,
            centro_y,
            fill=cor,
            width=1,
            capstyle=tk.ROUND,
        )

    def _renderizar(self):
        if not self._ativo or self._largura <= 1 or self._altura <= 1:
            return
        self.canvas.delete("all")
        if self._fase == "imagem":
            imagem, _duracao = self._quadros[self._indice_quadro]
            imagem = ImageOps.fit(
                imagem,
                (self._largura, self._altura),
                method=Image.Resampling.LANCZOS,
            ).convert("RGBA")
            fundo = Image.new("RGBA", imagem.size, self.cor_branco)
            quadro = Image.alpha_composite(fundo, imagem).convert("RGB")
            quadro = Image.blend(
                Image.new("RGB", quadro.size, self.cor_branco),
                quadro,
                max(0.0, min(1.0, self._alpha)),
            )
            self._imagem_tk = ImageTk.PhotoImage(quadro)
            self.canvas.create_image(0, 0, image=self._imagem_tk, anchor="nw")
            return

        alpha = max(0.0, min(1.0, self._alpha))
        centro_x = self._largura / 2
        largura_bloco = min(round(self._largura * 0.84), 900)
        largura_texto = max(180, largura_bloco)
        escala = min(self._altura, self._largura * 0.78)

        # Identificação discreta da seção, com espaço amplo ao redor.
        self._desenhar_linha_creditos(
            centro_x, self._altura * 0.245, min(54, self._largura * 0.12), alpha
        )
        self.canvas.create_text(
            centro_x,
            self._altura * 0.292,
            text="IDEALIZAÇÃO E DESENVOLVIMENTO",
            fill=self._misturar_cor(self.cor_branco, self.cor_cinza, alpha),
            font=("Segoe UI", max(9, round(escala * 0.014)), "bold"),
            anchor="center",
        )

        # Os nomes são o elemento principal da tela, preservando o degradê da marca.
        self._creditos_tk = []
        tamanho_nome_principal = max(20, min(44, round(escala * 0.048)))
        tamanho_nome_secundario = max(
            16, round(tamanho_nome_principal * 0.76)
        )
        nomes = (
            ("THIAGO DA SILVA SANTOS", 0.390, tamanho_nome_principal),
            ("NEIS BILA DE ALENCAR", 0.480, tamanho_nome_secundario),
        )
        for nome, posicao_y, tamanho_nome in nomes:
            imagem_texto = self._criar_texto_gradiente(
                nome, tamanho_nome, largura_texto
            )
            self._creditos_tk.append(imagem_texto)
            self.canvas.create_image(
                centro_x,
                self._altura * posicao_y,
                image=imagem_texto,
                anchor="center",
            )

        self._desenhar_linha_creditos(
            centro_x, self._altura * 0.555, min(76, self._largura * 0.16), alpha
        )
        self.canvas.create_text(
            centro_x,
            self._altura * 0.625,
            text=self.TEXTO_DIREITOS,
            fill=self._misturar_cor(self.cor_branco, self.cor_texto, alpha),
            font=("Segoe UI", max(11, round(escala * 0.018)), "normal"),
            anchor="center",
            width=largura_texto,
            justify="center",
            spacing1=3,
            spacing3=3,
        )

        # Assinatura acadêmica em texto, sem arquivos de logotipo.
        self.canvas.create_text(
            centro_x,
            self._altura * 0.745,
            text="UFRN - FACISA",
            fill=self._misturar_cor(
                self.cor_branco, self.cor_institucional, alpha
            ),
            font=("Segoe UI Semibold", max(16, round(escala * 0.029)), "bold"),
            anchor="center",
        )
        self.canvas.create_text(
            centro_x,
            self._altura * 0.815,
            text="2026",
            fill=self._misturar_cor(self.cor_branco, self.cor_cinza, alpha),
            font=("Segoe UI", max(11, round(escala * 0.017)), "normal"),
            anchor="center",
        )

    def parar(self):
        """Cancela callbacks pendentes antes de remover a tela."""
        self._ativo = False
        self._cancelar_timer()
        self._cancelar_frame_timer()
        self._ao_concluir = None
