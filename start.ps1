param([switch]$SetupOnly)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$env:PYTHONUTF8 = '1'
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Cannot create .venv. Check your Python installation.' }
}
& $python -m pip install --disable-pip-version-check -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed. Use Python 3.13 x64.' }
if (-not (Test-Path -LiteralPath .env)) { Copy-Item -LiteralPath .env.example -Destination .env }
& $python rag.py ensure
if ($LASTEXITCODE -ne 0) { throw 'Index setup failed. Check model download or EMBEDDING_MODEL_PATH in .env.' }
if ($SetupOnly) { return }
& $python -m streamlit run app.py
if ($LASTEXITCODE -ne 0) { throw 'Streamlit failed to start.' }
