# -*- coding: utf-8 -*-
"""Sincronização HTTP do catálogo de Almoxarifado e espelho nutricional.

O serviço lê somente o banco clínico local. O catálogo e o último saldo do
Almoxarifado são consultados pela API; operações de criação/edição usam outbox
durável e mantêm o mesmo operation_id em caso de resposta perdida.
"""
import unicodedata
from contextlib import closing

import almox_db as adb
import gestao_alimentar_db as gadb
from mobile import desktop_http_outbox as outbox
from mobile.api_client import ErroAPI, ErroTransporte


_TIPO_OUTBOX = "desktop_almox_item"
_CATEGORIA_PADRAO = "Gêneros alimentícios"
_CATEGORIAS = {
    "Gêneros alimentícios",
    "Grãos e cereais",
    "Hortifrúti",
    "Carnes e proteínas",
    "Laticínios",
    "Temperos e condimentos",
    "Dietas enterais",
    "Suplementos",
    "Materiais",
    "Limpeza",
    "Outros",
}


class ErroAlmoxHTTP(Exception):
    """Falha na sincronização HTTP do catálogo do Almoxarifado."""


def _normalizar_texto(valor):
    return "".join(
        caractere
        for caractere in unicodedata.normalize("NFKD", str(valor or "").casefold())
        if not unicodedata.combining(caractere)
    ).strip()


def _numero(valor):
    if valor in (None, ""):
        return None
    try:
        return round(float(valor), 7)
    except (TypeError, ValueError, OverflowError):
        return None


def _item_local_para_api(item, existente=None):
    nome = str(item.get("nome") or "").strip()
    unidade = str(item.get("unidade") or "").strip()
    categoria = str(item.get("categoria") or _CATEGORIA_PADRAO).strip()
    if not nome or not unidade:
        raise ValueError("Nome e unidade são obrigatórios.")
    if len(nome) > 160 or len(unidade) > 32:
        raise ValueError("Nome ou unidade excedem o limite aceito pelo servidor.")
    if categoria not in _CATEGORIAS:
        raise ValueError("Categoria inválida no item %s." % nome)

    tbca_id = str(item.get("tbca_id") or "").strip() or None
    if (
        tbca_id is None
        and existente
        and not bool(item.get("tbca_vinculo_definido", 0))
    ):
        tbca_id = str(existente.get("tbca_id") or "").strip() or None

    # O servidor canonicaliza embalagens antes de gravar: kg/mg -> g e L -> mL.
    # Enviar já na unidade canônica evita que uma leitura posterior pareça uma
    # alteração e gere uma segunda operação depois de uma resposta perdida.
    embalagem_qtd = _numero(item.get("embalagem_qtd"))
    embalagem_un = str(item.get("embalagem_un") or "").strip().lower() or None
    if embalagem_qtd is None:
        embalagem_un = None
    else:
        fatores = {
            "g": (1.0, "g"),
            "kg": (1000.0, "g"),
            "mg": (0.001, "g"),
            "ml": (1.0, "ml"),
            "l": (1000.0, "ml"),
            "un": (1.0, "un"),
        }
        if embalagem_un not in fatores:
            raise ValueError(
                "Unidade de embalagem inválida para %s: use g, kg, mg, mL, L ou un."
                % nome
            )
        fator, embalagem_un = fatores[embalagem_un]
        embalagem_qtd = _numero(embalagem_qtd * fator)

    return {
        "nome": nome,
        "unidade": unidade,
        "preco_unitario": _numero(item.get("valor_unitario")),
        "embalagem_qtd": embalagem_qtd,
        "embalagem_un": embalagem_un,
        "tbca_id": tbca_id,
        "categoria": categoria,
        "validade": str(item.get("validade") or "").strip() or None,
        "ativo": bool(item.get("ativo", 1)),
    }


def _itens_locais(db):
    adb.inicializar(db)
    with closing(adb.conectar(db)) as conexao:
        conexao.executescript(
            """CREATE TABLE IF NOT EXISTS Almox_Mobile_Vinculos(
                   id_item_desktop INTEGER PRIMARY KEY,
                   id_item_mobile INTEGER NOT NULL UNIQUE,
                   sincronizado_em TEXT NOT NULL
               );"""
        )
        conexao.commit()
        return [
            dict(linha)
            for linha in conexao.execute(
                "SELECT * FROM Almox_Itens ORDER BY id_item"
            ).fetchall()
        ]


def _vinculos_locais(db):
    with closing(adb.conectar(db)) as conexao:
        return {
            int(linha["id_item_desktop"]): int(linha["id_item_mobile"])
            for linha in conexao.execute(
                "SELECT id_item_desktop,id_item_mobile FROM Almox_Mobile_Vinculos"
            ).fetchall()
        }


def _salvar_vinculo(db, id_local, id_remoto, tbca_preservado=None):
    from datetime import datetime

    agora = datetime.now().astimezone().isoformat(timespec="seconds")
    with closing(adb.conectar(db)) as conexao:
        conexao.execute(
            """INSERT INTO Almox_Mobile_Vinculos
               (id_item_desktop,id_item_mobile,sincronizado_em)
               VALUES(?,?,?)
               ON CONFLICT(id_item_desktop) DO UPDATE SET
               id_item_mobile=excluded.id_item_mobile,
               sincronizado_em=excluded.sincronizado_em""",
            (int(id_local), int(id_remoto), agora),
        )
        if tbca_preservado:
            conexao.execute(
                """UPDATE Almox_Itens SET tbca_id=?,atualizado_em=?
                   WHERE id_item=? AND (tbca_id IS NULL OR trim(tbca_id)='')""",
                (str(tbca_preservado), agora, int(id_local)),
            )
        conexao.commit()


def _chave_operacao(id_item):
    return "almox_item:%d" % int(id_item)


def _codigo_erro(exc):
    status = getattr(exc, "status", None)
    if status is not None:
        return "http_%d" % int(status)
    if isinstance(exc, (ErroTransporte, TimeoutError, OSError)):
        return "falha_transporte"
    return "falha_requisicao"


def _registrar_falha(db, operation_id, exc):
    status = getattr(exc, "status", None)
    codigo = _codigo_erro(exc)
    if status in (400, 404, 409, 413, 422):
        outbox.rejeitar(db, operation_id, codigo)
    else:
        outbox.registrar_tentativa(db, operation_id, codigo)


def _enviar_operacao_pendente(db, api, operacao):
    operation_id = operacao["operation_id"]
    payload = operacao["payload"] or {}
    acao = payload.get("acao")
    corpo = payload.get("item")
    if not isinstance(corpo, dict) or acao not in ("criar", "atualizar"):
        outbox.rejeitar(db, operation_id, "payload_invalido")
        raise ErroAlmoxHTTP(
            "Há uma operação pendente do catálogo com conteúdo inválido. "
            "Ela foi isolada e precisa de revisão."
        )

    id_local = int(payload.get("id_item_desktop") or 0)
    if not id_local:
        outbox.rejeitar(db, operation_id, "id_local_invalido")
        raise ErroAlmoxHTTP("A operação pendente não contém um ID local válido.")

    try:
        if acao == "criar":
            resposta = api.post(
                "admin/itens", corpo, operation_id=operation_id
            )
            id_remoto = resposta.get("id") if isinstance(resposta, dict) else None
        else:
            id_remoto = int(payload.get("id_item_mobile") or 0)
            if not id_remoto:
                raise ErroAlmoxHTTP(
                    "A atualização pendente não contém o ID remoto do produto."
                )
            resposta = api.post(
                "admin/itens/%d" % id_remoto,
                corpo,
                operation_id=operation_id,
            )
            id_remoto = (
                resposta.get("id", id_remoto)
                if isinstance(resposta, dict) else id_remoto
            )

        if isinstance(id_remoto, bool) or not str(id_remoto or "").isdigit():
            raise ErroAlmoxHTTP(
                "O servidor não confirmou o identificador remoto do produto."
            )
        _salvar_vinculo(db, id_local, int(id_remoto), corpo.get("tbca_id"))
        outbox.confirmar(
            db,
            operation_id,
            {
                "id_item_desktop": id_local,
                "id_item_mobile": int(id_remoto),
                "acao": acao,
            },
        )
        return int(id_remoto)
    except Exception as exc:
        if isinstance(exc, ErroAlmoxHTTP):
            outbox.registrar_tentativa(db, operation_id, "resposta_invalida")
            raise
        _registrar_falha(db, operation_id, exc)
        raise ErroAlmoxHTTP(
            "Não foi possível sincronizar o item %d por HTTP. "
            "A operação permanece na fila local para retomada." % id_local
        ) from exc


def _enviar_pendentes_item(db, api, id_local):
    chave = _chave_operacao(id_local)
    ids = []
    for operacao in outbox.listar_pendentes(
        db, _TIPO_OUTBOX, chave, limite=1000
    ):
        ids.append(
            _enviar_operacao_pendente(db, api, operacao)
        )
    return ids


def _equivalente(payload, item_remoto):
    remoto = {
        "nome": str(item_remoto.get("nome") or "").strip(),
        "unidade": str(item_remoto.get("unidade") or "").strip(),
        "preco_unitario": _numero(item_remoto.get("preco_unitario")),
        "embalagem_qtd": _numero(item_remoto.get("embalagem_qtd")),
        "embalagem_un": str(item_remoto.get("embalagem_un") or "").strip().lower() or None,
        "tbca_id": str(item_remoto.get("tbca_id") or "").strip() or None,
        "categoria": str(item_remoto.get("categoria") or _CATEGORIA_PADRAO).strip(),
        "validade": str(item_remoto.get("validade") or "").strip() or None,
        "ativo": bool(item_remoto.get("ativo", 1)),
    }
    preparado = dict(payload)
    preparado["ativo"] = bool(preparado.get("ativo", True))
    preparado["preco_unitario"] = _numero(preparado.get("preco_unitario"))
    preparado["embalagem_qtd"] = _numero(preparado.get("embalagem_qtd"))
    preparado["embalagem_un"] = str(preparado.get("embalagem_un") or "").strip().lower() or None
    preparado["tbca_id"] = str(preparado.get("tbca_id") or "").strip() or None
    preparado["validade"] = str(preparado.get("validade") or "").strip() or None
    preparado["nome"] = str(preparado.get("nome") or "").strip()
    preparado["unidade"] = str(preparado.get("unidade") or "").strip()
    preparado["categoria"] = str(preparado.get("categoria") or _CATEGORIA_PADRAO).strip()
    return preparado == remoto


def _enfileirar_item(db, id_local, id_remoto, acao, corpo):
    payload = {
        "id_item_desktop": int(id_local),
        "id_item_mobile": int(id_remoto) if id_remoto else None,
        "acao": acao,
        "item": corpo,
    }
    return outbox.enfileirar(
        db,
        _TIPO_OUTBOX,
        _chave_operacao(id_local),
        payload,
    )


def _procurar_correspondente(item, remotos, ja_vinculados):
    nome = _normalizar_texto(item.get("nome"))
    unidade = _normalizar_texto(item.get("unidade"))
    mesmo_nome = [
        remoto for remoto in remotos
        if _normalizar_texto(remoto.get("nome")) == nome
    ]
    correspondentes = [
        remoto for remoto in mesmo_nome
        if _normalizar_texto(remoto.get("unidade")) == unidade
    ]
    correspondentes = [
        remoto for remoto in correspondentes
        if int(remoto.get("id_item") or 0) not in ja_vinculados
    ]
    if len(correspondentes) > 1:
        raise ValueError(
            "Há mais de um produto remoto com o mesmo nome e unidade. "
            "Revise o catálogo antes de sincronizar."
        )
    if correspondentes:
        return correspondentes[0]
    if mesmo_nome:
        raise ValueError(
            "Já existe produto remoto com o mesmo nome e unidade diferente. "
            "Revise o cadastro antes de sincronizar."
        )
    return None


def _espelhar_produtos(db, remotos, vinculos, locais):
    locais_por_id = {int(item["id_item"]): item for item in locais}
    produtos = []
    for remoto in remotos:
        id_remoto = int(remoto.get("id_item") or 0)
        id_local = next(
            (
                id_desktop for id_desktop, id_mobile in vinculos.items()
                if id_mobile == id_remoto
            ),
            None,
        )
        if not id_local or id_local not in locais_por_id:
            continue
        local = locais_por_id[id_local]
        produtos.append(
            {
                "id_item": id_remoto,
                "id_item_desktop": id_local,
                "tipo_item": str(local.get("tipo_item") or "insumo"),
                "nome": remoto.get("nome"),
                "unidade": remoto.get("unidade"),
                "preco_unitario": remoto.get("preco_unitario"),
                "embalagem_qtd": remoto.get("embalagem_qtd"),
                "embalagem_un": remoto.get("embalagem_un"),
                "tbca_id": remoto.get("tbca_id"),
                "qtd": remoto.get("qtd_almox"),
                "data_base": remoto.get("data_almox"),
            }
        )
    gadb.inicializar(db)
    return gadb.sincronizar_produtos_almox(db, produtos)


def sincronizar_catalogo_almox_http(db, api, preservar_preco_remoto=False):
    """Sincroniza itens locais com o catálogo central e mantém os vínculos.

    Todas as operações de escrita passam pela outbox antes do POST. Uma resposta
    perdida é repetida com o mesmo operation_id; os saldos não são enviados nem
    substituídos, pois cada estoque continua com seu próprio livro-razão.
    """
    usuario_atual = api.usuario_atual()
    usuario = usuario_atual.get("usuario") if isinstance(usuario_atual, dict) else None
    if not isinstance(usuario, dict) or usuario.get("perfil") != "admin":
        raise ErroAlmoxHTTP(
            "A sincronização do catálogo exige uma sessão Administrador."
        )

    locais = _itens_locais(db)
    vinculos = _vinculos_locais(db)
    catalogo = api.get("admin/almox/catalogo")
    remotos = catalogo.get("itens") if isinstance(catalogo, dict) else None
    if not isinstance(remotos, list):
        raise ErroAlmoxHTTP("O servidor retornou um catálogo do Almoxarifado inválido.")

    remotos_por_id = {
        int(item["id_item"]): item
        for item in remotos if item.get("id_item") is not None
    }
    ids_vinculados = set(vinculos.values())
    criados = atualizados = 0
    erros = []

    for local in locais:
        id_local = int(local["id_item"])
        chave = _chave_operacao(id_local)
        try:
            # Recupera operações incertas antes de comparar a versão atual do cadastro.
            ids_pendentes = _enviar_pendentes_item(db, api, id_local)
            if ids_pendentes:
                vinculos[id_local] = ids_pendentes[-1]
                ids_vinculados.add(ids_pendentes[-1])
                catalogo = api.get("admin/almox/catalogo")
                remotos = catalogo.get("itens", [])
                remotos_por_id = {
                    int(item["id_item"]): item for item in remotos
                    if item.get("id_item") is not None
                }

            id_remoto = vinculos.get(id_local)
            remoto = remotos_por_id.get(int(id_remoto)) if id_remoto else None
            if id_remoto and remoto is None:
                id_remoto = None

            if remoto is None and id_remoto is None:
                remoto = _procurar_correspondente(
                    local, remotos, ids_vinculados
                )
                if remoto:
                    id_remoto = int(remoto["id_item"])
                    vinculos[id_local] = id_remoto
                    ids_vinculados.add(id_remoto)
                    _salvar_vinculo(
                        db, id_local, id_remoto,
                        remoto.get("tbca_id")
                        if not local.get("tbca_id")
                        and not bool(local.get("tbca_vinculo_definido", 0))
                        else None,
                    )

            if (
                remoto
                and not str(local.get("tbca_id") or "").strip()
                and not bool(local.get("tbca_vinculo_definido", 0))
                and remoto.get("tbca_id")
            ):
                _salvar_vinculo(
                    db, id_local, int(remoto["id_item"]), remoto.get("tbca_id")
                )
                local["tbca_id"] = remoto.get("tbca_id")

            corpo = _item_local_para_api(local, remoto)
            if preservar_preco_remoto and remoto is not None:
                # A pré-sincronização que antecede a réplica dos movimentos
                # não pode publicar o preço médio final local antes dos eventos
                # de compra; isso faria o servidor ponderar as mesmas compras
                # novamente ao aplicar cada movimento.
                corpo["preco_unitario"] = _numero(remoto.get("preco_unitario"))
            if remoto is None:
                operation_id = _enfileirar_item(
                    db, id_local, None, "criar", corpo
                )
                pendentes = outbox.listar_pendentes(
                    db, _TIPO_OUTBOX, chave, limite=1000
                )
                operacao = next(
                    item for item in pendentes
                    if item["operation_id"] == operation_id
                )
                id_remoto = _enviar_operacao_pendente(db, api, operacao)
                vinculos[id_local] = id_remoto
                ids_vinculados.add(id_remoto)
                criados += 1
            elif not _equivalente(corpo, remoto):
                operation_id = _enfileirar_item(
                    db, id_local, id_remoto, "atualizar", corpo
                )
                pendentes = outbox.listar_pendentes(
                    db, _TIPO_OUTBOX, chave, limite=1000
                )
                operacao = next(
                    item for item in pendentes
                    if item["operation_id"] == operation_id
                )
                _enviar_operacao_pendente(db, api, operacao)
                atualizados += 1
        except Exception as exc:
            erros.append({"id_item": id_local, "erro": str(exc)})

    catalogo_final = api.get("admin/almox/catalogo")
    remotos_finais = catalogo_final.get("itens") or []
    espelhados = _espelhar_produtos(
        db, remotos_finais, _vinculos_locais(db), locais
    )
    return {
        "sincronizados": len(_vinculos_locais(db)),
        "criados": criados,
        "atualizados": atualizados,
        "erros": erros,
        "produtos_espelhados": espelhados,
    }


def importar_classificacao_almox_http(db, api):
    """Importa categoria/validade remotas sem apagar valores locais por padrão ou vazio."""
    usuario_atual = api.usuario_atual()
    usuario = usuario_atual.get("usuario") if isinstance(usuario_atual, dict) else None
    if not isinstance(usuario, dict) or usuario.get("perfil") != "admin":
        raise ErroAlmoxHTTP(
            "A importação de classificações exige uma sessão Administrador."
        )

    catalogo = api.get("admin/almox/catalogo")
    remotos = catalogo.get("itens") if isinstance(catalogo, dict) else None
    if not isinstance(remotos, list):
        raise ErroAlmoxHTTP("O servidor retornou um catálogo do Almoxarifado inválido.")
    vinculos = _vinculos_locais(db)
    local_por_remoto = {
        id_mobile: id_desktop for id_desktop, id_mobile in vinculos.items()
    }
    atualizados = sem_vinculo = 0
    from datetime import datetime

    with closing(adb.conectar(db)) as conexao:
        for remoto in remotos:
            id_remoto = int(remoto.get("id_item") or 0)
            id_local = local_por_remoto.get(id_remoto)
            if not id_local:
                continue
            categoria = str(remoto.get("categoria") or "").strip()
            validade = str(remoto.get("validade") or "").strip() or None
            nova_categoria = (
                categoria
                if categoria and categoria != _CATEGORIA_PADRAO
                else None
            )
            if nova_categoria not in (None,) and nova_categoria not in _CATEGORIAS:
                nova_categoria = None
            if nova_categoria is None and validade is None:
                continue
            conexao.execute(
                """UPDATE Almox_Itens
                   SET categoria=COALESCE(?,categoria),
                       validade=COALESCE(?,validade),
                       atualizado_em=?
                   WHERE id_item=?""",
                (
                    nova_categoria,
                    validade,
                    datetime.now().astimezone().isoformat(timespec="seconds"),
                    int(id_local),
                ),
            )
            atualizados += 1
        conexao.commit()

    # Conta vínculos locais que deixaram de existir no servidor sem apagar o item desktop.
    faltantes = set(vinculos.values()) - {
        int(item["id_item"]) for item in remotos if item.get("id_item") is not None
    }
    sem_vinculo = len(faltantes)
    return {"atualizados": atualizados, "sem_vinculo": sem_vinculo}
