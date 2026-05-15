"""Jira REST client with Bearer token authentication."""

import json
import os
import time
from pathlib import Path

MOCK_MODE = os.environ.get("MOCK_MODE", "false").lower() == "true"
FIXTURES_DIR = Path(__file__).parents[2] / "tests" / "fixtures"


class JiraClient:
    def __init__(self, base_url: str, pat: str):
        self.base_url = base_url.rstrip("/")
        self.pat = pat

    def _headers(self) -> dict:
        return {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.pat}",
        }

    def _request(self, method: str, path: str, params: dict | None = None) -> dict:
        import requests

        r = requests.request(
            method,
            f"{self.base_url}{path}",
            headers=self._headers(),
            params=params,
            timeout=30,
        )
        if r.status_code == 401:
            raise RuntimeError(
                "Jira returned 401 — token expired or invalid. "
                "Check JIRA_PAT environment variable."
            )
        r.raise_for_status()
        return r.json()

    def health_check(self) -> dict:
        if MOCK_MODE:
            return {"ok": True, "detail": "mock mode", "ms": 0}
        start = time.monotonic()
        try:
            self._request("GET", "/rest/api/2/myself")
            ms = int((time.monotonic() - start) * 1000)
            return {"ok": True, "detail": "token OK", "ms": ms}
        except Exception as e:
            ms = int((time.monotonic() - start) * 1000)
            return {"ok": False, "detail": str(e), "ms": ms}

    def search_issues(self, jql: str, limit: int = 20) -> list[dict]:
        if MOCK_MODE:
            fp = FIXTURES_DIR / "jira_issue_PROJ-123.json"
            if fp.exists():
                issue = json.loads(fp.read_text(encoding="utf-8"))
                return [issue]
            return []

        data = self._request(
            "GET",
            "/rest/api/2/search",
            {
                "jql": jql,
                "maxResults": limit,
                "fields": "summary,status,assignee,created,updated,description,priority,issuetype",
            },
        )
        return data.get("issues", [])

    def get_issue(self, key: str) -> dict:
        if MOCK_MODE:
            fp = FIXTURES_DIR / f"jira_issue_{key}.json"
            if fp.exists():
                return json.loads(fp.read_text(encoding="utf-8"))
            # Fall back to the generic fixture
            fp_generic = FIXTURES_DIR / "jira_issue_PROJ-123.json"
            if fp_generic.exists():
                return json.loads(fp_generic.read_text(encoding="utf-8"))
            return {"ok": False, "detail": f"No fixture for {key}"}

        return self._request("GET", f"/rest/api/2/issue/{key}")
