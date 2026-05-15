"""Pre-flight connection health checks.

Runs before any RCA analysis to verify all required integrations are reachable
and authenticated. If any are stale, surfaces a clear actionable error.

HARD RULE: This module NEVER attempts to refresh credentials. If credentials
are stale, it reports "Run `rca-sso` in PowerShell" and blocks the analysis.
"""

import json
import time
from pathlib import Path
from typing import Literal

import requests
from pydantic import BaseModel

from agent.config import env, load_config


class IntegrationStatus(BaseModel):
    status: Literal["ok", "expired", "unreachable", "not_configured"]
    detail: str
    ms: int
    hint: str | None = None


class PreflightResult(BaseModel):
    overall: Literal["ok", "degraded", "blocked"]
    integrations: dict[str, IntegrationStatus]


def _tls_verify() -> bool:
    cfg = load_config()
    return cfg.get("tls_verify", True)


def _probe_http(url: str, timeout: float = 5.0) -> tuple[bool, int]:
    """Probe an HTTP endpoint. Returns (reachable, latency_ms)."""
    start = time.monotonic()
    try:
        r = requests.get(url, timeout=timeout, verify=_tls_verify())
        ms = int((time.monotonic() - start) * 1000)
        return r.status_code < 500, ms
    except Exception:
        ms = int((time.monotonic() - start) * 1000)
        return False, ms


def check_snow(config: dict) -> IntegrationStatus:
    cookies_path = Path(
        config.get("mcp_servers", {})
        .get("snow", {})
        .get("env", {})
        .get("SERVICENOW_COOKIES_PATH", "./data/cookies/servicenow.json")
    )
    base_url = env("SERVICENOW_BASE_URL", default="")

    if not base_url:
        return IntegrationStatus(
            status="not_configured", detail="SERVICENOW_BASE_URL not set", ms=0,
            hint="Set SERVICENOW_BASE_URL in .env",
        )

    if not cookies_path.exists():
        return IntegrationStatus(
            status="expired", detail="Cookie file not found", ms=0,
            hint="Run `rca-sso` in PowerShell to refresh ServiceNow cookies.",
        )

    try:
        cookie_data = json.loads(cookies_path.read_text(encoding="utf-8"))
        mtime = cookies_path.stat().st_mtime
        age_sec = time.time() - mtime
        ttl = int(
            config.get("mcp_servers", {}).get("snow", {}).get("cookie_ttl_sec", 1800)
        )
        if age_sec > ttl:
            return IntegrationStatus(
                status="expired",
                detail=f"Cookie file is {int(age_sec / 60)}m old (TTL: {ttl // 60}m)",
                ms=0,
                hint="Run `rca-sso` in PowerShell to refresh ServiceNow cookies.",
            )
    except (json.JSONDecodeError, OSError) as e:
        return IntegrationStatus(
            status="expired", detail=f"Cookie file unreadable: {e}", ms=0,
            hint="Run `rca-sso` in PowerShell to refresh ServiceNow cookies.",
        )

    reachable, ms = _probe_http(f"{base_url}/api/now/table/incident?sysparm_limit=1")
    if not reachable:
        return IntegrationStatus(
            status="unreachable", detail="SNOW API not reachable", ms=ms,
            hint="Check network/VPN connection to ServiceNow.",
        )

    return IntegrationStatus(status="ok", detail="cookies OK", ms=ms)


def check_splunk(config: dict) -> IntegrationStatus:
    host = env("SPLUNK_HOST", default="")
    token = env("SPLUNK_TOKEN", default="")

    if not host:
        return IntegrationStatus(
            status="not_configured", detail="SPLUNK_HOST not set", ms=0,
            hint="Set SPLUNK_HOST in .env",
        )
    if not token:
        return IntegrationStatus(
            status="expired", detail="SPLUNK_TOKEN not set or empty", ms=0,
            hint="Run `rca-sso` in PowerShell to refresh Splunk session.",
        )

    start = time.monotonic()
    try:
        r = requests.get(
            f"{host}/services/server/info",
            headers={"Authorization": f"Bearer {token}"},
            timeout=5,
            verify=_tls_verify(),
        )
        ms = int((time.monotonic() - start) * 1000)
        if r.status_code == 401:
            return IntegrationStatus(
                status="expired", detail="Token rejected (401)", ms=ms,
                hint="Run `rca-sso` in PowerShell to refresh Splunk session.",
            )
        if r.status_code >= 400:
            return IntegrationStatus(
                status="unreachable", detail=f"HTTP {r.status_code}", ms=ms,
                hint="Check Splunk host URL and network.",
            )
        return IntegrationStatus(status="ok", detail=f"Splunk OK", ms=ms)
    except Exception:
        ms = int((time.monotonic() - start) * 1000)
        return IntegrationStatus(
            status="unreachable", detail="Connection failed", ms=ms,
            hint="Check network/VPN connection to Splunk.",
        )


def check_pat_backend(
    name: str, base_url_key: str, pat_key: str, probe_path: str
) -> IntegrationStatus:
    base_url = env(base_url_key, default="")
    pat = env(pat_key, default="")

    if not base_url:
        return IntegrationStatus(
            status="not_configured", detail=f"{base_url_key} not set", ms=0,
            hint=f"Set {base_url_key} in .env",
        )
    if not pat:
        return IntegrationStatus(
            status="expired", detail=f"{pat_key} not set", ms=0,
            hint=f"Run: python manage_secrets.py set {pat_key}",
        )

    start = time.monotonic()
    try:
        r = requests.get(
            f"{base_url}{probe_path}",
            headers={"Authorization": f"Bearer {pat}"},
            timeout=5,
            verify=_tls_verify(),
        )
        ms = int((time.monotonic() - start) * 1000)
        if r.status_code == 401:
            return IntegrationStatus(
                status="expired", detail="PAT rejected (401)", ms=ms,
                hint=f"Verify {pat_key} in keyring: python manage_secrets.py set {pat_key}",
            )
        return IntegrationStatus(status="ok", detail="OK", ms=ms)
    except Exception:
        ms = int((time.monotonic() - start) * 1000)
        return IntegrationStatus(
            status="unreachable", detail="Connection failed", ms=ms,
            hint=f"Check network/VPN for {name}.",
        )


def check_local_service(name: str, port: int, path: str) -> IntegrationStatus:
    reachable, ms = _probe_http(f"http://127.0.0.1:{port}{path}", timeout=3.0)
    if not reachable:
        return IntegrationStatus(
            status="unreachable", detail=f"Port {port} not responding", ms=ms,
            hint=f"Start {name} via rca-start.",
        )
    return IntegrationStatus(status="ok", detail="OK", ms=ms)


def run_preflight(config: dict | None = None) -> PreflightResult:
    """Run all pre-flight checks and return aggregated result."""
    cfg = config or load_config()
    results: dict[str, IntegrationStatus] = {}
    blocking = []
    degraded = []

    results["snow"] = check_snow(cfg)
    if results["snow"].status in ("expired", "unreachable"):
        blocking.append("snow")

    results["splunk"] = check_splunk(cfg)
    if results["splunk"].status in ("expired", "unreachable"):
        blocking.append("splunk")

    results["bitbucket"] = check_pat_backend(
        "Bitbucket", "BITBUCKET_BASE_URL", "BITBUCKET_TOKEN",
        "/rest/api/1.0/projects?limit=1",
    )
    mcp_cfg = cfg.get("mcp_servers", {})
    if results["bitbucket"].status != "ok":
        if mcp_cfg.get("bitbucket", {}).get("required", False):
            blocking.append("bitbucket")
        else:
            degraded.append("bitbucket")

    results["jira"] = check_pat_backend(
        "Jira", "JIRA_BASE_URL", "JIRA_PAT", "/rest/api/2/myself",
    )
    if results["jira"].status != "ok":
        if mcp_cfg.get("jira", {}).get("required", False):
            blocking.append("jira")
        else:
            degraded.append("jira")

    results["confluence"] = check_pat_backend(
        "Confluence", "CONFLUENCE_BASE_URL", "CONFLUENCE_PAT",
        "/rest/api/content?limit=1",
    )
    if results["confluence"].status != "ok":
        if mcp_cfg.get("confluence", {}).get("required", False):
            blocking.append("confluence")
        else:
            degraded.append("confluence")

    from urllib.parse import urlparse as _urlparse

    _vs_endpoint = cfg.get("vector_store", {}).get("endpoint", "http://127.0.0.1:8000")
    _vs_port = _urlparse(_vs_endpoint).port or 8000
    results["chroma"] = check_local_service("ChromaDB", _vs_port, "/api/v2/heartbeat")
    if results["chroma"].status != "ok":
        blocking.append("chroma")

    _emb_endpoint = cfg.get("embedder", {}).get("endpoint", "http://127.0.0.1:8081")
    _emb_port = _urlparse(_emb_endpoint).port or 8081
    results["embedder"] = check_local_service("Embedder", _emb_port, "/health")
    if results["embedder"].status != "ok":
        blocking.append("embedder")

    overall: Literal["ok", "degraded", "blocked"] = (
        "blocked" if blocking else ("degraded" if degraded else "ok")
    )
    return PreflightResult(overall=overall, integrations=results)
