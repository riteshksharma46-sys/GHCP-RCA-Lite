"""Configuration loader with three-layer secret resolution."""

import os
from pathlib import Path

import yaml
from dotenv import load_dotenv

_config_cache: dict | None = None

PROJECT_ROOT = Path(__file__).resolve().parent.parent

_KEYRING_SECRETS = {
    "BITBUCKET_TOKEN",
    "JIRA_PAT",
    "CONFLUENCE_PAT",
    "SPLUNK_TOKEN",
    "SPLUNK_PASSWORD",
    "SPLUNK_SSO_EMAIL",
    "SERVICENOW_PASSWORD",
    "SERVICENOW_TOKEN",
    "JENKINS_API_TOKEN",
}

KEYRING_SERVICE = "rca_agent_ghcp"


def _load_dotenv_once() -> None:
    env_path = PROJECT_ROOT / ".env"
    if env_path.exists():
        load_dotenv(env_path, override=False)


def env(key: str, default: str | None = None, required: bool = False) -> str | None:
    """Resolve a config value through three layers: env → keyring → default.

    Layer 1: os.environ (if non-empty and not the sentinel 'USE_KEYRING')
    Layer 2: Windows Credential Manager / macOS Keychain (for keys in _KEYRING_SECRETS)
    Layer 3: Caller-provided default
    Raises ValueError if required=True and nothing found.
    """
    _load_dotenv_once()

    from_env = os.environ.get(key, "")
    if from_env and from_env != "USE_KEYRING":
        return from_env

    if key in _KEYRING_SECRETS:
        try:
            import keyring

            from_keyring = keyring.get_password(KEYRING_SERVICE, key)
            if from_keyring:
                return from_keyring
        except Exception:
            pass

    if default is not None:
        return default

    if required:
        raise ValueError(
            f"Required config '{key}' not found in env, keyring, or defaults. "
            f"Set it in .env or run: python manage_secrets.py set {key}"
        )
    return None


def load_config(path: str | Path | None = None) -> dict:
    """Load and cache config.yaml."""
    global _config_cache
    if _config_cache is not None:
        return _config_cache

    config_path = Path(path) if path else PROJECT_ROOT / "config.yaml"
    with open(config_path, encoding="utf-8") as f:
        _config_cache = yaml.safe_load(f)
    return _config_cache


def get_universe_config(universe: str | None = None, config: dict | None = None) -> dict:
    """Get the config block for a specific universe."""
    cfg = config or load_config()
    universe = universe or get_default_universe(cfg)
    universes = cfg.get("universes", {})
    if universe not in universes:
        raise ValueError(f"Unknown universe: {universe}. Available: {list(universes.keys())}")
    return universes[universe]


def get_default_universe(config: dict | None = None) -> str:
    """Return the default universe name from config. Fails if not set."""
    cfg = config or load_config()
    du = cfg.get("default_universe")
    if not du:
        raise ValueError("default_universe not set in config.yaml")
    return du


def get_chroma_client(config: dict | None = None):
    """Create a ChromaDB HttpClient from vector_store.endpoint in config."""
    from urllib.parse import urlparse

    cfg = config or load_config()
    endpoint = cfg.get("vector_store", {}).get("endpoint")
    if not endpoint:
        raise ValueError("vector_store.endpoint not configured in config.yaml")
    parsed = urlparse(endpoint)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or 8000

    import chromadb

    return chromadb.HttpClient(host=host, port=port)


def get_tls_verify(config: dict | None = None) -> bool:
    """Return the global TLS verification setting from config."""
    cfg = config or load_config()
    return cfg.get("tls_verify", True)


def get_timeout(name: str, config: dict | None = None) -> int:
    """Return a named timeout from config.timeouts section."""
    cfg = config or load_config()
    return cfg.get("timeouts", {}).get(name, 30)


def get_project_version(config: dict | None = None) -> str:
    """Return project.version from config."""
    cfg = config or load_config()
    return cfg.get("project", {}).get("version", "0.0.0")


def get_ui_port(config: dict | None = None) -> int:
    """Return ui.port from config."""
    cfg = config or load_config()
    return cfg.get("ui", {}).get("port", 8501)


def resolve_env_ref(value: str) -> str:
    """Resolve a ${VAR_NAME} reference to its actual value."""
    if isinstance(value, str) and value.startswith("${") and value.endswith("}"):
        ref_key = value[2:-1]
        return env(ref_key, default="") or ""
    return value


def reset_config_cache() -> None:
    """Reset the config cache (useful for testing)."""
    global _config_cache
    _config_cache = None
