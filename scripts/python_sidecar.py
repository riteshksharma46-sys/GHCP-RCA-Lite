"""Python HTTP sidecar for the Node orchestrator.

Replaces execSync shell calls with a safe HTTP API.
Runs on the validator_port (default 3101).

Endpoints:
    POST /preflight      — run preflight checks
    POST /feedback       — capture user feedback
    POST /post-rca       — post RCA to ServiceNow
    POST /validate-rca   — validate RCA payload
    GET  /health         — sidecar health

Usage:
    python scripts/python_sidecar.py
"""

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from http.server import HTTPServer, BaseHTTPRequestHandler

from agent.config import get_default_universe, get_ui_port, load_config

CONFIG = load_config()
PORT = CONFIG.get("orchestrator", {}).get("validator_port", 3101)
_UI_PORT = get_ui_port()
_CORS_ORIGIN = f"http://127.0.0.1:{_UI_PORT}"


class SidecarHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        import json as _json
        log_entry = {
            "service": "python_sidecar",
            "method": self.command if hasattr(self, "command") else "",
            "path": self.path if hasattr(self, "path") else "",
            "message": args[0] if args else "",
        }
        print(_json.dumps(log_entry))

    MAX_BODY_BYTES = 1_048_576  # 1 MB

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", 0))
        if length > self.MAX_BODY_BYTES:
            self._respond(413, {"error": "Request body too large"})
            return {}
        body = self.rfile.read(length)
        return json.loads(body) if body else {}

    def _respond(self, status: int, data: dict):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", _CORS_ORIGIN)
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", _CORS_ORIGIN)
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        if self.path == "/health":
            self._respond(200, {"ok": True, "service": "python_sidecar"})
        else:
            self._respond(404, {"error": "Not found"})

    def do_POST(self):
        try:
            body = self._read_json()

            if self.path == "/preflight":
                self._handle_preflight()
            elif self.path == "/feedback":
                self._handle_feedback(body)
            elif self.path == "/post-rca":
                self._handle_post_rca(body)
            elif self.path == "/validate-rca":
                self._handle_validate_rca(body)
            else:
                self._respond(404, {"error": "Not found"})
        except Exception as e:
            self._respond(500, {"ok": False, "error": str(e)})

    def _handle_preflight(self):
        from agent.preflight import run_preflight
        result = run_preflight()
        self._respond(200, result.model_dump())

    def _handle_feedback(self, body: dict):
        from agent.feedback import capture_feedback

        trace_id = body.get("trace_id", "")
        verdict = body.get("verdict", "")
        note = body.get("note")
        universe = body.get("universe") or get_default_universe()
        rca_payload = body.get("rca_payload")

        result = capture_feedback(trace_id, verdict, note, rca_payload, universe)
        self._respond(200, result)

    def _handle_post_rca(self, body: dict):
        from mcp_servers._clients.snow_client import SnowClient

        incident_id = body.get("incident_id", "")
        disclosure = body.get("disclosure", "")
        post_as = body.get("post_as", "work_notes")

        snow_url = os.environ.get("SERVICENOW_BASE_URL", "")
        cookies_path = os.environ.get(
            "SERVICENOW_COOKIES_PATH", "./data/cookies/servicenow.json"
        )

        client = SnowClient(base_url=snow_url, cookies_path=cookies_path)
        result = client.post_work_note(incident_id, disclosure, post_as)
        self._respond(200, result)

    def _handle_validate_rca(self, body: dict):
        from agent.schemas import RCAOutput

        rca = body.get("rca", {})
        try:
            RCAOutput(**rca)
            self._respond(200, {"ok": True})
        except Exception as e:
            issues = str(e).split("\n")
            self._respond(200, {"ok": False, "issues": issues})


def main():
    server = HTTPServer(("127.0.0.1", PORT), SidecarHandler)
    print(f"[sidecar] Python sidecar listening on http://127.0.0.1:{PORT}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("[sidecar] Shutting down")
        server.shutdown()


if __name__ == "__main__":
    main()
