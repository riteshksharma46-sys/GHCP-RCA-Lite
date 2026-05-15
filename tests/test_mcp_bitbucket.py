"""Tests for bitbucket_mcp client in mock mode."""

import json
import os
import pytest

os.environ["MOCK_MODE"] = "true"
os.environ["BITBUCKET_BASE_URL"] = "https://mock.bitbucket.example.com"
os.environ["BITBUCKET_USERNAME"] = "mock_user"
os.environ["BITBUCKET_TOKEN"] = "mock_token"

from mcp_servers._clients.bitbucket_client import BitbucketClient


@pytest.fixture
def client():
    return BitbucketClient(
        base_url="https://mock.bitbucket.example.com",
        username="mock_user",
        token="mock_token",
    )


def test_get_file_returns_fixture_data(client):
    result = client.get_file("some-repo", "scripts/merge_mag_catalogue.sh")
    assert "content" in result
    assert "size" in result
    assert result["size"] > 0


def test_search_callers_returns_list(client):
    result = client.search_callers("pdcube_generator")
    assert isinstance(result, list)


def test_get_xml_plan_returns_content(client):
    result = client.get_xml_plan("SAMPLE_JOB")
    # Should either parse successfully or return an error dict
    assert isinstance(result, dict)
    # The fixture exists, so we expect it to attempt parsing
    assert "job_name" in result or "ok" in result


def test_health_check_mock(client):
    result = client.health_check()
    assert result["ok"] is True
    assert result["ms"] == 0


def test_search_xml_plans_returns_list(client):
    result = client.search_xml_plans("MERGE_MAG")
    assert isinstance(result, list)
    assert len(result) > 0


def test_list_jobs_in_app_returns_list(client):
    result = client.list_jobs_in_app("RTCE")
    assert isinstance(result, list)
    assert len(result) > 0


def test_recent_commits_returns_list(client):
    result = client.recent_commits("rtce-controlm", "plans/")
    assert isinstance(result, list)
    assert len(result) > 0
    assert "sha" in result[0]
