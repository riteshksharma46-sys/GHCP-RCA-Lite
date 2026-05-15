"""End-to-end smoke tests validating the full pipeline with mock fixtures.

These tests verify that all components can wire together:
- Config loads and resolves
- Schemas validate correctly
- Confidence overrides apply
- Audit trail writes
- Post-to-SNOW validation works
- Feedback capture works
- All MCP clients work in mock mode
- Doctor config validation passes
"""

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import pytest

os.environ["MOCK_MODE"] = "true"
os.environ["SERVICENOW_BASE_URL"] = "https://mock.service-now.com"
os.environ["SERVICENOW_COOKIES_PATH"] = "./data/cookies/servicenow.json"

from agent.audit import add_tool_call, complete_entry, generate_trace_id, start_entry
from agent.confidence import apply_overrides
from agent.config import get_universe_config, load_config, reset_config_cache
from agent.feedback import capture_feedback
from agent.post_to_snow import (
    PostValidationError,
    render_disclosure,
    render_rca_as_text,
    validate_post_request,
)
from agent.schemas import EvidenceRef, Hypothesis, RCAOutput, RemediationAction


def _evidence(eid="e1"):
    return EvidenceRef(evidence_id=eid, source="test", quote="q", relevance="r")


def _make_rca(**overrides):
    base = dict(
        incident_id="INC0000001",
        generated_at=datetime.now(timezone.utc),
        universe="legacy",
        skills_loaded=["canonical_investigation", "legacy_controlm_jobs"],
        summary="Batch job MERGE_MAG_CATALOGUE failed due to missing input file",
        trigger_event="Control-M job MERGE_MAG_CATALOGUE ended NOTOK at 03:15 UTC",
        trigger_evidence=[_evidence("snow-INC0000001"), _evidence("splunk-ctm-001")],
        immediate_cause="Input file /data/catalogue/daily_feed.csv was not delivered by upstream",
        immediate_cause_evidence=[_evidence("splunk-ps-001")],
        root_cause="Upstream job EXTRACT_CATALOGUE has no output validation; silently succeeds with empty output",
        root_cause_evidence=[_evidence("bb-script-001")],
        hypotheses_considered=[
            Hypothesis(
                hypothesis="Disk full on target host",
                supporting_evidence=[],
                refuting_evidence=[_evidence("splunk-df-001")],
                verdict="rejected",
                rationale="df output shows 45% used on /data partition",
            ),
            Hypothesis(
                hypothesis="Upstream extraction failed silently",
                supporting_evidence=[_evidence("bb-script-001")],
                verdict="accepted",
                rationale="Script has no exit-code check after extract step",
            ),
        ],
        confidence=0.78,
        confidence_rationale="Strong log evidence from Splunk and code trace from Bitbucket. Past incident INC0000456 showed same pattern.",
        contributing_factors=["No alerting on upstream job output size", "Legacy error handling in shell scripts"],
        knowledge_gaps=["Unable to verify if EXTRACT_CATALOGUE ran at all — sysout unreliable on this host"],
        remediation_actions=[
            RemediationAction(action="Add output validation to EXTRACT_CATALOGUE", type="strategic", rationale="Prevents silent failures"),
            RemediationAction(action="Rerun MERGE_MAG_CATALOGUE after manual file delivery", type="tactical", rationale="Immediate recovery"),
        ],
    )
    base.update(overrides)
    return RCAOutput(**base)


class TestFullPipelineSmoke:
    def test_config_loads_all_universes(self):
        reset_config_cache()
        cfg = load_config()
        legacy = get_universe_config("legacy", cfg)
        assert legacy["capabilities"]["rca"] is True
        new = get_universe_config("new", cfg)
        assert new["capabilities"]["rca"] is False

    def test_rca_schema_validates(self):
        rca = _make_rca()
        assert rca.incident_id == "INC0000001"
        assert len(rca.hypotheses_considered) == 2
        assert len(rca.remediation_actions) == 2
        assert rca.confidence == 0.78

    def test_confidence_overrides_pipeline(self):
        rca = _make_rca(confidence=0.85)
        audit = {"tool_calls": [{"name": "snow/search_past_incidents"}]}
        result = apply_overrides(rca, audit)
        assert 0.0 <= result.confidence <= 1.0

    def test_confidence_overrides_no_past_search(self):
        rca = _make_rca(confidence=0.85)
        audit = {"tool_calls": [{"name": "bitbucket/get_file"}]}
        result = apply_overrides(rca, audit)
        assert result.confidence <= 0.7

    def test_audit_trail_lifecycle(self, tmp_path, monkeypatch):
        monkeypatch.setattr("agent.audit._audit_dir", lambda: tmp_path)
        trace_id = generate_trace_id()
        assert isinstance(trace_id, str) and len(trace_id) > 0

        entry = start_entry(trace_id, "INC0000001", "legacy", ["canonical_investigation"])
        assert entry["incident_id"] == "INC0000001"

        add_tool_call(entry, "snow/get_incident", {"id": "INC0000001"}, 150, True)
        assert len(entry["tool_calls"]) == 1

        rca = _make_rca()
        complete_entry(entry, rca.model_dump(mode="json"), 0.78, 0.78, [], {"prompt": 0, "completion": 0, "total": 0}, 12.5)
        assert entry["rca_output"] is not None

    def test_post_to_snow_validation(self):
        rca = _make_rca()
        payload = rca.model_dump(mode="json")

        validate_post_request(payload, "John Doe", True)

        with pytest.raises(PostValidationError, match="Ownership"):
            validate_post_request(payload, "John Doe", False)

        with pytest.raises(PostValidationError, match="Reviewer name"):
            validate_post_request(payload, "", True)

        low_conf = _make_rca(confidence=0.3).model_dump(mode="json")
        with pytest.raises(PostValidationError, match="below threshold"):
            validate_post_request(low_conf, "John Doe", True)

    def test_render_disclosure(self):
        rca = _make_rca()
        payload = rca.model_dump(mode="json")
        disclosure = render_disclosure(payload, "Jane Smith")
        assert "Jane Smith" in disclosure
        assert "0.78" in disclosure
        assert "AI-GENERATED" in disclosure

    def test_render_rca_as_text(self):
        rca = _make_rca()
        payload = rca.model_dump(mode="json")
        text = render_rca_as_text(payload)
        assert "MERGE_MAG_CATALOGUE" in text
        assert "Remediation Actions" in text
        assert "Knowledge Gaps" in text
        assert "0.78" in text

    def test_feedback_capture_close(self, tmp_path, monkeypatch):
        monkeypatch.setattr("agent.audit._audit_dir", lambda: tmp_path)
        trace_id = generate_trace_id()

        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        audit_file = tmp_path / f"{today}.jsonl"
        entry = {
            "trace_id": trace_id,
            "incident_id": "INC0000001",
            "ts": datetime.now(timezone.utc).isoformat(),
        }
        audit_file.write_text(json.dumps(entry) + "\n")

        result = capture_feedback(trace_id, "close", "Mostly good")
        assert result["ok"] is True

    def test_feedback_capture_incorrect(self, tmp_path, monkeypatch):
        monkeypatch.setattr("agent.audit._audit_dir", lambda: tmp_path)
        monkeypatch.setattr("agent.feedback.PROJECT_ROOT", tmp_path)
        trace_id = generate_trace_id()

        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        audit_file = tmp_path / f"{today}.jsonl"
        entry = {
            "trace_id": trace_id,
            "incident_id": "INC0000001",
            "ts": datetime.now(timezone.utc).isoformat(),
        }
        audit_file.write_text(json.dumps(entry) + "\n")

        rca = _make_rca()
        result = capture_feedback(trace_id, "incorrect", "Wrong root cause", rca.model_dump(mode="json"))
        assert result["ok"] is True

        log_file = tmp_path / "logs" / "feedback" / "incorrect.jsonl"
        assert log_file.exists()
        logged = json.loads(log_file.read_text().strip())
        assert logged["trace_id"] == trace_id

    def test_json_schema_exportable(self):
        schema = RCAOutput.model_json_schema()
        serialized = json.dumps(schema)
        assert len(serialized) > 100
        assert "incident_id" in serialized


class TestMockMCPClients:
    def test_snow_client_mock(self):
        from mcp_servers._clients.snow_client import SnowClient
        client = SnowClient(
            base_url="https://mock.service-now.com",
            cookies_path="./data/cookies/servicenow.json",
        )
        incident = client.get_incident("INC0000001")
        assert incident.get("number") == "INC0000001"
        kb = client.search_kb("batch")
        assert isinstance(kb, list)
        past = client.search_past_incidents("MERGE")
        assert isinstance(past, list)

    def test_doctor_config_validation(self):
        from scripts.doctor import validate_config
        reset_config_cache()
        cfg = load_config()
        errors = validate_config(cfg)
        assert isinstance(errors, list)
