# NutriLab Mobile — fontes Android

Este diretório contém as fontes nativas do APK e o versionamento Android.

- Aplicativo nativo: `app/`
- Versão: `version.properties`
- Build local Windows: `scripts/build/mobile/Gerar_APK.bat`
- Build automatizado: `tools/mobile/build_apk_ci.py`

O HTML, JavaScript e as escalas usados pela WebView continuam tendo como origem canônica `mobile/static/`. Os builds copiam esses recursos para dentro do APK; não edite cópias geradas dentro de `app/assets/`.

O gerador local continua gravando temporariamente em `mobile/apk/saida/` para manter compatibilidade com o servidor e com a distribuição desktop durante esta etapa. A reorganização das saídas será feita separadamente.
