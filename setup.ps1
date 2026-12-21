# One-click setup on Windows: creates .venv and installs everything.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$python = if ($env:PYTHON) { $env:PYTHON } else { "python" }
& $python setup_env.py @args
exit $LASTEXITCODE
