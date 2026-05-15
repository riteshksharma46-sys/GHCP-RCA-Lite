"""Tests for knowledge_mcp server in mock mode."""

import json
import os
import pytest

os.environ["MOCK_MODE"] = "true"

pytest.importorskip("mcp", reason="mcp package not installed")

from mcp_servers.knowledge_mcp import (
    _health_check,
    _knowledge_search,
    _list_sources,
    _mock_search,
)


def test_search_knowledge_returns_list():
    result = _knowledge_search(
        query="pdcube_generator catalogue merge",
        sources=["vendor_docs", "feedback_runbook"],
        limit=10,
    )
    assert isinstance(result, list)
    assert len(result) > 0
    assert "chunk_text" in result[0]
    assert "source" in result[0]
    assert "score" in result[0]


def test_search_knowledge_respects_limit():
    result = _knowledge_search(
        query="pdcube",
        sources=["vendor_docs", "feedback_runbook"],
        limit=1,
    )
    assert isinstance(result, list)
    assert len(result) <= 1


def test_health_check_mock():
    result = _health_check()
    assert result["ok"] is True
    assert result["ms"] == 0


def test_list_sources_mock():
    result = _list_sources()
    assert isinstance(result, list)
    assert len(result) > 0
    assert "collection" in result[0]
    assert "chunk_count" in result[0]


def test_mock_search_filters_by_source():
    result = _mock_search(sources=["vendor_docs"], limit=10)
    assert isinstance(result, list)
    # All results should come from vendor_docs (with or without _legacy suffix)
    for chunk in result:
        assert "vendor_docs" in chunk["source"]
