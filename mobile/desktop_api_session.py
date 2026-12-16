# -*- coding: utf-8 -*-
"""Sessão administrativa HTTP do desktop, sem persistência de credenciais."""
from threading import RLock

import mapa_db
from mobile.api_client import ClienteAPI


_CHAVE_URL = "desktop_api_url"
_URL_PADRAO = "http://127.0.0.1:8765"


class ErroSessaoDesktop(Exception):
    """Erro de autenticação ou de compatibilidade da sessão desktop."""


class SessaoDesktopAPI:
    """Mantém um ClienteAPI autenticado somente em memória.

    Apenas a origem HTTP é persistida em Mapa_Config. Login, senha, token e
    cabeçalhos de autenticação nunca são gravados no banco local.
    """

    def __init__(self, db_path, cliente_factory=None):
        self.db_path = str(db_path)
        self._cliente_factory = cliente_factory or ClienteAPI
        self._api = None
        self._usuario = None
        self._lock = RLock()

    @property
    def conectada(self):
        with self._lock:
            return bool(self._api and self._api.autenticado and self._usuario)

    @property
    def usuario(self):
        with self._lock:
            return dict(self._usuario) if self._usuario else None

    @property
    def url_configurada(self):
        return str(
            mapa_db.obter_config(self.db_path, _CHAVE_URL, _URL_PADRAO)
            or _URL_PADRAO
        )

    @property
    def cliente(self):
        with self._lock:
            if not self._api or not self._api.autenticado:
                raise ErroSessaoDesktop(
                    "Conecte uma conta administradora ao servidor antes de sincronizar."
                )
            return self._api

    def conectar(self, base_url, login, senha):
        """Autentica e exige perfil administrador antes de trocar a sessão atual."""
        login = str(login or "").strip()
        if not login:
            raise ValueError("Informe o login do administrador.")
        if not isinstance(senha, str) or not senha:
            raise ValueError("Informe a senha do administrador.")

        api = self._cliente_factory(
            str(base_url or "").strip(),
            timeout=8,
            cliente="desktop",
        )
        try:
            capacidades = api.capacidades()
            versoes = (
                capacidades.get("api", {}).get("supported_versions", [])
                if isinstance(capacidades, dict) else []
            )
            if "v1" not in versoes:
                raise ErroSessaoDesktop(
                    "O servidor não anuncia suporte à API v1. Atualize o servidor antes de conectar."
                )

            api.login(login, senha)
            resposta = api.usuario_atual()
            usuario = resposta.get("usuario") if isinstance(resposta, dict) else None
            if not isinstance(usuario, dict) or not usuario.get("id"):
                raise ErroSessaoDesktop(
                    "O servidor não retornou uma identidade de usuário válida."
                )
            if usuario.get("perfil") != "admin":
                raise ErroSessaoDesktop(
                    "A sincronização administrativa do desktop exige uma conta com perfil Administrador."
                )

            # Guarda somente a origem. Nenhum dado de autenticação é persistido.
            mapa_db.salvar_config(self.db_path, _CHAVE_URL, api.base_url)
        except Exception:
            api.encerrar_sessao()
            raise

        with self._lock:
            if self._api:
                self._api.encerrar_sessao()
            self._api = api
            self._usuario = dict(usuario)
            return dict(self._usuario)

    def desconectar(self):
        """Descarta o token e a identidade da sessão em memória."""
        with self._lock:
            if self._api:
                self._api.encerrar_sessao()
            self._api = None
            self._usuario = None
