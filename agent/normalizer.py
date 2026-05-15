"""Normalize raw RCA payloads into structured NormalizedRunbook records."""

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from agent.config import get_default_universe, load_config
from agent.schemas import NormalizedRunbook


def normalize_rca(
    rca: dict,
    trace_id: str,
    universe: str = "",
    verified_at: str | None = None,
) -> NormalizedRunbook:
    """Extract structured fields from a raw RCA payload."""
    universe = universe or get_default_universe()

    incident_id = rca.get("incident_id", "")
    generated_at = rca.get("generated_at", "")
    if isinstance(generated_at, str) and generated_at:
        date = generated_at[:10]
    else:
        date = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    job_name = _extract_job_name(rca)
    failure_reason = rca.get("immediate_cause", "")
    root_cause = rca.get("root_cause", "")
    resolution = _extract_resolution(rca)
    related_systems = _extract_related_systems(rca)
    error_signatures = _extract_error_signatures(rca)

    return NormalizedRunbook(
        runbook_id=f"fb-{trace_id}",
        trace_id=trace_id,
        incident_id=incident_id,
        job_name=job_name,
        date=date,
        failure_reason=failure_reason,
        resolution=resolution,
        root_cause=root_cause,
        related_systems=related_systems,
        error_signatures=error_signatures,
        confidence=rca.get("confidence", 0.0),
        universe=universe,
        verified_at=verified_at or datetime.now(timezone.utc).isoformat(),
        source_summary=rca.get("summary", ""),
    )


def persist_normalized(runbook: NormalizedRunbook, base_dir: Path | None = None) -> Path:
    """Write a normalized runbook to durable JSONL storage. Returns the file path."""
    if base_dir is None:
        cfg = load_config()
        persist_dir = cfg.get("vector_store", {}).get("persist_dir")
        if not persist_dir:
            raise ValueError("vector_store.persist_dir not configured in config.yaml")
        base_dir = Path(persist_dir) / "normalized_runbooks"

    out_dir = base_dir / runbook.universe
    out_dir.mkdir(parents=True, exist_ok=True)

    out_file = out_dir / "runbooks.jsonl"
    with open(out_file, "a", encoding="utf-8") as f:
        f.write(runbook.model_dump_json() + "\n")
    return out_file


def load_normalized(universe: str, base_dir: Path | None = None) -> list[NormalizedRunbook]:
    """Load all normalized runbooks for a universe."""
    if base_dir is None:
        cfg = load_config()
        persist_dir = cfg.get("vector_store", {}).get("persist_dir")
        if not persist_dir:
            raise ValueError("vector_store.persist_dir not configured in config.yaml")
        base_dir = Path(persist_dir) / "normalized_runbooks"

    runbook_file = base_dir / universe / "runbooks.jsonl"
    if not runbook_file.exists():
        return []

    runbooks = []
    for line in runbook_file.read_text(encoding="utf-8").splitlines():
        if line.strip():
            runbooks.append(NormalizedRunbook.model_validate_json(line))
    return runbooks


def _extract_job_name(rca: dict) -> str:
    """Try to extract a job/process name from trigger or summary."""
    trigger = rca.get("trigger_event", "")
    summary = rca.get("summary", "")

    for text in [trigger, summary]:
        match = re.search(r"(?:job|process|task|service)\s+(\S+)", text, re.IGNORECASE)
        if match:
            return match.group(1).strip(".,;:'\"")

    return ""


def _extract_resolution(rca: dict) -> str:
    """Get the first tactical remediation action as the resolution."""
    for action in rca.get("remediation_actions", []):
        if isinstance(action, dict) and action.get("type") == "tactical":
            return action.get("action", "")
    actions = rca.get("remediation_actions", [])
    if actions:
        a = actions[0]
        return a.get("action", str(a)) if isinstance(a, dict) else str(a)
    return ""


def _extract_related_systems(rca: dict) -> list[str]:
    """Extract system/service names from evidence sources."""
    systems: set[str] = set()
    for field in ["trigger_evidence", "immediate_cause_evidence", "root_cause_evidence"]:
        for ev in rca.get(field, []):
            if isinstance(ev, dict):
                source = ev.get("source", "")
                if source:
                    systems.add(source)
    for factor in rca.get("contributing_factors", []):
        if isinstance(factor, str) and len(factor) < 100:
            systems.add(factor)
    return sorted(systems)


def _extract_error_signatures(rca: dict) -> list[str]:
    """Extract error codes/patterns from evidence quotes."""
    signatures: set[str] = set()
    error_patterns = [
        re.compile(r"(ORA-\d+)"),
        re.compile(r"(java\.lang\.\w+Exception)"),
        re.compile(r"(ERROR|FATAL|CRITICAL)\s*[:\-]\s*(.{10,60})", re.IGNORECASE),
        re.compile(r"(exit\s+code\s+\d+)", re.IGNORECASE),
        re.compile(r"(NOTOK|ABEND|RC=\d+)", re.IGNORECASE),
        re.compile(r"(errno\s*=?\s*\d+)", re.IGNORECASE),
    ]

    for field in ["trigger_evidence", "immediate_cause_evidence", "root_cause_evidence"]:
        for ev in rca.get(field, []):
            if isinstance(ev, dict):
                quote = ev.get("quote", "")
                for pattern in error_patterns:
                    for m in pattern.finditer(quote):
                        sig = m.group(0).strip()
                        if len(sig) > 5:
                            signatures.add(sig)

    return sorted(signatures)[:10]
