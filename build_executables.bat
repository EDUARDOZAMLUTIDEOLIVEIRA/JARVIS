@echo off
title Build Executaveis JARVIS
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo [ERRO] Ambiente virtual .venv nao encontrado.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" scripts\build_executables.py
echo.
pause
