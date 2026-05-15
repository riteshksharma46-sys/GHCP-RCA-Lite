"""Tests for skills_mcp server in mock mode."""

import os
import pytest

pytest.importorskip("mcp", reason="mcp package not installed")

from mcp_servers.skills_mcp import (
    _handle_list_skills,
    _handle_load_skill,
    _handle_suggest_skills,
)


def test_list_skills_returns_all_skill_files():
    result = _handle_list_skills(universe=None)
    assert isinstance(result, list)
    assert len(result) == 8
    for skill in result:
        assert "name" in skill
        assert "description" in skill
        assert "triggers" in skill


def test_list_skills_filter_by_universe():
    result = _handle_list_skills(universe="legacy")
    assert isinstance(result, list)
    # All skills with universe=["legacy", "new"] or universe=["legacy"]
    # should be included, plus skills with no universe restriction
    assert len(result) > 0


def test_get_skill_returns_content_with_frontmatter_stripped():
    result = _handle_load_skill("canonical_investigation")
    assert isinstance(result, dict)
    assert result["name"] == "canonical_investigation"
    assert "content_markdown" in result
    # Frontmatter should be stripped — body should not start with ---
    assert not result["content_markdown"].startswith("---")


def test_get_skill_not_found():
    result = _handle_load_skill("nonexistent_skill")
    assert result.get("ok") is False
    assert "not found" in result.get("detail", "").lower()


def test_suggest_skills_matches_triggers():
    result = _handle_suggest_skills("splunk query for batch job failure", max_suggestions=3)
    assert isinstance(result, list)
    assert len(result) > 0
    assert "name" in result[0]
    assert "score" in result[0]
    assert "reason" in result[0]
