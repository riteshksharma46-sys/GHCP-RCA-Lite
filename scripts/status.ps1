<#
.SYNOPSIS
    Check health of all GHCP-RCA-Lite services.
.DESCRIPTION
    Probes each service endpoint and reports status.
#>

$ErrorActionPreference = "SilentlyContinue"

# ── Read ports from config.yaml via Python one-liners ──────────
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Push-Location $ProjectRoot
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
Pop-Location

function Test-Endpoint {
    param([string]$Name, [string]$Url)
    try {
        $sw = [System.Diagnostics.Stopwatch]::StartNew()
        $response = Invoke-WebRequest -Uri $Url -TimeoutSec 5 -UseBasicParsing
        $sw.Stop()
        $ms = $sw.ElapsedMilliseconds
        if ($response.StatusCode -lt 400) {
            Write-Host "  [OK]    $Name  (${ms}ms)" -ForegroundColor Green
        } else {
            Write-Host "  [WARN]  $Name  HTTP $($response.StatusCode)" -ForegroundColor Yellow
        }
    } catch {
        Write-Host "  [DOWN]  $Name  — not responding" -ForegroundColor Red
    }
}

Write-Host ""
Write-Host "GHCP-RCA-Lite Service Status" -ForegroundColor Cyan
Write-Host "============================" -ForegroundColor Cyan
Write-Host ""

Test-Endpoint "ChromaDB        (:${ChromaPort})" "http://127.0.0.1:${ChromaPort}/api/v2/heartbeat"
Test-Endpoint "Embedder        (:${EmbedderPort})" "http://127.0.0.1:${EmbedderPort}/health"
Test-Endpoint "Sidecar         (:${ValidatorPort})" "http://127.0.0.1:${ValidatorPort}/health"
Test-Endpoint "Orchestrator    (:${OrchestratorPort})" "http://127.0.0.1:${OrchestratorPort}/health"
Test-Endpoint "Streamlit UI    (:${UIPort})" "http://127.0.0.1:${UIPort}/_stcore/health"

Write-Host ""

# Doctor check
Write-Host "Run full diagnostics: python scripts/doctor.py" -ForegroundColor Gray
Write-Host ""
