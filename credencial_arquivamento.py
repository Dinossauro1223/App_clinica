# -*- coding: utf-8 -*-
"""Armazenamento de token institucional no Gerenciador de Credenciais do Windows.

Não há fallback para arquivos, registro ou armazenamento em texto simples.
O backend pode ser injetado nos testes; em produção, somente Windows é aceito.
"""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes


TARGET_CREDENCIAL = "NutriLab/ArquivamentoInstitucional"
CRED_TYPE_GENERIC = 1
CRED_PERSIST_LOCAL_MACHINE = 2
ERROR_NOT_FOUND = 1168
MAX_BLOB_BYTES = 2560


class ErroCredencialArquivamento(ValueError):
    """Falha ao acessar ou validar a credencial institucional."""


class _CREDENTIALW(ctypes.Structure):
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


class _WindowsCredentialBackend:
    def __init__(self):
        if sys.platform != "win32":
            raise ErroCredencialArquivamento(
                "O armazenamento protegido está disponível somente no Windows."
            )
        self._advapi = ctypes.WinDLL("Advapi32.dll", use_last_error=True)
        self._advapi.CredWriteW.argtypes = [ctypes.POINTER(_CREDENTIALW), wintypes.DWORD]
        self._advapi.CredWriteW.restype = wintypes.BOOL
        self._advapi.CredReadW.argtypes = [
            wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
            ctypes.POINTER(ctypes.POINTER(_CREDENTIALW)),
        ]
        self._advapi.CredReadW.restype = wintypes.BOOL
        self._advapi.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
        self._advapi.CredDeleteW.restype = wintypes.BOOL
        self._advapi.CredFree.argtypes = [ctypes.c_void_p]
        self._advapi.CredFree.restype = None

    def salvar(self, alvo, segredo):
        blob = segredo.encode("utf-8")
        buffer = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
        cred = _CREDENTIALW()
        cred.Type = CRED_TYPE_GENERIC
        cred.TargetName = alvo
        cred.CredentialBlobSize = len(blob)
        cred.CredentialBlob = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte))
        cred.Persist = CRED_PERSIST_LOCAL_MACHINE
        cred.UserName = "NutriLab"
        if not self._advapi.CredWriteW(ctypes.byref(cred), 0):
            raise ErroCredencialArquivamento(
                "O Windows não conseguiu salvar a credencial no Gerenciador de Credenciais."
            )

    def obter(self, alvo):
        ponteiro = ctypes.POINTER(_CREDENTIALW)()
        if not self._advapi.CredReadW(alvo, CRED_TYPE_GENERIC, 0, ctypes.byref(ponteiro)):
            codigo = ctypes.get_last_error()
            if codigo == ERROR_NOT_FOUND:
                return None
            raise ErroCredencialArquivamento(
                "O Windows não conseguiu ler a credencial armazenada."
            )
        try:
            cred = ponteiro.contents
            if cred.CredentialBlobSize > MAX_BLOB_BYTES:
                raise ErroCredencialArquivamento("A credencial armazenada excede o tamanho permitido.")
            dados = ctypes.string_at(cred.CredentialBlob, cred.CredentialBlobSize)
            try:
                return dados.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise ErroCredencialArquivamento("A credencial armazenada está em formato inválido.") from exc
        finally:
            self._advapi.CredFree(ctypes.cast(ponteiro, ctypes.c_void_p))

    def remover(self, alvo):
        if not self._advapi.CredDeleteW(alvo, CRED_TYPE_GENERIC, 0):
            codigo = ctypes.get_last_error()
            if codigo != ERROR_NOT_FOUND:
                raise ErroCredencialArquivamento(
                    "O Windows não conseguiu remover a credencial armazenada."
                )


class CredencialArquivamento:
    """Fachada segura; não grava credenciais fora do cofre do Windows."""

    def __init__(self, backend=None, alvo=TARGET_CREDENCIAL):
        self._backend = backend if backend is not None else _WindowsCredentialBackend()
        self._alvo = alvo

    def salvar(self, token):
        if not isinstance(token, str) or not token.strip():
            raise ErroCredencialArquivamento("Informe um token institucional válido.")
        token = token.strip()
        if len(token.encode("utf-8")) > MAX_BLOB_BYTES:
            raise ErroCredencialArquivamento("O token excede o tamanho máximo permitido.")
        self._backend.salvar(self._alvo, token)

    def obter(self):
        token = self._backend.obter(self._alvo)
        if token is not None and (not isinstance(token, str) or not token.strip()):
            raise ErroCredencialArquivamento("A credencial armazenada está vazia ou inválida.")
        return token

    def remover(self):
        self._backend.remover(self._alvo)
