@echo off
title J.A.R.V.I.S. Host (Notebook)
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m host.main
) else if exist "dist\JARVIS-Host.exe" (
    start "" "dist\JARVIS-Host.exe"
) else (
    echo [ERRO] Nao foi encontrado .venv nem dist\JARVIS-Host.exe.
    pause
)
