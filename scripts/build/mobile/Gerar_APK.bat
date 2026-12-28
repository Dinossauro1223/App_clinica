@echo off
setlocal EnableExtensions
title NutriLab - gerar o APK do celular
for %%I in ("%~dp0..\..\..") do set "RAIZ=%%~fI"
cd /d "%RAIZ%"
set "MODO_INTEGRADO="
if /I "%~1"=="/integrado" set "MODO_INTEGRADO=1"

rem ======================================================================
rem  NutriLab - scripts/build/mobile/Gerar_APK.bat
rem  Gera o aplicativo Android que abre o NutriLab Mobile no celular.
rem  23/11/2026: javac usa --release 8 + android.jar no classpath; não ocultar java.lang.invoke.
rem  Primeira vez: baixa o JDK 17 e as ferramentas do Android, cerca de 600 MB
rem  e 10 a 20 minutos. Depois: cerca de 1 minuto.
rem  Saida: mobile\apk\saida\NutriLab-Mobile.apk
rem
rem  14/11/2026: o aapt2 do Android nao abre pastas com acento no nome, como
rem  C:\Users\fulano nutricao. Por isso as ferramentas ficam num caminho curto
rem  sem acento e a compilacao acontece numa pasta de trabalho sem acento; o
rem  APK pronto volta para a pasta saida daqui.
rem ======================================================================

set "FONTE=%RAIZ%\mobile\android\app"
set "SAIDA=%RAIZ%\mobile\apk\saida"
set "LOG=%RAIZ%\mobile\apk\gerar_apk_log.txt"
set "PASSO=iniciando"
for %%I in ("%LOCALAPPDATA%") do set "LOCAL_CURTO=%%~sI"
set "FERR=%LOCAL_CURTO%\NutriLabApk"
powershell -NoProfile -Command "if ('%FERR%' -cmatch '[^\x00-\x7F]') { exit 1 }"
if errorlevel 1 call :ferr_alternativa

set "JDKDIR=%FERR%\jdk"
if defined NUTRILAB_ANDROID_SDK (
    set "SDK=%NUTRILAB_ANDROID_SDK%"
) else (
    set "SDK=%FERR%\sdk"
)
set "DL=%FERR%\downloads"
if not defined NUTRILAB_ANDROID_KEYSTORE set "NUTRILAB_ANDROID_KEYSTORE=%FERR%\nutrilab.keystore"
set "KS=%NUTRILAB_ANDROID_KEYSTORE%"
if not defined NUTRILAB_ANDROID_KEY_ALIAS set "NUTRILAB_ANDROID_KEY_ALIAS=nutrilab"
if not defined NUTRILAB_ANDROID_KEYSTORE_PASSWORD set "NUTRILAB_ANDROID_KEYSTORE_PASSWORD=android"
if not defined NUTRILAB_ANDROID_KEY_PASSWORD set "NUTRILAB_ANDROID_KEY_PASSWORD=android"
set "ZXING=%DL%\zxing-core-3.4.1.jar"
set "ZXINGURL=https://maven-central.storage-download.googleapis.com/maven2/com/google/zxing/core/3.4.1/core-3.4.1.jar"
set "W=%FERR%\work"
set "BTV=34.0.0"
set "PLAT=android-34"
set "JDKURL=https://api.adoptium.net/v3/binary/latest/17/ga/windows/x64/jdk/hotspot/normal/eclipse"
set "CMDURL=https://dl.google.com/android/repository/commandlinetools-win-11076708_latest.zip"
set "CMDURL2=https://dl.google.com/android/repository/commandlinetools-win-9477386_latest.zip"

echo.
echo ===== NutriLab: gerando o APK  [Gerar_APK versao 23/11/2026 v4] =====
echo Pasta do projeto: %RAIZ%
echo.
if not exist "%FONTE%\AndroidManifest.xml" goto :sem_app

rem Atualiza imagens e tabela OMS que o mobile disponibiliza pelo servidor.
pushd "%RAIZ%"
where py >nul 2>nul
if errorlevel 1 (
    python tools\sync_mobile_assets.py --write
) else (
    py -3 tools\sync_mobile_assets.py --write
)
set "SYNC_MOBILE_STATUS=%ERRORLEVEL%"
popd
if not "%SYNC_MOBILE_STATUS%"=="0" goto :falha_assets

if not exist "%FERR%" mkdir "%FERR%"
if not exist "%DL%" mkdir "%DL%"
if exist "%LOG%" del /q "%LOG%"
echo Ferramentas em: %FERR%
echo.

echo [1/4] Java JDK 17
set "PASSO=Java JDK 17"
call :achar_jdk
if defined JAVA_HOME goto :jdk_ok
echo       Baixando o JDK 17: so na primeira vez, cerca de 190 MB...
call :baixar "%JDKURL%" "%DL%\jdk17.zip"
if errorlevel 1 goto :falha_download
echo       Extraindo...
powershell -NoProfile -ExecutionPolicy Bypass -Command "Expand-Archive -LiteralPath '%DL%\jdk17.zip' -DestinationPath '%JDKDIR%' -Force"
if errorlevel 1 goto :falha
call :achar_jdk
if not defined JAVA_HOME goto :falha
:jdk_ok
echo       OK: %JAVA_HOME%
set "PATH=%JAVA_HOME%\bin;%PATH%"

echo [2/4] Ferramentas de linha de comando do Android
set "PASSO=ferramentas de linha de comando do Android"
set "SDKMGR=%SDK%\cmdline-tools\latest\bin\sdkmanager.bat"
if exist "%SDKMGR%" goto :cmd_ok
echo       Baixando: so na primeira vez, cerca de 150 MB...
call :baixar "%CMDURL%" "%DL%\cmdline-tools.zip"
if not errorlevel 1 goto :cmd_baixado
call :baixar "%CMDURL2%" "%DL%\cmdline-tools.zip"
if errorlevel 1 goto :falha_download
:cmd_baixado
if exist "%SDK%\cmdline-tools" rmdir /s /q "%SDK%\cmdline-tools"
mkdir "%SDK%\cmdline-tools"
echo       Extraindo...
powershell -NoProfile -ExecutionPolicy Bypass -Command "Expand-Archive -LiteralPath '%DL%\cmdline-tools.zip' -DestinationPath '%SDK%\cmdline-tools' -Force"
if errorlevel 1 goto :falha
move "%SDK%\cmdline-tools\cmdline-tools" "%SDK%\cmdline-tools\latest" >nul
if not exist "%SDKMGR%" goto :falha
:cmd_ok
echo       OK

echo [3/4] Plataforma Android 34 e build-tools
set "PASSO=plataforma Android 34 e build-tools"
set "BT=%SDK%\build-tools\%BTV%"
set "AJAR=%SDK%\platforms\%PLAT%\android.jar"
if exist "%BT%\aapt2.exe" if exist "%AJAR%" goto :sdk_ok
echo       Aceitando as licencas e baixando, cerca de 120 MB. Pode demorar...
(for /l %%i in (1,1,80) do @echo y) | "%SDKMGR%" --sdk_root="%SDK%" --licenses >nul 2>&1
call "%SDKMGR%" --sdk_root="%SDK%" "platforms;%PLAT%" "build-tools;%BTV%"
if errorlevel 1 goto :falha_download
if not exist "%BT%\aapt2.exe" goto :falha
if not exist "%AJAR%" goto :falha
:sdk_ok
set "PASSO=ZXing Core 3.4.1 para leitura nativa de QR"
if exist "%ZXING%" goto :zxing_ok
call :baixar "%ZXINGURL%" "%ZXING%"
if errorlevel 1 goto :falha_download
:zxing_ok
for %%F in ("%ZXING%") do if %%~zF LSS 500000 goto :falha
if exist "%KS%" goto :ks_ok
if /I "%NUTRILAB_ANDROID_REQUIRE_EXISTING_KEY%"=="1" goto :keystore_missing
echo       Criando a chave de assinatura do app, uma vez so...
"%JAVA_HOME%\bin\keytool.exe" -genkeypair -keystore "%KS%" -alias "%NUTRILAB_ANDROID_KEY_ALIAS%" -keyalg RSA -keysize 2048 -validity 10000 -storepass "%NUTRILAB_ANDROID_KEYSTORE_PASSWORD%" -keypass "%NUTRILAB_ANDROID_KEY_PASSWORD%" -dname "CN=NutriLab, OU=Nutricao, O=NutriLab, C=BR" >nul 2>&1
if not exist "%KS%" goto :falha
:ks_ok
echo       OK

echo [4/4] Compilando o aplicativo
set "APP=%W%\app"
set "OBJ=%W%\obj"
if exist "%W%" rmdir /s /q "%W%"
mkdir "%W%"
set "PASSO=copiar o app para a pasta de trabalho sem acento"
xcopy "%FONTE%" "%APP%\" /e /i /y /q >nul
if errorlevel 1 goto :falha_build
set "PASSO=atualizar a interface offline incluida no APK"
copy /y "%RAIZ%\mobile\static\index.html" "%APP%\assets\index.html" >nul
if errorlevel 1 goto :falha_build
copy /y "%RAIZ%\mobile\static\jsQR.js" "%APP%\assets\jsQR.js" >nul
if errorlevel 1 goto :falha_build
set "PASSO=embutir as imagens das escalas clinicas para uso offline"
if not exist "%APP%\assets\static" mkdir "%APP%\assets\static"
copy /y "%RAIZ%\mobile\static\escala_aceitacao_alimentar.jpeg" "%APP%\assets\static\escala_aceitacao_alimentar.jpeg" >nul
if errorlevel 1 goto :falha_build
copy /y "%RAIZ%\mobile\static\escala_bristol.jpeg" "%APP%\assets\static\escala_bristol.jpeg" >nul
if errorlevel 1 goto :falha_build
copy /y "%RAIZ%\mobile\static\escala_urina_armstrong.png" "%APP%\assets\static\escala_urina_armstrong.png" >nul
if errorlevel 1 goto :falha_build
set "PASSO=embutir ilustracoes das orientacoes para uso sem rede"
if not exist "%APP%\assets\static\orientacoes" mkdir "%APP%\assets\static\orientacoes"
copy /y "%RAIZ%\mobile\static\diluicao.svg" "%APP%\assets\static\diluicao.svg" >nul
if errorlevel 1 goto :falha_build
copy /y "%RAIZ%\mobile\static\frutas.svg" "%APP%\assets\static\frutas.svg" >nul
if errorlevel 1 goto :falha_build
copy /y "%RAIZ%\mobile\static\orientacoes\etapa-1-agua.png" "%APP%\assets\static\orientacoes\etapa-1-agua.png" >nul
if errorlevel 1 goto :falha_build
copy /y "%RAIZ%\mobile\static\orientacoes\etapa-2-adicionar-suplemento.png" "%APP%\assets\static\orientacoes\etapa-2-adicionar-suplemento.png" >nul
if errorlevel 1 goto :falha_build
copy /y "%RAIZ%\mobile\static\orientacoes\etapa-3-misturar.png" "%APP%\assets\static\orientacoes\etapa-3-misturar.png" >nul
if errorlevel 1 goto :falha_build
set "PASSO=descobrir o endereco deste computador na rede"
set "IPLAN="
where py >nul 2>nul
if errorlevel 1 goto :ip_python
for /f %%i in ('py -3 "%RAIZ%\tools\mobile\ip_lan.py" 2^>nul') do set "IPLAN=%%i"
goto :ip_feito
:ip_python
for /f %%i in ('python "%RAIZ%\tools\mobile\ip_lan.py" 2^>nul') do set "IPLAN=%%i"
:ip_feito
if defined IPLAN >"%APP%\assets\servidor.txt" echo %IPLAN%:8765
mkdir "%OBJ%\classes"
mkdir "%OBJ%\dex"
if not exist "%SAIDA%" mkdir "%SAIDA%"
set "VCODE="
set "VNAME="
for /f "tokens=1,* delims==" %%A in ('findstr /b "versionCode=" "%RAIZ%\mobile\android\version.properties"') do set "VCODE=%%B"
for /f "tokens=1,* delims==" %%A in ('findstr /b "versionName=" "%RAIZ%\mobile\android\version.properties"') do set "VNAME=%%B"
if not defined VCODE goto :versao_invalida
if not defined VNAME goto :versao_invalida
echo %VCODE%| findstr /r /x "[0-9][0-9]*" >nul
if errorlevel 1 goto :versao_invalida

set "PASSO=aapt2 compile - recursos"
"%BT%\aapt2.exe" compile --dir "%APP%\res" -o "%OBJ%\res.zip" >>"%LOG%" 2>&1
if errorlevel 1 goto :falha_build
set "PASSO=aapt2 link - manifesto e paginas"
"%BT%\aapt2.exe" link -o "%OBJ%\base.apk" -I "%AJAR%" --manifest "%APP%\AndroidManifest.xml" -A "%APP%\assets" --min-sdk-version 26 --target-sdk-version 34 --version-code %VCODE% --version-name %VNAME% "%OBJ%\res.zip" >>"%LOG%" 2>&1
if errorlevel 1 goto :falha_build
set "PASSO=javac - codigo Java"
"%JAVA_HOME%\bin\javac.exe" -encoding UTF-8 --release 8 -classpath "%AJAR%;%ZXING%" -d "%OBJ%\classes" "%APP%\src\br\nutrilab\mobile\MainActivity.java" "%APP%\src\br\nutrilab\mobile\QRScannerActivity.java" >>"%LOG%" 2>&1
if errorlevel 1 goto :falha_build
set "PASSO=jar - empacotar as classes"
"%JAVA_HOME%\bin\jar.exe" cf "%OBJ%\classes.jar" -C "%OBJ%\classes" . >>"%LOG%" 2>&1
if errorlevel 1 goto :falha_build
set "PASSO=d8 - converter para Android"
call "%BT%\d8.bat" --lib "%AJAR%" --min-api 26 --output "%OBJ%\dex" "%OBJ%\classes.jar" "%ZXING%" >>"%LOG%" 2>&1
if errorlevel 1 goto :falha_build
set "PASSO=aapt add - juntar o codigo ao APK"
pushd "%OBJ%\dex"
"%BT%\aapt.exe" add "%OBJ%\base.apk" classes.dex >>"%LOG%" 2>&1
set "ERRO_AAPT=%errorlevel%"
popd
if not "%ERRO_AAPT%"=="0" goto :falha_build
set "PASSO=zipalign - alinhar o APK"
"%BT%\zipalign.exe" -f -p 4 "%OBJ%\base.apk" "%OBJ%\alinhado.apk" >>"%LOG%" 2>&1
if errorlevel 1 goto :falha_build
set "PASSO=apksigner - assinar o APK"
call "%BT%\apksigner.bat" sign --ks "%KS%" --ks-pass env:NUTRILAB_ANDROID_KEYSTORE_PASSWORD --key-pass env:NUTRILAB_ANDROID_KEY_PASSWORD --ks-key-alias "%NUTRILAB_ANDROID_KEY_ALIAS%" --out "%OBJ%\NutriLab-Mobile.apk" "%OBJ%\alinhado.apk" >>"%LOG%" 2>&1
if errorlevel 1 goto :falha_build
if not exist "%OBJ%\NutriLab-Mobile.apk" goto :falha_build
set "PASSO=copiar o APK para a pasta saida"
if exist "%SAIDA%\NutriLab-Mobile.apk" del /q "%SAIDA%\NutriLab-Mobile.apk"
copy /y "%OBJ%\NutriLab-Mobile.apk" "%SAIDA%\NutriLab-Mobile.apk" >nul
if errorlevel 1 goto :falha_build
if not exist "%SAIDA%\NutriLab-Mobile.apk" goto :falha_build
if exist "%W%" rmdir /s /q "%W%"

echo.
echo ===== PRONTO =====
echo O APK esta em: %SAIDA%\NutriLab-Mobile.apk
echo.
echo Para instalar no celular: copie o arquivo para ele, ou baixe pelo Wi-Fi como abaixo.
echo.
if defined IPLAN echo No app, o endereco do servidor ja vem preenchido: %IPLAN%:8765
echo ATENCAO: o servidor NutriLab usa a porta 8765. A porta 8000 serve so para baixar o APK.
if defined MODO_INTEGRADO goto :fim_integrado
echo.
start "" explorer "%SAIDA%"
choice /c SN /n /m "Servir o APK pela rede agora, para baixar no celular? [S/N] "
if errorlevel 2 goto :fim
where py >nul 2>nul
if errorlevel 1 goto :com_python
py -3 "%RAIZ%\tools\mobile\servir_apk.py"
goto :fim
:com_python
python "%RAIZ%\tools\mobile\servir_apk.py"
goto :fim
:fim_integrado
exit /b 0

:keystore_missing
echo ERRO: a keystore oficial configurada para atualizacao nao foi encontrada: "%KS%".
echo O APK nao sera assinado com uma chave temporaria.
goto :falha

:versao_invalida
echo ERRO: mobile\android\version.properties precisa conter versionName e versionCode validos.
goto :falha

:sem_app
echo ERRO: nao encontrei as fontes Android em mobile\android\app.
goto :falha

:falha_download
echo.
echo ERRO ao baixar. Confira a internet. Se a rede do hospital bloqueia downloads,
echo tente em outra rede, como o celular compartilhando internet.
goto :falha

:falha_assets
echo ERRO ao sincronizar recursos canonicos para mobile. Verifique tools\\sync_mobile_assets.py.
goto :falha

:falha_build
echo.
echo ERRO ao compilar. Ultimas linhas do registro:
if exist "%LOG%" powershell -NoProfile -Command "Get-Content -LiteralPath '%LOG%' -Tail 25"
goto :falha

:falha
echo.
echo O APK NAO foi gerado. Falhou em: %PASSO%
echo Registro completo: %LOG%
echo Se precisar de ajuda, envie o arquivo gerar_apk_log.txt.
if defined MODO_INTEGRADO exit /b 1
pause
exit /b 1

:fim
pause
exit /b 0

:ferr_alternativa
if not defined PUBLIC set "PUBLIC=C:\Users\Public"
set "FERR=%PUBLIC%\NutriLabApk"
echo O caminho curto do seu perfil ainda tem acento. Usando a pasta alternativa:
echo %FERR%
echo As ferramentas serao baixadas de novo, uma vez so.
exit /b 0

:achar_jdk
rem Reutiliza o JDK 17 fornecido pelo ambiente (ex.: JAVA_HOME do GitHub Actions).
rem Só procura/baixa a cópia local quando JAVA_HOME não aponta para Java 17.
if defined JAVA_HOME (
    if exist "%JAVA_HOME%\bin\javac.exe" (
        "%JAVA_HOME%\bin\javac.exe" -version 2>&1 | findstr /r /c:"^javac 17\." >nul
        if not errorlevel 1 exit /b 0
    )
)
set "JAVA_HOME="
for /d %%D in ("%JDKDIR%\jdk-*") do if exist "%%~fD\bin\javac.exe" set "JAVA_HOME=%%~fD"
exit /b 0

:baixar
rem uso: call :baixar URL ARQUIVO
if exist "%~2" del /q "%~2"
where curl.exe >nul 2>nul
if errorlevel 1 goto :baixar_ps
curl.exe -L --fail --retry 3 --connect-timeout 30 -o "%~2" "%~1"
if errorlevel 1 exit /b 1
if not exist "%~2" exit /b 1
exit /b 0
:baixar_ps
powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -UseBasicParsing -Uri '%~1' -OutFile '%~2'"
if errorlevel 1 exit /b 1
if not exist "%~2" exit /b 1
exit /b 0
