"""Tests for config loading and env resolution."""

import os
import pytest
from agent.config import env, load_config, reset_config_cache, get_universe_config


def test_load_config():
    reset_config_cache()
    cfg = load_config()
    assert cfg["project"]["name"] == "GHCP-RCA-Lite"
    assert "orchestrator" in cfg
    assert "mcp_servers" in cfg


def test_env_from_environ(monkeypatch):
    monkeypatch.setenv("TEST_VAR_123", "hello")
    assert env("TEST_VAR_123") == "hello"


def test_env_use_keyring_sentinel(monkeypatch):
    monkeypatch.setenv("TEST_VAR_456", "USE_KEYRING")
    result = env("TEST_VAR_456", default="fallback")
    assert result == "fallback"


def test_env_default():
    result = env("NONEXISTENT_VAR_XYZ", default="my_default")
    assert result == "my_default"


def test_env_required_raises():
    with pytest.raises(ValueError, match="Required config"):
        env("NONEXISTENT_REQUIRED_VAR", required=True)


def test_get_universe_config():
    reset_config_cache()
    cfg = load_config()
    legacy = get_universe_config("legacy", cfg)
    assert legacy["label"] == "Legacy (4.9)"
    assert legacy["capabilities"]["rca"] is True


def test_get_universe_config_new():
    reset_config_cache()
    cfg = load_config()
    new = get_universe_config("new", cfg)
    assert new["capabilities"]["rca"] is False


def test_unknown_universe_raises():
    reset_config_cache()
    cfg = load_config()
    with pytest.raises(ValueError, match="Unknown universe"):
        get_universe_config("nonexistent", cfg)
