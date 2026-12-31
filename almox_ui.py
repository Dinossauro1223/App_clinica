# -*- coding: utf-8 -*-
"""Interface desktop do Almoxarifado: custos, itens, movimentos e programação."""
import calendar
from collections import OrderedDict
from contextlib import closing
from datetime import date, timedelta
import customtkinter as ctk
from tkinter import ttk, messagebox, filedialog
import almox_db as adb
from mobile.desktop_api_dialog import abrir_dialogo_conexao_http
import almox_export as aexp
import almox_reposicao as arep
import almox_analise as analise_almox
import graficos_layout as gl
from graficos_ui import PainelGraficos
import tema
import integracao_mobile as im
import gestao_alimentar_db as gadb
import ui_workers
from mobile.desktop_http_almox import (
    importar_classificacao_almox_http,
    sincronizar_catalogo_almox_http,
)
from mobile.desktop_http_almox_orders import (
    ErroPedidosAlmoxHTTP,
    status_pedidos_almox_http,
    sincronizar_pedidos_almox_http,
)
import nutrientes_ui
import perf_monitor

FUNDO=tema.FUNDO
VERDE=tema.VERDE
CINZA=tema.SUAVE

def _br(v):
    try:return f"R$ {float(v or 0):,.2f}".replace(",","X").replace(".",",").replace("X",".")
    except (TypeError,ValueError):return "R$ 0,00"
def _num(v):
    return str(v or "").strip().replace(".",",")
def _set(e,v):
    e.delete(0,"end");e.insert(0,"" if v is None else str(v))

class AlmoxUI:
    def __init__(self,app,db_path,base_dir=None):
        self.app,self.db,self.base_dir=app,db_path,base_dir
        adb.inicializar(self.db)
        arep.inicializar(self.db)
        self.pagina="Resumo e custos"
        self.item_atual=None
        self.itens=[]
        self._tbca_inicializado = False
        self._tbca_nome_cache = {}
        self._itens_busca_after_id = None
        self._pedidos_http_em_andamento = False
        self._geracao_pagina = 0
        self._paginas_cache = OrderedDict()
        self._limite_paginas_cache = 4
    def _garantir_tbca(self):
        """Inicializa o catálogo uma vez por instância; cliques em itens não repetem migrações."""
        if not self._tbca_inicializado:
            gadb.inicializar(self.db)
            self._tbca_inicializado = True

    @staticmethod
    def _widget_disponivel(widget):
        """Verifica com segurança se um widget Tk ainda pertence a uma janela viva."""
        if widget is None:
            return False
        try:
            return bool(widget.winfo_exists())
        except Exception:
            # Referências de widgets destruídos continuam acessíveis em Python,
            # mas qualquer chamada Tcl sobre elas pode lançar TclError.
            return False

    def _widget_ativo(self, atributo):
        return self._widget_disponivel(getattr(self, atributo, None))

    @perf_monitor.medir_funcao()
    def mostrar(self):
        self.app.limpar_area_principal()
        area=self.app.area_principal
        topo=ctk.CTkFrame(area,fg_color="transparent");topo.pack(fill="x",padx=20,pady=(16,8))
        tema.cabecalho_pagina(topo,"Almoxarifado",
            "Cadastro de insumos, composição nutricional, estoque e reposição.").pack(side="left",fill="x",expand=True)
        ctk.CTkButton(topo,text="Saldos mobile por setor",command=self._estoques_mobile,width=190,
                      fg_color=tema.AZUL,hover_color=tema.AZUL_HOVER).pack(side="right",padx=(8,0))
        nav=ctk.CTkFrame(area,fg_color="transparent");nav.pack(fill="x",padx=18,pady=(2,8))
        self._conteudo_host=ctk.CTkFrame(area,fg_color="transparent");self._conteudo_host.pack(fill="both",expand=True,padx=16,pady=(4,10))
        self.conteudo=ctk.CTkFrame(self._conteudo_host,fg_color="transparent");self.conteudo.pack(fill="both",expand=True)
        paginas=("Resumo e custos","Itens","TBCA","Movimentações","Reposição","Análise e Curva ABC")
        self.seletor=tema.segmentado(
            nav,values=list(paginas),command=self.ir,height=38,corner_radius=10,
            unselected_color=tema.BRANCO,unselected_hover_color=tema.VERDE_CLARO,
            text_color=tema.TEXTO,text_color_disabled=tema.SUAVE
        )
        self.seletor.pack(fill="x",expand=True)
        self.seletor.set(self.pagina)
        self.ir(self.pagina)
    @perf_monitor.medir_funcao()
    def ir(self, p):
        """Alterna entre páginas mantidas em cache e monta apenas a primeira abertura."""
        self._cancelar_busca_itens_pendente()
        paginas = {
            "Resumo e custos": self._resumo,
            "Itens": self._itens_ui,
            "TBCA": self._tbca_ui,
            "Reposição": self._reposicao,
            "Movimentações": self._movimentos,
            "Análise e Curva ABC": self._analise,
        }
        construtor = paginas.get(p)
        if construtor is None:
            return False

        anterior = getattr(self, "conteudo", None)
        if p == getattr(self, "pagina", None) and anterior is not None:
            if hasattr(self, "seletor"):
                self.seletor.set(p)
            return True

        if anterior is not None:
            try:
                anterior.pack_forget()
            except Exception:
                pass

        nova_geracao = self._geracao_pagina + 1
        novo = self._paginas_cache.get(p)
        criada = not self._widget_disponivel(novo)
        if criada:
            novo = ctk.CTkFrame(self._conteudo_host, fg_color="transparent")
            self._paginas_cache[p] = novo
        else:
            self._paginas_cache.move_to_end(p)

        self.conteudo = novo
        if criada:
            try:
                novo.place(relx=0, rely=0, relwidth=1, relheight=1)
                construtor()
            except Exception as exc:
                self._paginas_cache.pop(p, None)
                try:
                    novo.destroy()
                except Exception:
                    pass
                self.conteudo = anterior
                if anterior is not None:
                    anterior.pack(fill="both", expand=True)
                if hasattr(self, "seletor"):
                    self.seletor.set(self.pagina)
                messagebox.showerror(
                    "Almoxarifado",
                    "Não foi possível abrir a guia %s. A tela anterior foi preservada.\n\n%s"
                    % (p, str(exc)),
                    parent=self.app,
                )
                return False
        else:
            try:
                self._reativar_pagina_cacheada(p)
            except Exception as exc:
                self.conteudo = anterior
                if anterior is not None:
                    anterior.pack(fill="both", expand=True)
                if hasattr(self, "seletor"):
                    self.seletor.set(self.pagina)
                messagebox.showerror(
                    "Almoxarifado",
                    "Não foi possível atualizar os dados da guia %s. A tela preservada foi mantida.\n\n%s"
                    % (p, str(exc)),
                    parent=self.app,
                )
                return False

        self.pagina = p
        # Workers antigos continuam protegidos pelo número de geração e pela página ativa.
        self._geracao_pagina = nova_geracao
        if hasattr(self, "seletor"):
            self.seletor.set(p)
        novo.place_forget()
        novo.pack(fill="both", expand=True)
        if anterior is not None and all(
            anterior is not pagina_cacheada
            for pagina_cacheada in self._paginas_cache.values()
        ):
            # Na primeira abertura, descarta apenas o contêiner provisório vazio.
            try:
                anterior.destroy()
            except Exception:
                pass

        # As seis guias atuais cabem no limite; a limpeza protege futuras expansões do módulo.
        while len(self._paginas_cache) > self._limite_paginas_cache:
            chave_antiga, pagina_antiga = self._paginas_cache.popitem(last=False)
            if pagina_antiga is novo:
                self._paginas_cache[chave_antiga] = pagina_antiga
                continue
            try:
                pagina_antiga.destroy()
            except Exception:
                pass
        return True

    def pausar_pagina(self):
        """Invalida callbacks pendentes e pausa pesquisas ao ocultar o módulo."""
        self._geracao_pagina += 1
        self._cancelar_busca_itens_pendente()

    def descartar_cache(self):
        """Libera páginas, buscas e referências quando o módulo sai definitivamente da cache."""
        self.pausar_pagina()
        paginas = tuple(getattr(self, "_paginas_cache", {}).values())
        self._paginas_cache.clear()
        for pagina in paginas:
            try:
                if self._widget_disponivel(pagina):
                    pagina.destroy()
            except Exception:
                # Uma tela pode já ter sido fechada pela própria navegação.
                pass
        self.itens = []
        cache_nomes_tbca = getattr(self, "_tbca_nome_cache", None)
        if hasattr(cache_nomes_tbca, "clear"):
            cache_nomes_tbca.clear()
        if getattr(self.app, "_almox_ui", None) is self:
            self.app._almox_ui = None

    def reativar_pagina_cacheada(self):
        """Atualiza a guia ativa sem recriar seus controles ou filtros."""
        self._reativar_pagina_cacheada(self.pagina)

    def _reativar_pagina_cacheada(self, pagina):
        """Atualiza somente os dados variáveis sem recriar controles nem formulários."""
        if pagina == "Resumo e custos":
            self._atualizar_resumo()
        elif pagina == "Itens":
            self._carregar_itens()
        elif pagina == "TBCA":
            self._tbca_atualizar_status()
            self._tbca_atualizar_produtos()
        elif pagina == "Reposição":
            self._carregar_reposicoes()
        elif pagina == "Movimentações":
            self._atualizar_combos()
            self._carregar_movimentos()
        # A análise mensal permanece como um snapshot até o usuário solicitar
        # "Atualizar análise"; remontá-la automaticamente recriaria todos os gráficos.

    def _tree(self,parent,cols,widths=None,height=9):
        box=tema.cartao(parent);box.pack(fill="both",expand=True,pady=8,padx=2)
        t=ttk.Treeview(box,columns=cols,show="headings",height=height)
        for i,col in enumerate(cols):
            t.heading(col,text=col)
            t.column(col,width=(widths[i] if widths else 130),anchor="w")
        sy=ttk.Scrollbar(box,orient="vertical",command=t.yview);t.configure(yscrollcommand=sy.set)
        t.pack(side="left",fill="both",expand=True,padx=4,pady=4);sy.pack(side="right",fill="y")
        return t
    def _solicitar_login_http(self, ao_conectar=None, titulo="Conectar servidor HTTP"):
        """Abre o login administrativo no desktop e retoma a sincronização solicitada."""
        return abrir_dialogo_conexao_http(
            self.app, self.db, ao_conectar=ao_conectar, titulo=titulo
        )

    def _sessao_api_mobile(self):
        """Retorna o cliente HTTP apenas quando existe sessão Administrador ativa."""
        sessao = getattr(self.app, "_sessao_api_mobile", None)
        if sessao is not None and getattr(sessao, "conectada", False):
            try:
                return sessao.cliente
            except Exception:
                return None
        return None

    def _estoques_mobile(self):
        """Mostra saldos separados por estoque, priorizando a API HTTP."""
        api = self._sessao_api_mobile()
        origem = ("API HTTP v1" if api else
                  "Cache local do desktop (pode estar desatualizado)")

        def trabalho():
            if api:
                linhas = []
                for estoque in ("almox", "cozinha", "copa"):
                    resposta = api.get(
                        "estoque",
                        parametros={
                            "estoque": estoque,
                            "data": date.today().isoformat(),
                        },
                    )
                    for item in resposta.get("linhas") or []:
                        linhas.append({
                            "estoque": estoque,
                            "item": item.get("nome") or "",
                            "unidade": item.get("unidade") or "",
                            "qtd": item.get("qtd", 0),
                            "data": item.get("data_base") or resposta.get("data"),
                            "atualizado_em": item.get("atualizado_em"),
                        })
                return linhas

            # Sem sessão HTTP, o desktop exibe somente o último cache recebido.
            # Não abre nem lê o banco operacional do servidor.
            im.garantir_tabelas(self.db)
            with closing(adb.conectar(self.db)) as banco:
                return [
                    dict(r) for r in banco.execute(
                        """SELECT m.estoque,m.item,m.unidade,m.qtd,m.data,m.atualizado_em
                           FROM Mobile_Estoque_Dia m
                           WHERE m.data=(SELECT MAX(x.data) FROM Mobile_Estoque_Dia x
                                         WHERE x.estoque=m.estoque AND x.item=m.item
                                           AND x.data<=?)
                           ORDER BY CASE m.estoque WHEN 'almox' THEN 1
                                      WHEN 'cozinha' THEN 2 WHEN 'copa' THEN 3 ELSE 4 END,
                                    m.item COLLATE NOCASE""",
                        (date.today().isoformat(),),
                    )
                ]

        def sucesso(linhas):
            janela = ctk.CTkToplevel(self.app)
            janela.title("Saldos independentes — Copa, Cozinha e Almoxarifado")
            janela.geometry("920x580")
            janela.transient(self.app)
            ctk.CTkLabel(
                janela, text="Saldos por estoque",
                font=ctk.CTkFont(size=20, weight="bold"),
                text_color=VERDE,
            ).pack(anchor="w", padx=18, pady=(14, 3))
            ctk.CTkLabel(
                janela,
                text="O catálogo de produtos é compartilhado, mas cada setor mantém saldo próprio. A coluna identifica a quem pertence cada quantidade.",
                text_color=CINZA, wraplength=870, justify="left",
            ).pack(anchor="w", padx=18, pady=(0, 6))
            ctk.CTkLabel(
                janela, text="Fonte: " + origem,
                text_color=CINZA, font=ctk.CTkFont(size=11),
            ).pack(anchor="w", padx=18, pady=(0, 5))
            quadro = ctk.CTkFrame(janela)
            quadro.pack(fill="both", expand=True, padx=16, pady=6)
            colunas = ("estoque", "item", "unidade", "saldo", "data", "hora")
            arvore = ttk.Treeview(quadro, columns=colunas, show="headings")
            for chave, titulo, largura in (
                ("estoque", "Estoque de destino", 160),
                ("item", "Item", 340),
                ("unidade", "Unidade", 90),
                ("saldo", "Saldo", 100),
                ("data", "Data do saldo", 110),
                ("hora", "Atualizado", 90),
            ):
                arvore.heading(chave, text=titulo)
                arvore.column(chave, width=largura, anchor="w")
            cores = {
                "almox": tema.VERDE_ESC,
                "cozinha": tema.LARANJA_TEXTO,
                "copa": tema.AZUL,
            }
            nomes = {
                "almox": "Almoxarifado",
                "cozinha": "Cozinha",
                "copa": "Copa",
            }
            for chave, cor in cores.items():
                arvore.tag_configure(chave, foreground=tema.cor_atual(cor))
            for item in linhas:
                estoque = item["estoque"]
                arvore.insert(
                    "", "end",
                    values=(
                        nomes.get(estoque, estoque), item["item"],
                        item["unidade"], item["qtd"], tema.data_para_br(item.get("data")) or "",
                        (item.get("atualizado_em") or "")[11:16],
                    ),
                    tags=(estoque,),
                )
            if not linhas:
                ctk.CTkLabel(
                    quadro, text="Nenhum saldo foi registrado para os estoques.",
                    text_color=CINZA,
                ).pack(padx=12, pady=18)
            else:
                barra = ttk.Scrollbar(
                    quadro, orient="vertical", command=arvore.yview
                )
                arvore.configure(yscrollcommand=barra.set)
                arvore.pack(side="left", fill="both", expand=True, padx=5, pady=5)
                barra.pack(side="right", fill="y", pady=5)
            ctk.CTkButton(
                janela, text="Fechar", command=janela.destroy, width=110
            ).pack(anchor="e", padx=18, pady=(4, 14))

        def erro(exc):
            messagebox.showwarning(
                "Saldos mobile",
                "Não foi possível consultar os estoques por %s:\n%s" % (
                    "HTTP" if api else "cache local do desktop", exc
                ),
                parent=self.app,
            )

        return ui_workers.executar_em_segundo_plano(
            self.app, trabalho, ao_sucesso=sucesso, ao_erro=erro,
            nome="almox-saldos-http" if api else "almox-saldos-cache",
        )

    def _tbca_ui(self):
        """Catálogo TBCA local, pesquisa de alimentos e vínculo com produtos do estoque."""
        self._garantir_tbca()
        topo = ctk.CTkFrame(self.conteudo, fg_color="transparent")
        topo.pack(fill="x", pady=(2, 5))
        ctk.CTkLabel(topo, text="Tabela Brasileira de Composição de Alimentos — TBCA 2024",
                     font=ctk.CTkFont(size=17, weight="bold"), text_color=VERDE).pack(side="left")
        ctk.CTkButton(topo, text="Importar/atualizar via Excel",
                      command=self._tbca_importar, width=190).pack(side="right", padx=3)
        ctk.CTkButton(topo, text="Recarregar catálogo local",
                      command=self._tbca_carregar_nativo, width=180,
                      fg_color=tema.SUAVE).pack(side="right", padx=3)
        self.lbl_tbca_status = ctk.CTkLabel(
            self.conteudo, text="", text_color=CINZA, anchor="w"
        )
        self.lbl_tbca_status.pack(fill="x", padx=5, pady=(0, 5))
        self._tbca_atualizar_status()
        aviso = (
            "O NutriLab carrega automaticamente a cópia autorizada instalada em "
            "dados/tbca_2024.csv.gz e mantém os registros disponíveis offline. "
            "A planilha Excel é opcional e serve para atualização manual."
        )
        ctk.CTkLabel(
            self.conteudo,
            text=aviso + " No uso diário, normalmente basta pesquisar e selecionar o alimento. A importação Excel é opcional e serve para atualizar a base.",
            text_color=CINZA, justify="left", anchor="w", wraplength=1000
        ).pack(fill="x", padx=5, pady=(0, 7))
        busca = ctk.CTkFrame(self.conteudo, fg_color="transparent")
        busca.pack(fill="x", pady=3)
        self.e_tbca_busca = ctk.CTkEntry(
            busca, placeholder_text="Buscar por início do nome do alimento ou código TBCA", width=420
        )
        self.e_tbca_busca.pack(side="left", padx=3)
        self.e_tbca_busca.bind("<Return>", lambda _e: self._tbca_buscar())
        ctk.CTkButton(busca, text="Pesquisar", command=self._tbca_buscar, width=100).pack(side="left", padx=3)
        ctk.CTkButton(busca, text="Limpar", command=self._tbca_limpar_busca,
                      width=80, fg_color=tema.SUAVE).pack(side="left", padx=3)
        ctk.CTkButton(
            busca, text="Ver todos os nutrientes", command=self._tbca_composicao_completa,
            width=175, fg_color=tema.AZUL, hover_color=tema.AZUL_HOVER,
        ).pack(side="left", padx=4)
        self.t_tbca = self._tree(
            self.conteudo,
            ("Código TBCA", "Alimento", "kcal/100g", "Proteína/100g", "Carboidrato/100g", "Lipídio/100g"),
            (115, 430, 95, 110, 120, 95), 10
        )
        self.t_tbca.bind("<<TreeviewSelect>>", self._tbca_selecionar)
        self.t_tbca.bind("<Double-1>", lambda _e: self._tbca_composicao_completa())
        vinculo = ctk.CTkFrame(self.conteudo, fg_color="transparent")
        vinculo.pack(fill="x", pady=(4, 2))
        ctk.CTkLabel(vinculo, text="Produto do Almoxarifado:").pack(side="left", padx=3)
        self.cb_tbca_produto = ctk.CTkComboBox(vinculo, values=[], width=360)
        self.cb_tbca_produto.pack(side="left", padx=3)
        ctk.CTkButton(vinculo, text="Vincular produto selecionado",
                      command=self._tbca_vincular_produto, width=205).pack(side="left", padx=3)
        ctk.CTkButton(vinculo, text="Atualizar produtos",
                      command=self._tbca_atualizar_produtos, width=125,
                      fg_color=tema.SUAVE).pack(side="left", padx=3)
        demo = ctk.CTkFrame(self.conteudo, fg_color="transparent")
        demo.pack(fill="x", pady=(8, 2))
        ctk.CTkButton(demo, text="Criar fichas técnicas demonstrativas",
                      command=self._tbca_criar_fichas_demo, width=260).pack(side="left", padx=3)
        ctk.CTkLabel(demo, text="Data do cardápio:").pack(side="left", padx=(14, 3))
        self.e_tbca_data = tema.CampoData(demo, width=125, placeholder_text="DD/MM/AAAA")
        self.e_tbca_data.pack(side="left", padx=3)
        _set(self.e_tbca_data, tema.data_para_br(adb.hoje()))
        ctk.CTkButton(demo, text="Montar cardápio oral de teste",
                      command=self._tbca_criar_cardapio_demo, width=230).pack(side="left", padx=3)
        ctk.CTkLabel(
            self.conteudo,
            text=("Os itens criados automaticamente para demonstração aparecem com o prefixo "
                  "'DEMONSTRAÇÃO —' e sem entrada de estoque/custo. Eles servem para validar vínculos "
                  "e cálculos nutricionais; cadastre compras reais separadamente."),
            text_color=CINZA, justify="left", anchor="w", wraplength=1000
        ).pack(fill="x", padx=5, pady=(5, 2))
        self._tbca_atualizar_produtos()
        self._tbca_buscar()

    def _tbca_atualizar_status(self):
        total = gadb.contar_alimentos(self.db)
        arquivo = gadb.caminho_tbca_nativa()
        if arquivo:
            texto = (
                f"Catálogo nativo localizado · {total:,} alimento(s) no banco local · "
                f"arquivo: {arquivo}"
            )
        elif total:
            texto = (
                f"{total:,} alimento(s) disponíveis offline no banco local. "
                "Arquivo nativo não localizado; os dados atuais vieram de uma importação anterior."
            )
        else:
            texto = (
                "Catálogo TBCA vazio: não foi encontrado dados/tbca_2024.csv.gz. "
                "Instale uma cópia autorizada nesse caminho antes de compilar para incluir "
                "automaticamente os mais de 5.000 alimentos."
            )
        self.lbl_tbca_status.configure(text=texto.replace(",", "."))

    def _tbca_carregar_nativo(self):
        try:
            self._garantir_tbca()
            novos = gadb.carregar_tbca_nativa(self.db)
            self._tbca_nome_cache.clear()
            self._tbca_atualizar_status()
            self._tbca_buscar()
            total = gadb.contar_alimentos(self.db)
            if total:
                messagebox.showinfo(
                    "Catálogo TBCA",
                    f"Catálogo local atualizado. Novos registros: {novos:,}. "
                    f"Total disponível offline: {total:,}.".replace(",", "."),
                    parent=self.app
                )
            else:
                messagebox.showwarning(
                    "Catálogo TBCA",
                    "Nenhum alimento foi carregado. Verifique se o arquivo autorizado "
                    "dados/tbca_2024.csv.gz está instalado na pasta do programa.",
                    parent=self.app
                )
        except Exception as exc:
            messagebox.showerror("Catálogo TBCA", str(exc), parent=self.app)

    def _tbca_importar(self):
        caminho = filedialog.askopenfilename(
            title="Selecione a planilha TBCA 2024",
            filetypes=[("Planilhas Excel", "*.xlsx"), ("Todos os arquivos", "*.*")]
        )
        if not caminho:
            return
        try:
            self._garantir_tbca()
            total = gadb.importar_tbca_excel(self.db, caminho, nome_aba="TBCA (2024)")
            self._tbca_nome_cache.clear()
            self._tbca_atualizar_status()
            self._tbca_buscar()
            self.lbl_tbca_status.configure(
                text=f"Importação via Excel concluída: {total:,} linha(s) importada(s)/atualizada(s) · "
                     f"total no banco: {gadb.contar_alimentos(self.db):,}".replace(",", ".")
            )
            messagebox.showinfo(
                "TBCA 2024",
                f"{total:,} alimento(s) importado(s)/atualizado(s) no banco local. "
                "A tabela estará disponível offline neste computador.".replace(",", "."),
                parent=self.app
            )
        except Exception as exc:
            messagebox.showerror("Importação TBCA 2024", str(exc), parent=self.app)

    @perf_monitor.medir_funcao()
    def _tbca_buscar(self):
        if not hasattr(self, "t_tbca"):
            return
        termo = self.e_tbca_busca.get().strip()
        try:
            itens = gadb.buscar_alimentos_tbca_resumo(self.db, termo=termo, limite=10000)
        except Exception as exc:
            self.lbl_tbca_status.configure(text=f"Não foi possível consultar a TBCA: {exc}")
            return
        self.t_tbca.delete(*self.t_tbca.get_children())
        for item in itens:
            self.t_tbca.insert(
                "", "end", iid=str(item["id_tbca"]),
                values=(item["id_tbca"], item["alimento"],
                        _num(item.get("kcal")), _num(item.get("proteina")),
                        _num(item.get("carboidrato")), _num(item.get("lipidio")))
            )
        total = gadb.contar_alimentos(self.db)
        origem = "nativo" if gadb.caminho_tbca_nativa() else "banco local"
        self.lbl_tbca_status.configure(
            text=f"Exibindo {len(itens):,} resultado(s) · total disponível: {total:,} · origem: {origem}".replace(",", ".")
        )

    def _tbca_composicao_completa(self):
        selecao = self.t_tbca.selection() if hasattr(self, "t_tbca") else ()
        if len(selecao) != 1:
            messagebox.showinfo(
                "Composição nutricional",
                "Selecione apenas um alimento da TBCA para consultar todos os nutrientes.",
                parent=self.app,
            )
            return
        codigo = str(selecao[0])
        item = next(
            (x for x in gadb.listar_alimentos(self.db, termo=codigo, limite=1)
             if str(x.get("id_tbca")) == codigo),
            None,
        )
        if not item:
            messagebox.showwarning("Composição nutricional", "O alimento selecionado não foi localizado na base.", parent=self.app)
            return
        nutrientes_ui.mostrar_composicao_nutricional(
            self.app, f"TBCA {codigo} · {item['alimento']}",
            item, item.get("nutrientes_adicionais"),
            base="por 100 g de alimento",
        )

    def _tbca_limpar_busca(self):
        _set(self.e_tbca_busca, "")
        self._tbca_buscar()

    def _tbca_selecionar(self, _evento=None):
        selecao = self.t_tbca.selection() if hasattr(self, "t_tbca") else ()
        if selecao:
            self.lbl_tbca_status.configure(text=f"Alimento selecionado: {selecao[0]}")

    def _tbca_atualizar_produtos(self):
        itens = adb.listar_itens(self.db, True)
        valores = [f"{x['id_item']} — {x['nome']} ({x['unidade']})" for x in itens]
        if self._widget_ativo("cb_tbca_produto"):
            try:
                self.cb_tbca_produto.configure(values=valores)
                if valores and self.cb_tbca_produto.get() not in valores:
                    self.cb_tbca_produto.set(valores[0])
            except (AttributeError, tk.TclError):
                pass
        self.itens = itens
        return itens

    def _tbca_vincular_produto(self):
        selecao = self.t_tbca.selection()
        if not selecao:
            messagebox.showinfo("Vínculo TBCA", "Selecione um alimento da tabela.", parent=self.app)
            return
        try:
            id_item = int(self.cb_tbca_produto.get().split("—", 1)[0].strip())
            item = adb.obter_item(self.db, id_item)
            if not item:
                raise ValueError("Produto do Almoxarifado não encontrado.")
            codigo = str(selecao[0])
            dados = {
                "id_item": id_item, "nome": item["nome"], "unidade": item["unidade"],
                "categoria": item["categoria"], "validade": item.get("validade"),
                "valor_unitario": item.get("valor_unitario"),
                "estoque_minimo": item.get("estoque_minimo"),
                "embalagem_qtd": item.get("embalagem_qtd"),
                "embalagem_un": item.get("embalagem_un"),
                "observacao": item.get("observacao"),
                "tbca_id": codigo, "tbca_vinculo_definido": True,
            }
            adb.salvar_item(self.db, dados)
            api = self._sessao_api_mobile()
            geracao_origem = self._geracao_pagina

            def concluir(resultado):
                if geracao_origem != self._geracao_pagina:
                    return
                self._tbca_atualizar_produtos()
                alimento = next((x for x in gadb.listar_alimentos(self.db, codigo, limite=2)
                                 if str(x.get("id_tbca")) == codigo), None)
                nome = alimento["alimento"] if alimento else codigo
                messagebox.showinfo(
                    "Vínculo TBCA",
                    f"Produto '{item['nome']}' vinculado a {codigo} — {nome}.\n"
                    f"Sincronização do catálogo: {resultado['sincronizados']} produto(s).",
                    parent=self.app,
                )

            if not api:
                self._tbca_atualizar_produtos()
                messagebox.showinfo(
                    "Vínculo TBCA",
                    "O vínculo foi salvo no banco do desktop. Para compartilhá-lo com o Mobile, conecte uma sessão Administrador HTTP e use 'Sincronizar catálogo mobile'.",
                    parent=self.app,
                )
                return

            ui_workers.executar_em_segundo_plano(
                self.app,
                lambda: sincronizar_catalogo_almox_http(self.db, api),
                ao_sucesso=concluir,
                ao_erro=lambda exc: (
                    messagebox.showerror(
                        "Sincronização do vínculo TBCA", str(exc), parent=self.app
                    )
                    if geracao_origem == self._geracao_pagina
                    else None
                ),
                nome="almox-tbca-vinculo-http",
            )
        except Exception as exc:
            messagebox.showerror("Vínculo TBCA", str(exc), parent=self.app)

    def _tbca_garantir_fichas_demo(self):
        """Cria produtos de demonstração sem saldo e gera fichas com vínculo de ID."""
        api = self._sessao_api_mobile()
        if not api:
            raise ValueError(
                "Conecte uma sessão Administrador HTTP antes de criar e sincronizar os produtos demonstrativos."
            )
        total_tbca = gadb.contar_alimentos(self.db)
        if not total_tbca:
            raise ValueError("Importe primeiro a planilha TBCA 2024 nesta aba.")
        todos = adb.listar_itens(self.db, False)
        criados_almox = []
        prefixo = "DEMONSTRAÇÃO — "
        # Pré-valida todos os códigos TBCA antes de criar qualquer item de estoque.
        alimentos_por_codigo = {}
        faltantes_tbca = []
        for codigo in gadb.CODIGOS_FICHAS_MODELO_DIETA_ORAL_TBCA:
            alimento = next((x for x in gadb.listar_alimentos(self.db, codigo, limite=5)
                             if str(x.get("id_tbca")) == codigo), None)
            if not alimento:
                faltantes_tbca.append(codigo)
            else:
                alimentos_por_codigo[codigo] = alimento
        if faltantes_tbca:
            raise ValueError(
                "Códigos ausentes na TBCA importada: " + ", ".join(faltantes_tbca)
                + ". Nenhum produto de demonstração foi criado."
            )
        for codigo in gadb.CODIGOS_FICHAS_MODELO_DIETA_ORAL_TBCA:
            alimento = alimentos_por_codigo[codigo]
            existentes = [x for x in todos if str(x.get("nome") or "").startswith(prefixo)
                          and str(x.get("tbca_id") or "") == codigo]
            if len(existentes) > 1:
                raise ValueError(f"Há mais de um item de demonstração vinculado ao código TBCA {codigo}. Revise o cadastro no Almoxarifado.")
            if existentes:
                continue
            # A coluna per capita da planilha é expressa em gramas; para líquidos,
            # a ficha TBCA fornece a composição por 100 g e o código fica vinculado
            # sem presumir conversão volumétrica/densidade.
            unidade_conteudo = "g"
            id_item = adb.salvar_item(self.db, {
                "nome": prefixo + alimento["alimento"],
                "unidade": "un",
                "categoria": adb.CATEGORIAS[0],
                "valor_unitario": None,
                "estoque_minimo": 0,
                "embalagem_qtd": 1000,
                "embalagem_un": unidade_conteudo,
                "observacao": "Item de catálogo para homologação TBCA 2024. Não representa estoque físico, compra nem custo real.",
                "tbca_id": codigo,
                "tbca_vinculo_definido": True,
            })
            criados_almox.append(id_item)
        resultado_sync = sincronizar_catalogo_almox_http(self.db, api)
        fichas = gadb.criar_fichas_modelo_dieta_oral_tbca(self.db)
        if fichas.get("pendencias_vinculo"):
            raise ValueError("Não foi possível montar todas as fichas. Pendências: "
                             + ", ".join(fichas["pendencias_vinculo"]))
        return {
            **fichas,
            "itens_almox_criados": len(criados_almox),
            "produtos_sincronizados": resultado_sync.get("sincronizados", 0),
        }

    def _tbca_criar_fichas_demo(self):
        api = self._sessao_api_mobile()
        geracao_origem = self._geracao_pagina

        def mostrar_resultado(resultado):
            if geracao_origem != self._geracao_pagina:
                return
            self._tbca_atualizar_produtos()
            messagebox.showinfo(
                "Fichas técnicas demonstrativas",
                f"Fichas criadas: {resultado['criados']}\n"
                f"Fichas já existentes: {len(resultado['ignoradas_existentes'])}\n"
                f"Itens de catálogo demonstrativos criados: {resultado['itens_almox_criados']}\n"
                f"Produtos sincronizados: {resultado['produtos_sincronizados']}\n"
                f"Fichas com dados pendentes para revisão: {len(resultado.get('pendencias_revisao') or [])}\n\n"
                "Fichas prontas para testar kcal/proteína: lasanha, farofa, mousse e modelos complementares de refeição. "
                "Salada, acompanhamento com charque e suco ficam marcados como Revisar e não entram no cálculo "
                "até que as quantidades/ingredientes ausentes sejam informados. "
                "Os produtos DEMONSTRAÇÃO não possuem saldo, preço nem movimento de estoque.",
                parent=self.app,
            )

        if not api:
            self._solicitar_login_http(
                ao_conectar=lambda *_: self._tbca_criar_fichas_demo(),
                titulo="Criar fichas demonstrativas",
            )
            return
        ui_workers.executar_em_segundo_plano(
            self.app, self._tbca_garantir_fichas_demo,
            ao_sucesso=mostrar_resultado,
            ao_erro=lambda exc: (
                messagebox.showerror(
                    "Fichas técnicas demonstrativas", str(exc), parent=self.app
                )
                if geracao_origem == self._geracao_pagina
                else None
            ),
            nome="almox-tbca-fichas-demo-http",
        )

    def _tbca_criar_cardapio_demo(self):
        if not self._sessao_api_mobile():
            self._solicitar_login_http(
                ao_conectar=lambda *_: self._tbca_criar_cardapio_demo(),
                titulo="Criar cardápio oral demonstrativo",
            )
            return
        try:
            self._tbca_garantir_fichas_demo()
            resultado = gadb.criar_cardapio_modelo_dieta_oral_tbca(
                self.db, self.e_tbca_data.get().strip()
            )
            if not resultado.get("cardapio_salvo"):
                raise ValueError("Cardápio não criado. Pendências: "
                                 + ", ".join(resultado.get("pendencias_vinculo") or []))
            messagebox.showinfo(
                "Cardápio oral demonstrativo",
                f"Cardápio de teste salvo para {resultado['data']}.\n"
                f"Preparações distribuídas entre as seis refeições: {resultado['preparacoes']}.\n"
                "O cardápio é um cenário de homologação, não um cardápio clínico: as porções dos modelos "
                "de desjejum/colação/lanche/ceia são premissas editáveis, e jantar repete itens do almoço "
                "porque a planilha não contém ficha específica para jantar.\n\n"
                "Abra o Mapa Nutricional nessa data e um leito de dieta oral com consistência Livre. "
                "A tela calculará a oferta energética/proteica a partir das fichas sem sal vinculadas. "
                "As fichas marcadas como Revisar não são consideradas. Revise as premissas antes de qualquer uso assistencial.",
                parent=self.app
            )
        except Exception as exc:
            messagebox.showerror("Cardápio oral demonstrativo", str(exc), parent=self.app)

    def _resumo(self):
        guia=tema.cartao(self.conteudo,fg_color=tema.VERDE_CLARO,border_width=0,corner_radius=14)
        guia.pack(fill="x",padx=2,pady=(0,10))
        ctk.CTkLabel(
            guia,text="O que você precisa fazer?",
            font=tema.fonte(14,"bold"),text_color=tema.VERDE_ESC
        ).pack(anchor="w",padx=14,pady=(10,2))
        ctk.CTkLabel(
            guia,text="Escolha uma tarefa para ir direto à tela correspondente.",
            font=tema.fonte(11),text_color=tema.SUAVE
        ).pack(anchor="w",padx=14,pady=(0,7))
        acoes=ctk.CTkFrame(guia,fg_color="transparent")
        acoes.pack(fill="x",padx=9,pady=(0,10))
        for rotulo,pagina in (
            ("＋ Cadastrar item","Itens"),
            ("⌕ Consultar TBCA","TBCA"),
            ("⇄ Registrar entrada ou saída","Movimentações"),
        ):
            tema.botao(
                acoes,rotulo,lambda destino=pagina:self.ir(destino),
                variante="secundario",height=36
            ).pack(side="left",padx=4)
        top=ctk.CTkFrame(self.conteudo,fg_color="transparent");top.pack(fill="x")
        self.e_mes=ctk.CTkEntry(top,width=120,placeholder_text="MM/AAAA");self.e_mes.pack(side="left",padx=4)
        _set(self.e_mes,date.today().strftime("%m/%Y"))
        self.e_dia=tema.CampoData(top,width=130,placeholder_text="DD/MM/AAAA");self.e_dia.pack(side="left",padx=4)
        _set(self.e_dia,tema.data_para_br(adb.hoje()))
        ctk.CTkButton(top,text="Atualizar custos",command=self._atualizar_resumo).pack(side="left",padx=6)
        self.lbl_res=ctk.CTkLabel(self.conteudo,text="",font=ctk.CTkFont(size=16,weight="bold"));self.lbl_res.pack(anchor="w",pady=6)
        ctk.CTkLabel(self.conteudo,text="Custos realizados no mês por refeição (consumos lançados no estoque)").pack(anchor="w")
        self.t_ref=self._tree(self.conteudo,("Refeição","Custo realizado"),(220,160),6)
        ctk.CTkLabel(self.conteudo,text="Detalhamento do dia selecionado").pack(anchor="w",pady=(8,0))
        self.t_dia=self._tree(self.conteudo,("Data","Refeição","Custo"),(140,220,140),5)
        self._atualizar_resumo()
    def _atualizar_resumo(self):
        mes=self.e_mes.get().strip()
        try:
            mm,ano=map(int,mes.split("/"));inicio=f"{ano:04d}-{mm:02d}-01";fim=f"{ano:04d}-{mm:02d}-{calendar.monthrange(ano,mm)[1]:02d}"
            dia=tema.data_para_iso(self.e_dia.get().strip())
            r=adb.resumo_periodo(self.db,inicio,fim);diafim=dia
        except Exception as e:messagebox.showwarning("Custos",str(e));return
        self.lbl_res.configure(text=f"Realizado no mês: {_br(r['realizado_total'])}    Programado em rascunho/confirmado: {_br(r['programado_total'])}    Perdas líquidas: {_br(r['perdas_total'])}")
        self.t_ref.delete(*self.t_ref.get_children())
        for x in r["realizado_refeicao"]:self.t_ref.insert("","end",values=(adb.REFEICOES_LABEL.get(x["refeicao"],x["refeicao"]),_br(x["total"])))
        self.t_dia.delete(*self.t_dia.get_children())
        # Exibe uma linha por movimento de consumo/estorno no dia, preservando o detalhamento de cada refeição.
        for m in adb.listar_movimentos(self.db,dia,dia):
            if m["refeicao"] and m["motivo"] in ("consumo","estorno"):
                sinal="" if m["operacao"]=="saida" else "−"
                self.t_dia.insert("","end",values=(tema.data_para_br(dia),adb.REFEICOES_LABEL[m["refeicao"]],sinal+_br(m["valor_total"])))
        if not self.t_dia.get_children():self.t_dia.insert("","end",values=(tema.data_para_br(dia),"Sem consumo lançado","—"))
    def _analise(self):
        """Indicadores de compras, consumo, perdas e Curva ABC por período."""
        cabecalho = ctk.CTkFrame(self.conteudo, fg_color="transparent")
        cabecalho.pack(fill="x", pady=(0, 8))
        ctk.CTkLabel(
            cabecalho, text="Análise de movimentações e consumo",
            font=ctk.CTkFont(size=19, weight="bold"), text_color=VERDE
        ).pack(anchor="w")
        ctk.CTkLabel(
            cabecalho,
            text=("As entradas são compras recebidas; consumo e perdas são saídas efetivas. "
                  "Custos usam o valor histórico gravado em cada movimento."),
            text_color=CINZA, wraplength=900, justify="left"
        ).pack(anchor="w", pady=(2, 6))

        filtros = ctk.CTkFrame(self.conteudo, fg_color=tema.BRANCO, corner_radius=10)
        filtros.pack(fill="x", pady=(0, 8))
        linha = ctk.CTkFrame(filtros, fg_color="transparent")
        linha.pack(fill="x", padx=10, pady=9)
        ctk.CTkLabel(linha, text="Período:").pack(side="left", padx=(2, 5))
        self.cb_analise_periodo = ctk.CTkComboBox(
            linha, values=["Semana", "Mês", "Ano"], width=115,
            command=lambda _v: self._analise_alternar_filtro()
        )
        self.cb_analise_periodo.set("Mês")
        self.cb_analise_periodo.pack(side="left", padx=4)

        self.frm_analise_semana = ctk.CTkFrame(linha, fg_color="transparent")
        ctk.CTkLabel(self.frm_analise_semana, text="Data de referência:").pack(side="left", padx=(4, 3))
        self.e_analise_semana = tema.CampoData(self.frm_analise_semana, width=120, placeholder_text="DD/MM/AAAA")
        self.e_analise_semana.pack(side="left")
        _set(self.e_analise_semana, tema.data_para_br(adb.hoje()))

        self.frm_analise_mes = ctk.CTkFrame(linha, fg_color="transparent")
        ctk.CTkLabel(self.frm_analise_mes, text="Competência:").pack(side="left", padx=(4, 3))
        meses = analise_almox.meses_disponiveis(self.db)
        self.cb_analise_mes = ctk.CTkComboBox(self.frm_analise_mes, values=meses, width=125)
        self.cb_analise_mes.set(date.today().strftime("%Y-%m"))
        self.cb_analise_mes.pack(side="left")

        self.frm_analise_ano = ctk.CTkFrame(linha, fg_color="transparent")
        ctk.CTkLabel(self.frm_analise_ano, text="Ano:").pack(side="left", padx=(4, 3))
        anos = [str(x) for x in analise_almox.anos_disponiveis(self.db)]
        self.cb_analise_ano = ctk.CTkComboBox(self.frm_analise_ano, values=anos, width=100)
        self.cb_analise_ano.set(str(date.today().year))
        self.cb_analise_ano.pack(side="left")

        ctk.CTkButton(
            linha, text="Atualizar análise", command=self._analise_carregar, width=145
        ).pack(side="left", padx=(9, 3))
        self._analise_alternar_filtro()

        self.frm_analise_kpis = ctk.CTkFrame(self.conteudo, fg_color="transparent")
        self.frm_analise_kpis.pack(fill="x", pady=(0, 8))
        self.frm_analise_graficos = ctk.CTkScrollableFrame(
            self.conteudo, fg_color="transparent", corner_radius=0
        )
        self.frm_analise_graficos.pack(fill="both", expand=True)
        self.painel_graficos_almox = None
        self._analise_carregar()

    def _analise_alternar_filtro(self):
        tipo = self.cb_analise_periodo.get().strip().lower()
        for quadro in (self.frm_analise_semana, self.frm_analise_mes, self.frm_analise_ano):
            quadro.pack_forget()
        if tipo == "semana":
            self.frm_analise_semana.pack(side="left", padx=2)
        elif tipo == "mês":
            opcoes = analise_almox.meses_disponiveis(self.db)
            atual = self.cb_analise_mes.get()
            self.cb_analise_mes.configure(values=opcoes)
            self.cb_analise_mes.set(atual if atual in opcoes else opcoes[0])
            self.frm_analise_mes.pack(side="left", padx=2)
        else:
            opcoes = [str(x) for x in analise_almox.anos_disponiveis(self.db)]
            atual = self.cb_analise_ano.get()
            self.cb_analise_ano.configure(values=opcoes)
            self.cb_analise_ano.set(atual if atual in opcoes else opcoes[0])
            self.frm_analise_ano.pack(side="left", padx=2)

    def _analise_periodo_selecionado(self):
        tipo = self.cb_analise_periodo.get().strip().lower()
        if tipo == "semana":
            selecao = tema.data_para_iso(self.e_analise_semana.get().strip())
            inicio, fim = analise_almox.periodo_datas("semana", selecao)
            rotulo = f"Semana de {inicio[8:10]}/{inicio[5:7]} a {fim[8:10]}/{fim[5:7]}/{fim[:4]}"
        elif tipo == "mês":
            selecao = self.cb_analise_mes.get().strip()
            inicio, fim = analise_almox.periodo_datas("mes", selecao)
            ano, mes = map(int, selecao.split("-"))
            nomes = ("janeiro", "fevereiro", "março", "abril", "maio", "junho",
                     "julho", "agosto", "setembro", "outubro", "novembro", "dezembro")
            rotulo = f"{nomes[mes - 1]} de {ano}"
        else:
            selecao = self.cb_analise_ano.get().strip()
            inicio, fim = analise_almox.periodo_datas("ano", selecao)
            rotulo = f"Ano de {selecao}"
        return inicio, fim, rotulo

    @perf_monitor.medir_funcao()
    def _analise_carregar(self):
        try:
            inicio, fim, rotulo = self._analise_periodo_selecionado()
            resumo = analise_almox.analisar_periodo(self.db, inicio, fim)
        except Exception as exc:
            messagebox.showwarning("Análise do almoxarifado", str(exc), parent=self.app)
            return

        for widget in self.frm_analise_kpis.winfo_children():
            widget.destroy()
        totais = resumo["totais"]
        indicadores = (
            ("Entradas recebidas", _br(totais["entradas"]), "Compras por valor histórico"),
            ("Consumo registrado", _br(totais["consumo"]), f"{totais['movimentos_consumo']} lançamentos líquidos"),
            ("Perdas registradas", _br(totais["perdas"]), f"{totais['movimentos_perda']} lançamentos líquidos"),
            ("Ajustes líquidos", _br(totais["ajustes_liquidos"]), f"{totais['movimentos_ajuste']} ajustes líquidos"),
            ("Estornos", _br(totais["estornos_valor"]), f"{totais['estornos']} movimento(s) revertido(s)"),
        )
        for titulo, valor, detalhe in indicadores:
            cartao = ctk.CTkFrame(self.frm_analise_kpis, fg_color=tema.BRANCO, corner_radius=9)
            cartao.pack(side="left", fill="both", expand=True, padx=3, pady=3)
            ctk.CTkLabel(cartao, text=titulo, text_color=CINZA, font=ctk.CTkFont(size=10)).pack(anchor="w", padx=9, pady=(7, 0))
            ctk.CTkLabel(cartao, text=valor, text_color=VERDE, font=ctk.CTkFont(size=17, weight="bold")).pack(anchor="w", padx=9)
            ctk.CTkLabel(cartao, text=detalhe, text_color=CINZA, font=ctk.CTkFont(size=9)).pack(anchor="w", padx=9, pady=(0, 7))

        for widget in self.frm_analise_graficos.winfo_children():
            widget.destroy()
        self.painel_graficos_almox = None
        grupos = analise_almox.especificar_graficos(resumo, rotulo)
        self.painel_graficos_almox = PainelGraficos(
            self.frm_analise_graficos, grupos, gl.DISPOSICAO_VERTICAL
        )

        abc = ctk.CTkFrame(self.frm_analise_graficos, fg_color=tema.BRANCO, corner_radius=10)
        abc.pack(fill="x", padx=6, pady=(10, 12))
        ctk.CTkLabel(
            abc, text="Curva ABC dos consumíveis",
            font=ctk.CTkFont(size=18, weight="bold"), text_color=VERDE
        ).pack(anchor="w", padx=12, pady=(10, 2))
        ctk.CTkLabel(
            abc,
            text=("Classificação pelo custo líquido do consumo no período, usando o valor histórico dos movimentos. "
                  "A: até 80% acumulado; B: até 95%; C: restante. Compras, perdas e ajustes não entram na base ABC."),
            text_color=CINZA, wraplength=920, justify="left"
        ).pack(anchor="w", padx=12, pady=(0, 8))
        ctk.CTkLabel(
            abc, text=f"Total de consumo considerado na Curva ABC: {_br(resumo['total_abc'])}",
            font=ctk.CTkFont(size=12, weight="bold"), text_color=tema.TEXTO
        ).pack(anchor="w", padx=12, pady=(0, 5))

        spec_abc = analise_almox.especificar_curva_abc(resumo, rotulo)
        grupo_abc = [{
            "id": "curva-abc", "titulo": "Pareto dos consumíveis", "descricao": spec_abc["descricao"],
            "cor": VERDE, "graficos": [("pareto", spec_abc["titulo"], spec_abc)],
        }]
        self.painel_abc = PainelGraficos(abc, grupo_abc, gl.DISPOSICAO_VERTICAL)

        tabela = ctk.CTkFrame(abc, fg_color="transparent")
        tabela.pack(fill="x", padx=8, pady=(0, 10))
        colunas = ("Classe", "Insumo", "Quantidade consumida", "Lançamentos", "Custo (R$)", "% individual", "% acumulado")
        arvore = ttk.Treeview(tabela, columns=colunas, show="headings", height=min(12, max(4, len(resumo["curva_abc"]))))
        barra_y = ttk.Scrollbar(tabela, orient="vertical", command=arvore.yview)
        barra_x = ttk.Scrollbar(tabela, orient="horizontal", command=arvore.xview)
        arvore.configure(yscrollcommand=barra_y.set, xscrollcommand=barra_x.set)
        larguras = (65, 230, 150, 105, 110, 105, 110)
        for coluna, largura in zip(colunas, larguras):
            arvore.heading(coluna, text=coluna)
            arvore.column(coluna, width=largura, minwidth=58 if coluna == "Classe" else 85, anchor="w")
        arvore.tag_configure("A", foreground=tema.cor_atual(tema.VERDE_ESC))
        arvore.tag_configure("B", foreground=tema.cor_atual(tema.LARANJA))
        arvore.tag_configure("C", foreground=tema.cor_atual(tema.SUAVE))
        for item in resumo["curva_abc"]:
            quantidade = f"{_num(item['quantidade'])} {item['unidade']}".strip()
            arvore.insert(
                "", "end",
                values=(item["classe"], item["nome"], quantidade, item["movimentos"],
                        _br(item["custo"]), f"{item['percentual']:.2f}%", f"{item['acumulado']:.2f}%"),
                tags=(item["classe"],)
            )
        if resumo["curva_abc"]:
            arvore.pack(side="left", fill="both", expand=True)
            barra_y.pack(side="right", fill="y")
            barra_x.pack(side="bottom", fill="x")
        else:
            ctk.CTkLabel(
                tabela, text="Não há consumo registrado neste período para formar a Curva ABC.",
                text_color=CINZA
            ).pack(anchor="w", padx=8, pady=8)

    def _cancelar_busca_itens_pendente(self):
        """Cancela uma pesquisa adiada antes de trocar ou destruir a tela."""
        identificador = self._itens_busca_after_id
        self._itens_busca_after_id = None
        if identificador is not None:
            try:
                self.app.after_cancel(identificador)
            except Exception:
                pass

    def _agendar_carregamento_itens(self, _evento=None):
        """Agrupa digitações rápidas numa única consulta e atualização da lista."""
        self._cancelar_busca_itens_pendente()
        try:
            self._itens_busca_after_id = self.app.after(
                180, self._executar_carregamento_itens_agendado
            )
        except Exception:
            self._itens_busca_after_id = None
            self._carregar_itens()

    def _executar_carregamento_itens_agendado(self):
        self._itens_busca_after_id = None
        try:
            if not self.t_itens.winfo_exists():
                return
        except Exception:
            return
        self._carregar_itens()

    def _itens_ui(self):
        guia = ctk.CTkFrame(self.conteudo, fg_color=tema.FUNDO, corner_radius=8)
        guia.pack(fill="x", pady=(0, 7))
        ctk.CTkLabel(
            guia,
            text=("COMO CADASTRAR: 1. Informe nome, unidade e categoria.  "
                  "2. Preencha preço, estoque mínimo e validade, se souber.  "
                  "3. Associe à TBCA quando encontrar o mesmo alimento; se não encontrar, "
                  "registre a tabela nutricional do rótulo.  4. Clique em “Salvar item”."),
            text_color=CINZA, font=ctk.CTkFont(size=10),
            justify="left", anchor="w", wraplength=1050
        ).pack(fill="x", padx=10, pady=7)
        form=ctk.CTkFrame(self.conteudo,fg_color="transparent");form.pack(fill="x")
        self.e_nome=ctk.CTkEntry(form,placeholder_text="Nome do item",width=220);self.e_nome.pack(side="left",padx=3)
        self.e_un=ctk.CTkEntry(form,placeholder_text="Unidade (kg, g, L, un)",width=140);self.e_un.pack(side="left",padx=3)
        self.cb_cat=ctk.CTkComboBox(form,values=list(adb.CATEGORIAS),width=175);self.cb_cat.pack(side="left",padx=3);self.cb_cat.set(adb.CATEGORIAS[0])
        self.tbca_id_item=None
        self.tbca_vinculo_definido=False
        tbca=ctk.CTkFrame(self.conteudo,fg_color="transparent");tbca.pack(fill="x",pady=(2,4))
        ctk.CTkLabel(tbca,text="Ingrediente TBCA:").pack(side="left",padx=3)
        self.lbl_tbca_item=ctk.CTkLabel(tbca,text="Sem vínculo TBCA",text_color=CINZA)
        self.lbl_tbca_item.pack(side="left",padx=5)
        ctk.CTkButton(tbca,text="Vincular alimento TBCA",width=170,command=self._selecionar_tbca_item).pack(side="left",padx=4)
        ctk.CTkButton(tbca,text="Marcar sem correspondência TBCA",width=225,command=self._limpar_vinculo_tbca).pack(side="left",padx=4)
        self.e_preco=ctk.CTkEntry(form,placeholder_text="Preço por unidade (R$)",width=150);self.e_preco.pack(side="left",padx=3)
        self.e_min=ctk.CTkEntry(form,placeholder_text="Estoque mínimo",width=130);self.e_min.pack(side="left",padx=3)
        embalagem=ctk.CTkFrame(self.conteudo,fg_color="transparent");embalagem.pack(fill="x",pady=3)
        ctk.CTkLabel(embalagem,text="Conteúdo por embalagem (preencha se a unidade de estoque for un):").pack(side="left",padx=3)
        self.e_emb_qtd=ctk.CTkEntry(embalagem,width=110,placeholder_text="Ex.: 800");self.e_emb_qtd.pack(side="left",padx=3)
        self.cb_emb_un=ctk.CTkComboBox(embalagem,values=["g","kg","ml","L","mg"],width=85);self.cb_emb_un.pack(side="left",padx=3);self.cb_emb_un.set("g")
        tipo_item=ctk.CTkFrame(self.conteudo,fg_color="transparent");tipo_item.pack(fill="x",pady=(3,2))
        ctk.CTkLabel(tipo_item,text="Tipo de cadastro:").pack(side="left",padx=3)
        self.cb_tipo_item=ctk.CTkComboBox(tipo_item,values=["Insumo","Preparação pronta"],width=190)
        self.cb_tipo_item.pack(side="left",padx=3);self.cb_tipo_item.set("Insumo")
        ctk.CTkButton(tipo_item,text="Tabela nutricional da embalagem",width=230,
                      command=self._editar_composicao_embalagem,fg_color=tema.AZUL,
                      hover_color=tema.AZUL_HOVER).pack(side="left",padx=(8,3))
        self.lbl_rotulo=ctk.CTkLabel(tipo_item,text="Sem tabela nutricional própria",text_color=CINZA)
        self.lbl_rotulo.pack(side="left",padx=5)
        self.e_obs=ctk.CTkEntry(self.conteudo,placeholder_text="Observações / fonte do preço");self.e_obs.pack(fill="x",pady=4)
        validade=ctk.CTkFrame(self.conteudo,fg_color="transparent");validade.pack(fill="x",pady=3)
        ctk.CTkLabel(validade,text="Validade (opcional):").pack(side="left",padx=3)
        self.e_validade=tema.CampoData(validade,width=140,placeholder_text="DD/MM/AAAA");self.e_validade.pack(side="left",padx=3)
        filtro=ctk.CTkFrame(self.conteudo,fg_color="transparent");filtro.pack(fill="x",pady=(8,3))
        self.e_busca=ctk.CTkEntry(filtro,placeholder_text="Buscar produto pelo nome...",width=320);self.e_busca.pack(side="left",padx=3);self.e_busca.bind("<KeyRelease>", self._agendar_carregamento_itens)
        self.cb_filtro_categoria=ctk.CTkComboBox(filtro,values=["Todas as categorias"]+list(adb.CATEGORIAS),width=210,command=lambda _v:self._carregar_itens());self.cb_filtro_categoria.pack(side="left",padx=3);self.cb_filtro_categoria.set("Todas as categorias")
        self.cb_filtro_nutricao=ctk.CTkComboBox(
            filtro,values=["Todos os estados","Não vinculados à TBCA","Aguardando decisão TBCA","Vinculados à TBCA",
                           "Com rótulo nutricional","Sem composição nutricional","Preparações prontas"],
            width=235,command=lambda _v:self._carregar_itens())
        self.cb_filtro_nutricao.pack(side="left",padx=3);self.cb_filtro_nutricao.set("Todos os estados")
        bar=ctk.CTkFrame(self.conteudo,fg_color="transparent");bar.pack(fill="x")
        ctk.CTkButton(bar,text="Novo / limpar",command=self._limpar_item).pack(side="left",padx=3)
        ctk.CTkButton(bar,text="Salvar item",command=self._salvar_item).pack(side="left",padx=3)
        ctk.CTkButton(bar,text="Ativar / desativar",command=self._alternar_item).pack(side="left",padx=3)
        ctk.CTkButton(bar,text="Histórico de preços",command=self._precos).pack(side="left",padx=3)
        ctk.CTkButton(bar,text="Sincronizar catálogo mobile",command=self._sincronizar_catalogo_mobile).pack(side="left",padx=3)
        ctk.CTkButton(bar,text="Importar categoria/validade do mobile",command=self._importar_classificacao_mobile).pack(side="left",padx=3)
        legenda=ctk.CTkFrame(self.conteudo,fg_color=tema.FUNDO,corner_radius=7)
        legenda.pack(side="bottom",fill="x",pady=(4,2))
        ctk.CTkLabel(legenda,text="Legenda nutricional:",font=ctk.CTkFont(size=10,weight="bold")).pack(side="left",padx=(8,5))
        for texto,cor in (("TBCA",tema.VERDE),("Rótulo",tema.AZUL),("Pendente",tema.LARANJA),("Sem composição",tema.ERRO)):
            ctk.CTkLabel(legenda,text="● "+texto,text_color=cor,font=ctk.CTkFont(size=10,weight="bold")).pack(side="left",padx=7,pady=4)
        self.t_itens=self._tree(self.conteudo,("Nome","Unidade","Categoria","Validade","Valor unitário","Custo/g ou ml","Saldo","Mínimo","Fonte nutricional","Situação"),(150,60,115,90,100,100,65,65,120,70),12)
        self.t_itens.tag_configure("nutri_tbca",background=tema.cor_atual(tema.VERDE_CLARO),foreground=tema.cor_atual(tema.TEXTO))
        self.t_itens.tag_configure("nutri_rotulo",background=tema.cor_atual(tema.AZUL_CLARO),foreground=tema.cor_atual(tema.TEXTO))
        self.t_itens.tag_configure("nutri_pendente",background=tema.cor_atual(tema.LARANJA_CLARO),foreground=tema.cor_atual(tema.LARANJA_TEXTO))
        self.t_itens.tag_configure("nutri_sem",background=tema.cor_atual(tema.ERRO_CLARO),foreground=tema.cor_atual(tema.TEXTO))
        self._carregar_itens()
        self.t_itens.bind("<<TreeviewSelect>>",self._selecionar_item)
    @staticmethod
    def _custo_base_item(i):
        preco=i.get("valor_unitario")
        if preco is None:return "—"
        unidade=str(i.get("unidade") or "").strip().lower()
        if unidade in ("g","ml"):divisor=1
        elif unidade in ("kg","l"):divisor=1000
        elif unidade=="mg":divisor=0.001
        elif unidade=="un" and i.get("embalagem_qtd") and i.get("embalagem_un"):
            conteudo=float(i["embalagem_qtd"]);u=str(i["embalagem_un"]).lower()
            divisor=conteudo*(1000 if u in ("kg","l") else 0.001 if u=="mg" else 1)
        else:return "—"
        return _br(float(preco)/divisor).replace("R$ ","R$ ")+("/g" if unidade in ("g","kg","mg") or (unidade=="un" and str(i.get("embalagem_un") or "").lower() in ("g","kg","mg")) else "/ml")

    @staticmethod
    def _estado_nutricional_item(item):
        if item.get("tbca_id"):
            return "TBCA","nutri_tbca"
        if item.get("tem_rotulo_nutricional"):
            return "Rótulo","nutri_rotulo"
        if not bool(item.get("tbca_vinculo_definido")):
            return "Pendente","nutri_pendente"
        return "Sem composição","nutri_sem"

    @perf_monitor.medir_funcao()
    def _carregar_itens(self):
        todos = adb.listar_itens(self.db, False, termo=self.e_busca.get() or None)
        categoria = self.cb_filtro_categoria.get()
        filtro = self.cb_filtro_nutricao.get() if hasattr(self, "cb_filtro_nutricao") else "Todos os estados"
        filtrados = []
        for item in todos:
            if categoria != "Todas as categorias" and item["categoria"] != categoria:
                continue
            estado, _tag = self._estado_nutricional_item(item)
            if filtro == "Não vinculados à TBCA" and item.get("tbca_id"):
                continue
            if filtro == "Aguardando decisão TBCA" and estado != "Pendente":
                continue
            if filtro == "Vinculados à TBCA" and estado != "TBCA":
                continue
            if filtro == "Com rótulo nutricional" and estado != "Rótulo":
                continue
            if filtro == "Sem composição nutricional" and estado != "Sem composição":
                continue
            if filtro == "Preparações prontas" and item.get("tipo_item") != "preparacao_pronta":
                continue
            filtrados.append(item)

        # Reaproveita as linhas atuais durante pesquisa e filtros, em vez de
        # apagar e reconstruir toda a Treeview a cada alteração do texto.
        ids_anteriores = list(self.t_itens.get_children())
        ids_existentes = set(ids_anteriores)
        selecao_anterior = tuple(self.t_itens.selection())
        ids_desejados = []
        self.itens = filtrados
        for item in self.itens:
            fonte, tag = self._estado_nutricional_item(item)
            iid = str(item["id_item"])
            valores = (
                item["nome"], item["unidade"], item["categoria"], tema.data_para_br(item.get("validade")) or "—",
                _br(item["valor_unitario"]), self._custo_base_item(item), _num(item["saldo"]),
                _num(item["estoque_minimo"]), fonte, "Ativo" if item["ativo"] else "Inativo",
            )
            ids_desejados.append(iid)
            if iid in ids_existentes:
                self.t_itens.item(iid, values=valores, tags=(tag,))
            else:
                self.t_itens.insert("", "end", iid=iid, values=valores, tags=(tag,))

        conjunto_desejado = set(ids_desejados)
        removidos = [iid for iid in ids_anteriores if iid not in conjunto_desejado]
        if removidos:
            self.t_itens.delete(*removidos)
        if list(self.t_itens.get_children()) != ids_desejados:
            for indice, iid in enumerate(ids_desejados):
                self.t_itens.move(iid, "", indice)

        selecao_valida = [iid for iid in selecao_anterior if iid in conjunto_desejado]
        if selecao_valida:
            self.t_itens.selection_set(*selecao_valida)
        elif selecao_anterior:
            self.t_itens.selection_remove(*selecao_anterior)

    def _selecionar_item(self,_=None):
        sel=self.t_itens.selection()
        if not sel:return
        i=next(x for x in self.itens if x["id_item"]==int(sel[0]));self.item_atual=i["id_item"]
        _set(self.e_nome,i["nome"]);_set(self.e_un,i["unidade"]);self.cb_cat.set(i["categoria"]);_set(self.e_preco,i["valor_unitario"]);_set(self.e_min,i["estoque_minimo"]);_set(self.e_emb_qtd,i.get("embalagem_qtd"));self.cb_emb_un.set(i.get("embalagem_un") or "g");_set(self.e_obs,i["observacao"]);_set(self.e_validade,tema.data_para_br(i.get("validade")))
        self.cb_tipo_item.set("Preparação pronta" if i.get("tipo_item")=="preparacao_pronta" else "Insumo")
        self.tbca_id_item=i.get("tbca_id")
        self.tbca_vinculo_definido=bool(i.get("tbca_vinculo_definido", 0))
        self._atualizar_rotulo_tbca()
        self._atualizar_rotulo_embalagem()
    def _limpar_item(self):
        self.item_atual=None
        for e in (self.e_nome,self.e_un,self.e_preco,self.e_min,self.e_emb_qtd,self.e_obs,self.e_validade):_set(e,"")
        self.cb_cat.set(adb.CATEGORIAS[0]);self.cb_tipo_item.set("Insumo")
        self.tbca_id_item=None;self.tbca_vinculo_definido=False;self._atualizar_rotulo_tbca()
        if hasattr(self,"lbl_rotulo"):self.lbl_rotulo.configure(text="Sem tabela nutricional própria")
        self.t_itens.selection_remove(self.t_itens.selection())
    def _atualizar_rotulo_tbca(self):
        if not hasattr(self, "lbl_tbca_item"):
            return
        if not self.tbca_id_item:
            rotulo=adb.obter_composicao_embalagem(self.db,self.item_atual) if self.item_atual else None
            if rotulo:
                self.lbl_tbca_item.configure(text="Sem correspondência TBCA — usando rótulo",text_color=tema.AZUL)
            elif self.tbca_vinculo_definido:
                self.lbl_tbca_item.configure(text="Sem correspondência TBCA definida",text_color=tema.ERRO)
            else:
                self.lbl_tbca_item.configure(text="Vínculo TBCA pendente",text_color=tema.LARANJA)
            return
        try:
            self._garantir_tbca()
            codigo = str(self.tbca_id_item)
            if codigo not in self._tbca_nome_cache:
                alimentos = gadb.buscar_alimentos_tbca_resumo(self.db, codigo, limite=1)
                self._tbca_nome_cache[codigo] = (
                    alimentos[0]["alimento"] if alimentos else "descrição não encontrada"
                )
            nome = self._tbca_nome_cache[codigo]
            self.lbl_tbca_item.configure(text=f"{codigo} — {nome}", text_color=VERDE)
        except Exception:
            self.lbl_tbca_item.configure(text=f"TBCA {self.tbca_id_item}", text_color=VERDE)

    def _limpar_vinculo_tbca(self):
        self.tbca_id_item = None
        self.tbca_vinculo_definido = True
        self._atualizar_rotulo_tbca()
        self._carregar_itens()

    def _atualizar_rotulo_embalagem(self):
        if not hasattr(self,"lbl_rotulo"):
            return
        composicao=adb.obter_composicao_embalagem(self.db,self.item_atual) if self.item_atual else None
        if composicao:
            self.lbl_rotulo.configure(
                text=f"Rótulo cadastrado · porção {composicao['porcao_qtd']:g} {composicao['porcao_un']}",
                text_color=tema.AZUL)
        else:
            self.lbl_rotulo.configure(text="Sem tabela nutricional própria",text_color=CINZA)

    def _editar_composicao_embalagem(self):
        if not self.item_atual:
            messagebox.showinfo("Tabela nutricional","Salve e selecione o item antes de cadastrar a tabela da embalagem.",parent=self.app)
            return
        atual=adb.obter_composicao_embalagem(self.db,self.item_atual) or {}
        janela=ctk.CTkToplevel(self.app)
        janela.title("Tabela nutricional da embalagem")
        janela.geometry("640x650")
        janela.minsize(560,560)
        janela.transient(self.app);janela.grab_set()
        ctk.CTkLabel(janela,text="Composição nutricional declarada na embalagem",
                     font=ctk.CTkFont(size=18,weight="bold"),text_color=VERDE).pack(anchor="w",padx=16,pady=(14,3))
        ctk.CTkLabel(janela,text="Digite os valores exatamente como aparecem no rótulo, por porção. Não converta para 100 g ou 100 mL.",
                     text_color=CINZA,wraplength=590,justify="left").pack(anchor="w",padx=16,pady=(0,10))
        corpo=ctk.CTkScrollableFrame(janela,fg_color=tema.FUNDO)
        corpo.pack(fill="both",expand=True,padx=14,pady=4)
        campos={}
        def entrada(rotulo,chave,valor="",linha=0,coluna=0):
            ctk.CTkLabel(corpo,text=rotulo).grid(row=linha,column=coluna*2,sticky="w",padx=7,pady=6)
            campo=ctk.CTkEntry(corpo,width=115,placeholder_text="—")
            campo.grid(row=linha,column=coluna*2+1,sticky="ew",padx=7,pady=6)
            if valor is not None and valor!="":campo.insert(0,str(valor))
            campos[chave]=campo
        ctk.CTkLabel(corpo,text="Marca / fabricante").grid(row=0,column=0,sticky="w",padx=7,pady=6)
        marca=ctk.CTkEntry(corpo,width=220,placeholder_text="Opcional")
        marca.grid(row=0,column=1,columnspan=3,sticky="ew",padx=7,pady=6)
        marca.insert(0,str(atual.get("marca") or ""))
        ctk.CTkLabel(corpo,text="Fonte").grid(row=1,column=0,sticky="w",padx=7,pady=6)
        fonte=ctk.CTkEntry(corpo,width=220)
        fonte.grid(row=1,column=1,columnspan=3,sticky="ew",padx=7,pady=6)
        fonte.insert(0,str(atual.get("fonte") or "Rótulo da embalagem"))
        ctk.CTkLabel(corpo,text="Porção de referência").grid(row=2,column=0,sticky="w",padx=7,pady=6)
        porcao=ctk.CTkEntry(corpo,width=110,placeholder_text="Ex.: 30")
        porcao.grid(row=2,column=1,sticky="ew",padx=7,pady=6)
        porcao.insert(0,str(atual.get("porcao_qtd") or ""))
        unidade=ctk.CTkComboBox(corpo,values=["g","ml"],width=90)
        unidade.grid(row=2,column=2,columnspan=2,sticky="w",padx=7,pady=6)
        unidade.set(atual.get("porcao_un") or "g")
        nutrientes_rotulo=[
            ("Energia (kcal)","kcal"),("Carboidratos (g)","carboidrato"),
            ("Proteínas (g)","proteina"),("Gorduras totais (g)","lipidio"),
            ("Gorduras saturadas (g)","saturados"),("Gorduras trans (g)","trans"),
            ("Fibras alimentares (g)","fibra"),("Sódio (mg)","sodio"),
        ]
        for indice,(titulo,chave) in enumerate(nutrientes_rotulo):
            valor=atual.get(chave)
            entrada(titulo,chave,valor,3+indice//2,indice%2)
        for coluna in range(4):corpo.grid_columnconfigure(coluna,weight=1)
        def salvar_rotulo():
            try:
                nutrientes={chave:campo.get().strip() or None for chave,campo in campos.items()}
                adb.salvar_composicao_embalagem(
                    self.db,self.item_atual,porcao.get(),unidade.get(),nutrientes,
                    marca=marca.get(),fonte=fonte.get())
                self._atualizar_rotulo_embalagem()
                self._atualizar_rotulo_tbca()
                self._carregar_itens()
                janela.destroy()
                messagebox.showinfo("Tabela nutricional","Dados do rótulo salvos. A ficha técnica poderá utilizar essa composição quando não houver vínculo TBCA.",parent=self.app)
            except Exception as exc:
                messagebox.showwarning("Tabela nutricional",str(exc),parent=janela)
        def remover_rotulo():
            if adb.remover_composicao_embalagem(self.db,self.item_atual):
                self._atualizar_rotulo_embalagem();self._atualizar_rotulo_tbca();self._carregar_itens()
            janela.destroy()
        rodape=ctk.CTkFrame(janela,fg_color="transparent")
        rodape.pack(fill="x",padx=14,pady=12)
        ctk.CTkButton(rodape,text="Remover tabela",command=remover_rotulo,
                      fg_color=tema.ERRO_HOVER,hover_color=tema.ERRO).pack(side="left")
        ctk.CTkButton(rodape,text="Salvar tabela",command=salvar_rotulo).pack(side="right",padx=4)
        ctk.CTkButton(rodape,text="Cancelar",command=janela.destroy,fg_color=CINZA).pack(side="right",padx=4)

    def _selecionar_tbca_item(self):
        try:
            gadb.inicializar(self.db)
            total = gadb.contar_alimentos(self.db)
            if not total:
                messagebox.showwarning("TBCA", "Importe primeiro a planilha TBCA na Gestão Alimentar.")
                return
        except Exception as exc:
            messagebox.showwarning("TBCA", str(exc))
            return
        janela = ctk.CTkToplevel(self.app)
        janela.title("Vincular ingrediente da TBCA")
        janela.geometry("820x520")
        janela.transient(self.app)
        janela.grab_set()
        ctk.CTkLabel(janela, text="Pesquise pelo início do nome do alimento ou informe o código TBCA.").pack(anchor="w", padx=12, pady=(12, 4))
        barra = ctk.CTkFrame(janela, fg_color="transparent")
        barra.pack(fill="x", padx=10, pady=4)
        busca = ctk.CTkEntry(barra, placeholder_text="Ex.: arroz, feijão, frango ou código TBCA", width=480)
        busca.pack(side="left", padx=3)
        status = ctk.CTkLabel(janela, text=f"{total} alimentos na base local", text_color=CINZA)
        status.pack(anchor="w", padx=12, pady=(0, 4))
        quadro = ctk.CTkFrame(janela)
        quadro.pack(fill="both", expand=True, padx=10, pady=5)
        tree = ttk.Treeview(quadro, columns=("codigo", "alimento", "kcal", "proteina"), show="headings", height=14)
        for col, titulo, largura in (("codigo", "Código TBCA", 110), ("alimento", "Alimento", 430),
                                     ("kcal", "kcal/100g", 100), ("proteina", "PTN/100g", 100)):
            tree.heading(col, text=titulo)
            tree.column(col, width=largura, anchor="w" if col == "alimento" else "center")
        sy = ttk.Scrollbar(quadro, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=sy.set)
        tree.pack(side="left", fill="both", expand=True, padx=4, pady=4)
        sy.pack(side="right", fill="y")
        encontrados = {}

        def pesquisar():
            termo = busca.get().strip()
            if not termo:
                status.configure(text="Digite um nome ou código para pesquisar.")
                return
            try:
                rows = gadb.listar_alimentos(self.db, termo, limite=250)
                encontrados.clear()
                tree.delete(*tree.get_children())
                for alimento in rows:
                    codigo = str(alimento["id_tbca"])
                    encontrados[codigo] = alimento
                    tree.insert("", "end", iid=codigo, values=(codigo, alimento["alimento"],
                        _num(alimento.get("kcal")), _num(alimento.get("proteina"))))
                status.configure(text=f"{len(rows)} resultado(s) — base com {total} alimentos")
            except Exception as exc:
                messagebox.showwarning("Pesquisa TBCA", str(exc), parent=janela)

        def vincular(_event=None):
            selecionados = tree.selection()
            if not selecionados:
                messagebox.showinfo("TBCA", "Selecione um alimento.", parent=janela)
                return
            alimento = encontrados.get(str(selecionados[0]))
            if not alimento:
                return
            self.tbca_id_item = str(alimento["id_tbca"])
            self.tbca_vinculo_definido = True
            self._atualizar_rotulo_tbca()
            janela.destroy()

        busca.bind("<Return>", lambda _e: pesquisar())
        tree.bind("<Double-1>", vincular)
        ctk.CTkButton(barra, text="Pesquisar", command=pesquisar, width=110).pack(side="left", padx=4)
        rodape = ctk.CTkFrame(janela, fg_color="transparent")
        rodape.pack(fill="x", padx=10, pady=(4, 10))
        ctk.CTkButton(rodape, text="Vincular selecionado", command=vincular).pack(side="right", padx=4)
        ctk.CTkButton(rodape, text="Cancelar", command=janela.destroy, fg_color=tema.SUAVE).pack(side="right", padx=4)
        busca.focus_set()

    def _salvar_item(self):
        try:
            d={"id_item":self.item_atual,"nome":self.e_nome.get(),"unidade":self.e_un.get(),"categoria":self.cb_cat.get(),"tipo_item":"preparacao_pronta" if self.cb_tipo_item.get().startswith("Preparação") else "insumo","valor_unitario":self.e_preco.get(),"estoque_minimo":self.e_min.get(),"embalagem_qtd":self.e_emb_qtd.get(),"embalagem_un":self.cb_emb_un.get(),"observacao":self.e_obs.get(),"validade":self.e_validade.get(),"tbca_id":self.tbca_id_item,"tbca_vinculo_definido":self.tbca_vinculo_definido}
            self.item_atual=adb.salvar_item(self.db,d);self._carregar_itens();self._atualizar_combos();self._atualizar_rotulo_embalagem();messagebox.showinfo("Almoxarifado","Item salvo. Para refletir o vínculo TBCA na Gestão Alimentar e no mobile, use 'Sincronizar catálogo mobile'.")
        except Exception as e:messagebox.showwarning("Item",str(e))
    def _sincronizar_catalogo_mobile(self):
        api = self._sessao_api_mobile()
        if not api:
            self._solicitar_login_http(
                ao_conectar=lambda *_: self._sincronizar_catalogo_mobile(),
                titulo="Sincronizar catálogo mobile",
            )
            return

        geracao_origem = self._geracao_pagina

        def sucesso(resultado):
            if geracao_origem != self._geracao_pagina:
                return
            self._carregar_itens()
            self._atualizar_combos()
            resumo = (
                "Produtos sincronizados: %d\n"
                "Novos no servidor: %d\n"
                "Atualizados: %d\n"
                "Espelho da Gestão Alimentar: %d"
            ) % (
                resultado["sincronizados"], resultado["criados"],
                resultado["atualizados"], resultado["produtos_espelhados"],
            )
            if resultado["erros"]:
                resumo += "\n\nItens para revisão:\n" + "\n".join(
                    "#%s: %s" % (item["id_item"], item["erro"])
                    for item in resultado["erros"]
                )
                messagebox.showwarning("Sincronização do catálogo", resumo)
            else:
                messagebox.showinfo("Sincronização do catálogo", resumo)

        return ui_workers.executar_em_segundo_plano(
            self.app,
            lambda: sincronizar_catalogo_almox_http(self.db, api),
            ao_sucesso=sucesso,
            ao_erro=lambda exc: (
                messagebox.showwarning(
                    "Sincronização do catálogo", str(exc), parent=self.app
                )
                if geracao_origem == self._geracao_pagina
                else None
            ),
            nome="almox-catalogo-http",
        )

    def _importar_classificacao_mobile(self):
        api = self._sessao_api_mobile()
        if not api:
            self._solicitar_login_http(
                ao_conectar=lambda *_: self._importar_classificacao_mobile(),
                titulo="Importar classificação do Mobile",
            )
            return

        geracao_origem = self._geracao_pagina

        def sucesso(resultado):
            if geracao_origem != self._geracao_pagina:
                return
            self._carregar_itens()
            self._atualizar_combos()
            messagebox.showinfo(
                "Classificação do mobile",
                "Itens atualizados: %d\n"
                "Vínculos sem produto no servidor: %d\n\n"
                "Categorias padrão e validades vazias não apagam dados já cadastrados no desktop."
                % (resultado["atualizados"], resultado["sem_vinculo"]),
            )

        return ui_workers.executar_em_segundo_plano(
            self.app,
            lambda: importar_classificacao_almox_http(self.db, api),
            ao_sucesso=sucesso,
            ao_erro=lambda exc: (
                messagebox.showwarning(
                    "Classificação do mobile", str(exc), parent=self.app
                )
                if geracao_origem == self._geracao_pagina
                else None
            ),
            nome="almox-classificacao-http",
        )

    def _alternar_item(self):
        if not self.item_atual:messagebox.showinfo("Item","Selecione um item.");return
        i=adb.obter_item(self.db,self.item_atual);adb.alterar_item_ativo(self.db,self.item_atual,not i["ativo"]);self._carregar_itens()
    def _precos(self):
        if not self.item_atual:return
        linhas=adb.historico_precos(self.db,self.item_atual)
        messagebox.showinfo("Histórico de preços","\n".join(f"{x['registrado_em']} — {_br(x['valor_unitario'])} ({x['origem']})" for x in linhas) or "Sem histórico.")
    def _atualizar_combos(self):
        """Atualiza apenas controles ainda vivos; atributos antigos podem apontar para widgets destruídos."""
        self.itens = adb.listar_itens(self.db, True)
        valores = [
            f"{x['id_item']} — {x['nome']} ({x['unidade']})"
            for x in self.itens
        ]
        for atributo in ("cb_mov_item", "cb_prog_item", "cb_rep_item"):
            widget = getattr(self, atributo, None)
            if self._widget_disponivel(widget):
                try:
                    widget.configure(values=valores)
                except Exception:
                    # A guia pode ter sido destruída entre a consulta e o configure.
                    continue
        if self._widget_ativo("e_mov_busca") and self._widget_ativo("cb_mov_item"):
            self._filtrar_itens_movimento()
    def _sincronizar_pedidos_http(self, silencioso=False):
        """Envia pedidos e recebimentos locais sem bloquear a interface."""
        if self._pedidos_http_em_andamento:
            return
        api=self._sessao_api_mobile()
        if not api:
            if not silencioso:
                self._solicitar_login_http(
                    ao_conectar=lambda *_: self._sincronizar_pedidos_http(silencioso=silencioso),
                    titulo="Sincronizar pedidos e recebimentos",
                )
            return
        self._pedidos_http_em_andamento=True
        if hasattr(self,"lbl_rep_http"):
            self.lbl_rep_http.configure(text="Sincronizando catálogo, pedidos e recebimentos via API HTTP…")

        def trabalho():
            return sincronizar_pedidos_almox_http(self.db,api)

        geracao_origem = self._geracao_pagina

        def sucesso(resultado):
            if (
                geracao_origem != self._geracao_pagina
                or self.pagina != "Reposição"
                or not self._widget_ativo("t_rep")
                or not self._widget_ativo("lbl_rep_http")
            ):
                return
            self._carregar_reposicoes()
            erros=resultado.get("erros") or []
            conflitos=resultado.get("conflitos") or []
            texto=(
                "Pedidos criados: %d · recebimentos confirmados: %d · pendentes: %d"
                % (
                    int(resultado.get("pedidos_criados") or 0),
                    int(resultado.get("recebimentos_confirmados") or 0),
                    int(resultado.get("pendentes") or 0),
                )
            )
            if conflitos:
                texto+=" · conflitos: %d" % len(conflitos)
            if erros:
                texto+=" · erros: %d" % len(erros)
            self.lbl_rep_http.configure(
                text=texto,
                text_color=tema.LARANJA_TEXTO if erros or conflitos else tema.VERDE,
            )
            if not silencioso and (erros or conflitos):
                detalhes=(conflitos+erros)[:8]
                messagebox.showwarning(
                    "Sincronização de pedidos",
                    texto+"\\n\\n"+"\\n".join(
                        "Pedido #%s: %s" % (item.get("id_pedido"),item.get("erro",""))
                        for item in detalhes
                    ),
                    parent=self.app,
                )
            elif not silencioso:
                messagebox.showinfo("Sincronização de pedidos",texto,parent=self.app)

        def erro(exc):
            guia_ativa = (
                geracao_origem == self._geracao_pagina
                and self.pagina == "Reposição"
            )
            if guia_ativa and self._widget_ativo("lbl_rep_http"):
                self.lbl_rep_http.configure(
                    text="Falha na sincronização HTTP. Os pedidos continuam salvos localmente: %s" % exc,
                    text_color=tema.LARANJA_TEXTO,
                )
            if not silencioso and guia_ativa:
                messagebox.showwarning("Sincronização de pedidos",str(exc),parent=self.app)

        def finalizar():
            self._pedidos_http_em_andamento=False

        return ui_workers.executar_em_segundo_plano(
            self.app,trabalho,ao_sucesso=sucesso,ao_erro=erro,
            ao_finalizar=finalizar,nome="almox-pedidos-recebimentos-http",
        )

    def _reposicao(self):
        self._atualizar_combos()
        form=ctk.CTkFrame(self.conteudo,fg_color="transparent");form.pack(fill="x")
        self.cb_rep_item=ctk.CTkComboBox(form,values=[f"{x['id_item']} — {x['nome']} ({x['unidade']})" for x in self.itens],width=250)
        self.cb_rep_item.pack(side="left",padx=3)
        self.e_rep_qtd=ctk.CTkEntry(form,width=110,placeholder_text="Quantidade");self.e_rep_qtd.pack(side="left",padx=3)
        self.e_rep_fornecedor=ctk.CTkEntry(form,width=190,placeholder_text="Fornecedor (opcional)");self.e_rep_fornecedor.pack(side="left",padx=3)
        self.e_rep_solicitante=ctk.CTkEntry(form,width=160,placeholder_text="Solicitado por");self.e_rep_solicitante.pack(side="left",padx=3)
        ctk.CTkButton(form,text="Solicitar reposição",command=self._solicitar_reposicao).pack(side="left",padx=3)
        self.e_rep_obs=ctk.CTkEntry(self.conteudo,placeholder_text="Observação do pedido (opcional)")
        self.e_rep_obs.pack(fill="x",pady=4)
        ctk.CTkLabel(self.conteudo,text="Pedidos: selecione um pedido pendente e registre o recebimento para atualizar o saldo").pack(anchor="w",pady=(8,2))
        self.t_rep= self._tree(self.conteudo,("Item","Qtd. pedida","Qtd. recebida","Custo total","Solicitado em","Solicitante","Fornecedor","Estado","Recebido em","Sincronização"),(145,80,85,95,95,105,120,75,95,135),8)
        bar=ctk.CTkFrame(self.conteudo,fg_color="transparent");bar.pack(fill="x")
        ctk.CTkButton(bar,text="Registrar recebimento",command=self._receber_reposicao).pack(side="left",padx=3)
        ctk.CTkButton(bar,text="Sincronizar pedidos/recebimentos HTTP",command=self._sincronizar_pedidos_http).pack(side="left",padx=3)
        ctk.CTkButton(bar,text="Atualizar",command=self._carregar_reposicoes).pack(side="left",padx=3)
        self.lbl_rep_http=ctk.CTkLabel(self.conteudo,text="Os pedidos permanecem locais até haver uma sessão Administrador HTTP.",anchor="w",text_color=tema.SUAVE)
        self.lbl_rep_http.pack(fill="x",padx=4,pady=(2,4))
        ctk.CTkLabel(self.conteudo,text="Prazo médio por insumo — somente pedidos efetivamente recebidos").pack(anchor="w",pady=(10,2))
        self.t_prazos=self._tree(self.conteudo,("Item","Pedidos recebidos","Prazo médio (dias)","Menor","Maior","Pendentes"),(180,130,140,90,90,100),6)
        self._carregar_reposicoes()

    def _solicitar_reposicao(self):
        try:
            iid=int(self.cb_rep_item.get().split("—",1)[0].strip())
            arep.solicitar(self.db,iid,self.e_rep_qtd.get(),solicitado_por=self.e_rep_solicitante.get(),
                           fornecedor=self.e_rep_fornecedor.get(),observacao=self.e_rep_obs.get())
            _set(self.e_rep_qtd,"");_set(self.e_rep_obs,"")
            self._carregar_reposicoes()
            if self._sessao_api_mobile():
                self._sincronizar_pedidos_http(silencioso=True)
                mensagem="Pedido salvo localmente; sincronização HTTP iniciada. O saldo só muda no recebimento."
            else:
                mensagem="Pedido registrado localmente. O saldo só será atualizado no recebimento; conecte Administrador HTTP para sincronizar."
            messagebox.showinfo("Reposição",mensagem,parent=self.app)
        except Exception as e:messagebox.showwarning("Reposição",str(e))

    def _carregar_reposicoes(self):
        if not self._widget_ativo("t_rep") or not self._widget_ativo("t_prazos"):
            return
        pedidos=arep.listar(self.db)
        try:
            estados_http=status_pedidos_almox_http(self.db)
        except Exception:
            estados_http={}
        rotulos_http={
            "pedido_confirmado":"Pedido no servidor",
            "recebimento_confirmado":"Recebido no servidor",
            "pendente":"Pendente de envio",
            "conflito":"Conflito para revisão",
            "rejeitada":"Envio recusado",
        }
        self.t_rep.delete(*self.t_rep.get_children())
        for p in pedidos:
            estado_http=estados_http.get(int(p["id_pedido"])) or {}
            sincronizacao=rotulos_http.get(estado_http.get("status"),"Não enviado")
            if p["status"]=="cancelado" and not estado_http:
                sincronizacao="Cancelado local"
            self.t_rep.insert("","end",iid=str(p["id_pedido"]),values=(
                p["item"],_num(p["quantidade"]),_num(p.get("quantidade_recebida")) if p.get("quantidade_recebida") is not None else "—",
                _br(p.get("custo_total_recebido")) if p.get("custo_total_recebido") is not None else "—",
                tema.data_hora_para_br(p["solicitado_em"]),p["solicitado_por"] or "—",
                p["fornecedor"] or "—",p["status"],tema.data_hora_para_br(p.get("recebido_em")) or "—",sincronizacao))
        self.t_prazos.delete(*self.t_prazos.get_children())
        for p in arep.prazos_medios(self.db):
            medio="—" if p["prazo_medio_dias"] is None else _num(p["prazo_medio_dias"])
            self.t_prazos.insert("","end",values=(p["nome"],p["pedidos_recebidos"],medio,
                "—" if p["menor_prazo_dias"] is None else _num(p["menor_prazo_dias"]),
                "—" if p["maior_prazo_dias"] is None else _num(p["maior_prazo_dias"]),p["pedidos_pendentes"]))

    def _receber_reposicao(self):
        sel=self.t_rep.selection()
        if not sel:
            messagebox.showinfo("Reposição","Selecione um pedido pendente.")
            return
        from tkinter import simpledialog
        nome=simpledialog.askstring("Recebimento","Nome de quem recebeu (opcional):")
        if nome is None:return
        try:
            pedido_id=int(sel[0])
            pedido=next((p for p in arep.listar(self.db) if p["id_pedido"]==pedido_id),None)
            if not pedido or pedido["status"]!="pendente":
                raise ValueError("Selecione um pedido pendente.")
            item=adb.obter_item(self.db,pedido["id_item"])
            lote=messagebox.askyesno(
                "Forma de informar o custo",
                "Deseja informar o CUSTO TOTAL de todas as unidades recebidas?\\n\\n"
                "Sim: informar custo total do lote e quantidade recebida.\\n"
                "Não: informar o preço por unidade."
            )
            if lote:
                qtd=simpledialog.askstring(
                    "Quantidade recebida",
                    f"Quantidade recebida de {item['nome']} ({item['unidade']}):",
                    initialvalue=str(pedido["quantidade"])
                )
                if qtd is None:return
                total=simpledialog.askstring(
                    "Custo total do lote",
                    "Informe o valor total pago por todo o lote (R$):"
                )
                if total is None:return
                arep.receber(self.db,pedido_id,recebido_por=nome,
                             quantidade_recebida=qtd,valor_total_compra=total)
            else:
                preco=simpledialog.askstring(
                    "Preço unitário",
                    f"Informe o preço por {item['unidade']} de {item['nome']} (R$):",
                    initialvalue="" if item.get("valor_unitario") is None else str(item["valor_unitario"])
                )
                if preco is None:return
                arep.receber(self.db,pedido_id,recebido_por=nome,valor_unitario=preco)
            self._carregar_reposicoes();self._atualizar_combos()
            if self._sessao_api_mobile():
                self._sincronizar_pedidos_http(silencioso=True)
                mensagem="Recebimento salvo no livro local. A sincronização HTTP do pedido e movimento foi iniciada."
            else:
                mensagem="Recebimento salvo localmente e entrada lançada no estoque. Conecte Administrador HTTP para transmitir ao servidor."
            messagebox.showinfo("Reposição",mensagem,parent=self.app)
        except Exception as e:messagebox.showwarning("Reposição",str(e))

    def _movimentos(self):
        self._atualizar_combos()
        guia=tema.cartao(self.conteudo,fg_color=tema.VERDE_CLARO,border_width=0,corner_radius=12)
        guia.pack(fill="x",pady=(0,8))
        ctk.CTkLabel(
            guia,
            text=("ENTRADA aumenta o saldo; CONSUMO registra a retirada para uma refeição; "
                  "PERDA registra descarte; AJUSTE corrige o saldo — descreva o motivo em Observação."),
            font=tema.fonte(11),text_color=tema.VERDE_ESC,
            justify="left",anchor="w",wraplength=1050
        ).pack(fill="x",padx=12,pady=9)
        f=ctk.CTkFrame(self.conteudo,fg_color="transparent");f.pack(fill="x")
        self.e_mov_busca=ctk.CTkEntry(f,placeholder_text="Buscar produto pelo nome...",width=200);self.e_mov_busca.pack(side="left",padx=3);self.e_mov_busca.bind("<KeyRelease>",lambda _e:self._filtrar_itens_movimento())
        self.cb_mov_item=ctk.CTkComboBox(f,values=[f"{x['id_item']} — {x['nome']} ({x['unidade']})" for x in self.itens],width=240);self.cb_mov_item.pack(side="left",padx=3)
        self.cb_tipo=ctk.CTkComboBox(f,values=["entrada","consumo","perda","ajuste_entrada","ajuste_saida"],width=150);self.cb_tipo.pack(side="left",padx=3);self.cb_tipo.set("entrada")
        self.e_mov_data=tema.CampoData(f,width=120,placeholder_text="DD/MM/AAAA");self.e_mov_data.pack(side="left",padx=3);_set(self.e_mov_data,tema.data_para_br(adb.hoje()))
        self.e_mov_qtd=ctk.CTkEntry(f,width=100,placeholder_text="Quantidade");self.e_mov_qtd.pack(side="left",padx=3)
        self.e_mov_preco=ctk.CTkEntry(f,width=140,placeholder_text="Preço unitário (R$)");self.e_mov_preco.pack(side="left",padx=3)
        g=ctk.CTkFrame(self.conteudo,fg_color="transparent");g.pack(fill="x")
        self.cb_mov_ref=ctk.CTkComboBox(g,values=["— sem refeição —"]+[v for _,v in adb.REFEICOES],width=180);self.cb_mov_ref.pack(side="left",padx=3);self.cb_mov_ref.set("— sem refeição —")
        self.e_mov_obs=ctk.CTkEntry(g,placeholder_text="Observação / documento de compra",width=260);self.e_mov_obs.pack(side="left",padx=3)
        self.e_mov_responsavel=ctk.CTkEntry(g,placeholder_text="Responsável pela retirada",width=210);self.e_mov_responsavel.pack(side="left",padx=3)
        ctk.CTkButton(g,text="Registrar movimento",command=self._registrar).pack(side="left",padx=3)
        self.t_mov=self._tree(self.conteudo,("Data","Item","Tipo","Quantidade","Preço unitário","Total","Refeição","Responsável","Observação"),(100,150,90,90,105,105,120,140,230),12)
        bar=ctk.CTkFrame(self.conteudo,fg_color="transparent");bar.pack(fill="x")
        ctk.CTkButton(bar,text="Estornar movimento selecionado",command=self._estornar,fg_color=tema.ERRO).pack(side="left",padx=4)
        ctk.CTkButton(
            bar,text="Sincronizar movimentos com servidor",
            command=self._sincronizar_movimentos_http,fg_color=tema.AZUL
        ).pack(side="left",padx=(8,4))
        self.e_relatorio_mes=ctk.CTkEntry(bar,width=105,placeholder_text="MM/AAAA");self.e_relatorio_mes.pack(side="left",padx=(16,3))
        _set(self.e_relatorio_mes,date.today().strftime("%m/%Y"))
        ctk.CTkButton(bar,text="Baixar PDF das retiradas do mês",command=self._exportar_retiradas_pdf,
                      fg_color=VERDE).pack(side="left",padx=4)
        self._carregar_movimentos()
    def _filtrar_itens_movimento(self):
        if not self._widget_ativo("e_mov_busca") or not self._widget_ativo("cb_mov_item"):
            return
        try:
            termo = self.e_mov_busca.get().strip()
            itens = adb.listar_itens(self.db, True, termo=termo or None)
            valores = [
                f"{x['id_item']} — {x['nome']} ({x['unidade']})"
                for x in itens
            ]
            self.cb_mov_item.configure(values=valores)
            if self.cb_mov_item.get() not in valores:
                self.cb_mov_item.set(valores[0] if valores else "")
        except Exception:
            # A troca rápida de guia pode destruir esses controles durante o filtro.
            return

    def _registrar(self):
        try:
            escolha=self.cb_mov_item.get();iid=int(escolha.split("—",1)[0].strip())
            tipo=self.cb_tipo.get();ref=next((k for k,v in adb.REFEICOES if v==self.cb_mov_ref.get()),None)
            responsavel=self.e_mov_responsavel.get().strip()
            if tipo in ("consumo","perda","ajuste_saida") and not responsavel:
                raise ValueError("Informe o responsável pela retirada para identificar a equipe.")
            adb.registrar_movimento(self.db,self.e_mov_data.get(),iid,tipo,self.e_mov_qtd.get(),
                self.e_mov_preco.get() or None,ref,self.e_mov_obs.get(),
                usuario=responsavel or None)
            self.e_mov_responsavel.delete(0,"end")
            self._carregar_movimentos();self._atualizar_combos();messagebox.showinfo("Estoque","Movimento registrado.")
        except Exception as e:messagebox.showwarning("Movimento",str(e))
    @perf_monitor.medir_funcao()
    def _carregar_movimentos(self):
        if not self._widget_ativo("t_mov"):
            return
        self.movs = adb.listar_movimentos(self.db)
        try:
            self.t_mov.delete(*self.t_mov.get_children())
            for x in self.movs:
                self.t_mov.insert(
                    "", "end", iid=str(x["id_movimento"]),
                    values=(
                        tema.data_para_br(x["data"]), x["item"], x["motivo"],
                        _num(x["quantidade"]), _br(x["valor_unitario"]),
                        _br(x["valor_total"]),
                        adb.REFEICOES_LABEL.get(x["refeicao"], "—"),
                        x.get("usuario") or "Não informado",
                        x.get("observacao") or "—",
                    ),
                )
        except Exception:
            # Se a aba foi substituída, não tentar escrever na Treeview antiga.
            return
    def _sincronizar_movimentos_http(self):
        """Replica o livro local ao servidor sem alterar movimentos já registrados."""
        api = self._sessao_api_mobile()
        if not api:
            self._solicitar_login_http(
                ao_conectar=lambda *_: self._sincronizar_movimentos_http(),
                titulo="Sincronizar movimentos do Almoxarifado",
            )
            return

        from mobile.desktop_http_almox_movements import (
            sincronizar_movimentos_almox_http,
        )

        geracao_origem = self._geracao_pagina

        def sucesso(resultado):
            if (
                geracao_origem != self._geracao_pagina
                or self.pagina != "Movimentações"
                or not self._widget_ativo("t_mov")
            ):
                return
            self._carregar_movimentos()
            self._atualizar_combos()
            mensagem = (
                "Movimentos confirmados no servidor: %d\n"
                "Pendentes: %d"
                % (resultado.get("sincronizados", 0), resultado.get("pendentes", 0))
            )
            conflitos = resultado.get("conflitos") or []
            erros = resultado.get("erros") or []
            if conflitos:
                mensagem += "\n\nConflitos de saldo — nenhum desses movimentos foi aplicado:"
                mensagem += "\n" + "\n".join(
                    "#%s: %s" % (item.get("id_movimento"), item.get("erro"))
                    for item in conflitos[:8]
                )
            if erros:
                mensagem += "\n\nFalhas:"
                mensagem += "\n" + "\n".join(
                    "#%s: %s" % (item.get("id_movimento"), item.get("erro"))
                    for item in erros[:8]
                )
            if conflitos or erros:
                messagebox.showwarning(
                    "Sincronização do Almoxarifado", mensagem, parent=self.app
                )
            else:
                messagebox.showinfo(
                    "Sincronização do Almoxarifado", mensagem, parent=self.app
                )

        return ui_workers.executar_em_segundo_plano(
            self.app,
            lambda: sincronizar_movimentos_almox_http(self.db, api),
            ao_sucesso=sucesso,
            ao_erro=lambda exc: (
                messagebox.showwarning(
                    "Sincronização do Almoxarifado", str(exc), parent=self.app
                )
                if (
                    geracao_origem == self._geracao_pagina
                    and self.pagina == "Movimentações"
                    and self._widget_ativo("t_mov")
                )
                else None
            ),
            nome="almox-movimentos-http",
        )

    def _exportar_retiradas_pdf(self):
        import exportacoes
        mes = self.e_relatorio_mes.get().strip()
        try:
            if len(mes) != 7 or mes[2] != "/":
                raise ValueError("Informe o mês no formato MM/AAAA.")
            numero, ano = (int(x) for x in mes.split("/"))
            if ano < 2000 or numero < 1 or numero > 12:
                raise ValueError("Mês inválido. Use MM/AAAA.")
            nome = f"Retiradas_Almoxarifado_{ano:04d}-{numero:02d}.pdf"
            destino = exportacoes.gerar_exportacao(
                "Almoxarifado/Movimentações",
                nome,
                lambda temporario: aexp.exportar_relatorio_retiradas_pdf(
                    self.db, temporario, ano, numero
                ),
            )
            if messagebox.askyesno(
                "Relatório de retiradas",
                f"PDF salvo em Exportações:\n{destino}\n\nDeseja abri-lo agora?",
                parent=self.app,
            ):
                exportacoes.abrir_arquivo(destino)
            else:
                messagebox.showinfo(
                    "Relatório de retiradas",
                    f"PDF salvo em:\n{destino}",
                    parent=self.app,
                )
        except Exception as exc:
            messagebox.showerror(
                "Relatório de retiradas", str(exc), parent=self.app
            )

    def _estornar(self):
        sel=self.t_mov.selection()
        if not sel:messagebox.showinfo("Estorno","Selecione um movimento.");return
        from tkinter import simpledialog
        motivo=simpledialog.askstring("Estornar movimento","Justificativa do estorno:")
        if motivo is None:return
        try:adb.estornar_movimento(self.db,int(sel[0]),justificativa=motivo);self._carregar_movimentos();messagebox.showinfo("Estorno","Estorno registrado.")
        except Exception as e:messagebox.showwarning("Estorno",str(e))
