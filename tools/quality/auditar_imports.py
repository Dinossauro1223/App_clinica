"""Inventário estático de imports, ciclos e empacotamento do NutriLab.

Não importa nem executa módulos do aplicativo. Não remove dependências e não
declara pacotes como dispensáveis: imports dinâmicos e módulos do PyInstaller
exigem revisão humana. Uso: python tools/quality/auditar_imports.py [--raiz .] [--json arquivo.json]
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

IGNORAR = {".git", ".venv", "venv", "__pycache__", "build", "dist", "node_modules"}
ARQUIVOS_DEPENDENCIAS = ("requirements.txt", "requirements-build.txt")
CHAMADAS_DINAMICAS = {"__import__", "import_module", "find_spec", "exec_module"}


def arquivos_python(raiz: Path) -> list[Path]:
    return sorted(p for p in raiz.rglob("*.py")
                  if not any(parte in IGNORAR for parte in p.relative_to(raiz).parts))


def _partes_modulo(raiz: Path, arquivo: Path) -> list[str]:
    """Converte caminhos de módulo em nomes importáveis, incluindo layout src/."""
    partes = list(arquivo.relative_to(raiz).with_suffix("").parts)
    if partes and partes[0] == "src":
        partes.pop(0)
    if partes and partes[-1] == "__init__":
        partes.pop()
    return partes


def indice_modulos(raiz: Path, arquivos: list[Path]) -> dict[str, Path]:
    indice = {}
    for arquivo in arquivos:
        partes = _partes_modulo(raiz, arquivo)
        if partes:
            indice[".".join(partes)] = arquivo
    return indice


def analisar_arquivo(raiz: Path, arquivo: Path):
    try:
        arvore = ast.parse(arquivo.read_text(encoding="utf-8"), filename=str(arquivo))
    except (OSError, UnicodeError, SyntaxError) as exc:
        return [], [], [], [{"arquivo": arquivo.relative_to(raiz).as_posix(),
                             "erro": f"{type(exc).__name__}: {exc}"}]
    imports, imports_topo, dinamicos, erros = [], [], [], []
    partes_modulo = _partes_modulo(raiz, arquivo)
    pacote = partes_modulo if arquivo.name == '__init__.py' else partes_modulo[:-1]
    class Coletor(ast.NodeVisitor):
        def __init__(self): self.em_funcao = 0
        def visit_FunctionDef(self, no):
            self.em_funcao += 1
            self.generic_visit(no)
            self.em_funcao -= 1
        visit_AsyncFunctionDef = visit_FunctionDef
        def registrar(self, itens):
            imports.extend(itens)
            if self.em_funcao == 0: imports_topo.extend(itens)
        def visit_Import(self, no):
            self.registrar([(alias.name, no.lineno) for alias in no.names])
        def visit_ImportFrom(self, no):
            if no.level:
                base = list(pacote[:max(0, len(pacote) - no.level + 1)])
                if no.module: base.extend(no.module.split('.'))
                nome = '.'.join(base)
            else: nome = no.module or ''
            itens = []
            if nome:
                itens.append((nome, no.lineno))
                itens.extend((nome + '.' + alias.name, no.lineno) for alias in no.names if alias.name != '*')
            elif no.level:
                base = '.'.join(pacote[:max(0, len(pacote) - no.level + 1)])
                itens.extend(('.'.join(p for p in (base, alias.name) if p), no.lineno) for alias in no.names if alias.name != '*')
            self.registrar(itens)
        def visit_Call(self, no):
            func = no.func
            nome = func.attr if isinstance(func, ast.Attribute) else (func.id if isinstance(func, ast.Name) else '')
            if nome in CHAMADAS_DINAMICAS:
                dinamicos.append({'arquivo': arquivo.relative_to(raiz).as_posix(), 'linha': no.lineno, 'chamada': nome})
            self.generic_visit(no)
    Coletor().visit(arvore)
    return imports, imports_topo, dinamicos, erros


def normalizar_nome_pacote(nome: str) -> str:
    """Normaliza nomes conforme a equivalência PEP 503."""
    return re.sub(r"[-_.]+", "-", nome).lower()


def ler_pins(raiz: Path) -> dict:
    """Lê requirements e includes recursivos sem instalar nem resolver pacotes."""
    pins = {}
    visitados = set()

    def visitar(caminho: Path):
        caminho = caminho.resolve()
        if caminho in visitados or not caminho.is_file():
            return
        visitados.add(caminho)
        try:
            linhas = caminho.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeError):
            return
        for original in linhas:
            linha = original.split("#", 1)[0].strip()
            if not linha:
                continue
            if linha.startswith(("-r ", "--requirement ")):
                incluir = linha.split(None, 1)[1].strip()
                if incluir:
                    visitar(caminho.parent / incluir)
                continue
            if linha.startswith(("-", "[")):
                continue
            trecho = linha.split(";", 1)[0].strip()
            # PEP 508: nome[extras] @ URL ou nome com especificador de versão.
            correspondencia = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)", trecho)
            if not correspondencia:
                continue
            pacote = normalizar_nome_pacote(correspondencia.group(1))
            pins.setdefault(pacote, []).append(caminho.relative_to(raiz.resolve()).as_posix())

    for nome in ARQUIVOS_DEPENDENCIAS:
        visitar(raiz / nome)
    return pins


def construir_relatorio(raiz: Path) -> dict:
    arquivos = arquivos_python(raiz)
    indice = indice_modulos(raiz, arquivos)
    modulos_locais = set(indice)
    modulos_por_nome_curto = defaultdict(list)
    for modulo in modulos_locais:
        modulos_por_nome_curto[modulo.rsplit(".", 1)[-1]].append(modulo)
    grafo = defaultdict(set)
    grafo_importacao = defaultdict(set)
    externos, externos_producao, externos_testes, dinamicos, erros = set(), set(), set(), [], []
    ambiguos_locais = []
    stdlib = getattr(sys, "stdlib_module_names", set())
    for arquivo in arquivos:
        partes = _partes_modulo(raiz, arquivo)
        modulo_origem = ".".join(partes)
        imports, imports_topo, encontrados, falhas = analisar_arquivo(raiz, arquivo)
        dinamicos.extend(encontrados)
        erros.extend(falhas)
        for nome, linha in imports_topo:
            topo = nome.split('.', 1)[0]
            destino = nome if nome in modulos_locais else None
            if destino is None and len(modulos_por_nome_curto.get(topo, ())) == 1:
                destino = modulos_por_nome_curto[topo][0]
            if destino: grafo_importacao[modulo_origem].add(destino)
        for nome, linha in imports:
            topo = nome.split('.', 1)[0]
            if nome in modulos_locais:
                destino = nome
            elif topo in {m.split(".", 1)[0] for m in modulos_locais}:
                destino = next((m for m in modulos_locais if m.split(".", 1)[0] == topo), None)
            elif len(modulos_por_nome_curto.get(topo, ())) == 1:
                # Reconhece imports por basename quando um pacote local é adicionado
                # ao sys.path em runtime (ex.: tests/test_mapa.py ou tools/quality/...).
                destino = modulos_por_nome_curto[topo][0]
            else:
                destino = None
            if destino:
                grafo[modulo_origem].add(destino)
            elif len(modulos_por_nome_curto.get(topo, ())) > 1:
                # Há mais de um módulo local com esse basename. Sem conhecer o
                # sys.path efetivo, não é seguro classificá-lo como dependência externa.
                ambiguos_locais.append({
                    "arquivo": arquivo.relative_to(raiz).as_posix(),
                    "linha": linha,
                    "import": nome,
                    "candidatos": sorted(modulos_por_nome_curto[topo]),
                })
            elif topo not in stdlib and topo not in {"__future__"}:
                externos.add(topo)
                destino_externos = externos_testes if "tests" in arquivo.relative_to(raiz).parts else externos_producao
                destino_externos.add(topo)
    # Componentes fortemente conexos: ciclos reais, não apenas arestas recíprocas.
    def encontrar_ciclos(grafo_alvo):
        indice_seq, pilha, em_pilha, indices, baixos, ciclos = 0, [], set(), {}, {}, []
        def visitar(no):
            nonlocal indice_seq
            indices[no] = baixos[no] = indice_seq
            indice_seq += 1
            pilha.append(no)
            em_pilha.add(no)
            for vizinho in grafo_alvo.get(no, ()):
                if vizinho not in indices:
                    visitar(vizinho)
                    baixos[no] = min(baixos[no], baixos[vizinho])
                elif vizinho in em_pilha: baixos[no] = min(baixos[no], indices[vizinho])
            if baixos[no] == indices[no]:
                componente = []
                while True:
                    item = pilha.pop()
                    em_pilha.remove(item)
                    componente.append(item)
                    if item == no: break
                if len(componente) > 1 or no in grafo_alvo.get(no, ()): ciclos.append(sorted(componente))
        for modulo in sorted(modulos_locais):
            if modulo not in indices: visitar(modulo)
        return ciclos
    ciclos = encontrar_ciclos(grafo)
    ciclos_importacao_topo = encontrar_ciclos(grafo_importacao)
    pins = ler_pins(raiz)
    spec = raiz / "packaging" / "desktop" / "app_clinica.spec"
    if not spec.is_file():
        spec = raiz / "app_clinica.spec"
    hiddenimports = []
    if spec.is_file():
        try:
            arvore = ast.parse(spec.read_text(encoding="utf-8"))
            for no in ast.walk(arvore):
                if isinstance(no, ast.keyword) and no.arg == "hiddenimports" and isinstance(no.value, (ast.List, ast.Tuple)):
                    hiddenimports = [x.value for x in no.value.elts if isinstance(x, ast.Constant) and isinstance(x.value, str)]
        except (OSError, SyntaxError, UnicodeError) as exc:
            erros.append({"arquivo": spec.relative_to(raiz).as_posix(), "erro": f"{type(exc).__name__}: {exc}"})
    return {
        "aviso": "Inventário estático. Imports dinâmicos, aliases e módulos carregados por plugins podem não ser resolvidos. Não use este relatório isoladamente para remover dependências.",
        "arquivos_python": len(arquivos),
        "modulos_locais": len(modulos_locais),
        "arestas_import_local": sum(len(v) for v in grafo.values()),
        "ciclos_import_local": ciclos,
        "ciclos_importacao_topo": ciclos_importacao_topo,
        "imports_externos_modulos": sorted(externos),
        "imports_locais_ambiguos": sorted(
            ambiguos_locais, key=lambda item: (item["arquivo"], item["linha"], item["import"])
        ),
        "imports_externos_producao": sorted(externos_producao),
        "imports_externos_testes": sorted(externos_testes),
        "arquivos_python_producao": sum("tests" not in p.relative_to(raiz).parts for p in arquivos),
        "arquivos_python_testes": sum("tests" in p.relative_to(raiz).parts for p in arquivos),
        "dependencias_declaradas": pins,
        "hiddenimports_pyinstaller": sorted(hiddenimports),
        "carregamentos_dinamicos": sorted(dinamicos, key=lambda x: (x["arquivo"], x["linha"])),
        "erros_leitura": erros,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Inventário estático de imports e dependências.")
    parser.add_argument("--raiz", default=".", help="raiz do repositório")
    parser.add_argument("--json", dest="json_saida", help="grava relatório JSON")
    args = parser.parse_args(argv)
    raiz = Path(args.raiz).resolve()
    relatorio = construir_relatorio(raiz)
    print("NutriLab — inventário estático de imports")
    print(f"Arquivos Python: {relatorio['arquivos_python']}")
    print(f"Módulos locais: {relatorio['modulos_locais']}")
    print(f"Arestas de imports locais: {relatorio['arestas_import_local']}")
    print(f"Ciclos no inventário completo: {len(relatorio['ciclos_import_local'])}")
    for ciclo in relatorio["ciclos_import_local"]:
        print("  CICLO: " + " -> ".join(ciclo))
    print(f"Ciclos durante a importação inicial: {len(relatorio['ciclos_importacao_topo'])}")
    for ciclo in relatorio["ciclos_importacao_topo"]:
        print("  CICLO NO IMPORT INICIAL: " + " -> ".join(ciclo))
    print("Módulos externos na aplicação: " + ", ".join(relatorio["imports_externos_producao"]))
    print("Módulos externos nos testes: " + ", ".join(relatorio["imports_externos_testes"]))
    print(f"Imports locais ambíguos para revisão: {len(relatorio['imports_locais_ambiguos'])}")
    for item in relatorio["imports_locais_ambiguos"]:
        candidatos = ", ".join(item["candidatos"])
        print(f"  AMBÍGUO: {item['arquivo']}:{item['linha']} import {item['import']} -> {candidatos}")
    print(f"Carregamentos dinâmicos para revisão: {len(relatorio['carregamentos_dinamicos'])}")
    print(relatorio["aviso"])
    if args.json_saida:
        destino = Path(args.json_saida)
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(json.dumps(relatorio, ensure_ascii=False, indent=2), encoding="utf-8")
    return 1 if relatorio["erros_leitura"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
