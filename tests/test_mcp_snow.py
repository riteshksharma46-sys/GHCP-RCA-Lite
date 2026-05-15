"""Tests for snow_mcp server in mock mode."""

import json
import os
import pytest

os.environ["MOCK_MODE"] = "true"
os.environ["SERVICENOW_BASE_URL"] = "https://mock.service-now.com"
os.environ["SERVICENOW_COOKIES_PATH"] = "./data/cookies/servicenow.json"

from mcp_servers._clients.snow_client import SnowClient


@pytest.fixture
def client():
    return SnowClient(
        base_url="https://mock.service-now.com",
        cookies_path="./data/cookies/servicenow.json",
    )


def test_health_check_returns_ok(client):
    result = client.health_check()
    assert result["ok"] is True
    assert "ms" in result


def test_get_incident_known_id(client):
    result = client.get_incident("INC0000001")
    assert result.get("number") == "INC0000001"
    assert "short_description" in result
    assert "work_notes" in result
    assert "opened_at" in result


def test_get_incident_missing_id(client):
    result = client.get_incident("INC9999999")
    assert result.get("ok") is False
    assert "no fixture" in result.get("detail", "").lower() or "No fixture" in result.get("detail", "")


def test_search_kb(client):
    result = client.search_kb("batch recovery")
    assert isinstance(result, list)


def test_search_past_incidents(client):
    result = client.search_past_incidents("MERGE_MAG_CATALOGUE")
    assert isinstance(result, list)


def test_search_problems(client):
    result = client.search_problems("RTCE")
    assert isinstance(result, list)


def test_get_problem(client):
    result = client.get_problem("PRB0000001")
    assert "number" in result
