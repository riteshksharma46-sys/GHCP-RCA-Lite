"""Bitbucket Server REST client + local repo operations.

Environment variables:
    BITBUCKET_BASE_URL  – e.g. https://bitbucket.example.com
    BITBUCKET_USERNAME  – service-account username
    BITBUCKET_TOKEN     – HTTP access token (Basic auth password)
    LOCAL_REPOS_ROOT    – filesystem path containing cloned repos
    MOCK_MODE           – set to "true" to read from tests/fixtures/
"""

import json
import os
import time
from pathlib import Path

from agent.config import get_tls_verify

MOCK_MODE = os.environ.get("MOCK_MODE", "false").lower() == "true"
FIXTURES_DIR = Path(__file__).parents[2] / "tests" / "fixtures"


class BitbucketClient:
    def __init__(
        self,
        base_url: str,
        username: str,
        token: str,
        local_repos_root: str = "",
    ):
        self.base_url = base_url.rstrip("/")
        self.username = username
        self.token = token
        self.local_repos_root = local_repos_root or os.environ.get("LOCAL_REPOS_ROOT", "")
        self._session = None

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _session_get(self):
        if self._session is None:
            import requests
            from requests.auth import HTTPBasicAuth

            s = requests.Session()
            s.auth = HTTPBasicAuth(self.username, self.token)
            s.headers.update({"Accept": "application/json"})
            s.verify = get_tls_verify()
            self._session = s
        return self._session

    def _get(self, path: str, params: dict | None = None) -> dict:
        r = self._session_get().get(
            f"{self.base_url}{path}", params=params, timeout=30
        )
        if r.status_code == 401:
            raise RuntimeError("Bitbucket 401 — check BITBUCKET_TOKEN.")
        r.raise_for_status()
        return r.json()

    def _get_raw(self, path: str, params: dict | None = None) -> str:
        r = self._session_get().get(
            f"{self.base_url}{path}", params=params, timeout=30
        )
        r.raise_for_status()
        return r.text

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def health_check(self) -> dict:
        if MOCK_MODE:
            return {"ok": True, "detail": "mock mode", "ms": 0}
        start = time.monotonic()
        try:
            self._get("/rest/api/1.0/application-properties")
            ms = int((time.monotonic() - start) * 1000)
            return {"ok": True, "detail": "Bitbucket reachable", "ms": ms}
        except Exception as exc:
            ms = int((time.monotonic() - start) * 1000)
            return {"ok": False, "detail": str(exc), "ms": ms}

    def list_jobs_in_app(self, app: str, universe: str = "new") -> list[str]:
        """Return job names belonging to *app* in *universe* by searching XML plans."""
        if MOCK_MODE:
            return ["S1PN_RTCE_MERGE_MAG_CATALOGUE", "S1PN_RTCE_VALIDATE_MAG"]

        from mcp_servers._clients.code_search import grep_repos

        if not self.local_repos_root:
            return []

        hits = grep_repos(
            pattern=f'APPLICATION="{app}"',
            repos_root=self.local_repos_root,
            file_extensions=["xml"],
        )
        # Extract JOBNAME from matching files using a second grep
        job_names: list[str] = []
        seen: set[str] = set()
        import re

        jobname_re = re.compile(r'JOBNAME="([^"]+)"')
        app_re = re.compile(rf'APPLICATION="{re.escape(app)}"')

        from mcp_servers._clients.code_search import read_file

        files_checked: set[str] = set()
        for hit in hits:
            key = (hit["repo"], hit["file_path"])
            if key in files_checked:
                continue
            files_checked.add(key)
            content = read_file(self.local_repos_root, hit["repo"], hit["file_path"])
            for m in jobname_re.finditer(content):
                jn = m.group(1)
                if jn not in seen:
                    seen.add(jn)
                    job_names.append(jn)
        return job_names

    def get_xml_plan(self, job_name: str) -> dict:
        """Fetch and parse a Control-M XML plan for *job_name*.

        Returns a dict with keys: job_name, command, host, incond, outcond,
        application, sub_application, raw_xml.
        """
        if MOCK_MODE:
            fp = FIXTURES_DIR / f"bitbucket_xml_plan_{job_name}.xml"
            if fp.exists():
                xml_text = fp.read_text(encoding="utf-8")
            else:
                # Fall back to the sample fixture
                fp = FIXTURES_DIR / "bitbucket_xml_plan_SAMPLE_JOB.xml"
                if fp.exists():
                    xml_text = fp.read_text(encoding="utf-8")
                else:
                    return {"ok": False, "detail": f"No XML fixture for {job_name}"}
            return self._parse_xml_plan(xml_text, job_name)

        # Real path: search local repos for the XML file containing this job
        if self.local_repos_root:
            from mcp_servers._clients.code_search import grep_repos, read_file

            hits = grep_repos(
                pattern=f'JOBNAME="{job_name}"',
                repos_root=self.local_repos_root,
                file_extensions=["xml"],
            )
            for hit in hits:
                content = read_file(
                    self.local_repos_root, hit["repo"], hit["file_path"]
                )
                if not content.startswith("ERROR:"):
                    parsed = self._parse_xml_plan(content, job_name)
                    parsed["source_repo"] = hit["repo"]
                    parsed["source_file"] = hit["file_path"]
                    return parsed

        return {"ok": False, "detail": f"XML plan for {job_name} not found"}

    def _parse_xml_plan(self, xml_text: str, job_name: str) -> dict:
        from mcp_servers._clients.controlm_deps import parse_deftable

        try:
            jobs = parse_deftable(xml_text)
        except ValueError as exc:
            return {"ok": False, "detail": str(exc)}

        # Find the specific job (or return first if only one)
        match = next(
            (j for j in jobs if j["job_name"] == job_name),
            jobs[0] if jobs else None,
        )
        if match is None:
            return {"ok": False, "detail": f"{job_name} not found in XML"}

        return {
            "job_name": match["job_name"],
            "command": match["command"],
            "host": match["host"],
            "application": match["application"],
            "sub_application": match["sub_application"],
            "incond": match["incond"],
            "outcond": match["outcond"],
            "raw_xml": xml_text,
        }

    def search_xml_plans(self, query: str, universe: str = "new") -> list[dict]:
        """Search across all XML plan files for *query*."""
        if MOCK_MODE:
            return [
                {
                    "repo": "rtce-controlm",
                    "file_path": "plans/S1PN_RTCE_03_SIMULATION.xml",
                    "line_number": 3,
                    "match_line": f'  <JOB JOBNAME="S1PN_RTCE_MERGE_MAG_CATALOGUE" ... > <!-- {query} -->',
                }
            ]

        if not self.local_repos_root:
            return []

        from mcp_servers._clients.code_search import grep_repos

        return grep_repos(
            pattern=query,
            repos_root=self.local_repos_root,
            file_extensions=["xml"],
        )

    def get_file(self, repo: str, path: str, branch: str = "master") -> dict:
        """Fetch a file from Bitbucket Server REST API or local clone."""
        if MOCK_MODE:
            fp = FIXTURES_DIR / "bitbucket_file_sample.json"
            if fp.exists():
                return json.loads(fp.read_text(encoding="utf-8"))
            return {"ok": False, "detail": "No file fixture"}

        # Try local clone first (faster)
        if self.local_repos_root:
            from mcp_servers._clients.code_search import read_file

            content = read_file(self.local_repos_root, repo, path)
            if not content.startswith("ERROR:"):
                return {
                    "content": content,
                    "size": len(content),
                    "last_modified": None,
                    "commit_sha": None,
                }

        # Fall back to REST API
        # Bitbucket Server: /rest/api/1.0/projects/{project}/repos/{repo}/raw/{path}
        # We treat `repo` as "project/repo" if it contains a slash, else guess project=~GLOBAL
        if "/" in repo:
            project, repo_slug = repo.split("/", 1)
        else:
            project = "~GLOBAL"
            repo_slug = repo

        try:
            text = self._get_raw(
                f"/rest/api/1.0/projects/{project}/repos/{repo_slug}/raw/{path}",
                params={"at": branch},
            )
            return {
                "content": text,
                "size": len(text),
                "last_modified": None,
                "commit_sha": None,
            }
        except Exception as exc:
            return {"ok": False, "detail": str(exc)}

    def search_callers(
        self,
        symbol: str,
        repos: list[str] | None = None,
        universe: str = "new",
    ) -> list[dict]:
        """Find files that reference *symbol* in local repo clones."""
        if MOCK_MODE:
            fp = FIXTURES_DIR / "bitbucket_search_callers.json"
            if fp.exists():
                return json.loads(fp.read_text(encoding="utf-8"))
            return []

        if not self.local_repos_root:
            return []

        from mcp_servers._clients.code_search import grep_repos

        results = grep_repos(
            pattern=symbol,
            repos_root=self.local_repos_root,
            file_extensions=["sh", "py", "xml", "ksh", "bash"],
        )

        if repos:
            results = [r for r in results if r["repo"] in repos]

        return results

    def trace_script_calls(
        self,
        script_path: str,
        max_depth: int = 3,
    ) -> dict:
        """Recursively trace source/exec/include calls in a shell script.

        *script_path* is resolved relative to LOCAL_REPOS_ROOT when it is not
        an absolute path.
        """
        if MOCK_MODE:
            return {
                "root": script_path,
                "edges": [
                    {
                        "from": script_path,
                        "to": "/opt/rtce/lib/common.sh",
                        "line": 5,
                        "type": "source",
                    }
                ],
                "cycles": [],
            }

        root = (Path(self.local_repos_root) if self.local_repos_root else Path(".")).resolve()
        full_path = Path(script_path)
        if not full_path.is_absolute():
            full_path = root / script_path
        full_path = full_path.resolve()

        # Prevent path traversal — resolved path must stay under repos root
        if not str(full_path).startswith(str(root)):
            return {
                "root": script_path,
                "edges": [],
                "cycles": [],
                "error": "Path traversal blocked — path escapes repository root",
            }

        if not full_path.exists():
            return {
                "root": script_path,
                "edges": [],
                "cycles": [],
                "error": f"File not found: {full_path}",
            }

        try:
            content = full_path.read_text(encoding="utf-8", errors="replace")
        except Exception as exc:
            return {"root": script_path, "edges": [], "cycles": [], "error": str(exc)}

        from mcp_servers._clients.script_tracer import trace_calls

        return trace_calls(
            script_content=content,
            script_path=script_path,
            max_depth=max_depth,
            _repos_root=str(root),
        )

    def recent_commits(
        self,
        repo: str,
        path: str,
        days: int = 14,
    ) -> list[dict]:
        """Return recent commits touching *path* in *repo*."""
        if MOCK_MODE:
            return [
                {
                    "sha": "abc123def456",
                    "author": "rtce_dev",
                    "date": "2026-04-20T10:30:00Z",
                    "message": "Fix MAG catalogue merge timeout",
                }
            ]

        # Try git log on local clone
        if self.local_repos_root:
            import subprocess

            repo_dir = Path(self.local_repos_root) / repo
            if repo_dir.is_dir():
                try:
                    result = subprocess.run(
                        [
                            "git",
                            "-C",
                            str(repo_dir),
                            "log",
                            f"--since={days} days ago",
                            "--pretty=format:%H|%an|%aI|%s",
                            "--",
                            path,
                        ],
                        capture_output=True,
                        text=True,
                        timeout=15,
                    )
                    commits = []
                    for line in result.stdout.splitlines():
                        parts = line.split("|", 3)
                        if len(parts) == 4:
                            commits.append(
                                {
                                    "sha": parts[0],
                                    "author": parts[1],
                                    "date": parts[2],
                                    "message": parts[3],
                                }
                            )
                    return commits
                except Exception:
                    pass  # Fall through to REST

        # REST fallback
        if "/" in repo:
            project, repo_slug = repo.split("/", 1)
        else:
            project = "~GLOBAL"
            repo_slug = repo

        try:
            data = self._get(
                f"/rest/api/1.0/projects/{project}/repos/{repo_slug}/commits",
                params={"path": path, "limit": 25},
            )
            commits = []
            from datetime import datetime, timezone

            cutoff_ts = (
                datetime.now(timezone.utc).timestamp() - days * 86400
            ) * 1000  # Bitbucket uses ms

            for c in data.get("values", []):
                if c.get("authorTimestamp", 0) < cutoff_ts:
                    continue
                commits.append(
                    {
                        "sha": c.get("id", ""),
                        "author": c.get("author", {}).get("name", ""),
                        "date": c.get("authorTimestamp", ""),
                        "message": c.get("message", ""),
                    }
                )
            return commits
        except Exception as exc:
            return [{"error": str(exc)}]
