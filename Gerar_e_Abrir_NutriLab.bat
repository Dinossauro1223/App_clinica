@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"
title NutriLab - inicializador e compilador

set "RAIZ=%~dp0"
set "SAIDA=%~dp0Executavel do programa"
set "EXE=%SAIDA%\NutriLab.exe"
set "APK=%RAIZ%mobile\apk\saida\NutriLab-Mobile.apk"
set "DISTDIR=%RAIZ%Distribuicao"
set "SERVER_ZIP=%DISTDIR%\NutriLab-Servidor.zip"
set "COMPARTILHAR=%SAIDA%\_internal\compartilhamento"
set "LOGDIR=%~dp0logs"
set "LOG=%LOGDIR%\compilacao_local.log"
set "PY_CMD="
rem Versão do servidor HTTP é independente da versão do APK e do desktop.
rem A versão funcional do serviço vem somente do arquivo canônico do repositório.
set "NUTRILAB_SERVER_VERSION="
if not exist "mobile\server_version.properties" goto ERRO_VERSAO_SERVIDOR
for /f "tokens=1,* delims==" %%A in ('findstr /b "version=" "mobile\server_version.properties"') do if /I "%%A"=="version" set "NUTRILAB_SERVER_VERSION=%%B"
if not defined NUTRILAB_SERVER_VERSION goto ERRO_VERSAO_SERVIDOR
if not defined NUTRILAB_SERVER_BUILD (
    for /f "delims=" %%S in ('git -C "%~dp0" rev-parse HEAD 2^>nul') do set "NUTRILAB_SERVER_BUILD=%%S"
)
if not defined NUTRILAB_SERVER_BUILD set "NUTRILAB_SERVER_BUILD=local"
set "PYTHON_USER_DIR=%LOCALAPPDATA%\Programs\Python\Python312"
set "MODO_SOMENTE_DESKTOP="
if /I "%~1"=="/somente-desktop" set "MODO_SOMENTE_DESKTOP=1"

rem Atualizacao automatica ocorre dentro do executavel por runtime hook.
rem Este launcher e usado para primeira instalacao, recompilacao e pos-atualizacao.
if /I "%~1"=="/apos-atualizacao" goto COMPILAR
if /I "%~1"=="/recompilar" goto COMPILAR
if /I "%~1"=="/recompilar-sem-abrir" goto COMPILAR
if defined MODO_SOMENTE_DESKTOP goto COMPILAR
if defined NUTRILAB_SKIP_UPDATE goto VERIFICAR_EXE
if exist "%EXE%" goto VERIFICAR_EXE

:COMPILAR
echo.
echo ============================================================
echo NutriLab - preparacao e compilacao
echo ============================================================
echo Pasta do programa: "%SAIDA%"
echo Nenhum ambiente virtual sera criado.
if defined MODO_SOMENTE_DESKTOP echo Modo rapido: reutilizando o APK e o pacote do servidor existentes.
echo O cache de compilacao do PyInstaller sera preservado.
echo.

if not exist "packaging\desktop\app_clinica.spec" goto ERRO_FONTE
if not exist "requirements-build.txt" goto ERRO_FONTE
if not exist "tools\gerar_banco_modelo.py" goto ERRO_FONTE
if not exist "tools\gerar_identidade_visual.py" goto ERRO_FONTE
if not exist "tools\instalar_pacote_desktop.py" goto ERRO_FONTE
if not exist "tools\sync_mobile_assets.py" goto ERRO_FONTE
if not exist "tools\build\configurar_fonttools_windows.py" goto ERRO_FONTE

call :LOCALIZAR_PYTHON
if not defined PY_CMD call :INSTALAR_PYTHON
if not defined PY_CMD goto ERRO_PYTHON

if not exist "%LOGDIR%" mkdir "%LOGDIR%"
echo ============================================================ > "%LOG%"
echo Compilacao local do NutriLab - %DATE% %TIME% >> "%LOG%"
echo Diretorio: %CD% >> "%LOG%"
echo ============================================================ >> "%LOG%"

echo [1/10] Verificando/instalando dependencias...
call %PY_CMD% -m pip --version >> "%LOG%" 2>&1
if errorlevel 1 goto ERRO_PIP
call %PY_CMD% -m pip install -r requirements-build.txt >> "%LOG%" 2>&1
if errorlevel 1 goto ERRO_DEPENDENCIAS
echo Ajustando FontTools para usar a implementação Python, sem DLL Cython problemática...
call %PY_CMD% tools\build\configurar_fonttools_windows.py >> "%LOG%" 2>&1
if errorlevel 1 goto ERRO_DEPENDENCIAS

echo.
echo [2/10] Sincronizando imagens canonicas com o mobile...
if defined MODO_SOMENTE_DESKTOP goto PULAR_SYNC_ASSETS_MOBILE
call %PY_CMD% tools\sync_mobile_assets.py --write >> "%LOG%" 2>&1
if errorlevel 1 goto ERRO_ASSETS_MOBILE
:PULAR_SYNC_ASSETS_MOBILE

echo.
echo [3/10] Gerando identidade visual...
call %PY_CMD% tools\gerar_identidade_visual.py >> "%LOG%" 2>&1
if errorlevel 1 goto ERRO_IDENTIDADE
if not exist "assets\branding\identidade\renderizados\folhas.json" goto ERRO_IDENTIDADE
if not exist "assets\branding\identidade\nutrilab_identidade.png" goto ERRO_IDENTIDADE
if not exist "assets\branding\identidade\nutrilab_icone.png" goto ERRO_IDENTIDADE
if not exist "assets\branding\identidade\nutrilab.ico" goto ERRO_IDENTIDADE

echo.
echo [4/10] Executando testes prioritarios e contrato de distribuicao...
call %PY_CMD% -m unittest discover -s tests -p "test_svg_pipeline.py" -v >> "%LOG%" 2>&1
if errorlevel 1 goto ERRO_TESTES
call %PY_CMD% -m unittest discover -s tests -p "test_launcher_bootstrap.py" -v >> "%LOG%" 2>&1
if errorlevel 1 goto ERRO_TESTES
call %PY_CMD% -m unittest discover -s tests -p "test_instalar_pacote_desktop.py" -v >> "%LOG%" 2>&1
if errorlevel 1 goto ERRO_TESTES

echo.
echo [5/10] Gerando banco inicial limpo...
call %PY_CMD% tools\gerar_banco_modelo.py --sobrescrever >> "%LOG%" 2>&1
if errorlevel 1 goto ERRO_BANCO
if not exist "modelo_banco\clinica.db" goto ERRO_BANCO_AUSENTE

echo.
echo [6/10] Compilando ou validando os pacotes mobile...
if defined MODO_SOMENTE_DESKTOP goto REUTILIZAR_PACOTES_MOBILE
if not exist "%RAIZ%scripts\build\mobile\Gerar_APK.bat" goto ERRO_APK_FONTE
call "%RAIZ%scripts\build\mobile\Gerar_APK.bat" /integrado
if errorlevel 1 goto ERRO_APK
goto VALIDAR_PACOTE_APK

:REUTILIZAR_PACOTES_MOBILE
if not exist "%APK%" goto ERRO_REUSO_MOBILE
if not exist "%SERVER_ZIP%" goto ERRO_REUSO_MOBILE
echo Reutilizando APK e pacote do servidor ja existentes. Fontes mobile nao foram recompiladas.

:VALIDAR_PACOTE_APK
if not exist "%APK%" goto ERRO_APK_AUSENTE
for %%F in ("%APK%") do if %%~zF LSS 10000 goto ERRO_APK_INVALIDO

echo.
echo [7/11] Compilando servidor mobile independente...
if defined MODO_SOMENTE_DESKTOP goto SERVIDOR_MOBILE_PRONTO
if not exist "%DISTDIR%" mkdir "%DISTDIR%"
call %PY_CMD% -m PyInstaller --noconfirm packaging\mobile_server\servidor_mobile.spec >> "%LOG%" 2>&1
if errorlevel 1 goto ERRO_COMPILACAO
if not exist "dist\NutriLabServidor\NutriLabServidor.exe" goto ERRO_COMPILACAO
call %PY_CMD% tools\package_mobile_server.py --origem "dist\NutriLabServidor" --saida "%SERVER_ZIP%" >> "%LOG%" 2>&1
if errorlevel 1 goto ERRO_PACOTE
if not exist "%SERVER_ZIP%" goto ERRO_PACOTE
rem O ZIP ja contem o servidor completo; remove a copia descompactada temporaria.
if exist "dist\NutriLabServidor" rmdir /s /q "dist\NutriLabServidor"

:SERVIDOR_MOBILE_PRONTO
if not exist "%SERVER_ZIP%" goto ERRO_PACOTE

echo.
echo [8/11] Compilando NutriLab.exe com instalador do servidor...
call %PY_CMD% -m PyInstaller --noconfirm packaging\desktop\app_clinica.spec >> "%LOG%" 2>&1
if errorlevel 1 goto ERRO_COMPILACAO
if not exist "dist\NutriLab\NutriLab.exe" goto ERRO_EXE_AUSENTE
if not exist "dist\NutriLab\_internal\python312.dll" goto ERRO_DLL_AUSENTE
if not exist "dist\NutriLab\_internal\compartilhamento\NutriLab-Servidor.zip" goto ERRO_PACOTE

echo.
echo [9/11] Instalando e validando o pacote em "Executavel do programa"...
call %PY_CMD% tools\instalar_pacote_desktop.py --origem "dist\NutriLab" --destino "%SAIDA%" >> "%LOG%" 2>&1
if errorlevel 1 goto ERRO_SAIDA
if not exist "%EXE%" goto ERRO_SAIDA
if not exist "%SAIDA%\_internal\python312.dll" goto ERRO_DLL_AUSENTE

echo.
echo [10/11] Incorporando o APK ao pacote desktop...
if not exist "%SAIDA%\_internal\mobile" goto ERRO_APK_DESTINO
if not exist "%SAIDA%\_internal\mobile\apk\saida" mkdir "%SAIDA%\_internal\mobile\apk\saida"
copy /y "%APK%" "%SAIDA%\_internal\mobile\apk\saida\NutriLab-Mobile.apk" >> "%LOG%" 2>&1
if errorlevel 1 goto ERRO_APK_COPIA
if not exist "%SAIDA%\_internal\mobile\apk\saida\NutriLab-Mobile.apk" goto ERRO_APK_COPIA

echo.
echo [11/11] Preparando os arquivos de atualizacao mobile...
if not exist "%DISTDIR%" mkdir "%DISTDIR%"
if not exist "%COMPARTILHAR%" mkdir "%COMPARTILHAR%"
rem O APK precisa ficar pronto para envio aos outros celulares apos cada compilacao.
copy /y "%APK%" "%DISTDIR%\NutriLab-Mobile.apk" >> "%LOG%" 2>&1
if errorlevel 1 goto ERRO_PACOTE
copy /y "%APK%" "%COMPARTILHAR%\NutriLab-Mobile.apk" >> "%LOG%" 2>&1
if errorlevel 1 goto ERRO_PACOTE
rem O servidor standalone tambem e mantido disponivel para atualizar os computadores/servicos.
copy /y "%SERVER_ZIP%" "%COMPARTILHAR%\NutriLab-Servidor.zip" >> "%LOG%" 2>&1
if errorlevel 1 goto ERRO_PACOTE
rem A versao desktop permanece instalada normalmente, sem gerar um ZIP duplicado.
if exist "%COMPARTILHAR%\NutriLab-Desktop.zip" del /q "%COMPARTILHAR%\NutriLab-Desktop.zip"
if exist "%DISTDIR%\NutriLab-Desktop.zip" del /q "%DISTDIR%\NutriLab-Desktop.zip"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; $a=(Get-FileHash -LiteralPath $env:APK -Algorithm SHA256).Hash; $s=(Get-FileHash -LiteralPath $env:SERVER_ZIP -Algorithm SHA256).Hash; @('NutriLab Mobile APK SHA-256: '+$a,'NutriLab Servidor ZIP SHA-256: '+$s) | Set-Content -LiteralPath (Join-Path $env:DISTDIR 'manifesto-sha256.txt') -Encoding UTF8" >> "%LOG%" 2>&1
if errorlevel 1 goto ERRO_PACOTE
copy /y "%DISTDIR%\manifesto-sha256.txt" "%COMPARTILHAR%\manifesto-sha256.txt" >> "%LOG%" 2>&1
if errorlevel 1 goto ERRO_PACOTE

call :REGISTRAR_VERSAO
echo Compilacao conjunta concluida.
echo Executavel: "%EXE%"
echo APK para atualizar os celulares: "%COMPARTILHAR%\NutriLab-Mobile.apk"
echo Pacote do servidor mobile: "%COMPARTILHAR%\NutriLab-Servidor.zip"
echo Distribuicao mobile externa: "%DISTDIR%"
echo A versao desktop nao e compactada nem duplicada em ZIP.
echo Registro: "%LOG%"
goto INICIAR

:VERIFICAR_EXE
if exist "%EXE%" goto INICIAR
goto COMPILAR

:LOCALIZAR_PYTHON
rem Primeiro procura a instalacao por usuario em caminho conhecido, pois o PATH
rem do processo atual nao e atualizado pelo instalador recem-executado.
if exist "%PYTHON_USER_DIR%\python.exe" (
    "%PYTHON_USER_DIR%\python.exe" -c "import sys; raise SystemExit(0 if sys.version_info >= (3,12) and sys.version_info < (3,15) else 1)" >nul 2>&1
    if not errorlevel 1 (
        set "PY_CMD="%PYTHON_USER_DIR%\python.exe""
        exit /b 0
    )
)
where py >nul 2>&1
if not errorlevel 1 (
    py -3.12 --version >nul 2>&1
    if not errorlevel 1 (
        set "PY_CMD=py -3.12"
        exit /b 0
    )
    py -3 --version >nul 2>&1
    if not errorlevel 1 (
        py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3,12) and sys.version_info < (3,15) else 1)" >nul 2>&1
        if not errorlevel 1 (
            set "PY_CMD=py -3"
            exit /b 0
        )
    )
)
where python >nul 2>&1
if not errorlevel 1 (
    python -c "import sys; raise SystemExit(0 if sys.version_info >= (3,12) and sys.version_info < (3,15) else 1)" >nul 2>&1
    if not errorlevel 1 set "PY_CMD=python"
)
exit /b 0

:INSTALAR_PYTHON
echo.
echo Python compativel nao encontrado. Baixando Python 3.12.10 oficial...
echo A versao 3.12.10 e a ultima 3.12 com instalador Windows oficial.
set "PYTHON_VERSION=3.12.10"
set "PYTHON_INSTALLER=%TEMP%\python-%PYTHON_VERSION%-amd64.exe"
if not exist "%LOGDIR%" mkdir "%LOGDIR%"
set "PYTHON_URL=https://www.python.org/ftp/python/%PYTHON_VERSION%/python-%PYTHON_VERSION%-amd64.exe"
set "PYTHON_SHA256=67B5635E80EA51072B87941312D00EC8927C4DB9BA18938F7AD2D27B328B95FB"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; Invoke-WebRequest -UseBasicParsing -Uri '%PYTHON_URL%' -OutFile '%PYTHON_INSTALLER%'" >> "%LOG%" 2>&1
if errorlevel 1 goto ERRO_PYTHON_DOWNLOAD
for /f "tokens=1" %%H in ('powershell -NoProfile -ExecutionPolicy Bypass -Command "(Get-FileHash -LiteralPath '%PYTHON_INSTALLER%' -Algorithm SHA256).Hash"') do set "PYTHON_HASH=%%H"
if /I not "%PYTHON_HASH%"=="%PYTHON_SHA256%" goto ERRO_PYTHON_HASH
echo Instalando Python 3.12.10 somente para o usuario atual...
start /wait "" "%PYTHON_INSTALLER%" /quiet InstallAllUsers=0 TargetDir="%PYTHON_USER_DIR%" PrependPath=1 Include_test=0 Include_launcher=1
if errorlevel 1 goto ERRO_PYTHON_INSTALL
del /q "%PYTHON_INSTALLER%" >nul 2>&1
if not exist "%PYTHON_USER_DIR%\python.exe" goto ERRO_PYTHON_INSTALL
set "PY_CMD="%PYTHON_USER_DIR%\python.exe""
call %PY_CMD% --version >nul 2>&1
if errorlevel 1 goto ERRO_PYTHON_INSTALL
exit /b 0

:REGISTRAR_VERSAO
set "SHA="
where git >nul 2>&1
if not errorlevel 1 (
    for /f "delims=" %%S in ('git -C "%RAIZ%" rev-parse HEAD 2^>nul') do set "SHA=%%S"
)
if not defined SHA (
    for /f "delims=" %%S in ('powershell -NoProfile -ExecutionPolicy Bypass -Command "try { (Invoke-RestMethod -UseBasicParsing -TimeoutSec 8 -Uri ''https://api.github.com/repos/Dinossauro1223/App_clinica/commits/main'').sha } catch {}" 2^>nul') do set "SHA=%%S"
)
if defined SHA echo %SHA%>"%RAIZ%.nutrilab-version"
exit /b 0

:INICIAR
if not exist "%EXE%" goto ERRO_EXE_AUSENTE
if /I "%~1"=="/recompilar-sem-abrir" exit /b 0
echo.
echo Iniciando NutriLab...
start "" "%EXE%"
exit /b 0

:ERRO_VERSAO_SERVIDOR
echo ERRO: mobile\server_version.properties ausente ou sem a chave version.
echo A compilacao foi interrompida para nao reutilizar uma versao antiga do servidor.
pause
exit /b 1

:ERRO_FONTE
echo ERRO: arquivos de compilacao ausentes. Use o pacote completo do repositorio.
pause
exit /b 1
:ERRO_PIP
echo ERRO: pip nao esta disponivel no Python encontrado.
pause
exit /b 1
:ERRO_PYTHON
echo ERRO: nao foi possivel instalar/encontrar Python compativel.
pause
exit /b 1
:ERRO_PYTHON_DOWNLOAD
echo ERRO: falha ao baixar Python de python.org.
pause
exit /b 1
:ERRO_PYTHON_HASH
echo ERRO: o instalador Python baixado nao passou na verificacao SHA-256.
del /q "%PYTHON_INSTALLER%" >nul 2>&1
pause
exit /b 1
:ERRO_PYTHON_INSTALL
echo ERRO: a instalacao do Python falhou.
pause
exit /b 1
:ERRO_DEPENDENCIAS
echo ERRO ao instalar/verificar dependencias. Consulte "%LOG%".
type "%LOG%"
pause
exit /b 1
:ERRO_ASSETS_MOBILE
echo ERRO: nao foi possivel sincronizar as imagens canonicas com mobile\static. Consulte "%LOG%".
type "%LOG%"
pause
exit /b 1
:ERRO_IDENTIDADE
echo ERRO: identidade visual gerada ausente.
pause
exit /b 1
:ERRO_TESTES
echo ERRO: testes prioritarios falharam. A compilacao foi interrompida.
type "%LOG%"
pause
exit /b 1
:ERRO_BANCO
echo ERRO ao gerar banco-modelo.
type "%LOG%"
pause
exit /b 1
:ERRO_BANCO_AUSENTE
echo ERRO: modelo_banco\clinica.db nao foi criado.
pause
exit /b 1
:ERRO_COMPILACAO
echo ERRO durante a compilacao pelo PyInstaller.
type "%LOG%"
pause
exit /b 1
:ERRO_EXE_AUSENTE
echo ERRO: NutriLab.exe nao foi encontrado.
pause
exit /b 1
:ERRO_DLL_AUSENTE
echo ERRO: pacote incompleto; python312.dll nao foi encontrado.
pause
exit /b 1
:ERRO_SAIDA
echo ERRO: nao foi possivel instalar o pacote em "Executavel do programa".
echo A instalacao anterior e preservada quando a substituicao falha.
echo Consulte o diagnostico detalhado em "%LOG%".
type "%LOG%"
pause
exit /b 1
:ERRO_APK_FONTE
echo ERRO: scripts\build\mobile\Gerar_APK.bat nao foi encontrado.
pause
exit /b 1
:ERRO_APK
echo ERRO: a compilacao do APK falhou. Consulte mobile\apk\gerar_apk_log.txt.
pause
exit /b 1
:ERRO_APK_AUSENTE
echo ERRO: o gerador terminou sem criar o APK esperado.
pause
exit /b 1
:ERRO_APK_INVALIDO
echo ERRO: o APK gerado esta vazio ou pequeno demais para ser valido.
pause
exit /b 1
:ERRO_APK_DESTINO
echo ERRO: a pasta mobile nao foi incluida no pacote PyInstaller.
pause
exit /b 1
:ERRO_APK_COPIA
echo ERRO: nao foi possivel incorporar o APK ao servidor mobile empacotado.
pause
exit /b 1
:ERRO_REUSO_MOBILE
echo ERRO: o modo /somente-desktop precisa do APK e de NutriLab-Servidor.zip gerados anteriormente.
echo Execute Gerar_e_Abrir_NutriLab.bat sem argumentos para atualizar os pacotes mobile.
pause
exit /b 1
:ERRO_PACOTE
echo ERRO: nao foi possivel preparar os arquivos de distribuicao/compartilhamento.
type "%LOG%"
pause
exit /b 1
