"""User feedback capture and runbook ingestion.

When a user marks an RCA as "Spot-on", the RCA payload is ingested into
the feedback_runbook ChromaDB collection for future retrieval.
Includes retry queue for failed embeddings and stale entry management.
"""

import json
import time
from datetime import datetime, timezone
from pathlib import Path

from agent.audit import update_feedback
from agent.config import PROJECT_ROOT, get_chroma_client, get_default_universe, get_timeout, load_config

# NOTE: Module-level default; overridden at call time from cfg.get("feedback", {}).get("retry_dir", ...)
EMBEDDING_RETRY_DIR = PROJECT_ROOT / "logs" / "embedding_retry"


def capture_feedback(
    trace_id: str,
    verdict: str,
    note: str | None = None,
    rca_payload: dict | None = None,
    universe: str = "",
) -> dict:
    """Capture user feedback and optionally ingest into runbook.

    Args:
        trace_id: The trace ID of the RCA run.
        verdict: One of "spot_on", "close", "incorrect".
        note: Optional user note.
        rca_payload: The full RCA output (needed for spot_on ingestion).
        universe: Active universe for collection routing.

    Returns:
        {"ok": True/False, "detail": str}
    """
    cfg = load_config()
    universe = universe or get_default_universe(cfg)
    update_feedback(trace_id, verdict, note)

    if verdict == "spot_on" and rca_payload:
        try:
            _ingest_to_runbook(trace_id, rca_payload, note, universe)
            return {"ok": True, "detail": "Feedback recorded and ingested into runbook."}
        except Exception as e:
            _queue_for_retry(trace_id, rca_payload, universe)
            return {"ok": True, "detail": f"Feedback recorded but ingestion failed (queued for retry): {e}"}

    if verdict == "incorrect" and rca_payload:
        _log_incorrect(trace_id, rca_payload, note)
        try:
            _ingest_negative(trace_id, rca_payload, note, universe)
        except Exception:
            pass
        return {"ok": True, "detail": "Feedback recorded. Incorrect RCA indexed as counter-example."}

    if verdict == "incorrect":
        _log_incorrect(trace_id, rca_payload, note)

    return {"ok": True, "detail": "Feedback recorded."}


def _ingest_to_runbook(
    trace_id: str, rca_payload: dict, note: str | None, universe: str
) -> None:
    """Normalize the RCA, persist it durably, then embed the clean version into ChromaDB."""
    from agent.normalizer import normalize_rca, persist_normalized

    cfg = load_config()
    univ_cfg = cfg.get("universes", {}).get(universe, {})
    collection_name = univ_cfg.get("feedback_runbook", {}).get(
        "collection", f"feedback_runbook_{universe}"
    )

    runbook = normalize_rca(rca_payload, trace_id, universe)
    persist_normalized(runbook)

    text = runbook.to_embedding_text()

    embedder_cfg = cfg.get("embedder", {})
    embedder_endpoint = embedder_cfg.get("endpoint")
    if not embedder_endpoint:
        raise ValueError("embedder.endpoint not configured in config.yaml")

    try:
        import requests

        embed_resp = requests.post(
            f"{embedder_endpoint}/embedding",
            json={
                "content": f"{embedder_cfg.get('document_prefix', '')} {text}",
            },
            timeout=get_timeout("embedder", cfg),
        )
        embed_resp.raise_for_status()
        embedding = embed_resp.json().get("embedding", [])

        client = get_chroma_client(cfg)
        collection = client.get_or_create_collection(collection_name)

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
                "verified_at": runbook.verified_at,
            }],
        )
    except ImportError:
        raise RuntimeError("chromadb not installed")


def _log_incorrect(trace_id: str, rca_payload: dict | None, note: str | None) -> None:
    """Log incorrect RCAs for later analysis."""
    log_dir = PROJECT_ROOT / "logs" / "feedback"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "incorrect.jsonl"

    entry = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "trace_id": trace_id,
        "note": note,
        "incident_id": rca_payload.get("incident_id") if rca_payload else None,
    }
    with open(log_file, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


def _ingest_negative(
    trace_id: str, rca_payload: dict, note: str | None, universe: str
) -> None:
    """Embed an incorrect RCA as a counter-example in a SEPARATE collection.

    Negative examples are stored in ``<collection>_negative`` so they don't
    pollute the verified-RCA collection.  The knowledge_mcp searches both
    collections when ``sources=["feedback_runbook"]`` is requested.
    """
    from agent.normalizer import normalize_rca

    cfg = load_config()
    univ_cfg = cfg.get("universes", {}).get(universe, {})
    base_collection = univ_cfg.get("feedback_runbook", {}).get(
        "collection", f"feedback_runbook_{universe}"
    )
    collection_name = f"{base_collection}_negative"

    runbook = normalize_rca(rca_payload, trace_id, universe)
    correction_note = note or "No correction details provided"
    text = (
        f"[INCORRECT RCA — DO NOT REPEAT THIS DIAGNOSIS]\n"
        f"This RCA was reviewed and marked INCORRECT by a human reviewer.\n"
        f"Reviewer note: {correction_note}\n\n"
        f"{runbook.to_embedding_text()}\n\n"
        f"If you encounter a similar failure pattern, do NOT conclude the same root cause. "
        f"Investigate further and consider alternative hypotheses."
    )

    embedder_cfg = cfg.get("embedder", {})
    embedder_endpoint = embedder_cfg.get("endpoint")
    if not embedder_endpoint:
        raise ValueError("embedder.endpoint not configured in config.yaml")

    import requests

    embed_resp = requests.post(
        f"{embedder_endpoint}/embedding",
        json={"content": f"{embedder_cfg.get('document_prefix', '')} {text}"},
        timeout=get_timeout("embedder", cfg),
    )
    embed_resp.raise_for_status()
    embedding = embed_resp.json().get("embedding", [])

    client = get_chroma_client(cfg)
    collection = client.get_or_create_collection(collection_name)

    collection.upsert(
        ids=[f"neg-{runbook.runbook_id}"],
        documents=[text],
        embeddings=[embedding] if embedding else None,
        metadatas=[{
            "source": collection_name,
            "trace_id": trace_id,
            "incident_id": runbook.incident_id,
            "job_name": runbook.job_name,
            "verdict": "incorrect",
            "universe": universe,
            "verified_at": runbook.verified_at,
            "correction_note": correction_note[:500],
        }],
    )


def _queue_for_retry(trace_id: str, rca_payload: dict, universe: str) -> None:
    """Queue a failed embedding for later retry."""
    EMBEDDING_RETRY_DIR.mkdir(parents=True, exist_ok=True)
    entry = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "trace_id": trace_id,
        "rca_payload": rca_payload,
        "universe": universe,
        "attempts": 1,
    }
    retry_file = EMBEDDING_RETRY_DIR / f"{trace_id}.json"
    retry_file.write_text(json.dumps(entry, default=str), encoding="utf-8")


def retry_failed_embeddings(max_retries: int | None = None) -> dict:
    """Retry embedding for queued items. Returns summary of results."""
    if max_retries is None:
        cfg = load_config()
        max_retries = cfg.get("feedback", {}).get("max_embedding_retries", 3)
    if not EMBEDDING_RETRY_DIR.exists():
        return {"retried": 0, "succeeded": 0, "failed": 0}

    retried = succeeded = failed = 0
    for retry_file in EMBEDDING_RETRY_DIR.glob("*.json"):
        try:
            entry = json.loads(retry_file.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue

        if entry.get("attempts", 0) >= max_retries:
            continue

        retried += 1
        try:
            _ingest_to_runbook(
                entry["trace_id"], entry["rca_payload"],
                None, entry["universe"],
            )
            retry_file.unlink()
            succeeded += 1
        except Exception:
            entry["attempts"] = entry.get("attempts", 0) + 1
            entry["last_retry"] = datetime.now(timezone.utc).isoformat()
            retry_file.write_text(json.dumps(entry, default=str), encoding="utf-8")
            failed += 1

    return {"retried": retried, "succeeded": succeeded, "failed": failed}


def get_stale_entries(
    collection_name: str,
    max_age_days: int | None = None,
) -> list[dict]:
    """Find runbook entries older than max_age_days."""
    cfg = load_config()
    if max_age_days is None:
        max_age_days = cfg.get("feedback", {}).get("stale_age_days", 90)
    try:
        client = get_chroma_client(cfg)
        collection = client.get_collection(collection_name)

        results = collection.get(include=["metadatas"])
        stale = []
        cutoff = time.time() - (max_age_days * 86400)

        for i, meta in enumerate(results.get("metadatas", [])):
            verified_at = meta.get("verified_at", "")
            try:
                entry_time = datetime.fromisoformat(verified_at).timestamp()
                if entry_time < cutoff:
                    stale.append({
                        "id": results["ids"][i],
                        "incident_id": meta.get("incident_id", ""),
                        "verified_at": verified_at,
                        "age_days": int((time.time() - entry_time) / 86400),
                    })
            except (ValueError, TypeError):
                continue

        return stale
    except Exception:
        return []


def archive_stale_entries(
    collection_name: str,
    entry_ids: list[str],
) -> dict:
    """Move stale entries to an archive collection."""
    try:
        cfg = load_config()
        client = get_chroma_client(cfg)
        source = client.get_collection(collection_name)
        archive = client.get_or_create_collection(f"{collection_name}_archive")

        entries = source.get(ids=entry_ids, include=["documents", "metadatas", "embeddings"])

        if entries["ids"]:
            archive.upsert(
                ids=entries["ids"],
                documents=entries.get("documents", []),
                metadatas=entries.get("metadatas", []),
                embeddings=entries.get("embeddings"),
            )
            source.delete(ids=entry_ids)

        return {"archived": len(entries["ids"])}
    except Exception as e:
        return {"archived": 0, "error": str(e)}
