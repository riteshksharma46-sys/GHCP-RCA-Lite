"""Repository manager — clone, pull, sync for local-first code search.

Design decision: local clone with periodic pull is the right strategy for RCA.
- grep over local files is instant vs. API round-trips per file
- Control-M XML parsing needs full file content, not search snippets
- Dependency tracing (trace_script_calls) needs filesystem access
- API fallback remains for repos not yet cloned

Usage:
    from mcp_servers._clients.repo_manager import RepoManager
    mgr = RepoManager(repos_root="./data/repos/legacy", repos=[...])
    mgr.sync_all()  # clone missing, pull existing
"""

import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path


class RepoManager:
    def __init__(
        self,
        repos_root: str,
        repos: list[dict] | None = None,
        bitbucket_base_url: str = "",
        bitbucket_username: str = "",
        bitbucket_token: str = "",
    ):
        """
        Args:
            repos_root: Directory to store cloned repos.
            repos: List of repo dicts with keys: name, path, branch, clone_url (optional).
            bitbucket_base_url: For building clone URLs if not provided per-repo.
            bitbucket_username: For authenticated clones.
            bitbucket_token: For authenticated clones.
        """
        self.repos_root = Path(repos_root)
        self.repos = repos or []
        self.base_url = bitbucket_base_url.rstrip("/")
        self.username = bitbucket_username
        self.token = bitbucket_token

    def sync_all(self) -> list[dict]:
        """Clone missing repos, pull existing ones. Returns status per repo."""
        self.repos_root.mkdir(parents=True, exist_ok=True)
        results = []
        for repo in self.repos:
            result = self.sync_repo(repo)
            results.append(result)
        return results

    def sync_repo(self, repo: dict) -> dict:
        name = repo.get("name", "")
        repo_path = repo.get("path", name)
        branch = repo.get("branch", "master")
        clone_url = repo.get("clone_url", "")

        local_dir = self.repos_root / repo_path

        if local_dir.exists() and (local_dir / ".git").is_dir():
            return self._pull(local_dir, name, branch)
        elif clone_url or self.base_url:
            return self._clone(local_dir, name, branch, clone_url)
        else:
            return {
                "repo": name,
                "action": "skip",
                "ok": False,
                "detail": "No clone_url and no bitbucket_base_url configured",
            }

    def _clone(self, local_dir: Path, name: str, branch: str, clone_url: str) -> dict:
        if not clone_url and self.base_url:
            clone_url = f"{self.base_url}/scm/{name}.git"

        if self.username and self.token and clone_url.startswith("http"):
            proto, rest = clone_url.split("://", 1)
            clone_url = f"{proto}://{self.username}:{self.token}@{rest}"

        try:
            subprocess.run(
                ["git", "clone", "--branch", branch, "--depth", "1", clone_url, str(local_dir)],
                capture_output=True, text=True, timeout=120,
            )
            return {"repo": name, "action": "clone", "ok": True, "detail": f"Cloned {branch}"}
        except subprocess.TimeoutExpired:
            return {"repo": name, "action": "clone", "ok": False, "detail": "Clone timed out"}
        except Exception as e:
            return {"repo": name, "action": "clone", "ok": False, "detail": str(e)}

    def _pull(self, local_dir: Path, name: str, branch: str) -> dict:
        try:
            result = subprocess.run(
                ["git", "-C", str(local_dir), "pull", "--ff-only", "origin", branch],
                capture_output=True, text=True, timeout=60,
            )
            if result.returncode == 0:
                return {"repo": name, "action": "pull", "ok": True, "detail": result.stdout.strip()[:100]}
            return {"repo": name, "action": "pull", "ok": False, "detail": result.stderr.strip()[:200]}
        except subprocess.TimeoutExpired:
            return {"repo": name, "action": "pull", "ok": False, "detail": "Pull timed out"}
        except Exception as e:
            return {"repo": name, "action": "pull", "ok": False, "detail": str(e)}

    def status(self) -> list[dict]:
        """Report status of each configured repo without touching the network."""
        statuses = []
        for repo in self.repos:
            name = repo.get("name", "")
            repo_path = repo.get("path", name)
            local_dir = self.repos_root / repo_path

            if not local_dir.exists():
                statuses.append({"repo": name, "cloned": False, "last_commit": None})
                continue

            last_commit = None
            try:
                result = subprocess.run(
                    ["git", "-C", str(local_dir), "log", "-1", "--format=%H|%aI|%s"],
                    capture_output=True, text=True, timeout=5,
                )
                if result.returncode == 0 and result.stdout.strip():
                    parts = result.stdout.strip().split("|", 2)
                    if len(parts) == 3:
                        last_commit = {"sha": parts[0][:12], "date": parts[1], "message": parts[2]}
            except Exception:
                pass

            statuses.append({"repo": name, "cloned": True, "last_commit": last_commit})
        return statuses

    @classmethod
    def from_config(cls, universe: str, config: dict) -> "RepoManager":
        """Build a RepoManager from config.yaml for a given universe."""
        from agent.config import env

        univ_cfg = config.get("universes", {}).get(universe, {})
        sc_cfg = univ_cfg.get("source_code", {})

        repos_root = sc_cfg.get("repos_root", f"./data/repos/{universe}")
        repos = sc_cfg.get("repos", [])

        bb_cfg = config.get("mcp_servers", {}).get("bitbucket", {}).get("env", {})
        base_url = env(bb_cfg.get("BITBUCKET_BASE_URL", "").strip("${}"), default="") or ""
        username = env(bb_cfg.get("BITBUCKET_USERNAME", "").strip("${}"), default="") or ""
        token = env(bb_cfg.get("BITBUCKET_TOKEN", "").strip("${}"), default="") or ""

        return cls(
            repos_root=repos_root,
            repos=repos,
            bitbucket_base_url=base_url,
            bitbucket_username=username,
            bitbucket_token=token,
        )
