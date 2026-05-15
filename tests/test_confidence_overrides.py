"""Tests for confidence override rules."""

from datetime import datetime

from agent.confidence import apply_overrides
from agent.schemas import EvidenceRef, Hypothesis, RCAOutput, RemediationAction


def _evidence(eid="e1"):
    return EvidenceRef(evidence_id=eid, source="test", quote="q", relevance="r")


def _make_rca(**overrides):
    base = dict(
        incident_id="INC0000001",
        generated_at=datetime.utcnow(),
        universe="legacy",
        skills_loaded=["canonical_investigation"],
        summary="Test",
        trigger_event="Job failed",
        trigger_evidence=[_evidence("t1")],
        immediate_cause="Input missing",
        immediate_cause_evidence=[_evidence("i1")],
        root_cause="No validation in upstream",
        root_cause_evidence=[_evidence("r1")],
        hypotheses_considered=[
            Hypothesis(
                hypothesis="h1",
                supporting_evidence=[_evidence()],
                verdict="accepted",
                rationale="r",
            ),
            Hypothesis(
                hypothesis="h2",
                supporting_evidence=[],
                refuting_evidence=[_evidence()],
                verdict="rejected",
                rationale="ruled out",
            ),
        ],
        confidence=0.85,
        confidence_rationale="Strong evidence",
        remediation_actions=[
            RemediationAction(action="Fix it", type="tactical", rationale="Quick")
        ],
    )
    base.update(overrides)
    return RCAOutput(**base)


def _full_audit():
    """Audit entry with all mandatory tool calls so no override fires from missing tools."""
    return {"tool_calls": [
        {"name": "snow/search_past_incidents"},
        {"name": "snow/search_changes"},
        {"name": "knowledge/knowledge_search", "args": '{"sources": ["vendor_docs"]}'},
        {"name": "knowledge/knowledge_search", "args": '{"sources": ["feedback_runbook"]}'},
    ]}


def test_evidence_count_lt_3_caps():
    rca = _make_rca(confidence=0.85)
    rca.immediate_cause_evidence = []
    result = apply_overrides(rca, _full_audit())
    assert result.confidence == 0.6
    assert any(o["rule"] == "evidence_count_lt_3" for o in result.applied_overrides)


def test_evidence_count_gte_3_no_cap():
    rca = _make_rca(
        confidence=0.85,
        trigger_evidence=[_evidence("t1"), _evidence("t2")],
        immediate_cause_evidence=[_evidence("i1")],
    )
    result = apply_overrides(rca, _full_audit())
    assert result.confidence == 0.85


def test_cause_similarity_high_caps():
    rca = _make_rca(
        confidence=0.85,
        immediate_cause="the database connection timed out",
        root_cause="the database connection timed out due to pool exhaustion",
        trigger_evidence=[_evidence("t1"), _evidence("t2")],
        immediate_cause_evidence=[_evidence("i1")],
    )
    result = apply_overrides(rca, _full_audit())
    assert result.confidence <= 0.5
    assert any(o["rule"] == "cause_similarity_high" for o in result.applied_overrides)


def test_no_knowledge_gaps_high_confidence_caps():
    rca = _make_rca(
        confidence=0.95,
        knowledge_gaps=[],
        trigger_evidence=[_evidence("t1"), _evidence("t2")],
        immediate_cause_evidence=[_evidence("i1")],
    )
    result = apply_overrides(rca, _full_audit())
    assert result.confidence <= 0.8


def test_no_past_incident_search_caps():
    rca = _make_rca(
        confidence=0.85,
        trigger_evidence=[_evidence("t1"), _evidence("t2")],
        immediate_cause_evidence=[_evidence("i1")],
    )
    audit = {"tool_calls": [{"name": "bitbucket/get_file"}]}
    result = apply_overrides(rca, audit)
    assert result.confidence <= 0.7
    assert any(o["rule"] == "no_past_incident_search" for o in result.applied_overrides)


def test_no_change_search_caps():
    rca = _make_rca(
        confidence=0.85,
        trigger_evidence=[_evidence("t1"), _evidence("t2")],
        immediate_cause_evidence=[_evidence("i1")],
    )
    audit = {"tool_calls": [
        {"name": "snow/search_past_incidents"},
        {"name": "knowledge/knowledge_search", "args": '{"sources": ["vendor_docs"]}'},
        {"name": "knowledge/knowledge_search", "args": '{"sources": ["feedback_runbook"]}'},
    ]}
    result = apply_overrides(rca, audit)
    assert result.confidence <= 0.75
    assert any(o["rule"] == "no_change_search" for o in result.applied_overrides)


def test_no_vendor_docs_search_caps():
    """knowledge_search with only feedback_runbook should still cap for missing vendor_docs."""
    rca = _make_rca(
        confidence=0.85,
        trigger_evidence=[_evidence("t1"), _evidence("t2")],
        immediate_cause_evidence=[_evidence("i1")],
    )
    audit = {"tool_calls": [
        {"name": "snow/search_past_incidents"},
        {"name": "snow/search_changes"},
        {"name": "knowledge/knowledge_search", "args": '{"sources": ["feedback_runbook"]}'},
    ]}
    result = apply_overrides(rca, audit)
    assert result.confidence <= 0.75
    assert any(o["rule"] == "no_vendor_docs_search" for o in result.applied_overrides)
    assert not any(o["rule"] == "no_feedback_search" for o in result.applied_overrides)


def test_single_hypothesis_caps():
    rca = _make_rca(
        confidence=0.85,
        trigger_evidence=[_evidence("t1"), _evidence("t2")],
        immediate_cause_evidence=[_evidence("i1")],
        hypotheses_considered=[
            Hypothesis(
                hypothesis="only one",
                supporting_evidence=[_evidence()],
                verdict="accepted",
                rationale="r",
            )
        ],
    )
    result = apply_overrides(rca, _full_audit())
    assert result.confidence <= 0.7
    assert any(o["rule"] == "single_hypothesis" for o in result.applied_overrides)


def test_low_confidence_not_capped_further():
    rca = _make_rca(confidence=0.3)
    audit = {"tool_calls": []}
    result = apply_overrides(rca, audit)
    assert result.confidence == 0.3
    assert len(result.applied_overrides) == 0
