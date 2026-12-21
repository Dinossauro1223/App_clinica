# -*- coding: utf-8 -*-
"""Interface para cadastrar modelos de conduta e aplicá-los individualmente aos pacientes."""
from __future__ import annotations

import os
from pathlib import Path
import sqlite3
import mimetypes
import tkinter as tk
from tkinter import filedialog, messagebox

import customtkinter as ctk

import condutas_paciente as cp
import tema
from ui_textbox import AutoGrowTextbox


VERDE = tema.VERDE
VERDE_ESC = tema.VERDE_ESC
VERDE_HOVER = tema.VERDE_HOVER
ROTULO_MODO_DOCUMENTO = {
    "Editável — pode ser individualizado para o paciente": "editavel",
    "Congelado — material geral, sem edição do conteúdo": "congelado",
}
MODO_DOCUMENTO_ROTULO = {v: k for k, v in ROTULO_MODO_DOCUMENTO.items()}
CINZA = tema.SUAVE
AZUL = tema.AZUL
AZUL_HOVER = tema.AZUL_HOVER
ERRO = tema.ERRO


def _botao(master, texto, comando, largura=130, cor=VERDE, hover=VERDE_HOVER):
    return ctk.CTkButton(
        master, text=texto, command=comando, width=largura, height=32,
        corner_radius=tema.RAIO_CONTROLE, fg_color=cor, hover_color=hover,
        text_color=tema.BRANCO, font=tema.fonte(12, "bold"),
    )


def _fechar_modal(janela):
    try:
        janela.grab_release()
    except (AttributeError, tk.TclError):
        pass
    janela.destroy()


class DialogEditarConduta(ctk.CTkToplevel):
    """Editor de um modelo, com um arquivo opcional anexado ao tipo de conduta."""

    def __init__(self, pai, db_path, modelo=None, ao_salvar=None):
        super().__init__(pai)
        self.db = db_path
        self.modelo = dict(modelo) if modelo else None
        self.ao_salvar = ao_salvar
        self._arquivo_nome = self.modelo.get("arquivo_nome") if self.modelo else None
        self._arquivo_mime = self.modelo.get("arquivo_mime") if self.modelo else None
        self._arquivo_bytes = self.modelo.get("arquivo_conteudo") if self.modelo else None
        self._arquivo_modo = (self.modelo.get("arquivo_modo") if self.modelo else None) or "editavel"
        self.title("Editar modelo de conduta" if modelo else "Nova conduta")
        self.geometry("760x730")
        self.minsize(620, 560)
        self.transient(pai)
        self.grab_set()

        ctk.CTkLabel(
            self, text="Cadastro de modelo de conduta", font=tema.fonte(21, "bold"),
            text_color=VERDE_ESC,
        ).pack(anchor="w", padx=22, pady=(18, 5))
        ctk.CTkLabel(
            self,
            text="O modelo fica disponível para aplicação manual. O catálogo começa vazio. "
                 "A edição futura não altera cópias já aplicadas aos pacientes.",
            wraplength=700, justify="left", text_color=tema.SUAVE,
        ).pack(anchor="w", padx=22, pady=(0, 14))

        ctk.CTkLabel(self, text="Título exibido no menu de condutas:", font=tema.fonte(12, "bold")
                     ).pack(anchor="w", padx=22, pady=(0, 4))
        self.e_titulo = ctk.CTkEntry(self, height=36, placeholder_text="Ex.: Orientação para dieta pastosa")
        self.e_titulo.pack(fill="x", padx=22)
        if self.modelo:
            self.e_titulo.insert(0, self.modelo.get("titulo") or "")

        ctk.CTkLabel(self, text="Texto da conduta:", font=tema.fonte(12, "bold")
                     ).pack(anchor="w", padx=22, pady=(14, 4))
        self.t_texto = AutoGrowTextbox(self, height=250, wrap="word", border_width=1, border_color=tema.BORDA)
        if self.modelo:
            self.t_texto.insert("1.0", self.modelo.get("texto") or "")
        self.t_texto.pack(fill="both", expand=True, padx=22, pady=(0, 12))

        anexo = ctk.CTkFrame(self, fg_color=tema.FUNDO, corner_radius=10)
        anexo.pack(fill="x", padx=22, pady=(0, 12))
        ctk.CTkLabel(anexo, text="Documento vinculado a este tipo de conduta (opcional):",
                     font=tema.fonte(12, "bold")).pack(anchor="w", padx=12, pady=(10, 3))
        ctk.CTkLabel(
            anexo,
            text="Defina como o documento entrará no DOCX gerado na alta:",
            text_color=tema.SUAVE,
        ).pack(anchor="w", padx=12, pady=(0, 3))
        self.cb_modo_documento = ctk.CTkComboBox(
            anexo, values=list(ROTULO_MODO_DOCUMENTO), state="readonly", width=640,
        )
        self.cb_modo_documento.pack(anchor="w", padx=12, pady=(0, 8))
        self.cb_modo_documento.set(MODO_DOCUMENTO_ROTULO.get(self._arquivo_modo, list(ROTULO_MODO_DOCUMENTO)[0]))
        self.lbl_arquivo = ctk.CTkLabel(
            anexo,
            text=("Documento atual: " + self._arquivo_nome) if self._arquivo_nome else "Nenhum documento anexado.",
            text_color=tema.SUAVE, anchor="w", justify="left", wraplength=650,
        )
        self.lbl_arquivo.pack(fill="x", padx=12, pady=(0, 6))
        botoes_anexo = ctk.CTkFrame(anexo, fg_color="transparent")
        botoes_anexo.pack(fill="x", padx=8, pady=(0, 10))
        _botao(botoes_anexo, "Anexar documento", self._selecionar_arquivo, 160, AZUL, AZUL_HOVER
               ).pack(side="left", padx=4)
        _botao(botoes_anexo, "Remover anexo", self._remover_anexo, 130, CINZA, CINZA
               ).pack(side="left", padx=4)

        rodape = ctk.CTkFrame(self, fg_color="transparent")
        rodape.pack(fill="x", padx=22, pady=(0, 16))
        _botao(rodape, "Cancelar", lambda: _fechar_modal(self), 110, CINZA, CINZA
               ).pack(side="right", padx=(6, 0))
        _botao(rodape, "Salvar modelo", self._salvar, 140).pack(side="right")

        self.protocol("WM_DELETE_WINDOW", lambda: _fechar_modal(self))

    def _selecionar_arquivo(self):
        caminho = filedialog.askopenfilename(
            parent=self,
            title="Anexar documento à conduta",
            filetypes=[
                ("Documentos e imagens", "*.pdf *.doc *.docx *.odt *.rtf *.txt *.csv *.xls *.xlsx *.ppt *.pptx *.png *.jpg *.jpeg"),
                ("Todos os arquivos", "*.*"),
            ],
        )
        if not caminho:
            return
        try:
            tamanho = os.path.getsize(caminho)
            if tamanho > cp.MAX_ANEXO_BYTES:
                raise cp.ErroCondutasPaciente("O arquivo ultrapassa o limite de 25 MB.")
            with open(caminho, "rb") as arquivo:
                dados = arquivo.read(cp.MAX_ANEXO_BYTES + 1)
            nome = os.path.basename(caminho)
            mime = mimetypes.guess_type(nome)[0] or "application/octet-stream"
        except (OSError, cp.ErroCondutasPaciente) as erro:
            messagebox.showerror("Anexo", str(erro), parent=self)
            return
        self._arquivo_nome, self._arquivo_mime, self._arquivo_bytes = nome, mime, dados
        if os.path.splitext(nome)[1].lower() in {".png", ".jpg", ".jpeg"}:
            self.cb_modo_documento.set(ROTULO_MODO_DOCUMENTO["congelado"])
        self.lbl_arquivo.configure(text="Documento selecionado: " + nome, text_color=VERDE_ESC)

    def _remover_anexo(self):
        self._arquivo_nome = self._arquivo_mime = self._arquivo_bytes = None
        self._arquivo_modo = "editavel"
        self.cb_modo_documento.set(ROTULO_MODO_DOCUMENTO["editavel"])
        self.lbl_arquivo.configure(text="Nenhum documento anexado.", text_color=tema.SUAVE)

    def _salvar(self):
        try:
            titulo = self.e_titulo.get().strip()
            texto = self.t_texto.get("1.0", "end").strip()
            id_conduta = cp.salvar_modelo(
                self.db, titulo, texto,
                id_conduta=self.modelo.get("id_conduta") if self.modelo else None,
                arquivo_nome=self._arquivo_nome,
                arquivo_mime=self._arquivo_mime,
                arquivo_conteudo=self._arquivo_bytes,
                arquivo_modo=ROTULO_MODO_DOCUMENTO.get(self.cb_modo_documento.get(), "editavel"),
            )
        except (cp.ErroCondutasPaciente, OSError, ValueError) as erro:
            messagebox.showwarning("Modelo de conduta", str(erro), parent=self)
            return
        messagebox.showinfo("Modelo de conduta", "Modelo salvo e disponível no menu de aplicação.", parent=self)
        if callable(self.ao_salvar):
            self.ao_salvar(id_conduta)
        _fechar_modal(self)


class DialogGerenciarCondutas(ctk.CTkToplevel):
    """Catálogo de modelos criado pelo usuário, sem itens pré-cadastrados."""

    def __init__(self, pai, db_path, ao_fechar=None):
        super().__init__(pai)
        self.db = db_path
        self.ao_fechar = ao_fechar
        self.title("Modelos de conduta")
        self.geometry("760x620")
        self.minsize(620, 460)
        self.transient(pai)

        cab = ctk.CTkFrame(self, fg_color="transparent")
        cab.pack(fill="x", padx=20, pady=(18, 8))
        ctk.CTkLabel(cab, text="Modelos de conduta", font=tema.fonte(21, "bold"),
                     text_color=VERDE_ESC).pack(side="left")
        _botao(cab, "Nova conduta", self._novo, 140).pack(side="right")
        ctk.CTkLabel(
            self,
            text="Cadastre apenas os tipos de conduta que a equipe realmente utiliza. "
                 "Título e texto são definidos pela equipe; o documento é opcional.",
            wraplength=700, justify="left", text_color=tema.SUAVE,
        ).pack(anchor="w", padx=22, pady=(0, 10))
        self.lista = ctk.CTkScrollableFrame(self, fg_color=tema.FUNDO, corner_radius=10)
        self.lista.pack(fill="both", expand=True, padx=18, pady=(0, 10))
        self.lbl_estado = ctk.CTkLabel(self, text="", text_color=tema.SUAVE, anchor="w")
        self.lbl_estado.pack(fill="x", padx=22, pady=(0, 12))
        self._recarregar()
        self.protocol("WM_DELETE_WINDOW", self._fechar)

    def _recarregar(self):
        for widget in self.lista.winfo_children():
            widget.destroy()
        try:
            modelos = cp.listar_modelos(self.db)
        except (cp.ErroCondutasPaciente, OSError, ValueError, sqlite3.Error) as erro:
            self.lbl_estado.configure(text=str(erro), text_color=ERRO)
            return
        if not modelos:
            ctk.CTkLabel(
                self.lista,
                text="Nenhuma conduta cadastrada. Use “Nova conduta” para criar o primeiro modelo.",
                text_color=tema.SUAVE, justify="center", wraplength=560,
            ).pack(fill="x", padx=16, pady=34)
            self.lbl_estado.configure(text="Catálogo vazio. Nenhuma conduta será aplicada automaticamente.")
            return
        for modelo in modelos:
            linha = ctk.CTkFrame(self.lista, fg_color=tema.BRANCO, corner_radius=8)
            linha.pack(fill="x", padx=6, pady=5)
            conteudo = ctk.CTkFrame(linha, fg_color="transparent")
            conteudo.pack(side="left", fill="x", expand=True, padx=10, pady=8)
            ctk.CTkLabel(conteudo, text=modelo["titulo"], font=tema.fonte(13, "bold"),
                         text_color=VERDE_ESC, anchor="w").pack(fill="x")
            modo_doc = modelo.get("arquivo_modo") or "editavel"
            detalhe_doc = (
                ("Documento anexado: " + modelo["arquivo_nome"] + " · "
                 + ("EDITÁVEL" if modo_doc == "editavel" else "CONGELADO"))
                if modelo.get("arquivo_nome") else "Sem documento anexado"
            )
            ctk.CTkLabel(
                conteudo, text=detalhe_doc, text_color=tema.SUAVE, anchor="w",
            ).pack(fill="x")
            acoes = ctk.CTkFrame(linha, fg_color="transparent")
            acoes.pack(side="right", padx=8, pady=6)
            _botao(
                acoes, "Editar",
                lambda m=modelo: self._editar(m), 78, AZUL, AZUL_HOVER,
            ).pack(side="left", padx=3)
            _botao(
                acoes, "Arquivar",
                lambda mid=modelo["id_conduta"], titulo=modelo["titulo"]: self._arquivar(mid, titulo),
                90, ERRO, ERRO,
            ).pack(side="left", padx=3)
        self.lbl_estado.configure(text=f"{len(modelos)} modelo(s) ativo(s).")

    def _novo(self):
        DialogEditarConduta(self, self.db, ao_salvar=lambda _id: self._recarregar())

    def _editar(self, modelo):
        completo = cp.obter_modelo(self.db, modelo["id_conduta"])
        if completo:
            DialogEditarConduta(self, self.db, completo, ao_salvar=lambda _id: self._recarregar())

    def _arquivar(self, id_conduta, titulo):
        if not messagebox.askyesno(
            "Arquivar modelo",
            f"Retirar “{titulo}” do menu de aplicação? "
            "As condutas já aplicadas e seus documentos continuarão no histórico dos pacientes.",
            parent=self,
        ):
            return
        try:
            cp.arquivar_modelo(self.db, id_conduta)
        except (cp.ErroCondutasPaciente, OSError, ValueError) as erro:
            messagebox.showerror("Modelos de conduta", str(erro), parent=self)
            return
        self._recarregar()

    def _fechar(self):
        if callable(self.ao_fechar):
            self.ao_fechar()
        _fechar_modal(self)


class DialogAplicarCondutas(ctk.CTkToplevel):
    """Aplicação opcional de condutas manuais ao registro selecionado."""

    def __init__(self, pai, db_path, registro, leito):
        super().__init__(pai)
        self.app, self.db = pai, db_path
        self.registro, self.leito = dict(registro), dict(leito)
        self.title("Aplicar condutas ao paciente")
        self.geometry("900x760")
        self.minsize(700, 560)
        self.transient(pai)
        self.grab_set()

        ctk.CTkLabel(
            self, text="Aplicar condutas ao paciente", font=tema.fonte(21, "bold"),
            text_color=VERDE_ESC,
        ).pack(anchor="w", padx=20, pady=(16, 2))
        ctk.CTkLabel(
            self,
            text=f'{self.registro.get("nome_paciente") or "Paciente"} · Leito {self.leito.get("codigo") or ""} · '
                 f'{self.leito.get("setor") or self.registro.get("setor") or ""}',
            font=tema.fonte(12, "bold"), text_color=tema.SUAVE,
        ).pack(anchor="w", padx=20, pady=(0, 10))

        # Mostra os títulos das sugestões automáticas que correspondem aos dados clínicos
        # atuais e oferece abertura do fluxo já existente para revisão profissional.
        frame_alertas = ctk.CTkFrame(self, fg_color=tema.LARANJA_CLARO, border_width=1,
                                     border_color=tema.LARANJA, corner_radius=10)
        frame_alertas.pack(fill="x", padx=18, pady=(0, 8))
        self.lbl_sugestoes = ctk.CTkLabel(
            frame_alertas, text="", text_color=tema.TEXTO, anchor="w",
            justify="left", wraplength=820, font=ctk.CTkFont(size=11),
        )
        self.lbl_sugestoes.pack(side="left", fill="x", expand=True, padx=12, pady=9)
        _botao(frame_alertas, "Revisar sugestões", self._abrir_sugestoes, 145,
               tema.LARANJA, tema.LARANJA).pack(side="right", padx=10, pady=6)
        self._atualizar_sugestoes()

        seletor = ctk.CTkFrame(self, fg_color=tema.FUNDO, corner_radius=10)
        seletor.pack(fill="x", padx=18, pady=(0, 10))
        ctk.CTkLabel(
            seletor, text="Aplicação manual (opcional)",
            font=tema.fonte(13, "bold"), text_color=VERDE_ESC,
        ).pack(anchor="w", padx=12, pady=(9, 3))
        ctk.CTkLabel(
            seletor,
            text="Escolha um modelo cadastrado. Aplicar uma conduta não dá alta ao paciente e não é obrigatório.",
            text_color=tema.SUAVE, wraplength=800, justify="left",
        ).pack(anchor="w", padx=12, pady=(0, 7))
        linha = ctk.CTkFrame(seletor, fg_color="transparent")
        linha.pack(fill="x", padx=10, pady=(0, 10))
        self.cb_modelos = ctk.CTkComboBox(linha, values=[""], state="readonly", width=480)
        self.cb_modelos.pack(side="left", padx=(0, 8))
        self.btn_aplicar = _botao(linha, "Aplicar ao paciente", self._aplicar, 165)
        self.btn_aplicar.pack(side="left", padx=4)
        _botao(linha, "Gerenciar modelos", lambda: DialogGerenciarCondutas(self, self.db, self._recarregar),
               150, AZUL, AZUL_HOVER).pack(side="right", padx=4)

        ctk.CTkLabel(
            self, text="Condutas já aplicadas neste registro",
            font=tema.fonte(13, "bold"), text_color=VERDE_ESC,
        ).pack(anchor="w", padx=22, pady=(0, 5))
        self.lista = ctk.CTkScrollableFrame(self, fg_color=tema.FUNDO, corner_radius=10)
        self.lista.pack(fill="both", expand=True, padx=18, pady=(0, 12))
        rodape = ctk.CTkFrame(self, fg_color="transparent")
        rodape.pack(fill="x", padx=20, pady=(0, 14))
        _botao(rodape, "Fechar", lambda: _fechar_modal(self), 100, CINZA, CINZA
               ).pack(side="right")
        self._mapa_modelos = {}
        self._recarregar()

        self.protocol("WM_DELETE_WINDOW", lambda: _fechar_modal(self))

    def _atualizar_sugestoes(self):
        try:
            import condutas_alta as ca
            catalogo = ca.carregar_catalogo()
            tokens = ca.tokens_do_registro(self.registro)
            aplicaveis = ca.condutas_aplicaveis(catalogo, tokens)
            if not aplicaveis:
                texto = "Sugestões automáticas para este registro: nenhuma conduta específica foi indicada pelos dados preenchidos."
            else:
                titulos = [str(conduta.titulo) for conduta in aplicaveis]
                texto = "Condutas sugeridas para este registro: " + "; ".join(titulos) + "."
            self.lbl_sugestoes.configure(text=texto, text_color=tema.TEXTO)
        except (ImportError, AttributeError, KeyError, OSError, ValueError, sqlite3.Error) as erro:
            self.lbl_sugestoes.configure(
                text="As sugestões automáticas não puderam ser avaliadas: " + str(erro),
                text_color=tema.LARANJA,
            )

    def _abrir_sugestoes(self):
        from condutas_alta_ui import abrir_condutas_alta
        pasta = getattr(self.app, "pasta_condutas_alta", None)

        def restaurar_janela():
            if not self.winfo_exists():
                return
            try:
                self.deiconify()
                self.lift()
            except tk.TclError:
                return
            self._atualizar_sugestoes()
            try:
                self.grab_set()
            except tk.TclError:
                pass

        def ao_fechar():
            restaurar_janela()

        # A revisão existente abre no painel lateral principal. Oculta o modal e
        # libera o grab enquanto o usuário revisa; ao fechar, restaura a aplicação.
        try:
            self.grab_release()
            self.withdraw()
        except (AttributeError, tk.TclError):
            pass
        try:
            janela = abrir_condutas_alta(
                self.app, self.db, self.registro["id_paciente"],
                self.registro.get("nome_paciente") or "",
                pasta(self.registro["id_paciente"]) if callable(pasta) else None,
                ao_fechar=ao_fechar,
            )
        except Exception:
            restaurar_janela()
            raise
        if janela is None:
            restaurar_janela()
        return janela

    def _recarregar(self, _id_novo=None):
        try:
            modelos = cp.listar_modelos(self.db)
            aplicadas = cp.listar_aplicadas(self.db, id_paciente=self.registro["id_paciente"])
        except (cp.ErroCondutasPaciente, OSError, ValueError, sqlite3.Error) as erro:
            messagebox.showerror("Condutas", str(erro), parent=self)
            return
        self._aplicadas = aplicadas
        id_registro_atual = int(self.registro["id_registro"])
        ja_aplicadas_no_registro = {
            int(item["id_conduta"]) for item in aplicadas
            if int(item["id_registro"]) == id_registro_atual
        }
        disponiveis = [
            modelo for modelo in modelos
            if int(modelo["id_conduta"]) not in ja_aplicadas_no_registro
        ]
        self._mapa_modelos = {m["titulo"]: int(m["id_conduta"]) for m in disponiveis}
        titulos = list(self._mapa_modelos)
        self.cb_modelos.configure(values=titulos or [""])
        self.cb_modelos.set(titulos[0] if titulos else "")
        if not titulos:
            self.btn_aplicar.configure(state="disabled")
        else:
            self.btn_aplicar.configure(state="normal")

        for widget in self.lista.winfo_children():
            widget.destroy()
        if not aplicadas:
            ctk.CTkLabel(
                self.lista,
                text="Nenhuma conduta aplicada anteriormente a este paciente. A aplicação é opcional.",
                text_color=tema.SUAVE, justify="center", wraplength=680,
            ).pack(fill="x", padx=14, pady=30)
            return
        for item in aplicadas:
            cartao = ctk.CTkFrame(self.lista, fg_color=tema.BRANCO, corner_radius=8)
            cartao.pack(fill="x", padx=6, pady=5)
            ctk.CTkLabel(
                cartao, text=item["titulo_snapshot"], font=tema.fonte(13, "bold"),
                text_color=VERDE_ESC, anchor="w",
            ).pack(fill="x", padx=12, pady=(9, 2))
            ctk.CTkLabel(
                cartao, text=item.get("texto_snapshot") or "Este modelo não possui texto.",
                text_color=tema.TEXTO, anchor="w", justify="left", wraplength=780,
            ).pack(fill="x", padx=12, pady=(0, 5))
            data = item.get("data_registro") or ""
            meta = "Registro clínico de: " + data
            if item.get("leito_codigo"):
                meta += " · leito " + str(item["leito_codigo"])
            if item.get("setor_nome"):
                meta += " · " + str(item["setor_nome"])
            if item.get("arquivo_nome_snapshot"):
                modo_doc = item.get("arquivo_modo_snapshot") or "editavel"
                meta += " · documento " + ("editável" if modo_doc == "editavel" else "congelado")
            meta += " · aplicada em: " + (item.get("aplicado_em") or "")
            if item.get("aplicado_por"):
                meta += " · por " + item["aplicado_por"]
            ctk.CTkLabel(cartao, text=meta, text_color=tema.SUAVE, anchor="w"
                         ).pack(fill="x", padx=12, pady=(0, 5))
            if item.get("arquivo_nome_snapshot"):
                _botao(
                    cartao, "Salvar documento anexado",
                    lambda doc=dict(item): self._salvar_anexo_aplicado(doc),
                    190, AZUL, AZUL_HOVER,
                ).pack(anchor="w", padx=12, pady=(0, 9))
            else:
                ctk.CTkLabel(cartao, text="Sem documento anexado nesta aplicação.",
                             text_color=tema.SUAVE).pack(anchor="w", padx=12, pady=(0, 9))

    def _aplicar(self):
        titulo = self.cb_modelos.get().strip()
        id_conduta = self._mapa_modelos.get(titulo)
        if not id_conduta:
            messagebox.showinfo("Aplicar condutas", "Cadastre e selecione um modelo antes de aplicar.", parent=self)
            return
        outras_aplicacoes = [
            item for item in getattr(self, "_aplicadas", [])
            if int(item["id_conduta"]) == id_conduta
            and int(item["id_registro"]) != int(self.registro["id_registro"])
        ]
        if outras_aplicacoes and not messagebox.askyesno(
            "Aplicar novamente",
            f"“{titulo}” já foi aplicada anteriormente a este paciente.\n\n"
            "Deseja registrar uma nova aplicação para o registro atual? "
            "A aplicação anterior e seu documento continuarão preservados no histórico.",
            parent=self,
        ):
            return
        por = os.environ.get("USERNAME") or os.environ.get("USER") or ""
        try:
            cp.aplicar_conduta(
                self.db, self.registro["id_registro"], self.registro["id_paciente"],
                id_conduta, por=por,
            )
        except (cp.ErroCondutasPaciente, OSError, ValueError) as erro:
            messagebox.showwarning("Aplicar condutas", str(erro), parent=self)
            return
        self._recarregar()
        messagebox.showinfo("Conduta aplicada", f"“{titulo}” foi registrada no histórico deste paciente.", parent=self)

    def _salvar_anexo_aplicado(self, item):
        try:
            anexo = cp.obter_anexo_aplicado(
                self.db, item["id_aplicacao"], id_paciente=self.registro["id_paciente"],
            )
        except (cp.ErroCondutasPaciente, sqlite3.Error, OSError, ValueError) as erro:
            messagebox.showerror("Documento da conduta", str(erro), parent=self)
            return
        nome = os.path.basename(anexo.get("arquivo_nome_snapshot") or "documento")
        nome_central = "Paciente_%s_Aplicacao_%s_%s" % (
            self.registro["id_paciente"], item["id_aplicacao"], nome
        )
        try:
            import exportacoes
            caminho = exportacoes.gerar_exportacao(
                "Consultas e prontuários/Anexos de condutas",
                nome_central,
                lambda temporario: Path(temporario).write_bytes(
                    bytes(anexo["arquivo_conteudo_snapshot"])
                ),
            )
        except (OSError, ValueError) as erro:
            messagebox.showerror(
                "Documento da conduta",
                f"Não foi possível salvar o anexo em Exportações: {erro}",
                parent=self,
            )
            return
        if messagebox.askyesno(
            "Documento salvo",
            f"O documento foi salvo em Exportações:\n{caminho}\n\nDeseja abri-lo agora?",
            parent=self,
        ):
            try:
                exportacoes.abrir_arquivo(caminho)
            except Exception as erro:
                messagebox.showerror(
                    "Documento da conduta", str(erro), parent=self
                )
