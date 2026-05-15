"""JSONL audit log writer with PII scrubbing and log rotation."""

import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from agent.config import load_config

LOG_RETENTION_DAYS = 14

_pii_patterns: list[re.Pattern] | None = None


def _get_pii_patterns() -> list[re.Pattern]:
    global _pii_patterns
    if _pii_patterns is not None:
        return _pii_patterns
    cfg = load_config()
    raw = cfg.get("audit", {}).get("pii_scrub_patterns", [])
    _pii_patterns = [re.compile(p) for p in raw]
    return _pii_patterns


def scrub_pii(text: str) -> str:
    """Replace PII matches with [REDACTED]."""
    for pat in _get_pii_patterns():
        text = pat.sub("[REDACTED]", text)
    return text


def _audit_dir() -> Path:
    cfg = load_config()
    audit_cfg = cfg.get("audit", {})
    if "directory" not in audit_cfg:
        raise ValueError("audit.directory not configured in config.yaml")
    d = Path(audit_cfg["directory"])
    d.mkdir(parents=True, exist_ok=True)
    return d


def _audit_file() -> Path:
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return _audit_dir() / f"{today}.jsonl"


def generate_trace_id() -> str:
    return str(uuid4())


def start_entry(
    trace_id: str,
    incident_id: str,
    universe: str,
    skills_loaded: list[str],
) -> dict:
    return {
        "ts": datetime.now(timezone.utc).isoformat(),
        "trace_id": trace_id,
        "incident_id": incident_id,
        "universe": universe,
        "skills_loaded": skills_loaded,
        "tool_calls": [],
        "tokens": {"prompt": 0, "completion": 0, "total": 0},
        "rca_output": None,
        "confidence_raw": None,
        "confidence_final": None,
        "confidence_overrides": [],
        "duration_sec": None,
        "user_feedback": None,
        "post_to_snow": None,
    }


def add_tool_call(
    entry: dict,
    name: str,
    args: dict,
    duration_ms: int,
    ok: bool,
) -> None:
    entry["tool_calls"].append({
        "name": name,
        "args": scrub_pii(json.dumps(args, default=str)),
        "duration_ms": duration_ms,
        "ok": ok,
    })


def complete_entry(
    entry: dict,
    rca_output: dict | None,
    confidence_raw: float | None,
    confidence_final: float | None,
    overrides: list[dict],
    tokens: dict,
    duration_sec: float,
) -> None:
    entry["rca_output"] = rca_output
    entry["confidence_raw"] = confidence_raw
    entry["confidence_final"] = confidence_final
    entry["confidence_overrides"] = overrides
    entry["tokens"] = tokens
    entry["duration_sec"] = duration_sec
    write_entry(entry)


def write_entry(entry: dict) -> None:
    """Append a single audit entry to today's JSONL file."""
    line = scrub_pii(json.dumps(entry, default=str))
    with open(_audit_file(), "a", encoding="utf-8") as f:
        f.write(line + "\n")
    _rotate_old_logs()


_last_rotation_check: str | None = None


def _rotate_old_logs() -> None:
    """Delete audit log files older than LOG_RETENTION_DAYS. Runs at most once per day."""
    global _last_rotation_check
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if _last_rotation_check == today:
        return
    _last_rotation_check = today

    cfg = load_config()
    retention = cfg.get("audit", {}).get("retention_days", LOG_RETENTION_DAYS)
    cutoff = datetime.now(timezone.utc) - timedelta(days=retention)
    cutoff_str = cutoff.strftime("%Y-%m-%d")

    audit_dir = _audit_dir()
    for log_file in audit_dir.glob("*.jsonl"):
        # File names are YYYY-MM-DD.jsonl
        date_part = log_file.stem
        if date_part < cutoff_str:
            try:
                log_file.unlink()
            except OSError:
                pass


def update_feedback(trace_id: str, verdict: str, note: str | None = None) -> bool:
    """Update an existing audit entry with user feedback."""
    return _update_entry(trace_id, "user_feedback", {
        "ts": datetime.now(timezone.utc).isoformat(),
        "verdict": verdict,
        "note": note,
    })


def update_post_to_snow(
    trace_id: str,
    reviewer_name: str,
    ownership_ack: bool,
    post_as: str,
    record_id: str,
) -> bool:
    """Update an existing audit entry with post-to-SNOW info."""
    return _update_entry(trace_id, "post_to_snow", {
        "posted_at": datetime.now(timezone.utc).isoformat(),
        "reviewer_name": reviewer_name,
        "ownership_ack": ownership_ack,
        "post_as": post_as,
        "snow_record_id": record_id,
    })


def _lock_file(f, exclusive: bool = True) -> None:
    """Acquire a file lock (cross-platform)."""
    if sys.platform == "win32":
        import msvcrt
        msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
    else:
        import fcntl
        fcntl.flock(f, fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)


def _unlock_file(f) -> None:
    """Release a file lock (cross-platform)."""
    if sys.platform == "win32":
        import msvcrt
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
    else:
        import fcntl
        fcntl.flock(f, fcntl.LOCK_UN)


def _update_entry(trace_id: str, field: str, value: dict) -> bool:
    """Find and update an entry in today's audit file by trace_id.

    Uses file locking to prevent concurrent read-modify-write races.
    """
    fp = _audit_file()
    if not fp.exists():
        return False

    with open(fp, "r+", encoding="utf-8") as f:
        _lock_file(f)
        try:
            lines = f.read().splitlines()
            updated = False
            new_lines = []
            for line in lines:
                try:
                    entry = json.loads(line)
                    if entry.get("trace_id") == trace_id:
                        entry[field] = value
                        line = scrub_pii(json.dumps(entry, default=str))
                        updated = True
                except json.JSONDecodeError:
                    pass
                new_lines.append(line)

            if updated:
                f.seek(0)
                f.truncate()
                f.write("\n".join(new_lines) + "\n")
        finally:
            _unlock_file(f)
    return updated
