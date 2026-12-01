# -*- coding: utf-8 -*-
"""Importa leitos fictícios para demonstração visual do Mapa Nutricional.

Uso:
    python exemplo_visitas/importar_exemplo.py --db "CAMINHO\\clinica.db" --confirmar
    python exemplo_visitas/importar_exemplo.py --db "CAMINHO\\clinica.db" --data 2026-12-01 --confirmar

Sem --confirmar, o script apenas mostra o que seria criado e não altera o banco.
Os registros são identificados como DEMONSTRAÇÃO e ficam em um setor separado.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import mapa_db as mdb


PASTA = Path(__file__).resolve().parent
ARQUIVO = PASTA / "leitos_demonstracao.json"


def ler_exemplo():
    with ARQUIVO.open("r", encoding="utf-8") as arquivo:
        dados = json.load(arquivo)
    if not isinstance(dados, dict) or not isinstance(dados.get("leitos"), list):
        raise ValueError("Arquivo JSON de demonstração inválido.")
    return dados


def construir_suplemento(exemplo, catalogo, dia):
    configuracao = exemplo.get("suplemento")
    if not configuracao:
        return []
    if not catalogo:
        raise ValueError("O catálogo do programa não contém suplemento ativo. Cadastre um produto antes de importar a demonstração.")
    produto = next((x for x in catalogo if x.get("kcal_100") is not None or x.get("ptn_100") is not None), catalogo[0])
    inicial = float(configuracao["volume_inicial_ml"])
    meta = float(configuracao["meta_ml_oferta"])
    incremento = float(configuracao["incremento_diario_ml"])
    dias = max(0, int(configuracao.get("dias_evolucao", 0)))
    inicio = dia - timedelta(days=dias)
    atual = min(meta, inicial + dias * incremento)
    refeicoes = list(configuracao.get("refeicoes") or [])
    if incremento not in (30, 40) or inicial <= 0 or meta < inicial or not refeicoes:
        raise ValueError("Programação demonstrativa de suplemento inválida.")
    return [{
        "id_suplemento": produto["id_suplemento"],
        "nome": produto["nome"],
        "modulo": produto.get("modulo") or "",
        "ml_oferta": atual,
        "volume_inicial_ml": inicial,
        "meta_ml_oferta": meta,
        "incremento_diario_ml": incremento,
        "data_inicio_evolucao": inicio.isoformat(),
        "agua_ml": 0,
        "refeicoes": refeicoes,
        "qtd_dia": atual * len(refeicoes),
        "unidade": "ml",
        "batido_fruta": False,
    }]


def construir_registro(exemplo, id_leito, dia, catalogo):
    nrs = dict(exemplo.get("nrs") or {})
    escalas = dict(exemplo.get("escalas") or {})
    idade = int(exemplo.get("idade_anos") or 0)
    data_reavaliacao = dia + timedelta(days=7 if nrs.get("grau") in ("risco", "alto_risco") else 30)
    peso_origem = exemplo.get("peso_origem") or "R"
    altura_origem = exemplo.get("altura_origem") or peso_origem
    # Dados de demonstração mantêm a coerência entre peso e altura aferidos.
    if peso_origem == "R":
        altura_origem = "R"
    suplementos = construir_suplemento(exemplo, catalogo, dia)
    return {
        "data": dia.isoformat(),
        "id_leito": id_leito,
        "nome_paciente": exemplo["nome_paciente"],
        "acompanhante": int(bool(exemplo.get("acompanhante"))),
        "sexo": exemplo.get("sexo"),
        "cor": exemplo.get("cor"),
        "idade_anos": idade,
        "idade_meses": int(exemplo.get("idade_meses") or 0),
        "aj_cm": exemplo.get("aj_cm") if float(exemplo.get("aj_cm") or 0) > 0 else None,
        "pp_cm": exemplo.get("pp_cm"),
        "pb_cm": exemplo.get("pb_cm"),
        "altura_cm": exemplo.get("altura_cm"),
        "altura_origem": altura_origem,
        "altura_metodo": "Medida demonstrativa" if altura_origem == "R" else "Estimativa demonstrativa",
        "peso_kg": exemplo.get("peso_kg"),
        "peso_origem": peso_origem,
        "peso_metodo": "Estimativa demonstrativa" if peso_origem == "E" else None,
        "peso_medido_em": dia.isoformat() + " 08:00" if peso_origem == "R" else None,
        "via": exemplo.get("via") or "Oral",
        "tipo_dieta": exemplo.get("tipo_dieta") or "Geral",
        "consistencia": exemplo.get("consistencia") or "Livre",
        "dm": int(bool(exemplo.get("dm"))),
        "has": int(bool(exemplo.get("has"))),
        "laxativa": int(bool(exemplo.get("laxativa"))),
        "constipante": int(bool(exemplo.get("constipante"))),
        "drc": int(bool(exemplo.get("drc"))),
        "obs_sim": exemplo.get("obs_sim") or "",
        "obs_nao": exemplo.get("obs_nao") or "",
        "fi_estado": exemplo.get("fi_estado"),
        "fi_freq": exemplo.get("fi_freq"),
        "fi_dias_ausente": exemplo.get("fi_dias_ausente"),
        "meta_kcal": exemplo.get("meta_kcal"),
        "meta_proteina_g": exemplo.get("meta_proteina_g"),
        "meta_fibras_g": exemplo.get("meta_fibras_g"),
        "data_reavaliacao": data_reavaliacao.isoformat(),
        "nrs2002_json": json.dumps(nrs, ensure_ascii=False),
        "nrs2002_classificacao": nrs.get("rotulo") or "",
        "avaliacao_json": json.dumps({
            "dados": {"edema": "Ausente", "ascite": "Ausente", "amputacoes": {}},
            "classe": "Demonstração — confirmar avaliação clínica",
        }, ensure_ascii=False),
        "avaliacao_classificacao": "Demonstração — confirmar avaliação clínica",
        "pediatria_oms_json": None,
        "escalas_visita_json": json.dumps(escalas, ensure_ascii=False),
        "suplementos": suplementos,
    }


def importar(db_path: str, dia: date):
    banco = Path(db_path).expanduser().resolve()
    if not banco.is_file():
        raise FileNotFoundError("Banco de dados não encontrado: %s" % banco)
    dados = ler_exemplo()
    mdb.inicializar(str(banco))
    setor_nome = dados["setor"]
    setores = mdb.listar_setores(str(banco), apenas_ativos=False)
    setor = next((x for x in setores if x["nome"] == setor_nome), None)
    id_setor = setor["id_setor"] if setor else mdb.criar_setor(str(banco), setor_nome)
    existentes = {str(x["codigo"]): x for x in mdb.listar_leitos(str(banco), id_setor, apenas_ativos=False)}
    catalogo = mdb.listar_suplementos(str(banco), apenas_ativos=True)
    registros = []
    for exemplo in dados["leitos"]:
        codigo = str(exemplo["leito"])
        leito = existentes.get(codigo)
        id_leito = leito["id_leito"] if leito else mdb.criar_leito(str(banco), id_setor, codigo)
        atual = mdb.obter_registro(str(banco), dia.isoformat(), id_leito)
        if atual and not str(atual.get("nome_paciente") or "").startswith("DEMONSTRAÇÃO"):
            raise ValueError("O leito %s já contém um registro que não é demonstrativo. Nenhum dado foi substituído." % codigo)
        registro = construir_registro(exemplo, id_leito, dia, catalogo)
        mdb.salvar_registro(str(banco), registro)
        registros.append((codigo, registro["nome_paciente"]))
    return setor_nome, registros


def main():
    parser = argparse.ArgumentParser(description="Preenche um setor separado com pacientes fictícios para visualização.")
    parser.add_argument("--db", required=True, help="Caminho do banco clinica.db utilizado pelo NutriLab.")
    parser.add_argument("--data", default=date.today().isoformat(), help="Data dos registros no formato AAAA-MM-DD.")
    parser.add_argument("--confirmar", action="store_true", help="Confirma a gravação dos leitos demonstrativos.")
    args = parser.parse_args()
    dia = date.fromisoformat(args.data)
    dados = ler_exemplo()
    if not args.confirmar:
        print("Pré-visualização — nenhuma alteração foi feita.")
        print("Setor: %s" % dados["setor"])
        print("Data: %s" % dia.isoformat())
        print("Leitos: %s" % ", ".join(x["leito"] for x in dados["leitos"]))
        print("Execute novamente com --confirmar para gravar os dados fictícios.")
        return 0
    setor, registros = importar(args.db, dia)
    print("Demonstração importada com sucesso.")
    print("Setor: %s" % setor)
    print("Data: %s" % dia.isoformat())
    print("Leitos preenchidos: %d" % len(registros))
    print("Todos os nomes estão marcados como DEMONSTRAÇÃO; não utilizar em atendimento real.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, sqlite3.Error) as erro:
        print("Não foi possível importar a demonstração: %s" % erro, file=sys.stderr)
        raise SystemExit(1)
