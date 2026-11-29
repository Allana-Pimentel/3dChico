@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ==========================================================
echo   Publicando SpaceChico 3D no GitHub (Allana-Pimentel/3dChico)
echo ==========================================================
echo.
echo Se abrir uma janela do GitHub, clique em "Sign in with your browser".
echo.
git push -u origin main
if %errorlevel% equ 0 (
    echo.
    echo ==========================================================
    echo   SUCESSO! Arquivos enviados para o GitHub!
    echo   Agora na aba que vai abrir, selecione Branch: "main" e clique em "Save".
    echo ==========================================================
    start "" "https://github.com/Allana-Pimentel/3dChico/settings/pages"
) else (
    echo.
    echo O envio nao concluiu. Verifique o login do GitHub e tente novamente.
)
echo.
pause
