$ProjectRoot = Split-Path -Parent $PSScriptRoot
Push-Location $ProjectRoot

# ── Read embedder port from config.yaml ────────────────────────
$EmbedderPort = & python -c "import yaml; c=yaml.safe_load(open('config.yaml')); print(c['embedder']['endpoint'].split(':')[-1])" 2>$null
if (-not $EmbedderPort) { $EmbedderPort = "8081" }

# ── Resolve model path from environment variable ───────────────
$ModelPath = $env:EMBEDDER_MODEL_PATH
if (-not $ModelPath) {
    Write-Host "[embedder] ERROR: Set EMBEDDER_MODEL_PATH environment variable" -ForegroundColor Red
    Write-Host "[embedder] Example: `$env:EMBEDDER_MODEL_PATH = 'C:\models\nomic-embed-text-v1.5.Q8_0.gguf'" -ForegroundColor Yellow
    Pop-Location
    exit 1
}

Write-Host "[embedder] Starting llama-server (nomic-embed) on :${EmbedderPort}..." -ForegroundColor Cyan
& llama-server --model $ModelPath --embedding --ctx-size 8192 --batch-size 8192 --port $EmbedderPort --threads 4 --parallel 2
Pop-Location
