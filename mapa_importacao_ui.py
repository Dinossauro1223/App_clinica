# -*- coding: utf-8 -*-
"""Interface de seleção e prévia segura para importação de mapas XLSX."""

import customtkinter as ctk
from tkinter import messagebox

import mapa_db as mdb
import mapa_intercambio_xlsx as intercambio


def _data_destino_inicial(data_inicial, metadata):
    """Prioriza a data do mapa aberto e usa a origem apenas como fallback."""
    return data_inicial or (metadata or {}).get("source_date") or ""


class JanelaPreviaImportacaoXlsx:
    """Permite associar entidades da origem e validar o XLSX sem gravar no banco."""

    def __init__(self, parent, db_path, caminho, data_inicial):
        self.parent = parent
        self.db_path = db_path
        self.caminho = caminho
        self.data_inicial = data_inicial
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

        self.data_entry = ctk.CTkEntry(topo, width=160, placeholder_text="AAAA-MM-DD")
        self.data_entry.pack(anchor="w", pady=(10, 4))
        self.data_entry.insert(0, _data_destino_inicial(self.data_inicial, self.payload.get("metadata")))

        corpo = ctk.CTkScrollableFrame(self.janela, label_text="Associações necessárias")
        corpo.pack(fill="both", expand=True, padx=18, pady=8)
        self.corpo = corpo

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
            data_destino = self.data_entry.get().strip()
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

        self.status.configure(
            text=(f'Prévia validada: {self.resultado["record_count"]} leito(s), '
                  f'{self.resultado["occupied_count"]} registro(s). Nenhuma gravação realizada.'),
            text_color="#15803D",
        )
        messagebox.showinfo(
            "Prévia validada",
            "Todas as associações obrigatórias foram resolvidas.\n\n"
            f'Leitos: {self.resultado["record_count"]}\n'
            f'Registros clínicos: {self.resultado["occupied_count"]}\n'
            f'Data de destino: {self.resultado["target_date"]}\n\n'
            "Esta etapa apenas valida e não altera o banco. A gravação será liberada após "
            "a implementação da rotina transacional de importação.",
            parent=self.janela,
        )


def abrir_previa_importacao(parent, db_path, caminho, data_inicial):
    from mapa_importacao_ui_transacional import JanelaImportacaoXlsx
    return JanelaImportacaoXlsx(parent, db_path, caminho, data_inicial)
