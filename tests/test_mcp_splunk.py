"""Tests for splunk_mcp client in mock mode."""

import json
import os
import pytest

os.environ["MOCK_MODE"] = "true"

from mcp_servers._clients.splunk_client import SplunkClient


@pytest.fixture
def client():
    return SplunkClient(
        host="https://mock.splunk.example.com:8089",
        token="mock_token",
    )


def test_search_returns_list(client):
    result = client.search(
        spl="index=rtce sourcetype=ps ERROR",
        earliest="-1h",
        latest="now",
    )
    assert isinstance(result, list)
    assert len(result) > 0
    assert "_raw" in result[0]


def test_get_failed_jobs_returns_list(client):
    result = client.search_failed_jobs(earliest="-24h", latest="now")
    assert isinstance(result, list)
    assert len(result) > 0
    assert "job_name" in result[0]


def test_health_check_mock(client):
    result = client.health_check()
    assert result["ok"] is True
    assert result["ms"] == 0


def test_search_job_logs_returns_list(client):
    result = client.search_job_logs(
        job_name="S1PN_RTCE_MERGE_MAG_CATALOGUE",
        earliest="-1h",
        latest="now",
    )
    assert isinstance(result, list)


def test_get_metrics_returns_list(client):
    result = client.get_metrics(
        host="batch-prod-01",
        earliest="-1h",
        latest="now",
        metric="cpu.idle",
    )
    assert isinstance(result, list)
    assert len(result) > 0
    assert "metric_name" in result[0]


def test_search_validates_time_format(client):
    with pytest.raises(ValueError, match="Invalid earliest"):
        client.search(
            spl="index=rtce",
            earliest="bad_time",
            latest="now",
        )
