<#
.SYNOPSIS
    Start all GHCP-RCA-Lite services.
.DESCRIPTION
    Launches ChromaDB, the embedding server, the Node orchestrator,
    and the Streamlit UI. Run from the project root.
#>
param(
    [switch]$SkipChroma,
    [switch]$SkipEmbedder,
    [switch]$SkipOrchestrator,
    [switch]$SkipUI,
    [switch]$MockMode
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot

Push-Location $ProjectRoot

try {
    # ── Read ports from config.yaml via Python one-liners ──────────
    $ChromaPort = & python -c "import yaml; c=yaml.safe_load(open('config.yaml')); print(c['vector_store']['endpoint'].split(':')[-1])" 2>$null
    if (-not $ChromaPort) { $ChromaPort = "8000" }
    $EmbedderPort = & python -c "import yaml; c=yaml.safe_load(open('config.yaml')); print(c['embedder']['endpoint'].split(':')[-1])" 2>$null
    if (-not $EmbedderPort) { $EmbedderPort = "8081" }
    $OrchestratorPort = & python -c "import yaml; c=yaml.safe_load(open('config.yaml')); print(c['orchestrator']['port'])" 2>$null
    if (-not $OrchestratorPort) { $OrchestratorPort = "3100" }
    $ValidatorPort = & python -c "import yaml; c=yaml.safe_load(open('config.yaml')); print(c['orchestrator']['validator_port'])" 2>$null
    if (-not $ValidatorPort) { $ValidatorPort = "3101" }
    $UIPort = & python -c "import yaml; c=yaml.safe_load(open('config.yaml')); print(c.get('ui',{}).get('port',8501))" 2>$null
    if (-not $UIPort) { $UIPort = "8501" }

    # Load .env if present
    if (Test-Path ".env") {
        Get-Content ".env" | ForEach-Object {
            if ($_ -match "^\s*([^#][^=]+)=(.*)$") {
                [Environment]::SetEnvironmentVariable($Matches[1].Trim(), $Matches[2].Trim(), "Process")
            }
        }
        Write-Host "[env] Loaded .env" -ForegroundColor Green
    }

    if ($MockMode) {
        $env:MOCK_MODE = "true"
        Write-Host "[mock] MOCK_MODE enabled" -ForegroundColor Yellow
    }

    # 1. ChromaDB
    if (-not $SkipChroma) {
        Write-Host "[chroma] Starting ChromaDB on :${ChromaPort}..." -ForegroundColor Cyan
        $chromaJob = Start-Job -ScriptBlock {
            Set-Location $using:ProjectRoot
            & chroma run --path ./data/chroma --port $using:ChromaPort
        }
        Write-Host "[chroma] PID: $($chromaJob.Id)" -ForegroundColor Gray
        Start-Sleep -Seconds 2
    }

    # 2. Embedder
    if (-not $SkipEmbedder) {
        $ModelPath = $env:EMBEDDER_MODEL_PATH
        if (-not $ModelPath) {
            Write-Host "[embedder] ERROR: Set EMBEDDER_MODEL_PATH environment variable" -ForegroundColor Red
            Write-Host "[embedder] Example: `$env:EMBEDDER_MODEL_PATH = 'C:\models\nomic-embed-text-v1.5.Q8_0.gguf'" -ForegroundColor Yellow
            exit 1
        }
        Write-Host "[embedder] Starting llama-server (nomic-embed) on :${EmbedderPort}..." -ForegroundColor Cyan
        $embedJob = Start-Job -ScriptBlock {
            Set-Location $using:ProjectRoot
            & llama-server --model $using:ModelPath --embedding --ctx-size 8192 --batch-size 8192 --port $using:EmbedderPort --threads 4 --parallel 2
        }
        Write-Host "[embedder] PID: $($embedJob.Id)" -ForegroundColor Gray
        Start-Sleep -Seconds 3
    }

    # 3. Node orchestrator
    if (-not $SkipOrchestrator) {
        Write-Host "[orchestrator] Starting Node orchestrator on :${OrchestratorPort}..." -ForegroundColor Cyan
        $orchJob = Start-Job -ScriptBlock {
            Set-Location $using:ProjectRoot
            & node scripts/copilot_orchestrator.mjs
        }
        Write-Host "[orchestrator] PID: $($orchJob.Id)" -ForegroundColor Gray
        Start-Sleep -Seconds 2
    }

    # 4. Python sidecar (validation, feedback, preflight)
    Write-Host "[sidecar] Starting Python sidecar on :${ValidatorPort}..." -ForegroundColor Cyan
    $sidecarJob = Start-Job -ScriptBlock {
        Set-Location $using:ProjectRoot
        & python scripts/python_sidecar.py
    }
    Write-Host "[sidecar] PID: $($sidecarJob.Id)" -ForegroundColor Gray
    Start-Sleep -Seconds 1

    # 5. Streamlit UI
    if (-not $SkipUI) {
        Write-Host "[ui] Starting Streamlit UI on :${UIPort}..." -ForegroundColor Cyan
        $uiJob = Start-Job -ScriptBlock {
            Set-Location $using:ProjectRoot
            & streamlit run app.py --server.port $using:UIPort --server.headless true
        }
        Write-Host "[ui] PID: $($uiJob.Id)" -ForegroundColor Gray
    }

    Write-Host ""
    Write-Host "All services started. Use scripts/status.ps1 to check health." -ForegroundColor Green
    Write-Host "Use scripts/stop_all.ps1 to shut down." -ForegroundColor Green
    Write-Host ""

    # Save job IDs to temp file for stop_all.ps1
    $jobIds = @()
    if ($chromaJob)    { $jobIds += $chromaJob.Id }
    if ($embedJob)     { $jobIds += $embedJob.Id }
    if ($orchJob)      { $jobIds += $orchJob.Id }
    if ($sidecarJob)   { $jobIds += $sidecarJob.Id }
    if ($uiJob)        { $jobIds += $uiJob.Id }

    $jobIds | Out-File -FilePath "$ProjectRoot/.rca_jobs" -Force
    Write-Host "Job IDs saved to .rca_jobs" -ForegroundColor Gray
}
finally {
    Pop-Location
}
