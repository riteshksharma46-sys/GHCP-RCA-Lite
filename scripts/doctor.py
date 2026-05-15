"""Full diagnostics for GHCP-RCA-Lite.

Usage:
    python scripts/doctor.py           # full diagnostics
    python scripts/doctor.py --dry-run # config + env only, skip network probes
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.config import PROJECT_ROOT, env, load_config, reset_config_cache


def green(s: str) -> str:
    return f"\033[92m{s}\033[0m"


def red(s: str) -> str:
    return f"\033[91m{s}\033[0m"


def yellow(s: str) -> str:
    return f"\033[93m{s}\033[0m"


def status_icon(ok: bool) -> str:
    return green("[✓]") if ok else red("[✗]")


def validate_config(config: dict) -> list[str]:
    """Returns validation errors. Empty list = config OK."""
    errors = []
    universes = config.get("universes", {})

    seen_collections = set()
    for univ_name, univ in universes.items():
        sc = univ.get("source_code", {})
        if sc.get("mode") == "local" and not sc.get("repos_root"):
            errors.append(f"{univ_name}.source_code: mode=local requires repos_root")
        if sc.get("mode") == "live_bitbucket" and not sc.get("bitbucket_project"):
            errors.append(f"{univ_name}.source_code: mode=live_bitbucket requires bitbucket_project")

        caps = univ.get("capabilities", {})
        if caps.get("rca"):
            splunk_hosts = univ.get("splunk", {}).get("hosts", [])
            if not splunk_hosts:
                errors.append(f"{univ_name}: rca=true but no Splunk hosts configured")

        splunk_all_hosts = set(univ.get("splunk", {}).get("hosts", []))
        for svc_name, svc in univ.get("splunk", {}).get("services", {}).items():
            for h in svc.get("hosts", []):
                if h.startswith("__") and h.endswith("__"):
                    errors.append(
                        f"{univ_name}.splunk.services.{svc_name}: placeholder host {h}"
                    )
                elif h not in splunk_all_hosts:
                    errors.append(
                        f"{univ_name}.splunk.services.{svc_name}: "
                        f"host {h} not in universe hosts list"
                    )

        for coll_key in ("vendor_docs", "feedback_runbook"):
            coll = univ.get(coll_key, {}).get("collection", "")
            if coll:
                if coll in seen_collections:
                    errors.append(
                        f"Collection name '{coll}' used in multiple universes — must be unique"
                    )
                seen_collections.add(coll)

    return errors


def check_env_vars() -> list[tuple[str, bool, str]]:
    """Check required env vars."""
    results = []
    required_plain = [
        "SERVICENOW_BASE_URL",
        "BITBUCKET_BASE_URL",
        "BITBUCKET_USERNAME",
        "SPLUNK_HOST",
        "SPLUNK_APP_INDEXES",
    ]
    optional_plain = [
        "JIRA_BASE_URL",
        "CONFLUENCE_BASE_URL",
    ]
    secret_keys = [
        "BITBUCKET_TOKEN",
        "SPLUNK_TOKEN",
    ]

    for key in required_plain:
        val = env(key, default="")
        results.append((key, bool(val), "required"))

    for key in optional_plain:
        val = env(key, default="")
        results.append((key, bool(val), "optional"))

    for key in secret_keys:
        val = env(key, default="")
        results.append((key, bool(val), "secret"))

    return results


def check_skills() -> tuple[int, list[str]]:
    """Count skill files."""
    skills_dir = PROJECT_ROOT / "skills"
    if not skills_dir.exists():
        return 0, []
    files = list(skills_dir.glob("*.md"))
    return len(files), [f.stem for f in files]


def main():
    parser = argparse.ArgumentParser(description="GHCP-RCA-Lite diagnostics")
    parser.add_argument("--dry-run", action="store_true", help="Skip network probes")
    args = parser.parse_args()

    print()
    print("GHCP-RCA-Lite Doctor — diagnostics")
    print("═" * 50)

    # Config
    print("\nConfiguration:")
    reset_config_cache()
    try:
        config = load_config()
        print(f"  {status_icon(True)} config.yaml     parses OK")
    except Exception as e:
        print(f"  {status_icon(False)} config.yaml     {e}")
        sys.exit(1)

    errors = validate_config(config)
    if errors:
        for err in errors:
            print(f"  {status_icon(False)} validation: {err}")
    else:
        print(f"  {status_icon(True)} config.yaml     validates OK")

    # .env
    env_path = PROJECT_ROOT / ".env"
    print(f"  {status_icon(env_path.exists())} .env            {'present' if env_path.exists() else 'NOT FOUND — copy .env.example'}")

    # Env vars
    print("\nEnvironment variables:")
    env_results = check_env_vars()
    for key, ok, category in env_results:
        label = f"{'SET' if ok else 'NOT SET'}"
        icon = status_icon(ok) if category == "required" else (status_icon(ok) if ok else yellow("[~]"))
        print(f"  {icon} {key:30s} {label} ({category})")

    # Skills
    print("\nSkills:")
    count, names = check_skills()
    print(f"  {status_icon(count > 0)} {count} skill(s) found in ./skills/")
    for name in names:
        print(f"      - {name}")

    # Services (skip if dry-run)
    if args.dry_run:
        print("\nServices: (skipped — dry-run mode)")
        print("\nIntegrations: (skipped — dry-run mode)")
    else:
        print("\nServices:")
        from agent.preflight import check_local_service

        for name, port, path in [
            ("ChromaDB", 8000, "/api/v2/heartbeat"),
            ("Embedder", 8081, "/health"),
            ("Orchestrator", 3100, "/health"),
            ("Streamlit", 8501, "/healthz"),
        ]:
            result = check_local_service(name, port, path)
            ok = result.status == "ok"
            detail = f":{port}  ({result.ms}ms)" if ok else f":{port}  NOT RUNNING"
            hint = f" — {result.hint}" if result.hint and not ok else ""
            print(f"  {status_icon(ok)} {name:16s} {detail}{hint}")

        print("\nIntegrations (preflight):")
        from agent.preflight import run_preflight

        pf = run_preflight(config)
        for name, status in pf.integrations.items():
            if name in ("chroma", "embedder"):
                continue
            ok = status.status == "ok"
            detail = f"{status.detail} ({status.ms}ms)" if ok else status.detail
            hint = f"\n      → {status.hint}" if status.hint and not ok else ""
            print(f"  {status_icon(ok)} {name:16s} {detail}{hint}")

    print()
    print("═" * 50)
    if args.dry_run:
        print("Dry-run complete. Run without --dry-run for full diagnostics.")
    else:
        print("Diagnostics complete.")
    print()


if __name__ == "__main__":
    main()
