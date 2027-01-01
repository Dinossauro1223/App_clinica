@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title NutriLab - preparar arquivos de compartilhamento

set "RAIZ=%~dp0"
set "SAIDA=%RAIZ%Executavel do programa"
set "EXE=%SAIDA%\NutriLab.exe"
set "APK=%SAIDA%\_internal\mobile\apk\saida\NutriLab-Mobile.apk"
set "SERVER_INTERNO=%SAIDA%\_internal\compartilhamento\NutriLab-Servidor.zip"
set "DISTDIR=%RAIZ%Distribuicao"
set "ZIP=%DISTDIR%\NutriLab-Desktop.zip"
set "SERVER_ZIP=%DISTDIR%\NutriLab-Servidor.zip"
set "COMPARTILHAR=%SAIDA%\_internal\compartilhamento"

echo.
echo ============================================================
echo NutriLab - preparar arquivos para compartilhamento
echo ============================================================

if not exist "%EXE%" goto ERRO_EXE
if not exist "%APK%" goto ERRO_APK
if not exist "%SERVER_INTERNO%" goto ERRO_SERVIDOR
if not exist "%DISTDIR%" mkdir "%DISTDIR%"

rem O APK e mantido no pacote uma unica vez para o servidor mobile.
rem A copia externa e criada somente quando o usuario solicita compartilhamento.
copy /y "%APK%" "%DISTDIR%\NutriLab-Mobile.apk" >nul
if errorlevel 1 goto ERRO_COPIA_APK

rem O pacote standalone ja esta embutido na instalacao. Recria a copia externa
rem a partir dele quando necessario, sem duplicar o arquivo dentro do aplicativo.
copy /y "%SERVER_INTERNO%" "%SERVER_ZIP%" >nul
if errorlevel 1 goto ERRO_SERVIDOR

rem Remove sobras de versoes antigas antes de compactar.
if exist "%COMPARTILHAR%\NutriLab-Desktop.zip" del /q "%COMPARTILHAR%\NutriLab-Desktop.zip"
if exist "%COMPARTILHAR%\NutriLab-Mobile.apk" del /q "%COMPARTILHAR%\NutriLab-Mobile.apk"
if exist "%COMPARTILHAR%\manifesto-sha256.txt" del /q "%COMPARTILHAR%\manifesto-sha256.txt"
if exist "%ZIP%" del /q "%ZIP%"

echo.
echo Compactando a pasta do programa para envio...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; Compress-Archive -Path (Join-Path $env:SAIDA '*') -DestinationPath $env:ZIP -CompressionLevel Optimal -Force"
if errorlevel 1 goto ERRO_COMPACTACAO
if not exist "%ZIP%" goto ERRO_COMPACTACAO

echo Gerando manifesto SHA-256...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; $a=(Get-FileHash -LiteralPath (Join-Path $env:DISTDIR 'NutriLab-Mobile.apk') -Algorithm SHA256).Hash; $d=(Get-FileHash -LiteralPath $env:ZIP -Algorithm SHA256).Hash; $s=(Get-FileHash -LiteralPath $env:SERVER_ZIP -Algorithm SHA256).Hash; @('NutriLab Mobile APK SHA-256: '+$a,'NutriLab Desktop ZIP SHA-256: '+$d,'NutriLab Servidor ZIP SHA-256: '+$s) | Set-Content -LiteralPath (Join-Path $env:DISTDIR 'manifesto-sha256.txt') -Encoding UTF8"
if errorlevel 1 goto ERRO_MANIFESTO

echo.
echo Arquivos preparados em: "%DISTDIR%"
echo - NutriLab-Desktop.zip
echo - NutriLab-Mobile.apk
echo - NutriLab-Servidor.zip
echo - manifesto-sha256.txt
explorer "%DISTDIR%"
exit /b 0

:ERRO_EXE
echo ERRO: NutriLab.exe nao encontrado. Compile o programa primeiro.
pause
exit /b 1
:ERRO_APK
echo ERRO: APK incorporado nao encontrado. Recompile o programa primeiro.
pause
exit /b 1
:ERRO_SERVIDOR
echo ERRO: pacote standalone do servidor nao encontrado na instalacao.
pause
exit /b 1
:ERRO_COPIA_APK
echo ERRO: nao foi possivel copiar o APK para Distribuicao.
pause
exit /b 1
:ERRO_COMPACTACAO
echo ERRO: nao foi possivel gerar NutriLab-Desktop.zip.
pause
exit /b 1
:ERRO_MANIFESTO
echo ERRO: nao foi possivel gerar o manifesto SHA-256.
pause
exit /b 1
