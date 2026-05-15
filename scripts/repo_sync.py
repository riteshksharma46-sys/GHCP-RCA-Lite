"""CLI for syncing configured repositories (clone missing, pull existing).

Usage:
    python scripts/repo_sync.py --universe legacy
    python scripts/repo_sync.py --universe legacy --status
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.config import load_config
from mcp_servers._clients.repo_manager import RepoManager


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync configured repos for RCA code search")
    parser.add_argument("--universe", required=True, help="Universe name (e.g. legacy, new)")
    parser.add_argument("--status", action="store_true", help="Show repo status without syncing")
    args = parser.parse_args()

    cfg = load_config()
    mgr = RepoManager.from_config(args.universe, cfg)

    if not mgr.repos:
        print(f"No repos configured for universe '{args.universe}' in config.yaml.")
        print("Add repos under: universes.<universe>.source_code.repos")
        return

    if args.status:
        print(f"\nRepo status for universe '{args.universe}':")
        print("-" * 60)
        for s in mgr.status():
            cloned = "CLONED" if s["cloned"] else "NOT CLONED"
            commit = ""
            if s.get("last_commit"):
                c = s["last_commit"]
                commit = f" | {c['sha']} {c['date'][:10]} {c['message'][:40]}"
            print(f"  {s['repo']:30s} {cloned}{commit}")
        return

    print(f"\nSyncing {len(mgr.repos)} repo(s) for universe '{args.universe}'...")
    results = mgr.sync_all()
    for r in results:
        icon = "OK" if r["ok"] else "FAIL"
        print(f"  [{icon}] {r['repo']:30s} {r['action']:6s} {r.get('detail', '')}")

    ok_count = sum(1 for r in results if r["ok"])
    print(f"\nDone. {ok_count}/{len(results)} repos synced successfully.")


if __name__ == "__main__":
    main()
