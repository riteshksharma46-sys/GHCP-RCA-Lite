"""Authorized post-to-ServiceNow handler.

Enforces named human ownership before any RCA can be posted.
"""

from agent.config import get_project_version, load_config


class PostValidationError(Exception):
    pass


def validate_post_request(
    rca_payload: dict,
    reviewer_name: str,
    ownership_acknowledged: bool,
    config: dict | None = None,
) -> None:
    """Validate that all post requirements are met. Raises PostValidationError if not."""
    cfg = config or load_config()
    post_cfg = cfg.get("post_to_snow", {})

    if post_cfg.get("require_ownership_acknowledgment", True) and not ownership_acknowledged:
        raise PostValidationError("Ownership acknowledgment required.")

    if post_cfg.get("require_name", True) and (not reviewer_name or len(reviewer_name.strip()) < 2):
        raise PostValidationError("Reviewer name required (minimum 2 characters).")

    min_conf = post_cfg.get("min_confidence", 0.7)
    confidence = rca_payload.get("confidence", 0)
    if confidence < min_conf:
        raise PostValidationError(
            f"Confidence {confidence:.2f} is below threshold ({min_conf}). "
            "Post is disabled for low-confidence RCAs."
        )


def render_disclosure(
    rca_payload: dict,
    reviewer_name: str,
    config: dict | None = None,
) -> str:
    """Render the disclosure block prepended to SNOW work notes."""
    cfg = config or load_config()
    template = cfg.get("post_to_snow", {}).get("disclosure_template", "")

    return template.format(
        reviewer_name=reviewer_name,
        confidence=f"{rca_payload.get('confidence', 0):.2f}",
        skills_loaded=", ".join(rca_payload.get("skills_loaded", [])),
        tool_version=get_project_version(),
        generated_at=rca_payload.get("generated_at", "unknown"),
    )


def render_rca_as_text(rca: dict) -> str:
    """Render an RCA payload as plain text for SNOW work notes."""
    lines = []
    lines.append(f"Summary: {rca.get('summary', '')}")
    lines.append("")
    lines.append(f"Trigger Event: {rca.get('trigger_event', '')}")
    lines.append(f"Immediate Cause: {rca.get('immediate_cause', '')}")
    lines.append(f"Root Cause: {rca.get('root_cause', '')}")
    lines.append("")

    factors = rca.get("contributing_factors", [])
    if factors:
        lines.append("Contributing Factors:")
        for f in factors:
            lines.append(f"  - {f}")
        lines.append("")

    actions = rca.get("remediation_actions", [])
    if actions:
        lines.append("Remediation Actions:")
        for a in actions:
            act = a if isinstance(a, dict) else {"action": str(a)}
            lines.append(f"  [{act.get('type', 'tactical')}] {act.get('action', '')}")
        lines.append("")

    gaps = rca.get("knowledge_gaps", [])
    if gaps:
        lines.append("Knowledge Gaps:")
        for g in gaps:
            lines.append(f"  - {g}")
        lines.append("")

    lines.append(f"Confidence: {rca.get('confidence', 0):.2f}")
    lines.append(f"Confidence Rationale: {rca.get('confidence_rationale', '')}")

    return "\n".join(lines)
