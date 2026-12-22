# -*- coding: utf-8 -*-
"""Diálogo único de autenticação HTTP administrativa no próprio desktop.

A sessão guarda apenas a URL nas configurações locais. Login, senha e token
permanecem em memória e a senha é apagada do campo antes da requisição.
"""
import customtkinter as ctk
from tkinter import messagebox

import tema
import ui_workers
from mobile.desktop_api_session import SessaoDesktopAPI


def obter_sessao_desktop_api(app, db_path):
    """Retorna a sessão administrativa compartilhada pelo objeto principal."""
    sessao = getattr(app, "_sessao_api_mobile", None)
    if not isinstance(sessao, SessaoDesktopAPI) or sessao.db_path != str(db_path):
        sessao = SessaoDesktopAPI(db_path)
        setattr(app, "_sessao_api_mobile", sessao)
    return sessao


def _existe(widget):
    try:
        return bool(widget is not None and widget.winfo_exists())
    except Exception:
        return False


def abrir_dialogo_conexao_http(
    app,
    db_path,
    *,
    ao_conectar=None,
    ao_fechar=None,
    status_widget=None,
    titulo="Conectar ao servidor NutriLab",
):
    """Abre a janela de login no desktop e chama ao_conectar(api, usuario) após sucesso."""
    sessao = obter_sessao_desktop_api(app, db_path)
    if sessao.conectada:
        if callable(ao_conectar):
            ao_conectar(sessao.cliente, sessao.usuario or {})
        return getattr(app, "_janela_conexao_http", None)

    existente = getattr(app, "_janela_conexao_http", None)
    if _existe(existente):
        callbacks = getattr(existente, "_nutrilab_callbacks", None)
        if isinstance(callbacks, dict):
            if callable(ao_conectar):
                callbacks.setdefault("conectar", []).append(ao_conectar)
            if callable(ao_fechar):
                callbacks.setdefault("fechar", []).append(ao_fechar)
        try:
            existente.deiconify()
            existente.lift()
            existente.focus_force()
        except Exception:
            pass
        return existente

    callbacks = {"conectar": [], "fechar": []}
    if callable(ao_conectar):
        callbacks["conectar"].append(ao_conectar)
    if callable(ao_fechar):
        callbacks["fechar"].append(ao_fechar)

    janela = ctk.CTkToplevel(app)
    janela._nutrilab_callbacks = callbacks
    janela.title(titulo)
    janela.geometry("470x350")
    janela.transient(app)
    janela.grab_set()
    setattr(app, "_janela_conexao_http", janela)

    ctk.CTkLabel(
        janela, text="Sessão administrativa HTTP",
        font=ctk.CTkFont(size=19, weight="bold"), text_color=tema.VERDE_ESC,
    ).pack(anchor="w", padx=22, pady=(20, 4))
    ctk.CTkLabel(
        janela,
        text="Informe o endereço do servidor e uma conta Administrador. "
             "A senha e o token não serão gravados no computador.",
        font=ctk.CTkFont(size=12), text_color=tema.SUAVE,
        wraplength=420, justify="left",
    ).pack(anchor="w", padx=22, pady=(0, 14))

    ctk.CTkLabel(janela, text="Endereço HTTP").pack(anchor="w", padx=22)
    ent_url = ctk.CTkEntry(janela, width=420)
    ent_url.pack(fill="x", padx=22, pady=(2, 8))
    ent_url.insert(0, sessao.url_configurada)

    ctk.CTkLabel(janela, text="Login").pack(anchor="w", padx=22)
    ent_login = ctk.CTkEntry(janela, width=420)
    ent_login.pack(fill="x", padx=22, pady=(2, 8))

    ctk.CTkLabel(janela, text="Senha").pack(anchor="w", padx=22)
    ent_senha = ctk.CTkEntry(janela, width=420, show="*")
    ent_senha.pack(fill="x", padx=22, pady=(2, 12))

    acoes = ctk.CTkFrame(janela, fg_color="transparent")
    acoes.pack(fill="x", padx=22, pady=(2, 16))
    estado = {"ocupado": False, "fechado": False, "finalizado": False}

    def notificar_fechamento():
        if estado["finalizado"]:
            return
        estado["finalizado"] = True
        if getattr(app, "_janela_conexao_http", None) is janela:
            setattr(app, "_janela_conexao_http", None)
        for callback in tuple(callbacks.get("fechar", ())):
            try:
                callback()
            except Exception:
                pass
        callbacks["fechar"].clear()

    def fechar():
        if estado["fechado"]:
            return
        estado["fechado"] = True
        try:
            janela.grab_release()
            janela.destroy()
        except Exception:
            pass
        notificar_fechamento()

    def conectar():
        if estado["ocupado"]:
            return
        url = ent_url.get().strip()
        login = ent_login.get().strip()
        senha = ent_senha.get()
        if not url or not login or not senha:
            messagebox.showwarning(
                "Conectar servidor", "Informe o endereço, o login e a senha.",
                parent=janela,
            )
            return
        ent_senha.delete(0, "end")
        estado["ocupado"] = True
        botao_conectar.configure(state="disabled")
        try:
            if status_widget is not None and _existe(status_widget):
                status_widget.configure(text="Autenticando no servidor HTTP…")
        except Exception:
            pass

        def trabalho():
            return sessao.conectar(url, login, senha)

        def sucesso(usuario):
            api = sessao.cliente
            fechar()
            for callback in tuple(callbacks.get("conectar", ())):
                try:
                    callback(api, usuario)
                except Exception as exc:
                    messagebox.showwarning(
                        "Servidor conectado",
                        "A sessão foi autenticada, mas uma tela não conseguiu retomar a operação: %s" % exc,
                        parent=app,
                    )
            callbacks["conectar"].clear()

        def erro(exc):
            estado["ocupado"] = False
            if _existe(janela):
                botao_conectar.configure(state="normal")
                messagebox.showwarning("Conectar servidor", str(exc), parent=janela)
                try:
                    if status_widget is not None and _existe(status_widget):
                        status_widget.configure(text="Não foi possível autenticar no servidor HTTP.")
                except Exception:
                    pass

        def finalizar():
            estado["ocupado"] = False

        ui_workers.executar_em_segundo_plano(
            app, trabalho, ao_sucesso=sucesso, ao_erro=erro,
            ao_finalizar=finalizar, nome="nutrilab-desktop-login-http",
        )

    botao_conectar = ctk.CTkButton(
        acoes, text="Conectar", command=conectar, width=130,
        height=tema.ALTURA_CONTROLE, fg_color=tema.AZUL,
        hover_color=tema.AZUL_HOVER, font=tema.fonte(12, "bold"),
    )
    botao_conectar.pack(side="left")
    ctk.CTkButton(
        acoes, text="Cancelar", command=fechar, width=110,
        height=tema.ALTURA_CONTROLE, fg_color=tema.SUAVE,
        hover_color=tema.BORDA, text_color=tema.TEXTO,
    ).pack(side="right")
    janela.protocol("WM_DELETE_WINDOW", fechar)
    ent_login.focus_set()
    return janela
