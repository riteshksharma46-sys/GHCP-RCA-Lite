"""Tests for RepoManager."""

import tempfile
from pathlib import Path

from mcp_servers._clients.repo_manager import RepoManager


class TestRepoManager:
    def test_status_no_repos(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            mgr = RepoManager(repos_root=tmpdir, repos=[])
            statuses = mgr.status()
            assert statuses == []

    def test_status_uncollected_repo(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            mgr = RepoManager(repos_root=tmpdir, repos=[{"name": "my-app", "path": "my-app", "branch": "main"}])
            statuses = mgr.status()
            assert len(statuses) == 1
            assert statuses[0]["cloned"] is False

    def test_sync_no_url_skips(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            mgr = RepoManager(repos_root=tmpdir, repos=[{"name": "my-app", "path": "my-app", "branch": "main"}])
            results = mgr.sync_all()
            assert len(results) == 1
            assert results[0]["action"] == "skip"
            assert results[0]["ok"] is False

    def test_from_config(self):
        config = {
            "universes": {
                "test": {
                    "source_code": {
                        "repos_root": "/tmp/test_repos",
                        "repos": [{"name": "app1", "path": "app1", "branch": "main"}],
                    }
                }
            },
            "mcp_servers": {
                "bitbucket": {"env": {}}
            },
        }
        mgr = RepoManager.from_config("test", config)
        assert len(mgr.repos) == 1
        assert mgr.repos[0]["name"] == "app1"
