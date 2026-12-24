"""Abertura do NutriLab: GIF completo, 2 s de créditos e Visão geral."""

from __future__ import annotations

from pathlib import Path
import tkinter as tk

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageFont, ImageTk

import caminhos_app
import tema


class TelaAbertura:
    """Exibe o GIF sem transições e avança automaticamente para os créditos."""

    # Duração usada somente quando o recurso disponível for uma imagem estática.
    DURACAO_IMAGEM_FALLBACK_MS = 2000
    TEMPO_CREDITOS_MS = 2000
    COR_FUNDO_ABERTURA = tema.FUNDO_ABERTURA

    TEXTO_DIREITOS = "© Todos os direitos reservados aos desenvolvedores."
    TEXTO_INSTITUICAO = "UNIVERSIDADE FEDERAL DO RIO GRANDE DO NORTE"
    TEXTO_UNIDADE = "FACULDADE DE CIÊNCIAS DA SAÚDE DO TRAIRI • FACISA"

    def __init__(self, master, ao_concluir):
        # Os temporizadores pertencem à janela principal. Assim, continuam ativos
        # mesmo quando o frame de abertura é removido durante a transição.
        try:
            self._timer_owner = master.winfo_toplevel()
        except (AttributeError, tk.TclError):
            self._timer_owner = master

        # O GIF oficial possui fundo branco; a margem externa deve ser idêntica,
        # inclusive quando o restante do programa estiver no tema escuro.
        self.cor_branco = self.COR_FUNDO_ABERTURA
        # A abertura usa fundo branco fixo, portanto os textos e divisores
        # também devem manter a paleta clara, inclusive no modo escuro do app.
        self.cor_cinza = tema.cor_atual(tema.SUAVE, modo="Light")
        self.cor_texto = tema.cor_atual(tema.TEXTO, modo="Light")
        self.cor_institucional = tema.cor_atual(tema.VERDE, modo="Light")
        self.cor_divisor = tema.cor_atual(tema.BORDA, modo="Light")
        self.cor_marca_inicio = tema.cor_atual(tema.VERDE_MARCA_INICIO)
        self.cor_marca_fim = tema.cor_atual(tema.VERDE_MARCA_FIM)

        self.frame = ctk.CTkFrame(
            master, fg_color=self.cor_branco, corner_radius=0
        )
        self.canvas = tk.Canvas(
            self.frame,
            bg=self.cor_branco,
            highlightthickness=0,
            bd=0,
        )
        self.canvas.pack(fill="both", expand=True)

        self._ao_concluir = ao_concluir
        self._ativo = True
        self._concluido = False
        self._timer = None
        self._frame_timer = None
        self._fase = "imagem"
        self._largura = 1
        self._altura = 1
        self._imagem_atual = None
        self._imagem_tk = None
        self._creditos_tk = []
        self._canvas_imagem_id = None
        self._gif = None
        self._indice_quadro = 0
        self._duracao_quadro = 100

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

        animacao = self._abrir_gif(gif_candidatos)
        if animacao is not None:
            (
                self._gif,
                self._imagem_atual,
                self._duracao_quadro,
            ) = animacao
        else:
            self._imagem_atual = self._carregar_imagem(
                (
                    caminhos_app.caminho_recurso(
                        "assets", "images", "tela_inicial", "nutrilab_splash.jpg"
                    ),
                    Path(__file__).resolve().parent
                    / "assets" / "images" / "tela_inicial" / "nutrilab_splash.jpg",
                ),
                (1280, 720),
                self.cor_branco,
            ).convert("RGBA")

        self.canvas.bind("<Configure>", self._redimensionar, add="+")
        # O primeiro quadro começa no primeiro ciclo da interface, sem espera
        # temporizada e sem decodificar previamente todos os quadros do GIF.
        self._timer_owner.after_idle(self._iniciar)

    @staticmethod
    def _abrir_gif(candidatos):
        """Abre o GIF e decodifica somente o primeiro quadro inicialmente."""
        for candidato in candidatos:
            animacao = None
            try:
                caminho = Path(candidato)
                if not caminho.is_file():
                    continue

                animacao = Image.open(caminho)
                if getattr(animacao, "format", "").upper() != "GIF":
                    animacao.close()
                    continue

                animacao.seek(0)
                primeiro_quadro = animacao.convert("RGBA").copy()
                duracao = max(20, int(animacao.info.get("duration") or 100))

                # Confere somente o próximo quadro: consultar n_frames força o
                # Pillow a percorrer todo o GIF e atrasa desnecessariamente a abertura.
                try:
                    animacao.seek(1)
                except EOFError:
                    animacao.close()
                    continue
                animacao.seek(0)
                return animacao, primeiro_quadro, duracao
            except (OSError, TypeError, ValueError):
                if animacao is not None:
                    try:
                        animacao.close()
                    except OSError:
                        pass
        return None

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
    def _compor_imagem_sem_ampliar(imagem, largura, altura, fundo):
        """Centraliza a arte sem ampliar seus pixels e sem deformar a proporção."""
        largura = max(1, int(largura))
        altura = max(1, int(altura))
        imagem = imagem.convert("RGBA")
        escala = min(
            1.0,
            largura / max(1, imagem.width),
            altura / max(1, imagem.height),
        )
        if escala < 1.0:
            novo_tamanho = (
                max(1, round(imagem.width * escala)),
                max(1, round(imagem.height * escala)),
            )
            imagem = imagem.resize(novo_tamanho, Image.Resampling.LANCZOS)

        tela = Image.new("RGBA", (largura, altura), fundo)
        posicao = (
            (largura - imagem.width) // 2,
            (altura - imagem.height) // 2,
        )
        tela.alpha_composite(imagem, dest=posicao)
        return tela.convert("RGB")

    def _iniciar(self):
        if not self._ativo or self._fase != "imagem":
            return
        self._renderizar()

        if self._gif is None:
            # Só o fallback estático usa tempo fixo. O GIF animado é controlado
            # quadro a quadro e só libera os créditos depois do último quadro.
            self._timer = self._timer_owner.after(
                self.DURACAO_IMAGEM_FALLBACK_MS, self._mostrar_creditos
            )
            return

        self._agendar_proximo_quadro()

    def _agendar_proximo_quadro(self):
        if (
            not self._ativo
            or self._fase != "imagem"
            or self._gif is None
        ):
            return
        self._frame_timer = self._timer_owner.after(
            max(20, int(self._duracao_quadro)),
            self._avancar_quadro,
        )

    def _avancar_quadro(self):
        self._frame_timer = None
        if (
            not self._ativo
            or self._fase != "imagem"
            or self._gif is None
        ):
            return

        proximo = self._indice_quadro + 1
        try:
            # O leitor encerra com EOFError no fim real do GIF. Como cada quadro
            # só é buscado após cumprir sua duração, o último também é exibido
            # integralmente antes de mostrar os créditos.
            self._gif.seek(proximo)
            self._imagem_atual = self._gif.convert("RGBA").copy()
            self._indice_quadro = proximo
            self._duracao_quadro = max(
                20, int(self._gif.info.get("duration") or 100)
            )
            self._renderizar()
        except (OSError, EOFError, ValueError):
            # EOF normal inicia os créditos; falha de leitura também não pode
            # deixar a abertura presa indefinidamente.
            self._mostrar_creditos()
            return

        self._agendar_proximo_quadro()

    def _cancelar_frame_timer(self):
        if self._frame_timer is not None:
            try:
                self._timer_owner.after_cancel(self._frame_timer)
            except (tk.TclError, AttributeError):
                pass
            self._frame_timer = None

    def _cancelar_timer(self):
        if self._timer is not None:
            try:
                self._timer_owner.after_cancel(self._timer)
            except (tk.TclError, AttributeError):
                pass
            self._timer = None

    def _fechar_gif(self):
        animacao = self._gif
        self._gif = None
        if animacao is not None:
            try:
                animacao.close()
            except (OSError, AttributeError):
                pass

    def _mostrar_creditos(self):
        if not self._ativo or self._fase != "imagem":
            return
        self._timer = None
        self._cancelar_frame_timer()
        self._fechar_gif()
        self._fase = "creditos"

        # Agenda a entrada na Visão geral antes de desenhar os créditos.
        # Um problema visual nunca poderá deixar o programa preso nesta tela.
        self._timer = self._timer_owner.after(
            self.TEMPO_CREDITOS_MS, self._concluir
        )
        try:
            self._renderizar()
        except (tk.TclError, OSError, TypeError, ValueError):
            # Mantém todos os créditos legíveis mesmo se uma operação de desenho
            # avançada falhar em uma versão/plataforma específica do Tk.
            self._renderizar_creditos_fallback()

    def _renderizar_creditos_fallback(self):
        """Desenha os créditos com opções básicas e portáveis do Canvas."""
        if not self._ativo or self._largura <= 1 or self._altura <= 1:
            return
        self.canvas.delete("all")
        self._canvas_imagem_id = None
        self._creditos_tk = []
        centro_x = self._largura / 2
        largura = min(round(self._largura * 0.84), 1000)
        escala = min(self._altura, self._largura * 0.78)

        linhas = (
            ("IDEALIZAÇÃO E DESENVOLVIMENTO", 0.22, max(10, round(escala * 0.018)), self.cor_cinza),
            ("THIAGO DA SILVA SANTOS", 0.36, max(20, min(44, round(escala * 0.048))), self.cor_marca_inicio),
            ("NEIS BILA DE ALENCAR", 0.45, max(16, min(34, round(escala * 0.036))), self.cor_marca_fim),
            (self.TEXTO_DIREITOS, 0.59, max(11, round(escala * 0.018)), self.cor_texto),
            ("UFRN • FACISA", 0.70, max(16, round(escala * 0.029)), self.cor_institucional),
            (self.TEXTO_INSTITUICAO, 0.765, max(10, round(escala * 0.014)), self.cor_institucional),
            (self.TEXTO_UNIDADE, 0.805, max(9, round(escala * 0.012)), self.cor_institucional),
            ("2026", 0.87, max(11, round(escala * 0.017)), self.cor_cinza),
        )
        for texto, posicao_y, tamanho, cor in linhas:
            self.canvas.create_text(
                centro_x,
                self._altura * posicao_y,
                text=texto,
                fill=cor,
                font=("Segoe UI", tamanho, "bold" if texto.startswith(("IDEALIZAÇÃO", "THIAGO", "UFRN")) else "normal"),
                anchor="center",
                width=largura,
                justify="center",
            )

    def _concluir(self):
        if not self._ativo or self._concluido:
            return
        self._concluido = True
        self._timer = None
        self._cancelar_frame_timer()
        self._fechar_gif()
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
        mascara = Image.new(
            "L", (largura + margem * 2, altura + margem * 2), 0
        )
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
        gradiente.putalpha(mascara)
        return ImageTk.PhotoImage(gradiente)

    def _redimensionar(self, evento=None):
        if evento is None:
            return
        largura = int(getattr(evento, "width", 0))
        altura = int(getattr(evento, "height", 0))
        if largura > 1 and altura > 1:
            self._largura, self._altura = largura, altura
            self._renderizar()

    def _desenhar_linha_creditos(self, centro_x, centro_y, largura):
        self.canvas.create_line(
            centro_x - largura / 2,
            centro_y,
            centro_x + largura / 2,
            centro_y,
            fill=self.cor_divisor,
            width=1,
            capstyle=tk.ROUND,
        )

    def _renderizar(self):
        if not self._ativo or self._largura <= 1 or self._altura <= 1:
            return

        if self._fase == "imagem":
            quadro = self._compor_imagem_sem_ampliar(
                self._imagem_atual,
                self._largura,
                self._altura,
                self.cor_branco,
            )
            self._imagem_tk = ImageTk.PhotoImage(quadro)
            if self._canvas_imagem_id is None:
                self._canvas_imagem_id = self.canvas.create_image(
                    self._largura / 2,
                    self._altura / 2,
                    image=self._imagem_tk,
                    anchor="center",
                )
            else:
                self.canvas.coords(
                    self._canvas_imagem_id,
                    self._largura / 2,
                    self._altura / 2,
                )
                self.canvas.itemconfigure(
                    self._canvas_imagem_id, image=self._imagem_tk
                )
            return

        self.canvas.delete("all")
        self._canvas_imagem_id = None
        self._creditos_tk = []

        centro_x = self._largura / 2
        largura_bloco = min(round(self._largura * 0.84), 900)
        largura_texto = max(180, largura_bloco)
        escala = min(self._altura, self._largura * 0.78)

        self._desenhar_linha_creditos(
            centro_x,
            self._altura * 0.245,
            min(54, self._largura * 0.12),
        )
        self.canvas.create_text(
            centro_x,
            self._altura * 0.292,
            text="IDEALIZAÇÃO E DESENVOLVIMENTO",
            fill=self.cor_cinza,
            font=("Segoe UI", max(9, round(escala * 0.014)), "bold"),
            anchor="center",
        )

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
            centro_x,
            self._altura * 0.555,
            min(76, self._largura * 0.16),
        )
        self.canvas.create_text(
            centro_x,
            self._altura * 0.625,
            text=self.TEXTO_DIREITOS,
            fill=self.cor_texto,
            font=("Segoe UI", max(11, round(escala * 0.018)), "normal"),
            anchor="center",
            width=largura_texto,
            justify="center",
        )
        self.canvas.create_text(
            centro_x,
            self._altura * 0.715,
            text="UFRN • FACISA",
            fill=self.cor_institucional,
            font=("Segoe UI Semibold", max(16, round(escala * 0.029)), "bold"),
            anchor="center",
        )
        self.canvas.create_text(
            centro_x,
            self._altura * 0.765,
            text=self.TEXTO_INSTITUICAO,
            fill=self.cor_institucional,
            font=("Segoe UI", max(10, round(escala * 0.014)), "normal"),
            anchor="center",
            width=largura_texto,
            justify="center",
        )
        self.canvas.create_text(
            centro_x,
            self._altura * 0.805,
            text=self.TEXTO_UNIDADE,
            fill=self.cor_institucional,
            font=("Segoe UI", max(9, round(escala * 0.012)), "normal"),
            anchor="center",
            width=largura_texto,
            justify="center",
        )
        self.canvas.create_text(
            centro_x,
            self._altura * 0.87,
            text="2026",
            fill=self.cor_cinza,
            font=("Segoe UI", max(11, round(escala * 0.017)), "normal"),
            anchor="center",
        )

    def parar(self):
        """Cancela callbacks e libera o arquivo GIF antes de destruir a tela."""
        self._ativo = False
        self._cancelar_timer()
        self._cancelar_frame_timer()
        self._fechar_gif()
        self._ao_concluir = None
