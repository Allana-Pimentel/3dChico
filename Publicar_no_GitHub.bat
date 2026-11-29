@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ==========================================================
echo   Conectando este projeto ao GitHub (Allana-Pimentel/3dChico)
echo ==========================================================
echo.
echo 1. Fazendo login oficial no GitHub pelo navegador...
git credential-manager github login --browser
echo.
echo 2. Enviando a nova versao WebAR para Allana-Pimentel/3dChico...
git push -u --force origin main
if %errorlevel% equ 0 (
    echo.
    echo ==========================================================
    echo   CONECTADO COM SUCESSO!
    echo   O codigo agora esta vinculado ao seu GitHub e atualizado!
    echo   Link no ar em ~30s: https://allana-pimentel.github.io/3dChico/
    echo ==========================================================
) else (
    echo.
    echo Nao foi possivel concluir o envio. Confirme o login no navegador e tente novamente.
)
echo.
pause
