"""ServiceNow REST client with cookie authentication."""

import json
import os
import time
from pathlib import Path

from agent.config import get_tls_verify

MOCK_MODE = os.environ.get("MOCK_MODE", "false").lower() == "true"
FIXTURES_DIR = Path(__file__).parents[2] / "tests" / "fixtures"


class SnowClient:
    def __init__(self, base_url: str, cookies_path: str):
        self.base_url = base_url.rstrip("/")
        self.cookies_path = Path(cookies_path)
        self._cookies: dict | None = None

    def _load_cookies(self) -> dict:
        if self._cookies is not None:
            return self._cookies
        if not self.cookies_path.exists():
            raise RuntimeError(
                f"Cookie file not found: {self.cookies_path}. "
                "Run `rca-sso` in PowerShell to refresh ServiceNow cookies."
            )
        self._cookies = json.loads(self.cookies_path.read_text(encoding="utf-8"))
        return self._cookies

    def _request(self, method: str, path: str, params: dict | None = None) -> dict:
        import requests

        cookies = self._load_cookies()
        cookie_header = "; ".join(f"{k}={v}" for k, v in cookies.items())

        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Cookie": cookie_header,
        }
        if "g_ck" in cookies:
            headers["X-UserToken"] = cookies["g_ck"]

        r = requests.get(
            f"{self.base_url}{path}",
            headers=headers,
            params=params,
            timeout=30,
            verify=get_tls_verify(),
        )
        if r.status_code == 401:
            raise RuntimeError(
                "ServiceNow returned 401 — cookies expired. "
                "Run `rca-sso` in PowerShell to refresh."
            )
        r.raise_for_status()
        return r.json()

    def health_check(self) -> dict:
        if MOCK_MODE:
            return {"ok": True, "detail": "mock mode", "ms": 0}
        start = time.monotonic()
        try:
            self._request("GET", "/api/now/table/incident", {"sysparm_limit": "1"})
            ms = int((time.monotonic() - start) * 1000)
            return {"ok": True, "detail": "cookies OK", "ms": ms}
        except Exception as e:
            ms = int((time.monotonic() - start) * 1000)
            return {"ok": False, "detail": str(e), "ms": ms}

    def get_incident(self, incident_id: str) -> dict:
        if MOCK_MODE:
            fp = FIXTURES_DIR / f"snow_incident_{incident_id}.json"
            if fp.exists():
                data = json.loads(fp.read_text(encoding="utf-8"))
                return data.get("result", data)
            return {"ok": False, "detail": f"No fixture for {incident_id}"}

        data = self._request(
            "GET",
            "/api/now/table/incident",
            {
                "sysparm_query": f"number={incident_id}",
                "sysparm_display_value": "true",
                "sysparm_limit": "1",
            },
        )
        results = data.get("result", [])
        if not results:
            return {"ok": False, "detail": f"Incident {incident_id} not found"}
        return results[0]

    def search_kb(self, text: str, limit: int = 10) -> list[dict]:
        if MOCK_MODE:
            fp = FIXTURES_DIR / "snow_kb_search.json"
            if fp.exists():
                return json.loads(fp.read_text(encoding="utf-8")).get("result", [])
            return []

        data = self._request(
            "GET",
            "/api/now/table/kb_knowledge",
            {
                "sysparm_query": f"textLIKE{text}",
                "sysparm_fields": "number,short_description,text,sys_id",
                "sysparm_limit": str(limit),
            },
        )
        return data.get("result", [])

    def search_problems(self, text: str, limit: int = 10) -> list[dict]:
        if MOCK_MODE:
            return [{"number": "PRB0000001", "short_description": "_STUB_ problem", "state": "Open"}]

        data = self._request(
            "GET",
            "/api/now/table/problem",
            {
                "sysparm_query": f"short_descriptionLIKE{text}",
                "sysparm_display_value": "true",
                "sysparm_fields": "number,short_description,state,u_related_changes",
                "sysparm_limit": str(limit),
            },
        )
        return data.get("result", [])

    def search_past_incidents(
        self, text: str, since_days: int = 90, limit: int = 10
    ) -> list[dict]:
        if MOCK_MODE:
            fp = FIXTURES_DIR / "snow_past_incidents.json"
            if fp.exists():
                return json.loads(fp.read_text(encoding="utf-8")).get("result", [])
            return []

        from datetime import datetime, timedelta

        cutoff = (datetime.utcnow() - timedelta(days=since_days)).strftime("%Y-%m-%d")
        data = self._request(
            "GET",
            "/api/now/table/incident",
            {
                "sysparm_query": (
                    f"short_descriptionLIKE{text}"
                    f"^state=6^closed_at>={cutoff}"
                ),
                "sysparm_display_value": "true",
                "sysparm_fields": "number,short_description,close_notes,closed_at,close_code",
                "sysparm_limit": str(limit),
            },
        )
        return data.get("result", [])

    def search_changes(
        self, query: str, window_days: int = 7, limit: int = 10
    ) -> list[dict]:
        if MOCK_MODE:
            return [
                {
                    "number": "CHG0001234",
                    "short_description": "_STUB_ scheduled deployment",
                    "type": "Normal",
                    "state": "Closed",
                    "start_date": "2024-01-15 14:00:00",
                    "end_date": "2024-01-15 15:00:00",
                    "cmdb_ci": "app-server-01",
                }
            ]

        from datetime import datetime, timedelta

        cutoff = (datetime.utcnow() - timedelta(days=window_days)).strftime(
            "%Y-%m-%d"
        )
        data = self._request(
            "GET",
            "/api/now/table/change_request",
            {
                "sysparm_query": (
                    f"short_descriptionLIKE{query}"
                    f"^start_date>={cutoff}"
                    f"^ORDERBYDESCstart_date"
                ),
                "sysparm_display_value": "true",
                "sysparm_fields": (
                    "number,short_description,type,state,"
                    "start_date,end_date,cmdb_ci,assignment_group,"
                    "description,close_notes"
                ),
                "sysparm_limit": str(limit),
            },
        )
        return data.get("result", [])

    def get_problem(self, prb_id: str) -> dict:
        if MOCK_MODE:
            return {"number": prb_id, "short_description": "_STUB_ problem detail", "state": "Open"}

        data = self._request(
            "GET",
            "/api/now/table/problem",
            {
                "sysparm_query": f"number={prb_id}",
                "sysparm_display_value": "true",
                "sysparm_limit": "1",
            },
        )
        results = data.get("result", [])
        if not results:
            return {"ok": False, "detail": f"Problem {prb_id} not found"}
        return results[0]

    def post_work_note(
        self, incident_id: str, note_text: str, field: str = "work_notes"
    ) -> dict:
        """Post a work note or comment to a ServiceNow incident."""
        if MOCK_MODE:
            return {"ok": True, "record_id": "MOCK_RECORD_ID", "url": f"{self.base_url}/nav_to.do?uri=incident.do?sysparm_query=number={incident_id}"}

        import requests

        cookies = self._load_cookies()
        cookie_header = "; ".join(f"{k}={v}" for k, v in cookies.items())
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Cookie": cookie_header,
        }
        if "g_ck" in cookies:
            headers["X-UserToken"] = cookies["g_ck"]

        data = self._request(
            "GET",
            "/api/now/table/incident",
            {"sysparm_query": f"number={incident_id}", "sysparm_fields": "sys_id", "sysparm_limit": "1"},
        )
        results = data.get("result", [])
        if not results:
            return {"ok": False, "detail": f"Incident {incident_id} not found"}

        sys_id = results[0]["sys_id"]
        r = requests.patch(
            f"{self.base_url}/api/now/table/incident/{sys_id}",
            headers=headers,
            json={field: note_text},
            timeout=30,
            verify=get_tls_verify(),
        )
        r.raise_for_status()

        return {
            "ok": True,
            "record_id": sys_id,
            "url": f"{self.base_url}/nav_to.do?uri=incident.do?sys_id={sys_id}",
        }
