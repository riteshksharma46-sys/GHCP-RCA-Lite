"""Confluence REST client with Bearer token authentication."""

import json
import os
import time
from pathlib import Path

MOCK_MODE = os.environ.get("MOCK_MODE", "false").lower() == "true"
FIXTURES_DIR = Path(__file__).parents[2] / "tests" / "fixtures"


class ConfluenceClient:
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
                "Confluence returned 401 — token expired or invalid. "
                "Check CONFLUENCE_PAT environment variable."
            )
        r.raise_for_status()
        return r.json()

    def health_check(self) -> dict:
        if MOCK_MODE:
            return {"ok": True, "detail": "mock mode", "ms": 0}
        start = time.monotonic()
        try:
            self._request("GET", "/rest/api/space", {"limit": "1"})
            ms = int((time.monotonic() - start) * 1000)
            return {"ok": True, "detail": "token OK", "ms": ms}
        except Exception as e:
            ms = int((time.monotonic() - start) * 1000)
            return {"ok": False, "detail": str(e), "ms": ms}

    def search(self, text: str, space: str = "", limit: int = 10) -> list[dict]:
        if MOCK_MODE:
            fp = FIXTURES_DIR / "confluence_search.json"
            if fp.exists():
                return json.loads(fp.read_text(encoding="utf-8")).get("results", [])
            return []

        cql = f'type=page AND text~"{text}"'
        if space:
            cql += f' AND space="{space}"'

        data = self._request(
            "GET",
            "/rest/api/content/search",
            {"cql": cql, "limit": limit, "expand": "space,excerpt"},
        )
        return data.get("results", [])

    def get_page(self, page_id: str) -> dict:
        if MOCK_MODE:
            # Return the first result from the search fixture as a stand-in page
            fp = FIXTURES_DIR / "confluence_search.json"
            if fp.exists():
                results = json.loads(fp.read_text(encoding="utf-8")).get("results", [])
                for r in results:
                    if r.get("id") == page_id:
                        return r
                if results:
                    page = dict(results[0])
                    page["id"] = page_id
                    return page
            return {"ok": False, "detail": f"No fixture for page {page_id}"}

        return self._request(
            "GET",
            f"/rest/api/content/{page_id}",
            {"expand": "body.storage,space,version"},
        )
