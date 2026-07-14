$ErrorActionPreference = "Stop"

$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$PythonBin = if ($env:PYTHON_BIN) { $env:PYTHON_BIN } elseif (Get-Command py -ErrorAction SilentlyContinue) { "py" } else { "python" }
$PythonArgs = if ($PythonBin -eq "py") { @("-3") } else { @() }
$InstallRoot = Join-Path $env:LOCALAPPDATA "lyrics-xter"
$VenvDir = Join-Path $InstallRoot ".venv"
$BinDir = Join-Path $env:USERPROFILE ".local\bin"

& $PythonBin @PythonArgs --version *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Error "python no esta instalado o no se encuentra en PATH."
}

New-Item -ItemType Directory -Force -Path $InstallRoot, $BinDir *> $null

if (-not (Test-Path $VenvDir)) {
    & $PythonBin @PythonArgs -m venv $VenvDir
}

$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
$CommandPath = Join-Path $VenvDir "Scripts\lyrics-xter.exe"
$ShimPath = Join-Path $BinDir "lyrics-xter.cmd"

& $VenvPython -m pip install --quiet --upgrade pip *> $null
& $VenvPython -m pip install --quiet --upgrade $RootDir

$Shim = "@echo off`r`n`"$CommandPath`" %*`r`n"
Set-Content -Path $ShimPath -Value $Shim -Encoding ASCII

Write-Host ""
Write-Host "Instalado en Windows."
Write-Host "Si $BinDir no esta en PATH, agregalo a tus variables de entorno."
Write-Host "Luego ejecuta: lyrics-xter"
