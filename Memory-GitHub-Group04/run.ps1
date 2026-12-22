[CmdletBinding()]
param([ValidateRange(1024,65535)][int]$Port = 8501)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$python = Join-Path $PSScriptRoot 'runtime\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    $python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
}
if (-not (Test-Path -LiteralPath $python)) {
    $python = 'D:\anaconda3\python.exe'
}
if (-not (Test-Path -LiteralPath $python)) {
    throw '未找到项目虚拟环境或 D:\anaconda3\python.exe。请按 README 配置 D 盘 Python。'
}
$tempDir = Join-Path $PSScriptRoot '.tmp'
New-Item -ItemType Directory -Path $tempDir -Force | Out-Null
$env:TEMP = $tempDir
$env:TMP = $tempDir
$env:PYTHONDONTWRITEBYTECODE = '1'
& $python -B -m streamlit run app.py --server.port $Port
exit $LASTEXITCODE

