<#
.SYNOPSIS
    One-time setup for live Vietnam Legal RAG Assistant on a fresh Windows checkout.
.DESCRIPTION
    Fetches Corpus v3 chunks/parents (outside Git), starts Docker Elasticsearch and Qdrant Server,
    downloads and restores the published Qdrant snapshot + metadata sidecar from GitHub Releases
    (with SHA-256 verification), and builds the Elasticsearch BM25 index.
    Pass -BuildQdrantIndex to embed from scratch with BAAI/bge-m3 instead of using the snapshot.
.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\setup_live.ps1
.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\setup_live.ps1 -BuildQdrantIndex
#>
[CmdletBinding()]
param(
    [string]$PythonExe = '',
    [string]$QdrantSnapshotPath = '',
    [string]$QdrantMetadataPath = '',
    [switch]$BuildQdrantIndex,
    [switch]$ForceSnapshotRestore,
    [switch]$RecreateBM25,
    [switch]$SkipCorpusFetch,
    [switch]$SkipDocker,
    [string]$ElasticsearchUrl = 'http://127.0.0.1:9200',
    [string]$QdrantUrl = 'http://127.0.0.1:6333',
    [string]$CollectionName = 'vietnam_legal_chunks_0490d2d4744a',
    [int]$ExpectedPoints = 46915,
    [string]$ReleaseBaseUrl = 'https://github.com/Loistarva/Vietnam-Legal-RAG-Assistant/releases/download/corpus-v3-chunks-0490d2d4744a'
)

$ErrorActionPreference = 'Stop'
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location $RepoRoot

$SnapshotAssetName = 'vietnam_legal_chunks_0490d2d4744a.snapshot'
$MetadataAssetName = 'vietnam_legal_chunks_0490d2d4744a_metadata.json'
$SnapshotSha256 = '1ea897fd55f74752ae3b84db89115cdc03f86364b187ce5e0a80cc6a44e5598d'
$MetadataSha256 = '85febd87ce2b16ed58f91867c063278a5821a54ec88d48c987bfc9d32c778e9a'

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
                return
            }
        } catch {
            Start-Sleep -Seconds 2
        }
    }
    throw "Timed out waiting for $Label at $Url"
}

function Test-FileSha256 {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][string]$ExpectedSha256
    )
    if (-not (Test-Path $Path)) {
        return $false
    }
    $actual = (Get-FileHash -Path $Path -Algorithm SHA256).Hash.ToLowerInvariant()
    return $actual -eq $ExpectedSha256.ToLowerInvariant()
}

function Get-VerifiedAsset {
    param(
        [Parameter(Mandatory = $true)][string]$Url,
        [Parameter(Mandatory = $true)][string]$Destination,
        [Parameter(Mandatory = $true)][string]$ExpectedSha256,
        [Parameter(Mandatory = $true)][string]$Label
    )
    if (Test-FileSha256 -Path $Destination -ExpectedSha256 $ExpectedSha256) {
        Write-Host "[OK] $Label already exists with verified SHA-256: $Destination"
        return
    }
    New-Item -ItemType Directory -Force -Path (Split-Path $Destination -Parent) | Out-Null
    $tmpPath = "$Destination.download"
    if (Test-Path $tmpPath) {
        Remove-Item -Path $tmpPath -Force
    }
    Write-Host "[STEP] Downloading $Label from $Url ..."
    & curl.exe --fail --location --retry 3 --output $tmpPath $Url
    if ($LASTEXITCODE -ne 0) {
        Remove-Item -Path $tmpPath -Force -ErrorAction SilentlyContinue
        throw "Failed to download $Label from $Url"
    }
    if (-not (Test-FileSha256 -Path $tmpPath -ExpectedSha256 $ExpectedSha256)) {
        $actual = (Get-FileHash -Path $tmpPath -Algorithm SHA256).Hash.ToLowerInvariant()
        Remove-Item -Path $tmpPath -Force -ErrorAction SilentlyContinue
        throw "SHA-256 mismatch for $Label (expected $ExpectedSha256, got $actual)."
    }
    Move-Item -Path $tmpPath -Destination $Destination -Force
    Write-Host "[OK] Downloaded and verified $Label -> $Destination"
}

$python = Resolve-PythonExecutable -Requested $PythonExe
Write-Host "[INFO] Repository root: $RepoRoot"
Write-Host "[INFO] Python: $python"

# 1. Fetch Corpus v3 chunks and parents (gitignored release assets)
$chunksPath = Join-Path $RepoRoot 'data\chunking_output_v3\release_20261207\chunks_v3.jsonl'
$parentsPath = Join-Path $RepoRoot 'data\chunking_output_v3\release_20261207\parents.json'
if (-not $SkipCorpusFetch) {
    if ((Test-Path $chunksPath) -and (Test-Path $parentsPath)) {
        Write-Host '[OK] Corpus v3 chunks_v3.jsonl and parents.json already exist.'
    } else {
        Write-Host '[STEP] Fetching Corpus v3 chunks and parents...'
        & $python 'scripts/fetch_corpus_v3_staging.py' --descriptor 'data/chunking_output_v3/release_20261207/chunks_asset.json'
        if ($LASTEXITCODE -ne 0) {
            throw 'Failed to fetch Corpus v3 assets.'
        }
    }
}

# 2. Start Elasticsearch and Qdrant Server via Docker Compose
if (-not $SkipDocker) {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        throw 'Docker CLI not found. Install Docker Desktop or pass -SkipDocker if services run natively.'
    }
    Write-Host '[STEP] Starting Elasticsearch container...'
    & docker compose up -d
    if ($LASTEXITCODE -ne 0) {
        throw 'docker compose up -d failed for Elasticsearch.'
    }
    Write-Host '[STEP] Starting Qdrant Server container...'
    & docker compose -f 'deployment\qdrant\docker-compose.qdrant.yml' up -d
    if ($LASTEXITCODE -ne 0) {
        throw 'docker compose up -d failed for Qdrant Server.'
    }
}

Wait-HttpOk -Url $ElasticsearchUrl -Label 'Elasticsearch' -TimeoutSeconds 120
Wait-HttpOk -Url $QdrantUrl -Label 'Qdrant Server' -TimeoutSeconds 60

# 3. Build Elasticsearch BM25 index (reads retrieval/config.yaml)
Write-Host '[STEP] Building Elasticsearch BM25 index...'
$recreateFlag = if ($RecreateBM25) { 'True' } else { 'False' }
$bm25Cmd = "from retrieval.build_bm25_index import build_bm25_index; print(build_bm25_index(es_url='$ElasticsearchUrl', recreate=$recreateFlag))"
& $python -c $bm25Cmd
if ($LASTEXITCODE -ne 0) {
    throw 'Failed to build BM25 index in Elasticsearch.'
}

# 4. Prepare Qdrant collection and metadata sidecar
$metadataTarget = Join-Path $RepoRoot ("data\indexes\{0}_metadata.json" -f $CollectionName)
$collectionUrl = "{0}/collections/{1}" -f $QdrantUrl.TrimEnd('/'), $CollectionName

if ($BuildQdrantIndex) {
    Write-Host '[STEP] Building embedded Qdrant index with BAAI/bge-m3 (this may take 15-60 minutes)...'
    & $python 'scripts/build_index.py' --recreate
    if ($LASTEXITCODE -ne 0) {
        throw 'scripts/build_index.py failed.'
    }
    Write-Host '[STEP] Migrating embedded Qdrant collection to Qdrant Server...'
    & $python 'deployment/qdrant/migrate_local_to_server.py' `
        --source-path 'data/indexes/qdrant_storage' `
        --url $QdrantUrl `
        --collection $CollectionName `
        --expected-count $ExpectedPoints
    if ($LASTEXITCODE -ne 0) {
        throw 'Qdrant migration to server failed.'
    }
} else {
    # Ensure metadata sidecar exists
    if ($QdrantMetadataPath) {
        if (-not (Test-Path $QdrantMetadataPath)) {
            throw "Qdrant metadata file not found: $QdrantMetadataPath"
        }
        New-Item -ItemType Directory -Force -Path (Split-Path $metadataTarget -Parent) | Out-Null
        Copy-Item -Path $QdrantMetadataPath -Destination $metadataTarget -Force
        Write-Host "[OK] Copied Qdrant metadata sidecar to $metadataTarget"
    } else {
        $metadataUrl = "{0}/{1}" -f $ReleaseBaseUrl.TrimEnd('/'), $MetadataAssetName
        Get-VerifiedAsset -Url $metadataUrl -Destination $metadataTarget -ExpectedSha256 $MetadataSha256 -Label $MetadataAssetName
    }

    # Check whether Qdrant Server already has the collection loaded
    $needsRestore = $true
    if (-not $ForceSnapshotRestore) {
        try {
            $existing = Invoke-RestMethod -Uri $collectionUrl -TimeoutSec 10
            if ($existing.result.points_count -eq $ExpectedPoints) {
                Write-Host "[OK] Qdrant collection '$CollectionName' already has $ExpectedPoints points; skipping snapshot restore."
                $needsRestore = $false
            }
        } catch {
            $needsRestore = $true
        }
    }

    if ($needsRestore) {
        if ($QdrantSnapshotPath) {
            if (-not (Test-Path $QdrantSnapshotPath)) {
                throw "Qdrant snapshot file not found: $QdrantSnapshotPath"
            }
            $resolvedSnapshot = (Resolve-Path $QdrantSnapshotPath).Path
        } else {
            $defaultSnapshot = Join-Path $RepoRoot ("data\indexes\snapshots\{0}" -f $SnapshotAssetName)
            $snapshotUrl = "{0}/{1}" -f $ReleaseBaseUrl.TrimEnd('/'), $SnapshotAssetName
            Get-VerifiedAsset -Url $snapshotUrl -Destination $defaultSnapshot -ExpectedSha256 $SnapshotSha256 -Label $SnapshotAssetName
            $resolvedSnapshot = $defaultSnapshot
        }

        $uploadUrl = "{0}/collections/{1}/snapshots/upload?priority=snapshot" -f $QdrantUrl.TrimEnd('/'), $CollectionName
        Write-Host "[STEP] Restoring Qdrant snapshot into collection '$CollectionName'..."
        & curl.exe --fail --silent --show-error -X POST $uploadUrl -F ("snapshot=@{0}" -f $resolvedSnapshot)
        if ($LASTEXITCODE -ne 0) {
            throw 'Failed to upload Qdrant snapshot.'
        }
        Write-Host ''
        Write-Host '[OK] Qdrant snapshot restored.'
    }
}

# 5. Final verification of Qdrant collection and sidecar metadata
$colInfo = Invoke-RestMethod -Uri $collectionUrl -TimeoutSec 10
$points = $colInfo.result.points_count
Write-Host "[OK] Qdrant collection '$CollectionName' has $points points."
if ($points -ne $ExpectedPoints) {
    throw "Expected $ExpectedPoints points in '$CollectionName', found $points."
}
if (-not (Test-Path $metadataTarget)) {
    throw "Missing Qdrant metadata sidecar: $metadataTarget"
}
Write-Host "[OK] Verified metadata sidecar: $metadataTarget"

Write-Host ''
Write-Host 'Setup finished. Next step:'
Write-Host '  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start_web.ps1 -Mode cloud'
