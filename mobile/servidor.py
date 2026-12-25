"""NutriLab Mobile - servidor da rede local (LAN). Somente biblioteca padrão do Python.

Criado em 12/11/2026 (revisado no mesmo dia: nutricionista, mapa com paciente e publicação, avisos, janelas de refeição).
Descrição completa e contrato de dados: docs/mobile/INTEGRACAO_MOBILE.md
Uso:  python mobile/servidor.py [--porta 8765] [--db CAMINHO] [--redefinir-admin]
"""
import argparse
import base64
import binascii
import csv
import hashlib
import errno
import hmac
import ipaddress
import json
import mimetypes
import math
import os
import re
import secrets
import shutil
import subprocess
import select
import socket
import socketserver
import sqlite3
import sys
import threading
import time
import traceback
import tempfile
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI.parent))
import refeicoes_db as refeicoes_operacionais
import mapa_export
import exportacoes
from mobile.server_metadata import metadados_health
from mobile import service_control
TZ = timezone(timedelta(hours=-3))  # America/Recife (sem horário de verão)
REFEICOES = ["desjejum", "colacao", "almoco", "lanche", "jantar", "ceia"]
ESTOQUES = ["almox", "cozinha", "copa"]
PERFIS = ["admin", "nutricionista", "copa", "estoque_cozinha", "estoque_almox"]
STAFF = ("admin", "nutricionista")  # escolhem o dia; o que gravam só muda com autorização deles quando a copa discorda
EST_PERFIL = {"copa": "copa", "estoque_cozinha": "cozinha", "estoque_almox": "almox"}
# Hierarquia de abastecimento: de quem cada estoque pode receber.
ORIGENS = {"almox": ["externo", "cozinha"], "cozinha": ["almox"], "copa": ["cozinha", "almox"]}
CAMPOS = ["id_paciente", "id_ocupacao", "nome", "idade_anos", "idade_meses", "sexo", "dieta", "diagnostico", "pref_sim", "pref_nao",
          "acompanhante", "cor", "consistencia", "via", "dm", "has", "laxativa", "constipante", "drc", "suplementos_json", "visita_json"]
# Refeições conferidas hoje: almoço e jantar. As demais ficam desligadas até o administrador habilitar (com horário).
CFG_INICIAL = [("desjejum", 0, None, None), ("colacao", 0, None, None), ("almoco", 1, "09:00", "16:00"),
               ("lanche", 0, None, None), ("jantar", 1, "16:00", "22:00"), ("ceia", 0, None, None)]
LOCK = threading.Lock()
SESSOES, FALHAS = {}, {}
SENHA_ADMIN_INICIAL = "123456789"
_HTTP_CONTEXT = threading.local()
_HTTP_LOG_PATH = None  # caminho alternativo usado nos testes
_DEBUG_HTTP_ERRORS = False  # habilitado exclusivamente por testes automatizados


# O Tailscale atribui IPv4 no intervalo CGNAT 100.64.0.0/10 (RFC 6598).
# Só aceitamos essa origem quando a conexão chegou ao IP Tailscale local
# detectado no próprio computador; isso evita liberar toda a faixa CGNAT.
REDE_TAILSCALE = ipaddress.ip_network("100.64.0.0/10")
_TAILSCALE_CACHE_LOCK = threading.Lock()
_TAILSCALE_CACHE = {"instante": 0.0, "ip": None}


def _executaveis_tailscale():
    """Localiza o CLI sem presumir que esteja no PATH (instalação Windows padrão)."""
    encontrados = []
    configurado = os.environ.get("TAILSCALE_BINARY")
    if configurado:
        encontrados.append(configurado)
    no_path = shutil.which("tailscale")
    if no_path:
        encontrados.append(no_path)
    if sys.platform == "win32":
        encontrados.extend([
            str(Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Tailscale" / "tailscale.exe"),
            str(Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)")) / "Tailscale" / "tailscale.exe"),
            str(Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)")) / "Tailscale IPN" / "tailscale.exe"),
        ])
    else:
        encontrados.extend(["/usr/bin/tailscale", "/usr/local/bin/tailscale"])
    vistos = set()
    for caminho in encontrados:
        if caminho not in vistos and Path(caminho).is_file():
            vistos.add(caminho)
            yield caminho


def detectar_ip_tailscale(forcar=False):
    """Retorna o IPv4 Tailscale ativo, ou None; resultado fica em cache por 20 s."""
    with _TAILSCALE_CACHE_LOCK:
        agora_cache = time.monotonic()
        if not forcar and agora_cache - _TAILSCALE_CACHE["instante"] < 20:
            return _TAILSCALE_CACHE["ip"]
        endereco = None
        for executavel in _executaveis_tailscale():
            try:
                opcoes = {"capture_output": True, "text": True, "timeout": 2, "check": False}
                if sys.platform == "win32":
                    opcoes["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                proc = subprocess.run([executavel, "ip", "-4"], **opcoes)
                if proc.returncode != 0:
                    continue
                for linha in proc.stdout.splitlines():
                    try:
                        candidato = ipaddress.ip_address(linha.strip())
                    except ValueError:
                        continue
                    if candidato.version == 4 and candidato in REDE_TAILSCALE:
                        endereco = str(candidato)
                        break
            except (OSError, subprocess.SubprocessError):
                continue
            if endereco:
                break
        _TAILSCALE_CACHE.update({"instante": agora_cache, "ip": endereco})
        return endereco


def cliente_autorizado(ip_origem, ip_destino, ip_tailscale=None):
    """Permite LAN privada ou tailnet apenas quando o destino é o IP Tailscale local."""
    try:
        origem = ipaddress.ip_address(ip_origem)
        destino = ipaddress.ip_address(ip_destino)
    except ValueError:
        return False
    if origem.is_private:
        return True
    return bool(
        origem.version == 4 and origem in REDE_TAILSCALE
        and ip_tailscale and str(destino) == str(ip_tailscale)
    )



ESQUEMA = """
CREATE TABLE IF NOT EXISTS sistema_config(chave TEXT PRIMARY KEY, valor TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS operacoes_idempotentes(
  operation_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, resultado_json TEXT NOT NULL, criado_em TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_operacoes_idempotentes_criado ON operacoes_idempotentes(criado_em);
CREATE TABLE IF NOT EXISTS usuarios(id INTEGER PRIMARY KEY, login TEXT UNIQUE NOT NULL, nome TEXT NOT NULL,
  perfil TEXT NOT NULL, id_setor INTEGER, salt TEXT NOT NULL, senha TEXT NOT NULL, ativo INTEGER DEFAULT 1, criado_em TEXT);
CREATE TABLE IF NOT EXISTS setores(id INTEGER PRIMARY KEY, nome TEXT UNIQUE NOT NULL);
CREATE TABLE IF NOT EXISTS leitos(id INTEGER PRIMARY KEY, id_setor INTEGER NOT NULL, codigo TEXT NOT NULL, UNIQUE(id_setor, codigo));
CREATE TABLE IF NOT EXISTS itens(id INTEGER PRIMARY KEY, nome TEXT UNIQUE NOT NULL, unidade TEXT NOT NULL,
  preco_unitario REAL, embalagem_qtd REAL, embalagem_un TEXT, tbca_id TEXT,
  categoria TEXT NOT NULL DEFAULT 'Gêneros alimentícios', validade TEXT);
CREATE TABLE IF NOT EXISTS mapa_dia(data TEXT, id_leito INTEGER, id_paciente INTEGER, id_ocupacao TEXT, ocupado INTEGER, acompanhante INTEGER, dieta TEXT, nome TEXT,
  idade_anos INTEGER, idade_meses INTEGER, sexo TEXT, diagnostico TEXT, pref_sim TEXT, pref_nao TEXT,
  cor TEXT, consistencia TEXT, via TEXT, dm INTEGER DEFAULT 0, has INTEGER DEFAULT 0, laxativa INTEGER DEFAULT 0,
  constipante INTEGER DEFAULT 0, drc INTEGER DEFAULT 0, suplementos_json TEXT DEFAULT '[]',
  visita_json TEXT DEFAULT '{}', por_usuario INTEGER, por_perfil TEXT, atualizado_em TEXT, PRIMARY KEY(data, id_leito));
CREATE TABLE IF NOT EXISTS suplementos_catalogo(
  id_suplemento INTEGER PRIMARY KEY, nome TEXT NOT NULL, modulo TEXT, emb_qtd REAL, emb_un TEXT,
  kcal_100 REAL, ptn_100 REAL, lip_100 REAL, carb_100 REAL, sod_100 REAL,
  gramas_por_medida REAL, rotulo_medida TEXT, dose_ref REAL, unidade_dose_ref TEXT,
  volume_final_ref_ml REAL, ativo INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS mapa_historico(
  id INTEGER PRIMARY KEY AUTOINCREMENT, data TEXT NOT NULL, id_setor INTEGER, id_leito INTEGER NOT NULL,
  por_usuario INTEGER, por_nome TEXT NOT NULL, por_perfil TEXT NOT NULL, atualizado_em TEXT NOT NULL,
  origem TEXT NOT NULL DEFAULT 'mobile', campos_alterados TEXT NOT NULL,
  antes_json TEXT, depois_json TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_mapa_historico_periodo ON mapa_historico(atualizado_em, por_usuario);
CREATE INDEX IF NOT EXISTS ix_mapa_historico_leito ON mapa_historico(data, id_setor, id_leito, atualizado_em);
CREATE TABLE IF NOT EXISTS mapa_rascunho(data TEXT, id_leito INTEGER, campos TEXT, por_usuario INTEGER, atualizado_em TEXT,
  PRIMARY KEY(data, id_leito));
CREATE TABLE IF NOT EXISTS refeicoes_cfg(refeicao TEXT PRIMARY KEY, ativa INTEGER, abre TEXT, fecha TEXT);
CREATE TABLE IF NOT EXISTS janelas(id_setor INTEGER, refeicao TEXT, abre TEXT, fecha TEXT, PRIMARY KEY(id_setor, refeicao));
CREATE TABLE IF NOT EXISTS refeicoes_dia(data TEXT, id_setor INTEGER, refeicao TEXT, qtd REAL,
  por_usuario INTEGER, por_perfil TEXT, atualizado_em TEXT, PRIMARY KEY(data, id_setor, refeicao));
CREATE TABLE IF NOT EXISTS pedidos_estoque(
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 id_item INTEGER NOT NULL REFERENCES itens(id),
 qtd REAL NOT NULL CHECK(qtd>0),
 solicitado_em TEXT NOT NULL,
 solicitado_por INTEGER,
 solicitado_nome TEXT,
 fornecedor TEXT,
 observacao TEXT,
 status TEXT NOT NULL DEFAULT 'pendente' CHECK(status IN ('pendente','recebido','cancelado')),
 recebido_em TEXT,
 recebido_por INTEGER,
 recebido_nome TEXT,
 quantidade_recebida REAL,
 custo_total_recebido REAL,
 id_movimento INTEGER,
 device_id TEXT,
 id_pedido_desktop INTEGER,
 pedido_operation_id TEXT,
 pedido_fingerprint TEXT,
 id_movimento_desktop INTEGER,
 recebimento_operation_id TEXT,
 id_almox_movimento_desktop INTEGER
);
CREATE INDEX IF NOT EXISTS idx_pedidos_estoque_item_status ON pedidos_estoque(id_item,status);
CREATE TABLE IF NOT EXISTS estoque_dia(data TEXT, estoque TEXT, id_item INTEGER, qtd REAL,
  por_usuario INTEGER, por_perfil TEXT, atualizado_em TEXT, PRIMARY KEY(data, estoque, id_item));
CREATE TABLE IF NOT EXISTS movimentos(id INTEGER PRIMARY KEY, data TEXT, hora TEXT, origem TEXT, destino TEXT,
  id_item INTEGER, qtd REAL, por_usuario INTEGER, divergente INTEGER DEFAULT 0,
  preco_unitario_snapshot REAL, custo_snapshot REAL, observacao TEXT);
CREATE TABLE IF NOT EXISTS almox_movimentos_desktop(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  device_id TEXT NOT NULL,
  id_movimento_desktop INTEGER NOT NULL,
  id_item INTEGER NOT NULL REFERENCES itens(id),
  data TEXT NOT NULL,
  hora TEXT NOT NULL,
  operacao TEXT NOT NULL CHECK(operacao IN ('entrada','saida')),
  motivo TEXT NOT NULL CHECK(motivo IN ('compra','consumo','perda','ajuste','estorno')),
  quantidade REAL NOT NULL CHECK(quantidade>0),
  valor_unitario REAL NOT NULL CHECK(valor_unitario>=0),
  valor_total REAL NOT NULL CHECK(valor_total>=0),
  refeicao TEXT,
  observacao TEXT,
  responsavel TEXT,
  id_estorno_de_desktop INTEGER,
  operation_id TEXT NOT NULL UNIQUE,
  fingerprint TEXT NOT NULL,
  saldo_antes REAL NOT NULL,
  saldo_depois REAL NOT NULL,
  aplicado_em TEXT NOT NULL,
  por_usuario INTEGER,
  recebido_em TEXT NOT NULL,
  UNIQUE(device_id,id_movimento_desktop)
);
CREATE INDEX IF NOT EXISTS ix_almox_mov_desktop_periodo
  ON almox_movimentos_desktop(data,hora,id_item);
CREATE UNIQUE INDEX IF NOT EXISTS ux_almox_mov_desktop_estorno
  ON almox_movimentos_desktop(device_id,id_estorno_de_desktop)
  WHERE id_estorno_de_desktop IS NOT NULL;
CREATE TABLE IF NOT EXISTS correcoes(id INTEGER PRIMARY KEY, tipo TEXT, data TEXT, chave TEXT, rotulo TEXT, id_setor INTEGER,
  valor_atual TEXT, valor_proposto TEXT, por_usuario INTEGER, criado_em TEXT, status TEXT DEFAULT 'pendente', decidido_em TEXT);
CREATE TABLE IF NOT EXISTS avisos(id INTEGER PRIMARY KEY, criado_em TEXT, por_usuario INTEGER, tipo TEXT, id_setor INTEGER,
  titulo TEXT, texto TEXT, leitos TEXT, destinatarios_json TEXT NOT NULL DEFAULT '["copa"]');
CREATE TABLE IF NOT EXISTS avisos_lidos(id_aviso INTEGER, id_usuario INTEGER, lido_em TEXT, PRIMARY KEY(id_aviso, id_usuario));
CREATE TABLE IF NOT EXISTS orientacoes(id INTEGER PRIMARY KEY, slug TEXT UNIQUE NOT NULL, titulo TEXT NOT NULL,
  texto TEXT NOT NULL, ordem INTEGER NOT NULL DEFAULT 0, atualizado_por INTEGER, atualizado_em TEXT NOT NULL,
  setores_json TEXT NOT NULL DEFAULT '["copa","almox","cozinha"]', blocos_json TEXT NOT NULL DEFAULT '[]');
"""


ORIENTACOES_INICIAIS = [
    ("diluicao", "Como preparar uma bebida com pó",
     "Siga sempre a quantidade escrita na prescrição, na ficha técnica ou no rótulo do produto. Não use uma medida padrão para todos os pós: cada produto pode precisar de uma quantidade diferente.\n\n1. Separe o produto correto e confira a quantidade indicada.\n2. Meça a água ou outro líquido autorizado em um copo dosador graduado. Leia a marca dos mililitros (mL) na altura dos olhos.\n3. Coloque o pó em uma balança limpa e confira o peso em gramas (g), ou use somente a medida que acompanha o produto quando a orientação permitir. Não use colher de cozinha como estimativa.\n4. Coloque o pó no líquido e mexa até dissolver e ficar uniforme. O volume pode mudar depois que o pó é acrescentado.\n5. Se a orientação pedir VOLUME FINAL, complete somente até a marca final indicada, depois de misturar. Se pedir quantidade de líquido inicial, não complete por conta própria.\n\nUse somente o líquido autorizado para aquele produto e paciente. Não acrescente açúcar. Higienize mãos e utensílios, identifique o preparo e respeite o prazo, a temperatura e o descarte definidos pelo fabricante e pelo serviço. Em caso de dúvida, pare e pergunte à Nutrição.", 10),
    ("intestino", "Frutas, fibras e funcionamento intestinal",
     "Para auxiliar o trânsito intestinal, prefira a fruta inteira, respeitando a consistência prescrita. Mantenha a casca comestível quando estiver higienizada e for permitida. As fibras precisam de oferta de líquidos adequada à prescrição e às restrições de cada pessoa.\n\nA quantidade de fibras varia conforme a fruta, a variedade, a porção e o preparo. Confira a composição nutricional na ficha específica do alimento, considerando a parte comestível e a forma de preparo. A quantidade de fibras, isoladamente, não mede o efeito laxativo de uma porção nem substitui a avaliação clínica.\n\nNão existe uma lista universal de frutas constipantes. A maturação, a presença de casca, o preparo, a porção e a tolerância individual podem alterar a resposta. O suco coado costuma fornecer menos fibras do que a fruta inteira.\n\nAjuste a escolha à dieta prescrita, à aceitação, à mastigação, à deglutição e à tolerância. Não transforme uma orientação laxativa ou constipante em mudança de cardápio sem confirmação da Nutrição. Para consultar valores de composição, use a ficha do alimento na TBCA/USP.",
     20),
    ("potassio", "Potássio das frutas: como comparar",
     "O gráfico mostra a quantidade de potássio em 100 g da parte comestível de cada fruta, usando alimentos in natura identificados na TBCA/USP. A quantidade na porção servida será diferente: depende do peso da porção, da variedade e do preparo.\n\nValores menores no gráfico indicam menos potássio por 100 g em comparação com as outras frutas mostradas. Isso não significa que uma fruta esteja automaticamente liberada ou proibida. Pessoas com doença renal podem ter necessidades diferentes conforme exames, função dos rins, medicamentos, porção e orientação individual.\n\nUse o gráfico como apoio para conversar com a Nutrição. Não exclua nem ofereça frutas por conta própria. Confira sempre a ficha TBCA correspondente ao alimento realmente comprado e servido.", 30),
    ("diabetes", "Montagem da dieta para diabetes",
     "Dieta para diabetes não significa retirar todas as frutas nem preparar refeições sem carboidratos. Arroz, feijão, leite, frutas, pães e outros alimentos fornecem carboidratos e devem fazer parte da quantidade e da distribuição definidas na prescrição.\n\nPrefira fruta inteira, sem açúcar adicionado. Não troque fruta por suco por conta própria: o suco pode concentrar carboidratos em menor volume e geralmente contém menos fibras do que a fruta inteira. Não ofereça refresco adoçado, açúcar, mel ou xaropes como rotina.\n\nA composição de carboidratos varia conforme a fruta, a variedade, a porção e o preparo. Consulte a ficha específica na TBCA/USP. Essa consulta não classifica uma fruta como proibida ou liberada. Respeite a porção, o horário e a consistência prescritos. Para pessoas com esquema fixo de insulina, a regularidade da quantidade e do horário dos carboidratos é especialmente importante.\n\nA equipe da cozinha e da copa deve seguir o cardápio e a identificação da dieta. Dúvidas, substituições, hipoglicemia ou mudanças de consistência devem ser encaminhadas à Nutrição ou à Enfermagem. Não ajuste a dieta por iniciativa própria.",
     40),
]

# Arquivos ilustrativos fixos de orientação; nomes e caminhos são uma lista permitida,
# também usada pelo cliente Android para servir as mesmas imagens sem rede.
ORIENTACAO_ASSETS = {
    "orientacoes/etapa-1-agua.png": {
        "nome": "etapa-1-agua.png", "legenda": "1. Meça o líquido",
    },
    "orientacoes/etapa-2-adicionar-suplemento.png": {
        "nome": "etapa-2-adicionar-suplemento.png", "legenda": "2. Pese e adicione o suplemento",
    },
    "orientacoes/etapa-3-misturar.png": {
        "nome": "etapa-3-misturar.png", "legenda": "3. Misture até ficar uniforme",
    },
}


def _blocos_padrao_orientacao_diluicao(texto):
    """Monta a orientação inicial com ilustrações estáticas empacotadas no servidor/APK."""
    blocos = [{"tipo": "texto", "texto": texto}]
    pasta = (AQUI / "static" / "orientacoes").resolve()
    for relativo, metadados in ORIENTACAO_ASSETS.items():
        arquivo = (AQUI / "static" / relativo).resolve()
        if pasta not in arquivo.parents or not arquivo.is_file():
            continue
        try:
            dados = arquivo.read_bytes()
        except OSError:
            continue
        if not dados.startswith(b"\x89PNG\r\n\x1a\n"):
            continue
        blocos.append({
            "tipo": "imagem",
            "arquivo": relativo,
            "mime": "image/png",
            "legenda": metadados["legenda"],
        })
    return blocos


class Erro(Exception):
    def __init__(self, msg, cod=400):
        super().__init__(msg)
        self.msg, self.cod = msg, cod


# ------------------------------------------------------------------ utilidades
def agora_dt():
    return datetime.now(TZ)


def hoje():
    return agora_dt().date().isoformat()


def agora():
    return agora_dt().isoformat(timespec="seconds")


def num(v, nome="valor"):
    try:
        if isinstance(v, str):
            v = v.strip().replace(".", "").replace(",", ".") if "," in v else v.strip()
        x = float(v)
    except (TypeError, ValueError):
        raise Erro("Número inválido em %s." % nome)
    if not 0 <= x <= 1e9:
        raise Erro("Valor fora do limite em %s." % nome)
    return x


def normalizar_embalagem(qtd, unidade):
    """Converte unidades equivalentes para g/mL; não converte massa em volume."""
    if qtd is None:
        return None, None
    unidade = str(unidade or "").strip().lower()
    fatores = {"g": (1.0, "g"), "kg": (1000.0, "g"), "mg": (0.001, "g"),
               "ml": (1.0, "ml"), "l": (1000.0, "ml"), "un": (1.0, "un")}
    if unidade not in fatores:
        raise Erro("Escolha a unidade do conteúdo: gramas (g), mililitros (mL) ou unidade.")
    fator, base = fatores[unidade]
    return qtd * fator, base


def dia_valido(txt):
    try:
        return date.fromisoformat(str(txt)).isoformat()
    except ValueError:
        raise Erro("Data inválida (use AAAA-MM-DD).")


def hora(v):
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(v or "")):
        raise Erro("Horário inválido (use HH:MM).")
    return str(v)


def hash_senha(senha, salt):
    inicio = time.monotonic()
    _registrar_log_preparo("hash PBKDF2 iniciado")
    resultado = hashlib.pbkdf2_hmac(
        "sha256", senha.encode(), bytes.fromhex(salt), 200_000
    ).hex()
    _registrar_log_preparo(
        "hash PBKDF2 concluído em %.3fs" % (time.monotonic() - inicio)
    )
    return resultado


def conectar(db):
    # Não deixar uma inicialização do servidor ficar bloqueada indefinidamente por lock.
    # O timeout curto permite registrar e tratar conflitos de acesso ao banco.
    c = sqlite3.connect(db, timeout=3.0)
    c.execute("PRAGMA busy_timeout=3000")
    c.row_factory = sqlite3.Row
    return c


def definir_senha(c, uid, senha):
    if len(str(senha)) < 6:
        raise Erro("A senha precisa ter pelo menos 6 caracteres.")
    salt = secrets.token_hex(16)
    c.execute("UPDATE usuarios SET salt=?, senha=? WHERE id=?", (salt, hash_senha(str(senha), salt), uid))


def criar_usuario(c, login, nome, perfil, id_setor, senha):
    login = str(login).strip().lower()
    if not login or not str(nome).strip():
        raise Erro("Informe login e nome.")
    if perfil not in PERFIS:
        raise Erro("Perfil inválido.")
    sid = id_setor if perfil == "nutricionista" and id_setor not in (None, "") else None
    if sid is not None and not c.execute("SELECT 1 FROM setores WHERE id=?", (sid,)).fetchone():
        raise Erro("Setor inexistente.")
    try:
        c.execute("INSERT INTO usuarios(login,nome,perfil,id_setor,salt,senha,criado_em) VALUES(?,?,?,?,'','',?)",
                  (login, str(nome).strip(), perfil, sid, agora()))
    except sqlite3.IntegrityError:
        raise Erro("Esse login já existe.")
    definir_senha(c, c.execute("SELECT id FROM usuarios WHERE login=?", (login,)).fetchone()["id"], senha)


def migrar(c):
    """Atualiza bancos da primeira versão (12/11/2026) e carrega a configuração inicial das refeições."""
    def cols(t):
        return {r[1] for r in c.execute("PRAGMA table_info(%s)" % t)}
    c.execute(
        """CREATE TABLE IF NOT EXISTS almox_movimentos_desktop(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            device_id TEXT NOT NULL,
            id_movimento_desktop INTEGER NOT NULL,
            id_item INTEGER NOT NULL REFERENCES itens(id),
            data TEXT NOT NULL,
            hora TEXT NOT NULL,
            operacao TEXT NOT NULL CHECK(operacao IN ('entrada','saida')),
            motivo TEXT NOT NULL CHECK(motivo IN ('compra','consumo','perda','ajuste','estorno')),
            quantidade REAL NOT NULL CHECK(quantidade>0),
            valor_unitario REAL NOT NULL CHECK(valor_unitario>=0),
            valor_total REAL NOT NULL CHECK(valor_total>=0),
            refeicao TEXT,
            observacao TEXT,
            responsavel TEXT,
            id_estorno_de_desktop INTEGER,
            operation_id TEXT NOT NULL UNIQUE,
            fingerprint TEXT NOT NULL,
            saldo_antes REAL NOT NULL,
            saldo_depois REAL NOT NULL,
            aplicado_em TEXT NOT NULL,
            por_usuario INTEGER,
            recebido_em TEXT NOT NULL,
            UNIQUE(device_id,id_movimento_desktop)
        )"""
    )
    c.execute(
        """CREATE INDEX IF NOT EXISTS ix_almox_mov_desktop_periodo
           ON almox_movimentos_desktop(data,hora,id_item)"""
    )
    c.execute(
        """CREATE UNIQUE INDEX IF NOT EXISTS ux_almox_mov_desktop_estorno
           ON almox_movimentos_desktop(device_id,id_estorno_de_desktop)
           WHERE id_estorno_de_desktop IS NOT NULL"""
    )
    # Campos de sincronização dos pedidos de reposição desktop.
    colunas_pedidos = cols("pedidos_estoque")
    for coluna, tipo in (
        ("quantidade_recebida", "REAL"),
        ("custo_total_recebido", "REAL"),
        ("device_id", "TEXT"),
        ("id_pedido_desktop", "INTEGER"),
        ("pedido_operation_id", "TEXT"),
        ("pedido_fingerprint", "TEXT"),
        ("id_movimento_desktop", "INTEGER"),
        ("recebimento_operation_id", "TEXT"),
        ("id_almox_movimento_desktop", "INTEGER"),
    ):
        if coluna not in colunas_pedidos:
            c.execute("ALTER TABLE pedidos_estoque ADD COLUMN %s %s" % (coluna, tipo))
    c.execute(
        """CREATE UNIQUE INDEX IF NOT EXISTS ux_pedidos_estoque_device_local
           ON pedidos_estoque(device_id,id_pedido_desktop)
           WHERE device_id IS NOT NULL AND id_pedido_desktop IS NOT NULL"""
    )
    c.execute(
        """CREATE UNIQUE INDEX IF NOT EXISTS ux_pedidos_estoque_operation
           ON pedidos_estoque(pedido_operation_id)
           WHERE pedido_operation_id IS NOT NULL"""
    )
    # Avisos antigos eram exclusivos da Copa; manter esse destino nos bancos existentes.
    if "destinatarios_json" not in cols("avisos"):
        c.execute("ALTER TABLE avisos ADD COLUMN destinatarios_json TEXT NOT NULL DEFAULT '[\"copa\"]'")
    for col, tipo in (("gramas_por_medida", "REAL"), ("rotulo_medida", "TEXT"),
                      ("dose_ref", "REAL"), ("unidade_dose_ref", "TEXT"),
                      ("volume_final_ref_ml", "REAL")):
        if col not in cols("suplementos_catalogo"):
            c.execute("ALTER TABLE suplementos_catalogo ADD COLUMN %s %s" % (col, tipo))
    if "id_paciente" not in cols("mapa_dia"):
        c.execute("ALTER TABLE mapa_dia ADD COLUMN id_paciente INTEGER")
    if "id_ocupacao" not in cols("mapa_dia"):
        c.execute("ALTER TABLE mapa_dia ADD COLUMN id_ocupacao TEXT")
    # Atribui IDs estáveis aos pacientes já existentes, mantendo o mesmo ID
    # entre snapshots diários enquanto nome e ocupação permanecem contínuos.
    ocupacao_atual = {}
    for row in c.execute("SELECT data,id_leito,ocupado,nome,id_ocupacao FROM mapa_dia ORDER BY id_leito,data").fetchall():
        lid = int(row["id_leito"])
        if not row["ocupado"] or not str(row["nome"] or "").strip():
            ocupacao_atual.pop(lid, None)
            continue
        nome = str(row["nome"] or "").strip().casefold()
        anterior = ocupacao_atual.get(lid)
        if anterior and anterior[0] == nome:
            identificador = row["id_ocupacao"] or anterior[1] or ("offline:" + secrets.token_hex(16))
        else:
            identificador = row["id_ocupacao"] or ("offline:" + secrets.token_hex(16))
        ocupacao_atual[lid] = (nome, identificador)
        if not row["id_ocupacao"]:
            c.execute("UPDATE mapa_dia SET id_ocupacao=? WHERE data=? AND id_leito=?",
                      (identificador, row["data"], lid))
    for col, tipo in (("nome", "TEXT"), ("idade_anos", "INTEGER"), ("idade_meses", "INTEGER"),
                      ("sexo", "TEXT"), ("diagnostico", "TEXT"), ("pref_sim", "TEXT"), ("pref_nao", "TEXT"),
                      ("cor", "TEXT"), ("consistencia", "TEXT"), ("via", "TEXT"),
                      ("dm", "INTEGER DEFAULT 0"), ("has", "INTEGER DEFAULT 0"),
                      ("laxativa", "INTEGER DEFAULT 0"), ("constipante", "INTEGER DEFAULT 0"),
                      ("drc", "INTEGER DEFAULT 0"), ("suplementos_json", "TEXT"),
                      ("visita_json", "TEXT DEFAULT '{}'")):
        if col not in cols("mapa_dia"):
            c.execute("ALTER TABLE mapa_dia ADD COLUMN %s %s" % (col, tipo))
    # Migra o sexo que versões anteriores guardavam somente dentro de visita_json.
    for row in c.execute("SELECT data,id_leito,visita_json FROM mapa_dia WHERE (sexo IS NULL OR sexo='') AND visita_json IS NOT NULL").fetchall():
        try:
            visita_legada = json.loads(row["visita_json"] or "{}")
        except (TypeError, ValueError):
            visita_legada = {}
        sexo_legado = visita_legada.get("sexo") if isinstance(visita_legada, dict) else None
        if sexo_legado in ("H", "M"):
            c.execute("UPDATE mapa_dia SET sexo=? WHERE data=? AND id_leito=?",
                      (sexo_legado, row["data"], row["id_leito"]))
    # Imagens e público-alvo ficam no banco compartilhado; os registros antigos seguem visíveis aos três setores.
    for col, tipo in (("imagem_data", "TEXT"), ("imagem_tipo", "TEXT"),
                      ("setores_json", "TEXT NOT NULL DEFAULT '[\"copa\",\"almox\",\"cozinha\"]'"),
                      ("blocos_json", "TEXT NOT NULL DEFAULT '[]'")):
        if col not in cols("orientacoes"):
            c.execute("ALTER TABLE orientacoes ADD COLUMN %s %s" % (col, tipo))
    # Metadados comerciais e snapshots de custo são aditivos: bancos antigos mantêm todo o histórico.
    for col, tipo in (("preco_unitario", "REAL"), ("embalagem_qtd", "REAL"), ("embalagem_un", "TEXT"), ("tbca_id", "TEXT"), ("ativo", "INTEGER NOT NULL DEFAULT 1"), ("categoria", "TEXT NOT NULL DEFAULT 'Gêneros alimentícios'"), ("validade", "TEXT")):
        if col not in cols("itens"):
            c.execute("ALTER TABLE itens ADD COLUMN %s %s" % (col, tipo))
    if "observacao" not in cols("movimentos"):
        c.execute("ALTER TABLE movimentos ADD COLUMN observacao TEXT")
    # Unidades antigas são convertidas para a unidade-base, preservando o conteúdo físico.
    # O valor por embalagem/preço não muda; apenas a representação da quantidade é normalizada.
    c.execute("UPDATE itens SET embalagem_qtd=embalagem_qtd*1000, embalagem_un='g' "
              "WHERE lower(trim(embalagem_un))='kg' AND embalagem_qtd IS NOT NULL")
    c.execute("UPDATE itens SET embalagem_qtd=embalagem_qtd/1000, embalagem_un='g' "
              "WHERE lower(trim(embalagem_un))='mg' AND embalagem_qtd IS NOT NULL")
    c.execute("UPDATE itens SET embalagem_qtd=embalagem_qtd*1000, embalagem_un='ml' "
              "WHERE lower(trim(embalagem_un))='l' AND embalagem_qtd IS NOT NULL")
    c.execute("UPDATE itens SET embalagem_un=lower(trim(embalagem_un)) "
              "WHERE embalagem_un IS NOT NULL")
    for col in ("preco_unitario_snapshot", "custo_snapshot"):
        if col not in cols("movimentos"):
            c.execute("ALTER TABLE movimentos ADD COLUMN %s REAL" % col)
    if "id_setor" not in cols("correcoes"):
        c.execute("ALTER TABLE correcoes ADD COLUMN id_setor INTEGER")
    c.execute("UPDATE usuarios SET perfil='copa' WHERE perfil IN ('setor','estoque_copa')")
    # A copa passa a compartilhar o mapa inteiro; o setor continua identificando cada leito.
    c.execute("UPDATE usuarios SET id_setor=NULL WHERE perfil='copa'")
    c.executemany("INSERT OR IGNORE INTO refeicoes_cfg VALUES(?,?,?,?)", CFG_INICIAL)
    for slug, titulo, texto, ordem in ORIENTACOES_INICIAIS:
        c.execute("INSERT OR IGNORE INTO orientacoes(slug,titulo,texto,ordem,atualizado_em) VALUES(?,?,?,?,?)",
                  (slug, titulo, texto, ordem, agora()))
    for slug, titulo, texto, _ordem in ORIENTACOES_INICIAIS:
        c.execute("UPDATE orientacoes SET titulo=?, texto=?, setores_json='[\"copa\"]', atualizado_em=? "
                  "WHERE slug=? AND atualizado_por IS NULL",
                  (titulo, texto, agora(), slug))
    # As ilustrações de preparo que antes apareciam apenas em um cartão separado
    # passam a integrar a orientação persistente de diluição. Não altera materiais
    # já personalizados nem imagens que o administrador tenha enviado.
    diluicao = c.execute(
        "SELECT id, texto, blocos_json, atualizado_por FROM orientacoes WHERE slug='diluicao'"
    ).fetchone()
    if diluicao and diluicao["atualizado_por"] is None:
        try:
            blocos_existentes = json.loads(diluicao["blocos_json"] or "[]")
        except (TypeError, ValueError):
            blocos_existentes = []
        if not isinstance(blocos_existentes, list):
            blocos_existentes = []
        blocos_padrao = _blocos_padrao_orientacao_diluicao(diluicao["texto"])
        arquivos_existentes = {
            str(item.get("arquivo") or "")
            for item in blocos_existentes
            if isinstance(item, dict) and item.get("tipo") == "imagem"
        }
        imagens_faltantes = [
            item for item in blocos_padrao[1:]
            if item.get("arquivo") and item["arquivo"] not in arquivos_existentes
        ]
        alterou = False
        if not blocos_existentes and len(blocos_padrao) > 1:
            blocos_existentes = blocos_padrao
            alterou = True
        elif imagens_faltantes:
            if not any(isinstance(item, dict) and item.get("tipo") == "texto" for item in blocos_existentes):
                blocos_existentes.insert(0, {"tipo": "texto", "texto": diluicao["texto"]})
            blocos_existentes.extend(imagens_faltantes)
            alterou = True
        if alterou:
            c.execute(
                "UPDATE orientacoes SET blocos_json=? WHERE id=?",
                (json.dumps(blocos_existentes, ensure_ascii=False), diluicao["id"]),
            )
    # Os materiais originais eram instruções operacionais da Copa. Se uma versão
    # anterior os deixou marcados para todos os setores, corrige o escopo uma vez;
    # escolhas setoriais personalizadas (subconjuntos) são preservadas.
    for slug, _titulo, _texto, _ordem in ORIENTACOES_INICIAIS:
        linha = c.execute("SELECT setores_json FROM orientacoes WHERE slug=?", (slug,)).fetchone()
        try:
            setores_existentes = json.loads(linha["setores_json"] or "[]") if linha else []
        except (TypeError, ValueError):
            setores_existentes = []
        if not setores_existentes or set(setores_existentes) == {"copa", "almox", "cozinha"}:
            c.execute("UPDATE orientacoes SET setores_json='[\"copa\"]' WHERE slug=?", (slug,))


def _registrar_log_http(evento, erro=False):
    """Registra diagnóstico HTTP sem corpo, credenciais, cookies ou cabeçalhos."""
    try:
        caminho = _HTTP_LOG_PATH
        if caminho is None:
            base = (Path(os.path.dirname(os.path.abspath(sys.executable)))
                    if getattr(sys, "frozen", False) else AQUI.parent)
            caminho = base / "logs" / "servidor_mobile.log"
        caminho = Path(caminho)
        caminho.parent.mkdir(parents=True, exist_ok=True)
        if caminho.exists() and caminho.stat().st_size > 2 * 1024 * 1024:
            antigo = caminho.with_name(caminho.name + ".1")
            try:
                antigo.unlink()
            except FileNotFoundError:
                pass
            caminho.replace(antigo)
        ctx = _HTTP_CONTEXT
        linha = "[%s] http request_id=%s metodo=%s rota=%s origem=%s %s" % (
            datetime.now().isoformat(timespec="seconds"),
            getattr(ctx, "request_id", "-"), getattr(ctx, "metodo", "-"),
            getattr(ctx, "rota", "-"), getattr(ctx, "origem", "-"), evento
        )
        with caminho.open("a", encoding="utf-8") as log:
            log.write(linha + chr(10))
            if erro:
                log.write(traceback.format_exc())
                if not traceback.format_exc().endswith(chr(10)):
                    log.write(chr(10))
    except OSError:
        # Diagnóstico nunca pode derrubar o atendimento HTTP.
        pass


def _registrar_log_preparo(etapa):
    """Registra etapas técnicas do primeiro preparo empacotado, sem dados clínicos."""
    if not getattr(sys, "frozen", False):
        return
    try:
        pasta = Path(os.path.dirname(os.path.abspath(sys.executable))) / "logs"
        pasta.mkdir(parents=True, exist_ok=True)
        with open(pasta / "servidor_mobile.log", "a", encoding="utf-8") as log:
            log.write("[%s] preparo: %s\\n" % (datetime.now().isoformat(timespec="seconds"), etapa))
    except OSError:
        pass


def preparar_banco(db, redefinir=False):
    """Prepara o banco e aplica a senha inicial fixa do admin uma única vez.

    Bancos antigos recebem a credencial inicial solicitada na primeira atualização;
    depois disso, alterações de senha feitas pelo administrador são preservadas.
    """
    _registrar_log_preparo("início")
    Path(db).parent.mkdir(parents=True, exist_ok=True)
    _registrar_log_preparo("diretório preparado")
    c = None
    try:
        # Em uma instalação nova, monta o esquema em memória e publica o arquivo
        # completo por substituição atômica. Isso evita expor um banco parcialmente
        # inicializado e contorna bloqueios do arquivo durante a sequência de DDLs
        # observados no executável Windows. Bancos existentes nunca são substituídos:
        # recebem somente as instruções idempotentes e as migrações incrementais.
        caminho = Path(db)
        banco_existente = caminho.is_file() and caminho.stat().st_size > 0
        if not banco_existente:
            temporario = "%s.bootstrap-%s-%s.tmp" % (db, os.getpid(), threading.get_ident())
            memoria = sqlite3.connect(":memory:", timeout=3.0)
            destino = None
            try:
                _registrar_log_preparo(
                    "bootstrap em memória iniciado; sqlite=%s" % sqlite3.sqlite_version
                )
                memoria.executescript(ESQUEMA)
                memoria.commit()
                destino = conectar(temporario)
                memoria.backup(destino)
                destino.commit()
                destino.close()
                destino = None
                memoria.close()
                memoria = None
                os.replace(temporario, db)
                _registrar_log_preparo("bootstrap em memória publicado atomicamente")
            finally:
                if destino is not None:
                    destino.close()
                if memoria is not None:
                    memoria.close()
                if os.path.exists(temporario):
                    os.remove(temporario)
        else:
            comandos_esquema = [comando.strip() for comando in ESQUEMA.split(";") if comando.strip()]
            for indice, comando in enumerate(comandos_esquema, start=1):
                _registrar_log_preparo("DDL %d/%d iniciado" % (indice, len(comandos_esquema)))
                c = conectar(db)
                _registrar_log_preparo("DDL %d conexão aberta" % indice)
                try:
                    c.execute(comando)
                    c.commit()
                except Exception as erro_ddl:
                    _registrar_log_preparo("DDL %d falhou: %s" % (indice, erro_ddl))
                    raise
                finally:
                    c.close()
                    c = None
                _registrar_log_preparo("DDL %d concluído e conexão fechada" % indice)
        c = conectar(db)
        _registrar_log_preparo("conexão final aberta; sqlite=%s" % sqlite3.sqlite_version)
        # O desktop mantém conexões de leitura enquanto o worker prepara o serviço.
        # Em journal DELETE, leitores podem bloquear o COMMIT do bootstrap no Windows.
        # WAL permite leitores concorrentes sem bloquear a publicação das alterações.
        modo_journal = c.execute("PRAGMA journal_mode=WAL").fetchone()[0]
        if str(modo_journal).lower() != "wal":
            raise RuntimeError(
                "Não foi possível habilitar WAL no banco mobile (modo=%s)." % modo_journal
            )
        _registrar_log_preparo("journal_mode=%s" % modo_journal)
        _registrar_log_preparo("esquema criado/verificado")
        migrar(c)
        _registrar_log_preparo("migrações concluídas")
        c.execute("INSERT OR IGNORE INTO sistema_config(chave,valor) VALUES('server_identity',?)",
                  (secrets.token_urlsafe(24),))
        adm = c.execute("SELECT id FROM usuarios WHERE login='admin'").fetchone()
        senha = None
        inicializada = c.execute(
            "SELECT valor FROM sistema_config WHERE chave='senha_admin_inicial_aplicada'"
        ).fetchone()
        if adm is None:
            criar_usuario(c, "admin", "Administrador", "admin", None, SENHA_ADMIN_INICIAL)
            adm = c.execute("SELECT id FROM usuarios WHERE login='admin'").fetchone()
            senha = SENHA_ADMIN_INICIAL
        elif redefinir:
            senha = secrets.token_urlsafe(8)
            definir_senha(c, adm["id"], senha)
        elif inicializada is None:
            definir_senha(c, adm["id"], SENHA_ADMIN_INICIAL)
            senha = SENHA_ADMIN_INICIAL
        c.execute(
            "INSERT OR REPLACE INTO sistema_config(chave,valor) VALUES('senha_admin_inicial_aplicada','1')"
        )
        c.commit()
        _registrar_log_preparo("commit concluído")
        # Não força checkpoint manual durante a inicialização. O SQLite mantém
        # o WAL e executa seus checkpoints automáticos; no Windows, forçar a
        # sincronização aqui pode atrasar a abertura do serviço antes do listen.
        return senha
    except Exception:
        if c is not None:
            c.rollback()
        raise
    finally:
        if c is not None:
            _registrar_log_preparo("fechamento da conexão iniciado")
            c.close()
            _registrar_log_preparo("fechamento da conexão concluído")


def pub(u):
    return {"id": u["id"], "nome": u["nome"], "perfil": u["perfil"], "id_setor": u["id_setor"], "estoque": EST_PERFIL.get(u["perfil"])}


# --------------------------------------------------------------- autenticação
def login(c, ip, b):
    # Marcadores estáticos; não registrar login, senha, hash ou token.
    _registrar_log_http("login etapa=validar_tentativas")
    falhas = [t for t in FALHAS.get(ip, []) if t > time.time() - 300]
    if len(falhas) >= 8:
        _registrar_log_http("login resultado=bloqueio_tentativas")
        raise Erro("Muitas tentativas. Aguarde alguns minutos.", 429)
    _registrar_log_http("login etapa=consultar_usuario")
    r = c.execute("SELECT * FROM usuarios WHERE login=? AND ativo=1", (str(b.get("login", "")).strip().lower(),)).fetchone()
    _registrar_log_http("login etapa=verificar_credencial")
    if not r or not hmac.compare_digest(r["senha"], hash_senha(str(b.get("senha", "")), r["salt"])):
        FALHAS[ip] = falhas + [time.time()]
        _registrar_log_http("login resultado=credencial_rejeitada")
        raise Erro("Login ou senha incorretos.", 401)
    tok = secrets.token_urlsafe(24)
    SESSOES[tok] = (r["id"], time.time() + 12 * 3600)
    _registrar_log_http("login resultado=autenticacao_concluida")
    return {"token": tok, "usuario": pub(dict(r)), "hoje": hoje()}


def usuario(c, auth):
    s = SESSOES.get(auth[7:] if auth.startswith("Bearer ") else "")
    if not s or s[1] < time.time():
        raise Erro("Sessão expirada. Entre novamente.", 401)
    r = c.execute("SELECT * FROM usuarios WHERE id=? AND ativo=1", (s[0],)).fetchone()
    if not r:
        raise Erro("Usuário desativado.", 401)
    return dict(r)


def setor_alvo(c, u, pedido):
    """Admin e nutrição seguem o setor configurado; qualquer conta Copa pode operar todos os setores."""
    p, sid = u["perfil"], u["id_setor"]
    if p == "admin":
        sid = pedido
    elif p == "copa":
        # A Copa é um perfil hospitalar compartilhado: não existe restrição por
        # setor nem por leito. O pedido identifica apenas o setor atualmente aberto.
        sid = pedido
        if not sid:
            primeiro = c.execute("SELECT id FROM setores ORDER BY id LIMIT 1").fetchone()
            sid = primeiro["id"] if primeiro else None
    elif p == "nutricionista" and sid is None:
        sid = pedido
    elif p != "nutricionista":
        raise Erro("Sem permissão para este setor.", 403)
    if not sid:
        raise Erro("Escolha o setor." if p in STAFF or p == "copa" else "Seu usuário não tem setor definido. Fale com o administrador.")
    s = c.execute("SELECT * FROM setores WHERE id=?", (int(sid),)).fetchone()
    if not s:
        raise Erro("Setor não encontrado.", 404)
    return dict(s)


def estoque_alvo(u, pedido):
    perfil = u["perfil"]
    if perfil == "admin":
        est = pedido
    elif perfil == "nutricionista":
        est = "almox"
    else:
        est = EST_PERFIL.get(perfil)
    if est not in ESTOQUES:
        raise Erro("Sem permissão para este estoque.", 403)
    return est


def dia_alvo(u, pedido):
    """Copa e estoquistas só mexem no PRÓPRIO DIA (data do servidor); só admin e nutricionista escolhem a data."""
    return dia_valido(pedido) if (u["perfil"] in STAFF and pedido) else hoje()


# --------------------------------------------- mapa: normalização e gravação
def _normalizar_visita(raw):
    """Valida e serializa os dados clínicos complementares registrados pelo administrador."""
    if raw in (None, ""):
        return {}
    if not isinstance(raw, dict):
        raise Erro("Os dados da visita clínica precisam formar um objeto.")
    numericos = {
        "aj_cm": (0, 100), "pp_cm": (0, 100), "pb_cm": (0, 100),
        "altura_cm": (0, 250), "peso_kg": (0, 500),
        "meta_kcal": (0, 10000), "meta_proteina_g": (0, 1000),
        "meta_kcal_kg": (0, 100), "meta_proteina_g_kg": (0, 10),
        "meta_fibras_g": (0, 500), "meta_hidrica_ml": (0, 20000),
        "diurese_24h_ml": (0, 19500), "ingestao_hidrica_ml": (0, 20000),
        "fi_freq": (0, 30), "fi_dias_ausente": (0, 365), "dva": (0, 1),
    }
    textos = {
        "sexo": 1, "altura_origem": 1, "altura_metodo": 240,
        "peso_origem": 1, "peso_metodo": 240, "peso_medido_em": 32,
        "aj_origem": 1, "pp_origem": 1, "pb_origem": 1,
        "data_reavaliacao": 10, "tipo_dieta": 120, "condicoes": 200,
        "fi_estado": 1, "nrs2002_classificacao": 300,
        "avaliacao_classificacao": 300, "alergias_intolerancias": 500,
        "motivo_antropometria_nao_realizada": 300, "edema": 40,
        "ascite": 40, "drc_estagio": 8,
    }
    json_campos = ("nrs2002_json", "avaliacao_json", "pediatria_oms_json", "escalas_visita_json",
                   "amputacoes_json", "meta_hidrica_json", "caracteristicas_copa_json")
    saida = {}
    for campo, (minimo, maximo) in numericos.items():
        valor = raw.get(campo)
        if valor in (None, ""):
            saida[campo] = None
            continue
        try:
            numero = float(str(valor).replace(",", "."))
        except (TypeError, ValueError):
            raise Erro("Valor numérico inválido em %s." % campo)
        if not math.isfinite(numero) or numero < minimo or numero > maximo:
            raise Erro("Valor fora do limite em %s." % campo)
        saida[campo] = numero
    for campo, limite in textos.items():
        valor = str(raw.get(campo) or "").strip()
        if len(valor) > limite:
            raise Erro("Texto muito longo em %s." % campo)
        saida[campo] = valor or None
    if saida.get("sexo") not in (None, "H", "M"):
        raise Erro("Sexo inválido na visita.")
    if saida.get("altura_origem") not in (None, "E", "A", "I", "R", "F"):
        raise Erro("Origem da altura inválida.")
    if saida.get("peso_origem") not in (None, "E", "A", "I", "R", "F"):
        raise Erro("Origem do peso inválida.")
    for campo in ("aj_origem", "pp_origem", "pb_origem"):
        if saida.get(campo) not in (None, "A", "I"):
            raise Erro("Origem inválida em %s." % campo)
    if saida.get("fi_estado") not in (None, "P", "A"):
        raise Erro("Estado intestinal inválido.")
    diar = raw.get("fi_diarreica", False)
    if diar not in (None, "", True, False, 0, 1, "0", "1"):
        raise Erro("Marcação de fezes diarreicas inválida.")
    saida["fi_diarreica"] = diar is True or diar == 1 or diar == "1"
    for campo in ("antropometria_nao_realizada", "hemodialise", "itu"):
        valor = raw.get(campo, False)
        if valor not in (None, "", True, False, 0, 1, "0", "1"):
            raise Erro("Marcação inválida em %s." % campo)
        saida[campo] = valor is True or valor == 1 or valor == "1"
    if saida.get("drc_estagio") not in (None, "G1", "G2", "G3a", "G3b", "G4", "G5", "G5D"):
        raise Erro("Estágio da DRC inválido.")
    if saida.get("edema") not in (None, "Ausente", "+ tornozelo (1 kg)", "++ joelho (3,5 kg)", "+++ raiz da coxa (5,5 kg)", "++++ anasarca (11 kg)"):
        raise Erro("Grau de edema inválido.")
    if saida.get("ascite") not in (None, "Ausente", "Leve (2,2 kg)", "Moderada (6 kg)", "Grave (14 kg)"):
        raise Erro("Grau de ascite inválido.")
    if saida["antropometria_nao_realizada"] and not saida.get("motivo_antropometria_nao_realizada"):
        raise Erro("Informe o motivo da antropometria não realizada.")
    for campo in json_campos:
        valor = raw.get(campo)
        if valor in (None, ""):
            saida[campo] = None
            continue
        if isinstance(valor, str):
            try:
                objeto = json.loads(valor)
            except (TypeError, ValueError):
                raise Erro("JSON clínico inválido em %s." % campo)
        else:
            objeto = valor
        if not isinstance(objeto, (dict, list)):
            raise Erro("Estrutura clínica inválida em %s." % campo)
        try:
            serializado = json.dumps(objeto, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        except (TypeError, ValueError):
            raise Erro("Estrutura clínica inválida em %s." % campo)
        if len(serializado) > 30000:
            raise Erro("Dados clínicos excedem o limite permitido.")
        saida[campo] = serializado
    meta_hidrica_json = saida.get("meta_hidrica_json")
    if meta_hidrica_json:
        try:
            meta_hidrica_dados = json.loads(meta_hidrica_json)
        except (TypeError, ValueError):
            raise Erro("A meta hídrica está em formato inválido.")
        if not isinstance(meta_hidrica_dados, dict):
            raise Erro("A meta hídrica precisa formar um objeto.")
        fator_hidrico = meta_hidrica_dados.get("fator_ml_kg")
        if fator_hidrico not in (None, 25, 25.0, 30, 30.0, 35, 35.0, 40, 40.0):
            raise Erro("Fator hídrico em mL/kg/dia inválido.")
        if meta_hidrica_dados.get("drc") is True and fator_hidrico is not None:
            raise Erro("Pacientes com DRC não podem receber fator hídrico em mL/kg/dia.")
    amplitudes = saida.get("amputacoes_json")
    if amplitudes:
        try:
            amputacoes = json.loads(amplitudes)
        except (TypeError, ValueError):
            raise Erro("Os níveis de amputação estão em formato inválido.")
        niveis_validos = {"Mão", "Antebraço + mão", "Braço inteiro", "Pé", "Perna abaixo do joelho", "Perna inteira"}
        if not isinstance(amputacoes, dict) or set(amputacoes) - niveis_validos:
            raise Erro("Os níveis de amputação são inválidos.")
        if any(isinstance(v, bool) or v not in (0, 1, 2) for v in amputacoes.values()):
            raise Erro("Cada nível de amputação deve ser 0, 1 ou 2.")
        membros = {"sup": 0, "inf": 0}
        grupos = {"Mão": "sup", "Antebraço + mão": "sup", "Braço inteiro": "sup",
                  "Pé": "inf", "Perna abaixo do joelho": "inf", "Perna inteira": "inf"}
        for nivel, valor in amputacoes.items():
            membros[grupos[nivel]] += valor
        if any(valor > 2 for valor in membros.values()):
            raise Erro("Marque somente o nível mais proximal de cada membro amputado.")
    return saida


def _volume_suplemento_atual(item, data_referencia):
    """Calcula o volume por oferta pela evolução diária, sem arredondamento inteiro."""
    try:
        inicial = float(item.get("volume_inicial_ml") or item.get("ml_oferta") or 0)
        if not item.get("progressao_autorizada"):
            return inicial
        meta = float(item.get("meta_ml_oferta") or inicial)
        incremento_txt = item.get("incremento_diario_ml")
        if incremento_txt in (None, ""):
            return inicial
        incremento = float(incremento_txt)
        inicio = date.fromisoformat(str(item.get("data_inicio_evolucao") or data_referencia)[:10])
        referencia = date.fromisoformat(str(data_referencia)[:10])
    except (TypeError, ValueError):
        return float(item.get("ml_oferta") or 0)
    if incremento not in (30.0, 40.0) or meta < inicial or inicial < 0:
        return inicial
    dias = max(0, (referencia - inicio).days)
    return round(min(meta, inicial + dias * incremento), 2)


def norm(l, permitir_selecao=False, data_referencia=None, suplementos_atuais=None):
    """Normaliza o mapa da Copa e os detalhes estruturados da dieta e suplementação."""
    def t(k, n=120):
        return str(l.get(k) or "").strip()[:n]

    def i(k, mx):
        v = l.get(k)
        if v in (None, ""):
            return None
        try:
            x = int(float(v))
        except (TypeError, ValueError):
            raise Erro("Idade inválida.")
        if not 0 <= x <= mx:
            raise Erro("Idade fora do limite.")
        return x

    def flag(k):
        return int(bool(l.get(k)))

    def volume_agua(valor, rotulo):
        if valor in (None, ""):
            return None
        try:
            numero = float(valor)
        except (TypeError, ValueError, OverflowError):
            raise Erro(f"{rotulo} inválido.")
        if not 0 <= numero <= 5000:
            raise Erro(f"Confira {rotulo.lower()}.")
        return numero

    consistencias = ("Livre", "Branda", "Pastosa", "Líq/Past", "Líquida")
    vias = ("Oral", "Enteral", "Zero")
    if "sexo" in l:
        sexo = t("sexo", 1)
    else:  # compatibilidade com APKs antigos que enviavam o sexo dentro de visita
        visita_legada = l.get("visita") if isinstance(l.get("visita"), dict) else {}
        sexo = str(visita_legada.get("sexo") or "").strip()[:1]
    if sexo and sexo not in ("H", "M"):
        raise Erro("Sexo inválido. Selecione Masculino ou Feminino.")
    cor = t("cor", 4)
    if cor and cor not in ("B", "N"):
        raise Erro("Cor inválida.")
    consistencia = t("consistencia", 40)
    via = t("via", 20)
    if consistencia and consistencia not in consistencias:
        raise Erro("Consistência inválida.")
    if via and via not in vias:
        raise Erro("Via de alimentação inválida.")

    suplementos = l.get("suplementos") or []
    if not isinstance(suplementos, list) or len(suplementos) > 20:
        raise Erro("Lista de suplementos inválida.")
    sup_norm = []
    refeicoes_validas = set(REFEICOES)
    suplementos_atuais_por_id = {
        str(item.get("id_suplemento")): item
        for item in (suplementos_atuais or []) if isinstance(item, dict)
    }
    for s in suplementos:
        if not isinstance(s, dict):
            raise Erro("Suplemento inválido.")
        try:
            sid = int(s.get("id_suplemento"))
            ml = float(s.get("ml_oferta") or 0)
        except (TypeError, ValueError):
            raise Erro("Volume do suplemento inválido.")
        agua = volume_agua(s.get("agua_ml"), "Volume diário de água")
        agua_separada_ml = volume_agua(s.get("agua_separada_ml"), "Volume diário de água separada")
        if sid <= 0 or not 0 <= ml <= 5000:
            raise Erro("Confira o volume do suplemento.")
        preparacoes = s.get("preparacoes") or []
        if not isinstance(preparacoes, list) or len(preparacoes) > 6:
            raise Erro("Preparações do suplemento inválidas.")
        preparacoes_norm = []
        for p in preparacoes:
            if not isinstance(p, dict):
                raise Erro("Preparação de suplemento inválida.")
            refeicao = str(p.get("refeicao") or "")
            if refeicao not in refeicoes_validas:
                raise Erro("Refeição de suplemento inválida.")
            try:
                dose = float(p.get("dose") or 0)
            except (TypeError, ValueError):
                raise Erro("Dose da preparação inválida.")
            agua_dose = volume_agua(p.get("agua_adicionada_ml"), "Água misturada")
            agua_separada = volume_agua(p.get("agua_separada_ml"), "Água separada")
            if not 0 < dose <= 5000:
                raise Erro("Confira a dose de cada refeição.")
            preparacoes_norm.append({
                "refeicao": refeicao, "dose": dose,
                "agua_adicionada_ml": agua_dose, "agua_separada_ml": agua_separada,
                "horario": str(p.get("horario") or "")[:5] or None
            })
        progressao_autorizada = bool(s.get("progressao_autorizada"))
        unidade_sup = str(s.get("unidade") or s.get("emb_un") or "ml").strip().lower()
        if progressao_autorizada and via != "Enteral":
            raise Erro("A progressão automática só pode ser autorizada para paciente em dieta enteral.")
        volume_anterior = s.get("volume_anterior_ml")
        try:
            volume_anterior = float(volume_anterior) if volume_anterior not in (None, "") else None
        except (TypeError, ValueError):
            raise Erro("Volume anterior da dieta enteral inválido.")
        motivo_regressao = str(s.get("motivo_regressao") or "").strip()[:1000]
        motivo_substituicao = str(s.get("motivo_substituicao") or "").strip()[:1000]
        suplemento_anterior = str(s.get("suplemento_anterior") or "").strip()[:120]
        gramas_por_medida = s.get("gramas_por_medida")
        try:
            gramas_por_medida = float(gramas_por_medida) if gramas_por_medida not in (None, "") else None
        except (TypeError, ValueError):
            raise Erro("Gramatura por medida inválida.")
        if gramas_por_medida is not None and not 0 < gramas_por_medida <= 1000:
            raise Erro("A gramatura por medida deve ser positiva e válida.")
        if gramas_por_medida is not None and unidade_sup != "g":
            raise Erro("A referência de gramas por medida exige unidade do suplemento em gramas.")
        rotulo_medida = str(s.get("rotulo_medida") or "").strip()[:60]
        composicao = {}
        for campo in ("kcal_100", "ptn_100", "lip_100", "carb_100", "sod_100"):
            valor = s.get(campo)
            try:
                composicao[campo] = float(valor) if valor not in (None, "") else None
            except (TypeError, ValueError):
                raise Erro("Composição nutricional inválida no suplemento.")
            if composicao[campo] is not None and composicao[campo] < 0:
                raise Erro("A composição nutricional não pode ser negativa.")
        referencia = {}
        for campo in ("dose_ref", "volume_final_ref_ml"):
            valor = s.get(campo)
            try:
                referencia[campo] = float(valor) if valor not in (None, "") else None
            except (TypeError, ValueError):
                raise Erro("Dados de diluição da referência inválidos.")
            if referencia[campo] is not None and referencia[campo] < 0:
                raise Erro("Dose e volume final de referência não podem ser negativos.")
            if referencia[campo] == 0:
                referencia[campo] = None
        referencia["unidade_dose_ref"] = str(s.get("unidade_dose_ref") or "").strip()[:12]
        if preparacoes_norm:
            refs = [p["refeicao"] for p in preparacoes_norm]
            ml = float(preparacoes_norm[0]["dose"])
            valores_agua = [p["agua_adicionada_ml"] for p in preparacoes_norm]
            valores_separados = [p["agua_separada_ml"] for p in preparacoes_norm]
            # Se a informação por refeição está incompleta, preservar eventual
            # total diário já recebido, mas não fabricar uma distribuição.
            if all(valor is not None for valor in valores_agua):
                agua = sum(valores_agua)
            if all(valor is not None for valor in valores_separados):
                agua_separada_ml = sum(valores_separados)
            qtd_dia_configurada = sum(p["dose"] for p in preparacoes_norm)
            if ((agua is not None and agua > 5000)
                    or (agua_separada_ml is not None and agua_separada_ml > 5000)):
                raise Erro("O volume diário de água do suplemento excede o limite permitido.")
        else:
            refs = list(dict.fromkeys(str(x) for x in (s.get("refeicoes") or []) if str(x) in refeicoes_validas))
            qtd_dia_configurada = None
        # A Copa apenas marca a inclusão; dose, água e refeições ficam sob responsabilidade do administrador.
        if (permitir_selecao or bool(s.get("pendente_configuracao"))) and ml == 0 and agua in (None, 0) and not refs:
            sup_norm.append({
                "id_suplemento": sid, "nome": str(s.get("nome") or "").strip()[:120],
                "modulo": str(s.get("modulo") or "").strip()[:80], "ml_oferta": 0.0,
                "volume_inicial_ml": 0.0, "volume_atual_ml": 0.0, "meta_ml_oferta": 0.0,
                "incremento_diario_ml": None, "data_inicio_evolucao": str(data_referencia or l.get("data") or hoje())[:10], "agua_ml": agua,
                "refeicoes": [], "preparacoes": [], "agua_separada_ml": agua_separada_ml,
                "ofertas_dia": 0, "qtd_dia": 0.0,
                "batido_fruta": (
                    bool(s.get("batido_fruta")) if "batido_fruta" in s
                    else bool(suplementos_atuais_por_id.get(str(sid), {}).get("batido_fruta", False))
                ), "diluido_em_agua": bool(s.get("diluido_em_agua")),
                "unidade": unidade_sup, "progressao_autorizada": False,
                "gramas_por_medida": gramas_por_medida, "rotulo_medida": rotulo_medida,
                **composicao, **referencia, "pendente_configuracao": True
            })
            continue
        if not refs:
            raise Erro("Selecione ao menos uma refeição para cada suplemento.")
        if progressao_autorizada and (unidade_sup != "ml" or any(abs(p["dose"] - ml) > 0.01 for p in preparacoes_norm)):
            raise Erro("A progressão enteral exige a mesma dose em mL para cada administração.")
        if volume_anterior is not None and volume_anterior < 0:
            raise Erro("O volume anterior não pode ser negativo.")
        if via == "Enteral" and volume_anterior is not None and ml < volume_anterior - 0.01 and not motivo_regressao:
            raise Erro("Informe o motivo da regressão do volume da dieta enteral.")
        if via == "Enteral" and suplemento_anterior and suplemento_anterior.casefold() != str(s.get("nome") or "").strip().casefold() and not motivo_substituicao:
            raise Erro("Informe o motivo da substituição do suplemento ou da dieta.")
        data_ref = str(data_referencia or l.get("data") or hoje())[:10]
        regrediu = via == "Enteral" and volume_anterior is not None and ml < volume_anterior - 0.01
        inicial = ml if regrediu else float(s.get("volume_inicial_ml") or ml)
        meta = max(float(s.get("meta_ml_oferta") or inicial), inicial) if regrediu else float(s.get("meta_ml_oferta") or inicial)
        incremento = None
        if progressao_autorizada:
            try:
                incremento = float(s.get("incremento_diario_ml"))
            except (TypeError, ValueError):
                raise Erro("Selecione explicitamente o acréscimo de 30 ou 40 mL por oferta/dia.")
            if incremento not in (30, 40):
                raise Erro("Selecione explicitamente o acréscimo de 30 ou 40 mL por oferta/dia.")
        inicio = data_ref if regrediu else str(s.get("data_inicio_evolucao") or data_ref)[:10]
        try:
            date.fromisoformat(inicio)
        except ValueError:
            raise Erro("Data inicial da evolução do suplemento inválida.")
        if inicial <= 0 or meta < inicial or meta > 5000:
            raise Erro("Confira o volume inicial e a meta da dieta enteral.")
        volume_atual = _volume_suplemento_atual({
            "volume_inicial_ml": inicial, "meta_ml_oferta": meta,
            "incremento_diario_ml": incremento, "data_inicio_evolucao": inicio,
            "progressao_autorizada": progressao_autorizada
        }, data_ref)
        if progressao_autorizada:
            for preparacao in preparacoes_norm:
                preparacao["dose"] = volume_atual
        sup_norm.append({
            "id_suplemento": sid, "nome": str(s.get("nome") or "").strip()[:120],
            "modulo": str(s.get("modulo") or "").strip()[:80],
            "ml_oferta": (volume_atual if progressao_autorizada else ml),
            "volume_inicial_ml": inicial, "volume_atual_ml": volume_atual,
            "meta_ml_oferta": meta, "incremento_diario_ml": incremento,
            "data_inicio_evolucao": inicio, "agua_ml": agua, "agua_separada_ml": agua_separada_ml,
            "refeicoes": refs, "preparacoes": preparacoes_norm,
            "ofertas_dia": len(refs),
            "qtd_dia": (volume_atual * len(refs) if progressao_autorizada else
                        (qtd_dia_configurada if qtd_dia_configurada is not None else volume_atual * len(refs))),
            "batido_fruta": (
                bool(s.get("batido_fruta")) if "batido_fruta" in s
                else bool(suplementos_atuais_por_id.get(str(sid), {}).get("batido_fruta", False))
            ), "unidade": unidade_sup,
            **composicao, **referencia, "gramas_por_medida": gramas_por_medida, "rotulo_medida": rotulo_medida,
            "progressao_autorizada": progressao_autorizada,
            "diluido_em_agua": bool(s.get("diluido_em_agua")),
            "volume_anterior_ml": volume_anterior, "motivo_regressao": motivo_regressao,
            "motivo_substituicao": motivo_substituicao, "suplemento_anterior": suplemento_anterior
        })

    try:
        id_paciente = int(l.get("id_paciente")) if l.get("id_paciente") not in (None, "") else None
    except (TypeError, ValueError):
        raise Erro("Identificador do paciente inválido.")
    if id_paciente is not None and id_paciente <= 0:
        raise Erro("Identificador do paciente inválido.")
    id_ocupacao = str(l.get("id_ocupacao") or "").strip()[:100] or None
    if id_ocupacao and any(ord(ch) < 32 for ch in id_ocupacao):
        raise Erro("Identificador da ocupação inválido.")
    n = {"id_paciente": id_paciente, "id_ocupacao": id_ocupacao, "nome": t("nome"), "idade_anos": i("idade_anos", 130), "idade_meses": i("idade_meses", 11),
         "sexo": sexo, "dieta": t("dieta", 300), "diagnostico": t("diagnostico", 200),
         "pref_sim": t("pref_sim", 200), "pref_nao": t("pref_nao", 200),
         "acompanhante": int(bool(l.get("acompanhante"))), "cor": cor,
         "consistencia": consistencia, "via": via, "dm": flag("dm"), "has": flag("has"),
         "laxativa": flag("laxativa"), "constipante": flag("constipante"), "drc": flag("drc"),
         "suplementos": sup_norm, "suplementos_json": json.dumps(sup_norm, ensure_ascii=False),
         "visita": _normalizar_visita(l.get("visita")),
         "visita_json": json.dumps(_normalizar_visita(l.get("visita")), ensure_ascii=False)}
    if not n["nome"]:
        n.update(id_paciente=None, id_ocupacao=None, idade_anos=None, idade_meses=None, dieta="", diagnostico="", pref_sim="", pref_nao="",
                 sexo="", acompanhante=0, cor="", consistencia="", via="", dm=0, has=0, laxativa=0,
                 constipante=0, drc=0, suplementos=[], suplementos_json="[]", visita={}, visita_json="{}")
    n["ocupado"] = int(bool(n["nome"]))
    return n


def timestamp_novo(novo, atual):
    """Compara timestamps ISO, aceitando registros antigos sem fuso e novos com fuso."""
    if not novo:
        return False
    if not atual:
        return True
    try:
        a = datetime.fromisoformat(str(novo).replace("Z", "+00:00"))
        b = datetime.fromisoformat(str(atual).replace("Z", "+00:00"))
        if a.tzinfo is None:
            a = a.replace(tzinfo=TZ)
        if b.tzinfo is None:
            b = b.replace(tzinfo=TZ)
        return a > b
    except (TypeError, ValueError):
        return str(novo).replace("T", " ") > str(atual).replace("T", " ")


def atual(c, tipo, data, chave):
    if tipo == "mapa":
        r = c.execute("SELECT id_paciente,id_ocupacao,ocupado,acompanhante,COALESCE(dieta,'') dieta,COALESCE(nome,'') nome,idade_anos,idade_meses,COALESCE(sexo,'') sexo,"
                      "COALESCE(diagnostico,'') diagnostico,COALESCE(pref_sim,'') pref_sim,COALESCE(pref_nao,'') pref_nao,"
                      "COALESCE(cor,'') cor,COALESCE(consistencia,'') consistencia,COALESCE(via,'') via,"
                      "COALESCE(dm,0) dm,COALESCE(has,0) has,COALESCE(laxativa,0) laxativa,"
                      "COALESCE(constipante,0) constipante,COALESCE(drc,0) drc,"
                      "COALESCE(suplementos_json,'[]') suplementos_json,COALESCE(visita_json,'{}') visita_json,por_perfil "
                      "FROM mapa_dia WHERE data=? AND id_leito=?", (data, int(chave)))
    elif tipo == "refeicao":
        sid, ref = chave.split("|")
        r = c.execute("SELECT qtd,por_perfil FROM refeicoes_dia WHERE data=? AND id_setor=? AND refeicao=?", (data, int(sid), ref))
    else:
        est, iid = chave.split("|")
        r = c.execute("SELECT qtd,por_perfil FROM estoque_dia WHERE data=? AND estoque=? AND id_item=?", (data, est, int(iid)))
    r = r.fetchone()
    return dict(r) if r else None


def gravar(c, tipo, data, chave, v, uid, perfil, origem="mobile"):
    t = v.get("_atualizado_em") or agora()
    if tipo == "mapa":
        anterior = atual(c, "mapa", data, chave)
        if not anterior:
            # O primeiro registro do dia pode substituir um paciente herdado do dia anterior.
            # Esse estado anterior também precisa entrar na trilha para reconciliar serviços offline.
            leito_ref = c.execute("SELECT id_setor FROM leitos WHERE id=?", (int(chave),)).fetchone()
            if leito_ref:
                herdado = next((x for x in linhas_mapa(c, leito_ref["id_setor"], data)
                                if int(x["id_leito"]) == int(chave)), None)
                if herdado and herdado.get("data_base") not in (None, data):
                    anterior = {k: herdado.get(k) for k in CAMPOS}
                    anterior["ocupado"] = herdado.get("ocupado")
                    anterior["id_paciente"] = herdado.get("id_paciente")
                    anterior["id_ocupacao"] = herdado.get("id_ocupacao")
                    anterior["por_perfil"] = herdado.get("por_perfil")
        if anterior:
            anterior.pop("por_perfil", None)
        anterior_ocupacao = c.execute("SELECT id_paciente,id_ocupacao,nome,ocupado FROM mapa_dia WHERE id_leito=? AND data<=? ORDER BY data DESC LIMIT 1",
                                       (int(chave), data)).fetchone()
        nome_novo = str(v.get("nome") or "").strip()
        if v.get("ocupado") and nome_novo:
            id_paciente = v.get("id_paciente")
            id_informado = str(v.get("id_ocupacao") or "").strip()
            mesma_ocupacao = bool(
                anterior_ocupacao and anterior_ocupacao["ocupado"]
                and anterior_ocupacao["id_ocupacao"] and id_informado
                and str(anterior_ocupacao["id_ocupacao"]) == id_informado
            )
            mesma_pessoa = bool(
                anterior_ocupacao and anterior_ocupacao["ocupado"]
                and id_paciente is not None and anterior_ocupacao["id_paciente"] is not None
                and str(anterior_ocupacao["id_paciente"]) == str(id_paciente)
                and str(anterior_ocupacao["nome"] or "").strip().casefold() == nome_novo.casefold()
            )
            if mesma_ocupacao:
                id_ocupacao = id_informado
            elif id_informado.startswith("offline:"):
                # O cliente cria um identificador próprio ao iniciar uma nova ocupação.
                id_ocupacao = id_informado
            elif mesma_pessoa and anterior_ocupacao["id_ocupacao"]:
                # Compatibilidade com clientes antigos que ainda enviam paciente:<id>.
                id_ocupacao = anterior_ocupacao["id_ocupacao"]
            else:
                id_ocupacao = "offline:" + secrets.token_hex(16)
        else:
            v["id_paciente"] = None
            id_ocupacao = None
        v["id_ocupacao"] = id_ocupacao
        campos = [k for k in CAMPOS if (anterior or {}).get(k) != v.get(k)]
        if campos:
            leito = c.execute("SELECT id_setor FROM leitos WHERE id=?", (int(chave),)).fetchone()
            usuario = c.execute("SELECT nome FROM usuarios WHERE id=?", (int(uid),)).fetchone()
            c.execute(
                "INSERT INTO mapa_historico(data,id_setor,id_leito,por_usuario,por_nome,por_perfil,atualizado_em,origem,campos_alterados,antes_json,depois_json) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (data, leito["id_setor"] if leito else None, int(chave), uid,
                 usuario["nome"] if usuario else "Usuário removido", perfil, t, origem,
                 json.dumps(campos, ensure_ascii=False),
                 json.dumps(anterior, ensure_ascii=False) if anterior is not None else None,
                 json.dumps({**{k: v.get(k) for k in CAMPOS}, "ocupado": v.get("ocupado"),
                             "id_ocupacao": id_ocupacao}, ensure_ascii=False)),
            )
        c.execute("INSERT INTO mapa_dia(data,id_leito,id_paciente,id_ocupacao,ocupado,acompanhante,dieta,nome,idade_anos,idade_meses,sexo,diagnostico,pref_sim,pref_nao,"
                  "cor,consistencia,via,dm,has,laxativa,constipante,drc,suplementos_json,visita_json,por_usuario,por_perfil,atualizado_em) "
                  "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(data,id_leito) DO UPDATE SET "
                  "id_paciente=excluded.id_paciente,id_ocupacao=excluded.id_ocupacao,ocupado=excluded.ocupado,acompanhante=excluded.acompanhante,dieta=excluded.dieta,nome=excluded.nome,"
                  "idade_anos=excluded.idade_anos,idade_meses=excluded.idade_meses,sexo=excluded.sexo,diagnostico=excluded.diagnostico,"
                  "pref_sim=excluded.pref_sim,pref_nao=excluded.pref_nao,cor=excluded.cor,consistencia=excluded.consistencia,"
                  "via=excluded.via,dm=excluded.dm,has=excluded.has,laxativa=excluded.laxativa,"
                  "constipante=excluded.constipante,drc=excluded.drc,suplementos_json=excluded.suplementos_json,"
                  "visita_json=excluded.visita_json,por_usuario=excluded.por_usuario,por_perfil=excluded.por_perfil,atualizado_em=excluded.atualizado_em",
                  (data, int(chave), v.get("id_paciente"), id_ocupacao, v["ocupado"], v.get("acompanhante", 0), v.get("dieta", ""), v.get("nome", ""),
                   v.get("idade_anos"), v.get("idade_meses"), v.get("sexo", ""), v.get("diagnostico", ""), v.get("pref_sim", ""),
                   v.get("pref_nao", ""), v.get("cor", ""), v.get("consistencia", ""), v.get("via", ""),
                   v.get("dm", 0), v.get("has", 0), v.get("laxativa", 0), v.get("constipante", 0), v.get("drc", 0),
                   v.get("suplementos_json", "[]"), v.get("visita_json", "{}"), uid, perfil, t))
    else:
        tab, cols = ("refeicoes_dia", "id_setor,refeicao") if tipo == "refeicao" else ("estoque_dia", "estoque,id_item")
        a, b = chave.split("|")
        a, b = (int(a), b) if tipo == "refeicao" else (a, int(b))
        c.execute("INSERT INTO %s(data,%s,qtd,por_usuario,por_perfil,atualizado_em) VALUES(?,?,?,?,?,?,?) ON CONFLICT(data,%s) DO UPDATE SET "
                  "qtd=excluded.qtd,por_usuario=excluded.por_usuario,por_perfil=excluded.por_perfil,atualizado_em=excluded.atualizado_em"
                  % (tab, cols, cols), (data, a, b, v["qtd"], uid, perfil, t))


def salvar(c, u, tipo, data, chave, rotulo, novo, sid=None):
    """Devolve 'ok', 'igual' ou 'pendente'. Se admin/nutricionista já gravou este dado no dia e a copa (ou estoquista)
    manda valor diferente, nada é sobrescrito: nasce uma correção pendente para eles aprovarem ou recusarem."""
    a = atual(c, tipo, data, chave)
    if a:
        por = a.pop("por_perfil")
        subst = "UPDATE correcoes SET status='substituida' WHERE tipo=? AND data=? AND chave=? AND status='pendente'"
        if all(a.get(k) == v for k, v in novo.items()):
            c.execute(subst, (tipo, data, chave))
            return "igual"
        if por in STAFF and u["perfil"] not in STAFF:
            c.execute(subst, (tipo, data, chave))
            c.execute("INSERT INTO correcoes(tipo,data,chave,rotulo,id_setor,valor_atual,valor_proposto,por_usuario,criado_em) VALUES(?,?,?,?,?,?,?,?,?)",
                      (tipo, data, chave, rotulo, sid, json.dumps(a), json.dumps(novo), u["id"], agora()))
            return "pendente"
    gravar(c, tipo, data, chave, novo, u["id"], u["perfil"])
    return "ok"


def pendentes(c, tipo, data):
    return [r[0] for r in c.execute("SELECT chave FROM correcoes WHERE tipo=? AND data=? AND status='pendente'", (tipo, data))]


def propostas_pendentes_mapa(c, sid, data):
    """Retorna as alterações da Copa ainda não aprovadas, sem aplicá-las ao mapa oficial."""
    resultado = []
    for r in c.execute(
            "SELECT id,chave,rotulo,valor_proposto,criado_em FROM correcoes "
            "WHERE tipo='mapa' AND data=? AND id_setor=? AND status='pendente' ORDER BY id",
            (data, sid)):
        try:
            valor = json.loads(r["valor_proposto"] or "{}")
        except (TypeError, ValueError):
            valor = {}
        try:
            id_leito = int(r["chave"])
        except (TypeError, ValueError):
            continue
        resultado.append({
            "id": r["id"], "id_leito": id_leito, "rotulo": r["rotulo"],
            "valor_proposto": valor, "criado_em": r["criado_em"]
        })
    return resultado


# ----------------------------------------- leituras (já com a base do dia anterior)
def linhas_mapa(c, sid, d, rascunho=False):
    sql = ("SELECT l.id id_leito,l.codigo,h.id_paciente,h.id_ocupacao,COALESCE(h.ocupado,0) ocupado,COALESCE(h.acompanhante,0) acompanhante,COALESCE(h.dieta,'') dieta,"
           "COALESCE(h.nome,'') nome,h.idade_anos,h.idade_meses,COALESCE(h.sexo,'') sexo,COALESCE(h.diagnostico,'') diagnostico,COALESCE(h.pref_sim,'') pref_sim,"
           "COALESCE(h.pref_nao,'') pref_nao,COALESCE(h.cor,'') cor,COALESCE(h.consistencia,'') consistencia,COALESCE(h.via,'') via,COALESCE(h.dm,0) dm,COALESCE(h.has,0) has,COALESCE(h.laxativa,0) laxativa,COALESCE(h.constipante,0) constipante,COALESCE(h.drc,0) drc,COALESCE(h.suplementos_json,'[]') suplementos_json,COALESCE(h.visita_json,'{}') visita_json,h.data data_base,h.por_perfil,h.atualizado_em FROM leitos l "
           "LEFT JOIN mapa_dia h ON h.id_leito=l.id AND h.data=(SELECT MAX(data) FROM mapa_dia WHERE id_leito=l.id AND data<=?) "
           "WHERE l.id_setor=? ORDER BY l.codigo")
    out = []
    sql = sql.replace("h.por_perfil,h.atualizado_em FROM", "h.por_perfil,h.atualizado_em,u.nome por_nome FROM", 1)
    sql = sql.replace("WHERE l.id_setor=?", "LEFT JOIN usuarios u ON u.id=h.por_usuario WHERE l.id_setor=?", 1)
    for r in c.execute(sql, (d, sid)):
        item = dict(r)
        try:
            item["suplementos"] = json.loads(item.get("suplementos_json", "[]") or "[]")
        except (TypeError, ValueError):
            item["suplementos"] = []
        try:
            item["visita"] = json.loads(item.get("visita_json") or "{}")
        except (TypeError, ValueError):
            item["visita"] = {}
        for sup in item["suplementos"]:
            if sup.get("preparacoes"):
                preparacoes = sup["preparacoes"]
                sup["volume_atual_ml"] = float(preparacoes[0].get("dose") or 0)
                sup["qtd_dia"] = round(sum(float(p.get("dose") or 0) for p in preparacoes), 2)

                def total_agua(campo):
                    valores = [p.get(campo) for p in preparacoes]
                    if any(valor in (None, "") for valor in valores):
                        return None
                    try:
                        numeros = [float(valor) for valor in valores]
                    except (TypeError, ValueError, OverflowError):
                        return None
                    if any(not 0 <= valor <= 5000 for valor in numeros):
                        return None
                    return round(sum(numeros), 2)

                agua_misturada = total_agua("agua_adicionada_ml")
                agua_separada = total_agua("agua_separada_ml")
                # Não substitui o total diário persistido quando a distribuição
                # por refeição está incompleta; None não significa zero.
                if agua_misturada is not None:
                    sup["agua_ml"] = agua_misturada
                if agua_separada is not None:
                    sup["agua_separada_ml"] = agua_separada
            else:
                sup["volume_atual_ml"] = _volume_suplemento_atual(sup, d)
                sup["qtd_dia"] = round(sup["volume_atual_ml"] * len(sup.get("refeicoes") or []), 2)
        item.update(herdado=item["data_base"] not in (None, d), rascunho=False)
        out.append(item)
    if rascunho:  # visão da nutrição: o que está salvo + o que ainda não foi publicado para a copa
        rs = {r["id_leito"]: json.loads(r["campos"]) for r in c.execute("SELECT id_leito,campos FROM mapa_rascunho WHERE data=?", (d,))}
        for l in out:
            if l["id_leito"] in rs:
                l.update(rs[l["id_leito"]])
                try:
                    l["suplementos"] = json.loads(l.get("suplementos_json") or "[]")
                except (TypeError, ValueError):
                    l["suplementos"] = []
                l["rascunho"] = True
    return out



def _texto_numero_mobile(valor, unidade=""):
    if valor in (None, ""):
        return ""
    try:
        numero = float(valor)
        if numero.is_integer():
            inteiro = str(int(numero))
            texto = (
                f"{int(numero):,}".replace(",", ".")
                if abs(numero) >= 1000 else inteiro
            )
        else:
            texto = ("%.1f" % numero).replace(".", ",")
    except (TypeError, ValueError, OverflowError):
        texto = str(valor)
    return (texto + (" " + unidade if unidade else "")).strip()


def _idade_documento_mobile(linha):
    anos, meses = linha.get("idade_anos"), linha.get("idade_meses")
    if anos is None:
        return ""
    if int(anos) < 5 and meses:
        return ("%sa%s" % (anos, meses)) if int(anos) else ("%sm" % meses)
    return str(anos)


def _caracteristicas_documento_mobile(linha, visita):
    nomes = []
    for campo, nome in (
        ("dm", "Diabética"), ("has", "Hipertensão"), ("laxativa", "Laxativa"),
        ("constipante", "Constipante"), ("drc", "Renal"),
    ):
        if linha.get(campo):
            nomes.append(nome)
    if visita.get("itu"):
        nomes.append("ITU")
    extras = visita.get("caracteristicas_copa_json")
    if isinstance(extras, str):
        try:
            extras = json.loads(extras or "[]")
        except (TypeError, ValueError):
            extras = []
    if isinstance(extras, list):
        nomes.extend(str(x).strip() for x in extras if str(x).strip())
    elif isinstance(extras, dict):
        nomes.extend(str(x).strip() for x, ativo in extras.items() if ativo and str(x).strip())
    return list(dict.fromkeys(nomes))


def _suplementacao_documento_mobile(linha):
    saida = []
    for item in linha.get("suplementos") or []:
        if not isinstance(item, dict):
            continue
        nome = str(item.get("nome") or item.get("modulo") or "Suplemento").strip()
        preparacoes = item.get("preparacoes") or []
        if isinstance(preparacoes, dict):
            preparacoes = list(preparacoes.values())
        if preparacoes:
            for prep in preparacoes:
                if not isinstance(prep, dict):
                    continue
                dose = _texto_numero_mobile(prep.get("dose"), item.get("unidade") or "mL")
                refeicao = str(prep.get("refeicao") or "").strip()
                horario = str(prep.get("horario") or "").strip()
                detalhe = " · ".join(x for x in (refeicao, dose, horario) if x)
                saida.append((nome, detalhe))
        else:
            dose = _texto_numero_mobile(item.get("volume_atual_ml") or item.get("ml_oferta"), item.get("unidade") or "mL")
            refs = item.get("refeicoes") or []
            if isinstance(refs, dict):
                refs = list(refs.keys())
            saida.append((nome, " · ".join(x for x in (dose, ", ".join(str(v) for v in refs)) if x)))
    return saida


def _montar_documento_mapa_mobile(c, u, tipo, data_solicitada=None):
    """Consulta os snapshots do servidor e aplica a separação clínica/operacional por perfil."""
    tipo = str(tipo or "copeiras").strip().lower()
    perfil = u.get("perfil")
    if tipo == "copeiras":
        if perfil not in ("admin", "copa"):
            raise Erro("Este perfil não tem permissão para visualizar o mapa operacional da Copa.", 403)
    elif tipo == "visitas":
        if perfil not in ("admin", "nutricionista"):
            raise Erro("O mapa de visitas contém dados clínicos e é exclusivo da Administração e Nutrição.", 403)
    else:
        raise Erro("Selecione o mapa das copeiras ou o mapa de visitas.")

    data = dia_alvo(u, data_solicitada or hoje())
    setores = [dict(x) for x in c.execute("SELECT * FROM setores ORDER BY id")]
    if perfil == "nutricionista" and u.get("id_setor") is not None:
        setores = [x for x in setores if int(x["id"]) == int(u["id_setor"])]
    saida = []
    ativos_catalogo = {
        int(r["id_suplemento"])
        for r in c.execute("SELECT id_suplemento FROM suplementos_catalogo WHERE ativo=1")
    }
    for setor in setores:
        linhas = linhas_mapa(c, int(setor["id"]), data, rascunho=(perfil in STAFF))
        registros = []
        for linha in linhas:
            # Mapas PDF/XLSX não devem ressuscitar suplementos de catálogos antigos.
            linha["suplementos"] = [
                sup for sup in (linha.get("suplementos") or [])
                if isinstance(sup, dict) and int(sup.get("id_suplemento") or 0) in ativos_catalogo
            ]
            visita = linha.get("visita") if isinstance(linha.get("visita"), dict) else {}
            if tipo == "copeiras":
                registro = {
                    "nome_paciente": linha.get("nome") or "",
                    "idade_anos": linha.get("idade_anos"),
                    "idade_meses": linha.get("idade_meses"),
                    "tipo_dieta": linha.get("dieta") or "",
                    "consistencia": linha.get("consistencia") or "",
                    "via": linha.get("via") or "",
                    "acompanhante": linha.get("acompanhante"),
                    "obs_sim": linha.get("pref_sim") or "",
                    "obs_nao": linha.get("pref_nao") or "",
                    "alergias_intolerancias": visita.get("alergias_intolerancias") or "",
                    "suplementos": linha.get("suplementos") or [],
                }
                operacional = mapa_export._dados_linha_copeiras(
                    {"leito": {"codigo": linha.get("codigo")}, "registro": registro},
                    data, db_path=None,
                )
                operacional["alergias"] = str(visita.get("alergias_intolerancias") or operacional.get("alergias") or "").strip()
                if operacional.get("vago"):
                    registros.append({
                        "leito": str(linha.get("codigo") or ""),
                        "paciente": "LEITO VAGO",
                        "idade": "", "dieta": "", "caracteristicas": "",
                        "alergias": "", "aversoes": "", "preferencias": "",
                        "suplemento": "", "horario": "", "acompanhante": "",
                    })
                    continue
                caracteristicas = list(operacional.get("caracteristicas") or [])
                caracteristicas.extend(_caracteristicas_documento_mobile(linha, visita))
                suplementos = operacional.get("suplementos") or []
                registros.append({
                    "leito": str(linha.get("codigo") or ""),
                    "paciente": operacional.get("paciente") or "",
                    "idade": operacional.get("idade") or "",
                    "dieta": operacional.get("dieta") or "",
                    "caracteristicas": ", ".join(dict.fromkeys(caracteristicas)),
                    "alergias": operacional.get("alergias") or "",
                    "aversoes": operacional.get("aversoes") or "",
                    "preferencias": operacional.get("preferencias") or "",
                    "suplemento": "\n".join(str(x[0]) for x in suplementos if x and x[0]),
                    "horario": "\n".join(str(x[1]) for x in suplementos if x and len(x) > 1 and x[1]),
                    "acompanhante": operacional.get("acompanhante") or "",
                })
                continue

            if not linha.get("ocupado") or not str(linha.get("nome") or "").strip():
                registros.append({
                    "leito": str(linha.get("codigo") or ""), "paciente": "LEITO VAGO",
                    "idade": "", "sexo_cor": "", "dieta": "", "antropometria": "",
                    "metas": "", "caracteristicas": "", "diagnostico": "",
                    "alergias": "", "preferencias": "", "suplemento": "",
                })
                continue
            sexo = {"H": "Masculino", "M": "Feminino"}.get(linha.get("sexo"), "")
            cor = {"B": "Branca", "N": "Negra"}.get(linha.get("cor"), "")
            antropometria = "; ".join(x for x in (
                "AJ " + _texto_numero_mobile(visita.get("aj_cm"), "cm") if visita.get("aj_cm") is not None else "",
                "PP " + _texto_numero_mobile(visita.get("pp_cm"), "cm") if visita.get("pp_cm") is not None else "",
                "PB " + _texto_numero_mobile(visita.get("pb_cm"), "cm") if visita.get("pb_cm") is not None else "",
                "Altura " + _texto_numero_mobile(visita.get("altura_cm"), "cm") if visita.get("altura_cm") is not None else "",
                "Peso " + _texto_numero_mobile(visita.get("peso_kg"), "kg") if visita.get("peso_kg") is not None else "",
                "Edema: " + str(visita.get("edema")) if visita.get("edema") else "",
                "Ascite: " + str(visita.get("ascite")) if visita.get("ascite") else "",
            ) if x)
            metas = "; ".join(x for x in (
                _texto_numero_mobile(visita.get("meta_kcal"), "kcal/dia"),
                _texto_numero_mobile(visita.get("meta_proteina_g"), "g proteína/dia"),
                _texto_numero_mobile(visita.get("meta_fibras_g"), "g fibras/dia"),
                _texto_numero_mobile(visita.get("meta_hidrica_ml"), "mL água/dia"),
            ) if x)
            diagnostico = str(linha.get("diagnostico") or "").strip()
            if visita.get("drc_estagio"):
                diagnostico = " · ".join(x for x in (diagnostico, "DRC " + str(visita["drc_estagio"])) if x)
            if visita.get("nrs2002_json"):
                nrs = visita.get("nrs2002_json")
                if isinstance(nrs, str):
                    try:
                        nrs = json.loads(nrs or "{}")
                    except (TypeError, ValueError):
                        nrs = {}
                if isinstance(nrs, dict) and nrs.get("rotulo"):
                    diagnostico = " · ".join(x for x in (diagnostico, "NRS-2002: " + str(nrs["rotulo"])) if x)
            suplementos = _suplementacao_documento_mobile(linha)
            registros.append({
                "leito": str(linha.get("codigo") or ""),
                "paciente": str(linha.get("nome") or ""),
                "idade": _idade_documento_mobile(linha),
                "sexo_cor": " · ".join(x for x in (sexo, cor) if x),
                "dieta": " · ".join(x for x in (
                    str(linha.get("via") or ""), str(linha.get("dieta") or ""),
                    str(linha.get("consistencia") or ""),
                ) if x),
                "antropometria": antropometria,
                "metas": metas,
                "caracteristicas": ", ".join(_caracteristicas_documento_mobile(linha, visita)),
                "diagnostico": diagnostico,
                "alergias": str(visita.get("alergias_intolerancias") or ""),
                "preferencias": "\n".join(x for x in (
                    "Preferências: " + str(linha.get("pref_sim") or "") if linha.get("pref_sim") else "",
                    "Aversões: " + str(linha.get("pref_nao") or "") if linha.get("pref_nao") else "",
                ) if x),
                "suplemento": "\n".join(
                    " · ".join(x for x in (nome, detalhe) if x)
                    for nome, detalhe in suplementos
                ),
            })
        saida.append({"id": setor.get("id"), "nome": setor.get("nome") or "Setor", "linhas": registros})
    return {"tipo": tipo, "data": data, "setores": saida}


def _movimentos_retiradas_mes(c, mes):
    """Combina entradas e saídas do Almoxarifado registradas no mobile e desktop."""
    mes = str(mes or "").strip()
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", mes):
        raise Erro("Informe o mês no formato AAAA-MM.")
    ano, numero = (int(x) for x in mes.split("-"))
    if ano < 2000 or not 1 <= numero <= 12:
        raise Erro("Competência inválida.")
    inicio = "%04d-%02d-01" % (ano, numero)
    proximo = date(ano + 1, 1, 1) if numero == 12 else date(ano, numero + 1, 1)
    fim = (proximo - timedelta(days=1)).isoformat()
    mobile = [dict(r) for r in c.execute(
        """SELECT m.data,m.hora,i.nome AS item,i.unidade,
                  CASE WHEN m.destino='almox' THEN 'Entrada' ELSE 'Saída' END AS tipo,
                  CASE WHEN m.destino='almox' THEN 'Recebimento de ' || COALESCE(m.origem,'origem externa')
                       WHEN m.destino='consumo' THEN 'Consumo/uso interno'
                       ELSE 'Transferência para ' || COALESCE(m.destino,'outro estoque') END AS motivo,
                  m.qtd AS quantidade,m.preco_unitario_snapshot AS valor_unitario,
                  m.custo_snapshot AS valor_total,u.nome AS responsavel,m.observacao
           FROM movimentos m
           LEFT JOIN itens i ON i.id=m.id_item
           LEFT JOIN usuarios u ON u.id=m.por_usuario
           WHERE m.data BETWEEN ? AND ? AND (m.origem='almox' OR m.destino='almox')
           ORDER BY m.data,m.hora,m.id""", (inicio, fim)
    )]
    desktop = [dict(r) for r in c.execute(
        """SELECT m.data,m.hora,i.nome AS item,i.unidade,
                  CASE WHEN m.operacao='entrada' THEN 'Entrada' ELSE 'Saída' END AS tipo,
                  m.motivo,m.quantidade,m.valor_unitario,m.valor_total,
                  m.responsavel,m.observacao,m.refeicao
           FROM almox_movimentos_desktop m
           LEFT JOIN itens i ON i.id=m.id_item
           WHERE m.data BETWEEN ? AND ?
           ORDER BY m.data,m.hora,m.id""", (inicio, fim)
    )]
    movimentos = mobile + desktop
    movimentos.sort(key=lambda x: (str(x.get("data") or ""), str(x.get("hora") or ""), str(x.get("item") or "")))
    return {"mes": mes, "inicio": inicio, "fim": fim, "movimentos": movimentos}


def resumo_estoque_suplementos(c, data_referencia=None):
    """Saldo do Almoxarifado convertido para mL e consumo diário dos leitos ativos."""
    data_referencia = dia_valido(data_referencia or hoje())
    catalogo = [dict(r) for r in c.execute(
        "SELECT id_suplemento,nome,modulo,emb_qtd,emb_un FROM suplementos_catalogo WHERE ativo=1 ORDER BY nome"
    )]
    itens = [dict(r) for r in c.execute(
        """SELECT i.id,i.nome,i.unidade,i.embalagem_qtd,i.embalagem_un,
                  COALESCE((SELECT e.qtd FROM estoque_dia e WHERE e.id_item=i.id AND e.estoque='almox'
                            AND e.data=(SELECT MAX(e2.data) FROM estoque_dia e2
                                        WHERE e2.id_item=i.id AND e2.estoque='almox')),0) saldo
             FROM itens i ORDER BY i.nome"""
    )]
    por_nome = {str(i.get("nome") or "").strip().casefold(): i for i in itens}
    consumo = {}
    pacientes = {}
    for setor in c.execute("SELECT id,nome FROM setores"):
        for leito in linhas_mapa(c, setor["id"], data_referencia):
            if not leito.get("ocupado") or not str(leito.get("nome") or "").strip():
                continue
            for sup in leito.get("suplementos") or []:
                sid = int(sup.get("id_suplemento") or 0)
                if not sid:
                    continue
                refeicoes = sup.get("refeicoes") or []
                preparacoes = sup.get("preparacoes") or []
                if preparacoes:
                    diario = sum(max(0.0, float(p.get("dose") or 0)) for p in preparacoes)
                else:
                    volume = _volume_suplemento_atual(sup, data_referencia)
                    diario = max(0.0, volume) * len(refeicoes)
                consumo[sid] = consumo.get(sid, 0.0) + diario
                pacientes.setdefault(sid, set()).add((int(leito["id_leito"]), str(leito["nome"])))
    resultado = []
    for sup in catalogo:
        item = por_nome.get(str(sup.get("nome") or "").strip().casefold())
        saldo_ml = None
        nome_item = None
        if item:
            nome_item = item["nome"]
            saldo = float(item.get("saldo") or 0)
            embalagem = item.get("embalagem_qtd")
            unidade_emb = str(item.get("embalagem_un") or "").strip().lower()
            unidade_item = str(item.get("unidade") or "").strip().lower()
            if embalagem not in (None, "") and unidade_emb in ("ml", "l"):
                fator = 1000.0 if unidade_emb == "l" else 1.0
                saldo_ml = saldo * float(embalagem) * fator
            elif unidade_item in ("ml", "mililitro", "mililitros"):
                saldo_ml = saldo
            elif unidade_item in ("l", "lt", "litro", "litros"):
                saldo_ml = saldo * 1000.0
        total = consumo.get(int(sup["id_suplemento"]), 0.0)
        dias = (saldo_ml / total) if saldo_ml is not None and total > 0 else None
        resultado.append({
            "id_suplemento": int(sup["id_suplemento"]), "nome": sup["nome"],
            "item_estoque_nome": nome_item, "estoque_vinculado": bool(item and saldo_ml is not None),
            "estoque_total_ml": round(saldo_ml, 2) if saldo_ml is not None else None,
            "estoque_total_l": round(saldo_ml / 1000.0, 3) if saldo_ml is not None else None,
            "consumo_ml_dia": round(total, 2),
            "pacientes_utilizando": len(pacientes.get(int(sup["id_suplemento"]), set())),
            "duracao_dias": round(dias, 1) if dias is not None else None,
        })
    return {"data": data_referencia, "suplementos": resultado}


def curvas_oms_mobile(sexo, indicador):
    """Devolve as curvas LMS OMS oficiais em meses, sem extrapolar a tabela publicada."""
    if sexo not in ("H", "M") or indicador not in ("imc_idade", "peso_idade", "estatura_idade"):
        raise Erro("Selecione sexo e indicador OMS válidos.")
    caminho = AQUI / "static" / "oms_lms_pediatricos.csv"
    if not caminho.is_file():
        raise Erro("Tabela LMS OMS não encontrada no pacote mobile.", 404)
    niveis = (-3, -2, -1, 0, 1, 2, 3)
    curvas = {str(z): [] for z in niveis}
    try:
        with caminho.open("r", encoding="utf-8-sig", newline="") as arquivo:
            leitor = csv.DictReader(arquivo)
            for linha in leitor:
                if str(linha.get("indicador") or "").strip().lower() != indicador:
                    continue
                if str(linha.get("sexo") or "").strip().upper() != sexo:
                    continue
                referencia = str(linha.get("referencia") or "").strip().lower()
                idade_dias = linha.get("idade_dias")
                idade_meses = linha.get("idade_meses")
                if idade_dias not in (None, ""):
                    idade = float(idade_dias) / 30.4375
                    if idade > 60.0:
                        continue
                elif idade_meses not in (None, ""):
                    idade = float(idade_meses)
                    if referencia == "oms_2007" and idade < 60.0:
                        continue
                else:
                    continue
                lms = [float(linha[chave]) for chave in ("L", "M", "S")]
                l_val, mediana, variacao = lms
                if mediana <= 0 or variacao <= 0:
                    continue
                for z in niveis:
                    base = 1.0 + l_val * variacao * z
                    if l_val and base <= 0:
                        continue
                    valor = mediana * (base ** (1.0 / l_val)) if l_val else mediana * math.exp(variacao * z)
                    curvas[str(z)].append([round(idade, 3), round(valor, 3)])
    except (OSError, ValueError, KeyError, OverflowError) as exc:
        raise Erro("Não foi possível carregar as curvas OMS: %s" % exc, 500)
    pontos = {k: v for k, v in curvas.items() if len(v) >= 2}
    if not pontos:
        raise Erro("Não há curvas OMS para o indicador e sexo selecionados.", 404)
    return {"sexo": sexo, "indicador": indicador, "curvas": pontos,
            "limites": {"idade_min_meses": min(p[0] for v in pontos.values() for p in v),
                        "idade_max_meses": max(p[0] for v in pontos.values() for p in v)}}


def cfg_refeicoes(c):
    return {r["refeicao"]: dict(r) for r in c.execute("SELECT * FROM refeicoes_cfg")}


def janela(c, sid, ref, cfg):
    """Horário de contagem da refeição no setor (None se a refeição não está habilitada)."""
    g = cfg.get(ref)
    if not g or not g["ativa"]:
        return None
    j = c.execute("SELECT abre,fecha FROM janelas WHERE id_setor=? AND refeicao=?", (sid, ref)).fetchone()
    return (j["abre"], j["fecha"]) if j else (g["abre"], g["fecha"])


def linhas_refeicoes(c, sid, d):
    cfg, h, out = cfg_refeicoes(c), agora_dt().strftime("%H:%M"), []
    for ref in REFEICOES:
        jn = janela(c, sid, ref, cfg)
        if not jn:
            continue
        r = c.execute("SELECT qtd,data data_base,por_perfil,atualizado_em FROM refeicoes_dia WHERE id_setor=? AND refeicao=? AND data=?",
                      (sid, ref, d)).fetchone()  # a contagem recomeça do zero a cada dia
        x = dict(r) if r else {"qtd": 0, "data_base": None, "por_perfil": None, "atualizado_em": None}
        out.append({**x, "refeicao": ref, "herdado": False, "abre": jn[0], "fecha": jn[1], "aberta": jn[0] <= h <= jn[1]})
    return out


def linhas_estoque(c, est, d):
    sql = ("SELECT i.id id_item,i.nome,i.unidade,i.categoria,i.validade,COALESCE(h.qtd,0) qtd,h.data data_base,h.por_perfil,h.atualizado_em FROM itens i "
           "LEFT JOIN estoque_dia h ON h.id_item=i.id AND h.estoque=? AND "
           "h.data=(SELECT MAX(data) FROM estoque_dia WHERE id_item=i.id AND estoque=? AND data<=?) "
           "WHERE i.ativo=1 "
           "ORDER BY CASE WHEN i.validade IS NULL OR i.validade='' THEN 1 ELSE 0 END,i.validade,i.categoria COLLATE NOCASE,i.nome COLLATE NOCASE")
    return [{**dict(r), "herdado": r["data_base"] not in (None, d)} for r in c.execute(sql, (est, est, d))]


def saldo(c, est, iid, d):
    r = c.execute("SELECT qtd FROM estoque_dia WHERE estoque=? AND id_item=? AND data<=? ORDER BY data DESC LIMIT 1", (est, iid, d)).fetchone()
    return r["qtd"] if r else 0.0


# ------------------------------------------------------------ operações (POST)
def post_mapa(c, u, s, d, linhas, completo=False, origem_desktop=False):
    """Grava o mapa. No modo completo, aplica por leito somente o estado com timestamp mais novo."""
    cods = {r["id"]: r["codigo"] for r in c.execute("SELECT id,codigo FROM leitos WHERE id_setor=?", (s["id"],))}
    staff = u["perfil"] in STAFF
    vivo = {l["id_leito"]: l for l in linhas_mapa(c, s["id"], d)}
    res = {"ok": 0, "igual": 0, "pendente": 0, "rascunho": 0, "ignorados": 0}

    # Uma transferência interna no mesmo envio mantém a identidade da ocupação.
    # Só é inferida quando o leito de origem é explicitamente liberado e o mesmo
    # paciente (ID permanente + nome) aparece em exatamente um leito de destino
    # que estava vago. Isso não confunde readmissões nem pacientes homônimos.
    linhas_por_leito = {int(item["id_leito"]): item for item in linhas}
    ocupacoes_transferidas = {}
    for id_origem, anterior_origem in vivo.items():
        if not anterior_origem.get("ocupado") or not anterior_origem.get("id_ocupacao"):
            continue
        saida = linhas_por_leito.get(int(id_origem))
        id_paciente_origem = anterior_origem.get("id_paciente")
        nome_origem = str(anterior_origem.get("nome") or "").strip().casefold()
        if not saida or id_paciente_origem in (None, "") or not nome_origem:
            continue
        nome_saida = str(saida.get("nome") or "").strip().casefold()
        saida_ocupada = bool(saida.get("ocupado", bool(nome_saida)))
        mesma_origem = (
            saida_ocupada
            and str(saida.get("id_paciente") or "") == str(id_paciente_origem)
            and nome_saida == nome_origem
        )
        if mesma_origem:
            continue
        destinos = []
        for destino in linhas:
            id_destino = int(destino["id_leito"])
            if id_destino == int(id_origem) or destino.get("id_ocupacao"):
                continue
            if vivo.get(id_destino, {}).get("ocupado"):
                continue
            nome_destino = str(destino.get("nome") or "").strip().casefold()
            if (
                nome_destino
                and nome_destino == nome_origem
                and str(destino.get("id_paciente") or "") == str(id_paciente_origem)
                and bool(destino.get("ocupado", True))
            ):
                destinos.append(id_destino)
        if len(destinos) == 1:
            ocupacoes_transferidas[destinos[0]] = anterior_origem["id_ocupacao"]

    for l in linhas:
        lid = int(l["id_leito"])
        if not l.get("id_ocupacao") and lid in ocupacoes_transferidas:
            l = {**l, "id_ocupacao": ocupacoes_transferidas[lid]}
        if lid not in cods:
            raise Erro("Leito de outro setor.", 403)
        atual_l = vivo.get(lid) or {}
        mesma_ocupacao_antes = bool(
            atual_l.get("ocupado") and atual_l.get("id_ocupacao") and l.get("id_ocupacao")
            and str(atual_l.get("id_ocupacao")) == str(l.get("id_ocupacao"))
        )
        # Compatibilidade limitada: clientes antigos ainda enviam paciente:<id>.
        # Clientes atuais enviam offline:<episódio> e não usam esta exceção.
        legado_mesma_pessoa_antes = bool(
            atual_l.get("ocupado") and str(l.get("id_ocupacao") or "").startswith("paciente:")
            and atual_l.get("id_paciente") is not None and l.get("id_paciente") is not None
            and str(atual_l.get("id_paciente")) == str(l.get("id_paciente"))
            and str(atual_l.get("nome") or "").strip().casefold() == str(l.get("nome") or "").strip().casefold()
        )
        mesma_pessoa_antes = mesma_ocupacao_antes or legado_mesma_pessoa_antes
        try:
            suplementos_atuais = (
                json.loads(atual_l.get("suplementos_json") or "[]")
                if mesma_pessoa_antes else []
            )
        except (TypeError, ValueError):
            suplementos_atuais = []
        n = norm(
            l, permitir_selecao=(u["perfil"] == "copa"), data_referencia=d,
            suplementos_atuais=suplementos_atuais,
        )
        suplementos_solicitados = n.pop("suplementos", [])
        # Regras intestinais são aplicadas também no servidor, para que não
        # dependam apenas dos eventos da interface ou da conexão móvel.
        if staff:
            visita = n.get("visita") or {}
            frequencia = visita.get("fi_freq")
            dias_ausente = visita.get("fi_dias_ausente")
            if visita.get("fi_diarreica") or (
                    visita.get("fi_estado") == "P" and frequencia is not None and frequencia > 3):
                n["constipante"] = 1
            if visita.get("fi_estado") == "A" and dias_ausente is not None and dias_ausente >= 4:
                n["laxativa"] = 1
        n["_origem_desktop"] = bool(origem_desktop)
        if not staff:
            visita_recebida = l.get("visita") if isinstance(l.get("visita"), dict) else {}
            campos_permitidos_copa = {"alergias_intolerancias", "itu", "caracteristicas_copa_json"}
            if u["perfil"] == "copa":
                proibidos = set(visita_recebida) - campos_permitidos_copa
                if proibidos:
                    raise Erro("A Copa pode atualizar apenas alergias/intolerâncias e ITU; os demais dados clínicos são exclusivos da Nutrição.", 403)
            elif visita_recebida:
                raise Erro("Antropometria, metas, NRS-2002 e escalas clínicas são exclusivas da Nutrição e Administração.", 403)
            # Preserva dados clínicos e mescla apenas os campos operacionais autorizados.
            visita_anterior = atual_l.get("visita") or {}
            n["visita_json"] = atual_l.get("visita_json") or "{}"
            n["visita"] = visita_anterior
            if u["perfil"] == "copa":
                # A Copa consulta idade, sexo/cor e diagnóstico já registrados,
                # mas não pode alterá-los por chamadas diretas à API.
                for campo in ("sexo", "cor", "diagnostico"):
                    n[campo] = atual_l.get(campo)
                for campo in ("idade_anos", "idade_meses"):
                    if campo not in l:
                        n[campo] = atual_l.get(campo)
                if completo or "dieta" not in l:
                    n["dieta"] = atual_l.get("dieta")
            if u["perfil"] == "copa" and visita_recebida:
                visita_normalizada = _normalizar_visita(visita_recebida)
                visita_nova = dict(visita_anterior)
                if "alergias_intolerancias" in visita_recebida:
                    visita_nova["alergias_intolerancias"] = visita_normalizada.get("alergias_intolerancias") or None
                if "itu" in visita_recebida:
                    visita_nova["itu"] = bool(visita_normalizada.get("itu"))
                if "caracteristicas_copa_json" in visita_recebida:
                    visita_nova["caracteristicas_copa_json"] = visita_normalizada.get("caracteristicas_copa_json") or "{}"
                n["visita"] = visita_nova
                n["visita_json"] = json.dumps(visita_nova, ensure_ascii=False)
            # A Copa pode acrescentar suplementos ativos sem sobrescrever os existentes.
            mesma_ocupacao = bool(
                atual_l.get("ocupado") and n.get("ocupado")
                and atual_l.get("id_ocupacao") and n.get("id_ocupacao")
                and str(n.get("id_ocupacao")) == str(atual_l.get("id_ocupacao"))
            )
            legado_mesma_pessoa = bool(
                atual_l.get("ocupado") and n.get("ocupado")
                and str(n.get("id_ocupacao") or "").startswith("paciente:")
                and atual_l.get("id_paciente") is not None and n.get("id_paciente") is not None
                and str(n.get("id_paciente")) == str(atual_l.get("id_paciente"))
                and str(n.get("nome") or "").strip().casefold() == str(atual_l.get("nome") or "").strip().casefold()
            )
            mesma_pessoa = mesma_ocupacao or legado_mesma_pessoa
            if u["perfil"] == "copa":
                try:
                    suplementos_atuais = json.loads(atual_l.get("suplementos_json") or "[]") if mesma_pessoa else []
                except (TypeError, ValueError):
                    suplementos_atuais = []
                mesclados = list(suplementos_atuais)
                for selecionado in suplementos_solicitados:
                    sid = int(selecionado.get("id_suplemento") or 0)
                    if not sid:
                        continue
                    indice_existente = next(
                        (i for i, item in enumerate(mesclados)
                         if isinstance(item, dict) and int(item.get("id_suplemento") or 0) == sid),
                        None,
                    )
                    if indice_existente is not None:
                        existente = mesclados[indice_existente]
                        try:
                            volume_existente = float(existente.get("ml_oferta") or 0)
                        except (TypeError, ValueError):
                            volume_existente = 0
                        configurado_existente = (
                            volume_existente > 0
                            and bool(existente.get("refeicoes") or existente.get("preparacoes"))
                            and not bool(existente.get("pendente_configuracao"))
                        )
                        # A Copa pode completar registros pendentes de versões antigas,
                        # mas não altera uma prescrição que já tenha sido configurada.
                        if configurado_existente:
                            continue
                    produto = c.execute(
                        "SELECT * FROM suplementos_catalogo WHERE id_suplemento=? AND ativo=1",
                        (sid,)).fetchone()
                    if not produto:
                        raise Erro("O suplemento selecionado não está mais ativo no catálogo do computador.")
                    registro_sup = dict(selecionado)
                    registro_sup.update({
                        "id_suplemento": sid, "nome": produto["nome"],
                        "modulo": produto["modulo"] or "",
                        "unidade": str(produto["emb_un"] or "ml"),
                        "kcal_100": produto["kcal_100"], "ptn_100": produto["ptn_100"],
                        "lip_100": produto["lip_100"], "carb_100": produto["carb_100"],
                        "sod_100": produto["sod_100"], "gramas_por_medida": produto["gramas_por_medida"],
                        "rotulo_medida": produto["rotulo_medida"], "dose_ref": produto["dose_ref"],
                        "unidade_dose_ref": produto["unidade_dose_ref"],
                        "volume_final_ref_ml": produto["volume_final_ref_ml"],
                    })
                    registro_sup.setdefault("diluido_em_agua", False)
                    try:
                        volume_configurado = float(registro_sup.get("ml_oferta") or 0)
                    except (TypeError, ValueError):
                        volume_configurado = 0
                    registro_sup["pendente_configuracao"] = not (
                        volume_configurado > 0
                        and bool(registro_sup.get("refeicoes") or registro_sup.get("preparacoes"))
                    )
                    if indice_existente is None:
                        mesclados.append(registro_sup)
                    else:
                        mesclados[indice_existente] = registro_sup
                n["suplementos_json"] = json.dumps(mesclados, ensure_ascii=False)
            elif mesma_pessoa:
                n["suplementos_json"] = atual_l.get("suplementos_json") or "[]"
            else:
                n["suplementos_json"] = "[]"
        if completo:
            n["_atualizado_em"] = l.get("atualizado_em")
            if not n["_atualizado_em"] and not n.get("ocupado"):
                res["ignorados"] += 1
                continue
            if n["_atualizado_em"] and not timestamp_novo(n["_atualizado_em"], atual_l.get("atualizado_em")):
                res["igual"] += 1
                continue
            gravar(c, "mapa", d, str(lid), n, u["id"], u["perfil"], origem=("desktop" if origem_desktop else "mobile"))
            res["ok"] += 1
            continue
        if not staff:
            res[salvar(c, u, "mapa", d, str(lid), "Leito %s (%s)" % (cods[lid], s["nome"]), n, s["id"])] += 1
        elif all(vivo[lid].get(k) == v for k, v in n.items() if k != "suplementos_json") and vivo[lid].get("suplementos", []) == json.loads(n["suplementos_json"]):
            c.execute("DELETE FROM mapa_rascunho WHERE data=? AND id_leito=?", (d, lid))
            res["igual"] += 1
        else:
            c.execute("INSERT INTO mapa_rascunho(data,id_leito,campos,por_usuario,atualizado_em) VALUES(?,?,?,?,?) ON CONFLICT(data,id_leito) "
                      "DO UPDATE SET campos=excluded.campos,por_usuario=excluded.por_usuario,atualizado_em=excluded.atualizado_em",
                      (d, lid, json.dumps(n), u["id"], agora()))
            res["rascunho"] += 1
    return res


def sincronizar_mapa_desktop(c, u, nome_setor, d, linhas, texto=None):
    """Aplica snapshot do desktop com semântica de origem e aviso preservadas."""
    if u.get("perfil") != "admin":
        raise Erro("Somente o administrador pode sincronizar o mapa do desktop.", 403)
    nome_setor = str(nome_setor or "").strip()
    if not nome_setor or len(nome_setor) > 120:
        raise Erro("Informe um nome de setor válido (até 120 caracteres).")
    if not isinstance(linhas, list) or not linhas or len(linhas) > 1000:
        raise Erro("O snapshot precisa conter de 1 a 1000 leitos.")
    
    codigos, codigos_vistos, linhas_preparadas = [], set(), []
    for linha in linhas:
        if not isinstance(linha, dict):
            raise Erro("Cada linha do snapshot precisa ser um objeto.")
        codigo = str(linha.get("codigo") or "").strip()
        if not codigo or len(codigo) > 32:
            raise Erro("Código de leito ausente ou inválido.")
        if codigo in codigos_vistos:
            raise Erro("O snapshot contém o leito %s mais de uma vez." % codigo)
        codigos_vistos.add(codigo)
        codigos.append(codigo)
        linhas_preparadas.append((codigo, {
            chave: valor for chave, valor in linha.items()
            if chave not in ("codigo", "id_leito")
        }))

    existente = c.execute("SELECT id,nome FROM setores WHERE nome=?", (nome_setor,)).fetchone()
    configuracao = (
        {"id_setor": existente["id"], "codigos": codigos}
        if existente else {"nome": nome_setor, "codigos": codigos}
    )
    criado = criar_setor(c, configuracao)
    setor = c.execute("SELECT * FROM setores WHERE id=?", (criado["id"],)).fetchone()
    if not setor:
        raise Erro("Não foi possível preparar o setor para sincronização.")
    setor = dict(setor)
    ids = {
        linha["codigo"]: int(linha["id"])
        for linha in c.execute("SELECT id,codigo FROM leitos WHERE id_setor=?", (setor["id"],))
    }
    payload = []
    for codigo, dados in linhas_preparadas:
        if codigo not in ids:
            raise Erro("Não foi possível preparar o leito %s no servidor." % codigo)
        payload.append({"id_leito": ids[codigo], **dados})

    # Calcula o conteúdo do aviso usando a mesma regra temporal aplicada por
    # post_mapa(). O snapshot pode conter todos os leitos, mas a Copa só deve ser
    # notificada sobre os que realmente serão gravados nesta execução.
    atuais = {
        int(item["id_leito"]): item
        for item in linhas_mapa(c, setor["id"], d)
    }
    mudancas = []
    for codigo, linha in linhas_preparadas:
        id_leito = ids[codigo]
        atual = atuais.get(id_leito, {})
        ocupado_recebido = linha.get("ocupado")
        if ocupado_recebido is None:
            ocupado = bool(str(linha.get("nome") or "").strip())
        else:
            ocupado = (
                ocupado_recebido is True
                or ocupado_recebido == 1
                or str(ocupado_recebido).strip().casefold() in ("1", "true", "sim")
            )
        timestamp = linha.get("atualizado_em")
        sera_gravado = (
            timestamp_novo(timestamp, atual.get("atualizado_em"))
            if timestamp else ocupado
        )
        if sera_gravado:
            mudancas.append({
                "leito": codigo,
                "tipo": "alterado" if ocupado else "liberado",
            })

    sincronizacao = post_mapa(
        c, u, setor, d, payload, completo=True, origem_desktop=True
    )
    aviso_criado = False
    if sincronizacao.get("ok", 0) and mudancas:
        c.execute(
            "INSERT INTO avisos(criado_em,por_usuario,tipo,id_setor,titulo,texto,leitos) "
            "VALUES(?,?,?,?,?,?,?)",
            (
                agora(), u["id"], "mapa", setor["id"],
                "Mapa de %s/%s sincronizado" % (d[8:10], d[5:7]),
                str(texto or "").strip()[:300],
                json.dumps(mudancas, ensure_ascii=False),
            ),
        )
        aviso_criado = True
    return {
        "setor": setor["id"],
        "setor_nome": setor["nome"],
        "data": d,
        "leitos_recebidos": len(payload),
        "sincronizacao": sincronizacao,
        "aviso_criado": aviso_criado,
    }


def publicar(c, u, s, d, texto):
    """'Atualizar as informações para a copa': aplica o rascunho do setor e registra UM aviso listando os leitos alterados."""
    cods = {r["id"]: r["codigo"] for r in c.execute("SELECT id,codigo FROM leitos WHERE id_setor=?", (s["id"],))}
    vivo = {l["id_leito"]: l for l in linhas_mapa(c, s["id"], d)}
    mud = []
    for r in c.execute("SELECT id_leito,campos FROM mapa_rascunho WHERE data=? AND id_leito IN (SELECT id FROM leitos WHERE id_setor=?)",
                       (d, s["id"])).fetchall():
        lid, n, b = r["id_leito"], json.loads(r["campos"]), vivo[r["id_leito"]]
        tipo = "liberado" if b["ocupado"] and not n["ocupado"] else ("novo" if n["ocupado"] and not b["ocupado"] else "alterado")
        mud.append({"leito": cods[lid], "tipo": tipo, "campos": [k for k in CAMPOS if b[k] != n[k]]})
        gravar(c, "mapa", d, str(lid), n, u["id"], u["perfil"], origem="publicacao")
    if not mud:
        raise Erro("Não há alterações do mapa para publicar neste setor e dia.")
    c.execute("DELETE FROM mapa_rascunho WHERE data=? AND id_leito IN (SELECT id FROM leitos WHERE id_setor=?)", (d, s["id"]))
    c.execute("INSERT INTO avisos(criado_em,por_usuario,tipo,id_setor,titulo,texto,leitos) VALUES(?,?,?,?,?,?,?)",
              (agora(), u["id"], "mapa", s["id"], "Mapa de %s/%s atualizado pela nutrição" % (d[8:10], d[5:7]), str(texto or "").strip()[:300],
               json.dumps(mud)))
    return {"ok": True, "leitos": len(mud)}


def post_refeicoes(c, u, s, d, itens):
    """Copa só conta refeição habilitada e dentro do horário (relógio do servidor). Nutrição/admin: a qualquer hora."""
    cfg, res, h = cfg_refeicoes(c), {"ok": 0, "igual": 0, "pendente": 0}, agora_dt().strftime("%H:%M")
    for i in itens:
        ref = i["refeicao"]
        jn = janela(c, s["id"], ref, cfg)
        if jn is None:
            raise Erro("A refeição '%s' não está habilitada para contagem." % ref, 403)
        if u["perfil"] not in STAFF and not jn[0] <= h <= jn[1]:
            raise Erro("A contagem de '%s' só fica aberta das %s às %s." % (ref, jn[0], jn[1]), 403)
        res[salvar(c, u, "refeicao", d, "%d|%s" % (s["id"], ref), "%s - %s" % (s["nome"], ref), {"qtd": num(i["qtd"], ref)}, s["id"])] += 1
    return res


def definir_janela(c, s, b):
    """Horário de contagem de uma refeição NESTE setor (nutricionista responsável ou admin)."""
    ref = b.get("refeicao")
    if ref not in REFEICOES:
        raise Erro("Refeição inválida.")
    ab, fe = hora(b.get("abre")), hora(b.get("fecha"))
    if ab >= fe:
        raise Erro("O horário de abertura precisa ser anterior ao de fechamento.")
    c.execute("INSERT INTO janelas(id_setor,refeicao,abre,fecha) VALUES(?,?,?,?) ON CONFLICT(id_setor,refeicao) DO UPDATE SET "
              "abre=excluded.abre,fecha=excluded.fecha", (s["id"], ref, ab, fe))
    return {"ok": True}


def definir_refeicao(c, b):
    """Habilita/desabilita uma refeição para contagem em todo o hospital e define o horário padrão (admin)."""
    ref = b.get("refeicao")
    if ref not in REFEICOES:
        raise Erro("Refeição inválida.")
    ativa = int(bool(b.get("ativa")))
    ab, fe = (hora(b["abre"]) if b.get("abre") else None), (hora(b["fecha"]) if b.get("fecha") else None)
    if ativa and (ab is None or fe is None or ab >= fe):
        raise Erro("Para habilitar, informe abertura e fechamento (abertura antes do fechamento).")
    c.execute("UPDATE refeicoes_cfg SET ativa=?,abre=?,fecha=? WHERE refeicao=?", (ativa, ab, fe, ref))
    return {"ok": True}


def post_estoque(c, u, est, d, itens):
    nomes = {r["id"]: r["nome"] for r in c.execute("SELECT id,nome FROM itens")}
    res = {"ok": 0, "igual": 0, "pendente": 0}
    for i in itens:
        iid = int(i["id_item"])
        if iid not in nomes:
            raise Erro("Item inexistente.")
        res[salvar(c, u, "estoque", d, "%s|%d" % (est, iid), "%s (%s)" % (nomes[iid], est), {"qtd": num(i["qtd"], nomes[iid])})] += 1
    return res


def mover(c, u, est, iid, qtd, d):
    """Ajuste de saldo por reposição: se admin/nutrição já tinha gravado o dia, a marca é mantida."""
    a = atual(c, "estoque", d, "%s|%d" % (est, iid))
    gravar(c, "estoque", d, "%s|%d" % (est, iid), {"qtd": qtd}, u["id"], a["por_perfil"] if a and a["por_perfil"] in STAFF else u["perfil"])


def _verificar_ordem_movimento_almox(c, device_id, id_local, id_item, data, hora):
    """Recusa retroatividade após evento posterior já recebido por qualquer origem."""
    posterior = c.execute(
        """SELECT id_movimento_desktop,device_id,data,hora
           FROM almox_movimentos_desktop
           WHERE id_item=? AND (
               data>?
               OR (data=? AND (
                   hora>?
                   OR (hora=? AND (
                       device_id<>? OR id_movimento_desktop>?
                   ))
               ))
           )
           ORDER BY data,hora,id
           LIMIT 1""",
        (
            int(id_item), data, data, hora, hora,
            device_id, int(id_local),
        ),
    ).fetchone()
    if posterior:
        raise Erro(
            "Movimento retroativo: já existe lançamento posterior no livro central "
            "(%s %s, dispositivo %s, movimento #%s). Nenhum saldo foi alterado."
            % (
                posterior["data"], posterior["hora"],
                posterior["device_id"], posterior["id_movimento_desktop"],
            ),
            409,
        )

    # O livro genérico registra reposições e transferências feitas por rotas
    # anteriores. Elas também alteram o saldo do Almoxarifado e precisam
    # participar da proteção cronológica.
    hora_normalizada = (
        "CASE WHEN instr(COALESCE(hora,''),'T')>0 "
        "THEN substr(hora,12,8) ELSE substr(hora,1,8) END"
    )
    posterior_legado = c.execute(
        """SELECT data,hora,origem,destino
           FROM movimentos
           WHERE id_item=? AND (origem='almox' OR destino='almox')
             AND (
                 data>?
                 OR (data=? AND """ + hora_normalizada + """ >= ?)
             )
           ORDER BY data,hora
           LIMIT 1""",
        (int(id_item), data, data, hora),
    ).fetchone()
    if posterior_legado:
        raise Erro(
            "Movimento retroativo: já existe movimentação posterior no Almoxarifado "
            "(%s %s, %s → %s). Nenhum saldo foi alterado."
            % (
                posterior_legado["data"], posterior_legado["hora"],
                posterior_legado["origem"], posterior_legado["destino"],
            ),
            409,
        )


def sincronizar_movimento_almox_desktop(c, u, b):
    """Replica um movimento imutável do desktop e aplica seu delta ao saldo atual.

    O cliente envia saldo_antes. A operação só é aceita quando o saldo remoto ainda
    corresponde a esse valor, evitando sobrescrever movimentações feitas em outro
    terminal enquanto o desktop estava offline. A data/hora original permanece no
    livro de auditoria; aplicado_em marca quando o saldo central recebeu o delta.
    """
    if u.get("perfil") != "admin":
        raise Erro("Somente o administrador pode sincronizar movimentos do Almoxarifado.", 403)
    if not isinstance(b, dict):
        raise Erro("O movimento precisa ser um objeto.")

    device_id = str(b.get("device_id") or "").strip().lower()
    if not re.fullmatch(r"[0-9a-f]{32}", device_id):
        raise Erro("Identificador do dispositivo desktop inválido.")
    if isinstance(b.get("id_movimento_desktop"), bool) or isinstance(b.get("id_item"), bool):
        raise Erro("IDs local/remoto do movimento são inválidos.")
    try:
        id_local = int(b.get("id_movimento_desktop"))
        id_item = int(b.get("id_item"))
    except (TypeError, ValueError, OverflowError):
        raise Erro("IDs local/remoto do movimento são inválidos.") from None
    if id_local <= 0 or id_item <= 0:
        raise Erro("IDs local/remoto do movimento precisam ser positivos.")

    operation_id = str(b.get("operation_id") or "").strip()
    if not operation_id or len(operation_id) > 128:
        raise Erro("Informe o identificador estável da operação.")
    data_movimento = dia_valido(b.get("data"))
    if data_movimento > hoje():
        raise Erro("O movimento não pode ter data futura.")
    hora_movimento = str(b.get("hora") or "").strip()
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d", hora_movimento):
        raise Erro("Horário do movimento inválido. Use HH:MM:SS.")

    operacao = str(b.get("operacao") or "").strip().lower()
    motivo = str(b.get("motivo") or "").strip().lower()
    permitidos = {
        ("entrada", "compra"),
        ("entrada", "ajuste"),
        ("saida", "consumo"),
        ("saida", "perda"),
        ("saida", "ajuste"),
        ("entrada", "estorno"),
        ("saida", "estorno"),
    }
    if (operacao, motivo) not in permitidos:
        raise Erro("Combinação de operação/motivo do movimento inválida.")

    quantidade = num(b.get("quantidade"), "quantidade")
    if quantidade <= 0:
        raise Erro("A quantidade do movimento precisa ser maior que zero.")
    valor_unitario = num(b.get("valor_unitario"), "valor unitário")
    valor_total = float(
        (Decimal(str(quantidade)) * Decimal(str(valor_unitario))).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    )
    saldo_antes = num(b.get("saldo_antes"), "saldo anterior")
    if saldo_antes < 0:
        raise Erro("O saldo anterior não pode ser negativo.")

    refeicao = str(b.get("refeicao") or "").strip() or None
    if refeicao not in (None, *REFEICOES):
        raise Erro("Refeição associada ao movimento inválida.")
    if motivo == "consumo" and not refeicao:
        raise Erro("Movimentos de consumo precisam identificar a refeição.")
    responsavel = str(b.get("responsavel") or "").strip() or None
    if responsavel and len(responsavel) > 120:
        raise Erro("O responsável pode ter até 120 caracteres.")
    # A coluna local de responsável é opcional em versões anteriores e em
    # movimentos gerados por programação. Preservar vazio como NULL evita
    # bloquear a migração de lançamentos históricos válidos.
    observacao = str(b.get("observacao") or "").strip()[:1000] or None

    id_estorno_local = b.get("id_estorno_de_desktop")
    if motivo == "estorno":
        try:
            id_estorno_local = int(id_estorno_local)
        except (TypeError, ValueError, OverflowError):
            raise Erro("Estorno precisa identificar o movimento original.") from None
        if id_estorno_local <= 0 or id_estorno_local == id_local:
            raise Erro("Identificador do movimento original inválido.")
    elif id_estorno_local not in (None, ""):
        raise Erro("Somente movimentos de estorno podem apontar um movimento original.")
    else:
        id_estorno_local = None

    campos_hash = {
        "device_id": device_id,
        "id_movimento_desktop": id_local,
        "id_item": id_item,
        "data": data_movimento,
        "hora": hora_movimento,
        "operacao": operacao,
        "motivo": motivo,
        "quantidade": quantidade,
        "valor_unitario": valor_unitario,
        "refeicao": refeicao,
        "observacao": observacao,
        "responsavel": responsavel,
        "id_estorno_de_desktop": id_estorno_local,
        "saldo_antes": saldo_antes,
        "operation_id": operation_id,
    }
    fingerprint = hashlib.sha256(json.dumps(
        campos_hash, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")).hexdigest()

    anterior = c.execute(
        """SELECT id,operation_id,fingerprint,saldo_depois,aplicado_em
           FROM almox_movimentos_desktop
           WHERE device_id=? AND id_movimento_desktop=?""",
        (device_id, id_local),
    ).fetchone()
    if anterior:
        if anterior["operation_id"] != operation_id or not hmac.compare_digest(
            anterior["fingerprint"], fingerprint
        ):
            raise Erro(
                "Este movimento local já foi recebido com conteúdo diferente.",
                409,
            )
        return {
            "ok": True,
            "duplicado": True,
            "id_movimento_mobile": int(anterior["id"]),
            "saldo": float(anterior["saldo_depois"]),
            "aplicado_em": anterior["aplicado_em"],
        }

    if c.execute(
        "SELECT 1 FROM almox_movimentos_desktop WHERE operation_id=?",
        (operation_id,),
    ).fetchone():
        raise Erro("Identificador de operação já associado a outro movimento.", 409)

    item = c.execute(
        "SELECT id,nome,unidade,preco_unitario,ativo FROM itens WHERE id=?",
        (id_item,),
    ).fetchone()
    if not item:
        raise Erro("Item remoto não encontrado.", 404)
    saldo_remoto = float(saldo(c, "almox", id_item, hoje()) or 0)
    if abs(saldo_remoto - saldo_antes) > 0.000001:
        raise Erro(
            "Conflito de saldo no item %s: o desktop esperava %s e o servidor possui %s. "
            "Nenhum movimento foi aplicado; confira o estoque antes de reenviar."
            % (item["nome"], saldo_antes, saldo_remoto),
            409,
        )

    _verificar_ordem_movimento_almox(
        c, device_id, id_local, id_item, data_movimento, hora_movimento
    )

    delta = quantidade if operacao == "entrada" else -quantidade
    saldo_depois = round(saldo_remoto + delta, 7)
    if saldo_depois < -0.000001:
        raise Erro(
            "Saldo remoto insuficiente para registrar a saída de %s." % item["nome"],
            409,
        )
    saldo_depois = max(0.0, saldo_depois)

    if motivo == "estorno":
        original = c.execute(
            """SELECT id,id_item,operacao,motivo,quantidade,valor_unitario,
                      id_estorno_de_desktop
               FROM almox_movimentos_desktop
               WHERE device_id=? AND id_movimento_desktop=?""",
            (device_id, id_estorno_local),
        ).fetchone()
        if not original:
            raise Erro(
                "O movimento original do estorno ainda não foi sincronizado.",
                409,
            )
        if original["id_estorno_de_desktop"] is not None:
            raise Erro("Um estorno não pode ser utilizado como movimento original.", 409)
        if int(original["id_item"]) != id_item:
            raise Erro("O estorno precisa referenciar o mesmo item do movimento original.", 409)
        if abs(float(original["valor_unitario"]) - valor_unitario) > 0.000001:
            raise Erro("O preço unitário do estorno não corresponde ao movimento original.", 409)
        if c.execute(
            """SELECT 1 FROM almox_movimentos_desktop
               WHERE device_id=? AND id_estorno_de_desktop=?""",
            (device_id, id_estorno_local),
        ).fetchone():
            raise Erro("O movimento original já possui estorno sincronizado.", 409)
        inversa = "saida" if original["operacao"] == "entrada" else "entrada"
        if operacao != inversa or abs(float(original["quantidade"]) - quantidade) > 0.000001:
            raise Erro("O estorno não corresponde à quantidade/operação do movimento original.", 409)
    elif id_estorno_local is not None:
        raise Erro("Referência de estorno inválida.")

    aplicado_em = hoje()
    mover(c, u, "almox", id_item, saldo_depois, aplicado_em)

    if operacao == "entrada" and motivo == "compra":
        preco_atual = item["preco_unitario"]
        if saldo_remoto > 0 and preco_atual is not None:
            preco_medio = (
                saldo_remoto * float(preco_atual)
                + quantidade * valor_unitario
            ) / (saldo_remoto + quantidade)
        else:
            preco_medio = valor_unitario
        c.execute(
            "UPDATE itens SET preco_unitario=? WHERE id=?",
            (float(preco_medio), id_item),
        )

    recebido_em = agora()
    cur = c.execute(
        """INSERT INTO almox_movimentos_desktop(
               device_id,id_movimento_desktop,id_item,data,hora,operacao,motivo,
               quantidade,valor_unitario,valor_total,refeicao,observacao,responsavel,
               id_estorno_de_desktop,operation_id,fingerprint,saldo_antes,saldo_depois,
               aplicado_em,por_usuario,recebido_em
           ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            device_id, id_local, id_item, data_movimento, hora_movimento,
            operacao, motivo, quantidade, valor_unitario, valor_total, refeicao,
            observacao, responsavel, id_estorno_local, operation_id, fingerprint,
            saldo_antes, saldo_depois, aplicado_em, u["id"], recebido_em,
        ),
    )
    return {
        "ok": True,
        "duplicado": False,
        "id_movimento_mobile": int(cur.lastrowid),
        "saldo": saldo_depois,
        "aplicado_em": aplicado_em,
    }



def criar_pedido_almox_desktop(c, u, b):
    """Cria um pedido de reposição do desktop sem alterar o saldo do Almox."""
    if u.get("perfil") != "admin":
        raise Erro("Somente o administrador pode sincronizar pedidos de reposição.", 403)
    if not isinstance(b, dict):
        raise Erro("O pedido de reposição precisa ser um objeto.")

    device_id = str(b.get("device_id") or "").strip().lower()
    if not re.fullmatch(r"[0-9a-f]{32}", device_id):
        raise Erro("Identificador do dispositivo desktop inválido.")
    if isinstance(b.get("id_pedido_desktop"), bool) or isinstance(b.get("id_item"), bool):
        raise Erro("IDs local/remoto do pedido são inválidos.")
    try:
        id_local = int(b.get("id_pedido_desktop"))
        id_item = int(b.get("id_item"))
    except (TypeError, ValueError, OverflowError):
        raise Erro("IDs local/remoto do pedido são inválidos.") from None
    if id_local <= 0 or id_item <= 0:
        raise Erro("IDs local/remoto do pedido precisam ser positivos.")

    operation_id = str(b.get("operation_id") or "").strip()
    if not operation_id or len(operation_id) > 128:
        raise Erro("Informe o identificador estável do pedido.")
    quantidade = num(b.get("quantidade"), "quantidade solicitada")
    if quantidade <= 0:
        raise Erro("A quantidade solicitada precisa ser maior que zero.")
    solicitado_em = dia_valido(b.get("solicitado_em") or hoje())
    if solicitado_em > hoje():
        raise Erro("A data da solicitação não pode ser futura.")
    solicitado_nome = str(b.get("solicitado_por") or "").strip() or None
    fornecedor = str(b.get("fornecedor") or "").strip() or None
    observacao = str(b.get("observacao") or "").strip() or None
    if solicitado_nome and len(solicitado_nome) > 120:
        raise Erro("O nome do solicitante pode ter até 120 caracteres.")
    if fornecedor and len(fornecedor) > 160:
        raise Erro("O fornecedor pode ter até 160 caracteres.")
    if observacao and len(observacao) > 1000:
        raise Erro("A observação pode ter até 1000 caracteres.")

    if not c.execute(
        "SELECT 1 FROM itens WHERE id=? AND ativo=1",
        (id_item,),
    ).fetchone():
        raise Erro("Item do pedido não encontrado ou inativo.", 404)

    campos = {
        "device_id": device_id,
        "id_pedido_desktop": id_local,
        "id_item": id_item,
        "quantidade": quantidade,
        "solicitado_em": solicitado_em,
        "solicitado_por": solicitado_nome,
        "fornecedor": fornecedor,
        "observacao": observacao,
        "operation_id": operation_id,
    }
    fingerprint = hashlib.sha256(json.dumps(
        campos, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")).hexdigest()

    anterior = c.execute(
        """SELECT id,pedido_operation_id,pedido_fingerprint,status
           FROM pedidos_estoque
           WHERE device_id=? AND id_pedido_desktop=?""",
        (device_id, id_local),
    ).fetchone()
    if anterior:
        if (
            anterior["pedido_operation_id"] != operation_id
            or not hmac.compare_digest(anterior["pedido_fingerprint"] or "", fingerprint)
        ):
            raise Erro("Este pedido local já foi recebido com conteúdo diferente.", 409)
        return {
            "ok": True,
            "duplicado": True,
            "id_pedido_mobile": int(anterior["id"]),
            "status": anterior["status"],
        }

    if c.execute(
        "SELECT 1 FROM pedidos_estoque WHERE pedido_operation_id=?",
        (operation_id,),
    ).fetchone():
        raise Erro("Identificador de operação já associado a outro pedido.", 409)

    cur = c.execute(
        """INSERT INTO pedidos_estoque(
               id_item,qtd,solicitado_em,solicitado_por,solicitado_nome,
               fornecedor,observacao,status,device_id,id_pedido_desktop,
               pedido_operation_id,pedido_fingerprint
           ) VALUES(?,?,?,?,?,?,?,'pendente',?,?,?,?)""",
        (
            id_item, quantidade, solicitado_em, u["id"], solicitado_nome,
            fornecedor, observacao, device_id, id_local, operation_id,
            fingerprint,
        ),
    )
    return {
        "ok": True,
        "duplicado": False,
        "id_pedido_mobile": int(cur.lastrowid),
        "status": "pendente",
    }


def receber_pedido_almox_desktop(c, u, id_pedido, b):
    """Recebe pedido com quantidade/custo efetivos e aplica o movimento em uma transação."""
    if u.get("perfil") != "admin":
        raise Erro("Somente o administrador pode registrar recebimentos de reposição.", 403)
    if not isinstance(b, dict):
        raise Erro("O recebimento do pedido precisa ser um objeto.")

    pedido = c.execute(
        "SELECT * FROM pedidos_estoque WHERE id=?",
        (int(id_pedido),),
    ).fetchone()
    if not pedido:
        raise Erro("Pedido de reposição não encontrado.", 404)

    movimento = b.get("movimento")
    if not isinstance(movimento, dict):
        raise Erro("O recebimento precisa incluir o movimento local gerado no Almoxarifado.")

    operation_id = str(b.get("operation_id") or "").strip()
    if not operation_id or len(operation_id) > 128:
        raise Erro("Informe o identificador estável do recebimento.")
    movement_operation_id = str(movimento.get("operation_id") or "").strip()
    if not movement_operation_id or len(movement_operation_id) > 128:
        raise Erro("Informe a identidade idempotente do movimento de recebimento.")
    if str(movimento.get("device_id") or "").strip().lower() != str(pedido["device_id"] or "").strip().lower():
        raise Erro("O recebimento precisa usar o mesmo dispositivo que criou o pedido.")
    if int(movimento.get("id_item") or 0) != int(pedido["id_item"]):
        raise Erro("O movimento de recebimento pertence a outro item.")
    if movimento.get("operacao") != "entrada" or movimento.get("motivo") != "compra":
        raise Erro("O movimento do recebimento precisa ser uma entrada de compra.")
    if str(movimento.get("data") or "")[:10] < str(pedido["solicitado_em"] or "")[:10]:
        raise Erro("A data de recebimento não pode anteceder a solicitação.")

    quantidade = num(b.get("quantidade_recebida", pedido["qtd"]), "quantidade recebida")
    if quantidade <= 0:
        raise Erro("A quantidade recebida precisa ser maior que zero.")
    if b.get("custo_total_compra") not in (None, ""):
        custo_total = Decimal(str(num(b.get("custo_total_compra"), "custo total da compra")))
        if custo_total < 0:
            raise Erro("O custo total não pode ser negativo.")
        preco_unitario = custo_total / Decimal(str(quantidade))
    elif b.get("valor_unitario") not in (None, ""):
        preco_unitario = Decimal(str(num(b.get("valor_unitario"), "preço unitário")))
        custo_total = (Decimal(str(quantidade)) * preco_unitario).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    else:
        item = c.execute(
            "SELECT preco_unitario FROM itens WHERE id=?",
            (int(pedido["id_item"]),),
        ).fetchone()
        if not item or item["preco_unitario"] is None:
            raise Erro("Informe o preço unitário ou o custo total do lote.")
        preco_unitario = Decimal(str(num(item["preco_unitario"], "preço unitário atual")))
        custo_total = (Decimal(str(quantidade)) * preco_unitario).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )

    preco_unitario = float(preco_unitario)
    custo_total = float(custo_total.quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    ))
    if abs(float(movimento.get("quantidade") or 0) - quantidade) > 0.000001:
        raise Erro("A quantidade do movimento local não corresponde à quantidade recebida.")
    if abs(float(movimento.get("valor_unitario") or 0) - preco_unitario) > 0.000001:
        raise Erro("O preço unitário do movimento local não corresponde ao custo informado.")
    if str(movimento.get("data") or "")[:10] != str(b.get("data_recebimento") or movimento.get("data"))[:10]:
        raise Erro("A data do movimento precisa corresponder à data do recebimento.")

    if pedido["status"] != "pendente":
        if (
            pedido["status"] == "recebido"
            and pedido["recebimento_operation_id"] == operation_id
            and int(pedido["id_movimento_desktop"] or 0) == int(movimento.get("id_movimento_desktop") or 0)
        ):
            remoto = c.execute(
                """SELECT id,saldo_depois,aplicado_em FROM almox_movimentos_desktop
                   WHERE device_id=? AND id_movimento_desktop=? AND operation_id=?""",
                (
                    movimento["device_id"], int(movimento["id_movimento_desktop"]),
                    movement_operation_id,
                ),
            ).fetchone()
            if remoto:
                return {
                    "ok": True,
                    "duplicado": True,
                    "id_pedido_mobile": int(id_pedido),
                    "id_movimento_mobile": int(remoto["id"]),
                    "saldo": float(remoto["saldo_depois"]),
                    "aplicado_em": remoto["aplicado_em"],
                    "quantidade_recebida": float(pedido["quantidade_recebida"] or 0),
                    "custo_total_recebido": float(pedido["custo_total_recebido"] or 0),
                }
        raise Erro("Este pedido já foi finalizado.", 409)

    pedido_operation_id = str(pedido["pedido_operation_id"] or "")
    if not pedido_operation_id:
        # Pedidos criados no servidor pela interface antiga podem ser recebidos
        # localmente sem device_id; não devem ser convertidos nesta rota.
        raise Erro("Este pedido ainda não está vinculado ao desktop que o criou.", 409)

    if not pedido["device_id"] or not pedido["id_pedido_desktop"]:
        raise Erro("O pedido não possui identidade local compatível com recebimento HTTP.", 409)

    resposta_movimento = sincronizar_movimento_almox_desktop(c, u, movimento)
    cur = c.execute(
        """UPDATE pedidos_estoque
           SET status='recebido',recebido_em=?,recebido_por=?,recebido_nome=?,
               quantidade_recebida=?,custo_total_recebido=?,id_almox_movimento_desktop=?,
               id_movimento_desktop=?,recebimento_operation_id=?
           WHERE id=? AND status='pendente'""",
        (
            str(b.get("data_recebimento") or movimento["data"])[:10],
            u["id"], str(b.get("recebido_por") or "").strip() or None,
            quantidade, custo_total, int(resposta_movimento["id_movimento_mobile"]),
            int(movimento["id_movimento_desktop"]), operation_id, int(id_pedido),
        ),
    )
    if cur.rowcount != 1:
        raise Erro("Não foi possível finalizar o recebimento do pedido.", 409)
    return {
        "ok": True,
        "duplicado": bool(resposta_movimento.get("duplicado")),
        "id_pedido_mobile": int(id_pedido),
        "id_movimento_mobile": int(resposta_movimento["id_movimento_mobile"]),
        "saldo": float(resposta_movimento["saldo"]),
        "aplicado_em": resposta_movimento["aplicado_em"],
        "quantidade_recebida": quantidade,
        "custo_total_recebido": custo_total,
    }



def post_reposicao(c, u, est, b):
    iid, qtd, org, d = int(b["id_item"]), num(b["qtd"], "quantidade"), b.get("origem"), hoje()
    item = c.execute("SELECT * FROM itens WHERE id=?", (iid,)).fetchone()
    if qtd <= 0 or not item:
        raise Erro("Informe um item e uma quantidade maior que zero.")
    if org not in ORIGENS[est]:
        raise Erro("O estoque da %s só pode receber de: %s." % (est, ", ".join(ORIGENS[est])))
    if est == "copa" and org == "almox":
        disp = saldo(c, "cozinha", iid, d)
        if disp > 0:
            raise Erro("A cozinha ainda tem %g: pegue primeiro da cozinha e só o restante no almoxarifado." % disp)
    div = 0
    if org != "externo":
        so = saldo(c, org, iid, d)
        div = int(so < qtd)  # saldo da origem menor que o retirado: contagem da origem está desatualizada
        mover(c, u, org, iid, max(0.0, so - qtd), d)
    novo = saldo(c, est, iid, d) + qtd
    mover(c, u, est, iid, novo, d)
    preco = item["preco_unitario"]
    custo = qtd * float(preco) if preco is not None else None
    observacao = str(b.get("observacao") or "").strip()[:1000] or None
    c.execute("""INSERT INTO movimentos
        (data,hora,origem,destino,id_item,qtd,por_usuario,divergente,preco_unitario_snapshot,custo_snapshot,observacao)
        VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
        (d, agora(), org, est, iid, qtd, u["id"], div, preco, custo, observacao))
    return {"ok": True, "saldo": novo, "divergente": bool(div)}


# --------------------------------------------------------------------- avisos
def novo_aviso(c, u, b):
    """Cria aviso para um ou mais perfis operacionais, validando os destinatários."""
    t = str(b.get("texto", "")).strip()
    if not t:
        raise Erro("Escreva o aviso.")
    permitidos = ("copa", "estoque_cozinha", "estoque_almox")
    perfis = b.get("perfis_destino", ["copa"])
    if isinstance(perfis, str):
        perfis = [perfis]
    if not isinstance(perfis, list) or not perfis:
        raise Erro("Selecione pelo menos um perfil para receber o aviso.")
    perfis = list(dict.fromkeys(str(perfil).strip() for perfil in perfis))
    if len(perfis) > len(permitidos) or any(perfil not in permitidos for perfil in perfis):
        raise Erro("Perfil de destino inválido. Selecione Copa, Cozinha ou Almoxarifado.")

    sid = None
    if "copa" in perfis:
        if u["perfil"] == "nutricionista" and u["id_setor"] not in (None, ""):
            sid = u["id_setor"]
        elif b.get("id_setor") not in (None, ""):
            try:
                sid = int(b["id_setor"])
            except (TypeError, ValueError):
                raise Erro("Setor de destino inválido.")
        if sid is not None and not c.execute("SELECT 1 FROM setores WHERE id=?", (sid,)).fetchone():
            raise Erro("Setor de destino não encontrado.")

    c.execute(
        "INSERT INTO avisos(criado_em,por_usuario,tipo,id_setor,titulo,texto,leitos,destinatarios_json) "
        "VALUES(?,?,?,?,?,?,?,?)",
        (agora(), u["id"], "texto", sid, "Aviso do NutriLab", t[:500], "[]",
         json.dumps(perfis, ensure_ascii=False))
    )
    return {"ok": True, "destinatarios": perfis}


def avisos_do_usuario(c, u):
    """Retorna avisos não lidos destinados ao perfil do usuário autenticado."""
    perfil = u["perfil"]
    if perfil not in ("copa", "estoque_cozinha", "estoque_almox"):
        return []

    rs = c.execute(
        "SELECT a.*,x.nome por_nome FROM avisos a JOIN usuarios x ON x.id=a.por_usuario "
        "WHERE a.criado_em>=? "
        "AND a.id NOT IN (SELECT id_aviso FROM avisos_lidos WHERE id_usuario=?) ORDER BY a.id",
        (u["criado_em"], u["id"])
    )
    avisos = []
    for row in rs:
        aviso = dict(row)
        try:
            destinatarios = json.loads(aviso.get("destinatarios_json") or '["copa"]')
        except (TypeError, ValueError):
            destinatarios = ["copa"]
        if not isinstance(destinatarios, list):
            destinatarios = ["copa"]
        if perfil not in destinatarios:
            continue
        # A restrição por setor aplica-se apenas aos destinatários da Copa.
        if perfil == "copa" and aviso.get("id_setor") is not None and u.get("id_setor") is not None:
            if int(aviso["id_setor"]) != int(u["id_setor"]):
                continue
        aviso["leitos"] = json.loads(aviso.get("leitos") or "[]")
        avisos.append(aviso)
    return avisos


def marcar_lidos(c, u, ids):
    for i in ids:
        c.execute("INSERT OR IGNORE INTO avisos_lidos VALUES(?,?,?)", (int(i), u["id"], agora()))
    return {"ok": True}


# ------------------------------------------------------------ painel e admin
def painel(c, u, d):
    nutri = u["perfil"] == "nutricionista"
    sid = u["id_setor"] if nutri else None
    out = {"data": d, "setores": [], "estoques": [], "pendentes": len(lista_correcoes(c, "pendente", u)),
           "divergencias": 0 if nutri else c.execute("SELECT COUNT(*) FROM movimentos WHERE data=? AND divergente=1", (d,)).fetchone()[0]}
    for s in c.execute("SELECT id,nome FROM setores WHERE (? IS NULL OR id=?) ORDER BY nome", (sid, sid)).fetchall():
        ls = linhas_mapa(c, s["id"], d)
        out["setores"].append({
            "id": s["id"], "nome": s["nome"], "leitos": len(ls), "ocupados": sum(l["ocupado"] for l in ls),
            "mapa_atualizado": any(l["data_base"] == d for l in ls),
            "rascunhos": c.execute("SELECT COUNT(*) FROM mapa_rascunho r JOIN leitos l ON l.id=r.id_leito WHERE r.data=? AND l.id_setor=?",
                                   (d, s["id"])).fetchone()[0],
            "refeicoes": sum(r["qtd"] for r in linhas_refeicoes(c, s["id"], d) if r["data_base"] == d)})
    if not nutri:
        n_itens = c.execute("SELECT COUNT(*) FROM itens").fetchone()[0]
        for e in ESTOQUES:
            r = c.execute("SELECT COUNT(*), MAX(atualizado_em) FROM estoque_dia WHERE data=? AND estoque=?", (d, e)).fetchone()
            out["estoques"].append({"estoque": e, "atualizados": r[0], "itens": n_itens, "ultima": r[1]})
    return out


def lista_correcoes(c, status, u=None):
    sql, a = "SELECT k.*,x.nome usuario FROM correcoes k JOIN usuarios x ON x.id=k.por_usuario WHERE k.status=?", [status]
    if u and u["perfil"] == "nutricionista":  # nutrição decide mapa e refeições do seu setor; estoque é do administrador
        sql += " AND k.tipo!='estoque'"
        if u["id_setor"]:
            sql, a = sql + " AND k.id_setor=?", a + [u["id_setor"]]
    return [{**dict(r), "valor_atual": json.loads(r["valor_atual"]), "valor_proposto": json.loads(r["valor_proposto"])}
            for r in c.execute(sql + " ORDER BY k.id", a)]


def decidir(c, u, cid, acao):
    k = c.execute("SELECT * FROM correcoes WHERE id=? AND status='pendente'", (cid,)).fetchone()
    if not k:
        raise Erro("Correção não encontrada ou já decidida.", 404)
    if u["perfil"] == "nutricionista" and (k["tipo"] == "estoque" or (u["id_setor"] and k["id_setor"] != u["id_setor"])):
        raise Erro("Esta correção não é do seu setor.", 403)
    if acao not in ("aprovar", "recusar"):
        raise Erro("Ação inválida.")
    if acao == "aprovar":  # valor aprovado passa a valer como valor da equipe (admin/nutrição)
        gravar(c, k["tipo"], k["data"], k["chave"], json.loads(k["valor_proposto"]), u["id"], u["perfil"], origem="aprovacao")
    c.execute("UPDATE correcoes SET status=?, decidido_em=? WHERE id=?", ("aprovada" if acao == "aprovar" else "recusada", agora(), cid))
    return {"ok": True}


def criar_setor(c, b):
    if b.get("id_setor"):
        sid = int(b["id_setor"])
    else:
        nome = str(b.get("nome", "")).strip()
        if not nome:
            raise Erro("Informe o nome do setor.")
        try:
            sid = c.execute("INSERT INTO setores(nome) VALUES(?)", (nome,)).lastrowid
        except sqlite3.IntegrityError:
            raise Erro("Esse setor já existe.")
    cods = [str(x).strip() for x in b.get("codigos", []) if str(x).strip()]
    if b.get("fim"):
        ini, fim, w = int(b.get("inicio", 1)), int(b["fim"]), int(b.get("largura", 2))
        if not 0 <= fim - ini < 200:
            raise Erro("Sequência de leitos inválida.")
        cods += ["%s%0*d" % (b.get("prefixo", ""), w, n) for n in range(ini, fim + 1)]
    for cod in cods:
        c.execute("INSERT OR IGNORE INTO leitos(id_setor,codigo) VALUES(?,?)", (sid, cod))
    return {"id": sid, "leitos_informados": len(cods)}


def exportar(c, d):
    def t(sql, *a):
        return [dict(r) for r in c.execute(sql, a)]
    setores = t("SELECT * FROM setores")
    leitos = t("SELECT * FROM leitos")
    mapa_completo = []
    # O estado sincronizado é sempre um snapshot completo: cada leito é enviado,
    # mesmo vazio, herdando o último registro até que exista uma alta explícita.
    for setor in setores:
        for linha in linhas_mapa(c, setor["id"], d):
            linha["id_setor"] = setor["id"]
            linha["data"] = d
            mapa_completo.append(linha)
    return {"esquema": 4, "data": d, "gerado_em": agora(), "setores": setores, "leitos": leitos,
            "suplementos_catalogo": t("SELECT * FROM suplementos_catalogo WHERE ativo=1 ORDER BY nome"),
            "itens": t("SELECT * FROM itens"), "mapa": mapa_completo,
            "mapa_rascunho": t("SELECT * FROM mapa_rascunho WHERE data=?", d),
            "refeicoes_cfg": t("SELECT * FROM refeicoes_cfg"), "janelas": t("SELECT * FROM janelas"),
            "refeicoes": t("SELECT * FROM refeicoes_dia WHERE data=?", d), "estoque": t("SELECT * FROM estoque_dia WHERE data=?", d),
            "movimentos": t("SELECT * FROM movimentos WHERE data=?", d), "avisos": t("SELECT * FROM avisos WHERE criado_em>=?", d),
            "correcoes_pendentes": lista_correcoes(c, "pendente")}


# ---------------------------------------------------------------------- rotas
def _regra_refeicao(funcao, *args, **kwargs):
    """Converte validações do módulo de refeições em erros HTTP 400."""
    try:
        return funcao(*args, **kwargs)
    except ValueError as exc:
        raise Erro(str(exc)) from None


def capacidades_api():
    """Descreve somente os contratos e recursos operacionais já disponíveis.

    Esta resposta é pública e deliberadamente não contém dados de usuários,
    pacientes, rede local, credenciais ou configuração institucional.
    """
    return {
        "schema": "nutrilab.api.capabilities",
        "schema_version": 1,
        "service": "nutrilab.operational",
        "api": {
            "supported_versions": ["legacy", "v1"],
            "legacy": {
                "base_path": "/api",
                "status": "supported_during_migration",
            },
            "v1": {
                "base_path": "/api/v1",
                "status": "supported_via_compatibility_adapter",
                "same_semantics_as_legacy": True,
            },
            "versioned_routes": "/api/v1",
        },
        "client_compatibility": {
            "version_negotiation": "not_enforced",
            "minimum_client_versions": None,
        },
        "features": {
            "post_idempotency": True,
            "stable_server_identity": True,
            "health_check": True,
        },
        "resource_schemas": {
            "admin_export": {
                "version": 4,
                "route": "/api/v1/admin/exportar",
                "legacy_route": "/api/admin/exportar",
                "requires_admin": True,
                "map_snapshot": "complete_for_requested_day",
            },
            "admin_almox_catalog": {
                "version": 1,
                "read_route": "/api/v1/admin/almox/catalogo",
                "legacy_route": "/api/admin/almox/catalogo",
                "requires_admin": True,
                "balance_scope": "almox_only",
            },
            "admin_almox_movements": {
                "version": 1,
                "write_route": "/api/v1/admin/almox/movimentos/sincronizar",
                "read_route": "/api/v1/admin/almox/movimentos",
                "requires_admin": True,
                "identity": "device_id_and_local_movement_id",
                "balance_conflict_http": 409,
                "balance_applied_on": "server_receipt_date",
            },
            "admin_almox_orders": {
                "version": 1,
                "create_route": "/api/v1/admin/almox/pedidos/sincronizar",
                "list_route": "/api/v1/admin/almox/pedidos",
                "receive_route": "/api/v1/admin/almox/pedidos/{id}/receber/sincronizar",
                "prazo_route": "/api/v1/admin/almox/prazos",
                "requires_admin": True,
                "identity": "device_id_and_local_order_id",
                "partial_receipt": True,
                "receipt_movement": "atomic_idempotent_almox_ledger_event",
            },
            "admin_stock_transfers": {
                "version": 1,
                "read_route": "/api/v1/admin/movimentos/transferencias",
                "requires_admin": True,
                "filters": ["inicio", "fim"],
                "pagination": ["limite", "offset"],
                "preserves": [
                    "mobile_movement_id", "user_id",
                    "historical_unit_price", "historical_total_cost"
                ],
            },
            "admin_menu_publication": {
                "version": 1,
                "write_route": "/api/v1/admin/menu-dia/publicar",
                "read_route": "/api/v1/menu-dia",
                "requires_admin": True,
                "preserves": ["versioned_snapshots", "frozen_recipe_and_images"],
                "idempotency": "unchanged_preparations_do_not_create_new_version",
            },
            "production_history": {
                "version": 1,
                "read_route": "/api/v1/menu-dia/producao",
                "filters": ["inicio", "fim"],
                "pagination": ["limite", "offset"],
                "preserves": ["production_snapshots", "cuba_measurements", "user", "timestamps"],
            },

            "meal_service_report": {
                "version": 1,
                "read_route": "/api/v1/refeicoes/relatorio",
                "requires_staff": True,
                "preserves": ["service_snapshots", "historical_unit_cost", "historical_total_cost"],
            },
            "companion_authorizations": {
                "version": 1,
                "read_route": "/api/v1/refeicoes/autorizacoes",
                "write_route": "/api/v1/refeicoes/autorizacoes/{id}",
                "global_read_requires_admin": True,
                "filters": ["situacao"],
                "preserves": ["patient_identity", "authorization_history", "served_meals"],
            },
        },
    }


def _normalizar_rota_api(caminho):
    """Resolve aliases versionados para o mesmo handler legado.

    A compatibilidade v1 reutiliza integralmente a validação e as regras atuais;
    nenhuma regra de negócio é duplicada. Versões futuras não são interpretadas
    parcialmente: recebem HTTP 426 até existir um adaptador explícito.
    """
    caminho = str(caminho or "")
    encontrado = re.match(r"^/api/v([0-9]+)(?=/|$)", caminho)
    if encontrado:
        versao = encontrado.group(1)
        if versao != "1":
            raise Erro(
                "Versão da API não suportada: v%s. Consulte /api/capabilities." % versao,
                426,
            )
        sufixo = caminho[encontrado.end():]
        return "/api" + sufixo, "v1"
    if caminho == "/api" or caminho.startswith("/api/"):
        return caminho, "legacy"
    return caminho, None


def sincronizar_catalogo_suplementos_desktop(c, u, corpo):
    """Substitui o catálogo operacional de suplementos após validar o lote inteiro."""
    if u.get("perfil") != "admin":
        raise Erro("Somente o administrador pode sincronizar o catálogo de suplementos.", 403)
    if not isinstance(corpo, dict):
        raise Erro("O corpo da sincronização do catálogo precisa ser um objeto.")
    itens = corpo.get("suplementos")
    if not isinstance(itens, list) or len(itens) > 1000:
        raise Erro("Informe uma lista válida com até 1000 suplementos.")
    if not itens and corpo.get("confirmar_catalogo_vazio") is not True:
        raise Erro(
            "O catálogo recebido está vazio. Para substituir o catálogo por uma lista vazia, "
            "envie confirmar_catalogo_vazio=true."
        )

    numericos = {
        "emb_qtd": (0, 1000000),
        "kcal_100": (0, 5000),
        "ptn_100": (0, 1000),
        "lip_100": (0, 1000),
        "carb_100": (0, 1000),
        "sod_100": (0, 100000),
        "gramas_por_medida": (0, 10000),
        "dose_ref": (0, 100000),
        "volume_final_ref_ml": (0, 100000),
    }
    textos = {
        "nome": 160,
        "modulo": 120,
        "emb_un": 32,
        "rotulo_medida": 80,
        "unidade_dose_ref": 32,
    }
    ids, preparados = set(), []
    for indice, item in enumerate(itens, 1):
        if not isinstance(item, dict):
            raise Erro("O suplemento %d precisa ser um objeto." % indice)
        bruto_id = item.get("id_suplemento")
        if isinstance(bruto_id, bool):
            raise Erro("Identificador inválido no suplemento %d." % indice)
        try:
            id_suplemento = int(bruto_id)
            if float(bruto_id) != id_suplemento or id_suplemento <= 0:
                raise ValueError()
        except (TypeError, ValueError, OverflowError):
            raise Erro("Identificador inválido no suplemento %d." % indice) from None
        if id_suplemento in ids:
            raise Erro("O catálogo contém o identificador %d mais de uma vez." % id_suplemento)
        ids.add(id_suplemento)

        nome = str(item.get("nome") or "").strip()
        if not nome or len(nome) > textos["nome"]:
            raise Erro("O nome do suplemento %d é obrigatório e deve ter até 160 caracteres." % indice)
        registro = {"id_suplemento": id_suplemento, "nome": nome}
        for campo, limite in textos.items():
            valor = item.get(campo)
            if valor in (None, ""):
                registro[campo] = None
                continue
            valor = str(valor).strip()
            if len(valor) > limite:
                raise Erro("O campo %s do suplemento %s excede o limite." % (campo, nome))
            registro[campo] = valor or None

        for campo, (minimo, maximo) in numericos.items():
            valor = item.get(campo)
            if valor in (None, ""):
                registro[campo] = None
                continue
            if isinstance(valor, bool):
                raise Erro("Valor numérico inválido em %s (%s)." % (campo, nome))
            try:
                numero = float(str(valor).replace(",", "."))
            except (TypeError, ValueError, OverflowError):
                raise Erro("Valor numérico inválido em %s (%s)." % (campo, nome)) from None
            if not math.isfinite(numero) or not minimo <= numero <= maximo:
                raise Erro("Valor fora do limite em %s (%s)." % (campo, nome))
            registro[campo] = numero
        preparados.append(registro)

    # A validação do lote ocorre antes de apagar o catálogo atual. A transação
    # externa de rotear() torna DELETE + INSERT atômicos e idempotentes.
    c.execute("DELETE FROM suplementos_catalogo")
    c.executemany(
        """INSERT INTO suplementos_catalogo
           (id_suplemento,nome,modulo,emb_qtd,emb_un,kcal_100,ptn_100,lip_100,
            carb_100,sod_100,gramas_por_medida,rotulo_medida,dose_ref,
            unidade_dose_ref,volume_final_ref_ml,ativo)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1)""",
        [
            (
                item["id_suplemento"], item["nome"], item.get("modulo"),
                item.get("emb_qtd"), item.get("emb_un"), item.get("kcal_100"),
                item.get("ptn_100"), item.get("lip_100"), item.get("carb_100"),
                item.get("sod_100"), item.get("gramas_por_medida"),
                item.get("rotulo_medida"), item.get("dose_ref"),
                item.get("unidade_dose_ref"), item.get("volume_final_ref_ml"),
            )
            for item in preparados
        ],
    )
    return {"ok": True, "sincronizados": len(preparados), "ids": sorted(ids)}


def _rotear(c, ip, m, p, q, b, auth):
    if (m, p) == ("GET", "/api/capabilities"):
        return capacidades_api()
    if (m, p) == ("GET", "/api/status"):
        cfg = {r["chave"]: r["valor"] for r in c.execute(
            "SELECT chave,valor FROM sistema_config WHERE chave IN "
            "('rede_ip_registrado','rede_ip_registrado_em','server_identity')")}
        ip_tail = detectar_ip_tailscale()
        return {"status": "online", "ip_lan": ip_lan(), "porta": 8765,
                "tailscale_conectado": bool(ip_tail), "ip_tailscale": ip_tail,
                "url_tailscale": ("http://%s:8765" % ip_tail) if ip_tail else None,
                "ip_registrado": cfg.get("rede_ip_registrado"),
                "registrado_em": cfg.get("rede_ip_registrado_em"),
                "server_id": cfg.get("server_identity")}
    if (m, p) == ("POST", "/api/login"):
        return login(c, ip, b)
    # Reutiliza o mesmo arquivo SQLite para os módulos operacionais compartilhados.
    db = c.execute("PRAGMA database_list").fetchone()[2]
    u = usuario(c, auth)
    perfil = u["perfil"]
    adm, staff = perfil == "admin", perfil in STAFF
    if m == "GET" and p == "/api/mapa/visualizacao":
        return _montar_documento_mapa_mobile(c, u, q.get("tipo"), q.get("data"))
    if m == "GET" and p == "/api/almox/retiradas":
        if perfil not in ("admin", "estoque_almox"):
            raise Erro("Somente o administrador e o perfil do Almoxarifado podem baixar o relatório de retiradas.", 403)
        return _movimentos_retiradas_mes(c, q.get("mes"))
    if m == "GET" and p == "/api/menu-dia":
        if perfil not in ("admin", "nutricionista", "copa", "estoque_cozinha"):
            raise Erro("Sem permissão para consultar o Menu do Dia.", 403)
        d = dia_valido(q.get("data") or hoje())
        c.execute("""CREATE TABLE IF NOT EXISTS menu_dia_publicacoes (
            data TEXT NOT NULL, refeicao TEXT NOT NULL, snapshot_json TEXT NOT NULL,
            publicado_em TEXT NOT NULL, PRIMARY KEY(data,refeicao))""")
        rows = c.execute(
            "SELECT refeicao,snapshot_json,publicado_em FROM menu_dia_publicacoes WHERE data=? "
            "ORDER BY CASE refeicao WHEN 'desjejum' THEN 1 WHEN 'colacao' THEN 2 WHEN 'almoco' THEN 3 "
            "WHEN 'lanche' THEN 4 WHEN 'jantar' THEN 5 ELSE 6 END", (d,)).fetchall()
        return {"data": d, "publicado": bool(rows), "refeicoes": [
            {"refeicao": r["refeicao"], "publicado_em": r["publicado_em"],
             "snapshot": json.loads(r["snapshot_json"])} for r in rows]}
    if p == "/api/menu-dia/producao":
        perfis_leitura = ("admin", "nutricionista", "copa", "estoque_cozinha")
        perfis_escrita = ("admin", "nutricionista", "estoque_cozinha")
        if m == "GET":
            if perfil not in perfis_leitura:
                raise Erro("Sem permissão para consultar os registros de produção.", 403)
            inicio = dia_valido(q.get("inicio") or q.get("data") or hoje())
            fim = dia_valido(q.get("fim") or inicio)
            if fim < inicio:
                raise Erro("A data final não pode ser anterior à inicial.")
            try:
                limite = int(q.get("limite") or 1000)
                offset = int(q.get("offset") or 0)
            except (TypeError, ValueError):
                raise Erro("Parâmetros de paginação inválidos.") from None
            if not 1 <= limite <= 1000 or offset < 0:
                raise Erro("A paginação deve usar limite entre 1 e 1000 e offset não negativo.")
            c.execute("""CREATE TABLE IF NOT EXISTS menu_dia_producao (
                id_registro INTEGER PRIMARY KEY AUTOINCREMENT,
                data TEXT NOT NULL, refeicao TEXT NOT NULL, id_preparacao_dia INTEGER NOT NULL,
                nome_preparacao_snapshot TEXT NOT NULL, categoria_snapshot TEXT,
                porcoes_planejadas REAL, porcoes_produzidas REAL,
                porcoes_faltantes REAL NOT NULL DEFAULT 0,
                faltou_preparacao INTEGER NOT NULL DEFAULT 0 CHECK(faltou_preparacao IN (0,1)),
                peso_por_porcao_g REAL, observacao TEXT, usuario TEXT NOT NULL,
                criado_em TEXT NOT NULL, atualizado_em TEXT NOT NULL,
                versao_publicacao INTEGER NOT NULL DEFAULT 1,
                UNIQUE(data,refeicao,id_preparacao_dia)
            )""")
            if "versao_publicacao" not in {r["name"] for r in c.execute("PRAGMA table_info(menu_dia_producao)")}:
                c.execute("ALTER TABLE menu_dia_producao ADD COLUMN versao_publicacao INTEGER NOT NULL DEFAULT 1")
            c.execute("""CREATE TABLE IF NOT EXISTS menu_dia_producao_cubas (
                id_cuba INTEGER PRIMARY KEY AUTOINCREMENT,
                id_registro INTEGER NOT NULL REFERENCES menu_dia_producao(id_registro) ON DELETE CASCADE,
                identificacao TEXT NOT NULL, peso_sobra_kg REAL NOT NULL DEFAULT 0,
                peso_desperdicio_kg REAL NOT NULL DEFAULT 0, observacao TEXT, ordem INTEGER NOT NULL DEFAULT 0
            )""")
            total = int(c.execute(
                "SELECT COUNT(*) FROM menu_dia_producao WHERE data BETWEEN ? AND ?",
                (inicio, fim),
            ).fetchone()[0])
            registros = [dict(r) for r in c.execute(
                """SELECT * FROM menu_dia_producao WHERE data BETWEEN ? AND ?
                   ORDER BY data,refeicao,nome_preparacao_snapshot,id_registro
                   LIMIT ? OFFSET ?""",
                (inicio, fim, limite, offset),
            ).fetchall()]
            for registro in registros:
                registro["cubas"] = [dict(x) for x in c.execute(
                    "SELECT identificacao,peso_sobra_kg,peso_desperdicio_kg,observacao,ordem "
                    "FROM menu_dia_producao_cubas WHERE id_registro=? ORDER BY ordem,id_cuba",
                    (registro["id_registro"],)
                ).fetchall()]
            return {
                "data": inicio if inicio == fim else None,
                "inicio": inicio, "fim": fim, "registros": registros,
                "total": total, "mais": offset + len(registros) < total,
            }
        if m == "POST":
            if perfil not in perfis_escrita:
                raise Erro("Somente a cozinha, a nutrição e a administração podem registrar produção.", 403)
            c.execute("""CREATE TABLE IF NOT EXISTS menu_dia_producao (
                id_registro INTEGER PRIMARY KEY AUTOINCREMENT,
                data TEXT NOT NULL, refeicao TEXT NOT NULL, id_preparacao_dia INTEGER NOT NULL,
                nome_preparacao_snapshot TEXT NOT NULL, categoria_snapshot TEXT,
                porcoes_planejadas REAL, porcoes_produzidas REAL,
                porcoes_faltantes REAL NOT NULL DEFAULT 0,
                faltou_preparacao INTEGER NOT NULL DEFAULT 0 CHECK(faltou_preparacao IN (0,1)),
                peso_por_porcao_g REAL, observacao TEXT, usuario TEXT NOT NULL,
                criado_em TEXT NOT NULL, atualizado_em TEXT NOT NULL,
                versao_publicacao INTEGER NOT NULL DEFAULT 1,
                UNIQUE(data,refeicao,id_preparacao_dia)
            )""")
            if "versao_publicacao" not in {r["name"] for r in c.execute("PRAGMA table_info(menu_dia_producao)")}:
                c.execute("ALTER TABLE menu_dia_producao ADD COLUMN versao_publicacao INTEGER NOT NULL DEFAULT 1")
            c.execute("""CREATE TABLE IF NOT EXISTS menu_dia_producao_cubas (
                id_cuba INTEGER PRIMARY KEY AUTOINCREMENT,
                id_registro INTEGER NOT NULL REFERENCES menu_dia_producao(id_registro) ON DELETE CASCADE,
                identificacao TEXT NOT NULL, peso_sobra_kg REAL NOT NULL DEFAULT 0,
                peso_desperdicio_kg REAL NOT NULL DEFAULT 0, observacao TEXT, ordem INTEGER NOT NULL DEFAULT 0
            )""")
            c.execute("""CREATE TABLE IF NOT EXISTS menu_dia_producao_historico (
                id_historico INTEGER PRIMARY KEY AUTOINCREMENT,
                id_registro INTEGER NOT NULL, data TEXT NOT NULL, refeicao TEXT NOT NULL,
                id_preparacao_dia INTEGER NOT NULL, versao_publicacao INTEGER NOT NULL,
                dados_json TEXT NOT NULL, cubas_json TEXT NOT NULL,
                usuario TEXT NOT NULL, registrado_em TEXT NOT NULL,
                UNIQUE(id_registro,versao_publicacao))""")
            d = dia_valido(b.get("data") or hoje())
            c.execute("""CREATE TABLE IF NOT EXISTS menu_dia_publicacoes (
                data TEXT NOT NULL, refeicao TEXT NOT NULL, snapshot_json TEXT NOT NULL,
                publicado_em TEXT NOT NULL, PRIMARY KEY(data,refeicao)
            )""")
            ref = str(b.get("refeicao") or "").strip().lower()
            if ref not in ("desjejum", "colacao", "almoco", "lanche", "jantar", "ceia"):
                raise Erro("Selecione uma refeição válida.")
            try:
                pid = int(b.get("id_preparacao_dia"))
            except (TypeError, ValueError):
                raise Erro("Preparação do Menu do Dia inválida.")
            publicado = c.execute(
                "SELECT snapshot_json FROM menu_dia_publicacoes WHERE data=? AND refeicao=?", (d, ref)
            ).fetchone()
            if not publicado:
                raise Erro("Não existe Menu do Dia publicado para esta refeição e data.", 404)
            snapshot = json.loads(publicado["snapshot_json"])
            versao_publicacao = int(snapshot.get("versao") or 1)
            preparacao = next((x for x in snapshot.get("preparacoes", [])
                               if str(x.get("id_preparacao_dia")) == str(pid)), None)
            if not preparacao:
                raise Erro("A preparação não pertence ao Menu do Dia publicado.", 404)
            planejadas = preparacao.get("porcoes_previstas")
            planejadas = num(planejadas, "porções planejadas") if planejadas is not None else None
            produzidas = b.get("porcoes_produzidas")
            produzidas = num(produzidas, "porções produzidas") if produzidas not in (None, "") else None
            faltantes = num(b.get("porcoes_faltantes", 0), "porções faltantes")
            nao_produzida = b.get("faltou_preparacao") is True
            if nao_produzida:
                produzidas = 0
                faltantes = planejadas or 0
            if planejadas is not None and faltantes > planejadas:
                raise Erro("As porções faltantes não podem superar as porções planejadas.")
            peso = b.get("peso_por_porcao_g")
            peso = num(peso, "peso por porção") if peso not in (None, "") else None
            if peso == 0:
                raise Erro("O peso por porção deve ser maior que zero.")
            cubas_recebidas = b.get("cubas") or []
            if not isinstance(cubas_recebidas, list) or len(cubas_recebidas) > 50:
                raise Erro("Informe até 50 cubas por preparação.")
            cubas = []
            for ordem, item in enumerate(cubas_recebidas, 1):
                if not isinstance(item, dict):
                    raise Erro("Dados de cuba inválidos.")
                identificacao = str(item.get("identificacao") or "").strip()
                sobra = num(item.get("peso_sobra_kg", 0), "peso de sobra")
                desperdicio = num(item.get("peso_desperdicio_kg", 0), "peso de desperdício")
                observacao = str(item.get("observacao") or "").strip()
                if not identificacao:
                    raise Erro("Cada cuba precisa de identificação.")
                if len(identificacao) > 80 or len(observacao) > 500:
                    raise Erro("A identificação da cuba ou a observação excede o limite permitido.")
                cubas.append((identificacao, sobra, desperdicio, observacao, ordem))
            nome = str(preparacao.get("nome") or "Preparação")[:200]
            categoria = str(preparacao.get("categoria") or "")[:80] or None
            agora_registro = agora()
            existente = c.execute(
                "SELECT * FROM menu_dia_producao WHERE data=? AND refeicao=? AND id_preparacao_dia=?",
                (d, ref, pid)
            ).fetchone()
            if existente:
                rid = existente["id_registro"]
                if int(existente["versao_publicacao"] or 1) != versao_publicacao:
                    cubas_anteriores = [dict(x) for x in c.execute(
                        "SELECT identificacao,peso_sobra_kg,peso_desperdicio_kg,observacao,ordem "
                        "FROM menu_dia_producao_cubas WHERE id_registro=? ORDER BY ordem,id_cuba",
                        (rid,)).fetchall()]
                    dados_anteriores = {k: existente[k] for k in (
                        "nome_preparacao_snapshot","categoria_snapshot","porcoes_planejadas",
                        "porcoes_produzidas","porcoes_faltantes","faltou_preparacao",
                        "peso_por_porcao_g","observacao")}
                    c.execute("""INSERT OR IGNORE INTO menu_dia_producao_historico(
                        id_registro,data,refeicao,id_preparacao_dia,versao_publicacao,
                        dados_json,cubas_json,usuario,registrado_em
                    ) VALUES(?,?,?,?,?,?,?,?,?)""",
                        (rid,d,ref,pid,int(existente["versao_publicacao"] or 1),
                         json.dumps(dados_anteriores,ensure_ascii=False),
                         json.dumps(cubas_anteriores,ensure_ascii=False),
                         existente["usuario"],existente["atualizado_em"]))
                c.execute("""UPDATE menu_dia_producao SET nome_preparacao_snapshot=?,categoria_snapshot=?,
                    porcoes_planejadas=?,porcoes_produzidas=?,porcoes_faltantes=?,faltou_preparacao=?,
                    peso_por_porcao_g=?,observacao=?,usuario=?,atualizado_em=?,versao_publicacao=? WHERE id_registro=?""",
                    (nome, categoria, planejadas, produzidas, faltantes, int(nao_produzida), peso,
                     str(b.get("observacao") or "")[:2000], u["nome"], agora_registro, versao_publicacao, rid))
                c.execute("DELETE FROM menu_dia_producao_cubas WHERE id_registro=?", (rid,))
            else:
                rid = c.execute("""INSERT INTO menu_dia_producao(
                    data,refeicao,id_preparacao_dia,nome_preparacao_snapshot,categoria_snapshot,
                    porcoes_planejadas,porcoes_produzidas,porcoes_faltantes,faltou_preparacao,
                    peso_por_porcao_g,observacao,usuario,criado_em,atualizado_em,versao_publicacao
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (d, ref, pid, nome, categoria, planejadas, produzidas, faltantes,
                     int(nao_produzida), peso, str(b.get("observacao") or "")[:2000],
                     u["nome"], agora_registro, agora_registro, versao_publicacao)).lastrowid
            c.executemany("""INSERT INTO menu_dia_producao_cubas(
                id_registro,identificacao,peso_sobra_kg,peso_desperdicio_kg,observacao,ordem
            ) VALUES(?,?,?,?,?,?)""", [(rid, *x) for x in cubas])
            return {"ok": True, "id_registro": rid, "atualizado": bool(existente),
                    "versao_publicacao": versao_publicacao,
                    "porcoes_planejadas": planejadas, "porcoes_produzidas": produzidas,
                    "porcoes_faltantes": faltantes, "cubas": len(cubas)}
    if (m, p) == ("GET", "/api/eu"):
        return {"usuario": pub(u), "hoje": hoje()}
    if (m, p) == ("POST", "/api/admin/rede/registrar"):
        if not adm:
            raise Erro("Somente o administrador pode registrar o endereço da rede.", 403)
        endereco = ip_lan()
        instante = agora()
        c.execute("INSERT INTO sistema_config(chave,valor) VALUES('rede_ip_registrado',?) "
                  "ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor", (endereco,))
        c.execute("INSERT INTO sistema_config(chave,valor) VALUES('rede_ip_registrado_em',?) "
                  "ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor", (instante,))
        return {"ok": True, "ip_lan": endereco, "registrado_em": instante}
    if (m, p) == ("GET", "/api/itens"):
        itens = [dict(r) for r in c.execute(
            "SELECT id,nome,unidade,preco_unitario,embalagem_qtd,embalagem_un,categoria,validade FROM itens WHERE ativo=1 ORDER BY CASE WHEN validade IS NULL OR validade='' THEN 1 ELSE 0 END,validade,categoria COLLATE NOCASE,nome COLLATE NOCASE")]
        if perfil in ("copa", "estoque_cozinha"):
            for item in itens:
                item.pop("preco_unitario", None)
        return {"itens": itens}
    if (m, p) == ("GET", "/api/orientacoes"):
        linhas = [dict(r) for r in c.execute(
            "SELECT id,slug,titulo,texto,ordem,atualizado_em,imagem_data,imagem_tipo,setores_json,blocos_json "
            "FROM orientacoes ORDER BY ordem,id")]
        setor_usuario = EST_PERFIL.get(perfil)
        visiveis = []
        for item in linhas:
            try:
                setores_item = json.loads(item.get("setores_json") or '["copa","almox","cozinha"]')
            except (TypeError, ValueError):
                setores_item = ["copa", "almox", "cozinha"]
            item["setores"] = [s for s in setores_item if s in ("copa", "almox", "cozinha")]
            try:
                blocos = json.loads(item.get("blocos_json") or "[]")
            except (TypeError, ValueError):
                blocos = []
            if not isinstance(blocos, list):
                blocos = []
            if not blocos and item.get("texto"):
                blocos = [{"tipo": "texto", "texto": item["texto"]}]
            if item.get("imagem_data"):
                blocos.append({"tipo": "imagem", "mime": item.get("imagem_tipo") or "image/jpeg",
                               "data": item["imagem_data"], "legenda": ""})
            item["blocos"] = blocos
            item.pop("blocos_json", None)
            item.pop("setores_json", None)
            if adm or perfil == "nutricionista" or setor_usuario in item["setores"]:
                visiveis.append(item)
        return {"orientacoes": visiveis}
    if (m, p) == ("GET", "/api/suplementos"):
        return {"suplementos": [dict(r) for r in c.execute(
            "SELECT id_suplemento,nome,modulo,emb_qtd,emb_un,kcal_100,ptn_100,lip_100,carb_100,sod_100,"
            "gramas_por_medida,rotulo_medida,dose_ref,unidade_dose_ref,volume_final_ref_ml "
            "FROM suplementos_catalogo WHERE ativo=1 ORDER BY nome")]}
    if (m, p) == ("GET", "/api/suplementos/estoque"):
        if not adm:
            raise Erro("Somente o administrador pode consultar a projeção de estoque dos suplementos.", 403)
        return resumo_estoque_suplementos(c, q.get("data") or hoje())
    if (m, p) == ("GET", "/api/oms/curvas"):
        if not staff:
            raise Erro("Somente a Nutrição e a Administração podem consultar as curvas OMS.", 403)
        return curvas_oms_mobile(str(q.get("sexo") or "").upper(), str(q.get("indicador") or ""))
    if (m, p) == ("GET", "/api/setores"):
        # Contas Copa são globais: o id_setor cadastrado não restringe a visualização nem a operação do mapa.
        # Nutricionista sem setor também vê todos; com setor, permanece limitado ao setor configurado.
        todos = adm or perfil == "copa" or (perfil == "nutricionista" and not u["id_setor"])
        sql = "SELECT s.id,s.nome,(SELECT COUNT(*) FROM leitos WHERE id_setor=s.id) leitos FROM setores s %s ORDER BY s.nome"
        return {"setores": [dict(r) for r in c.execute(sql % ("" if todos else "WHERE s.id=%d" % (u["id_setor"] or 0)))]}
    if (m, p) == ("GET", "/api/avisos"):
        return {"avisos": avisos_do_usuario(c, u)}
    if (m, p) == ("POST", "/api/avisos/lidos"):
        return marcar_lidos(c, u, b.get("ids", []))

    # Refeições individualizadas: o servidor resolve o paciente pelo mapa atual
    # e grava um identificador de ocupação imutável, nunca pelo leito isolado.
    if p == "/api/refeicoes/janelas":
        if m == "GET":
            refeicoes_operacionais.inicializar(db)
            return {"janelas": refeicoes_operacionais.listar_janelas(db)}
        if m == "POST":
            if not staff:
                raise Erro("Somente a nutrição e o administrador podem configurar horários.", 403)
            refeicoes_operacionais.inicializar(db)
            publico, ref = b.get("publico"), b.get("refeicao")
            if not b.get("inicio") and not b.get("fim"):
                return {"removida": _regra_refeicao(refeicoes_operacionais.remover_janela, db, publico, ref)}
            _regra_refeicao(refeicoes_operacionais.salvar_janela, db, publico, ref, b.get("inicio"), b.get("fim"))
            return {"ok": True}
    if p == "/api/refeicoes/precos":
        if m == "GET":
            if not staff:
                raise Erro("Os custos por porção são informação administrativa, restrita à Nutrição e à Administração.", 403)
            refeicoes_operacionais.inicializar(db)
            return {"precos": refeicoes_operacionais.listar_precos_refeicoes(db)}
        if m == "POST":
            if not staff:
                raise Erro("Somente a nutrição e o administrador podem configurar preços.", 403)
            refeicoes_operacionais.inicializar(db)
            publico, ref = b.get("publico"), b.get("refeicao")
            if b.get("valor_unitario") in (None, ""):
                return {"removido": _regra_refeicao(refeicoes_operacionais.remover_preco_refeicao, db, publico, ref)}
            _regra_refeicao(refeicoes_operacionais.salvar_preco_refeicao, db, publico, ref, b.get("valor_unitario"))
            return {"ok": True}
    if p == "/api/refeicoes/relatorio":
        if not staff:
            raise Erro("Os relatórios de produção e custos são restritos à Nutrição e à Administração.", 403)
        if m != "GET":
            raise Erro("Método não permitido.", 405)
        refeicoes_operacionais.inicializar(db)
        setor = None
        if q.get("setor") or perfil == "copa":
            setor = setor_alvo(c, u, q.get("setor"))
        inicio = dia_alvo(u, q.get("inicio") or q.get("data"))
        fim = dia_alvo(u, q.get("fim") or q.get("data"))
        if inicio > fim:
            raise Erro("A data inicial não pode ser posterior à data final.")
        registros = refeicoes_operacionais.listar_status_refeicoes_periodo(
            db, inicio, fim, setor=setor.get("nome") if setor else None,
            refeicao=q.get("refeicao"), status=q.get("status"),
        )
        resumo = refeicoes_operacionais.resumo_status_refeicoes_periodo(
            db, inicio, fim, setor=setor.get("nome") if setor else None,
            refeicao=q.get("refeicao"), status=q.get("status"),
        )
        # Mantém o relatório financeiro legado: custo é calculado apenas a partir
        # dos serviços efetivamente registrados, nunca a partir do status oral.
        servicos = refeicoes_operacionais.listar_refeicoes_servidas(db, inicio, fim)
        custos = refeicoes_operacionais.resumo_custos(db, inicio, fim)
        return {
            "inicio": inicio, "fim": fim, "setor": setor,
            "filtros": {"refeicao": q.get("refeicao"), "status": q.get("status")},
            "registros": registros, "resumo": resumo,
            "servicos": servicos, "custos": custos,
        }
    if p == "/api/refeicoes/status":
        if perfil not in ("admin", "nutricionista", "copa"):
            raise Erro("Sem permissão.", 403)
        refeicoes_operacionais.inicializar(db)
        s = setor_alvo(c, u, q.get("setor") or b.get("setor"))
        d = dia_alvo(u, q.get("data") or b.get("data"))
        if m == "GET":
            pacientes = []
            for linha in linhas_mapa(c, s["id"], d):
                id_paciente = str(linha.get("id_paciente") or "").strip()
                if not linha.get("ocupado") or not id_paciente:
                    continue
                via_atual = str(linha.get("via") or "").casefold()
                if "oral" not in via_atual:
                    continue
                permanencias = refeicoes_operacionais.listar_permanencias_paciente(db, id_paciente)
                registros_dia = refeicoes_operacionais.listar_status_refeicoes_paciente_data(db, id_paciente, d)
                permanencia_na_data = next(
                    (x for x in permanencias
                     if str(x.get("inicio_em") or "")[:10] <= d
                     and (not x.get("fim_em") or str(x["fim_em"])[:10] >= d)),
                    None,
                )
                id_episodio = (
                    registros_dia[0]["id_episodio"] if registros_dia else
                    permanencia_na_data["id_episodio"] if permanencia_na_data else
                    f"patient:{id_paciente}:{d}"
                )
                refeicoes_paciente = refeicoes_operacionais.listar_status_refeicoes_paciente(
                    db, id_paciente, d, id_episodio
                )
                if perfil == "copa":
                    # O setor da Copa consulta apenas a situação da oferta/consumo.
                    # Campos clínicos de percentual e observação não fazem parte
                    # das atribuições desse perfil e não devem sair pela API.
                    refeicoes_paciente = [
                        {k: v for k, v in registro.items()
                         if k not in ("consumo_percentual", "observacao")}
                        for registro in refeicoes_paciente
                    ]
                pacientes.append({
                    "id_paciente": id_paciente, "id_episodio": id_episodio,
                    "nome": linha.get("nome"), "leito": linha.get("codigo"), "via": linha.get("via"),
                    "refeicoes": refeicoes_paciente,
                    "permanencia": refeicoes_operacionais.obter_permanencia_paciente(
                        db, id_paciente, id_episodio
                    ),
                })
            return {"data": d, "setor": s, "pacientes": pacientes}
        if m == "POST":
            if perfil == "copa" and (
                b.get("consumo_percentual") not in (None, "") or
                str(b.get("observacao") or "").strip()
            ):
                raise Erro("A Copa registra somente a situação da refeição. Percentual de consumo e observações são exclusivos da Nutrição e Administração.", 403)
            id_paciente = str(b.get("id_paciente") or "").strip()
            id_episodio = str(b.get("id_episodio") or "").strip()
            linha = next((x for x in linhas_mapa(c, s["id"], d)
                          if str(x.get("id_paciente") or "") == id_paciente and x.get("ocupado")), None)
            permanencias = refeicoes_operacionais.listar_permanencias_paciente(db, id_paciente)
            registros_dia = refeicoes_operacionais.listar_status_refeicoes_paciente_data(db, id_paciente, d)
            permanencia_na_data = next(
                (x for x in permanencias
                 if str(x.get("inicio_em") or "")[:10] <= d
                 and (not x.get("fim_em") or str(x["fim_em"])[:10] >= d)),
                None,
            )
            episodio_esperado = (
                registros_dia[0]["id_episodio"] if registros_dia else
                permanencia_na_data["id_episodio"] if permanencia_na_data else
                f"patient:{id_paciente}:{d}"
            )
            if not id_paciente or not linha or id_episodio != episodio_esperado:
                raise Erro("O paciente ou episódio não corresponde ao vínculo estável deste registro do mapa.")
            if "oral" not in str(linha.get("via") or "").casefold():
                raise Erro("O registro diário só se aplica a pacientes com via oral.")
            resultado = _regra_refeicao(
                refeicoes_operacionais.salvar_status_refeicao_paciente, db,
                id_paciente=id_paciente, id_episodio=id_episodio,
                data_refeicao=d, refeicao=b.get("refeicao"), status=b.get("status"),
                nome_paciente=linha.get("nome") or "", leito=linha.get("codigo"),
                setor=s.get("nome"), ofertada=b.get("ofertada"),
                consumo_percentual=b.get("consumo_percentual"),
                observacao=b.get("observacao"), usuario_registro=u["nome"],
            )
            return {"ok": True, "refeicao": resultado}
    if p == "/api/refeicoes/permanencia":
        if perfil not in ("admin", "nutricionista", "copa"):
            raise Erro("Sem permissão.", 403)
        refeicoes_operacionais.inicializar(db)
        s = setor_alvo(c, u, q.get("setor") or b.get("setor"))
        d = dia_alvo(u, q.get("data") or b.get("data"))
        id_paciente = str(q.get("id_paciente") or b.get("id_paciente") or "").strip()
        id_episodio = str(q.get("id_episodio") or b.get("id_episodio") or "").strip()
        linha = next((x for x in linhas_mapa(c, s["id"], d)
                      if str(x.get("id_paciente") or "") == id_paciente and x.get("ocupado")), None)
        permanencias = refeicoes_operacionais.listar_permanencias_paciente(db, id_paciente)
        registros_dia = refeicoes_operacionais.listar_status_refeicoes_paciente_data(db, id_paciente, d)
        permanencia_na_data = next(
            (x for x in permanencias
             if str(x.get("inicio_em") or "")[:10] <= d
             and (not x.get("fim_em") or str(x["fim_em"])[:10] >= d)),
            None,
        )
        episodio_esperado = (
            registros_dia[0]["id_episodio"] if registros_dia else
            permanencia_na_data["id_episodio"] if permanencia_na_data else
            f"patient:{id_paciente}:{d}"
        )
        if not linha or id_episodio != episodio_esperado:
            raise Erro("O paciente ou episódio não corresponde ao vínculo estável deste registro do mapa.")
        if m == "GET":
            return {"permanencia": refeicoes_operacionais.obter_permanencia_paciente(
                db, id_paciente, id_episodio
            )}
        if m == "POST":
            if not staff:
                raise Erro("Somente a nutrição e o administrador podem definir admissão e alta.", 403)
            permanencia = _regra_refeicao(
                refeicoes_operacionais.salvar_permanencia_paciente, db,
                id_paciente=id_paciente, id_episodio=id_episodio,
                inicio_em=b.get("inicio_em"), fim_em=b.get("fim_em"),
                nome_paciente=linha.get("nome") or "", setor=s.get("nome"),
                usuario_registro=u["nome"],
            )
            return {"ok": True, "permanencia": permanencia}
    if p == "/api/refeicoes/servicos":
        if perfil not in ("admin", "nutricionista", "copa"):
            raise Erro("Sem permissão.", 403)
        refeicoes_operacionais.inicializar(db)
        if m == "GET":
            s = setor_alvo(c, u, q.get("setor"))
            d = dia_alvo(u, q.get("data"))
            pacientes = []
            for l in linhas_mapa(c, s["id"], d):
                if (l.get("ocupado") and l.get("nome") and l.get("id_ocupacao")
                        and (perfil != "copa" or str(l.get("via") or "").strip().casefold() == "oral")):
                    pacientes.append({"id_leito": l["id_leito"], "leito": l["codigo"],
                                      "id_paciente": l["id_ocupacao"], "nome": l["nome"]})
            ids = {x["id_paciente"] for x in pacientes}
            autorizacoes = [a for a in refeicoes_operacionais.listar_autorizacoes_acompanhante(db, situacao="ativa")
                            if a["id_paciente"] in ids]
            return {"data": d, "setor": s, "pacientes": pacientes,
                    "autorizacoes": autorizacoes if staff else [],
                    "janelas": refeicoes_operacionais.listar_janelas(db) if staff else [],
                    "precos": refeicoes_operacionais.listar_precos_refeicoes(db) if staff else []}
        if m == "POST":
            s = setor_alvo(c, u, b.get("setor"))
            d = dia_alvo(u, b.get("data"))
            publico = b.get("publico")
            ref = b.get("refeicao")
            if publico not in ("paciente", "funcionario", "acompanhante"):
                raise Erro("Público inválido.")
            if perfil == "copa" and publico == "funcionario":
                raise Erro("O registro de refeições de funcionários é uma atribuição administrativa, não da Copa.", 403)
            if perfil == "copa" and str(b.get("observacao") or "").strip():
                raise Erro("A Copa não registra observações clínicas pelo serviço legado.", 403)
            instante = b.get("servido_em") or agora()
            try:
                instante_dt = datetime.fromisoformat(str(instante).replace("Z", "+00:00"))
                instante_dt = instante_dt.replace(tzinfo=TZ) if instante_dt.tzinfo is None else instante_dt.astimezone(TZ)
            except ValueError:
                raise Erro("Data e hora do serviço inválidas.")
            if not staff and instante_dt.date() > agora_dt().date():
                raise Erro("A Copa não pode registrar refeições com data futura.", 403)
            d = instante_dt.date().isoformat()
            preco = None if perfil == "copa" else b.get("valor_unitario")
            if preco in (None, "") and perfil != "copa":
                cadastrado = next((x for x in refeicoes_operacionais.listar_precos_refeicoes(db, publico)
                                   if x["refeicao"] == ref), None)
                if not cadastrado:
                    raise Erro("Cadastre o custo por porção desta refeição para este público nas Configurações.")
                preco = cadastrado["valor_unitario"]
            dados = {"servido_em": instante_dt.isoformat(timespec="seconds"), "refeicao": ref, "publico": publico,
                     "destinatario_nome": b.get("destinatario_nome") or "",
                     "quantidade": b.get("quantidade", 1), "unidade": b.get("unidade", "porcao"),
                     "valor_unitario": preco, "destinatario_id": b.get("destinatario_id"),
                     "usuario_registro": u["nome"], "observacao": b.get("observacao")}
            if publico in ("paciente", "acompanhante"):
                lid = int(b.get("id_leito") or 0)
                paciente_atual = next((x for x in linhas_mapa(c, s["id"], d)
                                       if int(x["id_leito"]) == lid), None)
                historicos = c.execute(
                    "SELECT atualizado_em,antes_json FROM mapa_historico WHERE data=? AND id_leito=? ORDER BY atualizado_em DESC",
                    (d, lid)).fetchall()
                estado = paciente_atual
                for evento in historicos:
                    try:
                        instante_mudanca = datetime.fromisoformat(str(evento["atualizado_em"]).replace("Z", "+00:00"))
                        instante_mudanca = instante_mudanca.replace(tzinfo=TZ) if instante_mudanca.tzinfo is None else instante_mudanca.astimezone(TZ)
                    except ValueError:
                        continue
                    if instante_mudanca > instante_dt:
                        estado = json.loads(evento["antes_json"]) if evento["antes_json"] else None
                id_informado = str(b.get("id_paciente") or "")
                if (not estado or not estado.get("ocupado") or not estado.get("id_ocupacao")
                        or not id_informado or str(estado.get("id_ocupacao")) != id_informado):
                    raise Erro("O paciente informado não corresponde à ocupação do leito no horário da refeição.")
                nome_snapshot = str(estado.get("nome") or b.get("nome_paciente") or "")
                leito_snapshot = str((estado.get("codigo") if estado else None)
                                     or b.get("leito") or (paciente_atual or {}).get("codigo") or "")
                destinatario = ("Acompanhante(s) de " + nome_snapshot
                                if publico == "acompanhante" else nome_snapshot)
                dados.update(id_paciente=id_informado, nome_paciente=nome_snapshot,
                             leito=leito_snapshot, destinatario_nome=destinatario)
            if publico == "acompanhante":
                dados["id_autorizacao_acompanhante"] = b.get("id_autorizacao_acompanhante")
            rid = _regra_refeicao(refeicoes_operacionais.registrar_refeicao_servida, db, **dados)
            return {"ok": True, "id_servico": rid}
    if p == "/api/refeicoes/autorizacoes":
        if perfil not in ("admin", "nutricionista", "copa"):
            raise Erro("Sem permissão.", 403)
        refeicoes_operacionais.inicializar(db)
        if m == "GET":
            situacao = q.get("situacao")
            if q.get("todos") == "1":
                if not adm:
                    raise Erro("A consulta global de autorizações exige perfil Administrador.", 403)
                return {"autorizacoes": refeicoes_operacionais.listar_autorizacoes_acompanhante(
                    db, situacao=situacao
                )}
            s = setor_alvo(c, u, q.get("setor"))
            d = dia_alvo(u, q.get("data"))
            ids = {x["id_ocupacao"] for x in linhas_mapa(c, s["id"], d)
                   if x.get("ocupado") and x.get("id_ocupacao")}
            return {"autorizacoes": [a for a in refeicoes_operacionais.listar_autorizacoes_acompanhante(
                db, situacao=situacao
            ) if a["id_paciente"] in ids]}
        if m == "POST":
            if not staff:
                raise Erro("Somente a nutrição e o administrador podem autorizar refeições de acompanhantes.", 403)
            s = setor_alvo(c, u, b.get("setor"))
            d = dia_alvo(u, b.get("data"))
            lid = int(b.get("id_leito") or 0)
            paciente = next((x for x in linhas_mapa(c, s["id"], d)
                             if int(x["id_leito"]) == lid and x.get("ocupado") and x.get("id_ocupacao")), None)
            if not paciente:
                raise Erro("O leito não possui paciente ativo para vincular a autorização.")
            aid = _regra_refeicao(refeicoes_operacionais.salvar_autorizacao_acompanhante,
                db, id_paciente=paciente["id_ocupacao"], nome_paciente=paciente["nome"],
                leito=paciente["codigo"], quantidade=b.get("quantidade"),
                refeicoes=b.get("refeicoes"), justificativa=b.get("justificativa"),
                autorizado_por=b.get("responsavel_autorizacao") or u["nome"],
                registrado_por=u["nome"], inicio_vigencia=b.get("inicio_vigencia") or agora(),
                fim_vigencia=b.get("fim_vigencia"))
            return {"ok": True, "id_autorizacao": aid}
    if p.startswith("/api/refeicoes/autorizacoes/") and m == "POST":
        if not staff:
            raise Erro("Somente a nutrição e o administrador podem encerrar autorizações.", 403)
        refeicoes_operacionais.inicializar(db)
        aid = int(p.rsplit("/", 1)[1])
        situacao = b.get("situacao", "encerrada")
        if not _regra_refeicao(refeicoes_operacionais.encerrar_autorizacao_acompanhante, db, aid, situacao):
            raise Erro("Autorização não encontrada ou já encerrada.", 404)
        return {"ok": True, "situacao": situacao}
    if p == "/api/refeicoes/relatorio" and m == "GET":
        if not staff:
            raise Erro("Somente a nutrição e o administrador podem consultar custos.", 403)
        refeicoes_operacionais.inicializar(db)
        inicio = q.get("inicio") or hoje()
        fim = q.get("fim") or inicio
        try:
            date.fromisoformat(inicio); date.fromisoformat(fim)
        except ValueError:
            raise Erro("Informe datas válidas no formato AAAA-MM-DD.")
        if fim < inicio:
            raise Erro("A data final não pode ser anterior à inicial.")
        return {"inicio": inicio, "fim": fim,
                "custos": refeicoes_operacionais.resumo_custos(db, inicio, fim),
                "servicos": refeicoes_operacionais.listar_refeicoes_servidas(db, inicio, fim)}
    if p in ("/api/mapa", "/api/refeicoes"):
        if perfil not in ("admin", "nutricionista", "copa"):
            raise Erro("Sem permissão.", 403)
        mapa = p == "/api/mapa"
        if not mapa and perfil == "copa":
            raise Erro("A contagem agregada de refeições é exclusiva da Nutrição e Administração. A Copa registra apenas a situação diária por paciente.", 403)
        if m == "GET" and perfil == "copa" and q.get("setor"):
            s = c.execute("SELECT * FROM setores WHERE id=?", (int(q.get("setor")),)).fetchone()
            if not s:
                raise Erro("Setor não encontrado.", 404)
            s = dict(s)
            d = hoje()
            lin = linhas_mapa(c, s["id"], d, staff) if mapa else linhas_refeicoes(c, s["id"], d)
            if mapa and perfil == "copa":
                campos_visita_copa = {"alergias_intolerancias", "itu", "caracteristicas_copa_json"}
                for linha in lin:
                    for campo in ("sexo", "cor", "diagnostico"):
                        linha[campo] = ""
                    visita_copa = linha.get("visita") if isinstance(linha.get("visita"), dict) else {}
                    linha["visita"] = {campo: valor for campo, valor in visita_copa.items()
                                       if campo in campos_visita_copa}
                    linha["visita_json"] = json.dumps(linha["visita"], ensure_ascii=False)
            return {"data": d, "setor": s, "linhas": lin,
                    "pendentes": pendentes(c, "mapa" if mapa else "refeicao", d),
                    "propostas": propostas_pendentes_mapa(c, s["id"], d) if mapa else []}
        s, d = setor_alvo(c, u, q.get("setor") or b.get("setor")), dia_alvo(u, q.get("data") or b.get("data"))
        if m == "GET":
            lin = linhas_mapa(c, s["id"], d, staff) if mapa else linhas_refeicoes(c, s["id"], d)
            if mapa and perfil == "copa":
                # O mapa da Copa recebe apenas o necessário para a oferta e a
                # distribuição. Dados clínicos completos permanecem restritos à Nutrição.
                campos_visita_copa = {"alergias_intolerancias", "itu", "caracteristicas_copa_json"}
                for linha in lin:
                    for campo in ("sexo", "cor", "diagnostico"):
                        linha[campo] = ""
                    visita_copa = linha.get("visita") if isinstance(linha.get("visita"), dict) else {}
                    linha["visita"] = {
                        campo: valor for campo, valor in visita_copa.items()
                        if campo in campos_visita_copa
                    }
                    linha["visita_json"] = json.dumps(linha["visita"], ensure_ascii=False)
            return {"data": d, "setor": s, "linhas": lin,
                    "pendentes": pendentes(c, "mapa" if mapa else "refeicao", d),
                    "propostas": propostas_pendentes_mapa(c, s["id"], d) if mapa else []}
        return (post_mapa if mapa else post_refeicoes)(c, u, s, d, b.get("linhas", []), bool(b.get("completo"))) if mapa else post_refeicoes(c, u, s, d, b.get("linhas", []))
    if m == "POST" and p.startswith("/api/almox/itens/"):
        if perfil not in ("admin", "estoque_almox"):
            raise Erro("Somente o almoxarifado pode classificar os produtos e atualizar a validade.", 403)
        iid = int(p.rsplit("/", 1)[1])
        if not c.execute("SELECT 1 FROM itens WHERE id=?", (iid,)).fetchone():
            raise Erro("Item não encontrado.", 404)
        categoria = str(b.get("categoria") or "Gêneros alimentícios").strip()
        categorias = ("Gêneros alimentícios", "Grãos e cereais", "Hortifrúti", "Carnes e proteínas", "Laticínios", "Temperos e condimentos", "Dietas enterais", "Suplementos", "Materiais", "Limpeza", "Outros")
        if categoria not in categorias:
            raise Erro("Selecione uma categoria válida.")
        validade = str(b.get("validade") or "").strip() or None
        if validade:
            validade = dia_valido(validade)
        c.execute("UPDATE itens SET categoria=?,validade=? WHERE id=?", (categoria, validade, iid))
        return {"ok": True}
    if (m, p) == ("POST", "/api/estoque/saida"):
        est = estoque_alvo(u, b.get("estoque"))
        iid = int(b.get("id_item") or 0)
        quantidade = num(b.get("qtd"), "quantidade")
        if quantidade <= 0:
            raise Erro("A quantidade de saída precisa ser maior que zero.")
        item = c.execute("SELECT * FROM itens WHERE id=? AND ativo=1", (iid,)).fetchone()
        if not item:
            raise Erro("Item não encontrado ou inativo.", 404)
        d = dia_alvo(u, b.get("data") or hoje())
        disponivel = saldo(c, est, iid, d)
        if quantidade > disponivel:
            raise Erro("A saída solicitada (%g) é maior que o saldo disponível (%g)." % (quantidade, disponivel), 409)
        novo_saldo = max(0.0, disponivel - quantidade)
        mover(c, u, est, iid, novo_saldo, d)
        preco = item["preco_unitario"]
        custo = quantidade * float(preco) if preco is not None else None
        observacao = str(b.get("observacao") or "").strip()[:1000] or "Saída para consumo/uso interno"
        c.execute(
            """INSERT INTO movimentos
               (data,hora,origem,destino,id_item,qtd,por_usuario,divergente,
                preco_unitario_snapshot,custo_snapshot,observacao)
               VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (d, agora(), est, "consumo", iid, quantidade, u["id"], 0,
             preco, custo, observacao),
        )
        return {"ok": True, "saldo": novo_saldo}
    if p == "/api/estoque":
        est, d = estoque_alvo(u, q.get("estoque") or b.get("estoque")), dia_alvo(u, q.get("data") or b.get("data"))
        if m == "GET":
            origens = {o: {l["id_item"]: l["qtd"] for l in linhas_estoque(c, o, d)} for o in ORIGENS[est] if o != "externo"}
            return {"data": d, "estoque": est, "origens": ORIGENS[est], "saldos_origem": origens,
                    "linhas": linhas_estoque(c, est, d), "pendentes": pendentes(c, "estoque", d)}
        return post_estoque(c, u, est, d, b.get("linhas", []))
    if (m, p) == ("POST", "/api/estoque/reposicao"):
        return post_reposicao(c, u, estoque_alvo(u, b.get("estoque")), b)
    if p == "/api/estoque/itens" or p.startswith("/api/estoque/itens/"):
        if perfil not in ("admin", "nutricionista", "estoque_almox"):
            raise Erro("O cadastro de itens é restrito à Administração, Nutrição e Almoxarifado.", 403)
        p = p.replace("/api/estoque/itens", "/api/admin/itens", 1)
    if p.startswith("/api/nutri/"):  # nutricionista e administrador
        if not staff:
            raise Erro("Somente a nutrição e o administrador.", 403)
        if (m, p) == ("GET", "/api/nutri/painel"):
            return painel(c, u, dia_alvo(u, q.get("data")))
        if (m, p) == ("GET", "/api/nutri/correcoes"):
            return {"correcoes": lista_correcoes(c, q.get("status", "pendente"), u)}
        if m == "POST" and p.startswith("/api/nutri/correcoes/"):
            return decidir(c, u, int(p.rsplit("/", 1)[1]), b.get("acao"))
        if (m, p) == ("POST", "/api/nutri/publicar"):
            return publicar(c, u, setor_alvo(c, u, b.get("setor")), dia_alvo(u, b.get("data")), b.get("texto"))
        if (m, p) == ("POST", "/api/nutri/avisos"):
            return novo_aviso(c, u, b)
        if (m, p) == ("POST", "/api/nutri/janelas"):
            return definir_janela(c, setor_alvo(c, u, b.get("setor")), b)
    if p.startswith("/api/admin/"):
        if not adm and not (p.startswith("/api/admin/itens") and perfil in ("nutricionista", "estoque_almox")):
            raise Erro("Somente o administrador ou um perfil autorizado de estoque.", 403)
        if m == "POST" and p == "/api/admin/desktop/suplementos/sincronizar":
            return sincronizar_catalogo_suplementos_desktop(c, u, b)
        if m == "POST" and p == "/api/admin/desktop/mapa/sincronizar":
            data_alvo = dia_alvo(u, b.get("data"))
            return sincronizar_mapa_desktop(
                c, u, b.get("setor"), data_alvo, b.get("linhas"), b.get("texto")
            )
        if (m == "POST" and p == "/api/admin/orientacoes/imagem"):
            oid = b.get("id")
            tipo = str(b.get("tipo") or "").lower().strip()
            dados = str(b.get("imagem_data") or "").strip()
            if not oid or tipo not in ("image/jpeg", "image/png", "image/webp"):
                raise Erro("Selecione uma imagem JPEG, PNG ou WebP válida.")
            if not dados or len(dados) > 650_000:
                raise Erro("A imagem está vazia ou excede o limite permitido.")
            try:
                bruto = base64.b64decode(dados, validate=True)
            except (binascii.Error, ValueError):
                raise Erro("Arquivo de imagem inválido.")
            if not bruto or len(bruto) > 480_000:
                raise Erro("A imagem deve ter no máximo 480 KB após a compressão.")
            assinaturas = {
                "image/jpeg": bruto.startswith(b"\xff\xd8\xff"),
                "image/png": bruto.startswith(b"\x89PNG\r\n\x1a\n"),
                "image/webp": len(bruto) >= 12 and bruto[:4] == b"RIFF" and bruto[8:12] == b"WEBP",
            }
            if not assinaturas[tipo]:
                raise Erro("O conteúdo do arquivo não corresponde ao formato informado.")
            cur = c.execute("UPDATE orientacoes SET imagem_data=?,imagem_tipo=?,atualizado_por=?,atualizado_em=? WHERE id=?",
                            (dados, tipo, u["id"], agora(), int(oid)))
            if not cur.rowcount:
                raise Erro("Tópico não encontrado.", 404)
            return {"ok": True}
        if (m, p) == ("POST", "/api/admin/orientacoes"):
            titulo = str(b.get("titulo", "")).strip()
            texto = str(b.get("texto", "")).strip()
            if not titulo or len(titulo) > 120:
                raise Erro("Informe um título com até 120 caracteres.")
            blocos_recebidos = b.get("blocos")
            if blocos_recebidos is None:
                blocos = [{"tipo": "texto", "texto": texto}] if texto else []
            else:
                if not isinstance(blocos_recebidos, list) or len(blocos_recebidos) > 20:
                    raise Erro("A orientação deve ter até 20 blocos ordenados.")
                blocos, bytes_imagens, total_texto = [], 0, 0
                for bloco in blocos_recebidos:
                    if not isinstance(bloco, dict):
                        raise Erro("Bloco de orientação inválido.")
                    tipo_bloco = str(bloco.get("tipo") or "").lower().strip()
                    if tipo_bloco == "texto":
                        conteudo = str(bloco.get("texto") or "").strip()
                        if not conteudo or len(conteudo) > 8000:
                            raise Erro("Cada bloco de texto deve conter até 8.000 caracteres.")
                        total_texto += len(conteudo)
                        if total_texto > 24000:
                            raise Erro("O texto total da orientação excede 24.000 caracteres.")
                        blocos.append({"tipo": "texto", "texto": conteudo})
                    elif tipo_bloco == "imagem":
                        mime = str(bloco.get("mime") or "").lower().strip()
                        legenda = str(bloco.get("legenda") or "").strip()[:240]
                        arquivo_padrao = str(bloco.get("arquivo") or "").strip()
                        if arquivo_padrao:
                            metadados = ORIENTACAO_ASSETS.get(arquivo_padrao)
                            if not metadados or mime not in ("", "image/png"):
                                raise Erro("A imagem local não pertence ao catálogo de ilustrações do NutriLab.")
                            blocos.append({
                                "tipo": "imagem", "arquivo": arquivo_padrao,
                                "mime": "image/png", "legenda": legenda,
                            })
                            continue
                        dados = str(bloco.get("data") or "").strip()
                        if mime not in ("image/jpeg", "image/png", "image/webp") or not dados or len(dados) > 650000:
                            raise Erro("Bloco de imagem inválido ou acima do limite permitido.")
                        try:
                            bruto = base64.b64decode(dados, validate=True)
                        except (binascii.Error, ValueError):
                            raise Erro("Conteúdo de imagem inválido.")
                        assinaturas = {
                            "image/jpeg": bruto.startswith(bytes.fromhex("FFD8FF")),
                            "image/png": bruto.startswith(bytes.fromhex("89504E470D0A1A0A")),
                            "image/webp": len(bruto) >= 12 and bruto[:4] == b"RIFF" and bruto[8:12] == b"WEBP",
                        }
                        if not bruto or len(bruto) > 480000 or not assinaturas[mime]:
                            raise Erro("A imagem deve ser JPEG, PNG ou WebP válido e ter até 480 KB.")
                        bytes_imagens += len(bruto)
                        if bytes_imagens > 1500000:
                            raise Erro("As imagens da orientação excedem 1,5 MB no total.")
                        blocos.append({"tipo": "imagem", "mime": mime, "data": dados, "legenda": legenda})
                    else:
                        raise Erro("Tipo de bloco inválido. Use texto ou imagem.")
                if not texto:
                    texto = "\n\n".join(x["texto"] for x in blocos if x["tipo"] == "texto")
            if not blocos:
                raise Erro("Adicione pelo menos um bloco de texto ou imagem.")
            blocos_json = json.dumps(blocos, ensure_ascii=False)
            setores_validos = {"copa", "almox", "cozinha"}
            setores_recebidos = b.get("setores")
            if setores_recebidos is None:
                if b.get("id") not in (None, ""):
                    existente = c.execute("SELECT setores_json FROM orientacoes WHERE id=?", (int(b["id"]),)).fetchone()
                    setores = json.loads(existente["setores_json"] or '["copa","almox","cozinha"]') if existente else []
                else:
                    setores = ["copa", "almox", "cozinha"]
            else:
                if not isinstance(setores_recebidos, list):
                    raise Erro("Selecione pelo menos um setor.")
                setores = list(dict.fromkeys(str(s).strip().lower() for s in setores_recebidos))
            if not setores or any(s not in setores_validos for s in setores):
                raise Erro("Selecione pelo menos um setor válido: Copa, Almoxarifado ou Cozinha.")
            setores_json = json.dumps(setores, ensure_ascii=False)
            if b.get("id") not in (None, ""):
                oid = int(b["id"])
                if blocos_recebidos is None:
                    cur = c.execute(
                        "UPDATE orientacoes SET titulo=?,texto=?,setores_json=?,blocos_json=?,atualizado_por=?,atualizado_em=? WHERE id=?",
                        (titulo, texto, setores_json, blocos_json, u["id"], agora(), oid),
                    )
                else:
                    # O editor recebe imagens legadas como blocos via GET. Ao salvar,
                    # esses blocos passam a ser a fonte única para evitar duplicação.
                    cur = c.execute(
                        "UPDATE orientacoes SET titulo=?,texto=?,setores_json=?,blocos_json=?,imagem_data=NULL,imagem_tipo=NULL,atualizado_por=?,atualizado_em=? WHERE id=?",
                        (titulo, texto, setores_json, blocos_json, u["id"], agora(), oid),
                    )
                if not cur.rowcount:
                    raise Erro("Tópico não encontrado.", 404)
            else:
                ordem = c.execute("SELECT COALESCE(MAX(ordem),0)+10 FROM orientacoes").fetchone()[0]
                slug = "extra-" + secrets.token_hex(8)
                cur = c.execute("INSERT INTO orientacoes(slug,titulo,texto,ordem,atualizado_por,atualizado_em,setores_json,blocos_json) VALUES(?,?,?,?,?,?,?,?)",
                                (slug, titulo, texto, ordem, u["id"], agora(), setores_json, blocos_json))
                oid = cur.lastrowid
            return {"ok": True, "id": oid}
        if (m == "GET" and p == "/api/admin/mapa/atividade"):
            periodo = str(q.get("periodo") or "mes")
            ano = int(q.get("ano") or hoje()[:4])
            if not 2000 <= ano <= 2100:
                raise Erro("Ano inválido.")
            if periodo == "mes":
                mes = int(q.get("mes") or hoje()[5:7])
                if not 1 <= mes <= 12:
                    raise Erro("Mês inválido.")
                chave = "%04d-%02d" % (ano, mes)
                filtro = "substr(atualizado_em,1,7)=?"
            elif periodo == "ano":
                chave = "%04d" % ano
                filtro = "substr(atualizado_em,1,4)=?"
            else:
                raise Erro("Período inválido.")
            ranking = [dict(r) for r in c.execute(
                "SELECT por_usuario id_usuario,por_nome nome,por_perfil perfil,COUNT(*) atualizacoes,"
                "COUNT(DISTINCT data) dias_ativos,COUNT(DISTINCT id_setor) setores "
                "FROM mapa_historico WHERE por_perfil='copa' AND " + filtro +
                " GROUP BY por_usuario,por_nome,por_perfil ORDER BY atualizacoes DESC,nome COLLATE NOCASE",
                (chave,))]
            return {"periodo": periodo, "chave": chave, "ranking": ranking,
                    "total": sum(x["atualizacoes"] for x in ranking)}
        if (m, p) == ("GET", "/api/admin/exportar"):
            return exportar(c, dia_alvo(u, q.get("data")))
        if (m, p) == ("GET", "/api/admin/movimentos/transferencias"):
            if not adm:
                raise Erro("Apenas administradores podem consultar transferências.", 403)
            inicio = dia_valido(q.get("inicio") or "2000-01-01")
            fim = dia_valido(q.get("fim") or hoje())
            if fim < inicio:
                raise Erro("A data final não pode ser anterior à inicial.")
            try:
                limite = int(q.get("limite") or 1000)
                offset = int(q.get("offset") or 0)
            except (TypeError, ValueError):
                raise Erro("Parâmetros de paginação inválidos.") from None
            if not 1 <= limite <= 1000 or offset < 0:
                raise Erro("A paginação deve usar limite entre 1 e 1000 e offset não negativo.")
            colunas = {r[1] for r in c.execute("PRAGMA table_info(movimentos)")}
            obrigatorias = {"id", "data", "hora", "origem", "destino", "id_item", "qtd"}
            if not obrigatorias.issubset(colunas):
                raise Erro("O histórico de transferências está incompleto.", 500)
            por_usuario = "m.por_usuario" if "por_usuario" in colunas else "NULL"
            divergente = "m.divergente" if "divergente" in colunas else "0"
            preco_snapshot = (
                "m.preco_unitario_snapshot"
                if "preco_unitario_snapshot" in colunas else "NULL"
            )
            custo_snapshot = (
                "m.custo_snapshot" if "custo_snapshot" in colunas else "NULL"
            )
            observacao = "m.observacao" if "observacao" in colunas else "NULL"
            total = int(c.execute(
                "SELECT COUNT(*) FROM movimentos WHERE data BETWEEN ? AND ?",
                (inicio, fim),
            ).fetchone()[0])
            linhas = [dict(r) for r in c.execute(
                """SELECT m.data,m.id,m.hora,m.origem,m.destino,m.id_item,m.qtd,
                          %s AS divergente,%s AS por_usuario,
                          %s AS preco_unitario_snapshot,%s AS custo_snapshot,
                          %s AS observacao,i.nome AS item,i.unidade,
                          i.preco_unitario AS preco_atual
                   FROM movimentos m
                   LEFT JOIN itens i ON i.id=m.id_item
                   WHERE m.data BETWEEN ? AND ?
                   ORDER BY m.data,m.hora,m.id LIMIT ? OFFSET ?"""
                % (divergente, por_usuario, preco_snapshot, custo_snapshot, observacao),
                (inicio, fim, limite, offset),
            )]
            return {
                "movimentos": linhas,
                "inicio": inicio,
                "fim": fim,
                "total": total,
                "mais": offset + len(linhas) < total,
            }
        if (m == "POST" and p == "/api/admin/almox/movimentos/sincronizar"):
            return sincronizar_movimento_almox_desktop(c, u, b)
        if (m == "GET" and p == "/api/admin/almox/movimentos"):
            inicio = dia_valido(q.get("inicio") or "2000-01-01")
            fim = dia_valido(q.get("fim") or hoje())
            if fim < inicio:
                raise Erro("A data final não pode ser anterior à inicial.")
            item_id = q.get("id_item")
            parametros = [inicio, fim]
            filtro_item = ""
            if item_id not in (None, ""):
                try:
                    parametros.append(int(item_id))
                except (TypeError, ValueError):
                    raise Erro("ID do item inválido.") from None
                filtro_item = " AND m.id_item=?"
            try:
                limite = int(q.get("limite") or 500)
            except (TypeError, ValueError):
                raise Erro("Limite de movimentos inválido.") from None
            if not 1 <= limite <= 1000:
                raise Erro("O limite deve estar entre 1 e 1000.")
            movimentos = [dict(r) for r in c.execute(
                """SELECT m.id,m.id_movimento_desktop,m.id_item,
                          i.nome AS item,i.unidade,m.data,m.hora,m.operacao,m.motivo,
                          m.quantidade,m.valor_unitario,m.valor_total,m.refeicao,
                          m.observacao,m.responsavel,m.id_estorno_de_desktop,
                          m.saldo_antes,m.saldo_depois,m.aplicado_em,
                          m.por_usuario,m.recebido_em
                   FROM almox_movimentos_desktop m
                   JOIN itens i ON i.id=m.id_item
                   WHERE m.data BETWEEN ? AND ?""" + filtro_item +
                " ORDER BY m.data DESC,m.hora DESC,m.id LIMIT ?",
                parametros + [limite],
            )]
            return {"movimentos": movimentos, "inicio": inicio, "fim": fim}
        if (m, p) == ("GET", "/api/admin/almox/catalogo"):
            itens = [dict(r) for r in c.execute(
                """SELECT i.id AS id_item,i.nome,i.unidade,i.preco_unitario,
                          i.embalagem_qtd,i.embalagem_un,i.tbca_id,i.categoria,
                          i.validade,i.ativo,
                          (SELECT e.qtd FROM estoque_dia e
                           WHERE e.id_item=i.id AND e.estoque='almox'
                           ORDER BY e.data DESC,e.rowid DESC LIMIT 1) AS qtd_almox,
                          (SELECT e.data FROM estoque_dia e
                           WHERE e.id_item=i.id AND e.estoque='almox'
                           ORDER BY e.data DESC,e.rowid DESC LIMIT 1) AS data_almox,
                          (SELECT e.atualizado_em FROM estoque_dia e
                           WHERE e.id_item=i.id AND e.estoque='almox'
                           ORDER BY e.data DESC,e.rowid DESC LIMIT 1) AS atualizado_em_almox
                   FROM itens i
                   ORDER BY CASE WHEN i.validade IS NULL OR i.validade='' THEN 1 ELSE 0 END,
                            i.validade,i.categoria COLLATE NOCASE,i.nome COLLATE NOCASE"""
            )]
            return {"itens": itens, "estoque": "almox"}
        if (m == "POST" and p == "/api/admin/menu-dia/publicar"):
            if not adm:
                raise Erro("Apenas administradores podem publicar o Menu do Dia.", 403)
            data = dia_valido(b.get("data") or "")
            entradas = b.get("publicacoes")
            validas = {"desjejum", "colacao", "almoco", "lanche", "jantar", "ceia"}
            if not isinstance(entradas, list) or not 1 <= len(entradas) <= 6:
                raise Erro("Informe entre uma e seis refeições para publicar.")
            preparados = {}
            for entrada in entradas:
                if not isinstance(entrada, dict):
                    raise Erro("Publicação do Menu do Dia inválida.")
                ref = str(entrada.get("refeicao") or "").strip().lower()
                snapshot_recebido = entrada.get("snapshot")
                if ref not in validas or ref in preparados:
                    raise Erro("Refeição inválida ou repetida na publicação.")
                if not isinstance(snapshot_recebido, dict):
                    raise Erro("Snapshot da refeição inválido.")
                if snapshot_recebido.get("data") != data or snapshot_recebido.get("refeicao") != ref:
                    raise Erro("O snapshot não corresponde à data e refeição solicitadas.")
                preparacoes = snapshot_recebido.get("preparacoes")
                if not isinstance(preparacoes, list) or len(preparacoes) > 200:
                    raise Erro("Cada refeição pode conter até 200 preparações.")
                for preparacao in preparacoes:
                    if not isinstance(preparacao, dict) or not preparacao.get("nome"):
                        raise Erro("Há uma preparação sem identificação no snapshot.")
                preparados[ref] = preparacoes

            c.execute("""CREATE TABLE IF NOT EXISTS menu_dia_publicacoes (
                data TEXT NOT NULL, refeicao TEXT NOT NULL, snapshot_json TEXT NOT NULL,
                publicado_em TEXT NOT NULL, PRIMARY KEY(data,refeicao)
            )""")
            c.execute("""CREATE TABLE IF NOT EXISTS menu_dia_publicacoes_historico (
                id_publicacao INTEGER PRIMARY KEY AUTOINCREMENT,
                data TEXT NOT NULL, refeicao TEXT NOT NULL, versao INTEGER NOT NULL,
                snapshot_json TEXT NOT NULL, publicado_em TEXT NOT NULL,
                UNIQUE(data,refeicao,versao)
            )""")
            publicados = []
            for ref in sorted(preparados):
                publicado_em = agora()
                snapshot = {
                    "esquema": 1, "data": data, "refeicao": ref,
                    "publicado_em": publicado_em,
                    "preparacoes": preparados[ref],
                }
                anterior = c.execute(
                    "SELECT snapshot_json FROM menu_dia_publicacoes WHERE data=? AND refeicao=?",
                    (data, ref),
                ).fetchone()
                historico = c.execute(
                    "SELECT COALESCE(MAX(versao),0) AS versao FROM menu_dia_publicacoes_historico "
                    "WHERE data=? AND refeicao=?",
                    (data, ref),
                ).fetchone()
                ultima_versao = int(historico["versao"] or 0)
                if anterior and ultima_versao == 0:
                    legado = json.loads(anterior["snapshot_json"])
                    legado_versao = int(legado.get("versao") or 1)
                    legado["versao"] = legado_versao
                    legado_bruto = json.dumps(
                        legado, ensure_ascii=False, separators=(",", ":")
                    )
                    c.execute(
                        """INSERT OR IGNORE INTO menu_dia_publicacoes_historico
                           (data,refeicao,versao,snapshot_json,publicado_em)
                           VALUES(?,?,?,?,?)""",
                        (
                            data, ref, legado_versao, legado_bruto,
                            legado.get("publicado_em") or agora(),
                        ),
                    )
                    c.execute(
                        "UPDATE menu_dia_publicacoes SET snapshot_json=? WHERE data=? AND refeicao=?",
                        (legado_bruto, data, ref),
                    )
                    ultima_versao = legado_versao
                    anterior = {"snapshot_json": legado_bruto}
                if anterior:
                    antigo = json.loads(anterior["snapshot_json"])
                    if antigo.get("preparacoes") == snapshot["preparacoes"]:
                        publicados.append({
                            "data": data, "refeicao": ref,
                            "versao": ultima_versao, "alterado": False,
                        })
                        continue
                versao = ultima_versao + 1
                snapshot["versao"] = versao
                bruto = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"))
                c.execute(
                    """INSERT INTO menu_dia_publicacoes_historico
                       (data,refeicao,versao,snapshot_json,publicado_em)
                       VALUES(?,?,?,?,?)""",
                    (data, ref, versao, bruto, publicado_em),
                )
                c.execute(
                    """INSERT INTO menu_dia_publicacoes(data,refeicao,snapshot_json,publicado_em)
                       VALUES(?,?,?,?) ON CONFLICT(data,refeicao) DO UPDATE SET
                       snapshot_json=excluded.snapshot_json,publicado_em=excluded.publicado_em""",
                    (data, ref, bruto, publicado_em),
                )
                publicados.append({
                    "data": data, "refeicao": ref, "versao": versao,
                    "alterado": True, "preparacoes": len(preparados[ref]),
                })
            return {"publicacoes": publicados, "total": len(publicados)}

        if (m, p) == ("GET", "/api/admin/refeicoes"):
            return {"refeicoes": [cfg_refeicoes(c)[r] for r in REFEICOES]}
        if (m, p) == ("POST", "/api/admin/refeicoes"):
            return definir_refeicao(c, b)
        if (m, p) == ("GET", "/api/admin/usuarios"):
            return {"usuarios": [{k: r[k] for k in ("id", "login", "nome", "perfil", "id_setor", "ativo")}
                                 for r in c.execute("SELECT * FROM usuarios ORDER BY login")]}
        if (m, p) == ("POST", "/api/admin/usuarios"):
            criar_usuario(c, b.get("login"), b.get("nome"), b.get("perfil"), b.get("id_setor"), b.get("senha", ""))
            return {"ok": True}
        if m == "POST" and p.startswith("/api/admin/usuarios/"):
            uid = int(p.rsplit("/", 1)[1])
            if "ativo" in b:
                if uid == u["id"] and not b["ativo"]:
                    raise Erro("Você não pode desativar o próprio usuário.")
                c.execute("UPDATE usuarios SET ativo=? WHERE id=?", (int(bool(b["ativo"])), uid))
            if "id_setor" in b:
                if b["id_setor"] and not c.execute("SELECT 1 FROM setores WHERE id=?", (b["id_setor"],)).fetchone():
                    raise Erro("Setor inexistente.")
                c.execute("UPDATE usuarios SET id_setor=? WHERE id=? AND perfil='nutricionista'", (b["id_setor"] or None, uid))
            if b.get("senha"):
                definir_senha(c, uid, b["senha"])
            return {"ok": True}

        if (m, p) == ("GET", "/api/admin/almox/pedidos"):
            if not adm:
                raise Erro("Apenas administradores podem consultar pedidos.", 403)
            device_filtro = str(q.get("device_id") or "").strip().lower()
            id_local_filtro = q.get("id_pedido_desktop")
            where, valores = [], []
            if device_filtro or id_local_filtro not in (None, ""):
                if not re.fullmatch(r"[0-9a-f]{32}", device_filtro):
                    raise Erro("Informe um device_id válido para filtrar pedidos.")
                try:
                    id_local_filtro = int(id_local_filtro)
                except (TypeError, ValueError, OverflowError):
                    raise Erro("ID local de pedido inválido.") from None
                if id_local_filtro <= 0:
                    raise Erro("ID local de pedido inválido.")
                where.append("p.device_id=?")
                where.append("p.id_pedido_desktop=?")
                valores.extend((device_filtro, id_local_filtro))
            sql_pedidos = (
                """SELECT p.id,p.id_item,i.nome AS item,i.unidade,p.qtd,
                          p.solicitado_em,p.solicitado_nome,p.fornecedor,p.observacao,
                          p.status,p.recebido_em,p.recebido_nome,
                          p.quantidade_recebida,p.custo_total_recebido,p.id_movimento,
                          p.id_almox_movimento_desktop,p.device_id,p.id_pedido_desktop,
                          p.id_movimento_desktop,p.pedido_operation_id,
                          p.recebimento_operation_id
                   FROM pedidos_estoque p JOIN itens i ON i.id=p.id_item"""
                + (" WHERE " + " AND ".join(where) if where else "")
                + (
                    " ORDER BY CASE p.status WHEN 'pendente' THEN 0 ELSE 1 END,"
                    " p.solicitado_em DESC,p.id DESC LIMIT 500"
                    if not where else " LIMIT 1"
                )
            )
            pedidos = [dict(r) for r in c.execute(sql_pedidos, valores)]
            return {"pedidos": pedidos}
        if (m, p) == ("GET", "/api/admin/almox/prazos"):
            if not adm:
                raise Erro("Apenas administradores podem consultar prazos.", 403)
            prazos = [dict(r) for r in c.execute(
                """SELECT i.id AS id_item,i.nome,
                          COUNT(CASE WHEN p.status='recebido' THEN 1 END) AS pedidos_recebidos,
                          ROUND(AVG(CASE WHEN p.status='recebido'
                              THEN julianday(substr(p.recebido_em,1,10))-julianday(substr(p.solicitado_em,1,10))
                              END),1) AS prazo_medio_dias,
                          MIN(CASE WHEN p.status='recebido'
                              THEN julianday(substr(p.recebido_em,1,10))-julianday(substr(p.solicitado_em,1,10))
                              END) AS menor_prazo_dias,
                          MAX(CASE WHEN p.status='recebido'
                              THEN julianday(substr(p.recebido_em,1,10))-julianday(substr(p.solicitado_em,1,10))
                              END) AS maior_prazo_dias,
                          SUM(CASE WHEN p.status='pendente' THEN 1 ELSE 0 END) AS pendentes
                   FROM itens i LEFT JOIN pedidos_estoque p ON p.id_item=i.id
                   GROUP BY i.id,i.nome
                   HAVING pedidos_recebidos>0 OR pendentes>0
                   ORDER BY prazo_medio_dias DESC,i.nome COLLATE NOCASE""")]
            return {"prazos": prazos}
        if (m == "POST" and p == "/api/admin/almox/pedidos/sincronizar"):
            return criar_pedido_almox_desktop(c, u, b)
        if (
            m == "POST"
            and p.startswith("/api/admin/almox/pedidos/")
            and p.endswith("/receber/sincronizar")
        ):
            try:
                pedido_id = int(p.split("/")[-3])
            except (TypeError, ValueError):
                raise Erro("ID do pedido inválido.") from None
            return receber_pedido_almox_desktop(c, u, pedido_id, b)
        if (m, p) == ("POST", "/api/admin/almox/pedidos"):
            if not adm:
                raise Erro("Apenas administradores podem registrar pedidos.", 403)
            iid = int(b.get("id_item") or 0)
            qtd = num(b.get("qtd"), "quantidade solicitada")
            if qtd <= 0:
                raise Erro("A quantidade solicitada precisa ser maior que zero.")
            if not c.execute("SELECT 1 FROM itens WHERE id=? AND ativo=1", (iid,)).fetchone():
                raise Erro("Insumo não encontrado ou inativo.", 404)
            cur = c.execute(
                """INSERT INTO pedidos_estoque(id_item,qtd,solicitado_em,solicitado_por,
                           solicitado_nome,fornecedor,observacao,status)
                   VALUES(?,?,?,?,?,?,?,'pendente')""",
                (iid,qtd,agora(),u["id"],u["nome"],
                 str(b.get("fornecedor") or "").strip() or None,
                 str(b.get("observacao") or "").strip() or None))
            return {"ok": True, "id": cur.lastrowid}
        if m == "POST" and p.startswith("/api/admin/almox/pedidos/") and p.endswith("/receber"):
            if not adm:
                raise Erro("Apenas administradores podem registrar recebimentos.", 403)
            pid = int(p.split("/")[-2])
            pedido = c.execute("SELECT * FROM pedidos_estoque WHERE id=?", (pid,)).fetchone()
            if not pedido:
                raise Erro("Pedido não encontrado.", 404)
            if pedido["status"] != "pendente":
                raise Erro("Este pedido já foi finalizado.")
            resultado_reposicao = post_reposicao(c,u,"almox",{
                "id_item": pedido["id_item"], "qtd": pedido["qtd"], "origem": "externo"
            })
            id_movimento = c.execute("SELECT last_insert_rowid()").fetchone()[0]
            c.execute(
                """UPDATE pedidos_estoque SET status='recebido',recebido_em=?,
                   recebido_por=?,recebido_nome=?,id_movimento=? WHERE id=?""",
                (agora(),u["id"],u["nome"],id_movimento,pid))
            return {"ok": True, "saldo": resultado_reposicao["saldo"], "id_movimento": id_movimento}
        if (m, p) == ("POST", "/api/admin/setores"):
            return criar_setor(c, b)
        if (m == "POST" and p == "/api/admin/itens") or (
            m == "POST" and p.startswith("/api/admin/itens/")
        ):
            categorias = (
                "Gêneros alimentícios", "Grãos e cereais", "Hortifrúti",
                "Carnes e proteínas", "Laticínios", "Temperos e condimentos",
                "Dietas enterais", "Suplementos", "Materiais", "Limpeza", "Outros",
            )
            if p == "/api/admin/itens":
                nome = str(b.get("nome") or "").strip()
                unidade = str(b.get("unidade") or "un").strip() or "un"
                if not nome:
                    raise Erro("Informe o nome do item.")
                ativo = int(bool(b.get("ativo", True)))
                preco = None if b.get("preco_unitario") in (None, "") else num(b.get("preco_unitario"), "preço unitário")
                emb_qtd = None if b.get("embalagem_qtd") in (None, "") else num(b.get("embalagem_qtd"), "conteúdo da embalagem")
                emb_un = str(b.get("embalagem_un") or "").strip().lower() or None
                categoria = str(b.get("categoria") or "Gêneros alimentícios").strip()
                validade = str(b.get("validade") or "").strip() or None
                tbca_id = str(b.get("tbca_id") or "").strip() or None
            else:
                iid = int(p.rsplit("/", 1)[1])
                existente = c.execute("SELECT * FROM itens WHERE id=?", (iid,)).fetchone()
                if not existente:
                    raise Erro("Item não encontrado.", 404)
                nome = str(b.get("nome", existente["nome"]) or "").strip()
                unidade = str(b.get("unidade", existente["unidade"]) or "").strip()
                ativo_bruto = b.get("ativo", existente["ativo"])
                if ativo_bruto is True or ativo_bruto == 1 or str(ativo_bruto).strip().casefold() in ("1", "true", "sim"):
                    ativo = 1
                elif ativo_bruto is False or ativo_bruto == 0 or str(ativo_bruto).strip().casefold() in ("0", "false", "nao", "não"):
                    ativo = 0
                else:
                    raise Erro("O estado ativo do item precisa ser verdadeiro ou falso.")
                preco = (
                    existente["preco_unitario"]
                    if "preco_unitario" not in b else
                    (None if b.get("preco_unitario") in (None, "") else num(b.get("preco_unitario"), "preço unitário"))
                )
                emb_qtd = (
                    existente["embalagem_qtd"]
                    if "embalagem_qtd" not in b else
                    (None if b.get("embalagem_qtd") in (None, "") else num(b.get("embalagem_qtd"), "conteúdo da embalagem"))
                )
                emb_un = (
                    existente["embalagem_un"]
                    if "embalagem_un" not in b else
                    (str(b.get("embalagem_un") or "").strip().lower() or None)
                )
                categoria = str(b.get("categoria", existente["categoria"]) or "Gêneros alimentícios").strip()
                validade = (
                    existente["validade"]
                    if "validade" not in b else
                    (str(b.get("validade") or "").strip() or None)
                )
                tbca_id = (
                    existente["tbca_id"]
                    if "tbca_id" not in b else
                    (str(b.get("tbca_id") or "").strip() or None)
                )

            if not nome or not unidade or len(nome) > 160 or len(unidade) > 32:
                raise Erro("Nome e unidade são obrigatórios e devem respeitar os limites.")
            if categoria not in categorias:
                raise Erro("Selecione uma categoria válida.")
            if validade:
                validade = dia_valido(validade)
            if emb_qtd is not None and emb_qtd <= 0:
                raise Erro("O conteúdo da embalagem precisa ser maior que zero.")
            emb_qtd, emb_un = normalizar_embalagem(emb_qtd, emb_un)

            if p == "/api/admin/itens":
                try:
                    cur = c.execute(
                        """INSERT INTO itens
                           (nome,unidade,preco_unitario,embalagem_qtd,embalagem_un,
                            tbca_id,categoria,validade,ativo)
                           VALUES(?,?,?,?,?,?,?,?,?)""",
                        (nome, unidade, preco, emb_qtd, emb_un, tbca_id,
                         categoria, validade, ativo),
                    )
                except sqlite3.IntegrityError:
                    raise Erro("Esse item já existe.") from None
                return {"ok": True, "id": cur.lastrowid}

            try:
                c.execute(
                    """UPDATE itens SET nome=?,unidade=?,preco_unitario=?,
                       embalagem_qtd=?,embalagem_un=?,tbca_id=?,categoria=?,
                       validade=?,ativo=? WHERE id=?""",
                    (nome, unidade, preco, emb_qtd, emb_un, tbca_id,
                     categoria, validade, ativo, iid),
                )
            except sqlite3.IntegrityError:
                raise Erro("Já existe outro item com esse nome.") from None
            return {"ok": True, "id": iid}

    raise Erro("Rota não encontrada.", 404)


def rotear(db, ip, m, p, q, b, auth, operation_id=None):
    """Executa rotas legadas e v1 pelo mesmo handler e pela mesma idempotência."""
    p, _versao_api = _normalizar_rota_api(p)
    rotas_operacao_corpo = (
        (m == "POST" and p == "/api/admin/almox/movimentos/sincronizar")
        or (m == "POST" and p == "/api/admin/almox/pedidos/sincronizar")
        or (
            m == "POST"
            and p.startswith("/api/admin/almox/pedidos/")
            and p.endswith("/receber/sincronizar")
        )
    )
    if rotas_operacao_corpo:
        cabecalho_operation_id = str(operation_id or "").strip()
        corpo_operation_id = str(
            b.get("operation_id") if isinstance(b, dict) else ""
            or ""
        ).strip()
        if (
            not cabecalho_operation_id
            or corpo_operation_id != cabecalho_operation_id
        ):
            raise Erro(
                "O operation_id do corpo precisa corresponder ao cabeçalho X-Nutrilab-Operation-Id.",
                400,
            )
    with LOCK:
        c = conectar(db)
        try:
            fingerprint = None
            if operation_id:
                if len(str(operation_id)) > 128:
                    raise Erro("Identificador de operação muito longo.", 400)
                if m != "POST" or p == "/api/login":
                    raise Erro("Identificador de operação inválido para esta rota.", 400)
                token = auth[7:] if auth.startswith("Bearer ") else ""
                sessao = SESSOES.get(token)
                if not sessao or sessao[1] < time.time():
                    raise Erro("Sessão expirada. Entre novamente.", 401)
                ativo = c.execute("SELECT ativo FROM usuarios WHERE id=?", (sessao[0],)).fetchone()
                if not ativo or not ativo["ativo"]:
                    raise Erro("Conta desativada. Entre em contato com o administrador.", 401)
                fingerprint = hashlib.sha256(json.dumps(
                    {"usuario": sessao[0], "metodo": m, "rota": p, "consulta": q, "dados": b},
                    ensure_ascii=False, sort_keys=True, separators=(",", ":")
                ).encode("utf-8")).hexdigest()
                anterior = c.execute(
                    "SELECT fingerprint,resultado_json FROM operacoes_idempotentes WHERE operation_id=?",
                    (str(operation_id),)
                ).fetchone()
                if anterior:
                    if not hmac.compare_digest(anterior["fingerprint"], fingerprint):
                        raise Erro("Identificador de operação já utilizado com outros dados.", 409)
                    return json.loads(anterior["resultado_json"])
            r = _rotear(c, ip, m, p, q, b, auth)
            if operation_id:
                c.execute(
                    "INSERT INTO operacoes_idempotentes(operation_id,fingerprint,resultado_json,criado_em) VALUES(?,?,?,?)",
                    (str(operation_id), fingerprint, json.dumps(r, ensure_ascii=False), agora())
                )
                # Mantém os identificadores sem expiração: um aparelho pode ficar meses offline
                # e ainda precisar repetir com segurança uma operação já confirmada pelo servidor.
            c.commit()
            return r
        except Exception:
            c.rollback()
            raise
        finally:
            c.close()


class Manipulador(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _enviar(self, cod, corpo, tipo="application/json; charset=utf-8"):
        if not isinstance(corpo, bytes):
            corpo = json.dumps(corpo, ensure_ascii=False).encode("utf-8")
        self.send_response(cod)
        request_id = getattr(_HTTP_CONTEXT, "request_id", None)
        for k, v in (("Content-Type", tipo), ("Content-Length", str(len(corpo))), ("Cache-Control", "no-store"),
                     ("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY")):
            self.send_header(k, v)
        versao_api = getattr(_HTTP_CONTEXT, "api_version", None)
        if versao_api:
            self.send_header("X-Nutrilab-Api-Version", versao_api)
        if request_id:
            self.send_header("X-Request-ID", request_id)
        self.end_headers()
        # Registrar assim que os cabeçalhos/status forem enviados. A escrita do
        # corpo pode falhar se o cliente fechar a conexão após receber os headers.
        inicio = getattr(_HTTP_CONTEXT, "inicio", time.monotonic())
        _registrar_log_http("status=%s duracao_ms=%d" % (
            cod, int((time.monotonic() - inicio) * 1000)
        ))
        self.wfile.write(corpo)

    def _enviar_apk(self, arquivo):
        """Entrega o APK em blocos e aceita Range para retomar downloads interrompidos."""
        tamanho = arquivo.stat().st_size
        inicio, fim, codigo = 0, tamanho - 1, 200
        faixa = self.headers.get("Range", "")
        if faixa:
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", faixa.strip())
            if not m or (not m.group(1) and not m.group(2)):
                self.send_response(416)
                self.send_header("Content-Range", "bytes */%d" % tamanho)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if m.group(1):
                inicio = int(m.group(1))
                fim = min(int(m.group(2)), tamanho - 1) if m.group(2) else tamanho - 1
            else:
                sufixo = int(m.group(2))
                inicio = max(0, tamanho - sufixo)
            if inicio >= tamanho or fim < inicio:
                self.send_response(416)
                self.send_header("Content-Range", "bytes */%d" % tamanho)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            codigo = 206
        comprimento = max(0, fim - inicio + 1)
        self.send_response(codigo)
        self.send_header("Content-Type", "application/vnd.android.package-archive")
        self.send_header("Content-Length", str(comprimento))
        self.send_header("Accept-Ranges", "bytes")
        if codigo == 206:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (inicio, fim, tamanho))
        self.send_header("Content-Disposition", 'attachment; filename="NutriLab-Mobile.apk"')
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        with arquivo.open("rb") as origem:
            origem.seek(inicio)
            restante = comprimento
            while restante:
                bloco = origem.read(min(1024 * 1024, restante))
                if not bloco:
                    break
                self.wfile.write(bloco)
                restante -= len(bloco)

    def _informacoes_atualizacao_mobile(self):
        """Metadados da versão Android efetivamente publicada junto ao servidor."""
        propriedades = AQUI / "version.properties"
        apk = (AQUI / "apk" / "saida" / "NutriLab-Mobile.apk").resolve()
        if not propriedades.is_file() or not apk.is_file() or AQUI.resolve() not in apk.parents:
            return {"disponivel": False}
        valores = {}
        for linha in propriedades.read_text(encoding="utf-8").splitlines():
            linha = linha.strip()
            if linha and not linha.startswith("#") and "=" in linha:
                chave, valor = linha.split("=", 1)
                valores[chave.strip()] = valor.strip()
        nome = valores.get("versionName", "")
        codigo = int(valores.get("versionCode", "0"))
        if not nome or codigo <= 0:
            return {"disponivel": False}
        stat = apk.stat()
        chave_cache = (str(apk), stat.st_size, stat.st_mtime_ns)
        cache = getattr(self.server, "_cache_metadados_apk", None)
        if cache is None or cache.get("chave") != chave_cache:
            digest = hashlib.sha256()
            with apk.open("rb") as arquivo:
                for bloco in iter(lambda: arquivo.read(1024 * 1024), b""):
                    digest.update(bloco)
            cache = {"chave": chave_cache, "sha256": digest.hexdigest()}
            self.server._cache_metadados_apk = cache
        return {
            "disponivel": True,
            "version_name": nome,
            "version_code": codigo,
            "size": stat.st_size,
            "sha256": cache["sha256"],
            "download_url": "/download/NutriLab-Mobile.apk",
        }

    def _tratar(self, m):
        _HTTP_CONTEXT.request_id = secrets.token_hex(8)
        _HTTP_CONTEXT.metodo = m
        _HTTP_CONTEXT.rota = urlparse(self.path).path
        _HTTP_CONTEXT.origem = self.client_address[0]
        _HTTP_CONTEXT.inicio = time.monotonic()
        _HTTP_CONTEXT.api_version = None
        try:
            destino = self.connection.getsockname()[0]
            ip_origem = self.client_address[0]
            # Clientes privados (incluindo loopback) já são autorizados pela regra
            # abaixo. Não execute o CLI do Tailscale nesses pedidos: em Windows,
            # a sondagem de executáveis pode bloquear a resposta HTTP de health-check.
            try:
                origem_privada = ipaddress.ip_address(ip_origem).is_private
            except ValueError:
                origem_privada = False
            ip_tail = None if origem_privada else detectar_ip_tailscale()
            if not cliente_autorizado(ip_origem, destino, ip_tail):
                raise Erro("Acesso permitido somente pela rede local ou pelo Tailscale autenticado.", 403)
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            caminho_api = u.path
            if u.path == "/api" or u.path.startswith("/api/"):
                caminho_api, versao_api = _normalizar_rota_api(u.path)
                _HTTP_CONTEXT.api_version = versao_api
            if m == "GET" and u.path == "/health":
                try:
                    db_uri = Path(self.server.db).resolve().as_uri() + "?mode=ro"
                    health_db = sqlite3.connect(db_uri, uri=True, timeout=1)
                    try:
                        health_db.execute("SELECT 1 FROM usuarios LIMIT 1").fetchone()
                    finally:
                        health_db.close()
                    database_id = hashlib.sha256(
                        str(Path(self.server.db).resolve()).casefold().encode("utf-8")
                    ).hexdigest()
                    return self._enviar(200, {
                        "status": "ok", "database": "ready", "database_id": database_id
                    })
                except (sqlite3.Error, OSError):
                    return self._enviar(503, {"status": "error", "database": "unavailable"})
            if m == "GET" and u.path == "/download/NutriLab-Mobile.apk":
                apk = (AQUI / "apk" / "saida" / "NutriLab-Mobile.apk").resolve()
                if not apk.is_file() or AQUI.resolve() not in apk.parents:
                    raise Erro("APK não encontrado nesta instalação. Recompile o pacote do NutriLab.", 404)
                return self._enviar_apk(apk)
            if m == "GET" and caminho_api == "/api/mobile/update":
                return self._enviar(200, self._informacoes_atualizacao_mobile())
            if m == "GET" and not caminho_api.startswith("/api/"):
                raiz = (AQUI / "static").resolve()
                if u.path in ("/", "/index.html"):
                    return self._enviar(200, (raiz / "index.html").read_bytes(), "text/html; charset=utf-8")
                if u.path.startswith("/static/"):
                    nome = unquote(u.path[len("/static/"):])
                    arquivo = (raiz / nome).resolve()
                    if raiz not in arquivo.parents or not arquivo.is_file():
                        raise Erro("Arquivo estático não encontrado.", 404)
                    tipos_estaticos = {
                        ".svg": "image/svg+xml",
                        ".png": "image/png",
                        ".jpg": "image/jpeg",
                        ".jpeg": "image/jpeg",
                    }
                    tipo = tipos_estaticos.get(arquivo.suffix.lower()) or mimetypes.guess_type(arquivo.name)[0] or "application/octet-stream"
                    return self._enviar(200, arquivo.read_bytes(), tipo)
                raise Erro("Página não encontrada.", 404)
            if m == "GET" and caminho_api == "/api/refeicoes/relatorio/exportar.csv":
                auth = self.headers.get("Authorization", "")
                relatorio = rotear(
                    self.server.db, self.client_address[0], "GET",
                    "/api/refeicoes/relatorio", q, {}, auth,
                )
                registros = relatorio.get("registros") or []
                colunas = (
                    "Data", "Setor", "Paciente", "ID do paciente", "Episódio",
                    "Leito", "Refeição", "Situação registrada", "Oferta confirmada",
                    "Consumo percentual informado", "Observação",
                    "Usuário responsável", "Atualizado em",
                )
                rotulos_status = {
                    "ofertada": "Ofertada", "consumida": "Consumida",
                    "nao_realizada": "Não realizada", "nao_ofertada": "Não ofertada",
                    "fora_periodo": "Fora do período",
                }
                inicio = str(q.get("inicio") or "")
                fim = str(q.get("fim") or "")
                setor = str(q.get("setor") or "todos")
                nome = "Refeicoes_Consumo_Setor-%s_%s_%s.csv" % (
                    re.sub(r"[^A-Za-z0-9_-]", "_", setor),
                    re.sub(r"[^0-9-]", "", inicio),
                    re.sub(r"[^0-9-]", "", fim),
                )

                def gerar_csv(caminho_csv):
                    with open(caminho_csv, "w", newline="", encoding="utf-8-sig") as arquivo_csv:
                        escritor = csv.writer(arquivo_csv, delimiter=";")
                        escritor.writerow(colunas)
                        for item in registros:
                            oferta = item.get("oferta_confirmada")
                            escritor.writerow((
                                item.get("data_refeicao") or "",
                                item.get("setor_snapshot") or "",
                                item.get("nome_paciente_snapshot") or "",
                                item.get("id_paciente") or "",
                                item.get("id_episodio") or "",
                                item.get("leito_snapshot") or "",
                                item.get("refeicao") or "",
                                rotulos_status.get(item.get("status"), item.get("status") or ""),
                                "Sim" if oferta == 1 else "Não" if oferta == 0 else "Não informado",
                                "" if item.get("consumo_percentual") is None else item.get("consumo_percentual"),
                                item.get("observacao") or "",
                                item.get("usuario_registro") or "",
                                item.get("atualizado_em") or "",
                            ))

                caminho_csv = exportacoes.gerar_exportacao(
                    "Refeições e consumo", nome, gerar_csv
                )
                return self._enviar(
                    200, caminho_csv.read_bytes(), "text/csv; charset=utf-8"
                )
            if m == "GET" and caminho_api in (
                "/api/mapa/visualizacao/pdf", "/api/mapa/visualizacao/xlsx",
                "/api/almox/retiradas/pdf", "/api/almox/retiradas/xlsx"
            ):
                auth = self.headers.get("Authorization", "")
                mapa = caminho_api.startswith("/api/mapa/")
                xlsx = caminho_api.endswith("/xlsx")
                if mapa:
                    documento = rotear(
                        self.server.db, self.client_address[0], "GET",
                        "/api/mapa/visualizacao", q, {}, auth,
                    )
                    exportar = (
                        mapa_export.exportar_excel_mapa_mobile if xlsx
                        else mapa_export.exportar_pdf_mapa_mobile
                    )
                    prefixo = "NutriLab-Mapa"
                else:
                    documento = rotear(
                        self.server.db, self.client_address[0], "GET",
                        "/api/almox/retiradas", q, {}, auth,
                    )
                    exportar = (
                        mapa_export.exportar_xlsx_retiradas_mobile if xlsx
                        else mapa_export.exportar_pdf_retiradas_mobile
                    )
                    prefixo = "NutriLab-Movimentacoes"
                extensao = ".xlsx" if xlsx else ".pdf"
                temporario = None
                try:
                    with tempfile.NamedTemporaryFile(
                        prefix=prefixo + "-", suffix=extensao, delete=False
                    ) as arquivo:
                        temporario = Path(arquivo.name)
                    if mapa:
                        exportar(str(temporario), documento)
                        data_documento = str(documento.get("data") or hoje())
                        tipo_documento = str(documento.get("tipo") or "")
                        if tipo_documento == "copeiras":
                            categoria_exportacao = "Mapas/Copeiras"
                            nome_exportacao = "Mapa_Copeiras_%s%s" % (data_documento, extensao)
                        else:
                            categoria_exportacao = "Mapas/Visitas nutricionais"
                            nome_exportacao = "Mapa_Visitas_Nutricionais_%s%s" % (data_documento, extensao)
                    else:
                        mes = documento["mes"]
                        if xlsx:
                            exportar(str(temporario), documento["movimentos"])
                        else:
                            ano, numero = (int(x) for x in mes.split("-"))
                            exportar(str(temporario), documento["movimentos"], ano, numero)
                        categoria_exportacao = "Almoxarifado/Movimentações"
                        nome_exportacao = "Movimentacoes_Almoxarifado_Mobile_%s%s" % (mes, extensao)
                    # Mantém uma cópia no diretório Exportações do computador servidor.
                    exportacoes.registrar_exportacao(
                        categoria_exportacao, nome_exportacao, temporario
                    )
                    conteudo = temporario.read_bytes()
                finally:
                    if temporario is not None:
                        try:
                            temporario.unlink(missing_ok=True)
                        except OSError:
                            pass
                tipo_conteudo = (
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                    if xlsx else "application/pdf"
                )
                return self._enviar(200, conteudo, tipo_conteudo)
            b = {}
            if m == "POST":
                n = int(self.headers.get("Content-Length") or 0)
                if n < 0 or n > 900_000:
                    raise Erro("A solicitação excede o limite de 900 KB.", 413)
                b = json.loads(self.rfile.read(n) or b"{}")
            self._enviar(200, rotear(self.server.db, self.client_address[0], m, u.path, q, b,
                self.headers.get("Authorization", ""), self.headers.get("X-Nutrilab-Operation-Id")))
        except Erro as e:
            self._enviar(e.cod, {"erro": e.msg})
        except (ValueError, KeyError, TypeError) as e:
            self._enviar(400, {"erro": "Dados inválidos (%s)." % e})
        except Exception as exc:
            _registrar_log_http("excecao_na_requisicao tipo=%s" % type(exc).__name__, erro=True)
            if _DEBUG_HTTP_ERRORS:
                self._enviar(500, {
                    "erro": "Erro interno do servidor.",
                    "tipo": type(exc).__name__,
                    "detalhe": str(exc)[:240],
                })
            else:
                self._enviar(500, {"erro": "Erro interno do servidor."})
        finally:
            for atributo in ("request_id", "metodo", "rota", "origem", "inicio", "api_version"):
                if hasattr(_HTTP_CONTEXT, atributo):
                    delattr(_HTTP_CONTEXT, atributo)

    def do_GET(self):
        # Health-check local é uma rota mínima e independente da descoberta Tailscale
        # e do roteamento geral. Isso evita que verificações de prontidão aguardem
        # subprocessos/rede externa durante a inicialização no Windows.
        if urlparse(self.path).path == "/health":
            inicio = time.monotonic()
            try:
                origem = ipaddress.ip_address(self.client_address[0])
                if not origem.is_private:
                    return self._enviar(403, {"status": "error", "database": "unavailable"})
                # A prontidão do banco é validada uma única vez ao construir o servidor.
                # Não abra SQLite por requisição: este endpoint permanece independente
                # das operações do banco e responde durante sincronizações concorrentes.
                if not self.server.database_ready or not Path(self.server.db).is_file():
                    return self._enviar(503, {"status": "error", "database": "unavailable"})
                return self._enviar(200, {
                    "status": "ok", "database": "ready",
                    "database_id": self.server.database_id,
                    **metadados_health(),
                })
            except (OSError, ValueError):
                return self._enviar(503, {"status": "error", "database": "unavailable"})
            finally:
                _registrar_log_preparo(
                    "health HTTP atendido em %.3f s; thread=%s"
                    % (time.monotonic() - inicio, threading.current_thread().name)
                )
        self._tratar("GET")

    def _parar_servico_local(self):
        """Aceita parada local autenticada e só confirma após fechar o listener."""
        try:
            origem = ipaddress.ip_address(self.client_address[0])
        except ValueError:
            return self._enviar(404, {"erro": "Recurso não encontrado."})

        if not origem.is_loopback:
            return self._enviar(404, {"erro": "Recurso não encontrado."})

        token_esperado = getattr(self.server, "service_control_token", None)
        token_recebido = self.headers.get("X-NutriLab-Service-Token", "")
        if (
            not isinstance(token_esperado, str)
            or not token_esperado
            or not hmac.compare_digest(token_esperado, str(token_recebido))
        ):
            return self._enviar(403, {"erro": "Credencial local inválida."})

        tamanho = self.headers.get("Content-Length", "0")
        transferencia = self.headers.get("Transfer-Encoding")
        if tamanho not in ("", "0") or transferencia:
            return self._enviar(400, {"erro": "A solicitação de parada não aceita corpo."})

        servidor = self.server
        with servidor.service_stop_lock:
            if not servidor.service_stop_scheduled:
                servidor.service_stop_scheduled = True
                servidor.service_stop_event.set()

        # Esta conexão já foi aceita, portanto continua válida depois que
        # server_close() fecha apenas o socket de escuta. A resposta final é
        # enviada somente após o loop confirmar que o listener foi fechado.
        if not servidor.service_loop_stopped.wait(timeout=5.0):
            self._enviar(
                503,
                {"status": "stopping", "erro": "O listener não confirmou a parada."},
            )
            self.wfile.flush()
            return

        self._enviar(202, {"status": "stopped"})
        self.wfile.flush()

    def do_POST(self):
        if urlparse(self.path).path == "/_nutrilab/service/stop":
            return self._parar_servico_local()
        self._tratar("POST")


class ManipuladorDescoberta(socketserver.BaseRequestHandler):
    """Responde apenas ao pacote de descoberta local; não concede acesso à API."""
    def handle(self):
        dados, sock = self.request
        try:
            if not ipaddress.ip_address(self.client_address[0]).is_private:
                return
        except ValueError:
            return
        if dados.strip() != b"NUTRILAB_DISCOVER_V1":
            return
        try:
            c = conectar(self.server.db)
            try:
                identidade = c.execute(
                    "SELECT valor FROM sistema_config WHERE chave='server_identity'"
                ).fetchone()
                if not identidade:
                    raise RuntimeError("Identidade do servidor não inicializada.")
                server_id = identidade["valor"]
            finally:
                c.close()
            endereco = ip_lan()
            resposta = "NUTRILAB_SERVER_V1|http://%s:%s|%s" % (
                endereco, self.server.http_port, server_id
            )
            sock.sendto(resposta.encode("utf-8"), self.client_address)
        except Exception:
            # Descoberta é auxiliar: falhas não interrompem o servidor HTTP.
            return

class ServidorHTTP(ThreadingHTTPServer):
    """Servidor HTTP com exclusividade de porta no Windows.

    SO_REUSEADDR no Windows pode permitir que outro processo associe o mesmo
    endereço/porta e torne a entrega das conexões ambígua. A porta da API deve
    pertencer exclusivamente à instância que concluiu o bind.
    """
    allow_reuse_address = False
    daemon_threads = True
    block_on_close = False

    def handle_error(self, request, client_address):
        """Ignora desconexões TCP abruptas do cliente, sem ocultar falhas reais."""
        erro = sys.exc_info()[1]
        if isinstance(erro, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)):
            # Clientes móveis podem encerrar a conexão antes de enviar/receber
            # toda a requisição. Isso não deve gerar traceback no log do servidor.
            return
        super().handle_error(request, client_address)

    def server_bind(self):
        exclusivo = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
        if exclusivo is not None:
            self.socket.setsockopt(socket.SOL_SOCKET, exclusivo, 1)
        super().server_bind()

    def server_activate(self):
        """Coloca explicitamente o socket TCP em LISTENING antes do worker."""
        # A verificação do runner Windows encontrou o socket apenas em BOUND:
        # o bind reservava a porta, mas nenhum SYN era aceito. Não depender
        # implicitamente da ativação herdada no executável empacotado.
        self.socket.listen(self.request_queue_size)
        aceitando = self.socket.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN)
        if not aceitando:
            raise OSError("O socket HTTP foi associado, mas não entrou em LISTENING.")
        _registrar_log_preparo(
            "socket HTTP ativado; estado=LISTENING; endereco=%s; fila=%s"
            % (self.server_address, self.request_queue_size)
        )

    def get_request(self):
        request, client_address = super().get_request()
        try:
            _registrar_log_preparo(
                "TCP HTTP aceito; origem=%s; destino=%s; fd=%s"
                % (client_address, self.server_address, request.fileno())
            )
        except Exception:
            pass
        # No Windows, o socket aceito pode herdar o modo/timeout do listener.
        # Cada conexão recebe timeout próprio para não deixar workers presos
        # indefinidamente quando um cliente abre TCP e não envia HTTP.
        request.settimeout(10.0)
        return request, client_address

    def serve_forever(self, poll_interval=0.5):
        """Loop HTTP com evento de parada próprio e encerramento confirmado.

        O polling limitado a 100 ms permite observar a solicitação autenticada
        sem depender de estado interno do socketserver. Ao sair, o loop fecha
        o listener antes de sinalizar service_loop_stopped.
        """
        intervalo = max(0.02, min(float(poll_interval), 0.1))
        self.service_loop_stopped.clear()
        self.service_loop_started.set()
        try:
            while not self.service_stop_event.is_set():
                try:
                    leitura, _, _ = select.select([self.socket], [], [], intervalo)
                except (OSError, ValueError):
                    if self.service_stop_event.is_set():
                        break
                    raise
                if self.service_stop_event.is_set():
                    break
                if leitura:
                    self._handle_request_noblock()
                self.service_actions()
        finally:
            # A confirmação de parada só pode ser publicada depois que o
            # listener realmente deixou de aceitar conexões. O chamador ainda
            # pode executar server_close() no finally externo; fechar duas
            # vezes é seguro e evita depender da thread chamadora no Windows.
            try:
                self.server_close()
            finally:
                self.service_loop_stopped.set()

    def shutdown(self):
        """Sinaliza a saída e aguarda o loop principal fechar o listener."""
        self.service_stop_event.set()
        if self.service_loop_stopped.is_set():
            return
        if not self.service_loop_stopped.wait(timeout=5.0):
            raise TimeoutError(
                "O loop HTTP não confirmou a parada após o sinal de encerramento."
            )



class ServidorDescoberta(socketserver.ThreadingUDPServer):
    allow_reuse_address = True
    daemon_threads = True


def criar_servidor(db, porta=0, host="127.0.0.1"):
    srv = ServidorHTTP((host, porta), Manipulador)
    srv.service_stop_lock = threading.Lock()
    srv.service_stop_scheduled = False
    srv.service_stop_event = threading.Event()
    srv.service_loop_started = threading.Event()
    srv.service_loop_stopped = threading.Event()
    srv.service_loop_stopped.set()
    srv.db = str(db)
    caminho_db = Path(db).resolve()
    srv.database_id = hashlib.sha256(str(caminho_db).casefold().encode("utf-8")).hexdigest()
    srv.database_ready = False
    try:
        db_uri = caminho_db.as_uri() + "?mode=ro"
        with closing(sqlite3.connect(db_uri, uri=True, timeout=1)) as health_db:
            health_db.execute("SELECT 1 FROM usuarios LIMIT 1").fetchone()
        srv.database_ready = True
    except (sqlite3.Error, OSError, ValueError):
        srv.database_ready = False
    srv.discovery_server = None
    srv.discovery_thread = None
    if host not in ("127.0.0.1", "localhost", "::1"):
        try:
            descoberta = ServidorDescoberta(("0.0.0.0", 8766), ManipuladorDescoberta)
            descoberta.db = str(db)
            descoberta.http_port = srv.server_address[1]
            thread = threading.Thread(
                target=descoberta.serve_forever, name="NutriLabDescoberta", daemon=True
            )
            thread.start()
            srv.discovery_server = descoberta
            srv.discovery_thread = thread
        except OSError:
            # A porta UDP pode estar ocupada ou bloqueada; HTTP continua funcional.
            pass
    return srv


def ip_lan():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def main(argv=None):
    ap = argparse.ArgumentParser(description="NutriLab Mobile - servidor da rede local")
    ap.add_argument("--porta", type=int, default=8765)
    ap.add_argument("--db", default=str(AQUI / "dados" / "mobile.db"))
    ap.add_argument("--redefinir-admin", action="store_true", help="gera uma nova senha para o usuário admin")
    ap.add_argument(
        "--banco-preparado", action="store_true",
        help="não executa migrações; reservado ao fallback legado já preparado pelo desktop",
    )
    ap.add_argument("--parent-pid", type=int, default=None, help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    senha = None if a.banco_preparado else preparar_banco(a.db, a.redefinir_admin)
    srv = criar_servidor(a.db, a.porta, "0.0.0.0")
    controle = None
    try:
        controle_path, controle = service_control.registrar_arquivo_controle(
            a.db,
            int(srv.server_address[1]),
            srv.database_id,
            metadados_health()["server_version"],
            metadados_health()["server_build"],
        )
        srv.service_control_path = str(controle_path)
        srv.service_control_token = controle["token"]
    except Exception:
        # Sem um canal local autenticado não é seguro publicar uma instância
        # independente que não possa ser parada por seu próprio desktop.
        srv.server_close()
        descoberta = getattr(srv, "discovery_server", None)
        if descoberta is not None:
            try:
                descoberta.shutdown()
                descoberta.server_close()
            except Exception:
                pass
        raise
    _registrar_log_preparo(
        "processo servidor mobile iniciado; pid=%s; parent_pid=%s; banco_preparado=%s"
        % (os.getpid(), a.parent_pid, a.banco_preparado)
    )
    print("NutriLab Mobile no ar. Banco: %s" % a.db)
    if senha:
        print("\n  USUÁRIO: admin    SENHA: %s    (anote agora: não será mostrada de novo)\n" % senha)
    print("  Administrador (este computador): http://localhost:%d" % a.porta)
    print("  Celulares (mesma rede/Wi-Fi):    http://%s:%d" % (ip_lan(), a.porta))
    if a.parent_pid:
        def monitorar_processo_pai():
            pai_encerrado = False
            if os.name == "nt":
                import ctypes

                kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
                kernel32.OpenProcess.argtypes = [
                    ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32
                ]
                kernel32.OpenProcess.restype = ctypes.c_void_p
                kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
                kernel32.WaitForSingleObject.restype = ctypes.c_uint32
                kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
                handle = kernel32.OpenProcess(0x00100000, False, a.parent_pid)
                if handle:
                    try:
                        while True:
                            estado = kernel32.WaitForSingleObject(handle, 1000)
                            if estado == 0:
                                pai_encerrado = True
                                break
                            if estado != 0x102:
                                break
                    finally:
                        kernel32.CloseHandle(handle)
            else:
                while True:
                    try:
                        os.kill(a.parent_pid, 0)
                    except PermissionError:
                        pass
                    except OSError:
                        pai_encerrado = True
                        break
                    time.sleep(1.0)

            if pai_encerrado:
                _registrar_log_preparo(
                    "processo pai encerrou; desligando servidor mobile"
                )
                try:
                    srv.shutdown()
                except Exception:
                    pass

        threading.Thread(
            target=monitorar_processo_pai,
            name="NutriLabMobileParentWatch",
            daemon=True,
        ).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("Servidor encerrado.")
    finally:
        try:
            srv.server_close()
        except OSError:
            pass
        if controle is not None:
            try:
                service_control.limpar_arquivo_controle(
                    a.db, controle["pid"], controle["token"]
                )
            except Exception:
                pass
        descoberta = getattr(srv, "discovery_server", None)
        if descoberta is not None:
            try:
                descoberta.shutdown()
                descoberta.server_close()
            except Exception:
                pass


if __name__ == "__main__":
    main()
