# Start the LiteLLM proxy without Docker (docs/operations/litellm_proxy.md, "Tầng cloud").
# Usage, from the repo root:
#   powershell -NoProfile -File deployment\litellm\start_proxy.ps1 -Config configs\litellm_config_cloud.yaml
# Needs a venv with litellm[proxy]==1.111.1 under $LiteLLMHome (same version as the Docker image).
# Provider keys are read from the User environment into this process only; nothing is printed.
param(
    [Parameter(Mandatory = $true)][string]$Config,
    [int]$Port = 4000,
    [string]$LiteLLMHome = 'C:\tools\litellm'
)
$ErrorActionPreference = 'Stop'
foreach ($name in 'GEMINI_API_KEY', 'OPENROUTER_API_KEY') {
    $value = [Environment]::GetEnvironmentVariable($name, 'User')
    if ($value) { Set-Item -Path "Env:$name" -Value $value }
}
if ((Get-Content $Config -Raw) -match 'GEMINI_API_KEY' -and -not $env:GEMINI_API_KEY) {
    throw 'GEMINI_API_KEY is not set in the User environment'
}
# One master key per machine, kept outside the repo. The API sends it as LEGAL_RAG_LITELLM_API_KEY.
$masterFile = Join-Path $LiteLLMHome 'master_key.txt'
if (-not (Test-Path $masterFile)) {
    $mk = 'sk-' + -join ((1..32) | ForEach-Object { '{0:x2}' -f (Get-Random -Maximum 256) })
    Set-Content -Path $masterFile -Value $mk -NoNewline -Encoding ascii
}
$env:LITELLM_MASTER_KEY = (Get-Content $masterFile -Raw).Trim()
$env:OLLAMA_BASE_URL = 'http://127.0.0.1:11434'
$env:LITELLM_LOCAL_MODEL_COST_MAP = 'True'
$env:PYTHONIOENCODING = 'utf-8'
& (Join-Path $LiteLLMHome 'venv\Scripts\litellm.exe') --config $Config --host 127.0.0.1 --port $Port
