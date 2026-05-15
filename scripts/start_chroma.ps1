$ProjectRoot = Split-Path -Parent $PSScriptRoot
Push-Location $ProjectRoot
Write-Host "[chroma] Starting ChromaDB on :8000..." -ForegroundColor Cyan
& chroma run --path ./data/chroma --port 8000
Pop-Location
