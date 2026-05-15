#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$PROJECT_DIR"

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

PIDFILE="$PROJECT_DIR/.rca-pids"

# ── Read ports from config ─────────────────────────────────
SIDECAR_PORT=$(python -c "import yaml; c=yaml.safe_load(open('config.yaml')); print(c.get('orchestrator',{}).get('validator_port',3101))" 2>/dev/null || echo 3101)
ORCH_PORT=$(python -c "import yaml; c=yaml.safe_load(open('config.yaml')); print(c.get('orchestrator',{}).get('port',3100))" 2>/dev/null || echo 3100)
UI_PORT=$(python -c "import yaml; c=yaml.safe_load(open('config.yaml')); print(c.get('ui',{}).get('port',8501))" 2>/dev/null || echo 8501)

# ── Subcommands ────────────────────────────────────────────
usage() {
    echo "Usage: ./start.sh [start|stop|status|restart]"
    echo "  start   — launch all services in the background (default)"
    echo "  stop    — stop all services"
    echo "  status  — check which services are running"
    echo "  restart — stop then start"
}

do_status() {
    echo "GHCP-RCA-Lite service status:"
    _any_running=0

    if [ -f "$PIDFILE" ]; then
        while IFS='=' read -r name pid; do
            if kill -0 "$pid" 2>/dev/null; then
                echo -e "  ${GREEN}✓${NC} $name (PID $pid)"
                _any_running=1
            else
                echo -e "  ${RED}✗${NC} $name (PID $pid — not running)"
            fi
        done < "$PIDFILE"
    fi

    # Also check ports directly
    for label_port in "sidecar:${SIDECAR_PORT}" "orchestrator:${ORCH_PORT}" "streamlit:${UI_PORT}"; do
        label="${label_port%%:*}"
        port="${label_port##*:}"
        if curl -sf "http://127.0.0.1:${port}/health" >/dev/null 2>&1; then
            echo -e "  ${GREEN}●${NC} $label responding on :${port}"
            _any_running=1
        fi
    done

    if [ "$_any_running" -eq 0 ]; then
        echo "  No services running."
    fi
}

do_stop() {
    echo "Stopping GHCP-RCA-Lite services..."
    if [ -f "$PIDFILE" ]; then
        while IFS='=' read -r name pid; do
            if kill -0 "$pid" 2>/dev/null; then
                kill "$pid" 2>/dev/null || true
                echo -e "  ${YELLOW}⏹${NC} Stopped $name (PID $pid)"
            fi
        done < "$PIDFILE"
        rm -f "$PIDFILE"
    else
        echo "  No PID file found. Checking ports..."
        for port in "$SIDECAR_PORT" "$ORCH_PORT" "$UI_PORT"; do
            pid=$(lsof -ti :"$port" 2>/dev/null || true)
            if [ -n "$pid" ]; then
                kill "$pid" 2>/dev/null || true
                echo -e "  ${YELLOW}⏹${NC} Killed process on :${port} (PID $pid)"
            fi
        done
    fi
    echo "Done."
}

do_start() {
    echo "=========================================="
    echo "  GHCP-RCA-Lite — Startup"
    echo "=========================================="

    # ── Check dependencies ──────────────────────────────────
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

    if [ ! -f "config.yaml" ]; then
        echo -e "\n${RED}config.yaml not found. Run the Onboarding Wizard first.${NC}"
        exit 1
    fi
    echo -e "  ${GREEN}✓${NC} config.yaml found"

    if [ -f ".env" ]; then
        echo -e "  ${GREEN}✓${NC} .env file found"
    else
        echo -e "  ${YELLOW}!${NC} No .env file — using keyring/defaults for secrets"
    fi

    # ── Stop any existing services ──────────────────────────
    if [ -f "$PIDFILE" ]; then
        do_stop
    fi

    # ── Start Python sidecar ────────────────────────────────
    echo ""
    echo "Starting Python sidecar..."
    python scripts/python_sidecar.py > /dev/null 2>&1 &
    SIDECAR_PID=$!

    for i in $(seq 1 10); do
        if curl -sf "http://127.0.0.1:${SIDECAR_PORT}/health" >/dev/null 2>&1; then
            echo -e "  ${GREEN}✓${NC} Sidecar healthy on :${SIDECAR_PORT} (PID $SIDECAR_PID)"
            break
        fi
        if [ "$i" -eq 10 ]; then
            echo -e "  ${RED}✗${NC} Sidecar failed to start"
            kill "$SIDECAR_PID" 2>/dev/null || true
            exit 1
        fi
        sleep 1
    done

    # ── Start Node orchestrator ─────────────────────────────
    echo ""
    echo "Starting Node orchestrator..."
    node scripts/copilot_orchestrator.mjs > /dev/null 2>&1 &
    ORCH_PID=$!

    for i in $(seq 1 10); do
        if curl -sf "http://127.0.0.1:${ORCH_PORT}/health" >/dev/null 2>&1; then
            echo -e "  ${GREEN}✓${NC} Orchestrator healthy on :${ORCH_PORT} (PID $ORCH_PID)"
            break
        fi
        if [ "$i" -eq 10 ]; then
            echo -e "  ${RED}✗${NC} Orchestrator failed to start"
            kill "$SIDECAR_PID" "$ORCH_PID" 2>/dev/null || true
            exit 1
        fi
        sleep 1
    done

    # ── Start Streamlit ─────────────────────────────────────
    echo ""
    echo "Starting Streamlit UI..."
    streamlit run app.py --server.port "$UI_PORT" --server.headless true > /dev/null 2>&1 &
    UI_PID=$!

    sleep 3
    if kill -0 "$UI_PID" 2>/dev/null; then
        echo -e "  ${GREEN}✓${NC} Streamlit running on http://127.0.0.1:${UI_PORT} (PID $UI_PID)"
    else
        echo -e "  ${RED}✗${NC} Streamlit failed to start"
        kill "$SIDECAR_PID" "$ORCH_PID" 2>/dev/null || true
        exit 1
    fi

    # ── Save PIDs ───────────────────────────────────────────
    cat > "$PIDFILE" <<PIDS
sidecar=$SIDECAR_PID
orchestrator=$ORCH_PID
streamlit=$UI_PID
PIDS

    # ── Summary ─────────────────────────────────────────────
    echo ""
    echo "=========================================="
    echo -e "  ${GREEN}All services running${NC}"
    echo "=========================================="
    echo "  Sidecar:       http://127.0.0.1:${SIDECAR_PORT}"
    echo "  Orchestrator:  http://127.0.0.1:${ORCH_PORT}"
    echo "  Streamlit UI:  http://127.0.0.1:${UI_PORT}"
    echo ""
    echo "  ./start.sh status  — check services"
    echo "  ./start.sh stop    — stop all services"
}

# ── Main dispatch ──────────────────────────────────────────
case "${1:-start}" in
    start)   do_start ;;
    stop)    do_stop ;;
    status)  do_status ;;
    restart) do_stop; do_start ;;
    -h|--help|help) usage ;;
    *)
        echo -e "${RED}Unknown command: $1${NC}"
        usage
        exit 1
        ;;
esac
