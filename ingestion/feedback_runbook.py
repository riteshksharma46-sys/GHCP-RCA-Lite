"""CLI module for re-ingesting feedback runbooks from audit logs.

Reads audit JSONL files for "spot_on" feedback entries, normalizes them
into structured NormalizedRunbook records, persists durably, and upserts
clean embeddings into the universe's feedback_runbook ChromaDB collection.

Usage:
    python -m ingestion.feedback_runbook --universe legacy
"""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests

from agent.config import load_config, get_universe_config
from agent.normalizer import normalize_rca, persist_normalized


def ingest(universe: str) -> None:
    cfg = load_config()
    univ_cfg = get_universe_config(universe, cfg)
    embedder_cfg = cfg.get("embedder", {})

    fb_cfg = univ_cfg.get("feedback_runbook", {})
    if not fb_cfg:
        print(f"No feedback_runbook config for universe '{universe}'. Add it to config.yaml.")
        sys.exit(1)
    collection_name = fb_cfg.get("collection")
    if not collection_name:
        print(f"No feedback_runbook.collection configured for universe '{universe}'.")
        sys.exit(1)

    embedder_endpoint = embedder_cfg.get("endpoint", "http://127.0.0.1:8081")
    doc_prefix = embedder_cfg.get("document_prefix", "search_document: ")

    audit_dir_str = cfg.get("audit", {}).get("directory")
    if not audit_dir_str:
        print("No audit.directory configured in config.yaml.")
        sys.exit(1)
    audit_dir = Path(audit_dir_str)
    if not audit_dir.exists():
        print(f"Audit directory does not exist: {audit_dir}")
        sys.exit(1)

    import chromadb
    from urllib.parse import urlparse
    chroma_endpoint = cfg.get("vector_store", {}).get("endpoint", "http://127.0.0.1:8000")
    parsed = urlparse(chroma_endpoint)
    chroma_host = parsed.hostname or "127.0.0.1"
    chroma_port = parsed.port or 8000
    client = chromadb.HttpClient(host=chroma_host, port=chroma_port)
    collection = client.get_or_create_collection(collection_name)

    total = 0
    normalized_count = 0
    for audit_file in sorted(audit_dir.glob("*.jsonl")):
        try:
            lines = audit_file.read_text(encoding="utf-8").splitlines()
        except Exception as e:
            print(f"  SKIP {audit_file.name}: {e}")
            continue

        for line in lines:
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue

            if entry.get("universe", "") != universe:
                continue

            fb = entry.get("user_feedback")
            if not fb or fb.get("verdict") != "spot_on":
                continue

            rca = entry.get("rca_output")
            if not rca:
                continue

            trace_id = entry.get("trace_id", "unknown")
            verified_at = fb.get("ts", datetime.now(timezone.utc).isoformat())

            runbook = normalize_rca(rca, trace_id, universe, verified_at)
            persist_normalized(runbook)
            normalized_count += 1

            text = runbook.to_embedding_text()

            try:
                resp = requests.post(
                    f"{embedder_endpoint}/embedding",
                    json={"content": f"{doc_prefix}{text}"},
                    timeout=30,
                )
                resp.raise_for_status()
                embedding = resp.json().get("embedding", [])
            except Exception as e:
                print(f"  Embedding failed for {runbook.runbook_id}: {e}")
                continue

            collection.upsert(
                ids=[runbook.runbook_id],
                documents=[text],
                embeddings=[embedding] if embedding else None,
                metadatas=[{
                    "source": collection_name,
                    "trace_id": trace_id,
                    "incident_id": runbook.incident_id,
                    "job_name": runbook.job_name,
                    "verdict": "spot_on",
                    "universe": universe,
                    "verified_at": verified_at,
                }],
            )
            total += 1

    print(f"Done. Normalized {normalized_count}, upserted {total} into '{collection_name}'.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Re-ingest feedback runbooks from audit logs")
    parser.add_argument("--universe", required=True, help="Universe name (e.g. legacy, new)")
    args = parser.parse_args()
    ingest(args.universe)


if __name__ == "__main__":
    main()
