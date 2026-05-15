"""Centralized guidance loader.

Reads YAML files from agent/guidance/ and provides a unified interface.
All application-specific configuration lives in these files rather than
being hardcoded in Python or JavaScript.
"""

from pathlib import Path
from functools import lru_cache

import yaml

GUIDANCE_DIR = Path(__file__).parent


@lru_cache(maxsize=1)
def load_agent_profile() -> dict:
    """Load agent identity, behavioral instructions, and investigation defaults."""
    path = GUIDANCE_DIR / "agent_profile.yaml"
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


@lru_cache(maxsize=1)
def load_investigation_guidance() -> dict:
    """Load application-specific investigation guidance."""
    path = GUIDANCE_DIR / "investigation.yaml"
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def get_identity() -> dict:
    """Get agent display identity (name, tagline, banner, greeting)."""
    return load_agent_profile().get("identity", {})


def get_incident_pattern() -> str:
    """Get the regex pattern for detecting incident IDs in user input."""
    return load_agent_profile().get("incident_id_pattern", r"(INC\d{7,})")


def get_behavioral_instructions() -> str:
    """Get LLM behavioral instructions for the system prompt."""
    return load_agent_profile().get("behavioral_instructions", "")


def get_investigation_defaults() -> dict:
    """Get investigation parameter defaults (time windows, trace depth, etc.)."""
    return load_agent_profile().get("investigation", {})


def get_splunk_guidance() -> dict:
    """Get Splunk query patterns and reliability notes."""
    return load_investigation_guidance().get("splunk", {})


def get_known_error_patterns() -> list[dict]:
    """Get known error signatures for quick classification."""
    return load_investigation_guidance().get("known_error_patterns", [])


def get_application_context() -> dict:
    """Get the target application metadata."""
    return load_investigation_guidance().get("application", {})


def get_posting_config() -> dict:
    """Get post-to-ticketing defaults."""
    return load_agent_profile().get("posting", {})


def reset_guidance_cache() -> None:
    """Clear cached guidance (for testing or hot-reload)."""
    load_agent_profile.cache_clear()
    load_investigation_guidance.cache_clear()
