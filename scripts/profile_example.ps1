<#
.SYNOPSIS
    PowerShell profile for GHCP-RCA-Lite (RTCE AI Lite).
.DESCRIPTION
    Copy this file's contents into your $PROFILE.  Update the placeholder
    values marked "# <-- UPDATE" to match your environment.

    Quick setup:
        notepad $PROFILE          # open profile
        # paste contents, save
        . $PROFILE                # reload

    Services managed (startup order):
        1. ChromaDB          :8000   — vector store
        2. Embedder          :8081   — nomic-embed via uvicorn
        3. Python Sidecar    :3101   — validation / preflight
        4. Node Orchestrator :3100   — Copilot SDK bridge
        5. Streamlit UI      :8501   — web interface
#>

# ============================================================================
#  1. USER CONFIGURATION — update these for your environment
# ============================================================================

$env:RCA_HOME = "C:\path\to\GHCP-RCA-Lite-Project"  # <-- UPDATE

# Corporate proxy (uncomment and set if behind a proxy)
# $env:HTTP_PROXY  = 'http://127.0.0.1:9000'                      # <-- UPDATE
# $env:HTTPS_PROXY = 'http://127.0.0.1:9000'                      # <-- UPDATE
# $env:NO_PROXY    = 'localhost,127.0.0.1'

# Self-signed cert workaround (set to '0' only if needed)
# $env:NODE_TLS_REJECT_UNAUTHORIZED = '0'                         # <-- UPDATE

# Python alias (update path to your Python 3.12+ install)
# Set-Alias python  "C:\Python312\python.exe"  # <-- UPDATE path to your Python 3.12+
# Set-Alias python3 "C:\Python312\python.exe"  # <-- UPDATE path to your Python 3.12+

# ============================================================================
#  2. SERVICE PORTS (read from config.yaml, with fallbacks)
# ============================================================================

Push-Location $env:RCA_HOME
$_ChromaPort = & python -c "import yaml; c=yaml.safe_load(open('config.yaml')); print(c['vector_store']['endpoint'].split(':')[-1])" 2>$null
if (-not $_ChromaPort) { $_ChromaPort = "8000" }
$_EmbedderPort = & python -c "import yaml; c=yaml.safe_load(open('config.yaml')); print(c['embedder']['endpoint'].split(':')[-1])" 2>$null
if (-not $_EmbedderPort) { $_EmbedderPort = "8081" }
$_OrchestratorPort = & python -c "import yaml; c=yaml.safe_load(open('config.yaml')); print(c['orchestrator']['port'])" 2>$null
if (-not $_OrchestratorPort) { $_OrchestratorPort = "3100" }
$_ValidatorPort = & python -c "import yaml; c=yaml.safe_load(open('config.yaml')); print(c['orchestrator']['validator_port'])" 2>$null
if (-not $_ValidatorPort) { $_ValidatorPort = "3101" }
$_UIPort = & python -c "import yaml; c=yaml.safe_load(open('config.yaml')); print(c.get('ui',{}).get('port',8501))" 2>$null
if (-not $_UIPort) { $_UIPort = "8501" }
Pop-Location

$script:RCA_PORTS = @{
    ChromaDB     = [int]$_ChromaPort
    Embedder     = [int]$_EmbedderPort
    Sidecar      = [int]$_ValidatorPort
    Orchestrator = [int]$_OrchestratorPort
    Streamlit    = [int]$_UIPort
}

# ============================================================================
#  3. INTERNAL UTILITIES
# ============================================================================

function _Kill-Port([int]$Port) {
    <# Kill every process listening on the given port. #>
    $conns = Get-NetTCPConnection -LocalPort $Port -ErrorAction SilentlyContinue
    if ($conns) {
        $pids = $conns | Select-Object -ExpandProperty OwningProcess -Unique
        foreach ($p in $pids) {
            if ($p -and $p -ne 0) {
                Stop-Process -Id $p -Force -ErrorAction SilentlyContinue
                Write-Host "  Killed PID $p on :$Port" -ForegroundColor DarkGray
            }
        }
    }
}

function _Wait-PortFree([int]$Port, [int]$MaxSec = 10) {
    <# Block until nothing is listening on $Port (max $MaxSec seconds). #>
    for ($i = 0; $i -lt $MaxSec; $i++) {
        $l = Get-NetTCPConnection -LocalPort $Port -ErrorAction SilentlyContinue
        if (-not $l) { return $true }
        Start-Sleep -Seconds 1
    }
    return $false
}

function _Wait-PortListening([int]$Port, [int]$MaxSec = 15) {
    <# Block until something is listening on $Port (max $MaxSec seconds). #>
    for ($i = 0; $i -lt $MaxSec; $i++) {
        $l = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
        if ($l) { return $true }
        Start-Sleep -Seconds 1
    }
    return $false
}

# ============================================================================
#  4. QUICK NAVIGATION
# ============================================================================

function Enter-RCA {
    Set-Location $env:RCA_HOME
    Write-Host "→ $env:RCA_HOME" -ForegroundColor Cyan
}
Set-Alias rca Enter-RCA

# ============================================================================
#  5. PER-SERVICE START FUNCTIONS
# ============================================================================

# -- ChromaDB (port 8000) ----------------------------------------------------
function Start-ChromaDb {
    $port = $script:RCA_PORTS.ChromaDB

    # Already running?
    $existing = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    if ($existing) {
        Write-Host "[chroma] Already running on :$port" -ForegroundColor Yellow
        return
    }

    Write-Host "[chroma] Starting ChromaDB on :$port ..." -ForegroundColor Green
    Push-Location $env:RCA_HOME
    Start-Process -NoNewWindow -FilePath "chroma" -ArgumentList "run","--path","./data/chroma","--port","$port" `
        -RedirectStandardOutput "logs\chroma_stdout.log" -RedirectStandardError "logs\chroma_stderr.log"
    Pop-Location

    if (_Wait-PortListening $port 15) {
        Write-Host "[chroma] Ready (PID $((Get-NetTCPConnection -LocalPort $port -State Listen | Select-Object -First 1).OwningProcess))" -ForegroundColor Green
    } else {
        Write-Host "[chroma] FAILED to start. Check logs\chroma_stderr.log" -ForegroundColor Red
    }
}

# -- Embedder (port 8081) ----------------------------------------------------
function Start-Embedder {
    $port = $script:RCA_PORTS.Embedder

    $existing = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    if ($existing) {
        Write-Host "[embedder] Already running on :$port" -ForegroundColor Yellow
        return
    }

    # Kill stale processes
    _Kill-Port $port
    _Wait-PortFree $port 5

    Write-Host "[embedder] Starting embedding server on :$port ..." -ForegroundColor Green
    Push-Location $env:RCA_HOME

    # ── Model path from environment variable ──
    $ModelPath = $env:EMBEDDER_MODEL_PATH
    if (-not $ModelPath) {
        Write-Host "[embedder] ERROR: Set EMBEDDER_MODEL_PATH environment variable" -ForegroundColor Red
        Write-Host "[embedder] Example: `$env:EMBEDDER_MODEL_PATH = 'C:\models\nomic-embed-text-v1.5.Q8_0.gguf'" -ForegroundColor Yellow
        return
    }
    Start-Process -NoNewWindow -FilePath "llama-server" `
        -ArgumentList "--model",$ModelPath,"--embedding","--ctx-size","8192",`
                      "--batch-size","8192","--port","$port","--threads","4","--parallel","2" `
        -RedirectStandardOutput "logs\embedder_stdout.log" -RedirectStandardError "logs\embedder_stderr.log"

    Pop-Location

    if (_Wait-PortListening $port 20) {
        Write-Host "[embedder] Ready (PID $((Get-NetTCPConnection -LocalPort $port -State Listen | Select-Object -First 1).OwningProcess))" -ForegroundColor Green
    } else {
        Write-Host "[embedder] FAILED to start. Check logs\embedder_stderr.log" -ForegroundColor Red
    }
}

# -- Python Sidecar (port 3101) ----------------------------------------------
function Start-Sidecar {
    $port = $script:RCA_PORTS.Sidecar

    $existing = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    if ($existing) {
        Write-Host "[sidecar] Already running on :$port" -ForegroundColor Yellow
        return
    }

    _Kill-Port $port
    _Wait-PortFree $port 5

    Write-Host "[sidecar] Starting Python sidecar on :$port ..." -ForegroundColor Green
    Push-Location $env:RCA_HOME
    Start-Process -NoNewWindow -FilePath "python" `
        -ArgumentList "scripts/python_sidecar.py" `
        -RedirectStandardOutput "logs\sidecar_stdout.log" -RedirectStandardError "logs\sidecar_stderr.log"
    Pop-Location

    if (_Wait-PortListening $port 10) {
        Write-Host "[sidecar] Ready (PID $((Get-NetTCPConnection -LocalPort $port -State Listen | Select-Object -First 1).OwningProcess))" -ForegroundColor Green
    } else {
        Write-Host "[sidecar] FAILED to start. Check logs\sidecar_stderr.log" -ForegroundColor Red
    }
}

# -- Node Orchestrator (port 3100) -------------------------------------------
function Start-Orchestrator {
    $port = $script:RCA_PORTS.Orchestrator

    $existing = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    if ($existing) {
        Write-Host "[orchestrator] Already running on :$port" -ForegroundColor Yellow
        return
    }

    # Sidecar must be up first
    $sidecarPort = $script:RCA_PORTS.Sidecar
    $sidecarUp = Get-NetTCPConnection -LocalPort $sidecarPort -State Listen -ErrorAction SilentlyContinue
    if (-not $sidecarUp) {
        Write-Host "[orchestrator] Sidecar not running — starting it first..." -ForegroundColor Yellow
        Start-Sidecar
    }

    _Kill-Port $port
    _Wait-PortFree $port 5

    Write-Host "[orchestrator] Starting Node orchestrator on :$port ..." -ForegroundColor Green
    Push-Location $env:RCA_HOME
    Start-Process -NoNewWindow -FilePath "node" `
        -ArgumentList "scripts/copilot_orchestrator.mjs" `
        -RedirectStandardOutput "logs\orchestrator_stdout.log" -RedirectStandardError "logs\orchestrator_stderr.log"
    Pop-Location

    if (_Wait-PortListening $port 10) {
        Write-Host "[orchestrator] Ready (PID $((Get-NetTCPConnection -LocalPort $port -State Listen | Select-Object -First 1).OwningProcess))" -ForegroundColor Green
    } else {
        Write-Host "[orchestrator] FAILED to start. Check logs\orchestrator_stderr.log" -ForegroundColor Red
    }
}

# -- Streamlit UI (port 8501) ------------------------------------------------
function Start-RCApp {
    $port = $script:RCA_PORTS.Streamlit

    # Kill stale Streamlit
    $existing = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    if ($existing) {
        Write-Host "[ui] Killing stale Streamlit on :$port ..." -ForegroundColor DarkYellow
        _Kill-Port $port
        _Wait-PortFree $port 5
    }

    Write-Host "[ui] Starting Streamlit UI on :$port ..." -ForegroundColor Green
    Push-Location $env:RCA_HOME

    # Clear transient env vars so stale values don't leak
    @(
        'SPLUNK_PASSWORD', 'SPLUNK_SSO_PASSWORD',
        'SERVICENOW_PASSWORD', 'MOCK_MODE'
    ) | ForEach-Object {
        [System.Environment]::SetEnvironmentVariable($_, $null, 'Process')
    }

    # Load .env if present
    if (Test-Path ".env") {
        Get-Content ".env" | ForEach-Object {
            if ($_ -match '^\s*([^#][^=]+)=(.*)$') {
                [System.Environment]::SetEnvironmentVariable($Matches[1].Trim(), $Matches[2].Trim(), 'Process')
            }
        }
    }

    # CRITICAL: unset HTTP_PROXY for Streamlit if the proxy breaks websockets
    # Uncomment if Streamlit fails to connect with proxy enabled:
    # $env:HTTP_PROXY  = $null
    # $env:HTTPS_PROXY = $null

    Write-Host "[ui] Opening http://localhost:$port" -ForegroundColor Cyan

    # Streamlit runs in foreground so you see its logs
    streamlit run app.py --server.port $port --server.headless true
    Pop-Location
}

# ============================================================================
#  6. COMBINED START / STOP / RESTART
# ============================================================================

function Start-RCAll {
    <# Start all 5 services in dependency order. Streamlit runs in foreground. #>
    param(
        [switch]$MockMode,
        [switch]$SkipChroma,
        [switch]$SkipEmbedder
    )

    Write-Host "" -ForegroundColor Cyan
    Write-Host "==========================================" -ForegroundColor Cyan
    Write-Host "  RTCE AI Lite — Starting all services"     -ForegroundColor Cyan
    Write-Host "==========================================" -ForegroundColor Cyan
    Write-Host ""

    if ($MockMode) {
        $env:MOCK_MODE = "true"
        Write-Host "[mock] MOCK_MODE enabled — MCP tools return stubs" -ForegroundColor Yellow
        Write-Host ""
    }

    # 1. ChromaDB
    if (-not $SkipChroma)   { Start-ChromaDb }

    # 2. Embedder
    if (-not $SkipEmbedder) { Start-Embedder }

    # 3. Python Sidecar
    Start-Sidecar

    # 4. Node Orchestrator
    Start-Orchestrator

    Write-Host ""
    Write-Host "  All backend services started." -ForegroundColor Green
    Write-Host "  Starting Streamlit UI (foreground)..." -ForegroundColor Green
    Write-Host ""

    # 5. Streamlit (foreground — Ctrl+C stops it, then run rca-stop for backends)
    Start-RCApp
}

function Stop-RCAll {
    <# Kill all services on known ports. #>
    Write-Host ""
    Write-Host "Shutting down RTCE AI Lite services..." -ForegroundColor Yellow

    # Reverse order: UI → Orchestrator → Sidecar → Embedder → ChromaDB
    foreach ($svc in @('Streamlit','Orchestrator','Sidecar','Embedder','ChromaDB')) {
        $port = $script:RCA_PORTS[$svc]
        $conns = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
        if ($conns) {
            _Kill-Port $port
            Write-Host "  [$svc] stopped (:$port)" -ForegroundColor Yellow
        } else {
            Write-Host "  [$svc] was not running (:$port)" -ForegroundColor DarkGray
        }
    }

    Write-Host ""
    Write-Host "All services stopped." -ForegroundColor Green
}

function Restart-RCAll {
    Stop-RCAll
    Start-Sleep -Seconds 3
    Start-RCAll @args
}

# ============================================================================
#  7. STATUS / HEALTH CHECK
# ============================================================================

function Get-RCAStatus {
    Write-Host ""
    Write-Host "RTCE AI Lite — Service Status" -ForegroundColor Cyan
    Write-Host "==============================" -ForegroundColor Cyan
    Write-Host ""

    $endpoints = @(
        @{ Name = "ChromaDB";     Port = $script:RCA_PORTS.ChromaDB;     Url = "http://127.0.0.1:$($script:RCA_PORTS.ChromaDB)/api/v2/heartbeat" },
        @{ Name = "Embedder";     Port = $script:RCA_PORTS.Embedder;     Url = "http://127.0.0.1:$($script:RCA_PORTS.Embedder)/health" },
        @{ Name = "Sidecar";      Port = $script:RCA_PORTS.Sidecar;      Url = "http://127.0.0.1:$($script:RCA_PORTS.Sidecar)/health" },
        @{ Name = "Orchestrator"; Port = $script:RCA_PORTS.Orchestrator; Url = "http://127.0.0.1:$($script:RCA_PORTS.Orchestrator)/health" },
        @{ Name = "Streamlit";    Port = $script:RCA_PORTS.Streamlit;    Url = "http://127.0.0.1:$($script:RCA_PORTS.Streamlit)/_stcore/health" }
    )

    foreach ($ep in $endpoints) {
        $padded = $ep.Name.PadRight(14)
        try {
            $sw = [System.Diagnostics.Stopwatch]::StartNew()
            $r = Invoke-WebRequest -Uri $ep.Url -TimeoutSec 5 -UseBasicParsing -ErrorAction Stop
            $sw.Stop()
            if ($r.StatusCode -lt 400) {
                Write-Host "  [OK]    $padded :$($ep.Port)  ($($sw.ElapsedMilliseconds)ms)" -ForegroundColor Green
            } else {
                Write-Host "  [WARN]  $padded :$($ep.Port)  HTTP $($r.StatusCode)" -ForegroundColor Yellow
            }
        } catch {
            Write-Host "  [DOWN]  $padded :$($ep.Port)  — not responding" -ForegroundColor Red
        }
    }

    Write-Host ""

    # Cookie freshness check
    $cookieDir = Join-Path $env:RCA_HOME "data\cookies"
    if (Test-Path $cookieDir) {
        Write-Host "  Cookie files:" -ForegroundColor DarkGray
        foreach ($cf in (Get-ChildItem $cookieDir -Filter "*.json" -ErrorAction SilentlyContinue)) {
            $age = [math]::Round(((Get-Date) - $cf.LastWriteTime).TotalMinutes)
            $color = if ($age -lt 20) { "Green" } elseif ($age -lt 30) { "Yellow" } else { "Red" }
            Write-Host "    $($cf.Name.PadRight(25)) last updated ${age}m ago" -ForegroundColor $color
        }
    }

    Write-Host ""
    Write-Host "  Full diagnostics:  rca-doctor" -ForegroundColor DarkGray
    Write-Host ""
}

# ============================================================================
#  8. SSO COOKIE REFRESH
# ============================================================================

function Invoke-RCA-SSO {
    <#
    .SYNOPSIS
        Refresh SSO cookies for ServiceNow and Splunk.
    .DESCRIPTION
        This function is a PLACEHOLDER.  Replace the body with your
        organisation's cookie extraction logic, or call the parent
        rca-agent-GHCP project's implementation.

        Typical flow:
          1. ServiceNow — extract cookies from Edge via CDP
          2. Splunk     — Playwright with msedge channel

        Cookies are saved to:
          $env:RCA_HOME\data\cookies\servicenow.json
          $env:RCA_HOME\data\cookies\splunk.json
    #>

    Write-Host ""
    Write-Host "============================================" -ForegroundColor Yellow
    Write-Host " RTCE AI Lite — SSO Cookie Refresh"          -ForegroundColor Yellow
    Write-Host "============================================" -ForegroundColor Yellow
    Write-Host ""

    $cookieDir = Join-Path $env:RCA_HOME "data\cookies"
    if (-not (Test-Path $cookieDir)) {
        New-Item -ItemType Directory -Path $cookieDir -Force | Out-Null
    }

    # ── ServiceNow ──────────────────────────────────────────
    Write-Host "[snow] Refreshing ServiceNow cookies..." -ForegroundColor Cyan

    # PLACEHOLDER: Replace with your cookie extraction.
    # Example using the parent project's implementation:
    #   & "$env:USERPROFILE\rca-agent-GHCP\scripts\extract_snow_cookies.ps1" `
    #       -OutputPath "$cookieDir\servicenow.json"

    Write-Host "[snow] TODO — wire up ServiceNow cookie extraction" -ForegroundColor Red
    Write-Host ""

    # ── Splunk ──────────────────────────────────────────────
    Write-Host "[splunk] Refreshing Splunk session token..." -ForegroundColor Cyan

    # PLACEHOLDER: Replace with your Playwright-based extraction.
    # Example:
    #   python -c "from sso_tools import refresh_splunk; refresh_splunk('$cookieDir\splunk.json')"

    Write-Host "[splunk] TODO — wire up Splunk token extraction" -ForegroundColor Red
    Write-Host ""

    # ── Summary ─────────────────────────────────────────────
    Write-Host "Cookie status after refresh:" -ForegroundColor Cyan
    foreach ($cf in (Get-ChildItem $cookieDir -Filter "*.json" -ErrorAction SilentlyContinue)) {
        $age = [math]::Round(((Get-Date) - $cf.LastWriteTime).TotalMinutes)
        $color = if ($age -lt 5) { "Green" } else { "Yellow" }
        Write-Host "  $($cf.Name.PadRight(25)) ${age}m old" -ForegroundColor $color
    }
    Write-Host ""
}

# ============================================================================
#  9. CONVENIENCE WRAPPERS
# ============================================================================

function Invoke-RCA-Doctor {
    Push-Location $env:RCA_HOME
    python scripts/doctor.py @args
    Pop-Location
}

function Invoke-RCA-Secrets {
    Push-Location $env:RCA_HOME
    python manage_secrets.py @args
    Pop-Location
}

function Invoke-RCA-Test {
    Push-Location $env:RCA_HOME
    python -m pytest tests/ -v @args
    Pop-Location
}

function Invoke-RCA-Ingest {
    <# Run the ingestion pipeline for vendor docs. #>
    param(
        [Parameter(Mandatory)]
        [string]$Universe
    )
    Push-Location $env:RCA_HOME
    python -m ingestion.ingest_vendor_docs --universe $Universe @args
    Pop-Location
}

function Invoke-RCA-Logs {
    <# Tail the most recent audit log. #>
    $logDir = Join-Path $env:RCA_HOME "logs\audit"
    $latest = Get-ChildItem $logDir -Filter "*.jsonl" -ErrorAction SilentlyContinue |
              Sort-Object Name -Descending | Select-Object -First 1
    if ($latest) {
        Write-Host "Tailing $($latest.Name)  (Ctrl+C to stop)" -ForegroundColor Cyan
        Get-Content $latest.FullName -Tail 20 -Wait
    } else {
        Write-Host "No audit logs found in $logDir" -ForegroundColor Yellow
    }
}

function Start-RCA-Mock {
    <# Start in mock mode — skip ChromaDB and Embedder, MCP tools return stubs. #>
    Start-RCAll -MockMode -SkipChroma -SkipEmbedder
}

# ============================================================================
#  10. ALIASES
# ============================================================================

Set-Alias rca-start    Start-RCAll
Set-Alias rca-stop     Stop-RCAll
Set-Alias rca-restart  Restart-RCAll
Set-Alias rca-status   Get-RCAStatus
Set-Alias rca-sso      Invoke-RCA-SSO
Set-Alias rca-doctor   Invoke-RCA-Doctor
Set-Alias rca-secrets  Invoke-RCA-Secrets
Set-Alias rca-test     Invoke-RCA-Test
Set-Alias rca-ingest   Invoke-RCA-Ingest
Set-Alias rca-logs     Invoke-RCA-Logs
Set-Alias rca-mock     Start-RCA-Mock

# ============================================================================
#  11. QUICK REFERENCE (shown on profile load)
# ============================================================================

Write-Host ""
Write-Host "  RTCE AI Lite loaded. Commands:" -ForegroundColor DarkCyan
Write-Host "    rca           — cd to project root"          -ForegroundColor DarkGray
Write-Host "    rca-start     — start all services"          -ForegroundColor DarkGray
Write-Host "    rca-stop      — stop all services"           -ForegroundColor DarkGray
Write-Host "    rca-restart   — restart all services"        -ForegroundColor DarkGray
Write-Host "    rca-status    — health check all ports"      -ForegroundColor DarkGray
Write-Host "    rca-mock      — start in mock/demo mode"     -ForegroundColor DarkGray
Write-Host "    rca-sso       — refresh SSO cookies"         -ForegroundColor DarkGray
Write-Host "    rca-doctor    — full diagnostics"            -ForegroundColor DarkGray
Write-Host "    rca-test      — run test suite"              -ForegroundColor DarkGray
Write-Host "    rca-ingest    — ingest vendor docs"          -ForegroundColor DarkGray
Write-Host "    rca-logs      — tail audit log"              -ForegroundColor DarkGray
Write-Host "    rca-secrets   — manage keyring secrets"      -ForegroundColor DarkGray
Write-Host ""
