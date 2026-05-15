"""Tests for Pydantic RCA schemas."""

import pytest
from datetime import datetime
from pydantic import ValidationError

from agent.schemas import RCAOutput, EvidenceRef, Hypothesis, RemediationAction


def _make_evidence(eid="snow-INC0000001", source="snow_mcp"):
    return EvidenceRef(
        evidence_id=eid, source=source, quote="test quote", relevance="test relevance"
    )


def _make_hypothesis():
    return Hypothesis(
        hypothesis="test hypothesis",
        supporting_evidence=[_make_evidence()],
        refuting_evidence=[],
        verdict="accepted",
        rationale="test rationale",
    )


def _make_remediation():
    return RemediationAction(
        action="Restart the service", type="tactical", rationale="Quick fix"
    )


def _make_valid_rca(**overrides):
    base = {
        "incident_id": "INC0000001",
        "generated_at": datetime.utcnow(),
        "universe": "legacy",
        "skills_loaded": ["canonical_investigation"],
        "summary": "Test summary",
        "trigger_event": "Job failed with exit code 1",
        "trigger_evidence": [_make_evidence()],
        "immediate_cause": "Input file was missing",
        "immediate_cause_evidence": [_make_evidence("splunk-evt-001", "splunk_mcp")],
        "root_cause": "Upstream job does not validate output",
        "root_cause_evidence": [_make_evidence("bb-file-001", "bitbucket_mcp")],
        "hypotheses_considered": [_make_hypothesis()],
        "confidence": 0.75,
        "confidence_rationale": "Strong log evidence, verified with past incidents",
        "remediation_actions": [_make_remediation()],
    }
    base.update(overrides)
    return base


def test_valid_rca_output():
    rca = RCAOutput(**_make_valid_rca())
    assert rca.incident_id == "INC0000001"
    assert rca.confidence == 0.75
    assert len(rca.trigger_evidence) == 1


def test_missing_required_field():
    data = _make_valid_rca()
    del data["summary"]
    with pytest.raises(ValidationError):
        RCAOutput(**data)


def test_empty_trigger_evidence_rejected():
    with pytest.raises(ValidationError):
        RCAOutput(**_make_valid_rca(trigger_evidence=[]))


def test_confidence_out_of_range():
    with pytest.raises(ValidationError):
        RCAOutput(**_make_valid_rca(confidence=1.5))

    with pytest.raises(ValidationError):
        RCAOutput(**_make_valid_rca(confidence=-0.1))


def test_empty_evidence_id_rejected():
    bad_evidence = EvidenceRef(evidence_id="", source="snow_mcp", quote="q", relevance="r")
    with pytest.raises(ValidationError):
        RCAOutput(**_make_valid_rca(trigger_evidence=[bad_evidence]))


def test_no_remediation_rejected():
    with pytest.raises(ValidationError):
        RCAOutput(**_make_valid_rca(remediation_actions=[]))


def test_json_schema_generation():
    schema = RCAOutput.model_json_schema()
    assert "properties" in schema
    assert "incident_id" in schema["properties"]
    assert "confidence" in schema["properties"]
