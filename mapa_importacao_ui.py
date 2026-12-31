# -*- coding: utf-8 -*-
"""Interface de seleção e prévia segura para importação de mapas XLSX."""

import customtkinter as ctk
from tkinter import messagebox

import mapa_db as mdb
import mapa_intercambio_xlsx as intercambio
import mapa_importacao_transacional as transacional
import tema


def _data_destino_inicial(data_inicial, metadata):
    """Prioriza a data do mapa aberto e usa a origem apenas como fallback."""
    valor = data_inicial or (metadata or {}).get("source_date") or ""
    return tema.data_para_br(valor) if valor else ""


class JanelaPreviaImportacaoXlsx:
    """Permite associar entidades da origem e validar o XLSX sem gravar no banco."""

    def __init__(self, parent, db_path, caminho, data_inicial, on_success=None):
        self.parent = parent
        self.db_path = db_path
        self.caminho = caminho
        self.data_inicial = data_inicial
        self.on_success = on_success
        self.resultado = None
        self.setores_origem = []
        self.leitos_origem = []
        self.categorias_origem = []
        self.setores_destino = mdb.listar_setores(db_path)
        self.leitos_destino = mdb.listar_leitos(db_path)
        self.modulos_destino = mdb.listar_modulos(db_path)
        self._controles = {"setores": {}, "leitos": {}, "categorias": {}}
        self._opcoes = {"setores": {}, "leitos": {}, "categorias": {}}

        try:
            self.payload = intercambio.carregar_payload_portatil(caminho)
        except Exception as exc:
            messagebox.showerror("Importar XLSX", str(exc), parent=parent)
            return

        self._extrair_origem()
        self.janela = ctk.CTkToplevel(parent)
        self.janela.title("Importar mapa XLSX — conferir associações")
        self.janela.geometry("920x760")
        self.janela.minsize(760, 580)
        self.janela.transient(parent)
        self.janela.grab_set()
        self._montar()
        self.janela.focus_force()

    def _extrair_origem(self):
        setores = {}
        leitos = {}
        categorias = set()
        for item in self.payload["records"]:
            setor_id = str(item.get("source_sector_id") or "")
            setores[setor_id] = item.get("source_sector_name") or setor_id or "(não identificado)"
            leito_id = str(item.get("source_bed_id") or "")
            leito = item.get("bed") or {}
            leitos[leito_id] = {
                "id": leito_id,
                "codigo": str(leito.get("codigo") or leito_id or "(não identificado)"),
                "setor_id": setor_id,
                "setor": setores[setor_id],
            }
            registro = item.get("record") or {}
            for campo in ("categoria", "modulo"):
                if registro.get(campo):
                    categorias.add(str(registro[campo]))
            for suplemento in registro.get("suplementos") or []:
                if isinstance(suplemento, dict) and suplemento.get("modulo"):
                    categorias.add(str(suplemento["modulo"]))
        self.setores_origem = sorted(setores.items(), key=lambda x: x[1].casefold())
        self.leitos_origem = sorted(leitos.values(), key=lambda x: (x["setor"].casefold(), x["codigo"].casefold()))
        self.categorias_origem = sorted(categorias, key=str.casefold)

    @staticmethod
    def _rotulo_setor(item):
        return f'{item.get("nome", "")} — {item.get("sigla") or item.get("grupo") or "Setor"} (ID {item["id_setor"]})'

    @staticmethod
    def _rotulo_leito(item):
        return f'{item.get("setor", "")} — leito {item.get("codigo", "")} (ID {item["id_leito"]})'

    def _combo(self, parent, grupo, chave, opcoes, valor_inicial=""):
        valores = ["— Não associado —"] + list(opcoes)
        combo = ctk.CTkComboBox(parent, values=valores, width=560, state="readonly")
        combo.pack(anchor="w", fill="x", padx=10, pady=(0, 8))
        combo.set(valor_inicial if valor_inicial in valores else valores[0])
        self._controles[grupo][chave] = combo
        return combo

    def _montar(self):
        topo = ctk.CTkFrame(self.janela, fg_color="transparent")
        topo.pack(fill="x", padx=18, pady=(14, 5))
        ctk.CTkLabel(topo, text="Prévia de importação do mapa", font=ctk.CTkFont(size=21, weight="bold")).pack(anchor="w")
        ctk.CTkLabel(
            topo,
            text=("Arquivo validado. Associe cada setor, leito e módulo da origem a um item desta instalação. "
                  "Nenhum dado será gravado nesta etapa."),
            justify="left", wraplength=850,
        ).pack(anchor="w", pady=(4, 0))

        self.data_entry = tema.CampoData(topo, width=160, placeholder_text="DD/MM/AAAA")
        self.data_entry.pack(anchor="w", pady=(10, 4))
        self.data_entry.insert(0, _data_destino_inicial(self.data_inicial, self.payload.get("metadata")))

        corpo = ctk.CTkScrollableFrame(self.janela, label_text="Associações necessárias")
        corpo.pack(fill="both", expand=True, padx=18, pady=8)
        self.corpo = corpo
        self.frame_decisoes = None
        self.controles_pacientes = {}
        self.controles_suplementos = {}
        self.opcoes_pacientes = {}
        self.opcoes_suplementos = {}
        self.btn_importar = None
        self.operador_entry = None

        self._secao(corpo, "Setores de origem")
        setores_labels = [self._rotulo_setor(s) for s in self.setores_destino]
        for source_id, nome in self.setores_origem:
            ctk.CTkLabel(corpo, text=f"{nome} (ID de origem: {source_id})").pack(anchor="w", padx=10, pady=(5, 1))
            opcoes = {self._rotulo_setor(s): s["id_setor"] for s in self.setores_destino}
            self._opcoes["setores"][source_id] = opcoes
            self._combo(corpo, "setores", source_id, setores_labels)

        self._secao(corpo, "Leitos de origem")
        leitos_labels = [self._rotulo_leito(l) for l in self.leitos_destino]
        for leito in self.leitos_origem:
            ctk.CTkLabel(
                corpo, text=f'{leito["setor"]} — leito {leito["codigo"]} (ID de origem: {leito["id"]})'
            ).pack(anchor="w", padx=10, pady=(5, 1))
            opcoes = {self._rotulo_leito(l): l["id_leito"] for l in self.leitos_destino}
            self._opcoes["leitos"][leito["id"]] = opcoes
            self._combo(corpo, "leitos", leito["id"], leitos_labels)

        self._secao(corpo, "Categorias e módulos")
        modulos_labels = list(self.modulos_destino)
        for categoria in self.categorias_origem:
            ctk.CTkLabel(corpo, text=f"{categoria} (origem)").pack(anchor="w", padx=10, pady=(5, 1))
            opcoes = {nome: nome for nome in modulos_labels}
            self._opcoes["categorias"][categoria] = opcoes
            self._combo(corpo, "categorias", categoria, modulos_labels)

        rodape = ctk.CTkFrame(self.janela, fg_color="transparent")
        rodape.pack(fill="x", padx=18, pady=(4, 14))
        self.status = ctk.CTkLabel(rodape, text="A prévia ainda não foi validada.", anchor="w")
        self.status.pack(side="left", fill="x", expand=True)
        ctk.CTkButton(rodape, text="Validar prévia", command=self._validar).pack(side="right", padx=(8, 0))
        ctk.CTkButton(rodape, text="Fechar", fg_color="gray", command=self.janela.destroy).pack(side="right")

    @staticmethod
    def _secao(parent, texto):
        ctk.CTkLabel(parent, text=texto, font=ctk.CTkFont(size=14, weight="bold")).pack(
            anchor="w", padx=8, pady=(12, 4)
        )

    def _coletar(self, grupo):
        resultado = {}
        for chave, combo in self._controles[grupo].items():
            rotulo = combo.get()
            valor = self._opcoes[grupo].get(chave, {}).get(rotulo)
            if valor not in (None, ""):
                resultado[chave] = valor
        return resultado

    def _validar(self):
        try:
            data_destino = tema.data_para_iso(self.data_entry.get().strip())
            mapas = {
                "mapa_setores": self._coletar("setores"),
                "mapa_leitos": self._coletar("leitos"),
                "mapa_categorias": self._coletar("categorias"),
            }
            setor_por_leito = {
                str(item["id_leito"]): str(item["id_setor"]) for item in self.leitos_destino
            }
            for leito_origem, leito_destino in mapas["mapa_leitos"].items():
                setor_origem = next(
                    (item["setor_id"] for item in self.leitos_origem if item["id"] == leito_origem),
                    None,
                )
                setor_mapeado = mapas["mapa_setores"].get(str(setor_origem))
                if setor_mapeado is not None and setor_por_leito.get(str(leito_destino)) != str(setor_mapeado):
                    raise ValueError(
                        f"O leito de destino associado à origem {leito_origem} não pertence "
                        "ao setor de destino selecionado."
                    )
            self.resultado = intercambio.gerar_previa_importacao(
                self.caminho, data_destino, **mapas
            )
        except Exception as exc:
            messagebox.showerror("Prévia de importação", str(exc), parent=self.janela)
            return

        pendencias = self.resultado["pending"]
        if pendencias:
            self.status.configure(
                text=f'Prévia incompleta: {len(pendencias)} associação(ões) pendente(s).',
                text_color="#B45309",
            )
            resumo = "\n".join("• " + item for item in pendencias[:30])
            if len(pendencias) > 30:
                resumo += f"\n… e mais {len(pendencias) - 30} pendência(s)."
            messagebox.showwarning("Prévia incompleta", resumo, parent=self.janela)
            return

        pep_documents = self.resultado.get("pep_documents") or {}
        pep_total = sum(
            len(p.get("signed_evolutions") or []) + len(p.get("drafts") or [])
            for p in pep_documents.get("patients", [])
        )
        self.status.configure(
            text=(f'Prévia validada: {self.resultado["record_count"]} leito(s), '
                  f'{self.resultado["occupied_count"]} registro(s), '
                  f'{pep_total} documento(s) PEP para arquivo histórico externo. Revise os vínculos.'),
            text_color="#15803D",
        )
        self._montar_decisoes_importacao()

    def _montar_decisoes_importacao(self):
        if self.frame_decisoes is not None:
            self.frame_decisoes.destroy()
        self.frame_decisoes = ctk.CTkFrame(self.corpo, fg_color="transparent")
        self.frame_decisoes.pack(fill="x", padx=8, pady=(12, 8))
        self.controles_pacientes.clear()
        self.controles_suplementos.clear()
        self.opcoes_pacientes.clear()
        self.opcoes_suplementos.clear()

        pacientes_origem = self.resultado.get("patients") or []
        if pacientes_origem:
            self._secao(self.frame_decisoes, "Vínculo dos pacientes")
            pacientes_locais = mdb.listar_pacientes(self.db_path)
            for paciente in pacientes_origem:
                origem_id = str(paciente["source_id"])
                nome = paciente.get("name") or "(sem nome)"
                selecionar = "— Selecione uma decisão —"
                opcoes = {selecionar: "__PENDENTE__", "Criar novo paciente nesta instalação": {"acao": "criar"}}
                for local in pacientes_locais:
                    rotulo = f'{local["nome"]} — ID local {local["id_paciente"]}'
                    opcoes[rotulo] = local["id_paciente"]
                ctk.CTkLabel(
                    self.frame_decisoes, text=f"{nome} (ID de origem: {origem_id})"
                ).pack(anchor="w", padx=10, pady=(4, 1))
                combo = ctk.CTkComboBox(
                    self.frame_decisoes, values=list(opcoes), width=650, state="readonly"
                )
                combo.pack(anchor="w", fill="x", padx=10, pady=(0, 7))
                combo.set(selecionar)
                self.controles_pacientes[origem_id] = combo
                self.opcoes_pacientes[origem_id] = opcoes

        suplementos_origem = {}
        for item in self.resultado.get("items") or []:
            registro = item.get("record") or {}
            for suplemento in registro.get("suplementos") or []:
                chave = transacional.chave_suplemento(suplemento)
                suplementos_origem.setdefault(chave, suplemento)
        if suplementos_origem:
            self._secao(self.frame_decisoes, "Vínculo dos suplementos")
            suplementos_locais = mdb.listar_suplementos(self.db_path)
            for chave, suplemento in sorted(suplementos_origem.items()):
                nome = suplemento.get("nome") or "(sem nome)"
                modulo = suplemento.get("modulo") or "Módulo não informado"
                selecionar = "— Selecione uma decisão —"
                preservar = "Preservar snapshot sem vínculo com catálogo local"
                opcoes = {selecionar: "__PENDENTE__", preservar: None}
                for local in suplementos_locais:
                    rotulo = f'{local["nome"]} — {local.get("modulo") or "Sem módulo"} (ID {local["id_suplemento"]})'
                    opcoes[rotulo] = local["id_suplemento"]
                ctk.CTkLabel(
                    self.frame_decisoes, text=f"{nome} — {modulo} (origem)"
                ).pack(anchor="w", padx=10, pady=(4, 1))
                combo = ctk.CTkComboBox(
                    self.frame_decisoes, values=list(opcoes), width=650, state="readonly"
                )
                combo.pack(anchor="w", fill="x", padx=10, pady=(0, 7))
                combo.set(selecionar)
                self.controles_suplementos[chave] = combo
                self.opcoes_suplementos[chave] = opcoes

        self._secao(self.frame_decisoes, "Responsável pela importação")
        self.operador_entry = ctk.CTkEntry(
            self.frame_decisoes, placeholder_text="Nome ou identificação funcional do operador", width=420
        )
        self.operador_entry.pack(anchor="w", padx=10, pady=(0, 10))
        pep_total = sum(
            len(p.get("signed_evolutions") or []) + len(p.get("drafts") or [])
            for p in (self.resultado.get("pep_documents") or {}).get("patients", [])
        )
        aviso = (
            "A gravação cria um backup SQLite antes de importar. Se já existir registro na mesma "
            "data e leito, o lote inteiro será recusado; não há sobrescrita de prontuários. "
            f"{pep_total} documento(s) PEP serão arquivados em área histórica separada, "
            "identificados como origem externa. Não serão convertidos em assinaturas locais "
            "nem inseridos no PEP ativo desta instalação."
        )
        ctk.CTkLabel(
            self.frame_decisoes, text=aviso, wraplength=780, justify="left"
        ).pack(anchor="w", padx=10, pady=(0, 8))
        self.btn_importar = ctk.CTkButton(
            self.frame_decisoes, text="Confirmar e importar lote", command=self._confirmar_importacao,
            fg_color="#16734A", hover_color="#125B3A",
        )
        self.btn_importar.pack(anchor="e", padx=10, pady=(4, 12))

    def _confirmar_importacao(self):
        if not self.resultado or not self.resultado.get("ready"):
            messagebox.showerror("Importar XLSX", "Valide novamente a prévia antes de gravar.", parent=self.janela)
            return
        operador = self.operador_entry.get().strip() if self.operador_entry else ""
        if not operador:
            messagebox.showwarning("Importar XLSX", "Informe o responsável pela importação.", parent=self.janela)
            return
        mapa_pacientes = {
            origem: self.opcoes_pacientes[origem][combo.get()]
            for origem, combo in self.controles_pacientes.items()
        }
        mapa_suplementos = {
            chave: self.opcoes_suplementos[chave][combo.get()]
            for chave, combo in self.controles_suplementos.items()
        }
        if any(valor == "__PENDENTE__" for valor in mapa_pacientes.values()):
            messagebox.showwarning(
                "Vínculo de pacientes", "Selecione uma decisão para cada paciente de origem.",
                parent=self.janela,
            )
            return
        if any(valor == "__PENDENTE__" for valor in mapa_suplementos.values()):
            messagebox.showwarning(
                "Vínculo de suplementos",
                "Selecione o vínculo local ou a preservação do snapshot para cada suplemento.",
                parent=self.janela,
            )
            return
        if int(self.resultado.get("occupied_count", 0)) < 1:
            messagebox.showwarning(
                "Importar XLSX", "O arquivo não contém registros clínicos ocupados para importar.",
                parent=self.janela,
            )
            return
        total = self.resultado.get("occupied_count", 0)
        confirmado = messagebox.askyesno(
            "Confirmar importação definitiva",
            f"Serão gravados {total} registro(s) clínico(s) na data "
            f'{tema.data_para_br(self.resultado.get("target_date"))}.\n'
            f"Documentos PEP de origem externa: {sum(len(p.get('signed_evolutions') or []) + len(p.get('drafts') or []) for p in (self.resultado.get('pep_documents') or {}).get('patients', []))}.\n\n"
            "Os documentos PEP ficarão em arquivo histórico separado, sem assinatura local "
            "e sem alteração do PEP ativo. Um backup completo será criado antes da gravação. "
            "Conflitos de data/leito interrompem todo o lote.\n\n"
            "Deseja prosseguir?",
            icon="warning", parent=self.janela,
        )
        if not confirmado:
            return
        self.btn_importar.configure(state="disabled", text="Importando...")
        self.janela.update_idletasks()
        try:
            resultado = transacional.importar_previa_transacional(
                self.db_path, self.resultado, mapa_pacientes, mapa_suplementos, operador,
            )
        except Exception as exc:
            self.btn_importar.configure(state="normal", text="Confirmar e importar lote")
            messagebox.showerror(
                "Importação não concluída",
                f"Nenhum lote foi confirmado.\n{type(exc).__name__}: {exc}",
                parent=self.janela,
            )
            return
        resumo = resultado.get("summary") or {}
        messagebox.showinfo(
            "Importação concluída",
            f'Registros importados: {resumo.get("records_imported", 0)}\n'
            f'Pacientes criados: {resumo.get("patients_created", 0)}\n'
            f'Snapshots de suplementos: {resumo.get("supplement_snapshots", 0)}\n'
            f'Documentos PEP arquivados como origem externa: {resumo.get("pep_documents_archived", 0)}\n'
            f'Documentos PEP já arquivados (sem duplicação): {resumo.get("pep_documents_already_archived", 0)}\n\n'
            f'Backup criado em:\n{resultado.get("backup_path")}',
            parent=self.janela,
        )
        self.resultado["writes_performed"] = resumo.get("records_imported", 0)
        self.janela.destroy()



def abrir_previa_importacao(parent, db_path, caminho, data_inicial):
    return JanelaPreviaImportacaoXlsx(parent, db_path, caminho, data_inicial)
