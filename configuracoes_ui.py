# -*- coding: utf-8 -*-
"""Tela enxuta de configurações visuais para o NutriLab."""
from __future__ import annotations

import json
import os
import socket
import sys
import webbrowser
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog
from urllib.parse import quote

import customtkinter as ctk
import qrcode
from tkinter import messagebox
import db_service
import base_testes
import tema
import nrs2002 as nrs
import mapa_db as mdb
import evolucao_nutricional as evregras
import midias_usuario
import integracao_mobile
import migracao_retroativa
from mobile import desktop_http_refeicoes as refeicoes_http
from mobile import servidor as servidor_mobile
import mobile_server_manager
import mobile_server_install
import exportacoes
import ui_workers
from mobile.desktop_api_dialog import abrir_dialogo_conexao_http

CAMINHO = os.path.join(os.path.expanduser("~"), ".nutrilab", "preferencias.json")
PERFIS_COMPARTILHADOS = {"Copa": "copa", "Cozinha": "estoque_cozinha", "Almoxarifado": "estoque_almox"}

def _ler():
    try:
        with open(CAMINHO, encoding="utf-8") as f:
            dados = json.load(f)
        return dados if isinstance(dados, dict) else {}
    except (OSError, ValueError):
        return {}

def _salvar(dados):
    try:
        os.makedirs(os.path.dirname(CAMINHO), exist_ok=True)
        with open(CAMINHO, "w", encoding="utf-8") as f:
            json.dump(dados, f, ensure_ascii=False, indent=2)
    except OSError:
        return False
    return True

class ConfiguracoesUI:
    """Renderiza opções de aparência e grava a preferência local do usuário."""
    OPCOES = {"Claro": "Light", "Escuro": "Dark", "Sistema": "System"}

    def __init__(self, app):
        self.app = app
        self._controle_servidor_em_execucao = False
        self._consulta_servidor_em_execucao = False
        self._limpeza_servidor_em_execucao = False
        self._contas_http_em_execucao = False

    def mostrar(self):
        raiz = self.app.area_principal
        self.app.limpar_area_principal()
        tema.cabecalho_pagina(
            raiz, "Configurações",
            "Ajuste aparência, acessos, conexão, equipe e recuperação de dados."
        ).pack(fill="x", padx=24, pady=(18, 10))
        conteudo = ctk.CTkScrollableFrame(raiz, fg_color="transparent")
        conteudo.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        card = tema.cartao(conteudo)
        card.pack(fill="x", padx=24, pady=12)
        ctk.CTkLabel(card, text="Aparência do aplicativo", font=tema.fonte(16, "bold"),
                     text_color=tema.TEXTO).pack(anchor="w", padx=18, pady=(18, 6))
        ctk.CTkLabel(card, text="Escolha como o NutriLab será exibido. As telas e tabelas acompanham a paleta selecionada; o modo Sistema segue a aparência do sistema operacional.",
                     font=tema.fonte(13), text_color=tema.SUAVE).pack(anchor="w", padx=18, pady=(0, 10))
        dados = _ler()
        atual = dados.get("aparencia", "Light")
        escolha = next((nome for nome, modo in self.OPCOES.items() if modo == atual), "Claro")
        seletor = tema.segmentado(
            card, values=list(self.OPCOES), command=self._aplicar,
            unselected_color=tema.BRANCO, unselected_hover_color=tema.BORDA,
            text_color=tema.TEXTO, text_color_disabled=tema.SUAVE,
            corner_radius=8, border_width=1
        )
        seletor.set(escolha)
        seletor.pack(anchor="w", padx=18, pady=(0, 16))
        escala_card = ctk.CTkFrame(conteudo, fg_color=tema.BRANCO, border_width=1,
                                   border_color=tema.BORDA, corner_radius=12)
        escala_card.pack(fill="x", padx=24, pady=(0, 12))
        ctk.CTkLabel(escala_card, text="Tamanho do texto e dos controles",
                     font=tema.fonte(16, "bold"), text_color=tema.TEXTO).pack(
                         anchor="w", padx=18, pady=(14, 4))
        ctk.CTkLabel(escala_card,
                     text="Aumente a escala para melhorar a leitura. Os controles acompanham o texto e reorganizam seu espaço.",
                     font=tema.fonte(12), text_color=tema.SUAVE, wraplength=820,
                     justify="left").pack(anchor="w", padx=18, pady=(0, 8))
        self.cb_escala_fonte = ctk.CTkOptionMenu(
            escala_card, values=[f"{n}%" for n in range(80, 161, 10)],
            command=self._aplicar_escala_fonte, fg_color=tema.VERDE,
            button_color=tema.VERDE, button_hover_color=tema.VERDE_HOVER)
        try:
            escala_atual = int(round(float(dados.get("escala_interface", 1.0)) * 100))
        except (TypeError, ValueError):
            escala_atual = 100
        escala_atual = min(160, max(80, round(escala_atual / 10) * 10))
        self.cb_escala_fonte.set(f"{escala_atual}%")
        self.cb_escala_fonte.pack(anchor="w", padx=18, pady=(0, 10))
        self.lbl_status = ctk.CTkLabel(card, text="", font=tema.fonte(12), text_color=tema.SUAVE)
        self.lbl_status.pack(anchor="w", padx=18, pady=(0, 12))
        self._grupo(conteudo, "Aplicativo mobile e conexão")
        self._midias_personalizadas(conteudo)
        self._grupo(conteudo, "Contas e permissões")
        self._distribuicao(conteudo)
        self._contas_compartilhadas(conteudo)
        self._grupo(conteudo, "Configurações clínicas")
        self._caracteristicas_nutricionais(conteudo)
        self._nrs(conteudo)
        self._progressao_oral(conteudo)
        self._progressao_enteral(conteudo)
        self._grupo(conteudo, "Equipe de atendimento")
        self._equipe(conteudo)
        self._grupo(conteudo, "Refeições e custos")
        self._refeicoes(conteudo)
        self._precos_refeicoes(conteudo)
        self._grupo(conteudo, "Dados e recuperação")
        self._backups(conteudo)
        self._grupo(conteudo, "Migração de versão anterior")
        self._migracao_versao_anterior(conteudo)
        self._grupo(conteudo, "Importação e exportação para testes")
        self._bases_teste(conteudo)
        self._recolher_cards_config(conteudo)
        ctk.CTkButton(conteudo, text="Voltar ao início", fg_color=tema.VERDE,
                     hover_color=tema.VERDE_HOVER, command=self.app.tela_inicial).pack(anchor="w", padx=14, pady=10)



    def _grupo(self, raiz, titulo):
        ctk.CTkLabel(raiz, text=titulo, font=tema.fonte(14, "bold"),
                      text_color=tema.VERDE_ESC).pack(anchor="w", padx=24, pady=(18, 5))

    def _caracteristicas_nutricionais(self, raiz):
        """Abre o catálogo de características, legendas, referências e faixas etárias."""
        card = ctk.CTkFrame(
            raiz, fg_color=tema.BRANCO, border_width=1,
            border_color=tema.BORDA, corner_radius=12,
        )
        card.pack(fill="x", padx=24, pady=10)
        ctk.CTkLabel(
            card, text="Cadastro de características nutricionais",
            font=tema.fonte(15, "bold"), text_color=tema.TEXTO,
        ).pack(anchor="w", padx=16, pady=(14, 4))
        ctk.CTkLabel(
            card,
            text=("Adicione ou edite características, siglas, legendas clínicas, referências ABNT "
                  "e recomendações por diferentes faixas etárias. As informações aparecem no Mapa e na evolução "
                  "como apoio à avaliação, sem alterar automaticamente as metas do paciente."),
            font=tema.fonte(11), text_color=tema.SUAVE,
            wraplength=820, justify="left",
        ).pack(anchor="w", padx=16, pady=(0, 10))
        ctk.CTkButton(
            card, text="Abrir cadastro de características nutricionais",
            command=self._abrir_caracteristicas_nutricionais,
            fg_color=tema.VERDE, hover_color=tema.VERDE_HOVER,
        ).pack(anchor="w", padx=16, pady=(0, 14))

    def _abrir_caracteristicas_nutricionais(self):
        from caracteristicas_nutricionais_ui import JanelaCaracteristicasNutricionais
        caminho_db = getattr(getattr(self.app, "mapa", None), "db", None)
        if not caminho_db:
            messagebox.showwarning(
                "Características nutricionais",
                "Não foi possível localizar o banco principal do NutriLab.",
                parent=self.app,
            )
            return
        JanelaCaracteristicasNutricionais(self.app, caminho_db)



    def _recolher_cards_config(self, raiz, card_aberto=None):
        """Recolhe blocos de configuração sem destruir widgets ou dados digitados."""
        for card in raiz.winfo_children():
            if not isinstance(card, ctk.CTkFrame) or card is card_aberto:
                continue
            filhos = card.winfo_children()
            if not filhos or not isinstance(filhos[0], ctk.CTkLabel):
                continue
            titulo = filhos[0]
            texto = str(titulo.cget("text"))
            conteudos = [
                (w, {k: v for k, v in w.pack_info().items()
                     if k not in ("in", "before", "after")})
                for w in filhos[1:]
            ]
            estado = {"aberto": False}
            titulo.configure(text="▸ " + texto, cursor="hand2")

            def alternar(_evento=None, h=titulo, itens=conteudos, e=estado, t=texto):
                e["aberto"] = not e["aberto"]
                h.configure(text=("▾ " if e["aberto"] else "▸ ") + t)
                if e["aberto"]:
                    for widget, opcoes in itens:
                        widget.pack(**opcoes)
                else:
                    for widget, _opcoes in itens:
                        widget.pack_forget()

            titulo.bind("<Button-1>", alternar)
            titulo.bind("<Return>", alternar)
            titulo.bind("<space>", alternar)
            titulo.bind("<Enter>", lambda _e, h=titulo: h.configure(text_color=tema.VERDE_HOVER))
            titulo.bind(
                "<Leave>",
                lambda _e, h=titulo, t=texto, e=estado: h.configure(
                    text_color=tema.VERDE,
                    text=("▾ " if e["aberto"] else "▸ ") + t,
                ),
            )

    def _mobile_db_path(self):
        banco_clinica = getattr(getattr(self.app, "mapa", None), "db", None)
        if not banco_clinica:
            raise RuntimeError("Não foi possível localizar o banco principal do NutriLab.")
        return integracao_mobile.caminho_mobile_db(banco_clinica, Path(__file__).resolve().parent)

    def _sessao_api_contas_compartilhadas(self):
        """Retorna a sessão administrativa HTTP ativa, sem consultar SQLite mobile."""
        sessao = getattr(self.app, "_sessao_api_mobile", None)
        if sessao is None or not getattr(sessao, "conectada", False):
            return None
        try:
            return sessao.cliente
        except Exception:
            return None

    def _contas_compartilhadas_widgets_disponiveis(self):
        try:
            return bool(
                self.lista_contas.winfo_exists()
                and self.lbl_status_contas.winfo_exists()
            )
        except Exception:
            return False

    def _estado_acoes_contas_compartilhadas(self, habilitado):
        estado = "normal" if habilitado else "disabled"
        for nome in (
            "btn_criar_conta_compartilhada",
            "btn_atualizar_contas_compartilhadas",
        ):
            widget = getattr(self, nome, None)
            try:
                if widget is not None and widget.winfo_exists():
                    widget.configure(state=estado)
            except Exception:
                pass

    def _conectar_servidor_contas_compartilhadas(self):
        """Abre a janela de autenticação diretamente no computador."""
        db_path = getattr(getattr(self.app, "mapa", None), "db", None)
        if not db_path:
            messagebox.showwarning(
                "Conectar servidor", "O banco principal do computador não está disponível.",
                parent=self.app,
            )
            return
        return abrir_dialogo_conexao_http(
            self.app, db_path,
            ao_conectar=lambda *_: self._atualizar_contas_compartilhadas(),
        )

    def _contas_compartilhadas(self, raiz):
        card = ctk.CTkFrame(raiz, fg_color=tema.BRANCO, border_width=1,
                            border_color=tema.BORDA, corner_radius=12)
        card.pack(fill="x", padx=24, pady=12)
        ctk.CTkLabel(card, text="Contas compartilhadas da Copa, Cozinha e Almoxarifado",
                     font=tema.fonte(16, "bold"), text_color=tema.TEXTO).pack(
                         anchor="w", padx=18, pady=(16, 4))
        ctk.CTkLabel(
            card,
            text="As contas são administradas no servidor pela API HTTP. A sessão Administrador é mantida em memória; senhas e tokens não são gravados nas Configurações.",
            font=tema.fonte(12), text_color=tema.SUAVE, wraplength=820,
            justify="left",
        ).pack(anchor="w", padx=18, pady=(0, 12))
        form = ctk.CTkFrame(card, fg_color="transparent")
        form.pack(fill="x", padx=14, pady=4)
        form.grid_columnconfigure((0, 1), weight=1)
        self.conta_nome = ctk.CTkEntry(form, placeholder_text="Nome da pessoa / equipe")
        self.conta_nome.grid(row=0, column=0, sticky="ew", padx=4, pady=4)
        self.conta_login = ctk.CTkEntry(form, placeholder_text="Login para entrar")
        self.conta_login.grid(row=0, column=1, sticky="ew", padx=4, pady=4)
        self.conta_senha = ctk.CTkEntry(form, placeholder_text="Senha inicial (mín. 6 caracteres)", show="•")
        self.conta_senha.grid(row=1, column=0, sticky="ew", padx=4, pady=4)
        self.conta_perfil = ctk.CTkOptionMenu(
            form, values=["Copa", "Cozinha", "Almoxarifado"],
            fg_color=tema.VERDE, button_color=tema.VERDE,
            button_hover_color=tema.VERDE_HOVER,
        )
        self.conta_perfil.set("Copa")
        self.conta_perfil.grid(row=1, column=1, sticky="ew", padx=4, pady=4)

        acoes = ctk.CTkFrame(card, fg_color="transparent")
        acoes.pack(fill="x", padx=18, pady=(4, 6))
        self.btn_criar_conta_compartilhada = ctk.CTkButton(
            acoes, text="＋ Criar conta", command=self._criar_conta_compartilhada,
            fg_color=tema.VERDE, hover_color=tema.VERDE_HOVER,
            font=tema.fonte(12, "bold"),
        )
        self.btn_criar_conta_compartilhada.pack(side="left", padx=4)
        self.btn_atualizar_contas_compartilhadas = ctk.CTkButton(
            acoes, text="Atualizar lista", command=self._atualizar_contas_compartilhadas,
            fg_color=tema.SUAVE, hover_color=tema.BORDA, text_color=tema.TEXTO,
        )
        self.btn_atualizar_contas_compartilhadas.pack(side="left", padx=4)
        ctk.CTkButton(
            acoes, text="Conectar servidor HTTP",
            command=self._conectar_servidor_contas_compartilhadas,
            fg_color=tema.SUAVE, hover_color=tema.BORDA, text_color=tema.TEXTO,
        ).pack(side="left", padx=4)

        self.lbl_status_contas = ctk.CTkLabel(
            card,
            text="Conecte uma conta Administrador ao servidor HTTP para listar e gerenciar as contas.",
            font=tema.fonte(11), text_color=tema.SUAVE,
            wraplength=820, justify="left",
        )
        self.lbl_status_contas.pack(anchor="w", padx=18, pady=(0, 4))
        self.lista_contas = ctk.CTkScrollableFrame(card, height=190, fg_color="transparent")
        self.lista_contas.pack(fill="x", padx=14, pady=(0, 14))
        self._atualizar_contas_compartilhadas()

    def _mostrar_contas_compartilhadas(self, contas):
        for widget in self.lista_contas.winfo_children():
            widget.destroy()
        if not contas:
            ctk.CTkLabel(
                self.lista_contas,
                text="Nenhuma conta da Copa, Cozinha ou Almoxarifado cadastrada ainda.",
                text_color=tema.SUAVE,
            ).pack(anchor="w", padx=8, pady=8)
            return

        rotulos = {
            "copa": "Copa",
            "estoque_cozinha": "Cozinha",
            "estoque_almox": "Almoxarifado",
        }
        for conta in contas:
            perfil = str(conta.get("perfil") or "")
            if perfil not in rotulos:
                continue
            uid = int(conta["id"])
            nome = str(conta.get("nome") or "")
            login = str(conta.get("login") or "")
            ativo = bool(conta.get("ativo"))
            linha = ctk.CTkFrame(self.lista_contas, fg_color=tema.FUNDO, corner_radius=8)
            linha.pack(fill="x", padx=3, pady=3)
            info = ctk.CTkFrame(linha, fg_color="transparent")
            info.pack(side="left", fill="x", expand=True, padx=10, pady=7)
            estado = "Ativa" if ativo else "Desativada"
            ctk.CTkLabel(
                info, text=nome + " · " + rotulos[perfil],
                font=tema.fonte(12, "bold"), text_color=tema.TEXTO,
            ).pack(anchor="w")
            ctk.CTkLabel(
                info, text=login + " · " + estado,
                font=tema.fonte(11), text_color=tema.SUAVE,
            ).pack(anchor="w")
            ctk.CTkButton(
                linha, text="Desativar" if ativo else "Reativar",
                width=92, height=30,
                fg_color=tema.SUAVE if ativo else tema.VERDE,
                hover_color=tema.BORDA if ativo else tema.VERDE_HOVER,
                text_color=tema.TEXTO if ativo else tema.BRANCO,
                command=lambda user_id=uid, novo_estado=not ativo:
                    self._alterar_estado_conta(user_id, novo_estado),
            ).pack(side="right", padx=8, pady=6)
            ctk.CTkButton(
                linha, text="Nova senha", width=92, height=30,
                fg_color=tema.SUAVE, hover_color=tema.BORDA,
                text_color=tema.TEXTO,
                command=lambda user_id=uid, user_nome=nome:
                    self._redefinir_senha_conta(user_id, user_nome),
            ).pack(side="right", padx=4, pady=6)

    def _atualizar_contas_compartilhadas(self):
        if self._contas_http_em_execucao:
            return
        api = self._sessao_api_contas_compartilhadas()
        if api is None:
            self.lbl_status_contas.configure(
                text="Sem sessão HTTP Administrador. Use 'Conectar servidor HTTP' e depois atualize a lista.",
                text_color=tema.LARANJA_TEXTO,
            )
            for widget in self.lista_contas.winfo_children():
                widget.destroy()
            ctk.CTkLabel(
                self.lista_contas,
                text="A lista de contas é consultada diretamente no servidor autenticado; não há leitura local do mobile.db.",
                text_color=tema.SUAVE, wraplength=760, justify="left",
            ).pack(anchor="w", padx=8, pady=8)
            return

        self._contas_http_em_execucao = True
        self._estado_acoes_contas_compartilhadas(False)
        self.lbl_status_contas.configure(
            text="Consultando as contas no servidor HTTP…",
            text_color=tema.SUAVE,
        )

        def buscar():
            resposta = api.get("admin/usuarios")
            usuarios = resposta.get("usuarios") if isinstance(resposta, dict) else None
            if not isinstance(usuarios, list):
                raise ValueError("O servidor retornou uma lista de contas inválida.")
            perfis = set(PERFIS_COMPARTILHADOS.values())
            return [
                item for item in usuarios
                if isinstance(item, dict) and item.get("perfil") in perfis
            ]

        def sucesso(contas):
            self._contas_http_em_execucao = False
            self._estado_acoes_contas_compartilhadas(True)
            if not self._contas_compartilhadas_widgets_disponiveis():
                return
            self._mostrar_contas_compartilhadas(contas)
            self.lbl_status_contas.configure(
                text="Lista atualizada pelo servidor HTTP.",
                text_color=tema.VERDE,
            )

        def erro(exc):
            self._contas_http_em_execucao = False
            self._estado_acoes_contas_compartilhadas(True)
            if not self._contas_compartilhadas_widgets_disponiveis():
                return
            for widget in self.lista_contas.winfo_children():
                widget.destroy()
            self.lbl_status_contas.configure(
                text="Não foi possível consultar as contas no servidor: " + str(exc),
                text_color=tema.ERRO,
            )

        def finalizar():
            self._contas_http_em_execucao = False
            self._estado_acoes_contas_compartilhadas(True)

        ui_workers.executar_em_segundo_plano(
            self.app, buscar, ao_sucesso=sucesso, ao_erro=erro,
            ao_finalizar=finalizar,
            nome="nutrilab-config-listar-contas-http",
        )

    def _criar_conta_compartilhada(self):
        nome = self.conta_nome.get().strip()
        login = self.conta_login.get().strip().lower()
        senha = self.conta_senha.get()
        perfil = PERFIS_COMPARTILHADOS.get(self.conta_perfil.get())
        if not nome or not login or not senha or not perfil:
            messagebox.showwarning(
                "Criar conta", "Preencha nome, login, senha e perfil.",
                parent=self.app,
            )
            return
        if len(senha) < 6:
            messagebox.showwarning(
                "Criar conta", "A senha precisa ter pelo menos 6 caracteres.",
                parent=self.app,
            )
            return
        api = self._sessao_api_contas_compartilhadas()
        if api is None:
            db_path = getattr(getattr(self.app, "mapa", None), "db", None)
            if db_path:
                abrir_dialogo_conexao_http(
                    self.app, db_path,
                    ao_conectar=lambda *_: self._criar_conta_compartilhada(),
                )
            else:
                messagebox.showwarning("Criar conta", "O banco principal do computador não está disponível.", parent=self.app)
            return
        if self._contas_http_em_execucao:
            return

        self.conta_senha.delete(0, "end")
        self._contas_http_em_execucao = True
        self._estado_acoes_contas_compartilhadas(False)
        self.lbl_status_contas.configure(
            text="Criando a conta no servidor…", text_color=tema.SUAVE
        )

        def enviar():
            return api.post(
                "admin/usuarios",
                {
                    "login": login,
                    "nome": nome,
                    "perfil": perfil,
                    "id_setor": None,
                    "senha": senha,
                },
            )

        def sucesso(_resposta):
            self._contas_http_em_execucao = False
            self._estado_acoes_contas_compartilhadas(True)
            if not self._contas_compartilhadas_widgets_disponiveis():
                return
            self.conta_nome.delete(0, "end")
            self.conta_login.delete(0, "end")
            messagebox.showinfo(
                "Conta criada", "A conta foi criada no servidor e já pode ser usada no mobile.",
                parent=self.app,
            )
            # Aguarda o finalizador do worker liberar a ação anterior antes
            # de iniciar a nova consulta da lista.
            self.app.after(0, self._atualizar_contas_compartilhadas)

        def erro(exc):
            self._contas_http_em_execucao = False
            self._estado_acoes_contas_compartilhadas(True)
            if self._contas_compartilhadas_widgets_disponiveis():
                messagebox.showwarning("Criar conta", str(exc), parent=self.app)

        ui_workers.executar_em_segundo_plano(
            self.app, enviar, ao_sucesso=sucesso, ao_erro=erro,
            ao_finalizar=self._finalizar_contas_http,
            nome="nutrilab-config-criar-conta-http",
        )

    def _finalizar_contas_http(self):
        self._contas_http_em_execucao = False
        self._estado_acoes_contas_compartilhadas(True)

    def _alterar_estado_conta(self, uid, ativo):
        acao = "reativar" if ativo else "desativar"
        if not messagebox.askyesno(
            "Contas compartilhadas", "Deseja " + acao + " esta conta?",
            parent=self.app,
        ):
            return
        api = self._sessao_api_contas_compartilhadas()
        if api is None:
            db_path = getattr(getattr(self.app, "mapa", None), "db", None)
            if db_path:
                abrir_dialogo_conexao_http(
                    self.app, db_path,
                    ao_conectar=lambda *_: self._alterar_estado_conta(uid, ativo),
                )
            else:
                messagebox.showwarning("Contas compartilhadas", "O banco principal do computador não está disponível.", parent=self.app)
            return
        if self._contas_http_em_execucao:
            return
        self._contas_http_em_execucao = True
        self._estado_acoes_contas_compartilhadas(False)
        self.lbl_status_contas.configure(
            text=("Reativando" if ativo else "Desativando") + " conta no servidor…",
            text_color=tema.SUAVE,
        )

        def atualizar():
            return api.post(
                "admin/usuarios/" + str(int(uid)),
                {"ativo": bool(ativo)},
            )

        def sucesso(_resposta):
            self._contas_http_em_execucao = False
            self._estado_acoes_contas_compartilhadas(True)
            if not self._contas_compartilhadas_widgets_disponiveis():
                return
            self.lbl_status_contas.configure(
                text="Estado da conta atualizado no servidor.", text_color=tema.VERDE
            )
            self.app.after(0, self._atualizar_contas_compartilhadas)

        def erro(exc):
            self._contas_http_em_execucao = False
            self._estado_acoes_contas_compartilhadas(True)
            if self._contas_compartilhadas_widgets_disponiveis():
                messagebox.showwarning(
                    "Contas compartilhadas", str(exc), parent=self.app
                )

        ui_workers.executar_em_segundo_plano(
            self.app, atualizar, ao_sucesso=sucesso, ao_erro=erro,
            ao_finalizar=self._finalizar_contas_http,
            nome="nutrilab-config-alterar-conta-http",
        )

    def _redefinir_senha_conta(self, uid, nome):
        janela = ctk.CTkInputDialog(
            text="Nova senha para " + nome + " (mínimo 6 caracteres):",
            title="Redefinir senha",
        )
        senha = janela.get_input()
        if not senha:
            return
        if len(senha) < 6:
            messagebox.showwarning(
                "Redefinir senha", "A senha precisa ter pelo menos 6 caracteres.",
                parent=self.app,
            )
            return
        api = self._sessao_api_contas_compartilhadas()
        if api is None:
            db_path = getattr(getattr(self.app, "mapa", None), "db", None)
            if db_path:
                abrir_dialogo_conexao_http(
                    self.app, db_path,
                    ao_conectar=lambda *_: self._redefinir_senha_conta(uid, nome),
                )
            else:
                messagebox.showwarning("Redefinir senha", "O banco principal do computador não está disponível.", parent=self.app)
            return
        if self._contas_http_em_execucao:
            return
        self._contas_http_em_execucao = True
        self._estado_acoes_contas_compartilhadas(False)

        def atualizar():
            return api.post(
                "admin/usuarios/" + str(int(uid)),
                {"senha": senha},
            )

        def sucesso(_resposta):
            self._contas_http_em_execucao = False
            self._estado_acoes_contas_compartilhadas(True)
            if not self._contas_compartilhadas_widgets_disponiveis():
                return
            messagebox.showinfo(
                "Senha atualizada",
                "A nova senha já pode ser usada no aplicativo e no painel web.",
                parent=self.app,
            )

        def erro(exc):
            self._contas_http_em_execucao = False
            self._estado_acoes_contas_compartilhadas(True)
            if self._contas_compartilhadas_widgets_disponiveis():
                messagebox.showwarning("Redefinir senha", str(exc), parent=self.app)

        ui_workers.executar_em_segundo_plano(
            self.app, atualizar, ao_sucesso=sucesso, ao_erro=erro,
            ao_finalizar=self._finalizar_contas_http,
            nome="nutrilab-config-redefinir-senha-http",
        )

    def _aplicar_escala_fonte(self, valor):
        try:
            escala = int(str(valor).replace("%", "")) / 100
            if not 0.8 <= escala <= 1.6:
                raise ValueError("Escala fora do intervalo permitido.")
            dados = _ler()
            dados["escala_interface"] = escala
            if not _salvar(dados):
                raise OSError("Não foi possível salvar a preferência local.")
            ctk.set_widget_scaling(escala)
            self.lbl_status.configure(
                text=f"Escala de texto e controles aplicada: {int(escala * 100)}%.",
                text_color=tema.VERDE)
        except (TypeError, ValueError, OSError) as exc:
            self.lbl_status.configure(text=f"Não foi possível aplicar a escala: {exc}",
                                      text_color=tema.ERRO)


    def _base_recursos(self):
        return Path(__file__).resolve().parent

    def _caminho_apk(self):
        return self._base_recursos() / "mobile" / "apk" / "saida" / "NutriLab-Mobile.apk"

    def _pasta_compartilhamento(self):
        base = self._base_recursos()
        candidatos = []
        if getattr(sys, "frozen", False):
            candidatos.append(Path(sys.executable).resolve().parent / "_internal" / "compartilhamento")
        candidatos.extend([
            base / "Distribuicao",
            base / "Executavel do programa" / "_internal" / "compartilhamento",
        ])
        return next((p for p in candidatos if p.is_dir()), candidatos[0])

    @staticmethod
    def _imagem_qr(conteudo, tamanho=190):
        qr = qrcode.QRCode(
            version=None, error_correction=qrcode.constants.ERROR_CORRECT_M,
            box_size=7, border=4,
        )
        qr.add_data(conteudo)
        qr.make(fit=True)
        # No modo claro, mantém o QR convencional (módulos escuros em fundo branco).
        imagem_clara = qr.make_image(
            fill_color=tema.cor_atual(tema.VERDE_ESC, modo="light"),
            back_color=tema.cor_atual(tema.BRANCO, modo="light"),
        ).get_image()
        # No modo escuro, inverte o contraste: módulos brancos em fundo escuro.
        # A borda silenciosa de 4 módulos é mantida para facilitar a leitura pela câmera.
        imagem_escura = qr.make_image(
            fill_color=tema.cor_atual(tema.QR_MODULO, modo="dark"),
            back_color=tema.cor_atual(tema.BRANCO, modo="dark"),
        ).get_image()
        return ctk.CTkImage(
            light_image=imagem_clara, dark_image=imagem_escura,
            size=(tamanho, tamanho),
        )

    def _distribuicao(self, raiz):
        card = ctk.CTkFrame(raiz, fg_color=tema.BRANCO, border_width=1,
                            border_color=tema.BORDA, corner_radius=12)
        card.pack(fill="x", padx=24, pady=(4, 12))
        ctk.CTkLabel(card, text="Aplicativo mobile e compartilhamento",
                     font=tema.fonte(16, "bold"), text_color=tema.TEXTO).pack(
                         anchor="w", padx=18, pady=(16, 4))
        ctk.CTkLabel(card,
                     text="Use o primeiro QR code para baixar o APK no celular. Use o segundo para configurar o endereço deste servidor no aplicativo. O celular precisa estar na mesma rede Wi-Fi do computador.",
                     font=tema.fonte(12), text_color=tema.SUAVE, wraplength=820, justify="left").pack(
                         anchor="w", padx=18, pady=(0, 10))
        linha = ctk.CTkFrame(card, fg_color="transparent")
        linha.pack(fill="x", padx=12, pady=4)
        install = ctk.CTkFrame(linha, fg_color="transparent")
        install.pack(side="left", expand=True, fill="x", padx=6)
        connect = ctk.CTkFrame(linha, fg_color="transparent")
        connect.pack(side="left", expand=True, fill="x", padx=6)
        ctk.CTkLabel(install, text="1. Baixar o aplicativo", font=tema.fonte(13, "bold"),
                     text_color=tema.TEXTO).pack()
        self.lbl_qr_apk = ctk.CTkLabel(install, text="Verificando APK…")
        self.lbl_qr_apk.pack(pady=5)
        ctk.CTkLabel(install, text="Abre o download do NutriLab-Mobile.apk",
                     font=tema.fonte(11), text_color=tema.SUAVE).pack()
        ctk.CTkLabel(connect, text="2. Vincular ao servidor", font=tema.fonte(13, "bold"),
                     text_color=tema.TEXTO).pack()
        self.lbl_qr_servidor = ctk.CTkLabel(connect, text="Gerando QR code…")
        self.lbl_qr_servidor.pack(pady=5)
        ctk.CTkLabel(connect, text="Configura o endereço e a porta 8765",
                     font=tema.fonte(11), text_color=tema.SUAVE).pack()
        self.lbl_qr_status = ctk.CTkLabel(card, text="", font=tema.fonte(11),
                                          text_color=tema.SUAVE, wraplength=820, justify="left")
        self.lbl_qr_status.pack(anchor="w", padx=18, pady=(4, 8))
        linha_acoes = ctk.CTkFrame(card, fg_color="transparent")
        linha_acoes.pack(fill="x", padx=14, pady=(0, 8))
        ctk.CTkButton(linha_acoes, text="Atualizar QR codes", command=self._atualizar_qr,
                      fg_color=tema.VERDE, hover_color=tema.VERDE_HOVER,
                      font=tema.fonte(12, "bold")).pack(side="left", padx=4)
        ctk.CTkButton(linha_acoes, text="WhatsApp · APK", command=lambda: self._compartilhar("apk", "whatsapp"),
                      fg_color=tema.SUAVE, hover_color=tema.BORDA, text_color=tema.TEXTO).pack(side="left", padx=4)
        ctk.CTkButton(linha_acoes, text="E-mail · APK", command=lambda: self._compartilhar("apk", "email"),
                      fg_color=tema.SUAVE, hover_color=tema.BORDA, text_color=tema.TEXTO).pack(side="left", padx=4)
        ctk.CTkButton(linha_acoes, text="WhatsApp · programa", command=lambda: self._compartilhar("desktop", "whatsapp"),
                      fg_color=tema.SUAVE, hover_color=tema.BORDA, text_color=tema.TEXTO).pack(side="left", padx=4)
        ctk.CTkButton(linha_acoes, text="E-mail · programa", command=lambda: self._compartilhar("desktop", "email"),
                      fg_color=tema.SUAVE, hover_color=tema.BORDA, text_color=tema.TEXTO).pack(side="left", padx=4)
        self.lbl_status_servico = ctk.CTkLabel(
            card,
            text="O reinício exige que o servidor atual ofereça controle local autenticado.",
            font=tema.fonte(11), text_color=tema.SUAVE, wraplength=820, justify="left",
        )
        self.lbl_status_servico.pack(anchor="w", padx=18, pady=(2, 6))
        acoes_servidor = ctk.CTkFrame(card, fg_color="transparent")
        acoes_servidor.pack(fill="x", padx=14, pady=(0, 8))
        self.btn_verificar_servidor = ctk.CTkButton(
            acoes_servidor,
            text="Verificar estado/versão",
            command=self._verificar_estado_servidor_mobile,
            fg_color=tema.SUAVE, hover_color=tema.BORDA, text_color=tema.TEXTO,
        )
        self.btn_verificar_servidor.pack(side="left", padx=4)
        self.btn_reiniciar_servidor = ctk.CTkButton(
            acoes_servidor,
            text="Reiniciar / aplicar versão instalada",
            command=self._reiniciar_servidor_mobile,
            fg_color=tema.SUAVE, hover_color=tema.BORDA, text_color=tema.TEXTO,
        )
        self.btn_reiniciar_servidor.pack(side="left", padx=4)
        self.btn_limpar_versoes_servidor = ctk.CTkButton(
            acoes_servidor,
            text="Limpar versões antigas",
            command=self._limpar_versoes_servidor_mobile,
            fg_color=tema.SUAVE, hover_color=tema.BORDA, text_color=tema.TEXTO,
        )
        self.btn_limpar_versoes_servidor.pack(side="left", padx=4)
        ctk.CTkLabel(
            acoes_servidor,
            text="Servidores legados sem token continuam ativos; não há encerramento forçado.",
            font=tema.fonte(11), text_color=tema.SUAVE, wraplength=560,
        ).pack(side="left", padx=8)
        ctk.CTkLabel(card,
                     text="Observação: WhatsApp Web e links mailto não permitem anexar automaticamente um arquivo local. O NutriLab abre a conversa ou o e-mail e a pasta do arquivo para você anexá-lo.",
                     font=tema.fonte(11), text_color=tema.SUAVE, wraplength=820, justify="left").pack(
                         anchor="w", padx=18, pady=(0, 14))
        self._atualizar_qr()

    def _atualizar_qr(self):
        ip = servidor_mobile.ip_lan()
        base = "http://%s:8765" % ip
        ativo = False
        try:
            with socket.create_connection(("127.0.0.1", 8765), timeout=0.7):
                ativo = True
        except OSError:
            pass
        payload_servidor = json.dumps({"type": "nutrilab-server", "url": base},
                                      ensure_ascii=False, separators=(",", ":"))
        self._qr_servidor_img = self._imagem_qr(payload_servidor)
        self.lbl_qr_servidor.configure(image=self._qr_servidor_img, text="")
        apk = self._caminho_apk()
        if apk.is_file():
            url_apk = base + "/download/NutriLab-Mobile.apk"
            self._qr_apk_img = self._imagem_qr(url_apk)
            self.lbl_qr_apk.configure(image=self._qr_apk_img, text="")
            apk_status = "APK encontrado: %s" % apk
        else:
            self._qr_apk_img = None
            self.lbl_qr_apk.configure(image=None, text="APK ainda não encontrado")
            apk_status = "Gere o APK executando Gerar_e_Abrir_NutriLab.bat."
        rede_status = "Servidor ativo em %s" % base if ativo else "Servidor local não responde na porta 8765."
        if ip == "127.0.0.1":
            rede_status += " Não foi possível detectar o IP da rede; confira a conexão Wi-Fi/LAN."
        self.lbl_qr_status.configure(text=rede_status + " · " + apk_status)

    def _verificar_estado_servidor_mobile(self):
        """Consulta versão, build, banco e compatibilidade sem bloquear a interface."""
        if self._consulta_servidor_em_execucao:
            return
        try:
            caminho_db = self._mobile_db_path()
        except Exception as exc:
            messagebox.showwarning("Servidor mobile", str(exc), parent=self.app)
            return

        self._consulta_servidor_em_execucao = True
        if self._widget_config_disponivel(getattr(self, "btn_verificar_servidor", None)):
            self.btn_verificar_servidor.configure(state="disabled")
        if self._widget_config_disponivel(getattr(self, "lbl_status_servico", None)):
            self.lbl_status_servico.configure(text="Consultando estado e versão do servidor…")

        def sucesso(status):
            self._consulta_servidor_em_execucao = False
            if self._widget_config_disponivel(getattr(self, "btn_verificar_servidor", None)):
                self.btn_verificar_servidor.configure(state="normal")
            descricoes = {
                "ready": "Servidor atualizado e compatível",
                "legacy": "Servidor legado ativo; atualização controlada indisponível",
                "stopped": "Servidor parado",
                "unavailable": "Servidor indisponível ou ainda iniciando",
                "foreign_service": "A porta responde a outro serviço",
                "database_mismatch": "O servidor aponta para outro banco",
                "incompatible_api": "O servidor não anuncia a API v1",
                "outdated": "A versão do servidor está abaixo do mínimo exigido",
                "invalid_version": "Metadados de versão inválidos",
            }
            texto = descricoes.get(status.estado, "Estado do servidor: " + str(status.estado))
            if status.versao:
                texto += " · versão " + status.versao
            if status.build:
                texto += " · build " + status.build
            if status.banco_compativel is False:
                texto += " · banco divergente"
            if status.detalhe and status.estado not in ("ready", "stopped"):
                texto += " · " + status.detalhe
            if self._widget_config_disponivel(getattr(self, "lbl_status_servico", None)):
                self.lbl_status_servico.configure(text=texto)

        def falha(erro):
            self._consulta_servidor_em_execucao = False
            if self._widget_config_disponivel(getattr(self, "btn_verificar_servidor", None)):
                self.btn_verificar_servidor.configure(state="normal")
            if self._widget_config_disponivel(getattr(self, "lbl_status_servico", None)):
                self.lbl_status_servico.configure(text="Falha ao consultar servidor: " + str(erro))

        ui_workers.executar_em_segundo_plano(
            self.app,
            lambda: mobile_server_manager.consultar_status_servidor(
                "http://127.0.0.1:8765/health",
                expected_db=caminho_db,
                timeout=1.0,
            ),
            ao_sucesso=sucesso,
            ao_erro=falha,
            nome="consultar-estado-servidor-mobile",
        )

    @staticmethod
    def _widget_config_disponivel(widget):
        try:
            return widget is not None and bool(widget.winfo_exists())
        except (AttributeError, tk.TclError, RuntimeError):
            return False

    def _reiniciar_servidor_mobile(self):
        """Para somente uma instância local autenticada e reaplica a versão instalada."""
        if self._controle_servidor_em_execucao or self._limpeza_servidor_em_execucao:
            return
        if not messagebox.askyesno(
            "Reiniciar servidor mobile",
            "As conexões dos celulares serão interrompidas temporariamente. "
            "O NutriLab tentará iniciar a versão standalone instalada (ou o modo legado, "
            "quando ainda não houver pacote separado). Continuar?",
            parent=self.app,
        ):
            return
        try:
            caminho_db = self._mobile_db_path()
        except Exception as exc:
            messagebox.showwarning("Servidor mobile", str(exc), parent=self.app)
            return

        self._controle_servidor_em_execucao = True
        if self._widget_config_disponivel(getattr(self, "btn_reiniciar_servidor", None)):
            self.btn_reiniciar_servidor.configure(state="disabled")
        if self._widget_config_disponivel(getattr(self, "btn_limpar_versoes_servidor", None)):
            self.btn_limpar_versoes_servidor.configure(state="disabled")
        if self._widget_config_disponivel(getattr(self, "lbl_status_servico", None)):
            self.lbl_status_servico.configure(
                text="Verificando identidade local e solicitando parada autenticada…"
            )

        def sucesso(resultado):
            self._controle_servidor_em_execucao = False
            if self._widget_config_disponivel(getattr(self, "btn_reiniciar_servidor", None)):
                self.btn_reiniciar_servidor.configure(state="normal")
            if not self._limpeza_servidor_em_execucao and self._widget_config_disponivel(
                getattr(self, "btn_limpar_versoes_servidor", None)
            ):
                self.btn_limpar_versoes_servidor.configure(state="normal")
            if not resultado.encerrado:
                detalhe = resultado.detalhe or "O servidor não foi encerrado."
                if self._widget_config_disponivel(getattr(self, "lbl_status_servico", None)):
                    self.lbl_status_servico.configure(text=detalhe)
                messagebox.showwarning(
                    "Servidor não reiniciado",
                    detalhe + "\n\nNenhum processo foi encerrado à força.",
                    parent=self.app,
                )
                if self._widget_config_disponivel(getattr(self, "lbl_qr_status", None)):
                    self._atualizar_qr()
                return

            if self._widget_config_disponivel(getattr(self, "lbl_status_servico", None)):
                self.lbl_status_servico.configure(
                    text="Parada confirmada. Iniciando a versão instalada…"
                )
            try:
                self.app._iniciar_servidor_mobile()
            except Exception as exc:
                if self._widget_config_disponivel(getattr(self, "lbl_status_servico", None)):
                    self.lbl_status_servico.configure(
                        text="O serviço foi parado, mas não foi possível iniciar: " + str(exc)
                    )
                messagebox.showerror(
                    "Falha ao iniciar servidor",
                    "A parada foi confirmada, mas a inicialização falhou. "
                    "A Clínica continua aberta.\n\n" + str(exc),
                    parent=self.app,
                )
                return
            def atualizar_qr_se_disponivel():
                if self._widget_config_disponivel(getattr(self, "lbl_qr_status", None)):
                    self._atualizar_qr()
                    self._verificar_estado_servidor_mobile()

            if self._widget_config_disponivel(getattr(self, "lbl_qr_status", None)):
                self.app.after(1200, atualizar_qr_se_disponivel)
            messagebox.showinfo(
                "Servidor mobile",
                "O comando de parada foi confirmado. O NutriLab está iniciando novamente "
                "o servidor e selecionará a versão standalone instalada quando disponível.",
                parent=self.app,
            )

        def falha(erro):
            self._controle_servidor_em_execucao = False
            if self._widget_config_disponivel(getattr(self, "btn_reiniciar_servidor", None)):
                self.btn_reiniciar_servidor.configure(state="normal")
            if not self._limpeza_servidor_em_execucao and self._widget_config_disponivel(
                getattr(self, "btn_limpar_versoes_servidor", None)
            ):
                self.btn_limpar_versoes_servidor.configure(state="normal")
            detalhe = str(erro)
            if self._widget_config_disponivel(getattr(self, "lbl_status_servico", None)):
                self.lbl_status_servico.configure(text=detalhe)
            messagebox.showerror("Servidor mobile", detalhe, parent=self.app)

        def preparar_e_parar():
            # Instala e valida a versão empacotada antes de interromper o serviço
            # atual. Um conflito de versão/hash mantém o servidor existente ativo.
            mobile_server_install.obter_servidor_para_iniciar(
                caminho_db, Path(__file__).resolve().parent
            )
            return mobile_server_manager.parar_servidor_controlado(
                "http://127.0.0.1:8765/health",
                expected_db=caminho_db,
                timeout=15.0,
            )

        ui_workers.executar_em_segundo_plano(
            self.app,
            preparar_e_parar,
            ao_sucesso=sucesso,
            ao_erro=falha,
            nome="reiniciar-servidor-mobile",
        )

    def _limpar_versoes_servidor_mobile(self):
        """Mostra uma prévia e só remove versões após confirmação explícita."""
        if self._limpeza_servidor_em_execucao or self._controle_servidor_em_execucao:
            return
        try:
            caminho_db = self._mobile_db_path()
        except Exception as exc:
            messagebox.showwarning("Servidor mobile", str(exc), parent=self.app)
            return

        self._limpeza_servidor_em_execucao = True
        botao = getattr(self, "btn_limpar_versoes_servidor", None)
        if self._widget_config_disponivel(botao):
            botao.configure(state="disabled")
        if self._widget_config_disponivel(getattr(self, "btn_reiniciar_servidor", None)):
            self.btn_reiniciar_servidor.configure(state="disabled")
        if self._widget_config_disponivel(getattr(self, "lbl_status_servico", None)):
            self.lbl_status_servico.configure(
                text="Verificando versões instaladas e identidade do servidor ativo…"
            )

        def liberar_controles():
            self._limpeza_servidor_em_execucao = False
            if self._widget_config_disponivel(getattr(self, "btn_limpar_versoes_servidor", None)):
                self.btn_limpar_versoes_servidor.configure(state="normal")
            if not self._controle_servidor_em_execucao and self._widget_config_disponivel(
                getattr(self, "btn_reiniciar_servidor", None)
            ):
                self.btn_reiniciar_servidor.configure(state="normal")

        def erro_limpeza(erro):
            liberar_controles()
            detalhe = str(erro)
            if self._widget_config_disponivel(getattr(self, "lbl_status_servico", None)):
                self.lbl_status_servico.configure(text=detalhe)
            messagebox.showerror("Limpeza de versões do servidor", detalhe, parent=self.app)

        def plano_pronto(plano):
            liberar_controles()
            remover = plano.get("remover", [])
            if not remover:
                mensagem = (
                    "Não há versões antigas para remover. "
                    "As versões instaladas já estão dentro da política de retenção."
                )
                if self._widget_config_disponivel(getattr(self, "lbl_status_servico", None)):
                    self.lbl_status_servico.configure(text=mensagem)
                return

            ativa = plano.get("ativa") or {}
            lista = "\n".join(
                "• %s · build %s" % (item["versao"], item["build"])
                for item in remover
            )
            confirmacao = messagebox.askyesno(
                "Confirmar limpeza de versões antigas",
                "Servidor ativo: %s · build %s\n"
                "Serão preservadas as três versões mais recentes e a versão ativa.\n\n"
                "Pastas que serão removidas:\n%s\n\n"
                "A limpeza não afeta o banco mobile nem os dados clínicos. Continuar?"
                % (ativa.get("versao", "não identificado"), ativa.get("build", "não identificado"), lista),
                parent=self.app,
            )
            if not confirmacao:
                if self._widget_config_disponivel(getattr(self, "lbl_status_servico", None)):
                    self.lbl_status_servico.configure(text="Limpeza de versões cancelada; nenhum arquivo foi removido.")
                return

            self._limpeza_servidor_em_execucao = True
            if self._widget_config_disponivel(getattr(self, "btn_limpar_versoes_servidor", None)):
                self.btn_limpar_versoes_servidor.configure(state="disabled")
            if self._widget_config_disponivel(getattr(self, "lbl_status_servico", None)):
                self.lbl_status_servico.configure(
                    text="Revalidando o servidor ativo e removendo somente as versões confirmadas…"
                )

            def limpeza_concluida(resultado):
                liberar_controles()
                quantidade = len(resultado.get("removidos", []))
                falhas = resultado.get("falhas", [])
                mensagem = "%d versão(ões) antiga(s) removida(s)." % quantidade
                if falhas:
                    mensagem += " %d pasta(s) foram preservadas por falha de validação ou acesso." % len(falhas)
                if self._widget_config_disponivel(getattr(self, "lbl_status_servico", None)):
                    self.lbl_status_servico.configure(text=mensagem)
                if falhas:
                    messagebox.showwarning("Limpeza parcialmente concluída", mensagem, parent=self.app)
                else:
                    messagebox.showinfo("Limpeza concluída", mensagem, parent=self.app)

            ui_workers.executar_em_segundo_plano(
                self.app,
                lambda: mobile_server_install.limpar_servidores_antigos(
                    caminho_db,
                    confirmar=True,
                    versoes_confirmadas=[
                        {"versao": item["versao"], "build": item["build"]}
                        for item in remover
                    ],
                ),
                ao_sucesso=limpeza_concluida,
                ao_erro=erro_limpeza,
                nome="limpar-versoes-antigas-servidor-mobile",
            )

        ui_workers.executar_em_segundo_plano(
            self.app,
            lambda: mobile_server_install.planejar_limpeza_servidores_antigos(
                caminho_db
            ),
            ao_sucesso=plano_pronto,
            ao_erro=erro_limpeza,
            nome="planejar-limpeza-servidor-mobile",
        )

    def _compartilhar(self, tipo, canal):
        pasta = self._pasta_compartilhamento()
        nome = "NutriLab-Mobile.apk" if tipo == "apk" else "NutriLab-Desktop.zip"
        arquivo = pasta / nome
        if not arquivo.is_file():
            messagebox.showwarning("Compartilhar NutriLab",
                                   "O arquivo %s ainda não foi gerado. Execute o Gerar_e_Abrir_NutriLab.bat para preparar a distribuição." % nome)
            return
        assunto = "NutriLab — " + ("aplicativo Android" if tipo == "apk" else "programa para Windows")
        mensagem = ("Segue o arquivo %s do NutriLab. O APK é para instalação no celular; o ZIP contém o programa para Windows."
                    % nome)
        if canal == "whatsapp":
            webbrowser.open("https://web.whatsapp.com/send?text=" + quote(mensagem))
        else:
            webbrowser.open("mailto:?subject=" + quote(assunto) + "&body=" + quote(mensagem))
        try:
            if os.name == "nt":
                os.startfile(str(pasta))
            else:
                webbrowser.open(pasta.as_uri())
        except OSError as exc:
            messagebox.showwarning("Compartilhar NutriLab", "Não foi possível abrir a pasta do arquivo: %s" % exc)
        messagebox.showinfo("Compartilhar NutriLab",
                            "A conversa ou o e-mail foi aberto. Anexe o arquivo %s que está na pasta aberta." % nome)

    def _nrs(self, raiz):
        """Permite ajustar os intervalos de reavaliação, armazenados no banco oficial do Mapa."""
        card = ctk.CTkFrame(raiz, fg_color=tema.BRANCO, border_width=1,
                           border_color=tema.BORDA, corner_radius=12)
        card.pack(fill="x", padx=24, pady=(4, 12))
        ctk.CTkLabel(card, text="Reavaliação nutricional (NRS-2002)", font=tema.fonte(16, "bold"),
                    text_color=tema.TEXTO).pack(anchor="w", padx=18, pady=(16, 4))
        ctk.CTkLabel(card, text="Configure o intervalo para cada classificação. Padrão: 7 dias; permitido: 1–90 dias.",
                    font=tema.fonte(12), text_color=tema.SUAVE).pack(anchor="w", padx=18, pady=(0, 10))
        caminho_db = getattr(getattr(self.app, "mapa", None), "db", None)
        if not caminho_db:
            ctk.CTkLabel(card, text="Banco de dados do Mapa não disponível nesta sessão.",
                         text_color=tema.LARANJA_TEXTO).pack(anchor="w", padx=18, pady=(0, 14))
            return
        atuais = nrs.ler_intervalos(caminho_db)
        campos = {}
        for codigo, rotulo in nrs.GRAUS:
            linha = ctk.CTkFrame(card, fg_color="transparent")
            linha.pack(fill="x", padx=18, pady=3)
            ctk.CTkLabel(linha, text=rotulo, font=tema.fonte(12), text_color=tema.TEXTO,
                        anchor="w", width=300).pack(side="left")
            entrada = ctk.CTkEntry(linha, width=65, border_color=tema.BORDA)
            entrada.insert(0, str(atuais[codigo]))
            entrada.pack(side="left")
            ctk.CTkLabel(linha, text="dias", font=tema.fonte(12), text_color=tema.SUAVE).pack(side="left", padx=6)
            campos[codigo] = entrada
        status = ctk.CTkLabel(card, text="", font=tema.fonte(12), text_color=tema.SUAVE)
        status.pack(anchor="w", padx=18, pady=(4, 8))
        def salvar():
            try:
                novos = nrs.salvar_intervalos(caminho_db, {codigo: int(entry.get()) for codigo, entry in campos.items()})
            except (ValueError, KeyError, TypeError):
                status.configure(text="Informe números inteiros de 1 a 90 em todos os campos.",
                              text_color=tema.LARANJA_TEXTO)
                return
            aviso = " Atenção: a RDC 63/2000 estabelece reavaliação no máximo a cada 10 dias." if max(novos.values()) > nrs.LIMITE_RDC63 else ""
            status.configure(text="Intervalos salvos no banco do Mapa." + aviso,
                          text_color=tema.LARANJA_TEXTO if aviso else tema.VERDE)
        ctk.CTkButton(card, text="Salvar intervalos", command=salvar, fg_color=tema.VERDE,
                      hover_color=tema.VERDE_HOVER, font=tema.fonte(12, "bold")).pack(anchor="w", padx=18, pady=(0, 14))


    def _progressao_enteral(self, raiz):
        """Define se a progressão enteral acompanha volume fixo ou adequação percentual da meta."""
        card = ctk.CTkFrame(raiz, fg_color=tema.BRANCO, border_width=1,
                           border_color=tema.BORDA, corner_radius=12)
        card.pack(fill="x", padx=24, pady=(4, 12))
        ctk.CTkLabel(card, text="Progressão automática da dieta enteral",
                     font=tema.fonte(16, "bold"), text_color=tema.TEXTO).pack(
                         anchor="w", padx=18, pady=(16, 4))
        ctk.CTkLabel(card, text=(
            "Escolha como o sistema deve evoluir a dieta após a evolução nutricional ser fechada. "
            "No modo percentual, o objetivo é atingir simultaneamente as metas energética e proteica calculadas pela ficha técnica. "
            "A evolução acrescenta 10 mL por vez, nesta ordem: almoço, jantar, desjejum, colação, "
            "lanche da tarde e ceia. Só avança para a refeição seguinte se a meta ainda não tiver sido atingida."
        ), font=tema.fonte(12), text_color=tema.SUAVE, wraplength=820,
            justify="left").pack(anchor="w", padx=18, pady=(0, 10))
        caminho_db = getattr(getattr(self.app, "mapa", None), "db", None)
        if not caminho_db:
            ctk.CTkLabel(card, text="Banco de dados do Mapa não disponível nesta sessão.",
                         text_color=tema.LARANJA_TEXTO).pack(anchor="w", padx=18, pady=(0, 14))
            return
        atual = str(mdb.obter_config(caminho_db, "pep_progressao_enteral_modo", "volume") or "volume")
        valores = {"Volume fixo (mL)": "volume", "Percentual da meta": "percentual"}
        escolha = next((rotulo for rotulo, chave in valores.items() if chave == atual), "Volume fixo (mL)")
        seletor = ctk.CTkOptionMenu(card, values=list(valores), fg_color=tema.VERDE,
                                    button_color=tema.VERDE, button_hover_color=tema.VERDE_HOVER)
        seletor.set(escolha)
        seletor.pack(anchor="w", padx=18, pady=(0, 8))
        status = ctk.CTkLabel(card, text="", font=tema.fonte(12), text_color=tema.SUAVE)
        status.pack(anchor="w", padx=18, pady=(0, 8))

        def salvar():
            modo = valores.get(seletor.get())
            if not modo:
                status.configure(text="Selecione um modo de progressão válido.",
                                 text_color=tema.LARANJA_TEXTO)
                return
            try:
                mdb.salvar_config(caminho_db, "pep_progressao_enteral_modo", modo)
            except Exception as erro:
                status.configure(text=f"Não foi possível salvar: {erro}",
                                 text_color=tema.LARANJA_TEXTO)
                return
            status.configure(text="Modo de progressão enteral salvo. Será aplicado às próximas evoluções fechadas.",
                             text_color=tema.VERDE)

        ctk.CTkButton(card, text="Salvar modo de progressão", command=salvar,
                      fg_color=tema.VERDE, hover_color=tema.VERDE_HOVER,
                      font=tema.fonte(12, "bold")).pack(anchor="w", padx=18, pady=(0, 14))


    def _progressao_oral(self, raiz):
        """Sequência operacional oral editável; a porção do paciente continua dependendo de autorização."""
        card = ctk.CTkFrame(raiz, fg_color=tema.BRANCO, border_width=1,
                           border_color=tema.BORDA, corner_radius=12)
        card.pack(fill="x", padx=24, pady=(4, 12))
        ctk.CTkLabel(card, text="Progressão operacional da oferta oral", font=tema.fonte(16, "bold"),
                     text_color=tema.TEXTO).pack(anchor="w", padx=18, pady=(16, 4))
        ctk.CTkLabel(card, text="Defina as cinco porções padrão em mL. A sequência é apenas uma referência operacional; "
                                "cada porção exige seleção e autorização do nutricionista.",
                     font=tema.fonte(12), text_color=tema.SUAVE, wraplength=720,
                     justify="left").pack(anchor="w", padx=18, pady=(0, 10))
        caminho_db = getattr(getattr(self.app, "mapa", None), "db", None)
        if not caminho_db:
            ctk.CTkLabel(card, text="Banco de dados do Mapa não disponível nesta sessão.",
                         text_color=tema.LARANJA_TEXTO).pack(anchor="w", padx=18, pady=(0, 14))
            return
        padrao = [70, 100, 130, 160, 200]
        try:
            salvos = json.loads(mdb.obter_config(caminho_db, "pep_progressao_oral_etapas", json.dumps(padrao)))
            atuais = evregras.validar_progressao_oral(salvos)
        except (ValueError, TypeError):
            atuais = padrao
        campos = []
        linha = ctk.CTkFrame(card, fg_color="transparent")
        linha.pack(fill="x", padx=18, pady=4)
        for indice, valor in enumerate(atuais):
            coluna = ctk.CTkFrame(linha, fg_color="transparent")
            coluna.pack(side="left", padx=(0, 12))
            ctk.CTkLabel(coluna, text=("Inicial" if indice == 0 else f"Evolução {indice}"),
                         font=tema.fonte(11), text_color=tema.SUAVE).pack(anchor="w")
            entrada = ctk.CTkEntry(coluna, width=78, border_color=tema.BORDA)
            entrada.insert(0, str(valor))
            entrada.pack(anchor="w")
            campos.append(entrada)
        status = ctk.CTkLabel(card, text="", font=tema.fonte(12), text_color=tema.SUAVE)
        status.pack(anchor="w", padx=18, pady=(4, 8))
        def salvar():
            try:
                novos = evregras.validar_progressao_oral([campo.get().strip() for campo in campos])
                mdb.salvar_config(caminho_db, "pep_progressao_oral_etapas", json.dumps(novos))
            except (ValueError, TypeError) as erro:
                status.configure(text=str(erro), text_color=tema.LARANJA_TEXTO)
                return
            status.configure(text="Sequência de porções orais salva no banco local.", text_color=tema.VERDE)
        ctk.CTkButton(card, text="Salvar sequência", command=salvar, fg_color=tema.VERDE,
                      hover_color=tema.VERDE_HOVER, font=tema.fonte(12, "bold")).pack(anchor="w", padx=18, pady=(0, 14))


    def _equipe(self, raiz):
        """Cadastro de estagiários e nutricionistas vinculados ao fluxo de evolução."""
        card = ctk.CTkFrame(raiz, fg_color=tema.BRANCO, border_width=1,
                           border_color=tema.BORDA, corner_radius=12)
        card.pack(fill="x", padx=24, pady=(4, 12))
        ctk.CTkLabel(card, text="Equipe de evolução nutricional", font=tema.fonte(16, "bold"),
                     text_color=tema.TEXTO).pack(anchor="w", padx=18, pady=(16, 4))
        ctk.CTkLabel(card,
                     text="Cadastre os estagiários que elaboram rascunhos e os nutricionistas que revisam e fecham evoluções. O CRN precisa ser conferido no conselho antes do cadastro.",
                     font=tema.fonte(12), text_color=tema.SUAVE, wraplength=760, justify="left"
        ).pack(anchor="w", padx=18, pady=(0, 10))
        caminho_db = getattr(getattr(self.app, "mapa", None), "db", None)
        if not caminho_db:
            ctk.CTkLabel(card, text="Banco de dados do Mapa não disponível nesta sessão.",
                         text_color=tema.LARANJA_TEXTO).pack(anchor="w", padx=18, pady=(0, 14))
            return
        try:
            import pep_db
            import pep_evolucao_db as evdb
            evdb.listar_equipe(caminho_db, ativos=False)
        except Exception as erro:
            ctk.CTkLabel(card, text=f"Cadastro de equipe indisponível. Reinicie o NutriLab para aplicar as migrações PEP. Detalhe: {erro}",
                         text_color=tema.LARANJA_TEXTO, wraplength=760, justify="left").pack(
                             anchor="w", padx=18, pady=(0, 14))
            return

        status = ctk.CTkLabel(card, text="", font=tema.fonte(11), text_color=tema.SUAVE,
                              wraplength=760, justify="left")
        status.pack(anchor="w", padx=18, pady=(4, 8))

        est = ctk.CTkFrame(card, fg_color="transparent")
        est.pack(fill="x", padx=18, pady=(0, 10))
        ctk.CTkLabel(est, text="Novo estagiário", font=tema.fonte(13, "bold"),
                     text_color=tema.TEXTO).pack(anchor="w", pady=(4, 4))
        e_est = ctk.CTkEntry(est, width=320, placeholder_text="Nome completo")
        e_est.pack(side="left", padx=(0, 8))
        def adicionar_estagiario():
            try:
                evdb.cadastrar_membro(caminho_db, e_est.get(), "estagiario")
                e_est.delete(0, "end")
                status.configure(text="Estagiário cadastrado.", text_color=tema.VERDE)
                atualizar_lista()
            except Exception as erro:
                status.configure(text=str(erro), text_color=tema.LARANJA_TEXTO)
        ctk.CTkButton(est, text="Adicionar estagiário", command=adicionar_estagiario,
                      fg_color=tema.VERDE, hover_color=tema.VERDE_HOVER).pack(side="left")

        nut = ctk.CTkFrame(card, fg_color="transparent")
        nut.pack(fill="x", padx=18, pady=(0, 10))
        ctk.CTkLabel(nut, text="Novo nutricionista (conta individual para assinatura)", font=tema.fonte(13, "bold"),
                     text_color=tema.TEXTO).pack(anchor="w", pady=(4, 4))
        linha1 = ctk.CTkFrame(nut, fg_color="transparent")
        linha1.pack(fill="x", pady=2)
        e_nome = ctk.CTkEntry(linha1, width=260, placeholder_text="Nome completo")
        e_nome.pack(side="left", padx=(0, 6))
        e_crn = ctk.CTkEntry(linha1, width=150, placeholder_text="CRN-6 1234")
        e_crn.pack(side="left", padx=6)
        linha2 = ctk.CTkFrame(nut, fg_color="transparent")
        linha2.pack(fill="x", pady=2)
        e_login = ctk.CTkEntry(linha2, width=180, placeholder_text="Login individual")
        e_login.pack(side="left", padx=(0, 6))
        e_senha = ctk.CTkEntry(linha2, width=180, placeholder_text="Senha (mínimo 8 caracteres)", show="*")
        e_senha.pack(side="left", padx=6)
        var_crn = tk.IntVar(value=0)
        ctk.CTkCheckBox(nut, text="Confirmo que consultei o conselho e conferi a identificação e a situação do CRN.",
                        variable=var_crn).pack(anchor="w", pady=(4, 6))
        def adicionar_nutricionista():
            usuario_id = None
            try:
                crn = evdb.validar_crn_formato(e_crn.get())
                if not crn:
                    raise ValueError("CRN inválido. Use o formato CRN-6 1234 e confira a regularidade no conselho.")
                if not var_crn.get():
                    raise ValueError("Marque a confirmação de conferência do CRN.")
                usuario_id = pep_db.criar_usuario(
                    caminho_db, e_login.get(), e_nome.get(), crn, e_senha.get())
                evdb.cadastrar_membro(
                    caminho_db, e_nome.get(), "nutricionista", crn=crn,
                    crn_conferido=True, id_usuario=usuario_id)
                for campo in (e_nome, e_crn, e_login, e_senha):
                    campo.delete(0, "end")
                var_crn.set(0)
                status.configure(text="Nutricionista cadastrado com conta individual e CRN conferido.",
                                 text_color=tema.VERDE)
                atualizar_lista()
            except Exception as erro:
                if usuario_id:
                    try:
                        pep_db.desativar_usuario(caminho_db, usuario_id)
                    except Exception:
                        pass
                status.configure(text=str(erro), text_color=tema.LARANJA_TEXTO)
        ctk.CTkButton(nut, text="Adicionar nutricionista", command=adicionar_nutricionista,
                      fg_color=tema.VERDE, hover_color=tema.VERDE_HOVER).pack(anchor="w", pady=(0, 4))

        lista = ctk.CTkFrame(card, fg_color="transparent")
        lista.pack(fill="x", padx=18, pady=(0, 14))
        ctk.CTkLabel(lista, text="Integrantes cadastrados", font=tema.fonte(13, "bold"),
                     text_color=tema.TEXTO).pack(anchor="w", pady=(4, 6))
        lista_itens = ctk.CTkFrame(lista, fg_color="transparent")
        lista_itens.pack(fill="x")
        def atualizar_lista():
            for filho in lista_itens.winfo_children():
                filho.destroy()
            try:
                membros = evdb.listar_equipe(caminho_db, ativos=False)
            except Exception as erro:
                status.configure(text=str(erro), text_color=tema.LARANJA_TEXTO)
                return
            for membro in membros:
                linha = ctk.CTkFrame(lista_itens, fg_color="transparent")
                linha.pack(fill="x", pady=2)
                situacao = "Ativo" if membro["ativo"] else "Inativo"
                detalhe = f"{membro['nome']} — {membro['funcao']} — {membro['crn'] or 'sem CRN'} — {situacao}"
                ctk.CTkLabel(linha, text=detalhe, anchor="w", text_color=tema.TEXTO).pack(side="left", fill="x", expand=True)
                if membro["ativo"]:
                    def desativar(mid=membro["id_membro"], nome=membro["nome"]):
                        if not messagebox.askyesno("Desativar integrante",
                                                   f"Desativar {nome}? Rascunhos pendentes impedem a desativação.",
                                                   parent=self.app):
                            return
                        try:
                            evdb.desativar_membro(caminho_db, mid)
                            status.configure(text=f"{nome} desativado.", text_color=tema.VERDE)
                            atualizar_lista()
                        except Exception as erro:
                            status.configure(text=str(erro), text_color=tema.LARANJA_TEXTO)
                    ctk.CTkButton(linha, text="Desativar", width=78, fg_color=tema.SUAVE,
                                  hover_color=tema.LARANJA, command=desativar).pack(side="right", padx=4)
        atualizar_lista()

    def _midias_personalizadas(self, raiz):
        """Gerencia somente imagens das orientações dos setores."""
        card = ctk.CTkFrame(raiz, fg_color=tema.BRANCO, border_width=1,
                            border_color=tema.BORDA, corner_radius=12)
        card.pack(fill="x", padx=24, pady=12)
        ctk.CTkLabel(card, text="Imagens das orientações dos setores",
                     font=tema.fonte(16, "bold"), text_color=tema.TEXTO).pack(
                         anchor="w", padx=18, pady=(16, 4))
        ctk.CTkLabel(card, text=(
            "Adicione ou substitua imagens das orientações usando o código correspondente (por exemplo, ENT-001). "
            "As escalas de Bristol, urina e aceitação alimentar utilizam as imagens padrão do NutriLab. "
            "Os arquivos das orientações ficam em ~/.nutrilab/midias e são preservados nas atualizações."
        ), font=tema.fonte(12), text_color=tema.SUAVE, wraplength=820,
            justify="left").pack(anchor="w", padx=18, pady=(0, 10))
        linha = ctk.CTkFrame(card, fg_color="transparent")
        linha.pack(fill="x", padx=14, pady=4)
        categoria = ctk.CTkOptionMenu(linha, values=["Orientações"],
            fg_color=tema.VERDE, button_color=tema.VERDE_HOVER, width=140)
        categoria.set("Orientações")
        categoria.pack(side="left", padx=4)
        identificador = ctk.CTkEntry(linha, width=220, placeholder_text="Identificador / código")
        identificador.pack(side="left", padx=4, fill="x", expand=True)
        status = ctk.CTkLabel(card, text="", font=tema.fonte(11), text_color=tema.SUAVE)
        status.pack(anchor="w", padx=18, pady=(2, 4))
        lista = ctk.CTkScrollableFrame(card, height=120, fg_color="transparent")
        lista.pack(fill="x", padx=12, pady=(0, 8))

        def atualizar():
            for w in lista.winfo_children():
                w.destroy()
            itens = [(cat, chave, caminho) for cat, chave, caminho in midias_usuario.listar_imagens() if cat == "orientacoes"]
            if not itens:
                ctk.CTkLabel(lista, text="Nenhuma imagem personalizada cadastrada.",
                             text_color=tema.SUAVE).pack(anchor="w", padx=8, pady=6)
                return
            for cat, chave, caminho in itens:
                rotulo = "Orientação · " + chave
                ctk.CTkLabel(lista, text=rotulo + " · " + caminho.name,
                             text_color=tema.TEXTO, anchor="w").pack(fill="x", padx=8, pady=2)

        def adicionar():
            cat = "orientacoes"
            chave = identificador.get().strip()
            if not chave:
                status.configure(text="Informe o identificador antes de selecionar a imagem.",
                                 text_color=tema.LARANJA_TEXTO)
                return
            origem = filedialog.askopenfilename(parent=self.app, title="Selecionar imagem",
                filetypes=[("Imagens", "*.png *.jpg *.jpeg *.webp")])
            if not origem:
                return
            try:
                destino = midias_usuario.salvar_imagem(cat, chave, origem)
            except Exception as erro:
                status.configure(text="Não foi possível salvar: " + str(erro),
                                 text_color=tema.LARANJA_TEXTO)
                return
            status.configure(text="Imagem salva em " + str(destino), text_color=tema.VERDE)
            atualizar()

        ctk.CTkButton(linha, text="Adicionar / substituir imagem", command=adicionar,
            fg_color=tema.VERDE, hover_color=tema.VERDE_HOVER).pack(side="left", padx=4)
        atualizar()

    def _refeicoes(self, raiz):
        """Configura janelas de distribuição pelo servidor HTTP autenticado."""
        card = ctk.CTkFrame(raiz, fg_color=tema.BRANCO, border_width=1,
                            border_color=tema.BORDA, corner_radius=12)
        card.pack(fill="x", padx=24, pady=12)
        ctk.CTkLabel(card, text="Horários de distribuição de refeições",
                     font=tema.fonte(16, "bold"), text_color=tema.TEXTO).pack(
                         anchor="w", padx=18, pady=(16, 4))
        ctk.CTkLabel(
            card,
            text="Configure separadamente as janelas de pacientes e funcionários. Os horários são lidos e gravados no servidor pela API HTTP; nenhuma conexão SQLite do servidor é aberta pelo desktop.",
            font=tema.fonte(12), text_color=tema.SUAVE, wraplength=820, justify="left"
        ).pack(anchor="w", padx=18, pady=(0, 10))

        nomes = {
            "desjejum": "Desjejum", "colacao": "Colação", "almoco": "Almoço",
            "lanche": "Lanche da tarde", "jantar": "Jantar", "ceia": "Ceia"
        }
        campos = {}
        grade = ctk.CTkFrame(card, fg_color="transparent")
        grade.pack(fill="x", padx=18, pady=(2, 8))
        titulos = ("Refeição", "Paciente — início", "Paciente — fim",
                   "Funcionário — início", "Funcionário — fim")
        for coluna, titulo in enumerate(titulos):
            ctk.CTkLabel(grade, text=titulo, font=tema.fonte(11, "bold"),
                         text_color=tema.TEXTO).grid(row=0, column=coluna, padx=4, pady=4, sticky="w")
        for linha, (refeicao, nome) in enumerate(nomes.items(), start=1):
            ctk.CTkLabel(grade, text=nome, font=tema.fonte(12),
                         text_color=tema.TEXTO).grid(row=linha, column=0, padx=4, pady=5, sticky="w")
            for publico, coluna_inicio in (("paciente", 1), ("funcionario", 3)):
                for deslocamento, campo in ((0, "inicio"), (1, "fim")):
                    entrada = ctk.CTkEntry(grade, width=112, placeholder_text="HH:MM")
                    entrada.grid(row=linha, column=coluna_inicio + deslocamento,
                                 padx=4, pady=3, sticky="ew")
                    campos[(publico, refeicao, campo)] = entrada
        for coluna in range(1, 5):
            grade.grid_columnconfigure(coluna, weight=1)

        status = ctk.CTkLabel(card, text="", font=tema.fonte(11),
                              text_color=tema.SUAVE, wraplength=800, justify="left")
        status.pack(anchor="w", padx=18, pady=(2, 6))

        def widgets_disponiveis():
            try:
                return bool(status.winfo_exists())
            except Exception:
                return False

        def carregar():
            api = self._sessao_api_contas_compartilhadas()
            if api is None:
                db_path = getattr(getattr(self.app, "mapa", None), "db", None)
                if db_path:
                    abrir_dialogo_conexao_http(
                        self.app, db_path, ao_conectar=lambda *_: carregar(),
                        status_widget=status, titulo="Horários de distribuição",
                    )
                else:
                    status.configure(text="Banco do computador indisponível para autenticação.", text_color=tema.LARANJA_TEXTO)
                return
            status.configure(text="Consultando horários no servidor…", text_color=tema.SUAVE)

            def buscar():
                return refeicoes_http.listar_janelas_refeicoes_http(api)

            def sucesso(janelas):
                if not widgets_disponiveis():
                    return
                existentes = {
                    (item["publico"], item["refeicao"]): item
                    for item in janelas
                }
                for (publico, refeicao, campo), entrada in campos.items():
                    entrada.delete(0, "end")
                    valor = existentes.get((publico, refeicao), {}).get(campo)
                    if valor:
                        entrada.insert(0, str(valor))
                status.configure(
                    text="Horários carregados do servidor HTTP.",
                    text_color=tema.VERDE,
                )

            def erro(exc):
                if widgets_disponiveis():
                    status.configure(
                        text="Não foi possível consultar os horários: " + str(exc),
                        text_color=tema.ERRO,
                    )

            ui_workers.executar_em_segundo_plano(
                self.app, buscar, ao_sucesso=sucesso, ao_erro=erro,
                nome="nutrilab-config-carregar-janelas-refeicoes-http",
            )

        def salvar():
            api = self._sessao_api_contas_compartilhadas()
            if api is None:
                db_path = getattr(getattr(self.app, "mapa", None), "db", None)
                if db_path:
                    abrir_dialogo_conexao_http(
                        self.app, db_path, ao_conectar=lambda *_: salvar(),
                        status_widget=status, titulo="Salvar horários de distribuição",
                    )
                else:
                    status.configure(text="Banco do computador indisponível para autenticação.", text_color=tema.LARANJA_TEXTO)
                return
            operacoes = []
            for publico in ("paciente", "funcionario"):
                for refeicao, nome in nomes.items():
                    inicio = campos[(publico, refeicao, "inicio")].get().strip()
                    fim = campos[(publico, refeicao, "fim")].get().strip()
                    if bool(inicio) != bool(fim):
                        status.configure(
                            text=f"Preencha início e fim ou deixe ambos vazios: {nome} — {publico}.",
                            text_color=tema.LARANJA_TEXTO,
                        )
                        return
                    if inicio and fim:
                        try:
                            hora_inicio = __import__("datetime").time.fromisoformat(inicio)
                            hora_fim = __import__("datetime").time.fromisoformat(fim)
                        except ValueError:
                            status.configure(
                                text=f"Use o formato HH:MM: {nome} — {publico}.",
                                text_color=tema.LARANJA_TEXTO,
                            )
                            return
                        if hora_inicio >= hora_fim:
                            status.configure(
                                text=f"O início deve ser anterior ao fim: {nome} — {publico}.",
                                text_color=tema.LARANJA_TEXTO,
                            )
                            return
                    operacoes.append((publico, refeicao, inicio or None, fim or None))

            status.configure(text="Salvando horários no servidor HTTP…", text_color=tema.SUAVE)

            def enviar():
                for publico, refeicao, inicio, fim in operacoes:
                    refeicoes_http.salvar_janela_refeicao_http(
                        api, publico, refeicao, inicio, fim
                    )
                return len(operacoes)

            def sucesso(total):
                if widgets_disponiveis():
                    status.configure(
                        text=f"{total} configuração(ões) enviada(s) ao servidor. Campos vazios removem a janela.",
                        text_color=tema.VERDE,
                    )

            def erro(exc):
                if widgets_disponiveis():
                    status.configure(
                        text="Falha ao salvar horários pela API HTTP: " + str(exc)
                        + ". Revise os campos e tente novamente.",
                        text_color=tema.ERRO,
                    )

            ui_workers.executar_em_segundo_plano(
                self.app, enviar, ao_sucesso=sucesso, ao_erro=erro,
                nome="nutrilab-config-salvar-janelas-refeicoes-http",
            )

        botoes = ctk.CTkFrame(card, fg_color="transparent")
        botoes.pack(anchor="w", padx=18, pady=(4, 14))
        ctk.CTkButton(
            botoes, text="Conectar servidor HTTP",
            command=self._conectar_servidor_contas_compartilhadas,
            fg_color=tema.SUAVE, hover_color=tema.BORDA, text_color=tema.TEXTO,
        ).pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            botoes, text="Atualizar horários", command=carregar,
            fg_color=tema.SUAVE, hover_color=tema.BORDA, text_color=tema.TEXTO,
        ).pack(side="left", padx=6)
        ctk.CTkButton(
            botoes, text="Salvar horários das refeições", command=salvar,
            fg_color=tema.VERDE, hover_color=tema.VERDE_HOVER,
            font=tema.fonte(12, "bold"),
        ).pack(side="left", padx=6)
        carregar()

    def _precos_refeicoes(self, raiz):
        """Define custos unitários por refeição através da API HTTP do servidor."""
        card = ctk.CTkFrame(raiz, fg_color=tema.BRANCO, border_width=1,
                            border_color=tema.BORDA, corner_radius=12)
        card.pack(fill="x", padx=24, pady=12)
        ctk.CTkLabel(card, text="Custos por porção das refeições",
                     font=tema.fonte(16, "bold"), text_color=tema.TEXTO).pack(
                         anchor="w", padx=18, pady=(16, 4))
        ctk.CTkLabel(
            card,
            text="Informe o custo unitário de cada refeição para pacientes, funcionários e acompanhantes. Os valores são lidos e gravados no servidor pela API HTTP, preservando o custo registrado em cada entrega.",
            font=tema.fonte(12), text_color=tema.SUAVE, wraplength=820, justify="left"
        ).pack(anchor="w", padx=18, pady=(0, 10))

        nomes = {
            "desjejum": "Desjejum", "colacao": "Colação", "almoco": "Almoço",
            "lanche": "Lanche da tarde", "jantar": "Jantar", "ceia": "Ceia"
        }
        publicos = (("paciente", "Paciente"), ("funcionario", "Funcionário"),
                    ("acompanhante", "Acompanhante"))
        grade = ctk.CTkFrame(card, fg_color="transparent")
        grade.pack(fill="x", padx=18, pady=(2, 8))
        titulos = ("Refeição", "Paciente (R$)", "Funcionário (R$)", "Acompanhante (R$)")
        for coluna, titulo in enumerate(titulos):
            ctk.CTkLabel(grade, text=titulo, font=tema.fonte(11, "bold"),
                         text_color=tema.TEXTO).grid(row=0, column=coluna, padx=4, pady=4, sticky="w")
        campos = {}
        for linha, (refeicao, nome) in enumerate(nomes.items(), start=1):
            ctk.CTkLabel(grade, text=nome, font=tema.fonte(12),
                         text_color=tema.TEXTO).grid(row=linha, column=0, padx=4, pady=5, sticky="w")
            for coluna, (publico, _) in enumerate(publicos, start=1):
                entrada = ctk.CTkEntry(grade, width=120, placeholder_text="Custo / porção")
                entrada.grid(row=linha, column=coluna, padx=4, pady=3, sticky="ew")
                campos[(publico, refeicao)] = entrada
        for coluna in range(1, 4):
            grade.grid_columnconfigure(coluna, weight=1)

        status = ctk.CTkLabel(card, text="", font=tema.fonte(11),
                              text_color=tema.SUAVE, wraplength=800, justify="left")
        status.pack(anchor="w", padx=18, pady=(2, 6))

        def widgets_disponiveis():
            try:
                return bool(status.winfo_exists())
            except Exception:
                return False

        def carregar():
            api = self._sessao_api_contas_compartilhadas()
            if api is None:
                db_path = getattr(getattr(self.app, "mapa", None), "db", None)
                if db_path:
                    abrir_dialogo_conexao_http(
                        self.app, db_path, ao_conectar=lambda *_: carregar(),
                        status_widget=status, titulo="Custos por porção das refeições",
                    )
                else:
                    status.configure(text="Banco do computador indisponível para autenticação.", text_color=tema.LARANJA_TEXTO)
                return
            status.configure(text="Consultando custos no servidor…", text_color=tema.SUAVE)

            def buscar():
                return refeicoes_http.listar_precos_refeicoes_http(api)

            def sucesso(precos):
                if not widgets_disponiveis():
                    return
                existentes = {
                    (item["publico"], item["refeicao"]): item
                    for item in precos
                }
                for chave, entrada in campos.items():
                    entrada.delete(0, "end")
                    valor = existentes.get(chave, {}).get("valor_unitario")
                    if valor is not None:
                        entrada.insert(0, str(valor).replace(".", ","))
                status.configure(
                    text="Custos carregados do servidor HTTP.",
                    text_color=tema.VERDE,
                )

            def erro(exc):
                if widgets_disponiveis():
                    status.configure(
                        text="Não foi possível consultar os custos: " + str(exc),
                        text_color=tema.ERRO,
                    )

            ui_workers.executar_em_segundo_plano(
                self.app, buscar, ao_sucesso=sucesso, ao_erro=erro,
                nome="nutrilab-config-carregar-precos-refeicoes-http",
            )

        def salvar():
            api = self._sessao_api_contas_compartilhadas()
            if api is None:
                db_path = getattr(getattr(self.app, "mapa", None), "db", None)
                if db_path:
                    abrir_dialogo_conexao_http(
                        self.app, db_path, ao_conectar=lambda *_: salvar(),
                        status_widget=status, titulo="Salvar horários de distribuição",
                    )
                else:
                    status.configure(text="Banco do computador indisponível para autenticação.", text_color=tema.LARANJA_TEXTO)
                return
            operacoes = []
            from decimal import Decimal, InvalidOperation
            for publico, _ in publicos:
                for refeicao in nomes:
                    valor = campos[(publico, refeicao)].get().strip().replace(",", ".")
                    if valor:
                        try:
                            numero = Decimal(valor)
                        except InvalidOperation:
                            status.configure(
                                text=f"Informe um custo numérico válido para {nomes[refeicao]} — {publico}.",
                                text_color=tema.LARANJA_TEXTO,
                            )
                            return
                        if not numero.is_finite() or numero < 0:
                            status.configure(
                                text=f"O custo não pode ser negativo ou inválido: {nomes[refeicao]} — {publico}.",
                                text_color=tema.LARANJA_TEXTO,
                            )
                            return
                        valor = format(numero, "f")
                    else:
                        valor = None
                    operacoes.append((publico, refeicao, valor))

            status.configure(text="Salvando custos no servidor HTTP…", text_color=tema.SUAVE)

            def enviar():
                for publico, refeicao, valor in operacoes:
                    refeicoes_http.salvar_preco_refeicao_http(
                        api, publico, refeicao, valor
                    )
                return len(operacoes)

            def sucesso(total):
                if widgets_disponiveis():
                    status.configure(
                        text=f"{total} configuração(ões) enviada(s) ao servidor. Campos vazios removem o custo.",
                        text_color=tema.VERDE,
                    )

            def erro(exc):
                if widgets_disponiveis():
                    status.configure(
                        text="Falha ao salvar custos pela API HTTP: " + str(exc)
                        + ". Revise os campos e tente novamente.",
                        text_color=tema.ERRO,
                    )

            ui_workers.executar_em_segundo_plano(
                self.app, enviar, ao_sucesso=sucesso, ao_erro=erro,
                nome="nutrilab-config-salvar-precos-refeicoes-http",
            )

        botoes = ctk.CTkFrame(card, fg_color="transparent")
        botoes.pack(anchor="w", padx=18, pady=(4, 14))
        ctk.CTkButton(
            botoes, text="Conectar servidor HTTP",
            command=self._conectar_servidor_contas_compartilhadas,
            fg_color=tema.SUAVE, hover_color=tema.BORDA, text_color=tema.TEXTO,
        ).pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            botoes, text="Atualizar custos", command=carregar,
            fg_color=tema.SUAVE, hover_color=tema.BORDA, text_color=tema.TEXTO,
        ).pack(side="left", padx=6)
        ctk.CTkButton(
            botoes, text="Salvar custos por porção", command=salvar,
            fg_color=tema.VERDE, hover_color=tema.VERDE_HOVER,
            font=tema.fonte(12, "bold"),
        ).pack(side="left", padx=6)
        carregar()
    def _precos_refeicoes(self, raiz):
        """Define custos unitários por refeição através da API HTTP do servidor."""
        card = ctk.CTkFrame(raiz, fg_color=tema.BRANCO, border_width=1,
                            border_color=tema.BORDA, corner_radius=12)
        card.pack(fill="x", padx=24, pady=12)
        ctk.CTkLabel(card, text="Custos por porção das refeições",
                     font=tema.fonte(16, "bold"), text_color=tema.TEXTO).pack(
                         anchor="w", padx=18, pady=(16, 4))
        ctk.CTkLabel(
            card,
            text="Informe o custo unitário de cada refeição para pacientes, funcionários e acompanhantes. Os valores são lidos e gravados no servidor pela API HTTP, preservando o custo registrado em cada entrega.",
            font=tema.fonte(12), text_color=tema.SUAVE, wraplength=820, justify="left"
        ).pack(anchor="w", padx=18, pady=(0, 10))

        nomes = {
            "desjejum": "Desjejum", "colacao": "Colação", "almoco": "Almoço",
            "lanche": "Lanche da tarde", "jantar": "Jantar", "ceia": "Ceia"
        }
        publicos = (("paciente", "Paciente"), ("funcionario", "Funcionário"),
                    ("acompanhante", "Acompanhante"))
        grade = ctk.CTkFrame(card, fg_color="transparent")
        grade.pack(fill="x", padx=18, pady=(2, 8))
        titulos = ("Refeição", "Paciente (R$)", "Funcionário (R$)", "Acompanhante (R$)")
        for coluna, titulo in enumerate(titulos):
            ctk.CTkLabel(grade, text=titulo, font=tema.fonte(11, "bold"),
                         text_color=tema.TEXTO).grid(row=0, column=coluna, padx=4, pady=4, sticky="w")
        campos = {}
        for linha, (refeicao, nome) in enumerate(nomes.items(), start=1):
            ctk.CTkLabel(grade, text=nome, font=tema.fonte(12),
                         text_color=tema.TEXTO).grid(row=linha, column=0, padx=4, pady=5, sticky="w")
            for coluna, (publico, _) in enumerate(publicos, start=1):
                entrada = ctk.CTkEntry(grade, width=120, placeholder_text="Custo / porção")
                entrada.grid(row=linha, column=coluna, padx=4, pady=3, sticky="ew")
                campos[(publico, refeicao)] = entrada
        for coluna in range(1, 4):
            grade.grid_columnconfigure(coluna, weight=1)

        status = ctk.CTkLabel(card, text="", font=tema.fonte(11),
                              text_color=tema.SUAVE, wraplength=800, justify="left")
        status.pack(anchor="w", padx=18, pady=(2, 6))

        def widgets_disponiveis():
            try:
                return bool(status.winfo_exists())
            except Exception:
                return False

        def carregar():
            api = self._sessao_api_contas_compartilhadas()
            if api is None:
                status.configure(
                    text="Conecte uma conta Administrador ao servidor HTTP para consultar e alterar os custos.",
                    text_color=tema.LARANJA_TEXTO,
                )
                return
            status.configure(text="Consultando custos no servidor…", text_color=tema.SUAVE)

            def buscar():
                return refeicoes_http.listar_precos_refeicoes_http(api)

            def sucesso(precos):
                if not widgets_disponiveis():
                    return
                existentes = {
                    (item["publico"], item["refeicao"]): item
                    for item in precos
                }
                for chave, entrada in campos.items():
                    entrada.delete(0, "end")
                    valor = existentes.get(chave, {}).get("valor_unitario")
                    if valor is not None:
                        entrada.insert(0, str(valor).replace(".", ","))
                status.configure(
                    text="Custos carregados do servidor HTTP.",
                    text_color=tema.VERDE,
                )

            def erro(exc):
                if widgets_disponiveis():
                    status.configure(
                        text="Não foi possível consultar os custos: " + str(exc),
                        text_color=tema.ERRO,
                    )

            ui_workers.executar_em_segundo_plano(
                self.app, buscar, ao_sucesso=sucesso, ao_erro=erro,
                nome="nutrilab-config-carregar-precos-refeicoes-http",
            )

        def salvar():
            api = self._sessao_api_contas_compartilhadas()
            if api is None:
                status.configure(
                    text="Conecte uma conta Administrador ao servidor HTTP antes de salvar.",
                    text_color=tema.LARANJA_TEXTO,
                )
                return
            operacoes = []
            from decimal import Decimal, InvalidOperation
            for publico, _ in publicos:
                for refeicao in nomes:
                    valor = campos[(publico, refeicao)].get().strip().replace(",", ".")
                    if valor:
                        try:
                            numero = Decimal(valor)
                        except InvalidOperation:
                            status.configure(
                                text=f"Informe um custo numérico válido para {nomes[refeicao]} — {publico}.",
                                text_color=tema.LARANJA_TEXTO,
                            )
                            return
                        if not numero.is_finite() or numero < 0:
                            status.configure(
                                text=f"O custo não pode ser negativo ou inválido: {nomes[refeicao]} — {publico}.",
                                text_color=tema.LARANJA_TEXTO,
                            )
                            return
                        valor = format(numero, "f")
                    else:
                        valor = None
                    operacoes.append((publico, refeicao, valor))

            status.configure(text="Salvando custos no servidor HTTP…", text_color=tema.SUAVE)

            def enviar():
                for publico, refeicao, valor in operacoes:
                    refeicoes_http.salvar_preco_refeicao_http(
                        api, publico, refeicao, valor
                    )
                return len(operacoes)

            def sucesso(total):
                if widgets_disponiveis():
                    status.configure(
                        text=f"{total} configuração(ões) enviada(s) ao servidor. Campos vazios removem o custo.",
                        text_color=tema.VERDE,
                    )

            def erro(exc):
                if widgets_disponiveis():
                    status.configure(
                        text="Falha ao salvar custos pela API HTTP: " + str(exc)
                        + ". Revise os campos e tente novamente.",
                        text_color=tema.ERRO,
                    )

            ui_workers.executar_em_segundo_plano(
                self.app, enviar, ao_sucesso=sucesso, ao_erro=erro,
                nome="nutrilab-config-salvar-precos-refeicoes-http",
            )

        botoes = ctk.CTkFrame(card, fg_color="transparent")
        botoes.pack(anchor="w", padx=18, pady=(4, 14))
        ctk.CTkButton(
            botoes, text="Conectar servidor HTTP",
            command=self._conectar_servidor_contas_compartilhadas,
            fg_color=tema.SUAVE, hover_color=tema.BORDA, text_color=tema.TEXTO,
        ).pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            botoes, text="Atualizar custos", command=carregar,
            fg_color=tema.SUAVE, hover_color=tema.BORDA, text_color=tema.TEXTO,
        ).pack(side="left", padx=6)
        ctk.CTkButton(
            botoes, text="Salvar custos por porção", command=salvar,
            fg_color=tema.VERDE, hover_color=tema.VERDE_HOVER,
            font=tema.fonte(12, "bold"),
        ).pack(side="left", padx=6)
        carregar()

    def _backups(self, raiz):
        """Lista snapshots locais por data e permite restauração protegida."""
        caminho_db = db_service.caminho_banco()
        card = ctk.CTkFrame(raiz, fg_color=tema.BRANCO, border_width=1,
                           border_color=tema.BORDA, corner_radius=12)
        card.pack(fill="x", padx=24, pady=(4, 12))
        ctk.CTkLabel(card, text="Backups e recuperação de dados",
                     font=tema.fonte(16, "bold"), text_color=tema.TEXTO).pack(
                         anchor="w", padx=18, pady=(16, 4))
        ctk.CTkLabel(
            card,
            text="As cópias ficam na pasta backups, ao lado do banco. Restaurar substitui o banco atual "
                 "pela cópia escolhida e cria automaticamente uma cópia de segurança do estado atual.",
            font=tema.fonte(12), text_color=tema.SUAVE, wraplength=760, justify="left"
        ).pack(anchor="w", padx=18, pady=(0, 10))

        arquivos = list(reversed(db_service.listar_backups(caminho_db)))
        if not arquivos:
            ctk.CTkLabel(card, text="Nenhum backup encontrado nesta instalação.",
                         font=tema.fonte(12), text_color=tema.SUAVE).pack(
                             anchor="w", padx=18, pady=(0, 14))
            return

        opcoes = {}
        for arquivo in arquivos:
            nome = arquivo.name
            import re
            m = re.search(r"\.backup_(\d{8})-(\d{6})_(.+)\.db$", nome)
            if m:
                data = f"{m.group(1)[6:8]}/{m.group(1)[4:6]}/{m.group(1)[0:4]}"
                hora = f"{m.group(2)[0:2]}:{m.group(2)[2:4]}:{m.group(2)[4:6]}"
                motivo = m.group(3).replace("-", " ")
                rotulo = f"{data} {hora} — {motivo}"
            else:
                rotulo = nome
            opcoes[rotulo] = arquivo

        seletor = ctk.CTkOptionMenu(card, values=list(opcoes),
                                    width=360, fg_color=tema.VERDE,
                                    button_color=tema.VERDE_HOVER)
        seletor.set(next(iter(opcoes)))
        seletor.pack(anchor="w", padx=18, pady=(0, 10))
        status = ctk.CTkLabel(card, text=f"{len(arquivos)} backup(s) disponível(is).",
                              font=tema.fonte(12), text_color=tema.SUAVE)
        status.pack(anchor="w", padx=18, pady=(0, 8))

        def restaurar():
            arquivo = opcoes.get(seletor.get())
            if arquivo is None:
                status.configure(text="Selecione um backup válido.", text_color=tema.LARANJA_TEXTO)
                return
            if not messagebox.askyesno(
                "Confirmar restauração",
                "O banco atual será substituído pelo backup selecionado. "
                "Uma cópia do estado atual será criada automaticamente antes da troca. "
                "Deseja continuar?"
            ):
                return
            try:
                resultado = db_service.restaurar_backup(arquivo, caminho_db)
            except Exception as erro:
                messagebox.showerror("Falha na restauração",
                                     f"A restauração não foi concluída. Se houve falha na troca, use a cópia pre-restauração criada automaticamente.\n\nDetalhe: {erro}")
                return
            messagebox.showinfo(
                "Restauração concluída",
                f"Backup restaurado com sucesso.\n\nCópia do estado anterior: "
                f"{resultado.copia_de_seguranca or 'não necessária'}.\n\n"
                "Feche e abra novamente o NutriLab para recarregar os dados restaurados."
            )
            status.configure(text="Restauração concluída. Reinicie o aplicativo.",
                              text_color=tema.VERDE)

        ctk.CTkButton(card, text="Restaurar backup selecionado", command=restaurar,
                      fg_color=tema.LARANJA, hover_color=tema.LARANJA_TEXTO,
                      font=tema.fonte(12, "bold")).pack(anchor="w", padx=18, pady=(0, 14))

    def _migracao_versao_anterior(self, raiz):
        """Localiza e inventaria uma instalação anterior sem modificar sua pasta."""
        card = ctk.CTkFrame(raiz, fg_color=tema.BRANCO, border_width=1,
                            border_color=tema.BORDA, corner_radius=12)
        card.pack(fill="x", padx=24, pady=(4, 12))
        ctk.CTkLabel(card, text="Verificar dados de outra versão do NutriLab",
                     font=tema.fonte(16, "bold"), text_color=tema.TEXTO).pack(
                         anchor="w", padx=18, pady=(16, 4))
        ctk.CTkLabel(
            card,
            text="Localize a pasta antiga (por exemplo, App_clinica-main). O NutriLab fará uma leitura dos bancos SQLite e arquivos auxiliares, mostrando tabelas, quantidades e integridade. Esta verificação não altera nem apaga a pasta selecionada e ainda não importa os dados.",
            font=tema.fonte(12), text_color=tema.SUAVE, wraplength=800, justify="left"
        ).pack(anchor="w", padx=18, pady=(0, 10))
        status = ctk.CTkLabel(card, text="Nenhuma pasta anterior analisada.",
                              font=tema.fonte(12), text_color=tema.SUAVE,
                              wraplength=800, justify="left")
        status.pack(anchor="w", padx=18, pady=(0, 8))

        def verificar():
            pasta = filedialog.askdirectory(
                parent=self.app,
                title="Selecione a pasta da versão anterior (ex.: App_clinica-main)"
            )
            if not pasta:
                return
            try:
                inventario = migracao_retroativa.analisar_pasta_anterior(pasta)
                resumo = migracao_retroativa.resumir_inventario(inventario)
            except Exception as erro:
                status.configure(text="Falha ao analisar a pasta: " + str(erro),
                                 text_color=tema.LARANJA_TEXTO)
                messagebox.showerror("Verificação da versão anterior", str(erro), parent=self.app)
                return
            total = len(inventario["bancos"])
            validos = sum(1 for banco in inventario["bancos"] if banco["integro"])
            status.configure(
                text="Análise concluída: {} banco(s), {} íntegro(s), {} arquivo(s) auxiliar(es). "
                     "Consulte o relatório para conferir os dados encontrados.".format(
                         total, validos, len(inventario["arquivos_auxiliares"])
                     ),
                text_color=tema.VERDE if total else tema.LARANJA_TEXTO
            )
            messagebox.showinfo("Inventário da versão anterior", resumo, parent=self.app)
            fontes_clinicas = [Path(pasta) / b["arquivo"] for b in inventario["bancos"]
                               if (Path(b["arquivo"]).name.lower() == "clinica.db" or Path(b["arquivo"]).name.lower().startswith("clinica.backup_")) and b["integro"]]
            fontes_mobile = [Path(pasta) / b["arquivo"] for b in inventario["bancos"]
                             if (Path(b["arquivo"]).name.lower() == "mobile.db" or Path(b["arquivo"]).name.lower().startswith("mobile.backup_")) and b["integro"]]
            if not fontes_clinicas and not fontes_mobile and not inventario["arquivos_auxiliares"]:
                return
            if not messagebox.askyesno(
                "Confirmar importação",
                "Foram encontrados bancos íntegros. Deseja mesclar os registros compatíveis agora?\n\n"
                "Os dados atuais não serão substituídos. Registros com IDs conflitantes serão preservados "
                "no destino e listados no relatório. Será criado um backup verificado antes de cada banco. "
                "A pasta antiga permanecerá intacta.\n\n"
                "Anexos de pacientes serão copiados para a pasta canônica; planilhas, catálogos e demais arquivos serão preservados em importados_versoes_anteriores. Arquivos existentes nunca serão substituídos.",
                parent=self.app
            ):
                return

            destinos = []
            banco_atual = getattr(getattr(self.app, "mapa", None), "db", None)
            if banco_atual and fontes_clinicas:
                destinos.extend((origem, banco_atual, "banco clínico") for origem in fontes_clinicas)
            if fontes_mobile:
                try:
                    destino_mobile = self._mobile_db_path()
                    if Path(destino_mobile).is_file():
                        destinos.extend((origem, destino_mobile, "banco mobile") for origem in fontes_mobile)
                except Exception as erro:
                    status.configure(text="Banco clínico verificado; não foi possível localizar o destino mobile: "
                                     + str(erro), text_color=tema.LARANJA_TEXTO)

            if not destinos and not inventario["arquivos_auxiliares"]:
                messagebox.showwarning(
                    "Importação não realizada",
                    "Nenhum banco de destino ativo foi localizado. Abra o módulo correspondente e tente novamente.",
                    parent=self.app
                )
                return

            relatorios = []
            for origem, destino, tipo in destinos:
                try:
                    resultado = migracao_retroativa.mesclar_banco_sqlite(origem, destino)
                    detalhes_conflitos = " | ".join(
                        str(x) for x in resultado["conflitos"][:10]
                    ) or "nenhum"
                    detalhes_pendentes = ", ".join(
                        f"{nome}: {qtd}" for nome, qtd in resultado["pendentes"].items()
                    ) or "nenhum"
                    tabelas_ignoradas = ", ".join(
                        x["tabela"] for x in resultado["tabelas_ignoradas"]
                    ) or "nenhuma"
                    relatorios.append(
                        f"{tipo}: {origem.name}\n"
                        f"Registros adicionados: {resultado['total_inseridos']}\n"
                        f"Conflitos preservados: {resultado['total_conflitos']}\n"
                        f"Detalhes (até 10): {detalhes_conflitos}\n"
                        f"Dependências pendentes: {detalhes_pendentes}\n"
                        f"Tabelas ignoradas: {tabelas_ignoradas}\n"
                        f"Backup: {resultado['backup']}"
                    )
                except Exception as erro:
                    relatorios.append(f"{tipo}: FALHA ao importar {origem}\n{type(erro).__name__}: {erro}")

            try:
                arquivos = migracao_retroativa.copiar_arquivos_auxiliares(
                    pasta, db_service.diretorio_dados()
                )
                relatorios.append(
                    "Arquivos auxiliares: {} copiado(s), {} já idêntico(s), {} conflito(s) preservado(s), {} erro(s)."
                    .format(arquivos["total_copiados"], arquivos["total_iguais"],
                            arquivos["total_conflitos"], arquivos["total_erros"]))
                relatorios.append("Conflitos de arquivos: " + (
                    ", ".join(x["arquivo"] for x in arquivos["conflitos"][:15]) or "nenhum"
                ))
                relatorios.append("Falhas de cópia: " + (
                    ", ".join(x["arquivo"] for x in arquivos["erros"][:15]) or "nenhuma"
                ))
            except Exception as erro:
                relatorios.append("Arquivos auxiliares: falha ao copiar: " + str(erro))
            texto_resultado = "\n\n".join(relatorios)
            status.configure(text="Importação concluída. Consulte o relatório para verificar registros "
                             "adicionados, conflitos e backups.", text_color=tema.VERDE)
            messagebox.showinfo("Resultado da importação", texto_resultado, parent=self.app)

        ctk.CTkButton(card, text="Localizar pasta e verificar dados",
                      command=verificar, fg_color=tema.VERDE,
                      hover_color=tema.VERDE_HOVER,
                      font=tema.fonte(12, "bold")).pack(anchor="w", padx=18, pady=(0, 14))

    def _bases_teste(self, raiz):
        """Exporta a base completa e abre cópias isoladas, sem tocar na produção."""
        caminho_db = Path(db_service.caminho_banco())
        card = ctk.CTkFrame(raiz, fg_color=tema.BRANCO, border_width=1,
                            border_color=tema.BORDA, corner_radius=12)
        card.pack(fill="x", padx=24, pady=(4, 12))
        ctk.CTkLabel(card, text="Bases de pacientes para testes",
                     font=tema.fonte(16, "bold"), text_color=tema.TEXTO).pack(
                         anchor="w", padx=18, pady=(16, 4))
        ctk.CTkLabel(
            card,
            text="Exporte uma cópia completa do banco (pacientes e registros clínicos relacionados) ou importe um arquivo .db como uma nova base de testes. A importação nunca substitui a base de produção: abre outra instância do NutriLab com banco isolado.",
            font=tema.fonte(12), text_color=tema.SUAVE, wraplength=820, justify="left"
        ).pack(anchor="w", padx=18, pady=(0, 8))
        ctk.CTkLabel(
            card,
            text="Atenção: a exportação pode conter dados pessoais e informações de saúde. Use somente arquivos autorizados e armazene-os em local protegido.",
            font=tema.fonte(12, "bold"), text_color=tema.LARANJA_TEXTO,
            wraplength=820, justify="left"
        ).pack(anchor="w", padx=18, pady=(0, 12))

        def exportar():
            if not messagebox.askyesno(
                "Confirmar exportação",
                "O arquivo incluirá pacientes, prontuários e demais registros clínicos presentes no banco. "
                "Confirma que possui autorização para exportar e armazenar esses dados?"
            ):
                return
            try:
                data_exportacao = __import__("datetime").date.today().isoformat()
                nome = "NutriLab_base_teste_%s.db" % data_exportacao
                def gerar_base(temporario):
                    # O exportador de base usa criação exclusiva e atômica:
                    # remove o placeholder vazio criado pelo gerenciador central.
                    Path(temporario).unlink(missing_ok=True)
                    base_testes.exportar_base_teste(caminho_db, temporario)

                arquivo = exportacoes.gerar_exportacao(
                    "Backups", nome, gerar_base
                )
            except Exception as erro:
                messagebox.showerror("Falha na exportação", str(erro))
                return
            messagebox.showinfo(
                "Exportação concluída",
                "Cópia consistente criada e validada em Exportações/Backups. "
                "A base em uso não foi alterada.\n\n" + str(arquivo)
            )

        def importar_e_abrir():
            origem = filedialog.askopenfilename(
                title="Selecionar base exportada do NutriLab",
                filetypes=[("Banco SQLite", "*.db"), ("Todos os arquivos", "*.*")]
            )
            if not origem:
                return
            if not messagebox.askyesno(
                "Importar como base de testes",
                "Será criada uma NOVA cópia em 'bases_teste' e aberta em outra janela. "
                "A base de produção não será substituída. Os dados importados podem conter informações pessoais e de saúde.\n\n"
                "Deseja continuar?"
            ):
                return
            try:
                copia = base_testes.importar_base_teste(origem)
                base_testes.abrir_base_teste(copia, banco_producao=caminho_db)
            except Exception as erro:
                messagebox.showerror("Falha na importação", str(erro))
                return
            messagebox.showinfo(
                "Ambiente de testes aberto",
                "A cópia foi criada em:\n" + str(copia)
                + "\n\nA outra janela está identificada como AMBIENTE DE TESTES."
            )

        def abrir_existente():
            origem = filedialog.askopenfilename(
                title="Abrir base de testes existente",
                filetypes=[("Banco SQLite", "*.db"), ("Todos os arquivos", "*.*")]
            )
            if not origem:
                return
            try:
                base_testes.abrir_base_teste(origem, banco_producao=caminho_db)
            except Exception as erro:
                messagebox.showerror("Não foi possível abrir a base de testes", str(erro))

        botoes = ctk.CTkFrame(card, fg_color="transparent")
        botoes.pack(fill="x", padx=14, pady=(0, 14))
        ctk.CTkButton(botoes, text="Exportar base atual",
                      command=exportar, fg_color=tema.VERDE,
                      hover_color=tema.VERDE_HOVER).pack(side="left", padx=4)
        ctk.CTkButton(botoes, text="Importar e abrir em testes",
                      command=importar_e_abrir, fg_color=tema.AZUL,
                      hover_color=tema.AZUL_HOVER).pack(side="left", padx=4)
        ctk.CTkButton(botoes, text="Abrir base de testes existente",
                      command=abrir_existente, fg_color=tema.SUAVE,
                      hover_color=tema.BORDA).pack(side="left", padx=4)

    def _aplicar(self, nome):
        modo = self.OPCOES.get(nome, "Light")
        ctk.set_appearance_mode(modo)
        # O CustomTkinter atualiza os componentes com cores em tupla; ttk exige reaplicar os estilos.
        try:
            tema.aplicar_tema_ttk(self.app)
        except Exception:
            pass
        dados = _ler()
        dados["aparencia"] = modo
        if _salvar(dados):
            if hasattr(self, "lbl_status"):
                self.lbl_status.configure(text="Aparência salva. A alteração já está aplicada.", text_color=tema.VERDE)
        elif hasattr(self, "lbl_status"):
            self.lbl_status.configure(text="Não foi possível salvar a preferência.", text_color=tema.LARANJA_TEXTO)
