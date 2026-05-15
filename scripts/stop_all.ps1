<#
.SYNOPSIS
    Stop all GHCP-RCA-Lite services.
.DESCRIPTION
    Stops background jobs started by start_all.ps1 and kills any
    processes on the known service ports.
#>

$ErrorActionPreference = "SilentlyContinue"
$ProjectRoot = Split-Path -Parent $PSScriptRoot

# ── Read ports from config.yaml via Python one-liners ──────────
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

# Stop PowerShell background jobs from start_all.ps1
$jobFile = Join-Path $ProjectRoot ".rca_jobs"
if (Test-Path $jobFile) {
    $jobIds = Get-Content $jobFile
    foreach ($id in $jobIds) {
        $id = $id.Trim()
        if ($id) {
            Stop-Job -Id $id -ErrorAction SilentlyContinue
            Remove-Job -Id $id -Force -ErrorAction SilentlyContinue
            Write-Host "[stop] Stopped job $id" -ForegroundColor Yellow
        }
    }
    Remove-Item $jobFile -Force
}

# Kill processes on known ports as fallback
$ports = @(
    @{Port=[int]$ChromaPort; Name="ChromaDB"},
    @{Port=[int]$EmbedderPort; Name="Embedder"},
    @{Port=[int]$ValidatorPort; Name="Sidecar"},
    @{Port=[int]$OrchestratorPort; Name="Orchestrator"},
    @{Port=[int]$UIPort; Name="Streamlit"}
)

foreach ($svc in $ports) {
    $connections = Get-NetTCPConnection -LocalPort $svc.Port -State Listen -ErrorAction SilentlyContinue
    foreach ($conn in $connections) {
        $proc = Get-Process -Id $conn.OwningProcess -ErrorAction SilentlyContinue
        if ($proc) {
            Write-Host "[stop] Killing $($svc.Name) (PID: $($proc.Id)) on port $($svc.Port)" -ForegroundColor Yellow
            Stop-Process -Id $proc.Id -Force
        }
    }
}

Write-Host ""
Write-Host "All services stopped." -ForegroundColor Green
