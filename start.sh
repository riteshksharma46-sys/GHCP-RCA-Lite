#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$PROJECT_DIR"

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

echo "=========================================="
echo "  GHCP-RCA-Lite — Startup Script"
echo "=========================================="

# ── Check dependencies ──────────────────────────────────────
echo ""
echo "Checking dependencies..."

check_cmd() {
    if command -v "$1" &>/dev/null; then
        echo -e "  ${GREEN}✓${NC} $1 found"
        return 0
    else
        echo -e "  ${RED}✗${NC} $1 not found"
        return 1
    fi
}

MISSING=0
check_cmd python || MISSING=1
check_cmd node || MISSING=1
check_cmd streamlit || MISSING=1

if [ "$MISSING" -eq 1 ]; then
    echo -e "\n${RED}Missing required dependencies. Install them and try again.${NC}"
    exit 1
fi

# ── Check config ────────────────────────────────────────────
if [ ! -f "config.yaml" ]; then
    echo -e "\n${RED}config.yaml not found. Run the Onboarding Wizard first.${NC}"
    exit 1
fi
echo -e "  ${GREEN}✓${NC} config.yaml found"

# ── Check .env ──────────────────────────────────────────────
if [ -f ".env" ]; then
    echo -e "  ${GREEN}✓${NC} .env file found"
else
    echo -e "  ${YELLOW}!${NC} No .env file — using keyring/defaults for secrets"
fi

# ── Start Python sidecar ────────────────────────────────────
echo ""
echo "Starting Python sidecar..."
python scripts/python_sidecar.py &
SIDECAR_PID=$!
echo "  PID: $SIDECAR_PID"

# Wait for sidecar health
SIDECAR_PORT=$(python -c "import yaml; c=yaml.safe_load(open('config.yaml')); print(c.get('orchestrator',{}).get('validator_port',3101))" 2>/dev/null || echo 3101)
for i in $(seq 1 10); do
    if curl -sf "http://127.0.0.1:${SIDECAR_PORT}/health" >/dev/null 2>&1; then
        echo -e "  ${GREEN}✓${NC} Sidecar healthy on port ${SIDECAR_PORT}"
        break
    fi
    if [ "$i" -eq 10 ]; then
        echo -e "  ${RED}✗${NC} Sidecar failed to start"
        kill "$SIDECAR_PID" 2>/dev/null || true
        exit 1
    fi
    sleep 1
done

# ── Start Node orchestrator ─────────────────────────────────
echo ""
echo "Starting Node orchestrator..."
node scripts/copilot_orchestrator.mjs &
ORCH_PID=$!
echo "  PID: $ORCH_PID"

ORCH_PORT=$(python -c "import yaml; c=yaml.safe_load(open('config.yaml')); print(c.get('orchestrator',{}).get('port',3100))" 2>/dev/null || echo 3100)
for i in $(seq 1 10); do
    if curl -sf "http://127.0.0.1:${ORCH_PORT}/health" >/dev/null 2>&1; then
        echo -e "  ${GREEN}✓${NC} Orchestrator healthy on port ${ORCH_PORT}"
        break
    fi
    if [ "$i" -eq 10 ]; then
        echo -e "  ${RED}✗${NC} Orchestrator failed to start"
        kill "$SIDECAR_PID" "$ORCH_PID" 2>/dev/null || true
        exit 1
    fi
    sleep 1
done

# ── Start Streamlit ─────────────────────────────────────────
echo ""
echo "Starting Streamlit UI..."
UI_PORT=$(python -c "import yaml; c=yaml.safe_load(open('config.yaml')); print(c.get('ui',{}).get('port',8501))" 2>/dev/null || echo 8501)
streamlit run app.py --server.port "$UI_PORT" --server.headless true &
UI_PID=$!
echo "  PID: $UI_PID"

sleep 3
if kill -0 "$UI_PID" 2>/dev/null; then
    echo -e "  ${GREEN}✓${NC} Streamlit running on http://127.0.0.1:${UI_PORT}"
else
    echo -e "  ${RED}✗${NC} Streamlit failed to start"
    kill "$SIDECAR_PID" "$ORCH_PID" 2>/dev/null || true
    exit 1
fi

# ── Summary ─────────────────────────────────────────────────
echo ""
echo "=========================================="
echo -e "  ${GREEN}All services running${NC}"
echo "=========================================="
echo "  Sidecar:      http://127.0.0.1:${SIDECAR_PORT}"
echo "  Orchestrator:  http://127.0.0.1:${ORCH_PORT}"
echo "  Streamlit UI:  http://127.0.0.1:${UI_PORT}"
echo ""
echo "  PIDs: sidecar=$SIDECAR_PID orch=$ORCH_PID ui=$UI_PID"
echo "  Press Ctrl+C to stop all services"

# ── Trap shutdown ───────────────────────────────────────────
cleanup() {
    echo ""
    echo "Shutting down..."
    kill "$UI_PID" "$ORCH_PID" "$SIDECAR_PID" 2>/dev/null || true
    wait "$UI_PID" "$ORCH_PID" "$SIDECAR_PID" 2>/dev/null || true
    echo "All services stopped."
}
trap cleanup EXIT INT TERM

wait
