@echo off
setlocal EnableExtensions
rem Wrapper de compatibilidade para o caminho antigo do gerador Android.
set "SCRIPT=%~dp0..\..\scripts\build\mobile\Gerar_APK.bat"
if not exist "%SCRIPT%" (
    echo ERRO: gerador Android nao encontrado: "%SCRIPT%"
    endlocal & exit /b 1
)
call "%SCRIPT%" %*
set "CODIGO=%ERRORLEVEL%"
endlocal & exit /b %CODIGO%
