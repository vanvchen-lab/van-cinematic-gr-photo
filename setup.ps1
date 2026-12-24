# One-click setup on Windows: creates .venv and installs everything.
$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot
# Keep Python and native model loaders in UTF-8 mode.  This is important for
# Windows installations under folders with Chinese or other Unicode names.
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
$python = if ($env:PYTHON) { $env:PYTHON } else { "python" }
& $python setup_env.py @args
exit $LASTEXITCODE
