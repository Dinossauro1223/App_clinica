# -*- mode: python ; coding: utf-8 -*-

import os
import customtkinter

# Funciona tanto pelo caminho canonico (packaging/desktop) quanto pelo
# wrapper legado da raiz. Todos os caminhos de entrada ficam ancorados no repo.
PASTA_SPEC = os.path.abspath(SPECPATH)
if (os.path.basename(PASTA_SPEC).lower() == "desktop"
        and os.path.basename(os.path.dirname(PASTA_SPEC)).lower() == "packaging"):
    RAIZ = os.path.abspath(os.path.join(PASTA_SPEC, "..", ".."))
else:
    RAIZ = PASTA_SPEC
os.chdir(RAIZ)

# O banco-modelo é criado a partir do esquema + migrações do código, sem exigir
# clinica.db local e sem incluir dados de pacientes.
MODELO_BANCO = os.path.join(RAIZ, 'modelo_banco', 'clinica.db')
if not os.path.isfile(MODELO_BANCO):
    raise SystemExit(
        "Banco inicial ausente. Execute: python tools\\gerar_banco_modelo.py "
        "(nao e necessario possuir clinica.db)."
    )

PASTA_CAMADAS = os.path.join(RAIZ, 'assets', 'branding', 'identidade', 'renderizados')
if not os.path.isfile(os.path.join(PASTA_CAMADAS, 'folhas.json')):
    raise SystemExit(
        "Camadas da tela inicial ausentes. Execute: python tools\\\\gerar_identidade_visual.py."
    )

ARQUIVO_LMS_OMS = os.path.join(RAIZ, 'data', 'references', 'oms', 'oms_lms_pediatricos.csv')
if not os.path.isfile(os.path.join(RAIZ, ARQUIVO_LMS_OMS)):
    raise SystemExit("Tabela LMS oficial OMS ausente: data\\references\\oms\\oms_lms_pediatricos.csv")
ARQUIVO_CLASSIFICACOES_OMS = os.path.join(RAIZ, 'data', 'references', 'oms', 'oms_classificacoes_pediatricas.json')
if not os.path.isfile(os.path.join(RAIZ, ARQUIVO_CLASSIFICACOES_OMS)):
    raise SystemExit("Pontos de corte OMS ausentes: data\\references\\oms\\oms_classificacoes_pediatricas.json")

CUSTOMTKINTER_PATH = os.path.dirname(customtkinter.__file__)

# Os componentes SVG são renderizados em camadas RGBA antes da compilação,
# tanto no CI quanto pelo inicializador local.
ARQUIVOS_DATA = [
    (CUSTOMTKINTER_PATH, 'customtkinter'),
    (os.path.join(RAIZ, 'assets', 'images', 'tela_inicial', 'nutrilab_splash.jpg'), 'assets/images/tela_inicial'),
    (os.path.join(RAIZ, 'assets', 'branding', 'identidade', 'nutrilab_identidade.png'), 'assets/branding/identidade'),
    (os.path.join(RAIZ, 'assets', 'branding', 'identidade', 'nutrilab.ico'), 'assets/branding/identidade'),
    (os.path.join(RAIZ, 'assets', 'images', 'escalas_visita'), 'assets/images/escalas_visita'),
    (PASTA_CAMADAS, 'identidade_camadas'),
    (os.path.join(RAIZ, 'mobile', 'servidor.py'), 'mobile'),
    (os.path.join(RAIZ, 'mobile', 'version.properties'), 'mobile'),
    (os.path.join(RAIZ, 'mobile', 'static'), 'mobile/static'),
    (os.path.join(RAIZ, 'exemplo_visitas'), 'exemplo_visitas'),
    (MODELO_BANCO, 'modelo_banco'),
    (os.path.join(RAIZ, 'data', 'rules', 'regras_exames_complementares.json'), 'data/rules'),
    (os.path.join(RAIZ, 'data', 'catalogs', 'exames'), 'data/catalogs/exames'),
    (os.path.join(RAIZ, 'data', 'catalogs', 'condutas_internas'), 'data/catalogs/condutas_internas'),
    (os.path.join(RAIZ, 'data', 'catalogs', 'sintomas'), 'data/catalogs/sintomas'),
    (os.path.join(RAIZ, 'data', 'catalogs', 'prescricoes'), 'data/catalogs/prescricoes'),
    (os.path.join(RAIZ, 'data', 'catalogs', 'condutas_alta'), 'data/catalogs/condutas_alta'),
    (ARQUIVO_LMS_OMS, 'data/references/oms'),
    (ARQUIVO_CLASSIFICACOES_OMS, 'data/references/oms'),
]

# GIF animado da abertura: incluído somente quando o arquivo multiquadro
# verdadeiro estiver presente no projeto. O JPG continua como fallback.
for NOME_GIF_ABERTURA in ("nutrilab_splash.gif", "NUTRILAB_logo.gif"):
    CAMINHO_GIF_ABERTURA = os.path.join(
        RAIZ, "assets", "images", "tela_inicial", NOME_GIF_ABERTURA
    )
    if os.path.isfile(CAMINHO_GIF_ABERTURA):
        ARQUIVOS_DATA.append((
            CAMINHO_GIF_ABERTURA, "assets/images/tela_inicial"
        ))

# A animação de marca oficial está na raiz do projeto e é instalada junto
# dos demais recursos da tela inicial para ser localizada em builds PyInstaller.
ARQUIVO_GIF_ABERTURA_OFICIAL = os.path.join(
    RAIZ, "NUTRILAB_broto_logo_loop_HD_2segundos.gif"
)
if os.path.isfile(ARQUIVO_GIF_ABERTURA_OFICIAL):
    ARQUIVOS_DATA.append((
        ARQUIVO_GIF_ABERTURA_OFICIAL, "assets/images/tela_inicial"
    ))
# O pacote standalone do servidor é embutido como instalador, mas instalado
# em pasta versionada fora do executável desktop no primeiro uso.
ARQUIVO_PACOTE_SERVIDOR = os.path.join(
    RAIZ, "Distribuicao", "NutriLab-Servidor.zip"
)
if os.path.isfile(ARQUIVO_PACOTE_SERVIDOR):
    ARQUIVOS_DATA.append((ARQUIVO_PACOTE_SERVIDOR, "compartilhamento"))

# A base completa é fornecida/instalada localmente sob as condições da fonte.
# O arquivo é ignorado pelo Git para evitar redistribuição não autorizada.
ARQUIVO_TBCA_NATIVA = os.path.join(RAIZ, 'dados', 'tbca_2024.csv.gz')
if os.path.isfile(os.path.join(RAIZ, ARQUIVO_TBCA_NATIVA)):
    ARQUIVOS_DATA.append((ARQUIVO_TBCA_NATIVA, 'dados'))

DATAS = [
    (origem, destino)
    for origem, destino in ARQUIVOS_DATA
    if os.path.exists(os.path.join(RAIZ, origem))
]

CAMINHO_ICONE = os.path.join(RAIZ, 'assets', 'branding', 'identidade', 'nutrilab.ico')
ICONE = CAMINHO_ICONE if os.path.isfile(CAMINHO_ICONE) else None

a = Analysis(
    [os.path.join(RAIZ, 'main.py')],
    pathex=[RAIZ, os.path.join(RAIZ, 'src')],
    binaries=[],
    datas=DATAS,
    hiddenimports=[
        # hashlib importa _hashlib dinamicamente; sem o módulo C do OpenSSL,
        # PBKDF2 cai no fallback Python e bloqueia a inicialização do servidor.
        '_hashlib',
        'mapa_export', 'mapa_graficos', 'graficos_ui', 'graficos_layout', 'graficos_nativos', 'graficos_pintor',
        'configuracoes_ui', 'caracteristicas_nutricionais_ui', 'mobile_ui', 'almox_ui', 'gestao_alimentar_ui', 'inicio_ui', 'fechamento_ui',
        'ficha_dieta_clinica', 'ficha_dieta_clinica_ui',
        'monitoramento_glicemico', 'monitoramento_pressao',
        'anexos_pacientes',
        'nrs_ui', 'avaliacao_ui', 'pediatria_oms',
        'openpyxl', 'matplotlib.backends.backend_agg', 'matplotlib.backends.backend_tkagg',
        'condutas_documentos_docx', 'docx', 'docxcompose', 'pdf2word_pro',
        'pdfplumber', 'pypdf', 'pypdfium2',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[os.path.join(RAIZ, 'runtime_update_check.py')],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='NutriLab',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    icon=ICONE,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='NutriLab',
)
