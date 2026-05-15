"""Python HTTP client for the Node orchestrator."""

import json
from typing import Generator

import httpx

from agent.config import get_default_universe, get_timeout, load_config


def _base_url() -> str:
    cfg = load_config()
    orch = cfg.get("orchestrator", {})
    host = orch.get("host", "127.0.0.1")
    port = orch.get("port", 3100)
    return f"http://{host}:{port}"


def health_check() -> dict:
    r = httpx.get(f"{_base_url()}/health", timeout=get_timeout("health_check"))
    return r.json()


def get_preflight() -> dict:
    r = httpx.get(f"{_base_url()}/preflight", timeout=get_timeout("http_default"))
    return r.json()


def get_skills() -> list[dict]:
    r = httpx.get(f"{_base_url()}/skills", timeout=get_timeout("http_default"))
    return r.json()


def _sse_stream(
    method: str,
    endpoint: str,
    payload: dict,
) -> Generator[tuple[str, dict], None, None]:
    """Shared SSE stream parser. Yields (event_name, data_dict) tuples."""
    with httpx.Client(timeout=httpx.Timeout(get_timeout("investigation_stream"), connect=10)) as client:
        with client.stream(method, f"{_base_url()}{endpoint}", json=payload) as response:
            buffer = ""
            current_event = "message"
            for chunk in response.iter_text():
                buffer += chunk
                while "\n\n" in buffer:
                    block, buffer = buffer.split("\n\n", 1)
                    for line in block.split("\n"):
                        if line.startswith("event: "):
                            current_event = line[7:].strip()
                        elif line.startswith("data: "):
                            try:
                                data = json.loads(line[6:])
                                yield current_event, data
                            except json.JSONDecodeError:
                                yield current_event, {"raw": line[6:]}
                    current_event = "message"


def analyze_stream(
    incident_id: str,
    skills: list[str],
    universe: str = "",
) -> Generator[tuple[str, dict], None, None]:
    """Stream SSE events from /analyze. Yields (event_name, data_dict) tuples."""
    if not universe:
        universe = get_default_universe()
    yield from _sse_stream(
        "POST", "/analyze",
        {"incident_id": incident_id, "skills": skills, "universe": universe},
    )


def ask_stream(
    question: str,
    universe: str = "",
    intent: str = "general",
    skills: list[str] | None = None,
) -> Generator[tuple[str, dict], None, None]:
    """Stream SSE events from /ask for general (non-incident) questions."""
    if not universe:
        universe = get_default_universe()
    payload: dict = {"question": question, "universe": universe, "intent": intent}
    if skills:
        payload["skills"] = skills
    yield from _sse_stream("POST", "/ask", payload)


def post_feedback(
    trace_id: str,
    verdict: str,
    note: str | None = None,
    universe: str = "",
    rca_payload: dict | None = None,
) -> dict:
    if not universe:
        universe = get_default_universe()
    payload: dict = {"trace_id": trace_id, "verdict": verdict, "note": note, "universe": universe}
    if rca_payload is not None:
        payload["rca_payload"] = rca_payload
    r = httpx.post(
        f"{_base_url()}/feedback",
        json=payload,
        timeout=get_timeout("http_default"),
    )
    return r.json()


def post_rca(
    incident_id: str,
    rca_payload: dict,
    reviewer_name: str,
    ownership_acknowledged: bool,
    post_as: str,
    trace_id: str,
) -> dict:
    r = httpx.post(
        f"{_base_url()}/post-rca",
        json={
            "incident_id": incident_id,
            "rca_payload": rca_payload,
            "reviewer_name": reviewer_name,
            "ownership_acknowledged": ownership_acknowledged,
            "post_as": post_as,
            "trace_id": trace_id,
        },
        timeout=get_timeout("http_default"),
    )
    return r.json()
