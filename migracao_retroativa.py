"""Diagnóstico somente-leitura de dados de instalações anteriores do NutriLab.

A análise nunca altera a pasta selecionada. Ela identifica bancos SQLite, integridade,
tabelas/contagens e arquivos auxiliares para preparar uma migração explícita e auditável.
"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path

IGNORAR = {".git", ".venv", "venv", "__pycache__", "node_modules", "build", "dist"}
EXTENSOES_AUXILIARES = {".xlsx", ".xls", ".csv", ".csv.gz", ".json", ".pdf", ".png", ".jpg", ".jpeg", ".webp", ".doc", ".docx", ".odt", ".rtf", ".txt", ".xml", ".tif", ".tiff", ".bmp", ".gif", ".heic", ".zip"}


def analisar_pasta_anterior(pasta):
    raiz = Path(pasta).expanduser().resolve()
    if not raiz.is_dir():
        raise FileNotFoundError(f"Pasta não encontrada: {raiz}")

    bancos = []
    auxiliares = []
    for atual, diretorios, arquivos in os.walk(raiz):
        diretorios[:] = [d for d in diretorios if d.lower() not in IGNORAR]
        base = Path(atual)
        for nome in arquivos:
            arquivo = base / nome
            relativo = str(arquivo.relative_to(raiz))
            baixo = nome.lower()
            if baixo.endswith((".db", ".sqlite", ".sqlite3")):
                item = {"arquivo": relativo, "tamanho": arquivo.stat().st_size,
                        "integro": False, "detalhes": [], "tabelas": {}}
                try:
                    uri = arquivo.resolve().as_uri() + "?mode=ro"
                    conn = sqlite3.connect(uri, uri=True, timeout=5)
                    try:
                        check = [str(r[0]) for r in conn.execute("PRAGMA quick_check")]
                        item["integro"] = check == ["ok"]
                        item["detalhes"] = check[:3]
                        if item["integro"]:
                            tabelas = conn.execute(
                                "SELECT name FROM sqlite_master WHERE type='table' "
                                "AND name NOT LIKE 'sqlite_%' ORDER BY name"
                            ).fetchall()
                            for (tabela,) in tabelas:
                                try:
                                    item["tabelas"][tabela] = int(
                                        conn.execute('SELECT COUNT(*) FROM "' + tabela.replace('"', '""') + '"').fetchone()[0]
                                    )
                                except sqlite3.Error as erro:
                                    item["tabelas"][tabela] = "erro: " + str(erro)
                    finally:
                        conn.close()
                except (OSError, sqlite3.Error) as erro:
                    item["detalhes"] = [f"{type(erro).__name__}: {erro}"]
                bancos.append(item)
            elif arquivo.suffix.lower() in EXTENSOES_AUXILIARES or baixo.endswith(".csv.gz"):
                auxiliares.append({"arquivo": relativo, "tamanho": arquivo.stat().st_size})

    return {
        "pasta": str(raiz),
        "bancos": sorted(bancos, key=lambda x: x["arquivo"].lower()),
        "arquivos_auxiliares": sorted(auxiliares, key=lambda x: x["arquivo"].lower()),
    }


def resumir_inventario(inventario):
    linhas = [f"Pasta analisada: {inventario['pasta']}", ""]
    bancos = inventario["bancos"]
    if not bancos:
        linhas.append("Nenhum banco SQLite foi encontrado.")
    for banco in bancos:
        estado = "íntegro" if banco["integro"] else "não validado / com erro"
        linhas.append(f"Banco: {banco['arquivo']} ({estado}; {banco['tamanho']} bytes)")
        if banco["detalhes"]:
            linhas.append("  Verificação: " + "; ".join(banco["detalhes"]))
        for tabela, quantidade in banco["tabelas"].items():
            linhas.append(f"  • {tabela}: {quantidade} registro(s)")
    linhas.extend(["", f"Arquivos auxiliares encontrados: {len(inventario['arquivos_auxiliares'])}"])
    for item in inventario["arquivos_auxiliares"][:40]:
        linhas.append(f"  • {item['arquivo']} ({item['tamanho']} bytes)")
    if len(inventario["arquivos_auxiliares"]) > 40:
        linhas.append(f"  • ... e mais {len(inventario['arquivos_auxiliares']) - 40} arquivo(s)")
    return "\n".join(linhas)


def _identificador(nome):
    return '"' + str(nome).replace('"', '""') + '"'


def _colunas(conn, tabela):
    return [r[1] for r in conn.execute("PRAGMA table_xinfo(" + _identificador(tabela) + ")")
            if int(r[6] or 0) == 0]


def _chave_primaria(conn, tabela):
    info = conn.execute("PRAGMA table_info(" + _identificador(tabela) + ")").fetchall()
    return [r[1] for r in sorted((r for r in info if int(r[5] or 0) > 0),
                                 key=lambda r: int(r[5]))]


def _registro_por_chave(conn, tabela, chave, valores):
    where = " AND ".join(_identificador(c) + " IS ?" for c in chave)
    return conn.execute("SELECT * FROM " + _identificador(tabela) + " WHERE " + where,
                        tuple(valores[c] for c in chave)).fetchone()


def _fks(conn, tabela):
    linhas = conn.execute("PRAGMA foreign_key_list(" + _identificador(tabela) + ")").fetchall()
    grupos = {}
    for linha in linhas:
        grupos.setdefault(int(linha[0]), []).append(linha)
    return list(grupos.values())


def mesclar_banco_sqlite(origem, destino, *, backup=True):
    """Mescla registros de um banco antigo sem substituir linhas existentes.

    Só importa tabelas presentes nos dois bancos e com chave primária identificável.
    Chaves conflitantes, tabelas incompatíveis e dependências sem correspondência são
    relatadas, nunca resolvidas sobrescrevendo dados atuais. A origem é somente-leitura.
    """
    origem = Path(origem).expanduser().resolve()
    destino = Path(destino).expanduser().resolve()
    if not origem.is_file():
        raise FileNotFoundError(f"Banco de origem não encontrado: {origem}")
    if not destino.is_file():
        raise FileNotFoundError(f"Banco de destino não encontrado: {destino}")
    if origem == destino:
        raise ValueError("A origem e o destino são o mesmo arquivo.")

    import db_service
    ok, detalhe = db_service.verificar_integridade(origem)
    if not ok:
        raise sqlite3.DatabaseError("Banco de origem não íntegro: " + "; ".join(detalhe[:3]))
    backup_criado = str(db_service.criar_backup(destino, motivo="antes-migracao-retroativa")) if backup else None

    src = sqlite3.connect(origem.as_uri() + "?mode=ro", uri=True, timeout=30)
    dst = sqlite3.connect(str(destino), timeout=30)
    src.row_factory = sqlite3.Row
    dst.row_factory = sqlite3.Row
    inseridos = {}
    conflitos = []
    pendentes = {}
    ignoradas = []
    tabelas_origem = {r[0] for r in src.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
    tabelas_destino = {r[0] for r in dst.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
    comuns = sorted(tabelas_origem & tabelas_destino)
    try:
        dst.execute("PRAGMA foreign_keys=ON")
        violacoes_anteriores = {tuple(x) for x in dst.execute("PRAGMA foreign_key_check").fetchall()}
        dst.execute("BEGIN IMMEDIATE")
        for tabela in sorted(tabelas_origem - tabelas_destino):
            ignoradas.append({"tabela": tabela, "motivo": "tabela não existe na versão atual"})
        filas = {}
        for tabela in comuns:
            chave = _chave_primaria(src, tabela)
            colunas = sorted(set(_colunas(src, tabela)) & set(_colunas(dst, tabela)),
                             key=lambda x: _colunas(src, tabela).index(x))
            if not chave or not set(chave).issubset(colunas):
                ignoradas.append({"tabela": tabela, "motivo": "sem chave primária compatível"})
                continue
            filas[tabela] = (chave, colunas, src.execute("SELECT * FROM " + _identificador(tabela)).fetchall())

        restante = {t: list(v[2]) for t, v in filas.items()}
        progresso = True
        while progresso and any(restante.values()):
            progresso = False
            for tabela in list(restante):
                chave, colunas, _ = filas[tabela]
                fks = _fks(src, tabela)
                proxima = []
                for linha in restante[tabela]:
                    dados = dict(linha)
                    if tabela.lower() == "schema_migrations":
                        continue  # o esquema é controlado pelas migrações da versão atual
                    # Nunca importar caminhos, identidade ou rede do servidor antigo.
                    if "config" in tabela.lower():
                        chave_config = next((dados.get(k) for k in ("chave", "key", "nome")
                                             if k in dados and dados.get(k) is not None), None)
                        if chave_config is not None:
                            chave_normalizada = str(chave_config).lower().replace("_", "").replace("-", "").replace(" ", "")
                            chaves_de_conexao = {
                                "mobiledb", "mobiledbpath", "mobiledbfile", "mobileip",
                                "serverip", "ipserver", "ipservidor", "mobileport",
                                "serverport", "portaserver", "identificadorservidor", "redeipregistrado",\n                                "redeipregistradoem", "ipregistrado", "iptailscale", "urltailscale",
                                "serverid", "servidorid", "hostservidor"
                            }
                            if chave_normalizada in chaves_de_conexao:
                                continue
                    atual = _registro_por_chave(dst, tabela, chave, dados)
                    if atual is not None:
                        if all(atual[c] == dados[c] for c in colunas):
                            continue
                        conflitos.append({"tabela": tabela, "chave": [dados[c] for c in chave],
                                          "motivo": "chave já existe com conteúdo diferente"})
                        continue

                    dependencia_pendente = False
                    dependencia_invalida = False
                    for grupo in fks:
                        tabela_pai = grupo[0][2]
                        if tabela_pai not in tabelas_destino or tabela_pai not in tabelas_origem:
                            dependencia_invalida = True
                            break
                        pares = [(x[3], x[4]) for x in grupo]
                        if not all(col_filha and col_pai for col_filha, col_pai in pares):
                            dependencia_invalida = True
                            break
                        valores_fk = [dados.get(col_filha) for col_filha, _ in pares]
                        if any(v is None for v in valores_fk):
                            continue
                        chave_pai = [col_pai for _, col_pai in pares]
                        pai = _registro_por_chave(dst, tabela_pai, chave_pai,
                                                  dict(zip(chave_pai, valores_fk)))
                        if pai is None:
                            if tabela_pai in restante and any(
                                all(dict(r).get(col_pai) == valor for col_pai, valor in zip(chave_pai, valores_fk))
                                for r in restante[tabela_pai]
                            ):
                                dependencia_pendente = True
                            else:
                                dependencia_invalida = True
                            break
                        # IDs iguais não bastam: verifica se a linha referenciada representa
                        # o mesmo registro no banco antigo e no atual.
                        pai_src = _registro_por_chave(src, tabela_pai, chave_pai,
                                                     dict(zip(chave_pai, valores_fk)))
                        if pai_src is None:
                            dependencia_invalida = True
                            break
                        colunas_pai = sorted(set(_colunas(src, tabela_pai)) & set(_colunas(dst, tabela_pai)),
                                             key=lambda x: _colunas(src, tabela_pai).index(x))
                        if any(pai[c] != pai_src[c] for c in colunas_pai):
                            dependencia_invalida = True
                            break
                    # O esquema legado contém tabelas clínicas que guardam id_paciente
                    # sem declarar FOREIGN KEY. Protege esses vínculos explicitamente para
                    # não anexar uma evolução antiga a outro paciente que reutilizou o mesmo ID.
                    if not dependencia_invalida and not dependencia_pendente:
                        coluna_paciente = next((nome for nome in ("id_paciente", "paciente_id")
                                                if nome in dados and dados[nome] is not None), None)
                        if coluna_paciente and tabela.lower() != "pacientes" and "Pacientes" in tabelas_origem:
                            chave_paciente = _chave_primaria(src, "Pacientes")
                            if chave_paciente:
                                id_paciente = dados[coluna_paciente]
                                valores_paciente = {chave_paciente[0]: id_paciente}
                                paciente_destino = _registro_por_chave(dst, "Pacientes", chave_paciente,
                                                                       valores_paciente)
                                paciente_origem = _registro_por_chave(src, "Pacientes", chave_paciente,
                                                                      valores_paciente)
                                if paciente_destino is None:
                                    if paciente_origem is not None and "Pacientes" in restante and any(
                                        dict(r).get(chave_paciente[0]) == id_paciente
                                        for r in restante["Pacientes"]
                                    ):
                                        dependencia_pendente = True
                                    else:
                                        dependencia_invalida = True
                                elif paciente_origem is None:
                                    dependencia_invalida = True
                                else:
                                    colunas_paciente = sorted(
                                        set(_colunas(src, "Pacientes")) & set(_colunas(dst, "Pacientes")),
                                        key=lambda x: _colunas(src, "Pacientes").index(x)
                                    )
                                    if any(paciente_destino[col] != paciente_origem[col]
                                           for col in colunas_paciente):
                                        dependencia_invalida = True

                    if dependencia_pendente:
                        proxima.append(linha)
                        continue
                    if dependencia_invalida:
                        conflitos.append({"tabela": tabela, "chave": [dados[c] for c in chave],
                                          "motivo": "referência estrangeira ausente ou aponta para registro diferente"})
                        continue
                    nomes = ", ".join(_identificador(c) for c in colunas)
                    marcas = ", ".join("?" for _ in colunas)
                    try:
                        dst.execute("INSERT INTO " + _identificador(tabela) +
                                    " (" + nomes + ") VALUES (" + marcas + ")",
                                    tuple(dados[c] for c in colunas))
                        inseridos[tabela] = inseridos.get(tabela, 0) + 1
                        progresso = True
                    except sqlite3.IntegrityError as erro:
                        conflitos.append({"tabela": tabela, "chave": [dados[c] for c in chave],
                                          "motivo": "restrição de integridade: " + str(erro)})
                restante[tabela] = proxima

        for tabela, linhas in restante.items():
            if linhas:
                pendentes[tabela] = len(linhas)
        violacoes_novas = {tuple(x) for x in dst.execute("PRAGMA foreign_key_check").fetchall()} - violacoes_anteriores
        if violacoes_novas:
            raise sqlite3.IntegrityError("A mesclagem produziria novas violações de chave estrangeira: " +
                                         repr(list(violacoes_novas)[:5]))
        dst.commit()
    except Exception:
        dst.rollback()
        raise
    finally:
        src.close()
        dst.close()

    return {
        "origem": str(origem), "destino": str(destino), "backup": backup_criado,
        "inseridos": inseridos, "total_inseridos": sum(inseridos.values()),
        "conflitos": conflitos[:200], "total_conflitos": len(conflitos),
        "pendentes": pendentes, "tabelas_ignoradas": ignoradas,
    }


def copiar_arquivos_auxiliares(pasta_origem, diretorio_dados):
    """Preserva anexos e arquivos auxiliares sem substituir dados já existentes.

    Anexos de pacientes voltam para a pasta canônica arquivos_pacientes.
    Planilhas, catálogos, PDFs e imagens restantes ficam em
    importados_versoes_anteriores, mantendo a estrutura relativa para conferência.
    """
    import shutil

    origem = Path(pasta_origem).expanduser().resolve()
    destino_dados = Path(diretorio_dados).expanduser().resolve()
    if not origem.is_dir():
        raise FileNotFoundError(f"Pasta de origem não encontrada: {origem}")
    if origem == destino_dados or origem in destino_dados.parents or destino_dados in origem.parents:
        raise ValueError("A pasta selecionada não pode ser a própria pasta de dados nem conter/estar dentro dela.")

    copiados = []
    iguais = []
    conflitos = []
    erros = []
    for atual, diretorios, arquivos in os.walk(origem):
        diretorios[:] = [d for d in diretorios if d.lower() not in IGNORAR]
        base = Path(atual)
        for nome in arquivos:
            arquivo = base / nome
            baixo = nome.lower()
            if baixo.endswith((".db", ".sqlite", ".sqlite3", ".db-wal", ".db-shm", ".db-journal")):
                continue
            if not (arquivo.suffix.lower() in EXTENSOES_AUXILIARES or baixo.endswith(".csv.gz")):
                continue
            relativo = arquivo.relative_to(origem)
            partes = relativo.parts
            if any(p.lower() == "arquivos_pacientes" for p in partes[:-1]):
                indice = next(i for i, p in enumerate(partes[:-1]) if p.lower() == "arquivos_pacientes")
                destino = destino_dados / "arquivos_pacientes" / Path(*partes[indice + 1:])
            else:
                destino = destino_dados / "importados_versoes_anteriores" / relativo
            try:
                destino.parent.mkdir(parents=True, exist_ok=True)
                if destino.exists():
                    try:
                        mesmo = destino.is_file() and arquivo.is_file() and destino.stat().st_size == arquivo.stat().st_size
                        if mesmo:
                            import hashlib
                            def digest(caminho):
                                h = hashlib.sha256()
                                with open(caminho, "rb") as stream:
                                    for bloco in iter(lambda: stream.read(1024 * 1024), b""):
                                        h.update(bloco)
                                return h.digest()
                            mesmo = digest(destino) == digest(arquivo)
                    except OSError:
                        mesmo = False
                    if mesmo:
                        iguais.append(str(relativo))
                    else:
                        conflitos.append({"arquivo": str(relativo), "destino": str(destino),
                                          "motivo": "já existe arquivo diferente; destino preservado"})
                    continue
                shutil.copy2(arquivo, destino)
                copiados.append(str(relativo))
            except OSError as erro:
                erros.append({"arquivo": str(relativo), "erro": str(erro)})
    return {
        "copiados": copiados, "total_copiados": len(copiados),
        "iguais": iguais, "total_iguais": len(iguais),
        "conflitos": conflitos, "total_conflitos": len(conflitos),
        "erros": erros, "total_erros": len(erros),
    }
