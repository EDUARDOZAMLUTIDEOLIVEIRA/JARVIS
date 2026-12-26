$ErrorActionPreference = "Stop"

$target = "c:\JARVIS\iniciar_jarvis_host.bat"
$workDir = "c:\JARVIS"

if (-not (Test-Path $target)) {
    Write-Error "Arquivo nao encontrado: $target"
    exit 1
}

$desktop = [Environment]::GetFolderPath("Desktop")
$startup = [Environment]::GetFolderPath("Startup")
$wsh = New-Object -ComObject WScript.Shell

$desktopLnk = Join-Path $desktop "JARVIS.lnk"
$s1 = $wsh.CreateShortcut($desktopLnk)
$s1.TargetPath = $target
$s1.WorkingDirectory = $workDir
$s1.Description = "Iniciar J.A.R.V.I.S. (Host)"
$s1.Save()

$startupLnk = Join-Path $startup "JARVIS-Host.lnk"
$s2 = $wsh.CreateShortcut($startupLnk)
$s2.TargetPath = $target
$s2.WorkingDirectory = $workDir
$s2.WindowStyle = 7
$s2.Description = "Iniciar J.A.R.V.I.S. automaticamente com o Windows"
$s2.Save()

Write-Output "DESKTOP_OK=$desktopLnk"
Write-Output "STARTUP_OK=$startupLnk"
