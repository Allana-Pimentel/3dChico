@echo off
cd /d "%~dp0"
start "" "http://localhost:8080"
python iniciar_servidor.py 8080
pause
