$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$folder = Join-Path $PSScriptRoot 'models'
New-Item -ItemType Directory -Path $folder -Force | Out-Null

function Save-VerifiedFile($Sources, $Destination, $Sha256) {
    if ((Test-Path -LiteralPath $Destination) -and
        ((Get-FileHash -LiteralPath $Destination -Algorithm SHA256).Hash -eq $Sha256)) { return }
    $part = $Destination + '.download'
    foreach ($source in $Sources) {
        try {
            Invoke-WebRequest -UseBasicParsing -Uri $source -OutFile $part -TimeoutSec 600
            if ((Get-FileHash -LiteralPath $part -Algorithm SHA256).Hash -eq $Sha256) {
                Move-Item -LiteralPath $part -Destination $Destination -Force
                return
            }
        } catch {
            Write-Warning '下载中断，正在尝试备用来源。'
        }
    }
    throw '无法下载或校验本地模型文件。请检查网络后重新运行。'
}

$runtime = Join-Path $folder 'runtime'
if (-not (Test-Path -LiteralPath (Join-Path $runtime 'llama-server.exe'))) {
    Write-Host '正在下载本地模型运行组件。'
    $archive = Join-Path $folder 'llama-b13043.zip'
    $release = 'https://github.com/ggml-org/llama.cpp/releases/download/b13043/llama-b13043-bin-win-cpu-x64.zip'
    Save-VerifiedFile @($release) $archive 'cda6bd83045242f4d1490bc7ff7bf44720db61e71175d23a67c7a86cc5d57886'
    Expand-Archive -LiteralPath $archive -DestinationPath $runtime -Force
}
$name = 'qwen2.5-1.5b-instruct-q4_k_m.gguf'
$sources = @(
    "https://modelscope.cn/models/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/master/$name",
    "https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/${name}?download=true"
)
Write-Host '正在检查通义千问本地模型，安装约需 1.12 GB。'
Save-VerifiedFile $sources (Join-Path $folder $name) '6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e'
Write-Host '本地模型已就绪。请打开系统设置，点击「测试本地模型」。'
