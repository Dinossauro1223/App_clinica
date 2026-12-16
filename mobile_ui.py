# -*- coding: utf-8 -*-
"""Tela 'Mobile (copa)' do NutriLab desktop (criada em 12/11/2026).

Receber o que a copa registrou no celular (o nutricionista confere antes de entrar no mapa) e enviar o mapa do dia para a copa.
Regras e tabelas: docs/mobile/INTEGRACAO_DESKTOP.md. A tela também abre sozinha:  python mobile_ui.py
"""
import os
import hmac
import socket
import webbrowser
from datetime import date, datetime, timedelta, timezone
from contextlib import closing
from tkinter import filedialog, messagebox, ttk

import customtkinter as ctk

from ui_textbox import AutoGrowTextbox

import integracao_mobile as im
import mapa_db as mdb
import ui_workers
import tema
from mobile import servidor as servidor_mobile
from mobile.api_client import ClienteAPI
from mobile.desktop_api_session import ErroSessaoDesktop, SessaoDesktopAPI
from mobile.desktop_http_sync import enviar_mapa_http
from mobile.desktop_http_receive import receber_snapshot_http, decidir_propostas_http

VERDE_ESC, VERDE, VERDE_HOVER = tema.VERDE_ESC, tema.VERDE, tema.VERDE_HOVER
CINZA, CINZA_HOVER, AZUL, AZUL_HOVER, LARANJA, LARANJA_HOVER = (
    tema.SUAVE, tema.SUAVE, tema.AZUL, tema.AZUL_HOVER, tema.LARANJA, tema.LARANJA
)
TIPOS = {"novo": "Novo paciente", "alterado": "Alterado", "troca": "Troca de paciente", "liberar": "Leito liberado"}
ROTULOS = {"nome_paciente": "nome", "idade_anos": "idade", "idade_meses": "meses", "acompanhante": "acompanhante",
           "obs_sim": "gosta", "obs_nao": "não aceita", "consistencia": "consistência", "via": "via"}
TODOS = "Todos os setores"


def _lado_mais_novo(pc, mobile):
    """Retorna pc/mobile/igual sem misturar datetimes com e sem fuso."""
    if not pc and not mobile:
        return "igual"
    if not pc:
        return "mobile"
    if not mobile:
        return "pc"
    try:
        a = datetime.fromisoformat(str(pc).replace("Z", "+00:00"))
        b = datetime.fromisoformat(str(mobile).replace("Z", "+00:00"))
        fuso = timezone(timedelta(hours=-3))
        if a.tzinfo is None:
            a = a.replace(tzinfo=fuso) if fuso else a
        if b.tzinfo is None:
            b = b.replace(tzinfo=fuso) if fuso else b
        return "pc" if a > b else "mobile" if b > a else "igual"
    except (TypeError, ValueError):
        a, b = str(pc).replace("T", " "), str(mobile).replace("T", " ")
        return "pc" if a > b else "mobile" if b > a else "igual"


def _btn(master, texto, comando, largura=160, cor=VERDE, hover=VERDE_HOVER):
    return ctk.CTkButton(master, text=texto, command=comando, width=largura, height=34, fg_color=cor, hover_color=hover,
                         font=ctk.CTkFont(size=13, weight="bold"))


def _resumo(d, extra=None):
    if not d or not d.get("nome_paciente"):
        return "(sem paciente)"
    idade = ("%sa" % d["idade_anos"]) if d.get("idade_anos") is not None else ""
    if d.get("idade_meses"):
        idade += " %sm" % d["idade_meses"]
    partes = [d["nome_paciente"] + (", " + idade.strip() if idade else "")]
    dieta = "Enteral" if d.get("via") == "Enteral" else d.get("consistencia")
    if dieta:
        partes.append(dieta)
    if extra and extra.get("dieta") and not dieta:
        partes.append("dieta: " + extra["dieta"])
    if d.get("acompanhante"):
        partes.append("acompanhante")
    if d.get("obs_sim"):
        partes.append("gosta: " + d["obs_sim"])
    if d.get("obs_nao"):
        partes.append("não aceita: " + d["obs_nao"])
    if extra and extra.get("diagnostico"):
        partes.append("diag.: " + extra["diagnostico"])
    return " · ".join(partes)


class MobileUI:
    """Tela 'Mobile (copa)'. `app` precisa de limpar_area_principal() e area_principal (como o AppClinica)."""

    def __init__(self, app, db_path, base_dir):
        self.app, self.db, self.base_dir = app, db_path, base_dir
        self.data = date.today()
        self.propostas = {}
        self.setores = []
        self.mobile_db = im.caminho_mobile_db(db_path, base_dir)
        sessao = getattr(app, "_sessao_api_mobile", None)
        if not isinstance(sessao, SessaoDesktopAPI) or sessao.db_path != str(db_path):
            sessao = SessaoDesktopAPI(db_path)
            setattr(app, "_sessao_api_mobile", sessao)
        self.sessao_http = sessao
        self._atualizando_banco = False
        self._verificando = False
        self._conectando_http = False
        self._enviando_http = False
        self._decidindo_http = False
        self._comparando_http = False

    # --------------------------------------------------------------- montagem
    def mostrar(self):
        self.app.limpar_area_principal()
        area = self.app.area_principal
        self.mobile_db = im.caminho_mobile_db(self.db, self.base_dir)
        self.setores = mdb.listar_setores(self.db)

        topo = ctk.CTkFrame(area, fg_color="transparent")
        topo.pack(fill="x", padx=20, pady=(15, 2))
        ctk.CTkLabel(topo, text="Mapa e sincronização mobile", font=ctk.CTkFont(size=24, weight="bold"), text_color=VERDE_ESC).pack(side="left")
        _btn(topo, "Voltar ao mapa", self.app.tela_mapa, 130, CINZA, CINZA_HOVER).pack(side="right", padx=6)
        self.btn_sessao_http = _btn(
            topo, "Conectar servidor HTTP", self._abrir_conexao_http,
            165, AZUL, AZUL_HOVER
        )
        self.btn_sessao_http.pack(side="right", padx=6)
        _btn(topo, "Contas de acesso", self._abrir_contas, 145, AZUL, AZUL_HOVER).pack(side="right", padx=6)
        _btn(topo, "Abrir painel web", self._abrir_painel, 140, CINZA, CINZA_HOVER).pack(side="right")
        _btn(topo, "Atividade das copeiras", self._abrir_atividade, 180, AZUL, AZUL_HOVER).pack(side="right", padx=6)
        _btn(topo, "Trocar banco", self._trocar_banco, 120, CINZA, CINZA_HOVER).pack(side="right", padx=6)
        self.lbl_banco = ctk.CTkLabel(area, text="", font=ctk.CTkFont(size=12), text_color=tema.SUAVE, anchor="w", justify="left")
        self.lbl_banco.pack(fill="x", padx=22)

        barra = ctk.CTkFrame(area, fg_color="transparent")
        barra.pack(fill="x", padx=20, pady=(8, 2))
        ctk.CTkLabel(barra, text="Dia:", font=ctk.CTkFont(size=13, weight="bold")).pack(side="left")
        _btn(barra, "◀", lambda: self._mudar_dia(-1), 36).pack(side="left", padx=(6, 2))
        self.ent_data = ctk.CTkEntry(barra, width=110, justify="center")
        self.ent_data.pack(side="left", padx=2)
        self.ent_data.bind("<Return>", lambda _e: self._aplicar_data())
        _btn(barra, "▶", lambda: self._mudar_dia(1), 36).pack(side="left", padx=2)
        _btn(barra, "Hoje", self._hoje, 70, CINZA, CINZA_HOVER).pack(side="left", padx=6)
        ctk.CTkLabel(barra, text="Setor (para enviar):", font=ctk.CTkFont(size=13)).pack(side="left", padx=(20, 4))
        self.cb_setor = ctk.CTkComboBox(barra, values=[TODOS] + [s["nome"] for s in self.setores], width=190, state="readonly")
        self.cb_setor.set(TODOS)
        self.cb_setor.pack(side="left")

        acoes = ctk.CTkFrame(area, fg_color="transparent")
        acoes.pack(fill="x", padx=20, pady=(8, 2))
        _btn(acoes, "Verificar o que chegou do mobile", self._verificar, 250).pack(side="left")
        _btn(acoes, "Comparar PC × Mobile", self._comparar, 190, CINZA, CINZA_HOVER).pack(side="left", padx=8)
        _btn(acoes, "Enviar mapa completo", self._enviar, 190, AZUL, AZUL_HOVER).pack(side="left", padx=8)
        _btn(acoes, "Saldos por estoque", self._ver_estoques_mobile, 170, CINZA, CINZA_HOVER).pack(side="left", padx=8)
        self.lbl_status = ctk.CTkLabel(area, text='Use "Verificar" para ver o que a copa registrou no celular.', anchor="w",
                                       font=ctk.CTkFont(size=13), text_color=VERDE_ESC)
        self.lbl_status.pack(fill="x", padx=22, pady=(4, 2))

        quadro = ctk.CTkFrame(area)
        quadro.pack(fill="both", expand=True, padx=20, pady=4)
        cols = (("setor", "Setor", 110), ("leito", "Leito", 60), ("tipo", "Situação", 150), ("campos", "O que muda", 170),
                ("desktop", "No desktop", 250), ("mobile", "No mobile", 320))
        self.tree = ttk.Treeview(quadro, columns=[c[0] for c in cols], show="headings", height=9, selectmode="extended")
        for chave, titulo, largura in cols:
            self.tree.heading(chave, text=titulo)
            self.tree.column(chave, width=largura, anchor="w")
        sb = ttk.Scrollbar(quadro, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        dec = ctk.CTkFrame(area, fg_color="transparent")
        dec.pack(fill="x", padx=20, pady=2)
        _btn(dec, "Aplicar marcados", self._aplicar, 170).pack(side="left")
        _btn(dec, "Ignorar marcados", self._ignorar, 170, LARANJA, LARANJA_HOVER).pack(side="left", padx=8)
        ctk.CTkLabel(dec, text="Marque com Ctrl/Shift. Trocar de paciente zera os dados clínicos do leito; ignorar uma "
                               "correção da copa a recusa no mobile.", font=ctk.CTkFont(size=12), text_color=tema.SUAVE,
                     wraplength=520, justify="left").pack(side="left", padx=10)
        self.txt = AutoGrowTextbox(area, height=130, font=ctk.CTkFont(size=12))
        self.txt.pack(fill="x", padx=20, pady=(4, 12))
        self._mostrar_data()
        self._atualizar_banco()

    def _atualizar_banco(self):
        """Mostra o estado da API sem abrir o banco operacional do servidor."""
        if self._atualizando_banco:
            return
        self._atualizando_banco = True
        self.lbl_banco.configure(text="Verificando servidor HTTP…")

        def trabalho():
            if self.sessao_http.conectada:
                usuario = self.sessao_http.usuario or {}
                return {
                    "conectado": True,
                    "url": self.sessao_http.url_configurada,
                    "usuario": usuario.get("nome") or usuario.get("login") or "Administrador",
                    "versao": self.sessao_http.cliente.versao_api or "v1",
                }
            api = ClienteAPI(self.sessao_http.url_configurada, timeout=3, cliente="desktop")
            capacidades = api.capacidades()
            versoes = capacidades.get("api", {}).get("supported_versions", [])
            return {
                "conectado": False,
                "url": self.sessao_http.url_configurada,
                "v1": "v1" in versoes,
            }

        def sucesso(estado):
            if not self._widgets_disponiveis():
                return
            if estado["conectado"]:
                self.lbl_banco.configure(
                    text="API HTTP conectada: %s · %s · %s" % (
                        estado["url"], estado["usuario"], estado["versao"]
                    ),
                    text_color=tema.VERDE,
                )
            elif estado["v1"]:
                self.lbl_banco.configure(
                    text="Servidor disponível: %s · sessão administrativa desconectada" % estado["url"],
                    text_color=tema.SUAVE,
                )
            else:
                self.lbl_banco.configure(
                    text="Servidor sem API v1: %s · atualize o servidor antes de enviar por HTTP" % estado["url"],
                    text_color=tema.LARANJA_TEXTO,
                )
            self._atualizar_botao_sessao_http()

        def erro(exc):
            if self._widgets_disponiveis():
                self.lbl_banco.configure(
                    text="Servidor HTTP indisponível (%s): %s" % (
                        self.sessao_http.url_configurada, exc
                    ),
                    text_color=tema.LARANJA_TEXTO,
                )
                self._atualizar_botao_sessao_http()

        def finalizar():
            self._atualizando_banco = False

        return ui_workers.executar_em_segundo_plano(
            self.app,
            trabalho,
            ao_sucesso=sucesso,
            ao_erro=erro,
            ao_finalizar=finalizar,
            nome="nutrilab-mobile-status-api",
        )

    def _atualizar_botao_sessao_http(self):
        try:
            if not self.btn_sessao_http.winfo_exists():
                return
            if self.sessao_http.conectada:
                self.btn_sessao_http.configure(
                    text="Desconectar HTTP", command=self._desconectar_http,
                    fg_color=CINZA, hover_color=CINZA_HOVER,
                )
            else:
                self.btn_sessao_http.configure(
                    text="Conectar servidor HTTP", command=self._abrir_conexao_http,
                    fg_color=AZUL, hover_color=AZUL_HOVER,
                )
        except Exception:
            return

    def _abrir_conexao_http(self):
        """Abre diálogo de login; credenciais são usadas uma vez e não persistidas."""
        if self._conectando_http:
            return
        janela = ctk.CTkToplevel(self.app)
        janela.title("Conectar ao servidor NutriLab")
        janela.geometry("470x330")
        janela.transient(self.app)
        janela.grab_set()

        ctk.CTkLabel(
            janela, text="Sessão administrativa HTTP",
            font=ctk.CTkFont(size=19, weight="bold"), text_color=VERDE_ESC,
        ).pack(anchor="w", padx=22, pady=(20, 4))
        ctk.CTkLabel(
            janela,
            text="Informe o endereço do servidor e uma conta Administrador. "
                 "A senha e o token não serão gravados.",
            font=ctk.CTkFont(size=12), text_color=tema.SUAVE,
            wraplength=420, justify="left",
        ).pack(anchor="w", padx=22, pady=(0, 14))

        ctk.CTkLabel(janela, text="Endereço HTTP").pack(anchor="w", padx=22)
        ent_url = ctk.CTkEntry(janela, width=420)
        ent_url.pack(fill="x", padx=22, pady=(2, 8))
        ent_url.insert(0, self.sessao_http.url_configurada)

        ctk.CTkLabel(janela, text="Login").pack(anchor="w", padx=22)
        ent_login = ctk.CTkEntry(janela, width=420)
        ent_login.pack(fill="x", padx=22, pady=(2, 8))

        ctk.CTkLabel(janela, text="Senha").pack(anchor="w", padx=22)
        ent_senha = ctk.CTkEntry(janela, width=420, show="*")
        ent_senha.pack(fill="x", padx=22, pady=(2, 12))

        acoes = ctk.CTkFrame(janela, fg_color="transparent")
        acoes.pack(fill="x", padx=22, pady=(2, 16))

        def fechar():
            try:
                janela.grab_release()
                janela.destroy()
            except Exception:
                pass

        def conectar():
            if self._conectando_http:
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
            self._conectando_http = True
            botao_conectar.configure(state="disabled")
            self.lbl_status.configure(text="Autenticando no servidor HTTP…")

            def trabalho():
                return self.sessao_http.conectar(url, login, senha)

            def sucesso(usuario):
                fechar()
                self._atualizar_botao_sessao_http()
                self.lbl_banco.configure(
                    text="API HTTP conectada: %s · %s" % (
                        self.sessao_http.url_configurada,
                        usuario.get("nome") or usuario.get("login") or "Administrador",
                    ),
                    text_color=tema.VERDE,
                )
                self.lbl_status.configure(
                    text="Sessão administrativa conectada. O envio manual usará a API HTTP."
                )

            def erro(exc):
                try:
                    if not janela.winfo_exists():
                        return
                    botao_conectar.configure(state="normal")
                    messagebox.showwarning("Conectar servidor", str(exc), parent=janela)
                    if self._widgets_disponiveis():
                        self.lbl_status.configure(text="Não foi possível autenticar no servidor HTTP.")
                except Exception:
                    # A janela pode ter sido fechada durante a chamada HTTP.
                    return

            def finalizar():
                self._conectando_http = False

            ui_workers.executar_em_segundo_plano(
                self.app, trabalho, ao_sucesso=sucesso, ao_erro=erro,
                ao_finalizar=finalizar, nome="nutrilab-desktop-login-http",
            )

        botao_conectar = _btn(acoes, "Conectar", conectar, 130)
        botao_conectar.pack(side="left")
        _btn(acoes, "Cancelar", fechar, 110, CINZA, CINZA_HOVER).pack(side="right")
        ent_login.focus_set()

    def _desconectar_http(self):
        self.sessao_http.desconectar()
        self._atualizar_botao_sessao_http()
        self.lbl_banco.configure(
            text="Sessão HTTP desconectada. A fila local permanece preservada.",
            text_color=tema.SUAVE,
        )
        self.lbl_status.configure(text="Sessão administrativa encerrada.");

    def _widgets_disponiveis(self):
        try:
            return bool(self.lbl_banco and self.lbl_banco.winfo_exists())
        except Exception:
            return False

    # ----------------------------------------------------------------- datas
    def _mostrar_data(self):
        self.ent_data.delete(0, "end")
        self.ent_data.insert(0, mdb.iso_para_br(self.data.isoformat()))

    def _aplicar_data(self):
        try:
            self.data = date.fromisoformat(mdb.data_br_para_iso(self.ent_data.get()))
        except ValueError:
            messagebox.showwarning("Mobile", "Data inválida. Use DD/MM/AAAA.")
            self._mostrar_data()

    def _mudar_dia(self, delta):
        self.data += timedelta(days=delta)
        self._mostrar_data()

    def _hoje(self):
        self.data = date.today()
        self._mostrar_data()

    # --------------------------------------------------------------- receber
    def _comparar(self):
        """Compara o mapa local com o snapshot remoto via HTTP, se conectado."""
        if self._comparando_http:
            return
        iso = self.data.isoformat()
        nome = self.cb_setor.get()
        sid = next((s["id_setor"] for s in self.setores if s["nome"] == nome), None)
        if sid is None:
            messagebox.showinfo(
                "Comparar mapas",
                "Escolha um setor específico para comparar os mapas.",
                parent=self.app,
            )
            return

        usar_http = self.sessao_http.conectada
        api = self.sessao_http.cliente if usar_http else None
        mobile_db = self.mobile_db
        self._comparando_http = True
        self.lbl_status.configure(
            text="Consultando mapas por HTTP…" if usar_http
            else "Comparando mapas pelo fluxo local legado…"
        )

        def trabalho():
            pc = {
                item["leito"]["codigo"]: item["registro"]
                for item in mdb.mapa_do_dia(self.db, iso, sid)
            }
            if usar_http:
                exportacao = api.get(
                    "admin/exportar", parametros={"data": iso}
                )
                setor_remoto_por_id = {
                    int(item["id"]): str(item.get("nome") or "").strip().casefold()
                    for item in exportacao.get("setores", [])
                    if item.get("id") is not None
                }
                ids_setor_remoto = {
                    id_setor
                    for id_setor, nome_setor in setor_remoto_por_id.items()
                    if nome_setor == nome.strip().casefold()
                }
                if not ids_setor_remoto:
                    raise ValueError(
                        "O setor '%s' não foi encontrado no servidor remoto." % nome
                    )
                mobile = {
                    str(item.get("codigo") or "").strip(): item
                    for item in exportacao.get("mapa", [])
                    if item.get("id_setor") is not None
                    and int(item["id_setor"]) in ids_setor_remoto
                }
                return pc, mobile, True

            with servidor_mobile.LOCK:
                conexao = servidor_mobile.conectar(mobile_db)
                try:
                    servidor_mobile.migrar(conexao)
                    mobile = {
                        item["codigo"]: item
                        for item in servidor_mobile.linhas_mapa(conexao, sid, iso)
                    }
                finally:
                    conexao.close()
            return pc, mobile, False

        def sucesso(resultado):
            self._comparando_http = False
            if not self._widgets_disponiveis():
                return
            pc, mobile, via_http = resultado
            self._mostrar_comparacao(iso, pc, mobile, via_http)
            self.lbl_status.configure(
                text="Comparação concluída por HTTP; nenhum lado foi sobrescrito."
                if via_http else
                "Comparação local concluída; nenhum lado foi sobrescrito."
            )

        def erro(exc):
            self._comparando_http = False
            if self._widgets_disponiveis():
                messagebox.showwarning(
                    "Comparar mapas",
                    "Não foi possível ler a cópia do Mobile:\n%s" % exc,
                    parent=self.app,
                )
                self.lbl_status.configure(text="Falha ao comparar PC × Mobile.")

        def finalizar():
            self._comparando_http = False

        return ui_workers.executar_em_segundo_plano(
            self.app, trabalho, ao_sucesso=sucesso,
            ao_erro=erro, ao_finalizar=finalizar,
            nome="nutrilab-mobile-comparar-http" if usar_http
            else "nutrilab-mobile-comparar-legado",
        )

    def _mostrar_comparacao(self, iso, pc, mobile, via_http=False):
        """Renderiza o mesmo comparativo independentemente da origem dos dados."""
        janela = ctk.CTkToplevel(self.app)
        janela.title("Mapa — PC × Mobile — %s" % mdb.iso_para_br(iso))
        janela.geometry("1180x620")
        janela.transient(self.app)
        ctk.CTkLabel(
            janela, text="Comparação de estado",
            font=ctk.CTkFont(size=20, weight="bold"),
            text_color=VERDE_ESC,
        ).pack(anchor="w", padx=18, pady=(16, 2))
        origem = "Consulta via API HTTP v1." if via_http else "Consulta pelo fluxo local legado."
        ctk.CTkLabel(
            janela,
            text="O timestamp mais recente é destacado. Nenhum lado é sobrescrito automaticamente. " + origem,
            text_color=tema.SUAVE, wraplength=1120, justify="left",
        ).pack(anchor="w", padx=18, pady=(0, 10))
        corpo = ctk.CTkFrame(janela, fg_color="transparent")
        corpo.pack(fill="both", expand=True, padx=14, pady=4)
        pa = ctk.CTkFrame(corpo)
        pb = ctk.CTkFrame(corpo)
        pa.pack(side="left", fill="both", expand=True, padx=(0, 6))
        pb.pack(side="left", fill="both", expand=True, padx=(6, 0))
        ctk.CTkLabel(
            pa, text="ESTADO ATUAL NO PC",
            font=ctk.CTkFont(size=14, weight="bold"),
            text_color=VERDE_ESC,
        ).pack(anchor="w", padx=10, pady=8)
        ctk.CTkLabel(
            pb, text="ESTADO RECEBIDO DO MOBILE / COPA",
            font=ctk.CTkFont(size=14, weight="bold"),
            text_color=AZUL,
        ).pack(anchor="w", padx=10, pady=8)
        cols = ("leito", "paciente", "atualizado", "origem")
        trees = []
        for pai in (pa, pb):
            tree = ttk.Treeview(pai, columns=cols, show="headings")
            for key, titulo, largura in (
                ("leito", "Leito", 70),
                ("paciente", "Paciente", 240),
                ("atualizado", "Última alteração", 150),
                ("origem", "Origem", 120),
            ):
                tree.heading(key, text=titulo)
                tree.column(key, width=largura, anchor="w")
            tree.tag_configure("mais_novo", foreground=tema.cor_atual(tema.VERDE_ESC))
            tree.tag_configure("mais_antigo", foreground=tema.cor_atual(tema.SUAVE))
            tree.pack(fill="both", expand=True, padx=8, pady=(0, 8))
            trees.append(tree)

        todos = sorted(set(pc) | set(mobile), key=lambda codigo: (len(codigo), codigo))
        for codigo in todos:
            pc_linha = pc.get(codigo) or {}
            mobile_linha = mobile.get(codigo) or {}
            pc_ts = pc_linha.get("atualizado_em") or ""
            mobile_ts = mobile_linha.get("atualizado_em") or ""
            vencedor = _lado_mais_novo(pc_ts, mobile_ts)
            trees[0].insert(
                "", "end",
                values=(
                    codigo,
                    pc_linha.get("nome_paciente") or "— vago —",
                    pc_ts[11:19] if len(pc_ts) > 18 else pc_ts,
                    "PC",
                ),
                tags=("mais_novo" if vencedor == "pc" else "mais_antigo",),
            )
            trees[1].insert(
                "", "end",
                values=(
                    codigo,
                    mobile_linha.get("nome") or "— vago —",
                    mobile_ts[11:19] if len(mobile_ts) > 18 else mobile_ts,
                    "Mobile/Copa",
                ),
                tags=("mais_novo" if vencedor == "mobile" else "mais_antigo",),
            )
        rodape = ctk.CTkFrame(janela, fg_color="transparent")
        rodape.pack(fill="x", padx=18, pady=(4, 14))
        _btn(
            rodape, "Fechar", janela.destroy, 110, CINZA, CINZA_HOVER
        ).pack(side="right")
        tornar_visivel = getattr(janela, "lift", None)
        if tornar_visivel:
            tornar_visivel()


    def _ver_estoques_mobile(self):
        """Consulta saldos por HTTP quando conectado; preserva fallback local."""
        iso = self.data.isoformat()
        usar_http = self.sessao_http.conectada
        api = self.sessao_http.cliente if usar_http else None
        self.lbl_status.configure(
            text="Consultando saldos por API HTTP…"
            if usar_http else "Atualizando saldos pelo banco local legado…"
        )

        def trabalho():
            if usar_http:
                exportado = api.get(
                    "admin/exportar", parametros={"data": iso}
                )
                im.importar_estoque(self.db, exportado)
            elif os.path.isfile(self.mobile_db):
                exportado = im.ler_mobile(self.mobile_db, iso)
                im.importar_estoque(self.db, exportado)
            else:
                im.garantir_tabelas(self.db)

            with closing(mdb.conectar(self.db)) as banco:
                linhas = [
                    dict(r) for r in banco.execute(
                        """SELECT m.estoque,m.item,m.unidade,m.qtd,m.atualizado_em,m.data
                           FROM Mobile_Estoque_Dia m
                           WHERE m.data=(SELECT MAX(x.data) FROM Mobile_Estoque_Dia x
                                         WHERE x.estoque=m.estoque AND x.item=m.item AND x.data<=?)
                           ORDER BY CASE m.estoque WHEN 'almox' THEN 1 WHEN 'cozinha' THEN 2 WHEN 'copa' THEN 3 ELSE 4 END,
                                    m.item COLLATE NOCASE""",
                        (iso,),
                    )
                ]
            return linhas

        def sucesso(linhas):
            if not self._widgets_disponiveis():
                return
            janela = ctk.CTkToplevel(self.app)
            janela.title("Estoques independentes — Mobile")
            janela.geometry("920x600")
            janela.transient(self.app)
            ctk.CTkLabel(
                janela, text="Saldos por estoque",
                font=ctk.CTkFont(size=20, weight="bold"),
                text_color=VERDE_ESC,
            ).pack(anchor="w", padx=18, pady=(14, 2))
            ctk.CTkLabel(
                janela,
                text="Cada saldo pertence a um único estoque. Transferências aparecem separadas por origem e destino; o catálogo de itens é compartilhado.",
                text_color=tema.SUAVE, wraplength=850, justify="left",
            ).pack(anchor="w", padx=18, pady=(0, 8))
            ctk.CTkLabel(
                janela,
                text="Fonte: API HTTP v1." if usar_http else "Fonte: banco local legado.",
                text_color=tema.SUAVE, font=ctk.CTkFont(size=11),
            ).pack(anchor="w", padx=18, pady=(0, 2))
            quadro = ctk.CTkFrame(janela)
            quadro.pack(fill="both", expand=True, padx=16, pady=6)
            cols = ("estoque", "item", "unidade", "qtd", "data", "atualizado")
            arvore = ttk.Treeview(quadro, columns=cols, show="headings")
            for key, titulo, largura in (
                ("estoque", "Estoque de destino", 160),
                ("item", "Item", 330),
                ("unidade", "Unidade", 90),
                ("qtd", "Saldo", 100),
                ("data", "Data do saldo", 110),
                ("atualizado", "Atualizado em", 120),
            ):
                arvore.heading(key, text=titulo)
                arvore.column(key, width=largura, anchor="w")
            arvore.tag_configure("almox", foreground=tema.cor_atual(tema.VERDE_ESC))
            arvore.tag_configure("cozinha", foreground=tema.cor_atual(tema.LARANJA_TEXTO))
            arvore.tag_configure("copa", foreground=tema.cor_atual(tema.AZUL))
            nomes = {"almox": "Almoxarifado", "cozinha": "Cozinha", "copa": "Copa"}
            for item in linhas:
                estoque = item["estoque"]
                arvore.insert(
                    "", "end",
                    values=(
                        nomes.get(estoque, estoque), item["item"], item["unidade"],
                        item["qtd"], item["data"],
                        (item["atualizado_em"] or "")[11:16],
                    ),
                    tags=(estoque,),
                )
            barra = ttk.Scrollbar(quadro, orient="vertical", command=arvore.yview)
            arvore.configure(yscrollcommand=barra.set)
            arvore.pack(side="left", fill="both", expand=True, padx=5, pady=5)
            barra.pack(side="right", fill="y", pady=5)
            _btn(
                janela, "Fechar", janela.destroy, 110, CINZA, CINZA_HOVER
            ).pack(anchor="e", padx=18, pady=(4, 14))

        def erro(exc):
            if self._widgets_disponiveis():
                messagebox.showwarning(
                    "Estoques mobile",
                    "Não foi possível ler os saldos por %s:\n%s" % (
                        "HTTP" if usar_http else "banco local", exc
                    ),
                    parent=self.app,
                )
                self.lbl_status.configure(
                    text="Falha ao consultar saldos dos estoques."
                )

        return ui_workers.executar_em_segundo_plano(
            self.app, trabalho, ao_sucesso=sucesso, ao_erro=erro,
            nome="nutrilab-mobile-estoques-http" if usar_http
            else "nutrilab-mobile-estoques-legado",
        )

    def _verificar(self):
        """Consulta alterações via HTTP quando autenticado; preserva fallback legado."""
        if self._verificando or self._decidindo_http:
            return
        iso = self.data.isoformat()
        mobile_db = self.mobile_db
        sessao_ativa = self.sessao_http.conectada
        api = self.sessao_http.cliente if sessao_ativa else None
        self._verificando = True
        self.lbl_status.configure(text="Consultando alterações recebidas do Mobile…")

        def trabalho():
            if sessao_ativa:
                recebido = receber_snapshot_http(self.db, api, iso)
                exportacao = recebido["exportacao"]
                pendentes = len([
                    item for item in exportacao.get("correcoes_pendentes", [])
                    if item.get("tipo") != "mapa"
                ])
                return {
                    "propostas": recebido["propostas"],
                    "pendentes": pendentes,
                    "decisoes": recebido.get("decisoes") or {},
                    "http": True,
                }

            ex = im.ler_mobile(mobile_db, iso)
            props = im.propostas_mapa(self.db, ex)
            im.importar_refeicoes(self.db, ex)
            im.importar_estoque(self.db, ex)
            pendentes = len([
                item for item in ex.get("correcoes_pendentes", [])
                if item["tipo"] != "mapa"
            ])
            return {
                "propostas": props,
                "pendentes": pendentes,
                "decisoes": {},
                "http": False,
            }

        def sucesso(resultado):
            if not self._widgets_disponiveis():
                return
            props = resultado["propostas"]
            pendentes = resultado["pendentes"]
            decisoes = resultado.get("decisoes") or {}
            self._preencher(props, iso)
            self._resumo_texto(iso, pendentes)
            prefixo = "HTTP: " if resultado.get("http") else ""
            texto = (
                "%s%d item(ns) do mapa para conferir." % (prefixo, len(props))
                if props else prefixo + "Nada novo no mapa."
            )
            erros_decisao = decisoes.get("erros") or []
            qtd_pendentes = int(decisoes.get("pendentes") or 0)
            if qtd_pendentes:
                texto += " %d decisão(ões) remota(s) aguardando retomada." % qtd_pendentes
            if erros_decisao:
                texto += " Houve falha ao retomar decisões pendentes; confira os detalhes."
            self.lbl_status.configure(text=texto)

        def erro(exc):
            if self._widgets_disponiveis():
                messagebox.showwarning("Mobile", str(exc))
                self.lbl_status.configure(text="Não foi possível consultar o Mobile.")

        def finalizar():
            self._verificando = False

        return ui_workers.executar_em_segundo_plano(
            self.app, trabalho, ao_sucesso=sucesso, ao_erro=erro, ao_finalizar=finalizar,
            nome="nutrilab-mobile-verificar",
        )


    def _preencher(self, props, iso):
        for iid in self.tree.get_children():
            self.tree.delete(iid)
        self.propostas, marcar = {}, []
        for p in props:
            iid = "%s|%s" % (p["data"], p["chave"])
            self.propostas[iid] = p
            setor = p["setor"] + ("" if p["data"] == iso else " (%s)" % mdb.iso_para_br(p["data"]))
            situacao = TIPOS[p["tipo"]] + (" · correção da copa" if p.get("id_correcao") else "")
            self.tree.insert("", "end", iid=iid, values=(setor, p["leito"], situacao, ", ".join(ROTULOS.get(k, k) for k in p["campos"]),
                                                         _resumo(p["desktop"]), _resumo(p["mobile"], p["extra"])))
            if p["padrao"]:
                marcar.append(iid)
        if marcar:
            self.tree.selection_set(marcar)

    def _resumo_texto(self, iso, outras_correcoes):
        r = im.resumo(self.db, iso)
        linhas = ["Refeições contadas em %s:" % mdb.iso_para_br(iso)]
        linhas += ["  %s: %s %g" % (x["setor"], x["refeicao"], x["qtd"]) for x in r["refeicoes"]] or ["  (nenhuma)"]
        linhas.append("Estoques independentes por setor:")
        nomes_estoque = {"almox": "Almoxarifado", "cozinha": "Cozinha", "copa": "Copa"}
        linhas += ["  %s: %d item(ns) com saldo atualizado, última atualização %s" %
                   (nomes_estoque.get(x["estoque"], x["estoque"]), x["atualizados"], (x["ultima"] or "")[11:16])
                   for x in r["estoques"]] or ["  Nenhuma contagem de estoque recebida nesta data."]
        linhas.append("Reposições do dia: %d (%d com saldo insuficiente na origem)" % (r["movimentos"], r["divergentes"]))
        if outras_correcoes:
            linhas.append("Correções de refeição/estoque aguardando no painel web do mobile: %d" % outras_correcoes)
        self.txt.configure(state="normal")
        self.txt.delete("1.0", "end")
        self.txt.insert("1.0", "\n".join(linhas))
        self.txt.configure(state="disabled")

    def _selecionadas(self):
        return [self.propostas[i] for i in self.tree.selection() if i in self.propostas]

    def _aplicar(self):
        sel = self._selecionadas()
        if not sel:
            messagebox.showinfo("Mobile", "Selecione os itens que deseja aplicar.")
            return
        if self._decidindo_http:
            return
        riscos = [p for p in sel if p["tipo"] in ("troca", "liberar")]
        if riscos and not messagebox.askyesno(
                "Confirmar", "%d item(ns) trocam o paciente do leito (zera os dados clínicos dele) ou liberam o leito "
                             "(apaga o registro do dia). Continuar?" % len(riscos)):
            return
        lms = getattr(getattr(self.app, "mapa", None), "lms", None)
        criterio = mdb.obter_config(self.db, "criterio_idoso", "lipschitz")

        if self.sessao_http.conectada:
            api = self.sessao_http.cliente
            self._decidindo_http = True
            self.lbl_status.configure(text="Enviando aprovações por HTTP e aplicando as propostas confirmadas…")

            def trabalho():
                return decidir_propostas_http(
                    self.db, api, sel, "aprovar",
                    criterio_idoso=criterio, lms=lms,
                )

            def sucesso(resultado):
                self._decidindo_http = False
                if not self._widgets_disponiveis():
                    return
                erros = resultado.get("erros") or []
                if erros:
                    messagebox.showwarning(
                        "Aplicar propostas",
                        "Aplicados localmente: %d\nDecisões remotas confirmadas: %d\n"
                        "Operações pendentes: %d\n\n%s" % (
                            resultado.get("aplicados", 0),
                            resultado.get("decisoes_confirmadas", 0),
                            resultado.get("pendentes", 0),
                            "\n".join(item.get("erro", "") for item in erros),
                        ),
                    )
                else:
                    self.lbl_status.configure(
                        text="%d proposta(s) aplicada(s); %d decisão(ões) remota(s) confirmada(s)." % (
                            resultado.get("aplicados", 0),
                            resultado.get("decisoes_confirmadas", 0),
                        )
                    )
                self._verificar()

            def erro(exc):
                self._decidindo_http = False
                if self._widgets_disponiveis():
                    messagebox.showwarning("Aplicar propostas", str(exc))
                    self.lbl_status.configure(text="Não foi possível concluir a aprovação HTTP.")

            def finalizar():
                self._decidindo_http = False

            return ui_workers.executar_em_segundo_plano(
                self.app, trabalho, ao_sucesso=sucesso, ao_erro=erro,
                ao_finalizar=finalizar, nome="nutrilab-mobile-aplicar-http",
            )

        try:
            res = im.aplicar_mapa(self.db, sel, self.mobile_db, criterio, lms)
        except im.ErroMobile as e:
            messagebox.showwarning("Mobile", str(e))
            return
        if res["erros"]:
            messagebox.showwarning("Mobile", "Alguns itens não foram aplicados:\n" + "\n".join(res["erros"]))
        self._verificar()
        self.lbl_status.configure(text="%d item(ns) aplicado(s) ao mapa." % res["aplicados"])


    def _ignorar(self):
        sel = self._selecionadas()
        if not sel:
            messagebox.showinfo("Mobile", "Selecione os itens que deseja ignorar.")
            return
        if self._decidindo_http:
            return

        if self.sessao_http.conectada:
            api = self.sessao_http.cliente
            self._decidindo_http = True
            self.lbl_status.configure(text="Enviando recusas por HTTP…")

            def trabalho():
                return decidir_propostas_http(
                    self.db, api, sel, "recusar"
                )

            def sucesso(resultado):
                self._decidindo_http = False
                if not self._widgets_disponiveis():
                    return
                erros = resultado.get("erros") or []
                if erros:
                    messagebox.showwarning(
                        "Ignorar propostas",
                        "Ignoradas localmente: %d\nDecisões remotas confirmadas: %d\n"
                        "Operações pendentes: %d\n\n%s" % (
                            resultado.get("ignorados", 0),
                            resultado.get("decisoes_confirmadas", 0),
                            resultado.get("pendentes", 0),
                            "\n".join(item.get("erro", "") for item in erros),
                        ),
                    )
                else:
                    self.lbl_status.configure(
                        text="%d proposta(s) ignorada(s); %d decisão(ões) remota(s) confirmada(s)." % (
                            resultado.get("ignorados", 0),
                            resultado.get("decisoes_confirmadas", 0),
                        )
                    )
                self._verificar()

            def erro(exc):
                self._decidindo_http = False
                if self._widgets_disponiveis():
                    messagebox.showwarning("Ignorar propostas", str(exc))
                    self.lbl_status.configure(text="Não foi possível concluir a recusa HTTP.")

            def finalizar():
                self._decidindo_http = False

            return ui_workers.executar_em_segundo_plano(
                self.app, trabalho, ao_sucesso=sucesso, ao_erro=erro,
                ao_finalizar=finalizar, nome="nutrilab-mobile-ignorar-http",
            )

        try:
            im.ignorar_mapa(self.db, sel, self.mobile_db)
        except im.ErroMobile as e:
            messagebox.showwarning("Mobile", str(e))
            return
        self._verificar()
        self.lbl_status.configure(text="%d item(ns) ignorado(s)." % len(sel))


    # ---------------------------------------------------------------- enviar
    def _enviar(self):
        """Envia o snapshot por HTTP; a revisão das propostas continua humana."""
        if not self.sessao_http.conectada:
            messagebox.showinfo(
                "Conectar servidor",
                "Conecte uma conta Administrador ao servidor HTTP antes de enviar o mapa.",
            )
            self._abrir_conexao_http()
            return
        if self._enviando_http:
            return

        iso = self.data.isoformat()
        nome = self.cb_setor.get()
        id_setor = next(
            (s["id_setor"] for s in self.setores if s["nome"] == nome),
            None,
        )
        api = self.sessao_http.cliente
        self._enviando_http = True
        self.lbl_status.configure(text="Consultando o snapshot remoto e verificando propostas pendentes…")

        def consultar():
            exportacao = api.get("admin/exportar", parametros={"data": iso})
            propostas = im.propostas_mapa(self.db, exportacao)
            return propostas

        def enviar():
            return enviar_mapa_http(
                self.db, api, iso, id_setor=id_setor,
                texto="Mapa do desktop atualizado.",
            )

        def concluir_envio(resultado):
            self._enviando_http = False
            setores = resultado.get("setores") or []
            total = sum(int(item.get("leitos") or 0) for item in setores)
            confirmados = sum(int(item.get("confirmados") or 0) for item in setores)
            divergentes = sum(int(item.get("divergentes") or 0) for item in setores)
            detalhe = ", ".join(
                "%s: %d confirmado(s)" % (item["setor"], item.get("confirmados", 0))
                for item in setores if item.get("confirmados")
            )
            texto = (
                "Envio HTTP concluído: %d leito(s) confirmado(s) (%s)." % (confirmados, detalhe)
                if confirmados else
                "O servidor já estava igual ao mapa local; nenhum leito precisou ser enviado."
            )
            if divergentes:
                texto += " %d leito(s) divergente(s) não foram marcados como enviados; confira novamente." % divergentes
            self.lbl_status.configure(text=texto)
            self._atualizar_banco()

        def falha_envio(exc):
            self._enviando_http = False
            messagebox.showwarning(
                "Sincronização HTTP",
                "%s\n\nA fila local mantém o identificador da operação quando a resposta é incerta." % exc,
            )
            self.lbl_status.configure(text="A sincronização HTTP não foi concluída; a fila local foi preservada.")

        def iniciar_envio():
            self.lbl_status.configure(text="Enviando catálogo e snapshots por HTTP…")
            ui_workers.executar_em_segundo_plano(
                self.app, enviar, ao_sucesso=concluir_envio,
                ao_erro=falha_envio,
                ao_finalizar=lambda: None,
                nome="nutrilab-desktop-enviar-mapa-http",
            )

        def propostas_recebidas(propostas):
            self._enviando_http = False
            aviso = (
                "\n\nATENÇÃO: há %d alteração(ões) da copa aguardando conferência. "
                "O envio atualizará somente o que for mais recente no desktop; "
                "as propostas não serão aprovadas automaticamente."
                % len(propostas)
            ) if propostas else ""
            pergunta = (
                "Enviar o mapa de %s (%s) ao servidor?\n"
                "O servidor notificará a Copa somente sobre os leitos efetivamente atualizados.%s"
                % (mdb.iso_para_br(iso), nome, aviso)
            )
            if not messagebox.askyesno("Enviar mapa por HTTP", pergunta):
                self.lbl_status.configure(text="Envio cancelado.")
                return
            self._enviando_http = True
            iniciar_envio()

        def falha_consulta(exc):
            self._enviando_http = False
            messagebox.showwarning(
                "Consultar servidor",
                "Não foi possível consultar as propostas remotas. O envio foi cancelado para evitar sobrescrever alterações não conferidas.\n\n%s" % exc,
            )
            self.lbl_status.configure(text="Falha na consulta remota; nenhum envio foi iniciado.")

        ui_workers.executar_em_segundo_plano(
            self.app, consultar, ao_sucesso=propostas_recebidas,
            ao_erro=falha_consulta,
            ao_finalizar=lambda: None,
            nome="nutrilab-desktop-consultar-propostas-http",
        )

    # ------------------------------------------------------------------ outros

    def _abrir_atividade(self):
        usar_http = self.sessao_http.conectada
        if not usar_http and not os.path.exists(self.mobile_db):
            messagebox.showwarning(
                "Atividade das copeiras",
                "O banco do mobile não foi encontrado. Conecte ao servidor HTTP ou confira o caminho local.",
            )
            return

        janela = ctk.CTkToplevel(self.app)
        janela.title("Atividade das copeiras — atualizações do mapa")
        janela.geometry("760x560")
        janela.transient(self.app)
        ctk.CTkLabel(
            janela, text="Atualizações aplicadas ao mapa",
            font=ctk.CTkFont(size=20, weight="bold"), text_color=VERDE_ESC,
        ).pack(anchor="w", padx=20, pady=(18, 4))
        ctk.CTkLabel(
            janela,
            text="O ranking conta alterações efetivas por leito. Salvamentos sem mudança e propostas pendentes não entram na contagem.",
            font=ctk.CTkFont(size=12), text_color=tema.SUAVE,
            wraplength=700, justify="left",
        ).pack(anchor="w", padx=20, pady=(0, 10))
        topo = ctk.CTkFrame(janela, fg_color="transparent")
        topo.pack(fill="x", padx=20)
        periodo = ctk.StringVar(value="Mês atual")
        ctk.CTkOptionMenu(
            topo, variable=periodo, values=["Mês atual", "Ano atual"],
            command=lambda _v: carregar(),
        ).pack(side="left")
        resumo = ctk.CTkLabel(
            topo, text="", font=ctk.CTkFont(size=12, weight="bold"),
            text_color=VERDE_ESC,
        )
        resumo.pack(side="left", padx=12)
        lista = ctk.CTkScrollableFrame(janela, fg_color="transparent")
        lista.pack(fill="both", expand=True, padx=16, pady=12)
        carregando = False

        def mostrar_resultado(dados, via_http):
            linhas = dados.get("ranking") or []
            chave = dados.get("chave") or ""
            total = int(dados.get("total") or 0)
            resumo.configure(
                text="%s · %d atualização(ões)%s" % (
                    chave, total, " · API HTTP" if via_http else " · acesso local"
                )
            )
            if not linhas:
                ctk.CTkLabel(
                    lista,
                    text="Ainda não há atualizações registradas neste período.",
                    text_color=tema.SUAVE,
                ).pack(anchor="w", padx=8, pady=8)
                return
            maior = max(int(item.get("atualizacoes") or 0) for item in linhas) or 1
            for posicao, item in enumerate(linhas, 1):
                nome = item.get("nome") or item.get("por_nome") or "Usuário"
                linha = ctk.CTkFrame(lista, corner_radius=10)
                linha.pack(fill="x", padx=4, pady=5)
                cab = ctk.CTkFrame(linha, fg_color="transparent")
                cab.pack(fill="x", padx=12, pady=(9, 2))
                ctk.CTkLabel(
                    cab, text="%d. %s" % (posicao, nome),
                    font=ctk.CTkFont(size=13, weight="bold"),
                ).pack(side="left")
                qtd = int(item.get("atualizacoes") or 0)
                ctk.CTkLabel(
                    cab, text="%d atualizações" % qtd,
                    font=ctk.CTkFont(size=12, weight="bold"),
                    text_color=VERDE_ESC,
                ).pack(side="right")
                barra = ctk.CTkProgressBar(
                    linha, height=10, progress_color=VERDE
                )
                barra.pack(fill="x", padx=12, pady=3)
                barra.set(qtd / maior)
                ctk.CTkLabel(
                    linha,
                    text="%d dia(s) ativo(s) · %d setor(es)" % (
                        int(item.get("dias_ativos") or 0),
                        int(item.get("setores") or 0),
                    ),
                    font=ctk.CTkFont(size=11), text_color=tema.SUAVE,
                ).pack(anchor="w", padx=12, pady=(0, 8))

        def carregar():
            nonlocal carregando
            if carregando:
                return
            carregando = True
            for filho in lista.winfo_children():
                filho.destroy()
            resumo.configure(text="Consultando histórico…")

            hoje = date.today()
            parametros = {"ano": hoje.year}
            if periodo.get() == "Mês atual":
                periodo_api = "mes"
                parametros["mes"] = hoje.month
                chave = hoje.strftime("%Y-%m")
            else:
                periodo_api = "ano"
                chave = hoje.strftime("%Y")
            parametros["periodo"] = periodo_api

            usar_http_agora = self.sessao_http.conectada
            api = self.sessao_http.cliente if usar_http_agora else None

            def trabalho():
                if usar_http_agora:
                    return api.get(
                        "admin/mapa/atividade", parametros=parametros
                    )

                if periodo_api == "mes":
                    filtro = "substr(atualizado_em,1,7)=?"
                else:
                    filtro = "substr(atualizado_em,1,4)=?"
                with servidor_mobile.conectar(self.mobile_db) as banco:
                    linhas = [dict(r) for r in banco.execute(
                        "SELECT por_usuario id_usuario,por_nome nome,por_perfil perfil,"
                        "COUNT(*) atualizacoes,COUNT(DISTINCT data) dias_ativos,"
                        "COUNT(DISTINCT id_setor) setores "
                        "FROM mapa_historico WHERE por_perfil='copa' AND " + filtro +
                        " GROUP BY por_usuario,por_nome,por_perfil "
                        "ORDER BY atualizacoes DESC,nome COLLATE NOCASE",
                        (chave,),
                    )]
                return {
                    "periodo": periodo_api,
                    "chave": chave,
                    "ranking": linhas,
                    "total": sum(int(item["atualizacoes"]) for item in linhas),
                }

            def sucesso(dados):
                nonlocal carregando
                carregando = False
                if not janela.winfo_exists():
                    return
                mostrar_resultado(dados, usar_http_agora)

            def erro(exc):
                nonlocal carregando
                carregando = False
                if not janela.winfo_exists():
                    return
                resumo.configure(text="Histórico indisponível")
                ctk.CTkLabel(
                    lista,
                    text="Não foi possível consultar o histórico.\n%s" % exc,
                    text_color=tema.SUAVE, justify="left",
                ).pack(anchor="w", padx=8, pady=8)

            def finalizar():
                nonlocal carregando
                carregando = False

            return ui_workers.executar_em_segundo_plano(
                janela, trabalho, ao_sucesso=sucesso,
                ao_erro=erro, ao_finalizar=finalizar,
                nome="nutrilab-mobile-atividade-http" if usar_http_agora
                else "nutrilab-mobile-atividade-legado",
            )

        carregar()


    def _abrir_contas_http(self):
        """Gerencia usuários pelo endpoint administrativo, sem abrir mobile.db."""
        if not self.sessao_http.conectada:
            messagebox.showinfo(
                "Contas de acesso",
                "Conecte uma conta Administrador ao servidor HTTP primeiro.",
                parent=self.app,
            )
            self._abrir_conexao_http()
            return

        api = self.sessao_http.cliente
        janela = ctk.CTkToplevel(self.app)
        janela.title("Contas de acesso do NutriLab Mobile")
        janela.geometry("720x660")
        janela.minsize(620, 540)
        janela.transient(self.app)
        janela.grab_set()

        ctk.CTkLabel(
            janela, text="Gerenciar contas de acesso",
            font=ctk.CTkFont(size=21, weight="bold"), text_color=VERDE_ESC,
        ).pack(anchor="w", padx=20, pady=(18, 4))
        ctk.CTkLabel(
            janela,
            text="As contas são criadas diretamente no servidor autenticado. A sessão Administrador autoriza a operação; nenhuma senha administrativa é solicitada ou gravada novamente.",
            font=ctk.CTkFont(size=12), text_color=tema.SUAVE,
            wraplength=660, justify="left",
        ).pack(anchor="w", padx=20, pady=(0, 12))

        formulario = ctk.CTkFrame(janela)
        formulario.pack(fill="x", padx=20, pady=6)
        formulario.grid_columnconfigure(1, weight=1)

        campos = {}
        definicoes = [
            ("Nome completo", "nome"),
            ("Login", "login"),
            ("Senha da nova conta (mín. 6 caracteres)", "senha"),
        ]
        for linha, (rotulo, chave) in enumerate(definicoes):
            ctk.CTkLabel(formulario, text=rotulo).grid(
                row=linha, column=0, padx=12, pady=7, sticky="w"
            )
            campo = ctk.CTkEntry(
                formulario, show="*" if chave == "senha" else "",
                placeholder_text="Digite " + rotulo.lower(),
            )
            campo.grid(row=linha, column=1, padx=12, pady=7, sticky="ew")
            campos[chave] = campo

        ctk.CTkLabel(formulario, text="Perfil").grid(
            row=3, column=0, padx=12, pady=7, sticky="w"
        )
        rotulos_perfil = {
            "admin": "Administrador",
            "nutricionista": "Nutrição",
            "copa": "Copa",
            "estoque_almox": "Almoxarifado",
            "estoque_cozinha": "Cozinha",
        }
        perfis = list(rotulos_perfil)
        perfil_var = ctk.StringVar(value="Administrador")
        menu = ctk.CTkOptionMenu(
            formulario, variable=perfil_var,
            values=[rotulos_perfil[p] for p in perfis],
        )
        menu.grid(row=3, column=1, padx=12, pady=7, sticky="ew")

        lista = ctk.CTkScrollableFrame(janela, label_text="Contas cadastradas no servidor")
        lista.pack(fill="both", expand=True, padx=20, pady=(10, 12))
        carregando = False

        def mostrar_contas(usuarios):
            for widget in lista.winfo_children():
                widget.destroy()
            for usuario in usuarios:
                perfil = rotulos_perfil.get(usuario.get("perfil"), usuario.get("perfil", ""))
                estado = "Ativa" if usuario.get("ativo") else "Desativada"
                ctk.CTkLabel(
                    lista,
                    text="%s  ·  %s  ·  %s  ·  %s" % (
                        usuario.get("nome") or "",
                        usuario.get("login") or "",
                        perfil,
                        estado,
                    ),
                    anchor="w", justify="left",
                ).pack(fill="x", padx=8, pady=4)

        def carregar_contas():
            nonlocal carregando
            if carregando:
                return
            carregando = True
            for widget in lista.winfo_children():
                widget.destroy()
            ctk.CTkLabel(
                lista, text="Consultando contas no servidor…",
                text_color=tema.SUAVE,
            ).pack(anchor="w", padx=8, pady=8)

            def buscar():
                resposta = api.get("admin/usuarios")
                usuarios = resposta.get("usuarios") if isinstance(resposta, dict) else None
                if not isinstance(usuarios, list):
                    raise ValueError("O servidor retornou uma lista de contas inválida.")
                return usuarios

            def sucesso(usuarios):
                nonlocal carregando
                carregando = False
                if janela.winfo_exists():
                    mostrar_contas(usuarios)

            def erro(exc):
                nonlocal carregando
                carregando = False
                if janela.winfo_exists():
                    for widget in lista.winfo_children():
                        widget.destroy()
                    ctk.CTkLabel(
                        lista, text="Não foi possível carregar as contas: %s" % exc,
                        text_color=tema.ERRO, wraplength=620, justify="left",
                    ).pack(anchor="w", padx=8, pady=8)

            def finalizar():
                nonlocal carregando
                carregando = False

            ui_workers.executar_em_segundo_plano(
                janela, buscar, ao_sucesso=sucesso,
                ao_erro=erro, ao_finalizar=finalizar,
                nome="nutrilab-mobile-listar-contas-http",
            )

        def criar_conta():
            nome = campos["nome"].get().strip()
            login = campos["login"].get().strip().lower()
            senha_nova = campos["senha"].get()
            perfil_rotulo = menu.get()
            perfil = next(
                (p for p, rotulo in rotulos_perfil.items() if rotulo == perfil_rotulo),
                None,
            )
            if not nome or not login or not perfil:
                messagebox.showwarning(
                    "Contas de acesso", "Informe nome, login e perfil.", parent=janela
                )
                return
            if len(senha_nova) < 6:
                messagebox.showwarning(
                    "Contas de acesso",
                    "A senha da nova conta precisa ter pelo menos 6 caracteres.",
                    parent=janela,
                )
                return
            campos["senha"].delete(0, "end")

            def enviar():
                return api.post(
                    "admin/usuarios",
                    {
                        "login": login,
                        "nome": nome,
                        "perfil": perfil,
                        "id_setor": None,
                        "senha": senha_nova,
                    },
                )

            def sucesso(_resultado):
                if not janela.winfo_exists():
                    return
                campos["nome"].delete(0, "end")
                campos["login"].delete(0, "end")
                messagebox.showinfo(
                    "Contas de acesso",
                    "Conta %s criada com o perfil %s." % (
                        login, rotulos_perfil[perfil]
                    ),
                    parent=janela,
                )
                carregar_contas()

            def erro(exc):
                if janela.winfo_exists():
                    messagebox.showerror(
                        "Não foi possível criar a conta", str(exc), parent=janela
                    )

            ui_workers.executar_em_segundo_plano(
                janela, enviar, ao_sucesso=sucesso, ao_erro=erro,
                nome="nutrilab-mobile-criar-conta-http",
            )

        acoes = ctk.CTkFrame(janela, fg_color="transparent")
        acoes.pack(fill="x", padx=20, pady=(0, 16))
        _btn(acoes, "Criar conta", criar_conta, 150).pack(side="left")
        _btn(
            acoes, "Atualizar lista", carregar_contas, 150,
            CINZA, CINZA_HOVER,
        ).pack(side="left", padx=8)
        carregar_contas()

    def _abrir_contas(self):
        """Usa a API quando conectado; preserva o formulário SQLite legado."""
        if self.sessao_http.conectada:
            return self._abrir_contas_http()
        if not os.path.isfile(self.mobile_db):
            messagebox.showwarning(
                "Contas de acesso",
                "O banco local legado não foi encontrado. Conecte ao servidor HTTP para gerenciar contas.",
                parent=self.app,
            )
            self._abrir_conexao_http()
            return

        """Permite ao administrador do servidor criar contas pelo programa desktop."""
        if not os.path.isfile(self.mobile_db):
            messagebox.showwarning(
                "Contas de acesso",
                "O banco do servidor mobile ainda não foi encontrado. Inicie o servidor e tente novamente.",
                parent=self.app,
            )
            return
        janela = ctk.CTkToplevel(self.app)
        janela.title("Contas de acesso do NutriLab Mobile")
        janela.geometry("720x690")
        janela.minsize(620, 560)
        janela.transient(self.app)
        janela.grab_set()

        ctk.CTkLabel(
            janela, text="Gerenciar contas de acesso",
            font=ctk.CTkFont(size=21, weight="bold"), text_color=VERDE_ESC,
        ).pack(anchor="w", padx=20, pady=(18, 4))
        ctk.CTkLabel(
            janela,
            text="Crie usuários para o mobile. A criação exige a senha de uma conta administradora já ativa.",
            font=ctk.CTkFont(size=12), text_color=tema.SUAVE, wraplength=660, justify="left",
        ).pack(anchor="w", padx=20, pady=(0, 12))

        formulario = ctk.CTkFrame(janela)
        formulario.pack(fill="x", padx=20, pady=6)
        formulario.grid_columnconfigure(1, weight=1)

        campos = {}
        definicoes = [
            ("Nome completo", "nome"),
            ("Login", "login"),
            ("Senha da nova conta (mín. 6 caracteres)", "senha"),
            ("Senha de um administrador atual (autorização)", "senha_admin"),
        ]
        for linha, (rotulo, chave) in enumerate(definicoes):
            ctk.CTkLabel(formulario, text=rotulo).grid(
                row=linha, column=0, padx=12, pady=7, sticky="w"
            )
            campo = ctk.CTkEntry(
                formulario, show="*" if "senha" in chave else "",
                placeholder_text="Digite " + rotulo.lower(),
            )
            campo.grid(row=linha, column=1, padx=12, pady=7, sticky="ew")
            campos[chave] = campo

        ctk.CTkLabel(formulario, text="Perfil").grid(
            row=4, column=0, padx=12, pady=7, sticky="w"
        )
        rotulos_perfil = {
            "admin": "Administrador",
            "nutricionista": "Nutrição",
            "copa": "Copa",
            "estoque_almox": "Almoxarifado",
            "estoque_cozinha": "Cozinha",
        }
        perfis = list(rotulos_perfil)
        perfil_var = ctk.StringVar(value="Administrador")
        menu = ctk.CTkOptionMenu(
            formulario, variable=perfil_var,
            values=[rotulos_perfil[p] for p in perfis],
        )
        menu.grid(row=4, column=1, padx=12, pady=7, sticky="ew")

        lista = ctk.CTkScrollableFrame(janela, label_text="Contas já cadastradas")
        lista.pack(fill="both", expand=True, padx=20, pady=(10, 12))

        def carregar_contas():
            for widget in lista.winfo_children():
                widget.destroy()
            try:
                with servidor_mobile.conectar(self.mobile_db) as banco:
                    usuarios = banco.execute(
                        "SELECT login,nome,perfil,ativo FROM usuarios ORDER BY login COLLATE NOCASE"
                    ).fetchall()
                for usuario in usuarios:
                    perfil = rotulos_perfil.get(usuario["perfil"], usuario["perfil"])
                    estado = "Ativa" if usuario["ativo"] else "Desativada"
                    ctk.CTkLabel(
                        lista,
                        text="%s  ·  %s  ·  %s  ·  %s" % (
                            usuario["nome"], usuario["login"], perfil, estado
                        ),
                        anchor="w", justify="left",
                    ).pack(fill="x", padx=8, pady=4)
            except Exception as exc:
                ctk.CTkLabel(
                    lista, text="Não foi possível carregar as contas: %s" % exc,
                    text_color=tema.ERRO, wraplength=620, justify="left",
                ).pack(anchor="w", padx=8, pady=8)

        def criar_conta():
            nome = campos["nome"].get().strip()
            login = campos["login"].get().strip().lower()
            senha_nova = campos["senha"].get()
            senha_admin = campos["senha_admin"].get()
            perfil_rotulo = menu.get()
            perfil = next((p for p, rotulo in rotulos_perfil.items() if rotulo == perfil_rotulo), None)
            if not nome or not login or not perfil:
                messagebox.showwarning(
                    "Contas de acesso", "Informe nome, login e perfil.", parent=janela
                )
                return
            if len(senha_nova) < 6:
                messagebox.showwarning(
                    "Contas de acesso", "A senha da nova conta precisa ter pelo menos 6 caracteres.",
                    parent=janela,
                )
                return
            if not senha_admin:
                messagebox.showwarning(
                    "Contas de acesso", "Informe a senha de um administrador ativo para autorizar a criação.",
                    parent=janela,
                )
                return
            banco = None
            try:
                banco = servidor_mobile.conectar(self.mobile_db)
                administradores = banco.execute(
                    "SELECT salt,senha FROM usuarios WHERE perfil='admin' AND ativo=1"
                ).fetchall()
                autorizado = any(
                    hmac.compare_digest(
                        servidor_mobile.hash_senha(senha_admin, item["salt"]),
                        item["senha"],
                    )
                    for item in administradores
                )
                if not autorizado:
                    raise ValueError("Senha administrativa incorreta ou nenhuma conta administradora ativa.")
                servidor_mobile.criar_usuario(
                    banco, login, nome, perfil, None, senha_nova
                )
                banco.commit()
                for chave in campos:
                    campos[chave].delete(0, "end")
                carregar_contas()
                messagebox.showinfo(
                    "Contas de acesso",
                    "Conta %s criada com o perfil %s." % (login, rotulos_perfil[perfil]),
                    parent=janela,
                )
            except Exception as exc:
                if banco:
                    banco.rollback()
                messagebox.showerror("Não foi possível criar a conta", str(exc), parent=janela)
            finally:
                if banco:
                    banco.close()

        acoes = ctk.CTkFrame(janela, fg_color="transparent")
        acoes.pack(fill="x", padx=20, pady=(0, 16))
        _btn(acoes, "Criar conta", criar_conta, 150).pack(side="left")
        _btn(acoes, "Atualizar lista", carregar_contas, 150, CINZA, CINZA_HOVER).pack(side="left", padx=8)
        carregar_contas()

    def _abrir_painel(self):
        """Abre o painel no servidor atualmente configurado, local ou remoto."""
        webbrowser.open(self.sessao_http.url_configurada.rstrip("/") + "/")

    def _trocar_banco(self):
        caminho = filedialog.askopenfilename(title="Banco do servidor mobile (mobile.db)",
                                             filetypes=[("Banco do mobile", "*.db"), ("Todos os arquivos", "*.*")])
        if caminho:
            mdb.salvar_config(self.db, "mobile_db", caminho)
            self.mostrar()


if __name__ == "__main__":  # abre a tela sozinha, sem o programa principal
    base = os.path.dirname(os.path.abspath(__file__))
    banco = os.path.join(base, "clinica.db")
    mdb.inicializar(banco)

    class _Janela(ctk.CTk):
        def __init__(self):
            super().__init__()
            self.title("NutriLab - Mobile (copa)")
            self.geometry("1100x760")
            self.area_principal = ctk.CTkFrame(self, fg_color="transparent")
            self.area_principal.pack(fill="both", expand=True)

        def limpar_area_principal(self):
            for w in self.area_principal.winfo_children():
                w.destroy()

    janela = _Janela()
    MobileUI(janela, banco, base).mostrar()
    janela.mainloop()
