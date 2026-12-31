# -*- coding: utf-8 -*-
"""Cálculos e persistência do módulo ambulatorial.

As estimativas são apoio à decisão. As equações EER DRI 2023 deste módulo
cobrem adultos de 19 anos ou mais, não gestantes/não lactantes. Não extrapolar
para pediatria, gestação, lactação ou condições especiais sem equação validada.
"""
from __future__ import annotations
import hashlib
import json
import math
import shutil
import uuid
import zipfile
from datetime import datetime
from pathlib import Path

DRI_2023_ADULTOS = {
    "H": {
        "inativo": (753.07, -10.83, 6.50, 14.10),
        "pouco_ativo": (581.47, -10.83, 8.30, 14.94),
        "ativo": (1004.82, -10.83, 6.52, 15.91),
        "muito_ativo": (-517.88, -10.83, 15.61, 19.11),
    },
    "M": {
        "inativo": (584.90, -7.01, 5.72, 11.71),
        "pouco_ativo": (575.77, -7.01, 6.60, 12.14),
        "ativo": (710.25, -7.01, 6.54, 12.34),
        "muito_ativo": (511.83, -7.01, 9.07, 12.56),
    },
}
MAX_DOCX_BYTES = 25 * 1024 * 1024


class ErroAmbulatorial(ValueError):
    pass


def numero(valor, nome="valor"):
    if isinstance(valor, bool) or valor is None:
        raise ErroAmbulatorial(f"Informe {nome}.")
    s = str(valor).strip().replace(" ", "")
    if not s:
        raise ErroAmbulatorial(f"Informe {nome}.")
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".")
    else:
        s = s.replace(",", ".")
    try:
        n = float(s)
    except (ValueError, TypeError):
        raise ErroAmbulatorial(f"{nome.capitalize()} deve ser numérico.")
    if not math.isfinite(n):
        raise ErroAmbulatorial(f"{nome.capitalize()} deve ser finito.")
    return n


def normalizar_sexo(sexo):
    s = str(sexo or "").strip().casefold()
    if s in {"h", "homem", "masculino", "male"}:
        return "H"
    if s in {"m", "mulher", "feminino", "female", "f"}:
        return "M"
    raise ErroAmbulatorial("Sexo não compatível com a equação DRI 2023. Confira o cadastro.")


def calcular_imc(peso_kg, altura_m):
    peso = numero(peso_kg, "peso em kg")
    altura = numero(altura_m, "altura em metros")
    if not 1 <= peso <= 500 or not 0.3 <= altura <= 2.7:
        raise ErroAmbulatorial("Peso ou altura fora da faixa plausível. Confira as medidas.")
    return peso / (altura ** 2)


def estimar_composicao_por_dobras(
    peso_kg, idade_anos, sexo, tricipital_mm, bicipital_mm,
    subescapular_mm, suprailiaca_mm,
):
    """Estima gordura e massa livre de gordura por Durnin-Womersley + Siri.

    A equação requer as quatro dobras e foi desenvolvida para pessoas de
    aproximadamente 16–72 anos. Não usar em pediatria, gestação, edema importante
    ou fora das faixas etárias sem equação validada para a população avaliada.
    """
    idade = int(numero(idade_anos, "idade"))
    peso = numero(peso_kg, "peso em kg")
    if not 16 <= idade <= 72:
        raise ErroAmbulatorial(
            "A estimativa por Durnin–Womersley está validada para aproximadamente 16 a 72 anos."
        )
    if not 1 <= peso <= 500:
        raise ErroAmbulatorial("Peso fora da faixa plausível para a estimativa.")
    sexo_norm = normalizar_sexo(sexo)
    dobras = [
        numero(valor, rotulo)
        for valor, rotulo in (
            (tricipital_mm, "dobra tricipital"),
            (bicipital_mm, "dobra bicipital"),
            (subescapular_mm, "dobra subescapular"),
            (suprailiaca_mm, "dobra supra-ilíaca"),
        )
    ]
    if any(valor <= 0 or valor > 80 for valor in dobras):
        raise ErroAmbulatorial(
            "As quatro dobras devem estar entre 0 e 80 mm; confira unidade e técnica."
        )
    soma = sum(dobras)
    log_soma = math.log10(soma)
    faixas = (
        (16, 16),
        (17, 19),
        (20, 29),
        (30, 39),
        (40, 49),
        (50, 72),
    )
    faixa = next((indice for indice, (minimo, maximo) in enumerate(faixas)
                  if minimo <= idade <= maximo), None)
    if faixa is None:
        raise ErroAmbulatorial("Idade sem coeficiente validado para esta equação.")
    coeficientes = {
        "H": (
            (1.1533, 0.0643), (1.1620, 0.0630), (1.1631, 0.0632),
            (1.1422, 0.0544), (1.1620, 0.0700), (1.1715, 0.0779),
        ),
        "M": (
            (1.1369, 0.0598), (1.1549, 0.0678), (1.1599, 0.0717),
            (1.1423, 0.0632), (1.1333, 0.0612), (1.1339, 0.0645),
        ),
    }
    constante, coeficiente = coeficientes[sexo_norm][faixa]
    densidade = constante - coeficiente * log_soma
    if not math.isfinite(densidade) or densidade <= 0:
        raise ErroAmbulatorial("A densidade corporal estimada ficou fora da faixa válida.")
    percentual_gordura = (4.95 / densidade - 4.50) * 100
    if not math.isfinite(percentual_gordura) or not 2 <= percentual_gordura <= 70:
        raise ErroAmbulatorial(
            "O percentual estimado ficou fora da faixa plausível; revise as medidas e a equação."
        )
    massa_gorda = peso * percentual_gordura / 100
    massa_livre_gordura = peso - massa_gorda
    return {
        "metodo": "Durnin–Womersley (1974) + Siri (1961)",
        "soma_dobras_mm": soma,
        "densidade_g_ml": densidade,
        "percentual_gordura": percentual_gordura,
        "massa_gorda_kg": massa_gorda,
        "massa_livre_gordura_kg": massa_livre_gordura,
        "faixa_etaria": faixas[faixa],
    }


def calcular_dri_2023_adulto(idade_anos, sexo, peso_kg, altura_cm, nivel_atividade="inativo"):
    """EER de adultos pela Tabela 5-16 de Dietary Reference Intakes for Energy (NASEM, 2023)."""
    idade = numero(idade_anos, "idade")
    peso = numero(peso_kg, "peso em kg")
    altura = numero(altura_cm, "altura em cm")
    if not 19 <= idade <= 120:
        raise ErroAmbulatorial("Esta equação DRI 2023 está habilitada somente para adultos a partir de 19 anos.")
    if not 1 <= peso <= 500 or not 30 <= altura <= 270:
        raise ErroAmbulatorial("Peso ou altura fora da faixa plausível.")
    sexo = normalizar_sexo(sexo)
    pal = str(nivel_atividade or "").strip().casefold()
    if pal not in DRI_2023_ADULTOS[sexo]:
        raise ErroAmbulatorial("Selecione Inativo, Pouco ativo, Ativo ou Muito ativo.")
    a, b, c, d = DRI_2023_ADULTOS[sexo][pal]
    eer = a + b * idade + c * altura + d * peso
    if not math.isfinite(eer) or eer <= 0:
        raise ErroAmbulatorial("Resultado DRI inválido. Confira idade, sexo, peso, altura e atividade.")
    return eer


def calcular_dri_2023_ciclo_vida(
    idade_anos, sexo, peso_kg, altura_cm, nivel_atividade="inativo",
    condicao_reprodutiva=None, semanas_gestacao=None,
    imc_pre_gestacional=None, meses_posparto=None, tipo_amamentacao=None,
):
    """Calcula EER DRI 2023 para adultos e fases reprodutivas com equações publicadas.

    Gestação:
      - até 13 semanas: equação feminina adulta não gestante;
      - 14–42 semanas: TEE específico por NAF (Nível de Atividade Física) + deposição energética conforme
        categoria de IMC pré-gestacional.

    Lactação:
      - 0–6 meses: amamentação exclusiva, +540 kcal de produção de leite
        menos 140 kcal de mobilização energética (net +400 kcal/d);
      - 7–12 meses: amamentação parcial, +380 kcal/d.

    Padrões de lactação fora dessas janelas não são extrapolados.
    """
    sexo_norm = normalizar_sexo(sexo)
    condicao = str(condicao_reprodutiva or "").strip().casefold()
    aliases = {
        "não se aplica": "nao_se_aplica", "nao se aplica": "nao_se_aplica",
        "nao_se_aplica": "nao_se_aplica", "não gestante/não lactante": "nao_se_aplica",
        "nao gestante/nao lactante": "nao_se_aplica",
        "gestante": "gestante", "lactante": "lactante",
    }
    condicao = aliases.get(condicao, condicao)
    if sexo_norm == "H" and condicao in (None, ""):
        condicao = "nao_se_aplica"
    if condicao not in {"nao_se_aplica", "gestante", "lactante"}:
        raise ErroAmbulatorial("Selecione se a paciente é gestante, lactante ou se não se aplica.")
    if sexo_norm == "H" and condicao != "nao_se_aplica":
        raise ErroAmbulatorial("Gestação e lactação só podem ser selecionadas para pacientes do sexo feminino.")
    if condicao == "nao_se_aplica":
        return calcular_dri_2023_adulto(idade_anos, sexo_norm, peso_kg, altura_cm, nivel_atividade)

    idade = numero(idade_anos, "idade")
    if not 19 <= idade <= 120:
        raise ErroAmbulatorial(
            "Esta implementação da EER por fase reprodutiva está habilitada para mulheres adultas a partir de 19 anos."
        )
    peso = numero(peso_kg, "peso em kg")
    altura = numero(altura_cm, "altura em cm")
    if not 1 <= peso <= 500 or not 30 <= altura <= 270:
        raise ErroAmbulatorial("Peso ou altura fora da faixa plausível.")
    pal = str(nivel_atividade or "").strip().casefold()
    if pal not in DRI_2023_ADULTOS["M"]:
        raise ErroAmbulatorial("Selecione Inativo, Pouco ativo, Ativo ou Muito ativo.")

    base = calcular_dri_2023_adulto(idade, "M", peso, altura, pal)
    if condicao == "gestante":
        semanas = numero(semanas_gestacao, "semanas de gestação")
        if not 1 <= semanas <= 42:
            raise ErroAmbulatorial("Informe semanas de gestação entre 1 e 42.")
        if semanas <= 13:
            return base
        categoria = str(imc_pre_gestacional or "").strip().casefold()
        aliases_imc = {
            "baixo peso": "baixo_peso", "baixo_peso": "baixo_peso", "underweight": "baixo_peso",
            "eutrofia": "eutrofia", "normal": "eutrofia", "normal weight": "eutrofia",
            "sobrepeso": "sobrepeso", "overweight": "sobrepeso",
            "obesidade": "obesidade", "obese": "obesidade",
        }
        categoria = aliases_imc.get(categoria, categoria)
        deposito = {"baixo_peso": 300.0, "eutrofia": 200.0,
                    "sobrepeso": 150.0, "obesidade": -50.0}.get(categoria)
        if deposito is None:
            raise ErroAmbulatorial(
                "Para o 2º/3º trimestre, informe a categoria do IMC pré-gestacional."
            )
        coeficientes = {
            "inativo": (1131.20, -2.04, 0.34, 12.15),
            "pouco_ativo": (693.35, -2.04, 5.73, 10.20),
            "ativo": (-223.84, -2.04, 13.23, 8.15),
            "muito_ativo": (-779.72, -2.04, 18.45, 8.73),
        }
        a, b, c, d = coeficientes[pal]
        eer = a + b * idade + c * altura + d * peso + 9.16 * semanas + deposito
        if not math.isfinite(eer) or eer <= 0:
            raise ErroAmbulatorial("Resultado DRI para gestação inválido. Confira os dados informados.")
        return eer

    meses = numero(meses_posparto, "meses pós-parto")
    if meses < 0 or meses > 12 or not float(meses).is_integer():
        raise ErroAmbulatorial("Informe meses pós-parto como número inteiro entre 0 e 12.")
    tipo = str(tipo_amamentacao or "").strip().casefold()
    if tipo not in {"exclusiva", "parcial"}:
        raise ErroAmbulatorial("Selecione amamentação exclusiva ou parcial.")
    if meses <= 6 and tipo == "exclusiva":
        return base + 400.0
    if 7 <= meses <= 12 and tipo == "parcial":
        return base + 380.0
    raise ErroAmbulatorial(
        "A DRI 2023 não cobre essa combinação de período e padrão de amamentação. "
        "Para outra combinação, individualize a meta sem extrapolar a equação."
    )


def calcular_formula_bolso(peso_kg, fator_kcal_kg=25):
    peso = numero(peso_kg, "peso em kg")
    fator = numero(fator_kcal_kg, "fator kcal/kg")
    if not 1 <= peso <= 500:
        raise ErroAmbulatorial("Peso fora da faixa plausível.")
    if not 25 <= fator <= 35:
        raise ErroAmbulatorial("A fórmula de bolso deve ficar entre 25 e 35 kcal/kg/dia.")
    return peso * fator


def calcular_necessidade_proteica(peso_kg, fator_g_kg):
    peso = numero(peso_kg, "peso em kg")
    fator = numero(fator_g_kg, "fator proteico em g/kg")
    if not 1 <= peso <= 500 or not 0 < fator <= 10:
        raise ErroAmbulatorial("Confira o peso e o fator proteico (maior que 0 e até 10 g/kg).")
    return peso * fator


def calcular_resumo_nutricional(peso_kg, altura_m, idade_anos, sexo, nivel_atividade="inativo",
                                fator_bolso=25, fator_proteico=None):
    peso = numero(peso_kg, "peso em kg")
    altura = numero(altura_m, "altura em metros")
    resultado = {
        "peso_kg": peso, "altura_m": altura, "imc_kg_m2": calcular_imc(peso, altura),
        "idade_anos": int(numero(idade_anos, "idade")), "sexo": normalizar_sexo(sexo),
        "nivel_atividade": nivel_atividade,
        "dri_2023_kcal_dia": calcular_dri_2023_adulto(idade_anos, sexo, peso, altura * 100, nivel_atividade),
        "formula_bolso_fator_kcal_kg": numero(fator_bolso, "fator kcal/kg"),
        "formula_bolso_kcal_dia": calcular_formula_bolso(peso, fator_bolso),
        "proteina_fator_g_kg": None, "proteina_g_dia": None,
        "base_energetica": "DRI 2023 - necessidade energética estimada (EER)",
    }
    if fator_proteico not in (None, ""):
        resultado["proteina_fator_g_kg"] = numero(fator_proteico, "fator proteico em g/kg")
        resultado["proteina_g_dia"] = calcular_necessidade_proteica(peso, fator_proteico)
    return resultado


def montar_texto_anamnese(campos, recordatorio_24h="", antropometria=None, necessidades=None,
                          medicamentos=None, metas=None):
    rotulos = {
        "queixa_principal": "Queixa principal", "objetivos": "Objetivos/expectativas",
        "historia_atual": "História da condição atual", "diagnosticos": "Diagnósticos e antecedentes relatados",
        "historico_familiar": "Histórico familiar", "rotina": "Rotina e horários", "apetite": "Apetite",
        "preferencias": "Preferências alimentares", "aversoes": "Aversões/restrições",
        "alergias_intolerancias": "Alergias/intolerâncias relatadas", "ingestao_hidrica": "Ingestão hídrica",
        "recordatorio_habitual": "Padrão alimentar habitual", "sintomas_gastrointestinais": "Sintomas gastrointestinais",
        "mastigacao_degluticao": "Mastigação/deglutição", "funcao_intestinal": "Função intestinal/evacuação",
        "sono_estresse": "Sono/estresse", "atividade_fisica": "Atividade física",
        "contexto_social": "Contexto social/segurança alimentar", "observacoes": "Observações adicionais",
    }
    linhas = ["ANAMNESE NUTRICIONAL"]
    for chave, rotulo in rotulos.items():
        valor = str((campos or {}).get(chave) or "").strip()
        if valor:
            linhas.append(f"{rotulo}: {valor}")
    antro = antropometria or {}
    if any(antro.get(k) not in (None, "") for k in ("peso_kg", "altura_m", "gordura_percentual")):
        linhas.append("\nANTROPOMETRIA")
        for chave, rotulo, unidade in (("peso_kg", "Peso", "kg"), ("altura_m", "Altura", "m"),
                                       ("gordura_percentual", "% de gordura", "%")):
            if antro.get(chave) not in (None, ""):
                linhas.append(f"{rotulo}: {antro[chave]} {unidade}")
        if antro.get("imc_kg_m2") is not None:
            linhas.append(f"IMC: {antro['imc_kg_m2']:.2f} kg/m²")
    oms_salvo = antro.get("pediatria_oms") or {}
    resultados_oms = oms_salvo.get("resultados") or {}
    if oms_salvo:
        linhas.append("\nAVALIAÇÃO ANTROPOMÉTRICA PEDIÁTRICA - OMS")
        if oms_salvo.get("data_nascimento"):
            linhas.append(f"Data de nascimento: {oms_salvo['data_nascimento']}")
        if oms_salvo.get("idade_dias") is not None:
            linhas.append(f"Idade exata: {oms_salvo['idade_dias']} dias")
        if oms_salvo.get("idade_meses_completos") is not None:
            linhas.append(f"Idade: {oms_salvo['idade_meses_completos']} meses completos")
        rotulos_oms = {
            "imc_idade": "IMC/idade", "peso_idade": "Peso/idade",
            "estatura_idade": "Estatura/idade",
        }
        for indicador, rotulo in rotulos_oms.items():
            resultado = resultados_oms.get(indicador) or {}
            if resultado.get("status") == "calculado":
                linhas.append(f"{rotulo}: z={resultado['escore_z']:+.2f} - {str(resultado['classificacao']).replace('—', '-')}" )
            elif resultado.get("status") == "fora_faixa":
                linhas.append(f"{rotulo}: não aplicável nesta idade")
            elif resultado:
                linhas.append(f"{rotulo}: pendente - {resultado.get('aviso') or 'dados insuficientes'}")
        if oms_salvo.get("aviso"):
            linhas.append("Avaliação OMS pendente: " + str(oms_salvo["aviso"]))
        if oms_salvo.get("fonte"):
            linhas.append("Referência: " + str(oms_salvo["fonte"]).replace("—", "-"))
    nec = necessidades or {}
    if nec:
        linhas.append("\nESTIMATIVA DE NECESSIDADES NUTRICIONAIS")
        if nec.get("dri_2023_kcal_dia") is not None:
            linhas.append(f"DRI 2023 (EER): {nec['dri_2023_kcal_dia']:.0f} kcal/dia")
        if nec.get("formula_bolso_kcal_dia") is not None:
            linhas.append(f"Fórmula de bolso ({nec.get('formula_bolso_fator_kcal_kg')} kcal/kg): "
                          f"{nec['formula_bolso_kcal_dia']:.0f} kcal/dia")
        if nec.get("proteina_g_dia") is not None:
            linhas.append(f"Proteína ({nec.get('proteina_fator_g_kg')} g/kg): {nec['proteina_g_dia']:.1f} g/dia")
    recordatorio = str(recordatorio_24h or "").strip()
    if recordatorio:
        linhas.extend(["\nRECORDATÓRIO ALIMENTAR DE 24 HORAS", recordatorio])
    meds = list(medicamentos or [])
    if meds:
        linhas.append("\nMEDICAMENTOS EM USO (RELATO/CONFERÊNCIA)")
        for item in meds:
            partes = [str(item.get(k) or "").strip() for k in ("nome", "dose", "via", "frequencia", "indicacao")]
            partes = [p for p in partes if p]
            if partes:
                linhas.append(" - " + " | ".join(partes))
    objetivos = list(metas or [])
    if objetivos:
        linhas.append("\nMETAS NUTRICIONAIS")
        for item in objetivos:
            partes = [str(item.get(k) or "").strip() for k in ("descricao", "indicador", "prazo", "status")]
            partes = [p for p in partes if p]
            if partes:
                linhas.append(" - " + " | ".join(partes))
    return "\n".join(linhas).strip()


def _json(dados):
    return json.dumps(dados if dados is not None else {}, ensure_ascii=False, separators=(",", ":"))


def salvar_dados_estruturados(conn, id_consulta, dados):
    dados = dados or {}
    conn.execute(
        """INSERT INTO Consulta_Dados_Estruturados
           (id_consulta, anamnese_guiada_json, recordatorio_24h, antropometria_json, necessidades_json, criado_em)
           VALUES (?, ?, ?, ?, ?, ?)
           ON CONFLICT(id_consulta) DO UPDATE SET
             anamnese_guiada_json=excluded.anamnese_guiada_json, recordatorio_24h=excluded.recordatorio_24h,
             antropometria_json=excluded.antropometria_json, necessidades_json=excluded.necessidades_json,
             criado_em=excluded.criado_em""",
        (id_consulta, _json(dados.get("anamnese_guiada")), dados.get("recordatorio_24h", ""),
         _json(dados.get("antropometria")), _json(dados.get("necessidades")),
         datetime.now().isoformat(timespec="seconds")),
    )
    conn.execute("DELETE FROM Consulta_Medicamentos WHERE id_consulta=?", (id_consulta,))
    for item in dados.get("medicamentos", []) or []:
        if any(str(item.get(k) or "").strip() for k in ("nome", "dose", "via", "frequencia", "indicacao")):
            conn.execute(
                """INSERT INTO Consulta_Medicamentos
                   (id_consulta, nome, dose, via, frequencia, indicacao, observacao)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (id_consulta, *(str(item.get(k) or "").strip() for k in
                                ("nome", "dose", "via", "frequencia", "indicacao", "observacao"))),
            )
    conn.execute("DELETE FROM Consulta_Metas WHERE id_consulta=?", (id_consulta,))
    for item in dados.get("metas", []) or []:
        if any(str(item.get(k) or "").strip() for k in ("descricao", "indicador", "prazo")):
            conn.execute(
                "INSERT INTO Consulta_Metas (id_consulta, descricao, indicador, prazo, status) VALUES (?, ?, ?, ?, ?)",
                (id_consulta, *(str(item.get(k) or "").strip() for k in ("descricao", "indicador", "prazo", "status"))),
            )


def validar_docx(caminho):
    origem = Path(caminho).expanduser().resolve()
    if origem.suffix.lower() != ".docx" or not origem.is_file():
        raise ErroAmbulatorial("Selecione um arquivo DOCX existente.")
    tamanho = origem.stat().st_size
    if tamanho <= 0 or tamanho > MAX_DOCX_BYTES:
        raise ErroAmbulatorial("O DOCX deve ter conteúdo e no máximo 25 MB.")
    try:
        with zipfile.ZipFile(origem, "r") as pacote:
            nomes = set(pacote.namelist())
            if "[Content_Types].xml" not in nomes or "word/document.xml" not in nomes or pacote.testzip():
                raise ErroAmbulatorial("O arquivo não parece ser um DOCX válido.")
    except (zipfile.BadZipFile, OSError):
        raise ErroAmbulatorial("O arquivo selecionado não é um DOCX válido.")
    return origem, tamanho, hashlib.sha256(origem.read_bytes()).hexdigest()


def cadastrar_recomendacao_docx(conn, arquivo_origem, pasta_dados, titulo, caso_clinico, tags=""):
    origem, tamanho, digest = validar_docx(arquivo_origem)
    titulo, caso = str(titulo or "").strip(), str(caso_clinico or "").strip()
    if not titulo or not caso:
        raise ErroAmbulatorial("Informe o título e o caso clínico da recomendação.")
    base = Path(pasta_dados).expanduser().resolve()
    pasta = base / "recomendacoes_clinicas"
    pasta.mkdir(parents=True, exist_ok=True)
    relativo = f"recomendacoes_clinicas/{uuid.uuid4().hex}.docx"
    destino = base / relativo
    shutil.copy2(origem, destino)
    try:
        cur = conn.execute(
            """INSERT INTO Recomendacoes_Docs
               (titulo, caso_clinico, tags, nome_original, arquivo_relativo, tamanho_bytes, sha256, ativo, criado_em, atualizado_em)
               VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)""",
            (titulo, caso, str(tags or "").strip(), origem.name, relativo, tamanho, digest,
             datetime.now().isoformat(timespec="seconds"), datetime.now().isoformat(timespec="seconds")),
        )
        return int(cur.lastrowid)
    except Exception:
        destino.unlink(missing_ok=True)
        raise


def listar_recomendacoes(conn):
    return [dict(zip(("id_recomendacao", "titulo", "caso_clinico", "tags", "nome_original", "arquivo_relativo"), r))
            for r in conn.execute(
                """SELECT id_recomendacao, titulo, caso_clinico, tags, nome_original, arquivo_relativo
                   FROM Recomendacoes_Docs WHERE ativo=1 ORDER BY titulo COLLATE NOCASE""").fetchall()]


def caminho_recomendacao(pasta_dados, relativo):
    base = Path(pasta_dados).expanduser().resolve()
    caminho = (base / str(relativo or "")).resolve()
    if base not in caminho.parents or not caminho.is_file():
        raise ErroAmbulatorial("Arquivo DOCX não encontrado na pasta de dados.")
    return caminho


def associar_recomendacoes(conn, id_consulta, id_paciente, ids, conduta_relacionada=""):
    for rid in sorted({int(x) for x in (ids or [])}):
        conn.execute(
            """INSERT OR IGNORE INTO Consulta_Recomendacoes
               (id_consulta, id_paciente, id_recomendacao, conduta_relacionada, observacao, associado_em)
               VALUES (?, ?, ?, ?, '', ?)""",
            (id_consulta, id_paciente, rid, str(conduta_relacionada or "").strip(),
             datetime.now().isoformat(timespec="seconds")),
        )


def associacoes_do_exame(conn, id_exame):
    return [dict(zip(("id_associacao", "tipo_associacao", "valor_relacionado", "justificativa", "fonte"), r))
            for r in conn.execute(
                """SELECT id_associacao, tipo_associacao, valor_relacionado, justificativa, fonte
                   FROM Exames_Associacoes WHERE id_exame=? AND ativo=1 ORDER BY tipo_associacao, valor_relacionado""",
                (id_exame,)).fetchall()]


def salvar_associacao_exame(conn, id_exame, tipo, valor, justificativa="", fonte=""):
    if tipo not in {"exame_recomendado", "diagnostico_clinico", "diagnostico_nutricional"}:
        raise ErroAmbulatorial("Tipo de associação inválido.")
    if not id_exame or not str(valor or "").strip():
        raise ErroAmbulatorial("Selecione o exame e informe o item relacionado.")
    cur = conn.execute(
        """INSERT INTO Exames_Associacoes
           (id_exame, tipo_associacao, valor_relacionado, justificativa, fonte, ativo, criado_em)
           VALUES (?, ?, ?, ?, ?, 1, ?)""",
        (id_exame, tipo, str(valor).strip(), str(justificativa or "").strip(), str(fonte or "").strip(),
         datetime.now().isoformat(timespec="seconds")),
    )
    return int(cur.lastrowid)


def registrar_resultado_triagem(conn, id_consulta, instrumento, versao, pontuacao_total,
                                 classificacao, resultado, origem=""):
    """Recebe o resultado calculado por outro módulo; não calcula nem altera a NRS-2002."""
    nome = str(instrumento or "").strip()
    if not nome:
        raise ErroAmbulatorial("Informe o instrumento de triagem.")
    score = None if pontuacao_total in (None, "") else numero(pontuacao_total, "pontuação")
    cur = conn.execute(
        """INSERT INTO Consulta_Triagens
           (id_consulta, instrumento, versao, pontuacao_total, classificacao, resultado_json, origem, criado_em)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (id_consulta, nome, str(versao or "").strip(), score, str(classificacao or "").strip(), _json(resultado),
         str(origem or "").strip(), datetime.now().isoformat(timespec="seconds")),
    )
    return int(cur.lastrowid)


def detalhar_dri_2023_ciclo_vida(
    idade_anos, sexo, peso_kg, altura_cm, nivel_atividade="inativo",
    condicao_reprodutiva=None, semanas_gestacao=None,
    imc_pre_gestacional=None, meses_posparto=None, tipo_amamentacao=None,
):
    """Retorna a memória reproduzível da mesma equação DRI 2023 usada no cálculo.

    Os coeficientes e limites são os mesmos de calcular_dri_2023_ciclo_vida;
    esta função não cria uma segunda regra clínica.
    """
    resultado = calcular_dri_2023_ciclo_vida(
        idade_anos, sexo, peso_kg, altura_cm, nivel_atividade,
        condicao_reprodutiva=condicao_reprodutiva,
        semanas_gestacao=semanas_gestacao,
        imc_pre_gestacional=imc_pre_gestacional,
        meses_posparto=meses_posparto,
        tipo_amamentacao=tipo_amamentacao,
    )
    idade = numero(idade_anos, "idade")
    peso = numero(peso_kg, "peso em kg")
    altura = numero(altura_cm, "altura em cm")
    sexo_norm = normalizar_sexo(sexo)
    pal = str(nivel_atividade or "").strip().casefold()
    condicao = str(condicao_reprodutiva or "").strip().casefold()
    aliases = {
        "não se aplica": "nao_se_aplica", "nao se aplica": "nao_se_aplica",
        "nao_se_aplica": "nao_se_aplica", "não gestante/não lactante": "nao_se_aplica",
        "nao gestante/nao lactante": "nao_se_aplica",
        "gestante": "gestante", "lactante": "lactante",
    }
    condicao = aliases.get(condicao, condicao)
    if sexo_norm == "H" and not condicao:
        condicao = "nao_se_aplica"

    if condicao == "gestante" and numero(semanas_gestacao, "semanas de gestação") > 13:
        semanas = numero(semanas_gestacao, "semanas de gestação")
        deposito_por_imc = {
            "baixo_peso": 300.0, "eutrofia": 200.0,
            "sobrepeso": 150.0, "obesidade": -50.0,
        }
        categoria = str(imc_pre_gestacional or "").strip().casefold()
        categoria = {
            "baixo peso": "baixo_peso", "normal": "eutrofia",
            "sobrepeso": "sobrepeso", "obesidade": "obesidade",
        }.get(categoria, categoria)
        deposito = deposito_por_imc[categoria]
        coeficientes = {
            "inativo": (1131.20, -2.04, 0.34, 12.15),
            "pouco_ativo": (693.35, -2.04, 5.73, 10.20),
            "ativo": (-223.84, -2.04, 13.23, 8.15),
            "muito_ativo": (-779.72, -2.04, 18.45, 8.73),
        }
        a, b, c, d = coeficientes[pal]
        formula = "EER = a + b × idade + c × estatura(cm) + d × peso(kg) + 9,16 × semanas + deposição"
        substituicao = (
            f"EER = {a:.2f} + ({b:.2f} × {idade:g}) + ({c:.2f} × {altura:g}) + "
            f"({d:.2f} × {peso:g}) + (9,16 × {semanas:g}) + ({deposito:.0f})"
        )
        complemento = f"Deposição energética aplicada pela categoria de IMC pré-gestacional ({categoria}): {deposito:.0f} kcal/dia."
        equacao = "EER DRI 2023 para gestação, 2º/3º trimestre."
    else:
        a, b, c, d = DRI_2023_ADULTOS[sexo_norm][pal]
        base_formula = "EER = a + b × idade + c × estatura(cm) + d × peso(kg)"
        base_substituicao = (
            f"EER = {a:.2f} + ({b:.2f} × {idade:g}) + "
            f"({c:.2f} × {altura:g}) + ({d:.2f} × {peso:g})"
        )
        base = a + b * idade + c * altura + d * peso
        if condicao == "lactante":
            meses = numero(meses_posparto, "meses pós-parto")
            tipo = str(tipo_amamentacao or "").strip().casefold()
            adicional = 400.0 if meses <= 6 and tipo == "exclusiva" else 380.0
            formula = base_formula + " + adicional de lactação"
            substituicao = base_substituicao + f" + {adicional:.0f}"
            complemento = (
                f"EER adulta de base: {base:.2f} kcal/dia; adicional de lactação: "
                f"{adicional:.0f} kcal/dia ({tipo}, {meses:g} mês(es) pós-parto)."
            )
            equacao = "EER DRI 2023 para lactação, conforme período e padrão de amamentação."
        elif condicao == "gestante":
            formula = base_formula
            substituicao = base_substituicao
            complemento = "Até 13 semanas: equação feminina adulta de base, sem adicional gestacional."
            equacao = "EER DRI 2023 para gestação até 13 semanas."
        else:
            formula = base_formula
            substituicao = base_substituicao
            complemento = "Equação EER para adultos, conforme sexo e nível de atividade física."
            equacao = "EER DRI 2023 para adultos (Tabela 5-16)."

    return {
        "referencia": "NASEM, 2023 — Dietary Reference Intakes for Energy, Tabela 5-16 e equações específicas de ciclo de vida.",
        "equacao": equacao,
        "formula": formula,
        "substituicao": substituicao,
        "complemento": complemento,
        "resultado_kcal_dia": resultado,
        "resultado_arredondado_kcal_dia": round(resultado),
        "entradas": {
            "idade_anos": idade, "sexo": sexo_norm, "peso_kg": peso,
            "altura_cm": altura, "nivel_atividade": pal,
            "condicao_reprodutiva": condicao,
        },
    }
