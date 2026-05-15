"""Server-side confidence override rules.

Whatever confidence the LLM claims, this module caps it based on objective rules.
Rules and thresholds are read from config.yaml's rca.confidence_overrides section.
"""

from difflib import SequenceMatcher

from agent.config import load_config
from agent.schemas import RCAOutput


def _get_rule(overrides: list[dict], rule_name: str) -> dict | None:
    """Find an override rule by name from the config list."""
    for r in overrides:
        if r.get("rule") == rule_name:
            return r
    return None


def apply_overrides(rca: RCAOutput, audit_entry: dict, config: dict | None = None) -> RCAOutput:
    """Apply server-side confidence caps based on objective rules read from config."""
    cfg = config or load_config()
    overrides = cfg.get("rca", {}).get("confidence_overrides", [])
    applied = []
    final_conf = rca.confidence

    total_evidence = (
        len(rca.trigger_evidence)
        + len(rca.immediate_cause_evidence)
        + len(rca.root_cause_evidence)
    )

    rule = _get_rule(overrides, "evidence_count_lt_3")
    if rule:
        threshold = rule.get("threshold", 3)
        cap = rule.get("cap", 0.6)
        if total_evidence < threshold and final_conf > cap:
            applied.append({
                "rule": "evidence_count_lt_3",
                "raw": final_conf,
                "cap": cap,
                "reason": rule.get("reason", f"Only {total_evidence} evidence citations"),
            })
            final_conf = cap

    rule = _get_rule(overrides, "cause_similarity_high")
    if rule:
        jaccard_threshold = rule.get("jaccard_threshold", 0.7)
        cap = rule.get("cap", 0.5)
        sim = SequenceMatcher(None, rca.immediate_cause.lower(), rca.root_cause.lower()).ratio()
        if sim > jaccard_threshold and final_conf > cap:
            applied.append({
                "rule": "cause_similarity_high",
                "raw": final_conf,
                "cap": cap,
                "reason": rule.get("reason", f"Immediate/root cause text similarity {sim:.2f}"),
            })
            final_conf = cap

    rule = _get_rule(overrides, "no_knowledge_gaps_high_confidence")
    if rule:
        confidence_threshold = rule.get("confidence_threshold", 0.9)
        cap = rule.get("cap", 0.8)
        if rca.confidence > confidence_threshold and len(rca.knowledge_gaps) == 0 and final_conf > cap:
            applied.append({
                "rule": "no_knowledge_gaps_high_confidence",
                "raw": final_conf,
                "cap": cap,
                "reason": rule.get("reason", "High confidence with no acknowledged knowledge gaps"),
            })
            final_conf = cap

    tool_names = [t.get("name", "") for t in audit_entry.get("tool_calls", [])]

    searched_past = any(
        t.endswith("/search_past_incidents")
        or t.endswith("/search_problems")
        or t.endswith("/search_kb")
        for t in tool_names
    )
    rule = _get_rule(overrides, "no_past_incident_search")
    if rule and not searched_past:
        cap = rule.get("cap", 0.7)
        if final_conf > cap:
            applied.append({
                "rule": "no_past_incident_search",
                "raw": final_conf,
                "cap": cap,
                "reason": rule.get("reason", "Investigation did not search past incidents"),
            })
            final_conf = cap

    searched_changes = any(
        t.endswith("/search_changes") or t.endswith("/recent_commits")
        for t in tool_names
    )
    rule = _get_rule(overrides, "no_change_search")
    if rule and not searched_changes:
        cap = rule.get("cap", 0.75)
        if final_conf > cap:
            applied.append({
                "rule": "no_change_search",
                "raw": final_conf,
                "cap": cap,
                "reason": rule.get("reason", "Investigation did not check recent change records"),
            })
            final_conf = cap

    tool_calls = audit_entry.get("tool_calls", [])
    knowledge_calls_args = [
        t.get("args", "") for t in tool_calls
        if t.get("name", "").endswith("/knowledge_search")
    ]
    searched_vendor_docs = any("vendor_docs" in a for a in knowledge_calls_args)
    searched_feedback_runbook = any("feedback_runbook" in a for a in knowledge_calls_args)

    rule = _get_rule(overrides, "no_vendor_docs_search")
    if rule and not searched_vendor_docs:
        cap = rule.get("cap", 0.75)
        if final_conf > cap:
            applied.append({
                "rule": "no_vendor_docs_search",
                "raw": final_conf,
                "cap": cap,
                "reason": rule.get("reason", "Investigation did not search vendor documentation"),
            })
            final_conf = cap

    rule = _get_rule(overrides, "no_feedback_search")
    if rule and not searched_feedback_runbook:
        cap = rule.get("cap", 0.75)
        if final_conf > cap:
            applied.append({
                "rule": "no_feedback_search",
                "raw": final_conf,
                "cap": cap,
                "reason": rule.get("reason", "Investigation did not search verified RCAs"),
            })
            final_conf = cap

    rule = _get_rule(overrides, "single_hypothesis")
    if rule:
        min_hyp = rule.get("min_hypotheses", 2)
        cap = rule.get("cap", 0.7)
        hypothesis_count = len(rca.hypotheses_considered) if rca.hypotheses_considered else 0
        if hypothesis_count < min_hyp and final_conf > cap:
            applied.append({
                "rule": "single_hypothesis",
                "raw": final_conf,
                "cap": cap,
                "reason": rule.get("reason", f"Only {hypothesis_count} hypothesis considered"),
            })
            final_conf = cap

    rca.confidence = final_conf
    rca.applied_overrides = applied
    return rca
