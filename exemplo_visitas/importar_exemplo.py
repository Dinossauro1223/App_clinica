# -*- coding: utf-8 -*-
"""Importa uma linha do tempo fictícia de internações para homologação do Mapa.

Uso:
    python exemplo_visitas/importar_exemplo.py --db "CAMINHO\\clinica.db" --confirmar
    python exemplo_visitas/importar_exemplo.py --db "CAMINHO\\clinica.db" --data 2026-12-01 --dias 5 --confirmar

O importador usa um setor isolado, preserva a identidade longitudinal de cada
paciente e grava altas sem apagar registros anteriores.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import mapa_db as mdb


PASTA = Path(__file__).resolve().parent
ARQUIVO = PASTA / "leitos_demonstracao.json"
PREFIXO_DEMO = "DEMONSTRAÇÃO"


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


def construir_registro(exemplo, id_leito, dia, catalogo, id_paciente=None, numero_dia=1):
    """Monta um registro diário, mantendo o ID longitudinal do mesmo paciente."""
    nrs = dict(exemplo.get("nrs") or {})
    escalas = dict(exemplo.get("escalas") or {})
    idade = int(exemplo.get("idade_anos") or 0)
    data_reavaliacao = dia + timedelta(days=7 if nrs.get("grau") in ("risco", "alto_risco") else 30)
    peso_origem = exemplo.get("peso_origem") or "R"
    altura_origem = exemplo.get("altura_origem") or peso_origem
    if peso_origem == "R":
        altura_origem = "R"
    suplementos = construir_suplemento(exemplo, catalogo, dia)
    observacoes = str(exemplo.get("obs_sim") or "")
    observacoes_dia = (exemplo.get("observacoes_por_dia") or [])
    if numero_dia - 1 < len(observacoes_dia):
        complemento = str(observacoes_dia[numero_dia - 1]).strip()
    else:
        complemento = f"Acompanhamento fictício — dia {numero_dia} da demonstração."
    if complemento:
        observacoes = (observacoes + "\n" + complemento).strip()
    sequencia_aceitacao = exemplo.get("aceitacao_por_dia") or []
    if sequencia_aceitacao and numero_dia - 1 < len(sequencia_aceitacao):
        escalas["aceitacao"] = str(sequencia_aceitacao[numero_dia - 1])
    return {
        "data": dia.isoformat(),
        "id_leito": id_leito,
        "id_paciente": id_paciente,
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
        "obs_sim": observacoes,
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


def importar(db_path: str, dia: date, dias=None):
    """Importa de 2 a 60 dias, com preflight integral antes de gravar qualquer registro."""
    banco = Path(db_path).expanduser().resolve()
    if not banco.is_file():
        raise FileNotFoundError("Banco de dados não encontrado: %s" % banco)
    dados = ler_exemplo()
    quantidade_dias = int(dias if dias is not None else dados.get("duracao_dias", 5))
    if not 2 <= quantidade_dias <= 60:
        raise ValueError("A demonstração precisa conter entre 2 e 60 dias.")
    mdb.inicializar(str(banco))
    setor_nome = dados["setor"]
    setores = mdb.listar_setores(str(banco), apenas_ativos=False)
    setor = next((x for x in setores if x["nome"] == setor_nome), None)
    id_setor_existente = setor["id_setor"] if setor else None
    existentes = {
        str(x["codigo"]): x
        for x in (mdb.listar_leitos(str(banco), id_setor_existente, apenas_ativos=False)
                  if id_setor_existente else [])
    }

    # Pré-valida todas as combinações que serão gravadas. Assim, uma colisão no
    # último dia não deixa metade do mapa de demonstração atualizado.
    conflitos = []
    plano = []
    for exemplo in dados["leitos"]:
        codigo = str(exemplo["leito"])
        alta_dia = exemplo.get("alta_dia")
        alta_offset = int(alta_dia) if alta_dia not in (None, "") else None
        if alta_offset is not None and not 2 <= alta_offset <= quantidade_dias:
            raise ValueError(f"Dia de alta inválido para o leito {codigo}; a alta deve ocorrer do 2º dia em diante.")
        # alta_dia é o dia em que o paciente já não deve aparecer no mapa.
        # O último registro clínico é o do dia anterior à alta.
        dias_ativos = (alta_offset - 1) if alta_offset is not None else quantidade_dias
        plano.append((exemplo, codigo, dias_ativos, alta_offset))
        leito = existentes.get(codigo)
        if leito:
            for indice in range(dias_ativos):
                data_dia = (dia + timedelta(days=indice)).isoformat()
                atual = mdb.obter_registro(str(banco), data_dia, leito["id_leito"])
                if atual and not str(atual.get("nome_paciente") or "").startswith(PREFIXO_DEMO):
                    conflitos.append(f"{codigo} em {data_dia}")
    if conflitos:
        raise ValueError(
            "A demonstração foi cancelada sem gravar registros porque estes leitos/dias "
            "já possuem pacientes que não são demonstrativos: " + ", ".join(conflitos)
        )

    id_setor = id_setor_existente or mdb.criar_setor(str(banco), setor_nome)
    catalogo = mdb.listar_suplementos(str(banco), apenas_ativos=True)
    registros = []
    total_dias_gravados = 0
    altas = []
    for exemplo, codigo, dias_ativos, alta_offset in plano:
        leito = existentes.get(codigo)
        id_leito = leito["id_leito"] if leito else mdb.criar_leito(str(banco), id_setor, codigo)
        # Reutiliza o paciente já cadastrado na linha do tempo quando o importador
        # é executado novamente; caso contrário, o primeiro dia cria o vínculo.
        with closing(sqlite3.connect(str(banco))) as conn:
            existente_paciente = conn.execute(
                "SELECT id_paciente FROM Mapa_Registros WHERE id_leito=? AND nome_paciente=? "
                "ORDER BY data LIMIT 1",
                (id_leito, exemplo["nome_paciente"]),
            ).fetchone()
        id_paciente = existente_paciente[0] if existente_paciente else None
        ultimo_registro = None
        for indice in range(dias_ativos):
            data_dia = dia + timedelta(days=indice)
            registro = construir_registro(
                exemplo, id_leito, data_dia, catalogo,
                id_paciente=id_paciente, numero_dia=indice + 1,
            )
            id_registro = mdb.salvar_registro(str(banco), registro)
            ultimo_registro = mdb.obter_registro(str(banco), data_dia.isoformat(), id_leito)
            id_paciente = ultimo_registro["id_paciente"]
            total_dias_gravados += 1
        if alta_offset is not None:
            data_alta = dia + timedelta(days=alta_offset - 1)
            quando = data_alta.isoformat() + " 10:00:00"
            mdb.registrar_alta(
                str(banco), ultimo_registro,
                por="NutriLab — Demonstração",
                motivo="Alta fictícia para testar histórico e liberação do leito.",
                quando=quando,
            )
            altas.append((codigo, data_alta.isoformat()))
        registros.append((codigo, exemplo["nome_paciente"]))
    return setor_nome, registros, {
        "dias": quantidade_dias,
        "registros_diarios": total_dias_gravados,
        "altas": altas,
        "data_inicio": dia.isoformat(),
        "data_fim": (dia + timedelta(days=quantidade_dias - 1)).isoformat(),
    }


def main():
    parser = argparse.ArgumentParser(description="Preenche um setor separado com pacientes fictícios em vários dias.")
    parser.add_argument("--db", required=True, help="Caminho do banco clinica.db utilizado pelo NutriLab.")
    parser.add_argument("--data", default=date.today().isoformat(), help="Primeiro dia no formato AAAA-MM-DD.")
    parser.add_argument("--dias", type=int, default=None, help="Duração da demonstração (2 a 60 dias; padrão do JSON: 5).")
    parser.add_argument("--confirmar", action="store_true", help="Confirma a gravação dos leitos demonstrativos.")
    args = parser.parse_args()
    dia = date.fromisoformat(args.data)
    dados = ler_exemplo()
    quantidade_dias = int(args.dias if args.dias is not None else dados.get("duracao_dias", 5))
    if not 2 <= quantidade_dias <= 60:
        raise ValueError("A demonstração precisa conter entre 2 e 60 dias.")
    fim = dia + timedelta(days=quantidade_dias - 1)
    if not args.confirmar:
        print("Pré-visualização — nenhuma alteração foi feita.")
        print("Setor: %s" % dados["setor"])
        print("Período: %s a %s (%d dias)" % (dia.isoformat(), fim.isoformat(), quantidade_dias))
        for exemplo in dados["leitos"]:
            alta = exemplo.get("alta_dia")
            data_alta = dia + timedelta(days=int(alta) - 1) if alta not in (None, "") else None
            print("Leito %s: %s%s" % (
                exemplo["leito"], exemplo["nome_paciente"],
                (" — alta em " + data_alta.isoformat()) if data_alta else " — permanece internado no período",
            ))
        print("Execute novamente com --confirmar para gravar os dados fictícios.")
        return 0
    setor, registros, resumo = importar(args.db, dia, quantidade_dias)
    print("Demonstração importada com sucesso.")
    print("Setor: %s" % setor)
    print("Período: %s a %s (%d dias)" % (resumo["data_inicio"], resumo["data_fim"], resumo["dias"]))
    print("Leitos/pacientes: %d · registros diários: %d" % (len(registros), resumo["registros_diarios"]))
    print("Altas fictícias: %s" % (", ".join(f"{c}: {d}" for c, d in resumo["altas"]) or "nenhuma"))
    print("Todos os nomes são fictícios e marcados como DEMONSTRAÇÃO; não utilizar em atendimento real.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, sqlite3.Error) as erro:
        print("Não foi possível importar a demonstração: %s" % erro, file=sys.stderr)
        raise SystemExit(1)
