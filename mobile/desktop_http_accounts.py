# -*- coding: utf-8 -*-
"""Operações HTTP de administração das contas compartilhadas do NutriLab.

Este módulo não abre o banco operacional mobile. As permissões e validações
continuam centralizadas nos handlers autenticados do servidor.
"""

PERFIS_COMPARTILHADOS = frozenset({
    "copa",
    "estoque_cozinha",
    "estoque_almox",
})


def _id_usuario(valor):
    if isinstance(valor, bool):
        raise ValueError("Identificador de usuário inválido.")
    try:
        uid = int(valor)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("Identificador de usuário inválido.") from None
    if uid <= 0:
        raise ValueError("Identificador de usuário inválido.")
    return uid


def listar_contas_compartilhadas(api):
    """Consulta contas do servidor e retorna somente perfis compartilhados."""
    resposta = api.get("admin/usuarios")
    usuarios = resposta.get("usuarios") if isinstance(resposta, dict) else None
    if not isinstance(usuarios, list):
        raise ValueError("O servidor retornou uma lista de contas inválida.")

    contas = []
    for usuario in usuarios:
        if not isinstance(usuario, dict):
            continue
        perfil = str(usuario.get("perfil") or "").strip()
        if perfil not in PERFIS_COMPARTILHADOS:
            continue
        contas.append({
            "id": _id_usuario(usuario.get("id")),
            "login": str(usuario.get("login") or ""),
            "nome": str(usuario.get("nome") or ""),
            "perfil": perfil,
            "ativo": bool(usuario.get("ativo")),
            "criado_em": usuario.get("criado_em"),
        })
    contas.sort(key=lambda item: (item["perfil"], item["nome"].casefold(), item["id"]))
    return contas


def criar_conta_compartilhada(api, login, nome, perfil, senha):
    """Cria uma conta operacional pelo endpoint autenticado do servidor."""
    login = str(login or "").strip()
    nome = str(nome or "").strip()
    perfil = str(perfil or "").strip()
    if not login or not nome:
        raise ValueError("Informe nome e login da conta.")
    if perfil not in PERFIS_COMPARTILHADOS:
        raise ValueError("Perfil de conta compartilhada inválido.")
    if not isinstance(senha, str) or len(senha) < 6:
        raise ValueError("A senha precisa ter pelo menos 6 caracteres.")
    return api.post("admin/usuarios", {
        "login": login,
        "nome": nome,
        "perfil": perfil,
        "id_setor": None,
        "senha": senha,
    })


def alterar_estado_conta_compartilhada(api, id_usuario, ativo):
    """Ativa/desativa conta compartilhada sem acessar SQLite remotamente."""
    uid = _id_usuario(id_usuario)
    if not isinstance(ativo, bool):
        raise ValueError("O estado da conta precisa ser booleano.")
    return api.post("admin/usuarios/%d" % uid, {"ativo": ativo})


def redefinir_senha_conta_compartilhada(api, id_usuario, senha):
    """Redefine a senha de uma conta compartilhada no servidor."""
    uid = _id_usuario(id_usuario)
    if not isinstance(senha, str) or len(senha) < 6:
        raise ValueError("A senha precisa ter pelo menos 6 caracteres.")
    return api.post("admin/usuarios/%d" % uid, {"senha": senha})
