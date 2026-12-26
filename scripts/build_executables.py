"""Gera os executaveis standalone (.exe) para o Notebook (Host) e PC Principal (Agent).

Saida:
  - dist/JARVIS-Host.exe
  - dist/JARVIS-PCAgent.exe
  - dist/pacote_pc_principal/   (pronto para copiar para o PC Principal)
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DIST_DIR = PROJECT_ROOT / "dist"
BUILD_DIR = PROJECT_ROOT / "build"


def _run_pyinstaller(args: list[str], label: str) -> None:
    print(f"\n==> Compilando {label}...")
    cmd = [sys.executable, "-m", "PyInstaller", *args]
    result = subprocess.run(cmd, cwd=PROJECT_ROOT)
    if result.returncode != 0:
        raise SystemExit(f"Falha ao compilar {label} (codigo {result.returncode}).")


def build_host(exe_name: str = "JARVIS-Host") -> Path:
    hidden_imports = [
        "uvicorn.logging",
        "uvicorn.loops",
        "uvicorn.loops.auto",
        "uvicorn.loops.asyncio",
        "uvicorn.protocols",
        "uvicorn.protocols.http",
        "uvicorn.protocols.http.auto",
        "uvicorn.protocols.http.h11_impl",
        "uvicorn.protocols.http.httptools_impl",
        "uvicorn.protocols.websockets",
        "uvicorn.protocols.websockets.auto",
        "uvicorn.protocols.websockets.websockets_impl",
        "uvicorn.protocols.websockets.wsproto_impl",
        "uvicorn.lifespan",
        "uvicorn.lifespan.on",
        "uvicorn.lifespan.off",
        "websockets.asyncio",
        "websockets.asyncio.server",
        "websockets.asyncio.client",
        "psutil",
        "bs4",
        "ddgs",
        "sounddevice",
        "numpy",
        "sqlite3",
    ]
    interface_src = PROJECT_ROOT / "host" / "interface"
    args = [
        "--onefile",
        "--clean",
        "--noconfirm",
        "--console",
        "--name",
        exe_name,
        "--paths",
        str(PROJECT_ROOT),
        "--add-data",
        f"{interface_src};host/interface",
        "--distpath",
        str(DIST_DIR),
        "--workpath",
        str(BUILD_DIR / "host"),
        "--specpath",
        str(BUILD_DIR / "spec"),
    ]
    for mod in hidden_imports:
        args.extend(["--hidden-import", mod])
    args.append(str(PROJECT_ROOT / "host" / "main.py"))

    _run_pyinstaller(args, f"{exe_name}.exe (Notebook)")
    return DIST_DIR / f"{exe_name}.exe"


def build_agent() -> Path:
    hidden_imports = [
        "websockets.asyncio",
        "websockets.asyncio.client",
        "websockets.legacy",
        "websockets.legacy.client",
        "win32gui",
        "win32con",
        "win32process",
        "win32api",
        "win32clipboard",
        "pywintypes",
    ]
    excludes = [
        "fastapi",
        "starlette",
        "uvicorn",
        "pydantic",
        "httpx",
        "httpcore",
        "pytest",
        "anyio",
        "watchfiles",
        "yaml",
        "opentelemetry",
    ]
    args = [
        "--onefile",
        "--clean",
        "--noconfirm",
        "--console",
        "--name",
        "JARVIS-PCAgent",
        "--paths",
        str(PROJECT_ROOT),
        "--distpath",
        str(DIST_DIR),
        "--workpath",
        str(BUILD_DIR / "agent"),
        "--specpath",
        str(BUILD_DIR / "spec"),
    ]
    for mod in hidden_imports:
        args.extend(["--hidden-import", mod])
    for mod in excludes:
        args.extend(["--exclude-module", mod])
    args.append(str(PROJECT_ROOT / "pc_agent" / "agent.py"))

    _run_pyinstaller(args, "JARVIS-PCAgent.exe (PC Principal - leve)")
    return DIST_DIR / "JARVIS-PCAgent.exe"


def assemble_pc_package(agent_exe: Path) -> Path:
    pkg_dir = DIST_DIR / "pacote_pc_principal"
    if pkg_dir.exists():
        shutil.rmtree(pkg_dir)
    pkg_dir.mkdir(parents=True, exist_ok=True)

    shutil.copy2(agent_exe, pkg_dir / "JARVIS-PCAgent.exe")
    shutil.copy2(PROJECT_ROOT / "config.agent.example.toml", pkg_dir / "config.agent.example.toml")

    invisivel_vbs = (
        "Option Explicit\r\n\r\n"
        "Dim fso, shell, baseDir, exePath, envPath\r\n"
        "Set fso = CreateObject(\"Scripting.FileSystemObject\")\r\n"
        "Set shell = CreateObject(\"WScript.Shell\")\r\n\r\n"
        "baseDir = fso.GetParentFolderName(WScript.ScriptFullName)\r\n"
        "exePath = fso.BuildPath(baseDir, \"JARVIS-PCAgent.exe\")\r\n"
        "envPath = fso.BuildPath(baseDir, \".env\")\r\n\r\n"
        "If Not fso.FileExists(exePath) Then\r\n"
        "    MsgBox \"JARVIS-PCAgent.exe nao encontrado nesta pasta:\" & vbCrLf & baseDir, 16, \"JARVIS PC Agent\"\r\n"
        "    WScript.Quit 1\r\n"
        "End If\r\n\r\n"
        "If Not fso.FileExists(envPath) Then\r\n"
        "    MsgBox \"O arquivo .env ainda nao foi configurado.\" & vbCrLf & _\r\n"
        "           \"Execute JARVIS-PCAgent.exe uma vez normalmente para informar o IP e o Token do Notebook.\", 48, \"JARVIS PC Agent\"\r\n"
        "    WScript.Quit 1\r\n"
        "End If\r\n\r\n"
        "' 0 = janela totalmente oculta (invisivel), False = nao aguardar encerrar\r\n"
        "shell.CurrentDirectory = baseDir\r\n"
        "shell.Run Chr(34) & exePath & Chr(34), 0, False\r\n"
    )
    (pkg_dir / "iniciar_invisivel.vbs").write_text(invisivel_vbs, encoding="utf-8")

    instalar_bat = (
        "@echo off\r\n"
        "setlocal\r\n"
        "chcp 65001 >nul\r\n\r\n"
        "set \"BASE_DIR=%~dp0\"\r\n"
        "if \"%BASE_DIR:~-1%\"==\"\\\" set \"BASE_DIR=%BASE_DIR:~0,-1%\"\r\n"
        "set \"EXE_PATH=%BASE_DIR%\\JARVIS-PCAgent.exe\"\r\n"
        "set \"VBS_PATH=%BASE_DIR%\\iniciar_invisivel.vbs\"\r\n"
        "set \"ENV_PATH=%BASE_DIR%\\.env\"\r\n"
        "set \"STARTUP_LNK=%APPDATA%\\Microsoft\\Windows\\Start Menu\\Programs\\Startup\\JARVIS-PCAgent.lnk\"\r\n\r\n"
        "echo ================================================================\r\n"
        "echo   JARVIS PC Agent - Instalar Inicio Automatico (Invisivel)\r\n"
        "echo ================================================================\r\n"
        "echo.\r\n\r\n"
        "if not exist \"%EXE_PATH%\" (\r\n"
        "    echo [ERRO] JARVIS-PCAgent.exe nao encontrado em: %BASE_DIR%\r\n"
        "    pause\r\n"
        "    exit /b 1\r\n"
        ")\r\n\r\n"
        "if not exist \"%VBS_PATH%\" (\r\n"
        "    echo [ERRO] iniciar_invisivel.vbs nao encontrado em: %BASE_DIR%\r\n"
        "    pause\r\n"
        "    exit /b 1\r\n"
        ")\r\n\r\n"
        "if not exist \"%ENV_PATH%\" (\r\n"
        "    echo [AVISO] Arquivo .env nao encontrado!\r\n"
        "    echo Execute o JARVIS-PCAgent.exe uma vez normalmente para configurar\r\n"
        "    echo o IP do Notebook e o Token antes de ativar o inicio automatico.\r\n"
        "    echo.\r\n"
        "    pause\r\n"
        "    exit /b 1\r\n"
        ")\r\n\r\n"
        "set \"JARVIS_LNK=%STARTUP_LNK%\"\r\n"
        "set \"JARVIS_VBS=%VBS_PATH%\"\r\n"
        "set \"JARVIS_DIR=%BASE_DIR%\"\r\n\r\n"
        "powershell -NoProfile -ExecutionPolicy Bypass -Command ^\r\n"
        "  \"$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:JARVIS_LNK);\" ^\r\n"
        "  \"$s.TargetPath = 'wscript.exe';\" ^\r\n"
        "  \"$s.Arguments = '\\\"' + $env:JARVIS_VBS + '\\\"';\" ^\r\n"
        "  \"$s.WorkingDirectory = $env:JARVIS_DIR;\" ^\r\n"
        "  \"$s.WindowStyle = 7;\" ^\r\n"
        "  \"$s.Description = 'JARVIS PC Agent (invisivel)';\" ^\r\n"
        "  \"$s.Save()\"\r\n\r\n"
        "if errorlevel 1 (\r\n"
        "    echo [ERRO] Nao foi possivel criar o atalho de inicializacao.\r\n"
        "    pause\r\n"
        "    exit /b 1\r\n"
        ")\r\n\r\n"
        "echo [OK] Atalho criado na pasta Inicializar do Windows:\r\n"
        "echo      %STARTUP_LNK%\r\n"
        "echo.\r\n\r\n"
        "tasklist /FI \"IMAGENAME eq JARVIS-PCAgent.exe\" 2>nul | find /I \"JARVIS-PCAgent.exe\" >nul\r\n"
        "if errorlevel 1 (\r\n"
        "    echo [OK] Iniciando JARVIS-PCAgent.exe em modo invisivel agora...\r\n"
        "    start \"\" wscript.exe \"%VBS_PATH%\"\r\n"
        ") else (\r\n"
        "    echo [INFO] JARVIS-PCAgent.exe ja esta em execucao neste momento.\r\n"
        "    echo        Para reiniciar ja em modo invisivel, feche a janela atual e\r\n"
        "    echo        de um duplo clique em iniciar_invisivel.vbs.\r\n"
        ")\r\n\r\n"
        "echo.\r\n"
        "echo Pronto! Da proxima vez que o Windows iniciar, o JARVIS PC Agent\r\n"
        "echo vai abrir automaticamente e sem nenhuma janela visivel.\r\n"
        "echo.\r\n"
        "pause\r\n"
    )
    (pkg_dir / "instalar_inicio_automatico.bat").write_text(instalar_bat, encoding="utf-8")

    remover_bat = (
        "@echo off\r\n"
        "setlocal\r\n"
        "chcp 65001 >nul\r\n\r\n"
        "set \"STARTUP_LNK=%APPDATA%\\Microsoft\\Windows\\Start Menu\\Programs\\Startup\\JARVIS-PCAgent.lnk\"\r\n\r\n"
        "echo ================================================================\r\n"
        "echo   JARVIS PC Agent - Remover Inicio Automatico\r\n"
        "echo ================================================================\r\n"
        "echo.\r\n\r\n"
        "if exist \"%STARTUP_LNK%\" (\r\n"
        "    del /F /Q \"%STARTUP_LNK%\"\r\n"
        "    echo [OK] Inicio automatico removido com sucesso.\r\n"
        ") else (\r\n"
        "    echo [INFO] O inicio automatico ja estava desativado.\r\n"
        ")\r\n\r\n"
        "echo.\r\n"
        "set /p STOP_NOW=\"Deseja encerrar o JARVIS-PCAgent.exe agora tambem? (S/N): \"\r\n"
        "if /I \"%STOP_NOW%\"==\"S\" (\r\n"
        "    taskkill /IM JARVIS-PCAgent.exe /F >nul 2>&1\r\n"
        "    echo [OK] Processo JARVIS-PCAgent.exe encerrado.\r\n"
        ")\r\n\r\n"
        "echo.\r\n"
        "pause\r\n"
    )
    (pkg_dir / "remover_inicio_automatico.bat").write_text(remover_bat, encoding="utf-8")

    readme = (
        "JARVIS - PACOTE DO PC PRINCIPAL (Windows 11)\r\n"
        "=============================================\r\n\r\n"
        "Nao precisa instalar Python!\r\n"
        "Este agente e ultraleve: sem IA, sem uso de GPU, sem portas abertas.\r\n\r\n"
        "COMO USAR:\r\n"
        "1. Copie esta pasta para o seu PC Principal (ex: C:\\JARVIS-Agent).\r\n"
        "2. No Notebook, abra o JARVIS pelo iniciar_jarvis_host.bat.\r\n"
        "3. No PC Principal, de um duplo clique em JARVIS-PCAgent.exe (apenas na 1a vez).\r\n"
        "4. O assistente vai pedir:\r\n"
        "   - O IP do Notebook na rede local (mostrado na janela do Host)\r\n"
        "   - O JARVIS_SHARED_TOKEN (mostrado no Notebook)\r\n"
        "   - O nome deste PC (pode apertar ENTER para usar 'pc-principal')\r\n"
        "5. Depois de configurado (arquivo .env criado), de um duplo clique em:\r\n"
        "     instalar_inicio_automatico.bat\r\n"
        "   Isso faz o agente iniciar automaticamente junto com o Windows e\r\n"
        "   TOTALMENTE INVISIVEL (sem janela preta CMD).\r\n\r\n"
        "OUTROS ARQUIVOS UTEIS:\r\n"
        "- iniciar_invisivel.vbs          : Inicia agora em segundo plano (sem janela)\r\n"
        "- remover_inicio_automatico.bat  : Desativa o inicio automatico e pode encerrar o agente\r\n\r\n"
        "Para reconfigurar depois, execute no terminal:\r\n"
        "  JARVIS-PCAgent.exe --setup\r\n"
    )
    (pkg_dir / "LEIA-ME.txt").write_text(readme, encoding="utf-8")
    return pkg_dir


def main() -> None:
    parser = argparse.ArgumentParser(description="Compila os executaveis standalone do JARVIS.")
    parser.add_argument("--host-name", default="JARVIS-Host", help="Nome do executavel do Host (sem .exe).")
    parser.add_argument("--only-host", action="store_true", help="Compila apenas o executavel do Host.")
    parser.add_argument("--only-agent", action="store_true", help="Compila apenas o executavel do PC Agent.")
    args = parser.parse_args()

    try:
        import PyInstaller  # noqa: F401
    except ImportError as exc:
        raise SystemExit(
            "PyInstaller nao encontrado neste ambiente. Instale com:\n"
            "  pip install pyinstaller"
        ) from exc

    built: list[str] = []
    if not args.only_agent:
        host_exe = build_host(exe_name=args.host_name)
        host_mb = host_exe.stat().st_size / (1024 * 1024)
        built.append(f"  Notebook (Host)       : {host_exe} ({host_mb:.1f} MB)")

    if not args.only_host:
        agent_exe = build_agent()
        pkg_dir = assemble_pc_package(agent_exe)
        agent_mb = agent_exe.stat().st_size / (1024 * 1024)
        built.append(f"  PC Principal (Agent)  : {agent_exe} ({agent_mb:.1f} MB)")
        built.append(f"  Pasta pronta p/ o PC  : {pkg_dir}")

    print("\n" + "=" * 64)
    print("  BUILD CONCLUIDO COM SUCESSO!")
    print("=" * 64)
    for line in built:
        print(line)
    print("=" * 64)


if __name__ == "__main__":
    main()
