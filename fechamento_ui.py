# -*- coding: utf-8 -*-
"""Interface desktop de fechamento, exportação e histórico local."""
from datetime import date
from pathlib import Path
import threading
import tempfile
import customtkinter as ctk
from tkinter import messagebox
import fechamento_diario as diario
import fechamento_exportacao as exportacao
import fechamento_historico as historico
import tema
import exportacoes
import fechamento_fila as fila_arquivamento
import arquivamento_cliente as cliente_arquivamento
import arquivamento_credenciais as credenciais_arquivamento


class FechamentoUI:
    def __init__(self, app, caminho_banco, diretorio_historico):
        self.app = app
        self.banco = str(caminho_banco)
        self.raiz = Path(diretorio_historico)
        self.raiz.mkdir(parents=True, exist_ok=True)
        self.snapshot = None
        self.itens = []
        self.ids = []
        self.banco_fila = self.raiz / "fila_arquivamento.sqlite"
        self.spool_fila = self.raiz / "pacotes_pendentes"
        self.itens_fila = []
        self.ids_fila = []
        self._envio_em_andamento = False

    def _status(self, texto, erro=False):
        self.status.configure(text=texto, text_color=tema.LARANJA_TEXTO if erro else tema.VERDE_ESC)

    def _data(self):
        try:
            return tema.data_para_iso(self.data.get().strip())
        except ValueError:
            raise diario.ErroFechamento("Informe a data no formato DD/MM/AAAA.") from None

    def _id_selecionado(self):
        try:
            return self.itens[self.ids.index(self.combo.get())]
        except ValueError:
            raise historico.ErroHistorico("Selecione um fechamento original no histórico.") from None

    def _resumo(self, snapshot, titulo="Prévia do fechamento"):
        linhas = [titulo, "Data: " + tema.data_para_br(snapshot["data_competencia"]),
                  "ID: " + snapshot["fechamento_id"], "",
                  "Registros por seção:"]
        for secao, tabelas in sorted(snapshot["secoes"].items()):
            total = sum(len(registros) for registros in tabelas.values())
            linhas.append(f"• {secao}: {total} registro(s)")
            for tabela, registros in sorted(tabelas.items()):
                linhas.append(f"  - {tabela}: {len(registros)}")
        self.texto.configure(state="normal")
        self.texto.delete("1.0", "end")
        self.texto.insert("1.0", "\n".join(linhas))
        self.texto.configure(state="disabled")

    def _previa(self):
        try:
            self.snapshot = diario.criar_snapshot_diario(
                self.banco, self._data(), fuso="America/Recife"
            )
            self._resumo(self.snapshot)
            self._status("Prévia somente leitura. Nenhum dado operacional foi alterado.")
        except Exception as exc:
            self.snapshot = None
            self._status(str(exc), True)
            messagebox.showerror("Fechamento diário", str(exc), parent=self.app)

    def _atualizar_lista(self, selecionar=None):
        try:
            self.itens = historico.listar_fechamentos(self.raiz)
            self.ids = [item["fechamento_id"] for item in self.itens]
            self.combo.configure(values=self.ids or [""])
            self.combo.set(selecionar if selecionar in self.ids else (self.ids[0] if self.ids else ""))
            self._status(f"{len(self.itens)} fechamento(s) original(is) no histórico local.")
        except Exception as exc:
            self._status(str(exc), True)

    def _registrar(self):
        if self.snapshot is None:
            self._previa()
        if self.snapshot is None:
            return
        try:
            data_iso = self.snapshot["data_competencia"]
            if any(x["data_competencia"] == data_iso for x in historico.listar_fechamentos(self.raiz)):
                raise historico.ErroHistorico(
                    "Já existe fechamento original para esta data. Consulte o histórico ou registre uma retificação."
                )
            item = historico.registrar_fechamento(self.raiz, self.snapshot)
            self._atualizar_lista(item["fechamento_id"])
            self._status("Fechamento preservado localmente; ainda não enviado ao servidor hospitalar.")
            messagebox.showinfo(
                "Fechamento registrado",
                "O original foi preservado no histórico local. O servidor hospitalar ainda não recebeu os dados.",
                parent=self.app,
            )
        except Exception as exc:
            self._status(str(exc), True)
            messagebox.showerror("Não foi possível registrar", str(exc), parent=self.app)

    def _exportar(self):
        snapshot = self.snapshot
        try:
            if snapshot is None:
                item = self._id_selecionado()
                versoes = historico.listar_versoes(self.raiz, item["fechamento_id"])
                snapshot = historico.carregar_versao(
                    self.raiz, item["fechamento_id"], versoes[-1]["versao"]
                )
            # O pacote completo é gerado numa pasta temporária e publicado como
            # um ZIP estável na pasta central. O histórico local original segue
            # preservado, e o arquivo central substitui a exportação anterior
            # da mesma data somente depois de o pacote novo estar completo.
            with tempfile.TemporaryDirectory(prefix="nutrilab-fechamento-") as temporario:
                resultado = exportacao.exportar_pacote_fechamento(
                    snapshot, temporario
                )
                data_nome = snapshot["data_competencia"]
                # Disponibiliza cada componente individualmente para abertura
                # direta na Visão geral, além do ZIP íntegro do pacote.
                for arquivo in Path(resultado["diretorio"]).iterdir():
                    if arquivo.is_file():
                        nome_individual = "Fechamento_%s_%s" % (
                            data_nome, arquivo.name
                        )
                        exportacoes.registrar_exportacao(
                            "Fechamentos diários", nome_individual, arquivo
                        )
                nome = "Fechamento_Diario_%s.zip" % data_nome
                caminho = exportacoes.registrar_exportacao(
                    "Fechamentos diários", nome, resultado["arquivo_zip"]
                )
            caminho_pdf = exportacoes.destino_exportacao(
                "Fechamentos diários",
                "Fechamento_%s_Relatorio_Diario.pdf" % snapshot["data_competencia"],
            )
            self._status("Pacote documental local: " + str(caminho))
            if messagebox.askyesno(
                "Exportação concluída",
                "Pacote completo salvo em Exportações:\n" + str(caminho) +
                "\n\nOs arquivos PDF, XLSX, JSON, CSV e manifesto também foram salvos separadamente. "
                "Deseja abrir o relatório PDF agora?",
                parent=self.app,
            ):
                exportacoes.abrir_arquivo(caminho_pdf)
        except Exception as exc:
            self._status(str(exc), True)
            messagebox.showerror("Falha na exportação", str(exc), parent=self.app)

    def _consultar(self):
        try:
            item = self._id_selecionado()
            versoes = historico.listar_versoes(self.raiz, item["fechamento_id"])
            linhas = [f"Data: {tema.data_para_br(item['data_competencia'])}", f"Original: {item['fechamento_id']}", ""]
            for v in versoes:
                registrado_em = tema.data_hora_para_br(v.get("registrado_em"))
                linhas.extend([f"Versão {v['versao']} — {v['tipo']} — {registrado_em}"])
                if v.get("autor"):
                    linhas.append("Autor: " + v["autor"])
                if v.get("justificativa"):
                    linhas.append("Justificativa: " + v["justificativa"])
                linhas.extend(["SHA-256: " + v["sha256_conteudo"], ""])
            self.texto.configure(state="normal")
            self.texto.delete("1.0", "end")
            self.texto.insert("1.0", "\n".join(linhas))
            self.texto.configure(state="disabled")
            check = historico.verificar_historico(self.raiz, item["fechamento_id"])
            self._status(f"Histórico íntegro: {check['quantidade_versoes']} versão(ões).")
        except Exception as exc:
            self._status(str(exc), True)
            messagebox.showerror("Histórico", str(exc), parent=self.app)

    def _retificar(self):
        try:
            original = self._id_selecionado()
            data_iso = self._data()
            if data_iso != original["data_competencia"]:
                raise historico.ErroHistorico("A data deve ser a mesma do fechamento original.")
            autor = self.autor.get().strip()
            justificativa = self.justificativa.get("1.0", "end").strip()
            novo = diario.criar_snapshot_diario(self.banco, data_iso, fuso="America/Recife")
            resultado = historico.registrar_retificacao(
                self.raiz, original["fechamento_id"], novo,
                autor=autor, justificativa=justificativa
            )
            self.snapshot = novo
            self._resumo(novo, f"Retificação versão {resultado['versao']} registrada")
            self._status("Retificação local registrada. O original permanece intacto; servidor não recebeu a versão.")
            messagebox.showinfo(
                "Retificação registrada",
                f"Versão {resultado['versao']} criada. O original e versões anteriores foram preservados.",
                parent=self.app,
            )
        except Exception as exc:
            self._status(str(exc), True)
            messagebox.showerror("Não foi possível retificar", str(exc), parent=self.app)


    def _atualizar_fila_arquivamento(self):
        try:
            self.itens_fila = fila_arquivamento.listar_fila(self.banco_fila)
            self.ids_fila = [item["id"] for item in self.itens_fila]
            rotulos = [
                f'{tema.data_para_br(item["data_competencia"])} | v{item["versao"]} | {item["estado"]} | {item["id"][:8]}'
                for item in self.itens_fila
            ]
            self._rotulos_fila = dict(zip(rotulos, self.ids_fila))
            self.combo_fila.configure(values=rotulos or [""])
            self.combo_fila.set(rotulos[0] if rotulos else "")
            pendentes = sum(item["estado"] != "confirmado" for item in self.itens_fila)
            confirmados = len(self.itens_fila) - pendentes
            self._status(f"Fila institucional: {pendentes} pendente(s)/com falha; {confirmados} confirmado(s).")
        except Exception as exc:
            self._status(str(exc), True)

    def _enfileirar_versao_selecionada(self):
        try:
            original = self._id_selecionado()
            versoes = historico.listar_versoes(self.raiz, original["fechamento_id"])
            versao = versoes[-1]
            snapshot = historico.carregar_versao(
                self.raiz, original["fechamento_id"], versao["versao"]
            )
            diretorio_exportacoes = (
                self.raiz / "exportacoes" / f"versao_{versao['versao']}" / "manifesto_v2"
            )
            pacotes_existentes = list(diretorio_exportacoes.glob("*.zip")) if diretorio_exportacoes.exists() else []
            if pacotes_existentes:
                arquivo_zip = pacotes_existentes[0]
            else:
                pacote = exportacao.exportar_pacote_fechamento(
                    snapshot, diretorio_exportacoes,
                    versao_fechamento=versao["versao"],
                )
                arquivo_zip = pacote["arquivo_zip"]
            item = fila_arquivamento.enfileirar_pacote(
                self.banco_fila, self.spool_fila, arquivo_zip,
                versao=versao["versao"],
            )
            self._atualizar_fila_arquivamento()
            self._status(
                "Versão adicionada à fila local. Isso ainda não significa recebimento pelo hospital."
            )
            messagebox.showinfo(
                "Fila de arquivamento",
                "A versão foi validada e armazenada na fila local. "
                "O envio depende do endereço e da credencial institucional.",
                parent=self.app,
            )
        except Exception as exc:
            self._status(str(exc), True)
            messagebox.showerror("Não foi possível enfileirar", str(exc), parent=self.app)

    def _enviar_item_fila(self):
        if self._envio_em_andamento:
            return
        try:
            rotulo = self.combo_fila.get()
            item_id = getattr(self, "_rotulos_fila", {}).get(rotulo)
            if not item_id:
                raise fila_arquivamento.ErroFilaFechamento("Selecione um item da fila.")
            selecionado = next(
                (item for item in self.itens_fila if item["id"] == item_id), None
            )
            if not selecionado or selecionado["estado"] == "confirmado":
                raise fila_arquivamento.ErroFilaFechamento(
                    "O item selecionado já foi confirmado ou não está disponível para envio."
                )
            endpoint = self.endpoint_arquivamento.get().strip()
            token_digitado = self.token_arquivamento.get()
            if not endpoint:
                raise cliente_arquivamento.ErroClienteArquivamento(
                    "Informe o endereço da API institucional provisionado pelo hospital."
                )
            token = token_digitado.strip() or credenciais_arquivamento.obter_token(endpoint)
            if not token:
                raise cliente_arquivamento.ErroClienteArquivamento(
                    "Informe o token institucional ou salve-o previamente no Gerenciador de Credenciais do Windows."
                )
            self.token_arquivamento.delete(0, "end")
            self._envio_em_andamento = True
            self.botao_enviar.configure(state="disabled", text="Enviando...")
            self._status(
                "Transmitindo pacote ao servidor institucional. A interface permanece disponível."
            )

            def transmitir():
                resultado = None
                erro = None
                try:
                    resultado = cliente_arquivamento.enviar_fechamento(
                        self.banco_fila, item_id, endpoint, token, timeout=15
                    )
                except Exception as exc:
                    erro = str(exc)
                try:
                    self.app.after(0, lambda: self._finalizar_envio(resultado, erro))
                except Exception:
                    # A janela pode ter sido encerrada durante a transmissão.
                    pass

            threading.Thread(
                target=transmitir, name="nutrilab-arquivamento", daemon=True
            ).start()
        except Exception as exc:
            if hasattr(self, "token_arquivamento"):
                self.token_arquivamento.delete(0, "end")
            self._atualizar_fila_arquivamento()
            self._status(str(exc), True)
            messagebox.showerror("Envio não iniciado", str(exc), parent=self.app)

    def _salvar_token_arquivamento(self):
        token = self.token_arquivamento.get()
        endpoint = self.endpoint_arquivamento.get().strip()
        try:
            if not endpoint or not token.strip():
                raise credenciais_arquivamento.ErroCredencial(
                    "Informe o endereço institucional e o token antes de salvar."
                )
            credenciais_arquivamento.salvar_token(endpoint, token.strip())
            self.token_arquivamento.delete(0, "end")
            self._status("Token armazenado no Gerenciador de Credenciais do Windows.")
            messagebox.showinfo(
                "Credencial protegida",
                "O token foi salvo no Gerenciador de Credenciais do Windows para este endpoint. "
                "Ele não foi gravado nos arquivos do NutriLab.",
                parent=self.app,
            )
        except Exception as exc:
            self.token_arquivamento.delete(0, "end")
            self._status(str(exc), True)
            messagebox.showerror("Não foi possível salvar a credencial", str(exc), parent=self.app)

    def _remover_token_arquivamento(self):
        endpoint = self.endpoint_arquivamento.get().strip()
        try:
            if not endpoint:
                raise credenciais_arquivamento.ErroCredencial(
                    "Informe o mesmo endpoint usado ao salvar a credencial."
                )
            removido = credenciais_arquivamento.remover_token(endpoint)
            self._status(
                "Credencial removida do Gerenciador de Credenciais do Windows."
                if removido else "Não havia credencial salva para este endpoint."
            )
            messagebox.showinfo(
                "Credencial",
                "Credencial removida." if removido else "Nenhuma credencial salva para este endpoint.",
                parent=self.app,
            )
        except Exception as exc:
            self._status(str(exc), True)
            messagebox.showerror("Não foi possível remover a credencial", str(exc), parent=self.app)

    def _finalizar_envio(self, resultado, erro):
        self._envio_em_andamento = False
        self.botao_enviar.configure(state="normal", text="Enviar item selecionado")
        self._atualizar_fila_arquivamento()
        if erro:
            self._status(erro, True)
            messagebox.showerror("Envio não confirmado", erro, parent=self.app)
            return
        self._status(
            "Recebimento confirmado pelo servidor. ID: " + resultado["id_arquivamento"]
        )
        messagebox.showinfo(
            "Arquivamento confirmado",
            "O servidor validou o pacote e devolveu recibo correspondente ao SHA-256.\n"
            "ID institucional: " + resultado["id_arquivamento"],
            parent=self.app,
        )

    def mostrar(self):
        raiz = self.app.area_principal
        for widget in raiz.winfo_children():
            widget.destroy()
        pagina = ctk.CTkScrollableFrame(raiz, fg_color="transparent")
        pagina.pack(fill="both", expand=True, padx=14, pady=12)
        tema.cabecalho_pagina(
            pagina, "Fechamento diário",
            "Prévia, registro local imutável, exportação documental e retificações."
        ).pack(fill="x", padx=8, pady=(4, 12))

        card = tema.cartao(pagina, corner_radius=16)
        card.pack(fill="x", padx=8, pady=(0, 10))
        ctk.CTkLabel(card, text="1. Prévia e fechamento", font=tema.fonte(16, "bold"),
                     text_color=tema.VERDE_ESC).pack(anchor="w", padx=16, pady=(14, 6))
        linha = ctk.CTkFrame(card, fg_color="transparent")
        linha.pack(fill="x", padx=16, pady=(0, 12))
        ctk.CTkLabel(linha, text="Data (DD/MM/AAAA)").pack(side="left", padx=(0, 8))
        self.data = tema.CampoData(linha, width=145, placeholder_text="DD/MM/AAAA")
        self.data.pack(side="left", padx=(0, 8))
        self.data.insert(0, date.today().strftime("%d/%m/%Y"))
        tema.botao(linha, "Gerar prévia", self._previa, width=125).pack(side="left", padx=3)
        tema.botao(linha, "Registrar fechamento", self._registrar, variante="secundario", width=165).pack(side="left", padx=3)
        tema.botao(linha, "Exportar pacote", self._exportar, variante="secundario", width=140).pack(side="left", padx=3)

        card_hist = tema.cartao(pagina, corner_radius=16)
        card_hist.pack(fill="x", padx=8, pady=(0, 10))
        ctk.CTkLabel(card_hist, text="2. Histórico e retificações", font=tema.fonte(16, "bold"),
                     text_color=tema.VERDE_ESC).pack(anchor="w", padx=16, pady=(14, 6))
        linha_hist = ctk.CTkFrame(card_hist, fg_color="transparent")
        linha_hist.pack(fill="x", padx=16, pady=(0, 8))
        self.combo = ctk.CTkComboBox(linha_hist, width=360, values=[], state="readonly")
        self.combo.pack(side="left", padx=(0, 8))
        tema.botao(linha_hist, "Atualizar lista", self._atualizar_lista, variante="secundario", width=120).pack(side="left", padx=3)
        tema.botao(linha_hist, "Consultar versões", self._consultar, variante="secundario", width=145).pack(side="left", padx=3)
        ctk.CTkLabel(card_hist, text="Autor responsável pela retificação").pack(anchor="w", padx=16)
        self.autor = ctk.CTkEntry(card_hist, placeholder_text="Identificação da conta profissional")
        self.autor.pack(fill="x", padx=16, pady=(2, 6))
        ctk.CTkLabel(card_hist, text="Justificativa obrigatória").pack(anchor="w", padx=16)
        self.justificativa = ctk.CTkTextbox(card_hist, height=72, wrap="word")
        self.justificativa.pack(fill="x", padx=16, pady=(2, 8))
        tema.botao(card_hist, "Registrar retificação", self._retificar, variante="secundario", width=185).pack(anchor="w", padx=16, pady=(0, 14))


        card_envio = tema.cartao(pagina, corner_radius=16)
        card_envio.pack(fill="x", padx=8, pady=(0, 10))
        ctk.CTkLabel(
            card_envio, text="3. Arquivamento no servidor hospitalar",
            font=tema.fonte(16, "bold"), text_color=tema.VERDE_ESC
        ).pack(anchor="w", padx=16, pady=(14, 6))
        ctk.CTkLabel(
            card_envio,
            text="A fila é persistente e funciona offline. O token pode ser usado uma vez ou salvo no Gerenciador de Credenciais do Windows.",
            anchor="w", justify="left", wraplength=900
        ).pack(fill="x", padx=16, pady=(0, 8))
        linha_fila = ctk.CTkFrame(card_envio, fg_color="transparent")
        linha_fila.pack(fill="x", padx=16, pady=(0, 8))
        self.combo_fila = ctk.CTkComboBox(linha_fila, width=520, values=[], state="readonly")
        self.combo_fila.pack(side="left", padx=(0, 8))
        tema.botao(
            linha_fila, "Atualizar fila", self._atualizar_fila_arquivamento,
            variante="secundario", width=120
        ).pack(side="left", padx=3)
        tema.botao(
            linha_fila, "Enfileirar versão selecionada", self._enfileirar_versao_selecionada,
            variante="secundario", width=210
        ).pack(side="left", padx=3)
        ctk.CTkLabel(card_envio, text="Endereço base da API institucional (HTTPS)").pack(
            anchor="w", padx=16
        )
        self.endpoint_arquivamento = ctk.CTkEntry(
            card_envio, placeholder_text="https://servidor-hospital/api"
        )
        self.endpoint_arquivamento.pack(fill="x", padx=16, pady=(2, 6))
        ctk.CTkLabel(card_envio, text="Token institucional (não será armazenado)").pack(
            anchor="w", padx=16
        )
        self.token_arquivamento = ctk.CTkEntry(
            card_envio, show="*", placeholder_text="Cole o token fornecido pelo administrador do hospital"
        )
        self.token_arquivamento.pack(fill="x", padx=16, pady=(2, 8))
        linha_credencial = ctk.CTkFrame(card_envio, fg_color="transparent")
        linha_credencial.pack(fill="x", padx=16, pady=(0, 8))
        tema.botao(
            linha_credencial, "Salvar token no Windows", self._salvar_token_arquivamento,
            variante="secundario", width=190
        ).pack(side="left", padx=(0, 6))
        tema.botao(
            linha_credencial, "Remover token salvo", self._remover_token_arquivamento,
            variante="secundario", width=170
        ).pack(side="left", padx=6)
        self.botao_enviar = tema.botao(
            card_envio, "Enviar item selecionado", self._enviar_item_fila,
            variante="secundario", width=190
        )
        self.botao_enviar.pack(anchor="w", padx=16, pady=(0, 8))
        ctk.CTkLabel(
            card_envio,
            text="Sem endpoint e credencial provisionados, mantenha os pacotes na fila. "
                 "HTTP é aceito apenas para testes em localhost; servidores remotos exigem HTTPS.",
            anchor="w", justify="left", wraplength=900
        ).pack(fill="x", padx=16, pady=(0, 12))

        card_resumo = tema.cartao(pagina, corner_radius=16)
        card_resumo.pack(fill="both", expand=True, padx=8, pady=(0, 10))
        ctk.CTkLabel(card_resumo, text="Resumo e integridade", font=tema.fonte(16, "bold"),
                     text_color=tema.VERDE_ESC).pack(anchor="w", padx=16, pady=(14, 6))
        self.texto = ctk.CTkTextbox(card_resumo, height=250, wrap="word")
        self.texto.pack(fill="both", expand=True, padx=16, pady=(0, 12))
        self.texto.insert("1.0", "A prévia é somente leitura. Fechamentos e retificações são armazenados localmente. O envio ao servidor hospitalar será uma etapa separada.")
        self.texto.configure(state="disabled")
        self.status = ctk.CTkLabel(pagina, text="Aguardando ação.", anchor="w",
                                   text_color=tema.SUAVE, font=tema.fonte(11))
        self.status.pack(fill="x", padx=10, pady=(0, 8))
        self._atualizar_lista()
        self._atualizar_fila_arquivamento()
