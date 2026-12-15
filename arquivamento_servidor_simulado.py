# -*- coding: utf-8 -*-
"""Servidor HTTP simulado para homologar o contrato de arquivamento institucional.

Somente para testes locais. Não oferece TLS, identidade institucional, RBAC,
WORM, gestão de chaves ou garantias de produção. Nunca exponha este servidor
fora de localhost.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import sqlite3
import uuid
import zipfile
from contextlib import contextmanager
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


SCHEMA_MANIFESTO = "nutrilab.manifesto-fechamento"
TOKEN_ENV = "NUTRILAB_ARQUIVAMENTO_TOKEN"
DEFAULT_MAX_BYTES = 250 * 1024 * 1024


@contextmanager
def _conexao_sqlite(caminho, *, timeout=5):
    """Fecha sempre a conexão; o gerenciador nativo do sqlite só confirma transações."""
    db = sqlite3.connect(caminho, timeout=timeout)
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def _validar_zip(data):
    try:
        import io
        with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
            if zf.testzip() is not None:
                raise ValueError("zip_corrompido")
            names = zf.namelist()
            manifests = [n for n in names if n.endswith("/manifesto.json") or n == "manifesto.json"]
            if len(manifests) != 1:
                raise ValueError("manifesto_invalido")
            manifest = json.loads(zf.read(manifests[0]).decode("utf-8"))
            if manifest.get("schema") != SCHEMA_MANIFESTO:
                raise ValueError("schema_incompativel")
            fechamento_id = str(manifest.get("fechamento_id") or "")
            data_competencia = str(manifest.get("data_competencia") or "")
            versao_fechamento = manifest.get("versao_fechamento", 1)
            if isinstance(versao_fechamento, bool) or not isinstance(versao_fechamento, int) or versao_fechamento < 1:
                raise ValueError("versao_fechamento_invalida")
            arquivos = manifest.get("arquivos")
            if not fechamento_id or len(fechamento_id) > 100 or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", data_competencia):
                raise ValueError("identificacao_invalida")
            if not isinstance(arquivos, dict) or not arquivos:
                raise ValueError("arquivos_ausentes")
            prefix = manifests[0].rsplit("/", 1)[0] if "/" in manifests[0] else ""
            for name, meta in arquivos.items():
                if not isinstance(name, str) or name.startswith("/") or ".." in Path(name).parts:
                    raise ValueError("caminho_invalido")
                member = (prefix + "/" if prefix else "") + name
                if member not in names or not isinstance(meta, dict):
                    raise ValueError("arquivo_ausente")
                content = zf.read(member)
                if len(content) != meta.get("tamanho_bytes") or _sha256_bytes(content) != meta.get("sha256"):
                    raise ValueError("integridade_invalida")
            return fechamento_id, data_competencia, versao_fechamento
    except (OSError, zipfile.BadZipFile, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("pacote_invalido") from exc


def criar_servidor_simulado(diretorio, token, *, host="127.0.0.1", port=0,
                            max_bytes=DEFAULT_MAX_BYTES):
    """Cria servidor para testes; o chamador controla start/serve_forever/shutdown."""
    if not token or len(token) < 16:
        raise ValueError("O token de teste deve ter pelo menos 16 caracteres.")
    if host not in ("127.0.0.1", "::1", "localhost"):
        raise ValueError("O servidor simulado só pode escutar em localhost.")
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes < 1024:
        raise ValueError("Limite de tamanho inválido.")
    root = Path(diretorio).resolve()
    pacotes = root / "pacotes"
    pacotes.mkdir(parents=True, exist_ok=True)
    db_path = root / "recebimentos.sqlite"
    with _conexao_sqlite(db_path) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS recebimentos(
            idempotency_key TEXT PRIMARY KEY, sha256 TEXT NOT NULL,
            fechamento_id TEXT NOT NULL, data_competencia TEXT NOT NULL,
            arquivo TEXT NOT NULL, recibo_json TEXT NOT NULL, recebido_em TEXT NOT NULL,
            versao_fechamento INTEGER NOT NULL DEFAULT 1
        )""")
        colunas = {linha[1] for linha in db.execute("PRAGMA table_info(recebimentos)")}
        if "versao_fechamento" not in colunas:
            db.execute("ALTER TABLE recebimentos ADD COLUMN versao_fechamento INTEGER NOT NULL DEFAULT 1")

    class Handler(BaseHTTPRequestHandler):
        server_version = "NutriLabArchiveTest/1.0"

        def _responder(self, status, payload):
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            # Não registra cabeçalhos, payloads, IDs clínicos ou dados do pacote.
            return

        def do_GET(self):
            if self.path != "/health":
                self._responder(404, {"erro": "nao_encontrado"})
                return
            self._responder(200, {"status": "ok", "servico": "simulador_local"})

        def do_POST(self):
            if self.path != "/v1/fechamentos":
                self._responder(404, {"erro": "nao_encontrado"})
                return
            auth = self.headers.get("Authorization", "")
            esperado = "Bearer " + token
            if not hmac.compare_digest(auth, esperado):
                self._responder(401, {"erro": "nao_autenticado"})
                return
            key = self.headers.get("Idempotency-Key", "")
            digest_header = self.headers.get("X-Content-SHA256", "").lower()
            if not re.fullmatch(r"[A-Za-z0-9._:-]{16,200}", key):
                self._responder(400, {"erro": "chave_idempotencia_invalida"})
                return
            if not re.fullmatch(r"[a-f0-9]{64}", digest_header):
                self._responder(400, {"erro": "hash_invalido"})
                return
            length = self.headers.get("Content-Length", "")
            if not length.isdigit():
                self._responder(411, {"erro": "content_length_obrigatorio"})
                return
            size = int(length)
            if size <= 0 or size > max_bytes:
                self._responder(413, {"erro": "tamanho_nao_permitido"})
                return
            try:
                body = self.rfile.read(size)
            except OSError:
                self._responder(400, {"erro": "corpo_incompleto"})
                return
            if len(body) != size:
                self._responder(400, {"erro": "corpo_incompleto"})
                return
            digest = _sha256_bytes(body)
            if not hmac.compare_digest(digest, digest_header):
                self._responder(422, {"erro": "hash_nao_confere"})
                return
            try:
                fechamento_id, data_competencia, versao_fechamento = _validar_zip(body)
            except ValueError as exc:
                self._responder(422, {"erro": str(exc)})
                return
            agora = _utc()
            arquivo = pacotes / (digest + ".zip")
            recibo = {
                "schema": "nutrilab.recibo-arquivamento",
                "schema_version": 1,
                "id_arquivamento": str(uuid.uuid4()),
                "idempotency_key": key,
                "fechamento_id": fechamento_id,
                "versao_fechamento": versao_fechamento,
                "data_competencia": data_competencia,
                "sha256": digest,
                "recebido_em": agora,
                "estado": "recebido_validado",
            }
            with _conexao_sqlite(db_path, timeout=10) as db:
                anterior = db.execute(
                    "SELECT sha256,recibo_json FROM recebimentos WHERE idempotency_key=?", (key,)
                ).fetchone()
                if anterior:
                    if not hmac.compare_digest(anterior[0], digest):
                        self._responder(409, {"erro": "chave_idempotencia_reutilizada"})
                        return
                    self._responder(200, json.loads(anterior[1]))
                    return
                por_hash = db.execute(
                    "SELECT recibo_json FROM recebimentos WHERE sha256=?", (digest,)
                ).fetchone()
                if por_hash:
                    recibo_existente = json.loads(por_hash[0])
                    db.execute("INSERT INTO recebimentos (idempotency_key,sha256,fechamento_id,data_competencia,arquivo,recibo_json,recebido_em,versao_fechamento) VALUES(?,?,?,?,?,?,?,?)",
                               (key, digest, fechamento_id, data_competencia,
                                str(arquivo), json.dumps(recibo_existente), agora, versao_fechamento))
                    db.commit()
                    self._responder(200, recibo_existente)
                    return
                temporario = arquivo.with_suffix(".tmp")
                try:
                    with open(temporario, "xb") as f:
                        f.write(body)
                        f.flush()
                        os.fsync(f.fileno())
                    os.replace(temporario, arquivo)
                finally:
                    try:
                        temporario.unlink()
                    except FileNotFoundError:
                        pass
                db.execute("INSERT INTO recebimentos (idempotency_key,sha256,fechamento_id,data_competencia,arquivo,recibo_json,recebido_em,versao_fechamento) VALUES(?,?,?,?,?,?,?,?)",
                           (key, digest, fechamento_id, data_competencia,
                            str(arquivo), json.dumps(recibo), agora, versao_fechamento))
                db.commit()
            self._responder(201, recibo)

    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    server.archive_root = root
    return server
