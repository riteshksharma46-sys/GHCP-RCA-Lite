"""Splunk REST client with oneshot search support.

Environment variables:
    SPLUNK_HOST  – e.g. https://splunk.example.com:8089
    SPLUNK_TOKEN – Splunk HEC / REST API bearer token
    MOCK_MODE    – set to "true" to read from tests/fixtures/
"""

import json
import os
import re
import time
from pathlib import Path

from agent.config import get_tls_verify


def _sanitize_spl_value(value: str) -> str:
    """Escape characters that could break out of a SPL double-quoted string."""
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _sanitize_spl_identifier(value: str) -> str:
    """Strip characters unsafe for SPL index names and unquoted identifiers."""
    return re.sub(r"[^A-Za-z0-9_\-.]", "", value)

MOCK_MODE = os.environ.get("MOCK_MODE", "false").lower() == "true"
FIXTURES_DIR = Path(__file__).parents[2] / "tests" / "fixtures"

# Accepted earliest/latest formats:
#  - ISO 8601-ish: 2026-05-05T05:00:00 or 2026-05-05
#  - Splunk relative: -1h, -30m, -7d, now, earliest, latest
_VALID_TIME_RE = re.compile(
    r"^("
    r"\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}(:\d{2})?)?Z?"  # ISO 8601
    r"|[-+]?\d+[smhdw]"                                # Splunk relative
    r"|now|earliest|latest"
    r")$"
)


def _validate_time(value: str, name: str) -> None:
    """Raise ValueError if *value* is not a recognised Splunk time token.

    Prevents the HTTP 400 "Invalid earliest_time" bug caused by passing
    free-form text (e.g. a job name) into a time argument.
    """
    if not _VALID_TIME_RE.match(value.strip()):
        raise ValueError(
            f"Invalid {name} '{value}'. "
            "Use ISO 8601 (2026-05-05T05:00:00) or a Splunk relative token "
            "(-1h, -30m, -7d, now, earliest, latest)."
        )


class SplunkClient:
    def __init__(self, host: str, token: str):
        self.host = host.rstrip("/")
        self.token = token

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _post_oneshot(
        self,
        spl: str,
        earliest: str,
        latest: str,
        max_results: int = 100,
    ) -> list[dict]:
        """Execute a oneshot Splunk search and return result rows."""
        import requests

        url = f"{self.host}/services/search/jobs"
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/x-www-form-urlencoded",
        }
        data = {
            "search": f"search {spl}" if not spl.lstrip().startswith("search") else spl,
            "exec_mode": "oneshot",
            "output_mode": "json",
            "earliest_time": earliest,
            "latest_time": latest,
            "count": str(max_results),
        }
        r = requests.post(url, headers=headers, data=data, timeout=60, verify=get_tls_verify())
        if r.status_code == 400:
            raise RuntimeError(f"Splunk 400: {r.text[:500]}")
        r.raise_for_status()
        payload = r.json()
        return payload.get("results", [])

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def health_check(self) -> dict:
        if MOCK_MODE:
            return {"ok": True, "detail": "mock mode", "ms": 0}
        start = time.monotonic()
        try:
            self._post_oneshot("index=_internal | head 1", "-1m", "now", max_results=1)
            ms = int((time.monotonic() - start) * 1000)
            return {"ok": True, "detail": "Splunk reachable", "ms": ms}
        except Exception as exc:
            ms = int((time.monotonic() - start) * 1000)
            return {"ok": False, "detail": str(exc), "ms": ms}

    def search(
        self,
        spl: str,
        earliest: str,
        latest: str,
        index: str = "",
        max_results: int = 100,
    ) -> list[dict]:
        """Run an arbitrary SPL query.

        earliest/latest must be ISO 8601 or a Splunk relative token (-1h, -7d …).
        Raises ValueError for invalid time formats to prevent HTTP 400 errors.
        """
        _validate_time(earliest, "earliest")
        _validate_time(latest, "latest")

        if MOCK_MODE:
            fp = FIXTURES_DIR / "splunk_search_response.json"
            if fp.exists():
                return json.loads(fp.read_text(encoding="utf-8")).get("results", [])
            return []

        query = spl
        if index:
            query = f"index={index} {spl}"
        return self._post_oneshot(query, earliest, latest, max_results)

    def search_job_logs(
        self,
        job_name: str,
        earliest: str,
        latest: str,
    ) -> list[dict]:
        """Convenience: search Control-M job log lines for *job_name*."""
        _validate_time(earliest, "earliest")
        _validate_time(latest, "latest")

        if MOCK_MODE:
            fp = FIXTURES_DIR / "splunk_search_response.json"
            if fp.exists():
                return json.loads(fp.read_text(encoding="utf-8")).get("results", [])
            return []

        safe_name = _sanitize_spl_value(job_name)
        spl = (
            f'COMMAND="*" ARGS="*{safe_name}*" OR _raw="*{safe_name}*" '
            f'| eval job="{safe_name}" | fields _time, host, _raw, source, sourcetype, job'
        )
        return self._post_oneshot(spl, earliest, latest, max_results=200)

    def search_failed_jobs(
        self,
        earliest: str,
        latest: str,
        indexes: list[str] | None = None,
    ) -> list[dict]:
        """List Control-M jobs that ended with a non-zero exit code."""
        _validate_time(earliest, "earliest")
        _validate_time(latest, "latest")

        if MOCK_MODE:
            fp = FIXTURES_DIR / "splunk_failed_jobs.json"
            if fp.exists():
                return json.loads(fp.read_text(encoding="utf-8")).get("results", [])
            return []

        idx_clause = ""
        if indexes:
            idx_clause = " OR ".join(f"index={_sanitize_spl_identifier(i)}" for i in indexes) + " "

        spl = (
            f"{idx_clause}sourcetype=controlm_audit exit_code!=0 exit_code!=* OR exit_code>0 "
            "| stats first(exit_code) AS exit_code, first(host) AS host, last(_time) AS _time "
            "  by job_name"
        )
        return self._post_oneshot(spl, earliest, latest, max_results=500)

    def get_metrics(
        self,
        host: str,
        earliest: str,
        latest: str,
        metric: str,
    ) -> list[dict]:
        """Fetch a specific host metric from the Splunk metrics index."""
        _validate_time(earliest, "earliest")
        _validate_time(latest, "latest")

        if MOCK_MODE:
            return [
                {
                    "host": host,
                    "metric_name": metric,
                    "avg_value": 42.0,
                    "_time": "2026-05-05T05:00:00",
                }
            ]

        safe_host = _sanitize_spl_value(host)
        safe_metric = _sanitize_spl_value(metric)
        spl = (
            f'| mstats avg("{safe_metric}") AS avg_value WHERE host="{safe_host}" '
            f'span=1m BY host'
        )
        return self._post_oneshot(spl, earliest, latest, max_results=1000)
