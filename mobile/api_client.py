# -*- coding: utf-8 -*-
"""Cliente HTTP mínimo para a API operacional do NutriLab.

O token de sessão permanece somente na memória desta instância. Este módulo
não persiste credenciais, não repete POSTs automaticamente e não acessa SQLite.
"""
import json
import re
import urllib.error
import urllib.parse
import urllib.request


_API_PREFIX = "/api/v1"
_CLIENTE_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
_VERSAO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.+_-]{0,63}$")
_TAMANHO_MAXIMO_POST = 900_000


class ErroAPI(Exception):
    """Resposta HTTP de erro emitida pelo servidor NutriLab."""

    def __init__(self, status, mensagem, dados=None):
        self.status = int(status)
        self.mensagem = str(mensagem or "O servidor recusou a solicitação.")
        self.dados = dados if isinstance(dados, dict) else {}
        super().__init__("%s (HTTP %s)" % (self.mensagem, self.status))


class ErroTransporte(Exception):
    """Falha de conexão, DNS ou tempo limite ao acessar o servidor."""


class ErroRespostaAPI(Exception):
    """O servidor respondeu, mas não entregou JSON válido."""


class ClienteAPI:
    """Cliente síncrono e sem dependências externas para /api/v1."""

    def __init__(
        self,
        base_url="http://127.0.0.1:8765",
        timeout=5.0,
        cliente="desktop",
        versao_cliente=None,
        opener=None,
    ):
        base_url = str(base_url or "").strip()
        partes = urllib.parse.urlsplit(base_url)
        if (
            partes.scheme not in ("http", "https")
            or not partes.netloc
            or partes.username is not None
            or partes.password is not None
            or partes.query
            or partes.fragment
            or partes.path not in ("", "/")
        ):
            raise ValueError("Informe somente a origem HTTP(S) do servidor NutriLab.")
        try:
            timeout = float(timeout)
        except (TypeError, ValueError):
            raise ValueError("O tempo limite precisa ser numérico.") from None
        if not 0 < timeout <= 120:
            raise ValueError("O tempo limite precisa estar entre 0 e 120 segundos.")
        cliente = str(cliente or "").strip().lower()
        if not _CLIENTE_RE.fullmatch(cliente):
            raise ValueError("Identificador de cliente inválido.")
        versao_cliente = str(versao_cliente).strip() if versao_cliente is not None else ""
        if versao_cliente and not _VERSAO_RE.fullmatch(versao_cliente):
            raise ValueError("Versão do cliente inválida.")

        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.cliente = cliente
        self.versao_cliente = versao_cliente or None
        self._opener = opener or urllib.request.urlopen
        self._token = None
        self._ultima_versao_api = None

    @property
    def autenticado(self):
        """Indica apenas se esta instância possui token em memória."""
        return bool(self._token)

    @property
    def versao_api(self):
        """Versão informada pelo servidor na última resposta, quando disponível."""
        return self._ultima_versao_api

    def encerrar_sessao(self):
        """Descarta o token local; a sessão no servidor expira conforme sua política."""
        self._token = None

    def _montar_url(self, rota, parametros=None):
        rota = str(rota or "").strip()
        if not rota or "://" in rota or "?" in rota or "#" in rota:
            raise ValueError("Rota da API inválida.")
        rota = rota.lstrip("/")
        if rota.startswith("api/"):
            if not rota.startswith("api/v1/"):
                raise ValueError("O cliente aceita somente rotas /api/v1/.")
            caminho = "/" + rota
        else:
            caminho = _API_PREFIX + "/" + rota
        segmentos = caminho.split("/")
        if any(segmento in (".", "..") for segmento in segmentos):
            raise ValueError("A rota contém segmentos inválidos.")
        url = self.base_url + caminho
        if parametros:
            url += "?" + urllib.parse.urlencode(parametros, doseq=True)
        return url

    @staticmethod
    def _ler_json(conteudo, status):
        if not conteudo:
            return None
        try:
            return json.loads(conteudo.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ErroRespostaAPI(
                "O servidor respondeu com conteúdo que não é JSON válido (HTTP %s)." % status
            ) from None

    @staticmethod
    def _mensagem_erro(dados, status):
        if isinstance(dados, dict):
            mensagem = dados.get("erro") or dados.get("mensagem")
            if mensagem:
                return str(mensagem)
        return "Solicitação recusada pelo servidor."

    def requisitar(self, metodo, rota, dados=None, parametros=None, operation_id=None):
        """Executa uma chamada JSON. POSTs nunca são repetidos automaticamente."""
        metodo = str(metodo or "").upper()
        if metodo not in ("GET", "POST"):
            raise ValueError("Método HTTP não suportado pelo cliente.")
        if metodo == "GET" and dados is not None:
            raise ValueError("GET não aceita corpo JSON neste cliente.")
        if metodo == "GET" and operation_id is not None:
            raise ValueError("Id de operação só pode ser usado em POST.")

        cabecalhos = {
            "Accept": "application/json",
            "X-Nutrilab-Client": self.cliente,
        }
        if self.versao_cliente:
            cabecalhos["X-Nutrilab-Client-Version"] = self.versao_cliente
        if self._token:
            cabecalhos["Authorization"] = "Bearer " + self._token

        corpo = None
        if metodo == "POST":
            corpo = json.dumps(dados if dados is not None else {}, ensure_ascii=False).encode("utf-8")
            if len(corpo) > _TAMANHO_MAXIMO_POST:
                raise ValueError("O corpo excede o limite de 900 KB aceito pelo servidor.")
            cabecalhos["Content-Type"] = "application/json; charset=utf-8"
            if operation_id is not None:
                operation_id = str(operation_id).strip()
                if not operation_id or len(operation_id) > 128:
                    raise ValueError("Identificador de operação inválido.")
                cabecalhos["X-Nutrilab-Operation-Id"] = operation_id

        pedido = urllib.request.Request(
            self._montar_url(rota, parametros),
            data=corpo,
            headers=cabecalhos,
            method=metodo,
        )
        try:
            with self._opener(pedido, timeout=self.timeout) as resposta:
                status = int(resposta.status)
                bruto = resposta.read()
                self._ultima_versao_api = resposta.headers.get("X-Nutrilab-Api-Version")
        except urllib.error.HTTPError as erro:
            bruto = erro.read()
            dados_erro = self._ler_json(bruto, erro.code)
            self._ultima_versao_api = erro.headers.get("X-Nutrilab-Api-Version")
            raise ErroAPI(
                erro.code, self._mensagem_erro(dados_erro, erro.code), dados_erro
            ) from None
        except (urllib.error.URLError, TimeoutError, OSError) as erro:
            detalhe = getattr(erro, "reason", None) or erro
            raise ErroTransporte(
                "Não foi possível acessar o servidor NutriLab: %s" % detalhe
            ) from None

        resultado = self._ler_json(bruto, status)
        if status < 200 or status >= 300:
            raise ErroAPI(status, self._mensagem_erro(resultado, status), resultado)
        return resultado

    def get(self, rota, parametros=None):
        return self.requisitar("GET", rota, parametros=parametros)

    def post(self, rota, dados=None, operation_id=None):
        return self.requisitar("POST", rota, dados=dados, operation_id=operation_id)

    def capacidades(self):
        return self.get("capabilities")

    def login(self, login, senha):
        """Autentica e guarda o token somente na memória desta instância."""
        if not str(login or "").strip() or not isinstance(senha, str) or not senha:
            raise ValueError("Informe login e senha.")
        resposta = self.post("login", {"login": str(login).strip(), "senha": senha})
        token = resposta.get("token") if isinstance(resposta, dict) else None
        if not isinstance(token, str) or not token.strip():
            raise ErroRespostaAPI("O servidor não retornou um token de sessão válido.")
        self._token = token
        return resposta

    def usuario_atual(self):
        """Consulta o usuário associado ao token atual; exige login prévio."""
        if not self._token:
            raise ErroAPI(401, "É necessário autenticar antes de consultar o usuário.")
        return self.get("eu")
