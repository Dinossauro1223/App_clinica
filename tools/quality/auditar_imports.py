"""Inventário estático de imports, ciclos e empacotamento do NutriLab.

Não importa nem executa módulos do aplicativo. Não remove dependências e não
declara pacotes como dispensáveis: imports dinâmicos e módulos do PyInstaller
exigem revisão humana. Uso: python tools/quality/auditar_imports.py [--raiz .] [--json arquivo.json]
"""
from __future__ import annotations

import argparse
import ast
import json
import sys
from collections import defaultdict
from pathlib import Path

IGNORAR = {".git", ".venv", "venv", "__pycache__", "build", "dist", "node_modules"}
ARQUIVOS_DEPENDENCIAS = ("requirements.txt", "requirements-build.txt")
CHAMADAS_DINAMICAS = {"__import__", "import_module", "find_spec", "exec_module"}


def arquivos_python(raiz: Path) -> list[Path]:
    return sorted(p for p in raiz.rglob("*.py")
                  if not any(parte in IGNORAR for parte in p.relative_to(raiz).parts))


def indice_modulos(raiz: Path, arquivos: list[Path]) -> dict[str, Path]:
    indice = {}
    for arquivo in arquivos:
        relativo = arquivo.relative_to(raiz).with_suffix("")
        partes = list(relativo.parts)
        if partes[-1] == "__init__":
            partes.pop()
        if partes:
            indice[".".join(partes)] = arquivo
    return indice


def analisar_arquivo(raiz: Path, arquivo: Path):
    try:
        arvore = ast.parse(arquivo.read_text(encoding="utf-8"), filename=str(arquivo))
    except (OSError, UnicodeError, SyntaxError) as exc:
        return [], [], [{"arquivo": arquivo.relative_to(raiz).as_posix(),
                         "erro": f"{type(exc).__name__}: {exc}"}]
    imports, dinamicos, erros = [], [], []
    pacote = arquivo.relative_to(raiz).with_suffix("").parts[:-1]
    if arquivo.name == "__init__.py":
        pacote = arquivo.relative_to(raiz).parent.parts
    for no in ast.walk(arvore):
        if isinstance(no, ast.Import):
            imports.extend((alias.name, no.lineno) for alias in no.names)
        elif isinstance(no, ast.ImportFrom):
            if no.level:
                base = list(pacote[:max(0, len(pacote) - no.level + 1)])
                if no.module:
                    base.extend(no.module.split("."))
                nome = ".".join(base)
            else:
                nome = no.module or ""
            if nome:
                imports.append((nome, no.lineno))
                for alias in no.names:
                    if alias.name != "*":
                        imports.append((nome + "." + alias.name, no.lineno))
            elif no.level:
                base = ".".join(pacote[:max(0, len(pacote) - no.level + 1)])
                for alias in no.names:
                    if alias.name != "*":
                        imports.append((".".join(p for p in (base, alias.name) if p), no.lineno))
        elif isinstance(no, ast.Call):
            func = no.func
            nome = func.attr if isinstance(func, ast.Attribute) else (
                func.id if isinstance(func, ast.Name) else "")
            if nome in CHAMADAS_DINAMICAS:
                dinamicos.append({"arquivo": arquivo.relative_to(raiz).as_posix(),
                                  "linha": no.lineno, "chamada": nome})
    return imports, dinamicos, erros


def ler_pins(raiz: Path) -> dict:
    pins = {}
    for nome in ARQUIVOS_DEPENDENCIAS:
        caminho = raiz / nome
        if not caminho.is_file():
            continue
        for linha in caminho.read_text(encoding="utf-8").splitlines():
            linha = linha.split("#", 1)[0].strip()
            if not linha or linha.startswith(("-", "[")):
                continue
            trecho = linha.split(";", 1)[0].strip()
            for operador in ("==", ">=", "<=", "~=", "!=", ">", "<"):
                if operador in trecho:
                    pacote = trecho.split(operador, 1)[0].strip()
                    if pacote:
                        pins.setdefault(pacote.lower().replace("_", "-"), []).append(nome)
                    break
    return pins


def construir_relatorio(raiz: Path) -> dict:
    arquivos = arquivos_python(raiz)
    indice = indice_modulos(raiz, arquivos)
    modulos_locais = set(indice)
    grafo = defaultdict(set)
    externos, externos_producao, externos_testes, dinamicos, erros = set(), set(), set(), [], []
    stdlib = getattr(sys, "stdlib_module_names", set())
    for arquivo in arquivos:
        origem = arquivo.relative_to(raiz).with_suffix("")
        partes = list(origem.parts)
        if partes[-1] == "__init__":
            partes.pop()
        modulo_origem = ".".join(partes)
        imports, encontrados, falhas = analisar_arquivo(raiz, arquivo)
        dinamicos.extend(encontrados)
        erros.extend(falhas)
        for nome, linha in imports:
            topo = nome.split(".", 1)[0]
            if nome in modulos_locais:
                destino = nome
            elif topo in {m.split(".", 1)[0] for m in modulos_locais}:
                destino = next((m for m in modulos_locais if m.split(".", 1)[0] == topo), None)
            else:
                destino = None
            if destino:
                grafo[modulo_origem].add(destino)
            elif topo not in stdlib and topo not in {"__future__"}:
                externos.add(topo)
                destino_externos = externos_testes if "tests" in arquivo.relative_to(raiz).parts else externos_producao
                destino_externos.add(topo)
    # Componentes fortemente conexos: ciclos reais, não apenas arestas recíprocas.
    indice_seq, pilha, em_pilha, indices, baixos, ciclos = 0, [], set(), {}, {}, []

    def visitar(no):
        nonlocal indice_seq
        indices[no] = baixos[no] = indice_seq
        indice_seq += 1
        pilha.append(no)
        em_pilha.add(no)
        for vizinho in grafo.get(no, ()):
            if vizinho not in indices:
                visitar(vizinho)
                baixos[no] = min(baixos[no], baixos[vizinho])
            elif vizinho in em_pilha:
                baixos[no] = min(baixos[no], indices[vizinho])
        if baixos[no] == indices[no]:
            componente = []
            while True:
                item = pilha.pop()
                em_pilha.remove(item)
                componente.append(item)
                if item == no:
                    break
            if len(componente) > 1 or no in grafo.get(no, ()):
                ciclos.append(sorted(componente))

    for modulo in sorted(modulos_locais):
        if modulo not in indices:
            visitar(modulo)
    pins = ler_pins(raiz)
    spec = raiz / "app_clinica.spec"
    hiddenimports = []
    if spec.is_file():
        try:
            arvore = ast.parse(spec.read_text(encoding="utf-8"))
            for no in ast.walk(arvore):
                if isinstance(no, ast.keyword) and no.arg == "hiddenimports" and isinstance(no.value, (ast.List, ast.Tuple)):
                    hiddenimports = [x.value for x in no.value.elts if isinstance(x, ast.Constant) and isinstance(x.value, str)]
        except (OSError, SyntaxError, UnicodeError) as exc:
            erros.append({"arquivo": "app_clinica.spec", "erro": f"{type(exc).__name__}: {exc}"})
    return {
        "aviso": "Inventário estático. Imports dinâmicos, aliases e módulos carregados por plugins podem não ser resolvidos. Não use este relatório isoladamente para remover dependências.",
        "arquivos_python": len(arquivos),
        "modulos_locais": len(modulos_locais),
        "arestas_import_local": sum(len(v) for v in grafo.values()),
        "ciclos_import_local": ciclos,
        "imports_externos_modulos": sorted(externos),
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
    print(f"Ciclos: {len(relatorio['ciclos_import_local'])}")
    for ciclo in relatorio["ciclos_import_local"]:
        print("  CICLO: " + " -> ".join(ciclo))
    print("Módulos externos na aplicação: " + ", ".join(relatorio["imports_externos_producao"]))
    print("Módulos externos nos testes: " + ", ".join(relatorio["imports_externos_testes"]))
    print(f"Carregamentos dinâmicos para revisão: {len(relatorio['carregamentos_dinamicos'])}")
    print(relatorio["aviso"])
    if args.json_saida:
        destino = Path(args.json_saida)
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(json.dumps(relatorio, ensure_ascii=False, indent=2), encoding="utf-8")
    return 1 if relatorio["erros_leitura"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
