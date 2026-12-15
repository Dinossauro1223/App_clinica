# -*- coding: utf-8 -*-
"""Armazenamento de token institucional no Gerenciador de Credenciais do Windows.

Nenhum token é escrito em arquivo de configuração, log ou banco SQLite.
Em outros sistemas operacionais, o armazenamento persistente é recusado.
"""
from __future__ import annotations

import ctypes
import hashlib
import sys
from ctypes import wintypes


class ErroCredencial(ValueError):
    """Falha ou configuração inválida do cofre de credenciais."""


CRED_TYPE_GENERIC = 1
CRED_PERSIST_LOCAL_MACHINE = 2
ERROR_NOT_FOUND = 1168
CRED_MAX_CREDENTIAL_BLOB_SIZE = 2560


class _CREDENTIAL(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD),
        ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR),
        ("Comment", wintypes.LPWSTR),
        ("LastWritten", wintypes.FILETIME),
        ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
        ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    ]


class _WindowsCredentialApi:
    def __init__(self):
        if sys.platform != "win32":
            raise ErroCredencial(
                "O armazenamento persistente de credenciais está disponível apenas no Windows."
            )
        self._advapi = ctypes.WinDLL("Advapi32.dll", use_last_error=True)
        self._advapi.CredWriteW.argtypes = [ctypes.POINTER(_CREDENTIAL), wintypes.DWORD]
        self._advapi.CredWriteW.restype = wintypes.BOOL
        self._advapi.CredReadW.argtypes = [
            wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
            ctypes.POINTER(ctypes.POINTER(_CREDENTIAL)),
        ]
        self._advapi.CredReadW.restype = wintypes.BOOL
        self._advapi.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
        self._advapi.CredDeleteW.restype = wintypes.BOOL
        self._advapi.CredFree.argtypes = [ctypes.c_void_p]
        self._advapi.CredFree.restype = None

    def gravar(self, alvo, segredo):
        dados = segredo.encode("utf-8")
        if len(dados) > CRED_MAX_CREDENTIAL_BLOB_SIZE:
            raise ErroCredencial("O token excede o limite do Gerenciador de Credenciais do Windows.")
        buffer = ctypes.create_string_buffer(dados)
        item = _CREDENTIAL()
        item.Type = CRED_TYPE_GENERIC
        item.TargetName = alvo
        item.CredentialBlobSize = len(dados)
        item.CredentialBlob = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte))
        item.Persist = CRED_PERSIST_LOCAL_MACHINE
        item.UserName = "NutriLab"
        if not self._advapi.CredWriteW(ctypes.byref(item), 0):
            raise ErroCredencial(
                "O Windows recusou o armazenamento da credencial (código "
                + str(ctypes.get_last_error()) + ")."
            )

    def ler(self, alvo):
        ponteiro = ctypes.POINTER(_CREDENTIAL)()
        if not self._advapi.CredReadW(alvo, CRED_TYPE_GENERIC, 0, ctypes.byref(ponteiro)):
            codigo = ctypes.get_last_error()
            if codigo == ERROR_NOT_FOUND:
                return None
            raise ErroCredencial(
                "O Windows não conseguiu ler a credencial (código " + str(codigo) + ")."
            )
        try:
            tamanho = ponteiro.contents.CredentialBlobSize
            conteudo = ctypes.string_at(ponteiro.contents.CredentialBlob, tamanho)
            try:
                return conteudo.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise ErroCredencial("A credencial armazenada não está em UTF-8 válido.") from exc
        finally:
            self._advapi.CredFree(ponteiro)

    def apagar(self, alvo):
        if self._advapi.CredDeleteW(alvo, CRED_TYPE_GENERIC, 0):
            return True
        codigo = ctypes.get_last_error()
        if codigo == ERROR_NOT_FOUND:
            return False
        raise ErroCredencial(
            "O Windows não conseguiu remover a credencial (código " + str(codigo) + ")."
        )


def _alvo(endpoint):
    valor = str(endpoint or "").strip()
    if not valor or len(valor) > 2048 or any(ord(ch) < 32 for ch in valor):
        raise ErroCredencial("Informe um endpoint válido para associar à credencial.")
    digest = hashlib.sha256(valor.encode("utf-8")).hexdigest()
    return "NutriLab/Arquivamento/v1/" + digest


def salvar_token(endpoint, token, *, api=None):
    segredo = str(token or "")
    if not segredo.strip():
        raise ErroCredencial("O token institucional não pode estar vazio.")
    backend = api or _WindowsCredentialApi()
    backend.gravar(_alvo(endpoint), segredo)


def obter_token(endpoint, *, api=None):
    backend = api or _WindowsCredentialApi()
    return backend.ler(_alvo(endpoint))


def remover_token(endpoint, *, api=None):
    backend = api or _WindowsCredentialApi()
    return backend.apagar(_alvo(endpoint))
