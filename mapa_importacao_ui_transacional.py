# -*- coding: utf-8 -*-
"""Etapa de confirmação e gravação da importação XLSX."""

import customtkinter as ctk
from tkinter import messagebox

import mapa_db as mdb
import mapa_importacao_transacional as transacional
import mapa_intercambio_xlsx as intercambio
from mapa_importacao_ui import JanelaPreviaImportacaoXlsx


def _rotulo_paciente(paciente):
    nascimento = paciente.get("data_nascimento") or "nascimento não informado"
    sexo = paciente.get("sexo") or "sexo não informado"
    return f'{paciente.get("nome", "")} — {nascimento} — {sexo} (ID {paciente["id_paciente"]})'


def _rotulo_suplemento(suplemento):
    modulo = suplemento.get("modulo") or "Outro"
    return f'{suplemento.get("nome") or "(sem nome)"} — {modulo} (ID {suplemento["id_suplemento"]})'


def _coletar_suplementos(previa):
    encontrados = {}
    for item in previa.get("items", []):
        registro = item.get("record") or {}
        for suplemento in registro.get("suplementos") or []:
            if isinstance(suplemento, dict):
                chave = transacional.chave_suplemento(suplemento)
                # IDs pertencem ao banco de origem e nunca podem virar vínculo local.\n                snapshot = {\n                    campo: valor for campo, valor in suplemento.items()\n                    if campo not in {"id", "id_suplemento"}\n                }\n                encontrados.setdefault(chave, snapshot)
    return encontrados


class JanelaImportacaoXlsx(JanelaPreviaImportacaoXlsx):
    """Estende a prévia com decisões explícitas e confirmação transacional."""

    def __init__(self, parent, db_path, caminho, data_inicial):
        super().__init__(parent, db_path, caminho, data_inicial)
        if not hasattr(self, "janela"):
            return
        self.pacientes_destino = mdb.listar_pacientes(db_path)
        self.suplementos_destino = mdb.listar_suplementos(db_path)
        self._controles_pacientes = {}
        self._opcoes_pacientes = {}
        self._controles_suplementos = {}
        self._opcoes_suplementos = {}

    def _validar(self):
        try:
            data_destino = self.data_entry.get().strip()
            mapas = {
                "mapa_setores": self._coletar("setores"),
                "mapa_leitos": self._coletar("leitos"),
                "mapa_categorias": self._coletar("categorias"),
            }
            setor_por_leito = {
                str(item["id_leito"]): str(item["id_setor"]) for item in self.leitos_destino
            }
            origem_por_leito = {item["id"]: item["setor_id"] for item in self.leitos_origem}
            for leito_origem, leito_destino in mapas["mapa_leitos"].items():
                setor_mapeado = mapas["mapa_setores"].get(str(origem_por_leito.get(leito_origem)))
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

        self.status.configure(
            text=(f'Prévia validada: {self.resultado["record_count"]} leito(s), '
                  f'{self.resultado["occupied_count"]} registro(s). Defina pacientes e suplementos.'),
            text_color="#15803D",
        )
        self._montar_mapeamentos()

    def _montar_mapeamentos(self):
        if hasattr(self, "frame_mapeamentos") and self.frame_mapeamentos.winfo_exists():
            self.frame_mapeamentos.destroy()
        self._controles_pacientes.clear()
        self._opcoes_pacientes.clear()
        self._controles_suplementos.clear()
        self._opcoes_suplementos.clear()

        frame = ctk.CTkFrame(self.corpo, fg_color="transparent")
        frame.pack(fill="x", padx=4, pady=8)
        self.frame_mapeamentos = frame

        self._secao(frame, "Associação de pacientes")
        for paciente in self.resultado.get("patients") or []:
            origem = str(paciente["source_id"])
            ctk.CTkLabel(
                frame, text=f'{paciente.get("name") or "(sem nome)"} — ID de origem {origem}'
            ).pack(anchor="w", padx=10, pady=(5, 1))
            busca = ctk.CTkFrame(frame, fg_color="transparent")
            busca.pack(fill="x", padx=10, pady=(2, 4))
            entrada_busca = ctk.CTkEntry(
                busca, placeholder_text="Pesquisar paciente local pelo nome", width=420
            )
            entrada_busca.pack(side="left", fill="x", expand=True)
            opcoes = {_rotulo_paciente(p): p["id_paciente"] for p in self.pacientes_destino}
            opcoes["Criar novo paciente nesta instalação"] = {"acao": "criar"}
            self._opcoes_pacientes[origem] = opcoes
            combo = ctk.CTkComboBox(
                frame, values=["— Escolha uma opção —"] + list(opcoes),
                width=720, state="readonly"
            )
            combo.pack(anchor="w", fill="x", padx=10, pady=(0, 8))
            combo.set("— Escolha uma opção —")
            self._controles_pacientes[origem] = combo
            ctk.CTkButton(
                busca, text="Buscar", width=90,
                command=lambda chave=origem, campo=entrada_busca, seletor=combo:
                    self._buscar_paciente_local(chave, campo, seletor),
            ).pack(side="left", padx=(8, 0))

        self._secao(frame, "Vínculo dos suplementos")
        self.chaves_suplementos = _coletar_suplementos(self.resultado)
        opcoes_catalogo = {
            _rotulo_suplemento(s): s["id_suplemento"] for s in self.suplementos_destino
        }
        for chave, suplemento in self.chaves_suplementos.items():
            ctk.CTkLabel(
                frame,
                text=f'{suplemento.get("nome") or "(sem nome)"} — '
                     f'{suplemento.get("modulo") or "Outro"} (snapshot de origem)',
            ).pack(anchor="w", padx=10, pady=(5, 1))
            opcoes = dict(opcoes_catalogo)
            opcoes["Preservar snapshot sem vínculo com catálogo"] = None
            self._opcoes_suplementos[chave] = opcoes
            combo = ctk.CTkComboBox(
                frame, values=["— Escolha uma opção —"] + list(opcoes),
                width=720, state="readonly"
            )
            combo.pack(anchor="w", fill="x", padx=10, pady=(0, 8))
            combo.set("— Escolha uma opção —")
            self._controles_suplementos[chave] = combo

        self._secao(frame, "Responsável pela operação")
        self.operador_entry = ctk.CTkEntry(
            frame, width=420, placeholder_text="Nome ou identificação do operador"
        )
        self.operador_entry.pack(anchor="w", padx=10, pady=(2, 10))
        ctk.CTkLabel(
            frame,
            text=("A importação não sobrescreve registros. Se já existir registro na mesma "
                  "data e leito, todo o lote será cancelado. Um backup será criado antes da gravação."),
            wraplength=900, justify="left", text_color="#B45309",
        ).pack(anchor="w", padx=10, pady=8)
        ctk.CTkButton(
            frame, text="Confirmar e importar", command=self._confirmar_importacao,
            fg_color="#15803D", hover_color="#166534", height=38,
        ).pack(anchor="e", padx=10, pady=12)

    def _buscar_paciente_local(self, origem, entrada, combo):
        """Atualiza as opções pelo filtro digitado; nunca seleciona paciente automaticamente."""
        filtro = entrada.get().strip()
        try:
            pacientes = mdb.listar_pacientes(self.db_path, filtro)
        except Exception as exc:
            messagebox.showerror("Pesquisar pacientes", str(exc), parent=self.janela)
            return
        opcoes = {_rotulo_paciente(p): p["id_paciente"] for p in pacientes}
        opcoes["Criar novo paciente nesta instalação"] = {"acao": "criar"}
        self._opcoes_pacientes[origem] = opcoes
        combo.configure(values=["— Escolha uma opção —"] + list(opcoes))
        combo.set("— Escolha uma opção —")
        if not pacientes:
            messagebox.showinfo(
                "Pesquisar pacientes",
                "Nenhum paciente encontrado com esse nome. Você pode ajustar a pesquisa "
                "ou escolher explicitamente criar um novo paciente.",
                parent=self.janela,
            )

    def _confirmar_importacao(self):
        mapa_pacientes = {}
        for origem, combo in self._controles_pacientes.items():
            rotulo = combo.get()
            opcoes = self._opcoes_pacientes[origem]
            if rotulo not in opcoes:
                messagebox.showwarning(
                    "Associação incompleta",
                    "Escolha um paciente local ou a criação de um novo.",
                    parent=self.janela,
                )
                return
            mapa_pacientes[origem] = opcoes[rotulo]

        mapa_suplementos = {}
        for chave, combo in self._controles_suplementos.items():
            rotulo = combo.get()
            opcoes = self._opcoes_suplementos[chave]
            if rotulo not in opcoes:
                messagebox.showwarning(
                    "Associação incompleta",
                    "Escolha um suplemento do catálogo ou preserve o snapshot sem vínculo.",
                    parent=self.janela,
                )
                return
            mapa_suplementos[chave] = opcoes[rotulo]

        operador = self.operador_entry.get().strip()
        if not operador:
            messagebox.showwarning(
                "Operador obrigatório", "Informe quem está realizando a importação.",
                parent=self.janela,
            )
            return

        confirmar = messagebox.askyesno(
            "Confirmar importação",
            f'Importar {self.resultado["occupied_count"]} registro(s) clínico(s) para '
            f'{self.resultado["target_date"]}?\n\n'
            "Será criado um backup consistente do banco antes da gravação. "
            "Conflitos de data/leito cancelam todo o lote. Deseja continuar?",
            parent=self.janela,
        )
        if not confirmar:
            return

        try:
            resultado = transacional.importar_previa_transacional(
                self.db_path, self.resultado, mapa_pacientes, mapa_suplementos, operador
            )
        except Exception as exc:
            messagebox.showerror(
                "Importação não realizada",
                f"{type(exc).__name__}: {exc}\n\n"
                "A transação foi revertida. Se o backup já havia sido criado, ele foi mantido.",
                parent=self.janela,
            )
            return

        resumo = resultado["summary"]
        messagebox.showinfo(
            "Importação concluída",
            f'Registros importados: {resumo["records_imported"]}\n'
            f'Pacientes criados: {resumo["patients_created"]}\n'
            f'Snapshots de suplementos: {resumo["supplement_snapshots"]}\n\n'
            f'Backup: {resultado["backup_path"]}\nOperador: {operador}',
            parent=self.janela,
        )
        self.resultado_importacao = resultado
        self.janela.destroy()
