$ErrorActionPreference = "Stop"

$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$VenvDir = Join-Path $RootDir ".venv"
$PythonBin = if ($env:PYTHON_BIN) { $env:PYTHON_BIN } elseif (Get-Command py -ErrorAction SilentlyContinue) { "py" } else { "python" }
$PythonArgs = if ($PythonBin -eq "py") { @("-3") } else { @() }

& $PythonBin @PythonArgs --version *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Error "python no esta instalado o no se encuentra en PATH."
}

if (-not (Test-Path $VenvDir)) {
    & $PythonBin @PythonArgs -m venv $VenvDir
}

$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
& $VenvPython -m pip install --quiet --upgrade pip *> $null
& $VenvPython -m pip install --quiet -e $RootDir
& $VenvPython -m lyrics_xter @args
