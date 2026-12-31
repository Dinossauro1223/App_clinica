"""Registro e visualização observacional de HGT por paciente.

Não estima curvas fisiológicas nem altera condutas. Gráfico desenhado em Canvas para
evitar dependências adicionais e manter compatibilidade com o executável Windows.
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
import json
from datetime import datetime, timedelta
import tkinter as tk
from tkinter import ttk, messagebox

import customtkinter as ctk
import tema
import monitoramento_enteral as me
from ui_canvas_cache import CanvasItensPersistentes


CONTEXTOS = ("Jejum", "Pré-prandial", "Pós-prandial", "Aleatória")


def criar_tabela(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS HGT_Registros (
            id_hgt INTEGER PRIMARY KEY AUTOINCREMENT,
            id_paciente INTEGER NOT NULL,
            valor_mg_dl REAL NOT NULL CHECK(valor_mg_dl > 0 AND valor_mg_dl < 2000),
            medido_em TEXT NOT NULL,
            contexto TEXT NOT NULL CHECK(contexto IN ('Jejum','Pré-prandial','Pós-prandial','Aleatória')),
            observacoes TEXT,
            criado_em TEXT NOT NULL,
            atualizado_em TEXT,
            ativo INTEGER NOT NULL DEFAULT 1 CHECK(ativo IN (0,1))
        )
    """)
    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_hgt_paciente_data
        ON HGT_Registros(id_paciente, medido_em, ativo)
    """)


def salvar_hgt(caminho, id_paciente, valor, medido_em, contexto, observacoes="",
               id_hgt=None, agora=None):
    """Insere ou corrige medição. Exclusões lógicas preservam histórico."""
    valor = float(valor)
    if not 0 < valor < 2000:
        raise ValueError("O HGT deve ser maior que zero e menor que 2000 mg/dL.")
    texto_data_hora = str(medido_em or "").strip()
    dt = None
    for formato in ("%d/%m/%Y %H:%M", "%Y-%m-%d %H:%M"):
        try:
            dt = datetime.strptime(texto_data_hora, formato)
            break
        except (TypeError, ValueError):
            continue
    if dt is None:
        raise ValueError("Informe data e horário no formato DD/MM/AAAA HH:MM.")
    if contexto not in CONTEXTOS:
        raise ValueError("Contexto glicêmico inválido.")
    carimbo = (agora or datetime.now()).isoformat(timespec="seconds")
    with closing(sqlite3.connect(caminho)) as conn, conn:
        criar_tabela(conn)
        if id_hgt is None:
            cur = conn.execute("""
                INSERT INTO HGT_Registros
                (id_paciente, valor_mg_dl, medido_em, contexto, observacoes, criado_em)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (int(id_paciente), valor, dt.strftime("%Y-%m-%d %H:%M:00"),
                  contexto, observacoes.strip(), carimbo))
            return cur.lastrowid
        cur = conn.execute("""
            UPDATE HGT_Registros SET valor_mg_dl=?, medido_em=?, contexto=?,
                observacoes=?, atualizado_em=?
            WHERE id_hgt=? AND id_paciente=? AND ativo=1
        """, (valor, dt.strftime("%Y-%m-%d %H:%M:00"), contexto,
              observacoes.strip(), carimbo, int(id_hgt), int(id_paciente)))
        if cur.rowcount != 1:
            raise LookupError("Medição não encontrada ou já inativada.")
        return int(id_hgt)


def listar_hgt(caminho, id_paciente, inicio=None, fim=None):
    sql = """SELECT id_hgt, valor_mg_dl, medido_em, contexto, observacoes
             FROM HGT_Registros WHERE id_paciente=? AND ativo=1"""
    args = [int(id_paciente)]
    if inicio:
        sql += " AND medido_em >= ?"
        args.append(inicio)
    if fim:
        sql += " AND medido_em <= ?"
        args.append(fim)
    sql += " ORDER BY medido_em, id_hgt"
    with closing(sqlite3.connect(caminho)) as conn, conn:
        criar_tabela(conn)
        return conn.execute(sql, args).fetchall()


def inativar_hgt(caminho, id_paciente, id_hgt, agora=None):
    with closing(sqlite3.connect(caminho)) as conn, conn:
        criar_tabela(conn)
        cur = conn.execute("""
            UPDATE HGT_Registros SET ativo=0, atualizado_em=?
            WHERE id_hgt=? AND id_paciente=? AND ativo=1
        """, ((agora or datetime.now()).isoformat(timespec="seconds"),
              int(id_hgt), int(id_paciente)))
        return cur.rowcount == 1


def intervalo_relativo_hora(medido_em, oferta_em):
    """Retorna minutos entre HGT e oferta real; negativo significa antes da oferta."""
    a = datetime.fromisoformat(medido_em)
    b = datetime.fromisoformat(oferta_em)
    return int((a - b).total_seconds() // 60)


def listar_ofertas_nutricionais(caminho, id_paciente, inicio=None, fim=None):
    """Lê ofertas reais do mapa; só cria evento temporal quando HH:MM foi registrado."""
    sql = """SELECT m.data,s.nome,s.preparacoes_json,s.carb_100,s.fibra_g_100,
                    s.tipo_fibra,s.unidade
             FROM Mapa_Registros m
             JOIN Mapa_Registro_Suplementos s ON s.id_registro=m.id_registro
             WHERE m.id_paciente=?"""
    args = [int(id_paciente)]
    if inicio:
        sql += " AND m.data>=?"; args.append(inicio[:10])
    if fim:
        sql += " AND m.data<=?"; args.append(fim[:10])
    sql += " ORDER BY m.data,s.nome"
    eventos = []
    try:
        with closing(sqlite3.connect(caminho)) as conn, conn:
            rows = conn.execute(sql,args).fetchall()
    except sqlite3.Error:
        # O banco pode ainda não possuir o mapa de suplementos; isso não deve
        # impedir a leitura das administrações enterais reais.
        rows = []
    for data, nome, preparacoes_json, carb_100, fibra_100, tipo_fibra, unidade in rows:
        try:
            preparacoes = json.loads(preparacoes_json or "[]")
        except (TypeError, ValueError):
            continue
        for prep in preparacoes:
            horario = str(prep.get("horario") or "").strip()
            if not horario:
                continue
            try:
                instante = datetime.strptime(f"{data} {horario}","%Y-%m-%d %H:%M")
                dose = float(prep.get("dose"))
            except (TypeError, ValueError):
                continue
            agua = prep.get("agua_adicionada_ml")
            agua_separada = prep.get("agua_separada_ml")
            try:
                agua = float(agua) if agua not in (None,"") else None
            except (TypeError,ValueError):
                agua = None
            try:
                agua_separada = float(agua_separada) if agua_separada not in (None,"") else None
            except (TypeError,ValueError):
                agua_separada = None
            try:
                carboidratos = dose * float(carb_100) / 100 if carb_100 is not None else None
            except (TypeError,ValueError):
                carboidratos = None
            try:
                fibras = dose * float(fibra_100) / 100 if fibra_100 is not None else None
            except (TypeError,ValueError):
                fibras = None
            eventos.append({
                "instante": instante, "suplemento": nome, "refeicao": prep.get("refeicao") or "",
                "dose": dose, "unidade": unidade or "", "agua_misturada_ml": agua,
                "agua_separada_ml": agua_separada, "carboidratos_g": carboidratos,
                "fibras_g": fibras, "tipo_fibra": tipo_fibra or "não informado", "tipo_evento": "suplemento"
            })
    try:
        administracoes = me.listar_administracoes(caminho, id_paciente, inicio, fim)
    except (sqlite3.Error, ValueError):
        administracoes = []
    for adm in administracoes:
        try:
            instante = datetime.fromisoformat(adm["inicio_em"])
        except (TypeError, ValueError):
            continue
        eventos.append({
            "instante": instante, "suplemento": "Dieta enteral",
            "refeicao": "administração",
            "dose": adm.get("volume_administrado_ml"), "unidade": "mL",
            "agua_misturada_ml": None, "agua_separada_ml": None,
            "carboidratos_g": None, "fibras_g": None,
            "tipo_fibra": "não informado", "tipo_evento": "enteral",
            "fim_em": adm.get("fim_em"), "taxa_ml_h": adm.get("taxa_ml_h"),
            "pausado_min": adm.get("pausado_min"),
            "via_administracao": adm.get("via_administracao"),
        })
    return sorted(eventos,key=lambda x:x["instante"])


def relacionar_hgt_a_ofertas(medido_em, ofertas, janela_antes_min=30, janela_depois_min=120):
    """Relaciona HGT a ofertas reais próximas no tempo, sem inferir causalidade."""
    medido = datetime.fromisoformat(str(medido_em))
    antes = float(janela_antes_min)
    depois = float(janela_depois_min)
    if antes < 0 or depois < 0:
        raise ValueError("As janelas temporais não podem ser negativas.")
    relacionados = []
    for oferta in ofertas or []:
        inicio = oferta.get("instante")
        if not isinstance(inicio, datetime):
            try:
                inicio = datetime.fromisoformat(str(inicio))
            except (TypeError, ValueError):
                continue
        if oferta.get("tipo_evento") == "enteral":
            fim = oferta.get("fim_em")
            try:
                fim = datetime.fromisoformat(str(fim)) if fim else None
            except (TypeError, ValueError):
                continue
            adm = {"inicio_em": inicio.isoformat(sep=" "),
                   "fim_em": fim.isoformat(sep=" ") if fim else None}
            rel = me.classificar_hgt_em_relacao_a_administracao(
                medido.isoformat(sep=" "), adm, antes, depois)
            classificacao = rel["classificacao"]
            if classificacao == "durante":
                distancia = rel["minutos_desde_inicio"]
                descricao = f"durante dieta enteral ({distancia} min após início)"
            elif classificacao == "antes":
                distancia = abs(rel["minutos_desde_inicio"])
                descricao = f"{distancia} min antes da dieta enteral"
            elif classificacao == "apos_fim":
                distancia = rel["minutos_desde_fim"]
                descricao = f"{distancia} min após fim da dieta enteral"
            elif classificacao == "apos_inicio":
                distancia = rel["minutos_desde_inicio"]
                descricao = f"{distancia} min após início da dieta enteral"
            else:
                continue
        else:
            delta = int((medido - inicio).total_seconds() / 60)
            if not -antes <= delta <= depois:
                continue
            distancia = abs(delta)
            if delta == 0:
                descricao = "mesmo horário da oferta"
            elif delta < 0:
                descricao = f"{abs(delta)} min antes da oferta"
            else:
                descricao = f"{delta} min após a oferta"
            classificacao = "proximo"
        relacionados.append({
            "oferta": oferta,
            "classificacao": classificacao,
            "distancia_min": distancia,
            "descricao": descricao,
        })
    relacionados.sort(key=lambda x: (x["distancia_min"], x["oferta"]["instante"]))
    return relacionados


def relacionar_hgts_a_ofertas(registros_hgt, ofertas, janela_antes_min=30, janela_depois_min=120):
    return {
        int(registro[0]): relacionar_hgt_a_ofertas(
            registro[2], ofertas, janela_antes_min, janela_depois_min
        )
        for registro in registros_hgt
    }


class PainelMonitoramentoGlicemico(ctk.CTkFrame):
    """Painel do perfil do paciente; eventos nutricionais reais podem ser acoplados por integração."""

    def __init__(self, master, caminho_banco, id_paciente, **kwargs):
        super().__init__(master, **kwargs)
        self.caminho_banco = caminho_banco
        self.id_paciente = int(id_paciente)
        self.selecionado = None
        self._construir()
        self.atualizar()

    def _construir(self):
        topo = ctk.CTkFrame(self, fg_color="transparent")
        topo.pack(fill="x", padx=12, pady=10)
        ctk.CTkLabel(topo, text="Monitoramento glicêmico",
                     font=ctk.CTkFont(size=20, weight="bold")).pack(side="left")
        ctk.CTkButton(topo, text="Registrar HGT", command=self._novo,
                      fg_color=tema.VERDE, hover_color=tema.VERDE_HOVER).pack(side="right")

        self.canvas = tk.Canvas(self, height=250, background="#FFFFFF",
                                highlightthickness=1, highlightbackground="#D9E2DC")
        self.canvas.pack(fill="x", padx=14, pady=(4, 10))
        self._cena_grafico = CanvasItensPersistentes(self.canvas)
        ctk.CTkLabel(self, text=(
            "O gráfico apresenta medições reais de HGT e marcações das ofertas com horário efetivamente "
            "registrado no mapa. Oferta sem horário permanece fora do eixo temporal."
        ), text_color=tema.SUAVE, wraplength=900, justify="left").pack(anchor="w", padx=16)

        self.tabela = ttk.Treeview(self, columns=("data", "valor", "contexto", "relacao", "obs"),
                                   show="headings", height=8)
        for col, titulo, largura in (
            ("data", "Data e hora", 150), ("valor", "HGT (mg/dL)", 110),
            ("contexto", "Contexto", 130), ("relacao", "Relação temporal", 260), ("obs", "Observações", 300)):
            self.tabela.heading(col, text=titulo)
            self.tabela.column(col, width=largura, anchor="w")
        self.tabela.pack(fill="both", expand=True, padx=14, pady=8)
        ctk.CTkLabel(self,text="Ofertas nutricionais registradas no mapa",
                     font=ctk.CTkFont(size=14,weight="bold")).pack(anchor="w",padx=16,pady=(8,2))
        self.ofertas_tabela=ttk.Treeview(self,columns=("hora","produto","dose","agua","agua_sep","carb","fibra"),
                                          show="headings",height=5)
        for col,titulo,largura in (("hora","Horário",115),("produto","Suplemento / refeição",230),
            ("dose","Dose",90),("agua","Água misturada (mL)",115),("agua_sep","Água separada (mL)",115),("carb","Carboidratos (g)",120),("fibra","Fibras (g)",110)):
            self.ofertas_tabela.heading(col,text=titulo);self.ofertas_tabela.column(col,width=largura,anchor="w")
        self.ofertas_tabela.pack(fill="x",padx=14,pady=(0,8))
        botoes = ctk.CTkFrame(self, fg_color="transparent")
        botoes.pack(fill="x", padx=14, pady=(0, 12))
        ctk.CTkButton(botoes, text="Editar selecionado", command=self._editar,
                      fg_color=tema.VERDE).pack(side="left", padx=(0, 8))
        ctk.CTkButton(botoes, text="Inativar registro", command=self._inativar,
                      fg_color=tema.ERRO, hover_color=tema.ERRO_HOVER).pack(side="left")

    def atualizar(self):
        self.registros = listar_hgt(self.caminho_banco, self.id_paciente)
        self.ofertas = listar_ofertas_nutricionais(self.caminho_banco,self.id_paciente)
        for item in self.tabela.get_children():
            self.tabela.delete(item)
        self.relacoes_hgt = relacionar_hgts_a_ofertas(self.registros, self.ofertas)
        for r in self.registros:
            dt = datetime.fromisoformat(r[2]).strftime("%d/%m/%Y %H:%M")
            rels = self.relacoes_hgt.get(int(r[0]), [])
            if rels:
                relacao = " | ".join(
                    f'{rel["oferta"]["suplemento"]}: {rel["descricao"]}' for rel in rels[:3]
                )
                if len(rels) > 3:
                    relacao += f" (+{len(rels)-3})"
            else:
                relacao = "Sem oferta próxima com horário"
            self.tabela.insert("", "end", iid=str(r[0]),
                               values=(dt, f"{r[1]:g}", r[3], relacao, r[4] or "—"))
        for item in self.ofertas_tabela.get_children():
            self.ofertas_tabela.delete(item)
        for i,evento in enumerate(self.ofertas):
            dose="—" if evento.get("dose") is None else f'{evento["dose"]:g} {evento["unidade"]}'
            agua="—" if evento["agua_misturada_ml"] is None else f'{evento["agua_misturada_ml"]:g}'
            agua_sep="—" if evento["agua_separada_ml"] is None else f'{evento["agua_separada_ml"]:g}'
            carb="—" if evento["carboidratos_g"] is None else f'{evento["carboidratos_g"]:.1f}'
            fibra="—" if evento["fibras_g"] is None else f'{evento["fibras_g"]:.1f} ({evento["tipo_fibra"]})'
            self.ofertas_tabela.insert("","end",iid=f"oferta-{i}",values=(
                evento["instante"].strftime("%d/%m %H:%M"),
                f'{evento["suplemento"]} / {evento["refeicao"]}',dose,agua,agua_sep,carb,fibra))
        self._desenhar_grafico()

    def _desenhar_grafico(self):
        c = self.canvas
        cena = self._cena_grafico
        cena.iniciar()
        w = max(c.winfo_width(), 500)
        h = 250
        esquerda, direita, topo, base = 55, w - 20, 22, h - 35
        datas_hgt = [datetime.fromisoformat(r[2]) for r in self.registros]
        datas_oferta = [e["instante"] for e in self.ofertas]
        todas = datas_hgt + datas_oferta
        if not todas:
            cena.desenhar(
                "vazio", "texto", (w / 2, h / 2),
                text="Sem medições ou ofertas com horário registrado.",
                fill="#52645A", font=("Arial", 12),
            )
            cena.finalizar()
            return

        t0, t1 = min(todas), max(todas)
        duracao = max((t1 - t0).total_seconds(), 3600)
        valores = [float(r[1]) for r in self.registros]
        minimo = min(0, min(valores) - 20) if valores else 0
        maximo = max(200, max(valores) + 20) if valores else 200

        for tick in range(int((minimo + 19) // 20 * 20), int(maximo) + 1, 20):
            y = base - (tick - minimo) / (maximo - minimo) * (base - topo)
            cena.desenhar(
                ("grade", tick), "linha", (esquerda, y, direita, y),
                fill="#E5EAE7",
            )
            cena.desenhar(
                ("rotulo_grade", tick), "texto", (esquerda - 8, y),
                text=str(tick), anchor="e", fill="#52645A",
            )

        cena.desenhar(
            "unidade", "texto", (12, 12), text="mg/dL",
            anchor="nw", fill="#52645A",
        )
        cena.desenhar(
            "legenda", "texto", (direita - 175, 12),
            text="HGT ●   Oferta ┆", anchor="ne", fill="#52645A",
        )

        pontos = []
        for dt, valor in zip(datas_hgt, valores):
            x = esquerda + (dt - t0).total_seconds() / duracao * (direita - esquerda)
            y = base - (valor - minimo) / (maximo - minimo) * (base - topo)
            pontos.extend((x, y))
        if len(pontos) >= 4:
            cena.desenhar(
                "linha_hgt", "linha", pontos,
                fill="#267B55", width=2, smooth=False,
            )

        for idx, (x, y) in enumerate(zip(pontos[::2], pontos[1::2])):
            cena.desenhar(
                ("ponto_hgt", idx), "oval", (x - 4, y - 4, x + 4, y + 4),
                fill="#D97706", outline="#FFFFFF", width=1,
            )
            cena.desenhar(
                ("valor_hgt", idx), "texto", (x, y - 13),
                text="{:g}".format(valores[idx]),
                fill="#26352C", font=("Arial", 9),
            )

        for idx, evento in enumerate(self.ofertas):
            dt = evento["instante"]
            x = esquerda + (dt - t0).total_seconds() / duracao * (direita - esquerda)
            cena.desenhar(
                ("linha_oferta", idx), "linha", (x, topo + 8, x, base),
                fill="#B45309", dash=(3, 3), width=2,
            )
            cena.desenhar(
                ("seta_oferta", idx), "poligono",
                (x - 4, topo + 4, x + 4, topo + 4, x, topo + 12),
                fill="#B45309", outline="",
            )

        for idx, dt in enumerate((t0, t1)):
            x = esquerda + (dt - t0).total_seconds() / duracao * (direita - esquerda)
            cena.desenhar(
                ("data_extremo", idx), "texto", (x, base + 15),
                text=dt.strftime("%d/%m %H:%M"),
                fill="#52645A", font=("Arial", 8),
            )
        cena.finalizar()

    def _dialogo(self, registro=None):
        win = ctk.CTkToplevel(self)
        win.title("Editar HGT" if registro else "Registrar HGT")
        win.geometry("420x430")
        win.transient(self.winfo_toplevel())
        win.grab_set()
        valor = ctk.StringVar(value=str(registro[1]) if registro else "")
        data = ctk.StringVar(value=datetime.fromisoformat(registro[2]).strftime("%d/%m/%Y") if registro else datetime.now().strftime("%d/%m/%Y"))
        hora = ctk.StringVar(value=datetime.fromisoformat(registro[2]).strftime("%H:%M") if registro else datetime.now().strftime("%H:%M"))
        contexto = ctk.StringVar(value=registro[3] if registro else "Aleatória")
        obs = ctk.StringVar(value=registro[4] or "" if registro else "")
        def campo(rotulo, var):
            ctk.CTkLabel(win, text=rotulo).pack(anchor="w", padx=22, pady=(9, 2))
            classe = tema.CampoData if rotulo == "Data (DD/MM/AAAA)" else ctk.CTkEntry
            classe(win, textvariable=var, width=370).pack(padx=22)
        ctk.CTkLabel(win, text="Valor de HGT (mg/dL)").pack(anchor="w", padx=22, pady=(18,2))
        ctk.CTkEntry(win, textvariable=valor, width=370).pack(padx=22)
        campo("Data (DD/MM/AAAA)", data)
        campo("Horário (HH:MM)", hora)
        ctk.CTkLabel(win, text="Contexto").pack(anchor="w", padx=22, pady=(9,2))
        ctk.CTkOptionMenu(win, variable=contexto, values=list(CONTEXTOS), width=370).pack(padx=22)
        campo("Observações", obs)
        def salvar():
            try:
                mid = f"{data.get().strip()} {hora.get().strip()}"
                salvar_hgt(self.caminho_banco, self.id_paciente, valor.get().replace(",", "."),
                           mid, contexto.get(), obs.get(), registro[0] if registro else None)
            except Exception as exc:
                messagebox.showerror("HGT inválido", str(exc), parent=win)
                return
            win.destroy()
            self.atualizar()
        ctk.CTkButton(win, text="Salvar medição", command=salvar,
                      fg_color=tema.VERDE).pack(pady=18)

    def _novo(self):
        self._dialogo()

    def _editar(self):
        sel = self.tabela.selection()
        if not sel:
            messagebox.showinfo("Editar HGT", "Selecione uma medição.")
            return
        rid = int(sel[0])
        self._dialogo(next(r for r in self.registros if r[0] == rid))

    def _inativar(self):
        sel = self.tabela.selection()
        if not sel:
            messagebox.showinfo("Inativar HGT", "Selecione uma medição.")
            return
        rid = int(sel[0])
        if messagebox.askyesno("Inativar HGT", "O registro será ocultado da lista, mas preservado no banco. Continuar?"):
            inativar_hgt(self.caminho_banco, self.id_paciente, rid)
            self.atualizar()


class PainelMonitoramentoClinico(ctk.CTkFrame):
    """Registro conjunto de HGT e pressão na própria etapa da consulta, sem janelas auxiliares."""

    def __init__(self, master, caminho_banco, id_paciente, **kwargs):
        kwargs.setdefault("fg_color", tema.FUNDO)
        super().__init__(master, **kwargs)
        import monitoramento_pressao as mp

        self.caminho_banco = caminho_banco
        self.id_paciente = int(id_paciente)
        self._pressao = mp
        agora = datetime.now()
        self.id_hgt_edicao = None
        self.id_pa_edicao = None

        self._construir_hgt(agora)
        self._construir_pressao(agora)
        self.lbl_status = ctk.CTkLabel(
            self, text="", text_color=tema.SUAVE,
            font=ctk.CTkFont(size=12), anchor="w"
        )
        self.lbl_status.pack(fill="x", padx=12, pady=(0, 10))
        self.atualizar()

    def _campo(self, master, rotulo, largura=120, valor=""):
        bloco = ctk.CTkFrame(master, fg_color="transparent")
        ctk.CTkLabel(
            bloco, text=rotulo, text_color=tema.VERDE_ESC,
            font=tema.fonte(10, "bold"), anchor="w"
        ).pack(anchor="w", pady=(0, 3))
        classe = tema.CampoData if rotulo == "Data (DD/MM/AAAA)" else ctk.CTkEntry
        entrada = classe(
            bloco, width=largura, fg_color=tema.BRANCO,
            border_color=tema.BORDA, text_color=tema.TEXTO
        )
        entrada.pack(fill="x")
        if valor:
            entrada.insert(0, valor)
        return bloco, entrada

    def _construir_hgt(self, agora):
        sec = ctk.CTkFrame(
            self, fg_color=tema.BRANCO, corner_radius=10,
            border_width=1, border_color=tema.BORDA
        )
        sec.pack(fill="x", padx=8, pady=6)
        topo = ctk.CTkFrame(sec, fg_color="transparent")
        topo.pack(fill="x", padx=10, pady=(8, 2))
        ctk.CTkLabel(
            topo, text="Monitoramento glicêmico — HGT",
            text_color=tema.VERDE_ESC, font=tema.fonte(14, "bold")
        ).pack(side="left")

        formulario = ctk.CTkFrame(sec, fg_color="transparent")
        formulario.pack(fill="x", padx=8, pady=5)
        self.hgt_data = tk.StringVar(value=agora.strftime("%d/%m/%Y"))
        self.hgt_hora = tk.StringVar(value=agora.strftime("%H:%M"))
        self.hgt_contexto = tk.StringVar(value="Aleatória")
        bloco, self.hgt_valor = self._campo(formulario, "HGT (mg/dL)", 115)
        bloco.grid(row=0, column=0, padx=4, pady=3, sticky="ew")
        bloco = ctk.CTkFrame(formulario, fg_color="transparent")
        self.hgt_data_entry = tema.CampoData(bloco, width=145, textvariable=self.hgt_data)
        self.hgt_data_entry.pack()
        bloco.grid(row=0, column=1, padx=4, pady=3, sticky="ew")
        bloco, self.hgt_hora_entry = self._campo(formulario, "Horário (HH:MM)", 105, self.hgt_hora.get())
        bloco.grid(row=0, column=2, padx=4, pady=3, sticky="ew")
        self.hgt_data_entry.bind("<KeyRelease>", lambda _e: self.hgt_data.set(self.hgt_data_entry.get()), add="+")
        self.hgt_hora_entry.bind("<KeyRelease>", lambda _e: self.hgt_hora.set(self.hgt_hora_entry.get()))
        bloco = ctk.CTkFrame(formulario, fg_color="transparent")
        ctk.CTkLabel(bloco, text="Contexto", text_color=tema.VERDE_ESC,
                     font=tema.fonte(10, "bold")).pack(anchor="w", pady=(0, 3))
        ctk.CTkComboBox(
            bloco, variable=self.hgt_contexto, values=list(CONTEXTOS),
            width=145, fg_color=tema.BRANCO, border_color=tema.BORDA
        ).pack(fill="x")
        bloco.grid(row=0, column=3, padx=4, pady=3, sticky="ew")
        bloco, self.hgt_obs = self._campo(formulario, "Observações", 230)
        bloco.grid(row=0, column=4, padx=4, pady=3, sticky="ew")
        for coluna in range(5):
            formulario.grid_columnconfigure(coluna, weight=1)

        botoes = ctk.CTkFrame(sec, fg_color="transparent")
        botoes.pack(fill="x", padx=10, pady=(0, 5))
        ctk.CTkButton(
            botoes, text="Registrar HGT", command=self._salvar_hgt,
            fg_color=tema.VERDE, hover_color=tema.VERDE_HOVER, width=130
        ).pack(side="left", padx=(0, 5))
        ctk.CTkButton(
            botoes, text="Novo / limpar", command=self._limpar_hgt,
            fg_color=tema.SUAVE, hover_color=tema.SUAVE, width=110
        ).pack(side="left", padx=5)
        ctk.CTkButton(
            botoes, text="Inativar selecionado", command=self._inativar_hgt,
            fg_color=tema.ERRO, hover_color=tema.ERRO_HOVER, width=150
        ).pack(side="left", padx=5)

        self.tabela_hgt = ttk.Treeview(
            sec, columns=("data", "valor", "contexto", "obs"),
            show="headings", height=4
        )
        for coluna, rotulo, largura in (
            ("data", "Data e hora", 155), ("valor", "HGT (mg/dL)", 120),
            ("contexto", "Contexto", 145), ("obs", "Observações", 420)
        ):
            self.tabela_hgt.heading(coluna, text=rotulo)
            self.tabela_hgt.column(coluna, width=largura, anchor="w")
        self.tabela_hgt.pack(fill="x", padx=10, pady=(0, 5))
        self.tabela_hgt.bind("<<TreeviewSelect>>", self._selecionar_hgt)
        self.canvas_hgt = tk.Canvas(
            sec, height=165, background="#FFFFFF",
            highlightthickness=1, highlightbackground="#D9E2DC"
        )
        self.canvas_hgt.pack(fill="x", padx=10, pady=(0, 10))
        self._cena_hgt = CanvasItensPersistentes(self.canvas_hgt)
        self.canvas_hgt.bind("<Configure>", lambda _e: self._desenhar_hgt())

    def _construir_pressao(self, agora):
        sec = ctk.CTkFrame(
            self, fg_color=tema.BRANCO, corner_radius=10,
            border_width=1, border_color=tema.BORDA
        )
        sec.pack(fill="x", padx=8, pady=6)
        topo = ctk.CTkFrame(sec, fg_color="transparent")
        topo.pack(fill="x", padx=10, pady=(8, 2))
        ctk.CTkLabel(
            topo, text="Monitoramento da pressão arterial",
            text_color=tema.VERDE_ESC, font=tema.fonte(14, "bold")
        ).pack(side="left")

        formulario = ctk.CTkFrame(sec, fg_color="transparent")
        formulario.pack(fill="x", padx=8, pady=5)
        specs = (
            ("pa_sistolica", "Sistólica (mmHg)", 110),
            ("pa_diastolica", "Diastólica (mmHg)", 110),
            ("pa_data", "Data (DD/MM/AAAA)", 145),
            ("pa_hora", "Horário (HH:MM)", 105),
            ("pa_posicao", "Posição", 110),
            ("pa_braco", "Braço", 100),
            ("pa_contexto", "Contexto", 155),
            ("pa_obs", "Observações", 190),
        )
        self.pa_vars = {
            "data": tk.StringVar(value=agora.strftime("%d/%m/%Y")),
            "hora": tk.StringVar(value=agora.strftime("%H:%M")),
        }
        self.pa_entries = {}
        for idx, (chave, rotulo, largura) in enumerate(specs):
            bloco, entrada = self._campo(
                formulario, rotulo, largura,
                self.pa_vars["data"].get() if chave == "pa_data"
                else self.pa_vars["hora"].get() if chave == "pa_hora" else ""
            )
            bloco.grid(row=0, column=idx, padx=3, pady=3, sticky="ew")
            self.pa_entries[chave] = entrada
            if chave == "pa_data":
                entrada.bind("<KeyRelease>", lambda _e: self.pa_vars["data"].set(entrada.get()), add="+")
            elif chave == "pa_hora":
                entrada.bind("<KeyRelease>", lambda _e: self.pa_vars["hora"].set(entrada.get()))
        for coluna in range(len(specs)):
            formulario.grid_columnconfigure(coluna, weight=1)

        botoes = ctk.CTkFrame(sec, fg_color="transparent")
        botoes.pack(fill="x", padx=10, pady=(0, 5))
        ctk.CTkButton(
            botoes, text="Registrar pressão", command=self._salvar_pressao,
            fg_color=tema.VERDE, hover_color=tema.VERDE_HOVER, width=145
        ).pack(side="left", padx=(0, 5))
        ctk.CTkButton(
            botoes, text="Novo / limpar", command=self._limpar_pressao,
            fg_color=tema.SUAVE, hover_color=tema.SUAVE, width=110
        ).pack(side="left", padx=5)
        ctk.CTkButton(
            botoes, text="Inativar selecionada", command=self._inativar_pressao,
            fg_color=tema.ERRO, hover_color=tema.ERRO_HOVER, width=150
        ).pack(side="left", padx=5)

        self.tabela_pa = ttk.Treeview(
            sec, columns=("data", "pa", "posicao", "braco", "contexto", "obs"),
            show="headings", height=4
        )
        for coluna, rotulo, largura in (
            ("data", "Data e hora", 155), ("pa", "PA (mmHg)", 110),
            ("posicao", "Posição", 95), ("braco", "Braço", 85),
            ("contexto", "Contexto", 140), ("obs", "Observações", 300)
        ):
            self.tabela_pa.heading(coluna, text=rotulo)
            self.tabela_pa.column(coluna, width=largura, anchor="w")
        self.tabela_pa.pack(fill="x", padx=10, pady=(0, 5))
        self.tabela_pa.bind("<<TreeviewSelect>>", self._selecionar_pressao)
        self.canvas_pa = tk.Canvas(
            sec, height=165, background="#FFFFFF",
            highlightthickness=1, highlightbackground="#D9E2DC"
        )
        self.canvas_pa.pack(fill="x", padx=10, pady=(0, 10))
        self._cena_pa = CanvasItensPersistentes(self.canvas_pa)
        self.canvas_pa.bind("<Configure>", lambda _e: self._desenhar_pressao())

    def _set_entry(self, entry, value):
        entry.delete(0, "end")
        if value not in (None, ""):
            entry.insert(0, str(value))

    def _limpar_hgt(self):
        self.id_hgt_edicao = None
        self._set_entry(self.hgt_valor, "")
        self._set_entry(self.hgt_data_entry, datetime.now().strftime("%d/%m/%Y"))
        self._set_entry(self.hgt_hora_entry, datetime.now().strftime("%H:%M"))
        self.hgt_contexto.set("Aleatória")
        self._set_entry(self.hgt_obs, "")

    def _selecionar_hgt(self, _evento=None):
        selecao = self.tabela_hgt.selection()
        if not selecao:
            return
        registro = next((x for x in self.registros_hgt if str(x[0]) == selecao[0]), None)
        if registro is None:
            return
        self.id_hgt_edicao = int(registro[0])
        self._set_entry(self.hgt_valor, registro[1])
        dt = datetime.fromisoformat(registro[2])
        self._set_entry(self.hgt_data_entry, dt.strftime("%d/%m/%Y"))
        self._set_entry(self.hgt_hora_entry, dt.strftime("%H:%M"))
        self.hgt_contexto.set(registro[3] or "Aleatória")
        self._set_entry(self.hgt_obs, registro[4] or "")

    def _salvar_hgt(self):
        try:
            data_hora = f"{self.hgt_data_entry.get().strip()} {self.hgt_hora_entry.get().strip()}"
            mg_salvar_hgt = salvar_hgt
            mg_salvar_hgt(
                self.caminho_banco, self.id_paciente,
                self.hgt_valor.get().replace(",", "."), data_hora,
                self.hgt_contexto.get(), self.hgt_obs.get(),
                self.id_hgt_edicao
            )
            self.atualizar()
            self._limpar_hgt()
            self.lbl_status.configure(text="Registro de HGT salvo.", text_color=tema.VERDE)
        except Exception as exc:
            self.lbl_status.configure(text=f"Não foi possível salvar o HGT: {exc}", text_color=tema.ERRO)

    def _inativar_hgt(self):
        selecao = self.tabela_hgt.selection()
        if not selecao:
            self.lbl_status.configure(text="Selecione um registro de HGT para inativar.", text_color=tema.LARANJA)
            return
        if not messagebox.askyesno(
            "Inativar HGT",
            "O registro será ocultado da lista, mas preservado no histórico do banco. Continuar?",
            parent=self.winfo_toplevel()
        ):
            return
        inativar_hgt(self.caminho_banco, self.id_paciente, int(selecao[0]))
        self.atualizar()
        self._limpar_hgt()

    def _limpar_pressao(self):
        agora = datetime.now()
        self.id_pa_edicao = None
        for chave in ("pa_sistolica", "pa_diastolica", "pa_posicao", "pa_braco", "pa_contexto", "pa_obs"):
            self._set_entry(self.pa_entries[chave], "")
        self._set_entry(self.pa_entries["pa_data"], agora.strftime("%d/%m/%Y"))
        self._set_entry(self.pa_entries["pa_hora"], agora.strftime("%H:%M"))

    def _selecionar_pressao(self, _evento=None):
        selecao = self.tabela_pa.selection()
        if not selecao:
            return
        registro = next((x for x in self.registros_pa if str(x[0]) == selecao[0]), None)
        if registro is None:
            return
        self.id_pa_edicao = int(registro[0])
        dt = datetime.fromisoformat(registro[3])
        valores = {
            "pa_sistolica": registro[1], "pa_diastolica": registro[2],
            "pa_data": dt.strftime("%d/%m/%Y"), "pa_hora": dt.strftime("%H:%M"),
            "pa_posicao": registro[4] or "", "pa_braco": registro[5] or "",
            "pa_contexto": registro[6] or "", "pa_obs": registro[7] or "",
        }
        for chave, valor in valores.items():
            self._set_entry(self.pa_entries[chave], valor)

    def _salvar_pressao(self):
        try:
            data_hora = (
                f"{self.pa_entries['pa_data'].get().strip()} "
                f"{self.pa_entries['pa_hora'].get().strip()}"
            )
            self._pressao.salvar_pressao(
                self.caminho_banco, self.id_paciente,
                self.pa_entries["pa_sistolica"].get(),
                self.pa_entries["pa_diastolica"].get(), data_hora,
                self.pa_entries["pa_posicao"].get().strip() or None,
                self.pa_entries["pa_braco"].get().strip() or None,
                self.pa_entries["pa_contexto"].get().strip() or None,
                self.pa_entries["pa_obs"].get().strip(),
                id_pa=self.id_pa_edicao
            )
            self.atualizar()
            self._limpar_pressao()
            self.lbl_status.configure(text="Aferição de pressão salva.", text_color=tema.VERDE)
        except Exception as exc:
            self.lbl_status.configure(text=f"Não foi possível salvar a pressão: {exc}", text_color=tema.ERRO)

    def _inativar_pressao(self):
        selecao = self.tabela_pa.selection()
        if not selecao:
            self.lbl_status.configure(text="Selecione uma aferição de pressão para inativar.", text_color=tema.LARANJA)
            return
        if not messagebox.askyesno(
            "Inativar pressão arterial",
            "A aferição será ocultada da lista, mas preservada no histórico do banco. Continuar?",
            parent=self.winfo_toplevel()
        ):
            return
        self._pressao.inativar_pressao(self.caminho_banco, self.id_paciente, int(selecao[0]))
        self.atualizar()
        self._limpar_pressao()

    def atualizar(self):
        self.registros_hgt = listar_hgt(self.caminho_banco, self.id_paciente)
        self.registros_pa = self._pressao.listar_pressao(self.caminho_banco, self.id_paciente)
        for tabela in (self.tabela_hgt, self.tabela_pa):
            for item in tabela.get_children():
                tabela.delete(item)
        for registro in self.registros_hgt:
            data = datetime.fromisoformat(registro[2]).strftime("%d/%m/%Y %H:%M")
            self.tabela_hgt.insert(
                "", "end", iid=str(registro[0]),
                values=(data, f"{float(registro[1]):g}", registro[3], registro[4] or "—")
            )
        for registro in self.registros_pa:
            data = datetime.fromisoformat(registro[3]).strftime("%d/%m/%Y %H:%M")
            self.tabela_pa.insert(
                "", "end", iid=str(registro[0]),
                values=(data, f"{registro[1]}/{registro[2]}",
                        registro[4] or "—", registro[5] or "—",
                        registro[6] or "—", registro[7] or "—")
            )
        self._desenhar_hgt()
        self._desenhar_pressao()

    def _desenhar_hgt(self):
        cena = self._cena_hgt
        cena.iniciar()
        largura = max(self.canvas_hgt.winfo_width(), 520)
        altura = 165
        esquerda, direita, topo, base = 48, largura - 18, 20, altura - 30
        registros = getattr(self, "registros_hgt", [])
        if not registros:
            cena.desenhar(
                "vazio", "texto", (largura / 2, altura / 2),
                text="Nenhuma medição de HGT registrada.",
                fill="#52645A",
            )
            cena.finalizar()
            return
        datas = [datetime.fromisoformat(registro[2]) for registro in registros]
        valores = [float(registro[1]) for registro in registros]
        minimo = max(0.0, min(valores) - 20)
        maximo = max(200.0, max(valores) + 20)
        if maximo <= minimo:
            maximo = minimo + 1
        passo = max(20, int(round((maximo - minimo) / 5 / 20)) * 20)
        primeiro_tick = int((minimo + passo - 1) // passo * passo)
        for tick in range(primeiro_tick, int(maximo) + 1, passo):
            y = base - (tick - minimo) / (maximo - minimo) * (base - topo)
            cena.desenhar(
                ("grade_hgt", tick), "linha", (esquerda, y, direita, y),
                fill="#E5EAE7",
            )
            cena.desenhar(
                ("rotulo_hgt", tick), "texto", (esquerda - 7, y),
                text=str(tick), anchor="e", fill="#52645A",
            )
        inicio, fim = min(datas), max(datas)
        duracao = max((fim - inicio).total_seconds(), 3600)
        pontos = []
        for data, valor in zip(datas, valores):
            x = esquerda + (data - inicio).total_seconds() / duracao * (direita - esquerda)
            y = base - (valor - minimo) / (maximo - minimo) * (base - topo)
            pontos.extend((x, y))
        if len(pontos) >= 4:
            cena.desenhar("linha_hgt", "linha", pontos, fill="#267B55", width=2)
        for indice, (x, y) in enumerate(zip(pontos[::2], pontos[1::2])):
            cena.desenhar(
                ("ponto_hgt", indice), "oval", (x - 4, y - 4, x + 4, y + 4),
                fill="#D97706", outline="#FFFFFF", width=1,
            )
            cena.desenhar(
                ("valor_hgt", indice), "texto", (x, y - 12),
                text=f"{valores[indice]:g}", fill="#26352C", font=("Arial", 9),
            )
        cena.desenhar(
            "unidade_hgt", "texto", (esquerda, 8),
            text="HGT (mg/dL)", anchor="nw", fill="#52645A",
        )
        cena.desenhar(
            "data_inicio_hgt", "texto", (esquerda, altura - 13),
            text=inicio.strftime("%d/%m/%Y %H:%M"), anchor="w", fill="#52645A",
        )
        cena.desenhar(
            "data_fim_hgt", "texto", (direita, altura - 13),
            text=fim.strftime("%d/%m/%Y %H:%M"), anchor="e", fill="#52645A",
        )
        cena.finalizar()

    def _desenhar_pressao(self):
        cena = self._cena_pa
        cena.iniciar()
        largura = max(self.canvas_pa.winfo_width(), 520)
        altura = 165
        esquerda, direita, topo, base = 48, largura - 18, 20, altura - 30
        registros = getattr(self, "registros_pa", [])
        if not registros:
            cena.desenhar(
                "vazio", "texto", (largura / 2, altura / 2),
                text="Nenhuma aferição de pressão registrada.",
                fill="#52645A",
            )
            cena.finalizar()
            return
        datas = [datetime.fromisoformat(registro[3]) for registro in registros]
        sistolicas = [float(registro[1]) for registro in registros]
        diastolicas = [float(registro[2]) for registro in registros]
        valores = sistolicas + diastolicas
        minimo = max(0.0, min(valores) - 10)
        maximo = max(180.0, max(valores) + 10)
        if maximo <= minimo:
            maximo = minimo + 1
        passo = max(20, int(round((maximo - minimo) / 5 / 20)) * 20)
        primeiro_tick = int((minimo + passo - 1) // passo * passo)
        for tick in range(primeiro_tick, int(maximo) + 1, passo):
            y = base - (tick - minimo) / (maximo - minimo) * (base - topo)
            cena.desenhar(
                ("grade_pa", tick), "linha", (esquerda, y, direita, y),
                fill="#E5EAE7",
            )
            cena.desenhar(
                ("rotulo_pa", tick), "texto", (esquerda - 7, y),
                text=str(tick), anchor="e", fill="#52645A",
            )
        inicio, fim = min(datas), max(datas)
        duracao = max((fim - inicio).total_seconds(), 3600)
        for indice, (serie, cor, rotulo) in enumerate((
            (sistolicas, "#B45309", "Sistólica"),
            (diastolicas, "#2563EB", "Diastólica"),
        )):
            pontos = []
            for data, valor in zip(datas, serie):
                x = esquerda + (data - inicio).total_seconds() / duracao * (direita - esquerda)
                y = base - (valor - minimo) / (maximo - minimo) * (base - topo)
                pontos.extend((x, y))
            if len(pontos) >= 4:
                cena.desenhar(
                    ("linha_pa", indice), "linha", pontos,
                    fill=cor, width=2,
                )
            for ponto, (x, y) in enumerate(zip(pontos[::2], pontos[1::2])):
                cena.desenhar(
                    ("ponto_pa", indice, ponto), "oval",
                    (x - 3, y - 3, x + 3, y + 3),
                    fill=cor, outline="#FFFFFF", width=1,
                )
            cena.desenhar(
                ("legenda_pa", indice), "texto",
                (direita - 170 + indice * 88, 8),
                text=rotulo, anchor="nw", fill=cor,
            )
        cena.desenhar(
            "data_inicio_pa", "texto", (esquerda, altura - 13),
            text=inicio.strftime("%d/%m/%Y %H:%M"), anchor="w", fill="#52645A",
        )
        cena.desenhar(
            "data_fim_pa", "texto", (direita, altura - 13),
            text=fim.strftime("%d/%m/%Y %H:%M"), anchor="e", fill="#52645A",
        )
        cena.finalizar()
