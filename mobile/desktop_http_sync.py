# -*- coding: utf-8 -*-
"""Migração HTTP do envio de catálogo e mapa do desktop.

O módulo não abre o banco mobile. Ele lê somente o banco clínico local, usa o
cliente HTTP autenticado e persiste operações mutáveis no outbox antes do POST.
"""
import json
from datetime import date
from contextlib import closing

import mapa_db
import integracao_mobile as im
from mobile import desktop_http_outbox as outbox
from mobile.api_client import ErroTransporte


_LIMITE_HTTP = 900_000


def _iso_data(valor):
    try:
        return date.fromisoformat(str(valor)).isoformat()
    except (TypeError, ValueError):
        raise im.ErroMobile("Informe a data no formato AAAA-MM-DD.") from None


def _validar_payload_http(payload):
    bruto = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
    if len(bruto) > _LIMITE_HTTP:
        raise im.ErroMobile(
            "A sincronização excede o limite de 900 KB por requisição. "
            "Divida o envio por setor ou reduza os dados anexados."
        )
    return bruto


def _erro_http_codigo(exc):
    status = getattr(exc, "status", None)
    if status is not None:
        return "http_%d" % int(status)
    if isinstance(exc, (ErroTransporte, TimeoutError, OSError)):
        return "falha_transporte"
    return "falha_requisicao"


def _registrar_falha(db, operation_id, exc):
    codigo = _erro_http_codigo(exc)
    status = getattr(exc, "status", None)
    if status in (400, 409, 413, 422):
        outbox.rejeitar(db, operation_id, codigo)
    else:
        outbox.registrar_tentativa(db, operation_id, codigo)


def _usuario_admin(api):
    resposta = api.usuario_atual()
    usuario = resposta.get("usuario") if isinstance(resposta, dict) else None
    if not isinstance(usuario, dict) or not usuario.get("id"):
        raise im.ErroMobile("A sessão HTTP não identificou um usuário válido. Entre novamente.")
    if usuario.get("perfil") != "admin":
        raise im.ErroMobile(
            "A sincronização do mapa e do catálogo exige uma conta administradora."
        )
    return usuario


def _catalogo_local(db):
    campos = (
        "id_suplemento", "nome", "modulo", "emb_qtd", "emb_un",
        "kcal_100", "ptn_100", "lip_100", "carb_100", "sod_100",
        "gramas_por_medida", "rotulo_medida", "dose_ref",
        "unidade_dose_ref", "volume_final_ref_ml",
    )
    saida = []
    for item in mapa_db.listar_suplementos(db, apenas_ativos=True):
        saida.append({campo: item.get(campo) for campo in campos})
    return saida


def _catalogos_equivalentes(local, remoto):
    campos_texto = ("nome", "modulo", "emb_un", "rotulo_medida", "unidade_dose_ref")
    campos_num = (
        "emb_qtd", "kcal_100", "ptn_100", "lip_100", "carb_100",
        "sod_100", "gramas_por_medida", "dose_ref", "volume_final_ref_ml",
    )

    def normalizar(itens):
        saida = []
        for item in itens or []:
            linha = {"id_suplemento": int(item["id_suplemento"])}
            for campo in campos_texto:
                valor = item.get(campo)
                linha[campo] = str(valor).strip() if valor not in (None, "") else None
            for campo in campos_num:
                valor = item.get(campo)
                if valor in (None, ""):
                    linha[campo] = None
                else:
                    try:
                        linha[campo] = round(float(valor), 6)
                    except (TypeError, ValueError, OverflowError):
                        return None
            saida.append(linha)
        return sorted(saida, key=lambda item: item["id_suplemento"])

    a, b = normalizar(local), normalizar(remoto)
    return a is not None and b is not None and a == b


def _processar_catalogo_pendente(db, api, usuario_id, payload=None):
    chave = "catalogo_ativo|usuario:%s" % usuario_id
    pendentes = outbox.listar_pendentes(
        db, "desktop_suplementos", chave, limite=1000
    )
    operation_id = None
    if payload is not None:
        # Evita um POST e uma reconstrução completa do catálogo a cada abertura
        # do painel quando o servidor já possui exatamente os dados locais.
        # Se houver operações incertas na fila, processa-as primeiro com os IDs
        # originais; não as descarta com base apenas em uma leitura posterior.
        if pendentes:
            operation_id = outbox.enfileirar(
                db, "desktop_suplementos", chave, payload
            )
        else:
            atual = api.get("suplementos").get("suplementos", [])
            if not _catalogos_equivalentes(payload.get("suplementos", []), atual):
                operation_id = outbox.enfileirar(
                    db, "desktop_suplementos", chave, payload
                )
    resultados = []
    for operacao in outbox.listar_pendentes(
        db, "desktop_suplementos", chave, limite=1000
    ):
        op_id = operacao["operation_id"]
        corpo = operacao["payload"]
        try:
            resposta = api.post(
                "admin/desktop/suplementos/sincronizar",
                corpo,
                operation_id=op_id,
            )
            esperado = sorted(
                int(item["id_suplemento"])
                for item in corpo.get("suplementos", [])
            )
            publicado = api.get("suplementos")
            recebido = sorted(
                int(item["id_suplemento"])
                for item in (publicado.get("suplementos") or [])
            )
            if esperado != recebido:
                raise im.ErroMobile(
                    "O servidor recebeu o catálogo, mas a leitura de conferência "
                    "não corresponde aos IDs enviados."
                )
            outbox.confirmar(
                db,
                op_id,
                {
                    "sincronizados": resposta.get("sincronizados", 0),
                    "ids_conferidos": len(recebido),
                },
            )
            resultados.append(resposta)
        except Exception as exc:
            if isinstance(exc, im.ErroMobile):
                outbox.registrar_tentativa(db, op_id, "conferencia_divergente")
                raise
            _registrar_falha(db, op_id, exc)
            raise im.ErroMobile(
                "Não foi possível sincronizar o catálogo de suplementos por HTTP. "
                "A operação permanece identificada na fila local para retomada."
            ) from exc
    return {
        "operation_id": operation_id,
        "sincronizados": sum(int(r.get("sincronizados", 0)) for r in resultados),
        "operacoes_confirmadas": len(resultados),
    }


def _mapa_servidor(api, setor_id, data_iso):
    resposta = api.get(
        "mapa",
        parametros={"setor": setor_id, "data": data_iso},
    )
    linhas = resposta.get("linhas") if isinstance(resposta, dict) else None
    if not isinstance(linhas, list):
        raise im.ErroMobile("O servidor retornou um mapa em formato inesperado.")
    return {str(linha.get("codigo") or "").strip(): linha for linha in linhas}


def _assinatura_enviada(linha, data_iso):
    # linhamapa() do servidor expõe data_base para normalizar suplementos cuja
    # data de início histórica coincide com a data do snapshot. Repete a mesma
    # normalização antes de comparar a assinatura do payload.
    base = dict(linha)
    base.pop("codigo", None)
    base["data_base"] = data_iso
    return im._assinatura(base)


def _snapshot_equivalente(data_iso, linhas_enviadas, linhas_servidor):
    """Retorna True somente quando todas as assinaturas locais já existem no servidor."""
    if len(linhas_servidor) < len(linhas_enviadas):
        return False
    for linha in linhas_enviadas:
        codigo = str(linha.get("codigo") or "").strip()
        remota = linhas_servidor.get(codigo)
        if not remota:
            return False
        if im._assinatura(remota) != _assinatura_enviada(linha, data_iso):
            return False
    return True


def _marcar_confirmados(db, data_iso, nome_setor, linhas_enviadas, linhas_servidor):
    confirmados, divergentes = 0, 0
    with closing(mapa_db.conectar(db)) as c:
        for linha in linhas_enviadas:
            codigo = str(linha.get("codigo") or "").strip()
            servidor = linhas_servidor.get(codigo)
            if not servidor:
                divergentes += 1
                continue
            assinatura = im._assinatura(servidor)
            if assinatura != _assinatura_enviada(linha, data_iso):
                divergentes += 1
                continue
            ocupado = bool(
                linha.get("nome")
                or linha.get("id_paciente")
            )
            c.execute(
                """INSERT OR REPLACE INTO Mobile_Visto
                   (data,setor,leito,assinatura) VALUES(?,?,?,?)""",
                (data_iso, nome_setor, codigo, assinatura),
            )
            c.execute(
                """INSERT OR REPLACE INTO Mobile_Enviado
                   (setor,leito,com_paciente,data) VALUES(?,?,?,?)""",
                (nome_setor, codigo, 1 if ocupado else 0, data_iso),
            )
            confirmados += 1
        c.commit()
    return confirmados, divergentes


def _processar_mapa_pendente(db, api, usuario_id, nome_setor, data_iso):
    chave = "%s|%s|usuario:%s" % (nome_setor, data_iso, usuario_id)
    resultados = []
    for operacao in outbox.listar_pendentes(
        db, "desktop_mapa", chave, limite=1000
    ):
        operation_id = operacao["operation_id"]
        payload = operacao["payload"]
        try:
            resposta = api.post(
                "admin/desktop/mapa/sincronizar",
                payload,
                operation_id=operation_id,
            )
            setor_id = resposta.get("setor")
            if not setor_id:
                raise im.ErroMobile(
                    "O servidor aceitou o envio, mas não retornou o identificador do setor."
                )
            mapa = _mapa_servidor(api, setor_id, data_iso)
            confirmados, divergentes = _marcar_confirmados(
                db, data_iso, nome_setor, payload.get("linhas", []), mapa
            )
            outbox.confirmar(
                db,
                operation_id,
                {
                    "setor": setor_id,
                    "leitos_recebidos": resposta.get("leitos_recebidos", 0),
                    "aviso_criado": bool(resposta.get("aviso_criado")),
                    "leitos_confirmados": confirmados,
                    "divergentes": divergentes,
                },
            )
            resultados.append({
                "setor": nome_setor,
                "leitos": resposta.get("sincronizacao", {}).get("ok", 0),
                "confirmados": confirmados,
                "divergentes": divergentes,
                "aviso_criado": bool(resposta.get("aviso_criado")),
                "operation_id": operation_id,
            })
        except Exception as exc:
            if isinstance(exc, im.ErroMobile):
                outbox.registrar_tentativa(db, operation_id, "conferencia_divergente")
                raise
            _registrar_falha(db, operation_id, exc)
            raise im.ErroMobile(
                "Falha ao sincronizar o mapa do setor %s por HTTP. "
                "A operação permanece na fila local e pode ser retomada com o mesmo identificador."
                % nome_setor
            ) from exc
    return resultados


def enviar_mapa_http(db, api, data_iso, id_setor=None, texto=None):
    """Envia catálogo e snapshots por HTTP, sem abrir o banco mobile.

    Exige sessão de administrador. Operações POST são persistidas no outbox
    antes da chamada; uma falha de transporte mantém o mesmo operation_id.
    Um leito só é marcado como visto/enviado após GET do mapa e comparação
    integral da assinatura com o payload confirmado pelo servidor.
    """
    data_iso = _iso_data(data_iso)
    im.garantir_tabelas(db)
    usuario = _usuario_admin(api)
    usuario_id = int(usuario["id"])

    catalogo = _catalogo_local(db)
    resultado_catalogo = {"sincronizados": 0, "operacoes_confirmadas": 0}
    payload_catalogo = {"suplementos": catalogo} if catalogo else None
    if payload_catalogo is not None:
        _validar_payload_http(payload_catalogo)
    resultado_catalogo = _processar_catalogo_pendente(
        db, api, usuario_id, payload_catalogo
    )

    grupos = {}
    for item in mapa_db.mapa_do_dia(db, data_iso, id_setor):
        grupos.setdefault(item["leito"]["setor"], []).append(item)
    if not grupos:
        return {
            "catalogo": resultado_catalogo,
            "setores": [],
            "sem_leitos": True,
        }

    setores_servidor = api.get("setores").get("setores", [])
    setores_por_nome = {
        str(item.get("nome") or "").strip().casefold(): int(item["id"])
        for item in setores_servidor
        if item.get("id") is not None and item.get("nome")
    }
    resultados = []
    for nome_setor, itens in sorted(grupos.items()):
        setor_id = setores_por_nome.get(str(nome_setor).strip().casefold())
        vivo_por_codigo = {}
        if setor_id:
            vivo_por_codigo = _mapa_servidor(api, setor_id, data_iso)

        linhas = []
        for item in itens:
            codigo = str(item["leito"]["codigo"]).strip()
            registro = item.get("registro")
            if registro:
                linha = {
                    "codigo": codigo,
                    **im._linha_mobile(registro, vivo_por_codigo.get(codigo, {})),
                }
            else:
                ultimo = mapa_db.ultimo_registro_leito(
                    db, item["leito"]["id_leito"], data_iso
                )
                linha = {
                    "codigo": codigo,
                    "nome": "",
                    "ocupado": 0,
                    "atualizado_em": (ultimo or {}).get("atualizado_em"),
                    "alta_em": (ultimo or {}).get("alta_em"),
                }
            linhas.append(linha)

        payload = {
            "setor": nome_setor,
            "data": data_iso,
            "texto": str(texto or "").strip()[:300],
            "linhas": linhas,
        }
        _validar_payload_http(payload)
        chave = "%s|%s|usuario:%s" % (nome_setor, data_iso, usuario_id)
        pendentes = outbox.listar_pendentes(
            db, "desktop_mapa", chave, limite=1000
        )
        # Se o snapshot já é idêntico, marca a confirmação local sem criar um
        # novo POST a cada ciclo automático de 30 segundos. Pendências incertas
        # sempre são retomadas primeiro, mesmo que o estado remoto pareça igual.
        if (
            not pendentes
            and setor_id
            and _snapshot_equivalente(data_iso, linhas, vivo_por_codigo)
        ):
            confirmados, divergentes = _marcar_confirmados(
                db, data_iso, nome_setor, linhas, vivo_por_codigo
            )
            resultados.append({
                "setor": nome_setor,
                "leitos": 0,
                "confirmados": confirmados,
                "divergentes": divergentes,
                "aviso_criado": False,
                "sem_mudancas": True,
                "operation_id": None,
            })
            continue

        outbox.enfileirar(db, "desktop_mapa", chave, payload)
        resultados.extend(
            _processar_mapa_pendente(db, api, usuario_id, nome_setor, data_iso)
        )

    return {
        "catalogo": resultado_catalogo,
        "setores": resultados,
        "sem_leitos": False,
    }
