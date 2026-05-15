"""Tests for preflight health checks."""

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.preflight import (
    IntegrationStatus,
    PreflightResult,
    check_local_service,
    check_snow,
    check_splunk,
    run_preflight,
)


class TestCheckSnow:
    def test_not_configured(self):
        with patch("agent.preflight.env", return_value=""):
            result = check_snow({})
        assert result.status == "not_configured"

    def test_missing_cookies(self, tmp_path):
        cookies = tmp_path / "nonexistent.json"
        config = {"mcp_servers": {"snow": {"env": {"SERVICENOW_COOKIES_PATH": str(cookies)}}}}
        with patch("agent.preflight.env", return_value="https://snow.example.com"):
            result = check_snow(config)
        assert result.status == "expired"
        assert "Cookie file not found" in result.detail


class TestCheckSplunk:
    def test_not_configured(self):
        with patch("agent.preflight.env", return_value=""):
            result = check_splunk({})
        assert result.status == "not_configured"

    def test_missing_token(self):
        def mock_env(key, **kwargs):
            if key == "SPLUNK_HOST":
                return "splunk.example.com"
            return ""
        with patch("agent.preflight.env", side_effect=mock_env):
            result = check_splunk({})
        assert result.status == "expired"
        assert "SPLUNK_TOKEN" in result.detail


class TestCheckLocalService:
    def test_unreachable(self):
        result = check_local_service("TestSvc", 59999, "/health")
        assert result.status == "unreachable"


class TestRunPreflight:
    def test_all_not_configured(self):
        with patch("agent.preflight.env", return_value=""), \
             patch("agent.preflight.check_local_service",
                   return_value=IntegrationStatus(status="ok", detail="OK", ms=1)):
            result = run_preflight({"mcp_servers": {}})
        assert isinstance(result, PreflightResult)
        assert result.integrations["snow"].status == "not_configured"

    def test_returns_blocked_on_failures(self):
        with patch("agent.preflight.env", return_value=""), \
             patch("agent.preflight.check_local_service",
                   return_value=IntegrationStatus(status="unreachable", detail="down", ms=0)):
            result = run_preflight({"mcp_servers": {}})
        assert result.overall == "blocked"


class TestTlsVerify:
    def test_default_true(self):
        with patch("agent.preflight.load_config", return_value={}):
            from agent.preflight import _tls_verify
            assert _tls_verify() is True

    def test_configurable_false(self):
        with patch("agent.preflight.load_config", return_value={"tls_verify": False}):
            from agent.preflight import _tls_verify
            assert _tls_verify() is False
