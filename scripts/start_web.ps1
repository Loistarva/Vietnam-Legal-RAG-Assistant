<#
.SYNOPSIS
    Starts the Vietnam Legal RAG Assistant backend (FastAPI) and web UI (Streamlit).
.DESCRIPTION
    Supports three modes without hardcoding machine paths or secrets:
      - cloud : Q&A via LiteLLM Docker proxy (Gemini -> Qwen 7B -> Qwen 3B). Optional -CloudSummary
                routes judgment summarization directly to Gemini Cloud instead of local Ollama.
      - local : Q&A and summarization via local Ollama (qwen2.5:7b) only.
      - mock  : Mock pipeline (no Elasticsearch, Qdrant, Ollama, or Gemini required).
.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start_web.ps1 -Mode cloud
.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start_web.ps1 -Mode cloud -CloudSummary
.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start_web.ps1 -Mode local
.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start_web.ps1 -Mode mock
#>
[CmdletBinding()]
param(
    [ValidateSet('cloud', 'local', 'mock')]
    [string]$Mode = 'cloud',
    [switch]$CloudSummary,
    [string]$SummaryModel = 'gemini-3.5-flash-lite',
    [ValidateSet('cpu', 'cuda')]
    [string]$EmbeddingDevice = 'cpu',
    [string]$ElasticsearchUrl = 'http://localhost:9200',
    [string]$QdrantUrl = 'http://127.0.0.1:6333',
    [int]$LiteLLMPort = 4000,
    [int]$ApiPort = 8000,
    [int]$UiPort = 8501,
    [string]$LiteLLMContainerName = 'vlra-litellm',
    [switch]$SkipLiteLLMStart,
    [string]$PythonExe = ''
)

$ErrorActionPreference = 'Stop'
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location $RepoRoot

function New-RandomHex {
    param([int]$NumBytes = 24)
    $bytes = New-Object byte[] $NumBytes
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $rng.GetBytes($bytes)
    } finally {
        $rng.Dispose()
    }
    return ([System.BitConverter]::ToString($bytes) -replace '-', '').ToLowerInvariant()
}

function Resolve-PythonExecutable {
    param([string]$Requested)
    if ($Requested) {
        if (-not (Test-Path $Requested)) {
            throw "Python executable not found: $Requested"
        }
        return (Resolve-Path $Requested).Path
    }
    $localVenv = Join-Path $RepoRoot '.venv\Scripts\python.exe'
    if (Test-Path $localVenv) {
        return $localVenv
    }
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) {
        return $cmd.Source
    }
    throw 'Python executable not found. Create .venv or pass -PythonExe.'
}

function Get-EnvOrUser {
    param([Parameter(Mandatory = $true)][string]$Name)
    $proc = [Environment]::GetEnvironmentVariable($Name, 'Process')
    if ($proc) { return $proc.Trim() }
    $user = [Environment]::GetEnvironmentVariable($Name, 'User')
    if ($user) { return $user.Trim() }
    return ''
}

function Wait-HttpOk {
    param(
        [Parameter(Mandatory = $true)][string]$Url,
        [Parameter(Mandatory = $true)][string]$Label,
        [int]$TimeoutSeconds = 90
    )
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $resp = Invoke-WebRequest -Uri $Url -TimeoutSec 4 -UseBasicParsing
            if ($resp.StatusCode -ge 200 -and $resp.StatusCode -lt 300) {
                Write-Host "[OK] $Label is ready ($Url)"
                return $resp.Content
            }
        } catch {
            Start-Sleep -Seconds 2
        }
    }
    throw "Timed out waiting for $Label at $Url"
}

$python = Resolve-PythonExecutable -Requested $PythonExe
Write-Host "[INFO] Mode: $Mode (CloudSummary=$CloudSummary)"
Write-Host "[INFO] Python: $python"

# Ensure ephemeral internal keys (minimum lengths enforced by api/settings.py and api/main.py)
$apiKey = Get-EnvOrUser -Name 'LEGAL_RAG_API_KEY'
if ($apiKey.Length -lt 16) {
    $apiKey = 'vlra-' + (New-RandomHex -NumBytes 16)
}
$sessionHashKey = Get-EnvOrUser -Name 'LEGAL_RAG_SESSION_HASH_KEY'
if ($sessionHashKey.Length -lt 32) {
    $sessionHashKey = New-RandomHex -NumBytes 32
}

$geminiKey = Get-EnvOrUser -Name 'GEMINI_API_KEY'
if (($Mode -eq 'cloud' -and -not $SkipLiteLLMStart) -or $CloudSummary) {
    if (-not $geminiKey) {
        throw 'GEMINI_API_KEY is not set in Process or User environment. Get a key at https://aistudio.google.com/apikey and set it with: [Environment]::SetEnvironmentVariable("GEMINI_API_KEY", "<your-key>", "User")'
    }
}

# Verify Elasticsearch and Qdrant in live modes
if ($Mode -ne 'mock') {
    Wait-HttpOk -Url $ElasticsearchUrl -Label 'Elasticsearch' -TimeoutSeconds 15 | Out-Null
    Wait-HttpOk -Url $QdrantUrl -Label 'Qdrant Server' -TimeoutSeconds 15 | Out-Null
}

# Start LiteLLM Docker proxy for cloud mode
$litellmMasterKey = ''
if ($Mode -eq 'cloud') {
    $litellmMasterKey = Get-EnvOrUser -Name 'LEGAL_RAG_LITELLM_API_KEY'
    if (-not $litellmMasterKey) {
        $litellmMasterKey = Get-EnvOrUser -Name 'LITELLM_MASTER_KEY'
    }
    if (-not $litellmMasterKey) {
        $litellmMasterKey = 'sk-' + (New-RandomHex -NumBytes 24)
    }

    if (-not $SkipLiteLLMStart) {
        if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
            throw 'Docker CLI not found. Install Docker Desktop, or start LiteLLM natively with deployment\litellm\start_proxy.ps1 and pass -SkipLiteLLMStart.'
        }
        $configHostPath = (Resolve-Path (Join-Path $RepoRoot 'configs\litellm_config_cloud.yaml')).Path
        Write-Host "[STEP] Starting LiteLLM proxy container '$LiteLLMContainerName' on port $LiteLLMPort..."
        & docker rm -f $LiteLLMContainerName 2>$null | Out-Null
        $env:LITELLM_MASTER_KEY = $litellmMasterKey
        $env:GEMINI_API_KEY = $geminiKey
        & docker run -d `
            --name $LiteLLMContainerName `
            -p ("127.0.0.1:{0}:4000" -f $LiteLLMPort) `
            -e LITELLM_MASTER_KEY `
            -e GEMINI_API_KEY `
            -e 'OLLAMA_BASE_URL=http://host.docker.internal:11434' `
            --add-host 'host.docker.internal:host-gateway' `
            -v ("{0}:/app/config.yaml:ro" -f $configHostPath) `
            'ghcr.io/berriai/litellm:v1.111.1' `
            --config '/app/config.yaml' --port '4000' | Out-Null
        if ($LASTEXITCODE -ne 0) {
            throw "Failed to start LiteLLM Docker container '$LiteLLMContainerName'."
        }
    }
    Wait-HttpOk -Url ("http://127.0.0.1:{0}/health/liveliness" -f $LiteLLMPort) -Label 'LiteLLM Proxy' -TimeoutSeconds 90 | Out-Null
}

# Configure environment inherited by FastAPI child process (keeps secrets off command lines)
$env:LEGAL_RAG_API_KEYS = $apiKey
$env:LEGAL_RAG_SESSION_HASH_KEY = $sessionHashKey
$env:LEGAL_RAG_CLARIFICATION_CATALOG = 'configs/missing_facts_taxonomy_v1_1.yaml'
$env:LEGAL_RAG_LOW_CONFIDENCE_RETRY = 'on'
$env:LEGAL_RAG_QUERY_PREPARATION = 'on'

if ($Mode -eq 'mock') {
    $env:LEGAL_RAG_PIPELINE_MODE = 'mock'
    Remove-Item Env:LEGAL_RAG_LITELLM_URL, Env:LEGAL_RAG_LITELLM_API_KEY, Env:LEGAL_RAG_LITELLM_CLIENT_CONFIG -ErrorAction SilentlyContinue
} else {
    $env:LEGAL_RAG_PIPELINE_MODE = 'live'
    $env:ELASTICSEARCH_URL = $ElasticsearchUrl
    $env:QDRANT_URL = $QdrantUrl
    $env:QDRANT_PATH = 'data/indexes/qdrant_storage'
    $env:EMBEDDING_DEVICE = $EmbeddingDevice
    if ($Mode -eq 'cloud') {
        $env:LEGAL_RAG_LITELLM_URL = "http://127.0.0.1:$LiteLLMPort"
        $env:LEGAL_RAG_LITELLM_API_KEY = $litellmMasterKey
        $env:LEGAL_RAG_LITELLM_CLIENT_CONFIG = 'configs/litellm_client_cloud.yaml'
    } else {
        Remove-Item Env:LEGAL_RAG_LITELLM_URL, Env:LEGAL_RAG_LITELLM_API_KEY, Env:LEGAL_RAG_LITELLM_CLIENT_CONFIG -ErrorAction SilentlyContinue
    }
}

if ($CloudSummary) {
    $env:CLOUD_LLM_PROVIDER = 'openai_compatible'
    $env:CLOUD_LLM_BASE_URL = 'https://generativelanguage.googleapis.com/v1beta/openai/'
    $env:CLOUD_LLM_API_KEY = $geminiKey
    $env:CLOUD_LLM_MODEL = $SummaryModel
    $env:CLOUD_LLM_JSON_MODE = 'json_object'
    $env:CLOUD_LLM_TIMEOUT_SECONDS = '120'
    $env:CLOUD_LLM_MAX_RETRIES = '1'
} else {
    Remove-Item Env:CLOUD_LLM_PROVIDER, Env:CLOUD_LLM_BASE_URL, Env:CLOUD_LLM_API_KEY, Env:CLOUD_LLM_MODEL, Env:CLOUD_LLM_JSON_MODE -ErrorAction SilentlyContinue
}

Write-Host "[STEP] Starting FastAPI on http://127.0.0.1:$ApiPort ..."
$apiProc = Start-Process -FilePath $python `
    -WorkingDirectory $RepoRoot `
    -ArgumentList @('-m', 'uvicorn', 'api.main:app', '--host', '127.0.0.1', '--port', "$ApiPort") `
    -PassThru

$healthBody = Wait-HttpOk -Url ("http://127.0.0.1:{0}/api/v1/health" -f $ApiPort) -Label 'FastAPI' -TimeoutSeconds 90
Write-Host "[INFO] FastAPI health: $healthBody"

# Strip provider keys before starting Streamlit; Streamlit only needs the internal API key
Remove-Item Env:GEMINI_API_KEY, Env:LITELLM_MASTER_KEY, Env:LEGAL_RAG_LITELLM_API_KEY, Env:CLOUD_LLM_API_KEY, Env:LEGAL_RAG_SESSION_HASH_KEY -ErrorAction SilentlyContinue
$env:LEGAL_RAG_API_KEY = $apiKey
$env:LEGAL_RAG_LOCAL_API_URL = "http://127.0.0.1:$ApiPort/api/v1/ask"
$env:LEGAL_RAG_SUMMARY_API_URL = "http://127.0.0.1:$ApiPort/api/v1/summarize"
$env:LEGAL_RAG_REQUEST_TIMEOUT_SECONDS = '180'
$env:LEGAL_RAG_SUMMARY_TIMEOUT_SECONDS = '960'

Write-Host "[STEP] Starting Streamlit UI on http://localhost:$UiPort ..."
$uiProc = Start-Process -FilePath $python `
    -WorkingDirectory $RepoRoot `
    -ArgumentList @('-m', 'streamlit', 'run', 'frontend/streamlit_app.py', '--server.port', "$UiPort") `
    -PassThru

Wait-HttpOk -Url ("http://127.0.0.1:{0}/_stcore/health" -f $UiPort) -Label 'Streamlit UI' -TimeoutSeconds 45 | Out-Null

Write-Host ''
Write-Host '============================================================'
Write-Host "Web UI  : http://localhost:$UiPort"
Write-Host "API Docs: http://127.0.0.1:$ApiPort/docs"
Write-Host "PIDs    : FastAPI=$($apiProc.Id), Streamlit=$($uiProc.Id)"
Write-Host 'In the Streamlit sidebar, select: API -> Local'
Write-Host '============================================================'
