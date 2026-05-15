"""Tests for feedback knowledge normalization."""

import json
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import pytest

from agent.normalizer import (
    normalize_rca,
    persist_normalized,
    load_normalized,
    _extract_job_name,
    _extract_error_signatures,
)
from agent.schemas import NormalizedRunbook


def _sample_rca(**overrides):
    base = {
        "incident_id": "INC0000001",
        "generated_at": "2026-05-14T03:15:00Z",
        "universe": "legacy",
        "summary": "Batch job MERGE_MAG_CATALOGUE failed due to missing input file",
        "trigger_event": "Control-M job MERGE_MAG_CATALOGUE ended NOTOK at 03:15 UTC",
        "trigger_evidence": [
            {"evidence_id": "snow-INC0000001", "source": "snow_mcp", "quote": "Job failed", "relevance": "r"}
        ],
        "immediate_cause": "Input file /data/catalogue/daily_feed.csv was not delivered",
        "immediate_cause_evidence": [
            {"evidence_id": "splunk-ps-001", "source": "splunk_mcp", "quote": "No such file", "relevance": "r"}
        ],
        "root_cause": "Upstream job EXTRACT_CATALOGUE has no output validation",
        "root_cause_evidence": [
            {"evidence_id": "bb-script-001", "source": "bitbucket_mcp", "quote": "exit code check", "relevance": "r"}
        ],
        "confidence": 0.78,
        "confidence_rationale": "Strong evidence",
        "remediation_actions": [
            {"action": "Add output validation to EXTRACT_CATALOGUE", "type": "strategic", "rationale": "Prevents silent failures"},
            {"action": "Rerun MERGE_MAG_CATALOGUE after manual file delivery", "type": "tactical", "rationale": "Immediate recovery"},
        ],
        "contributing_factors": ["No alerting on output size"],
        "knowledge_gaps": [],
        "hypotheses_considered": [
            {"hypothesis": "Disk full", "supporting_evidence": [], "refuting_evidence": [], "verdict": "rejected", "rationale": "45% used"}
        ],
    }
    base.update(overrides)
    return base


class TestNormalization:
    def test_normalize_extracts_fields(self):
        rca = _sample_rca()
        runbook = normalize_rca(rca, "trace-001", "legacy")

        assert runbook.incident_id == "INC0000001"
        assert runbook.job_name == "MERGE_MAG_CATALOGUE"
        assert runbook.date == "2026-05-14"
        assert runbook.failure_reason == "Input file /data/catalogue/daily_feed.csv was not delivered"
        assert runbook.root_cause == "Upstream job EXTRACT_CATALOGUE has no output validation"
        assert "Rerun MERGE_MAG_CATALOGUE" in runbook.resolution
        assert runbook.confidence == 0.78
        assert runbook.universe == "legacy"
        assert len(runbook.related_systems) > 0

    def test_normalize_generates_embedding_text(self):
        rca = _sample_rca()
        runbook = normalize_rca(rca, "trace-002", "legacy")
        text = runbook.to_embedding_text()

        assert "INC0000001" in text
        assert "MERGE_MAG_CATALOGUE" in text
        assert "Root Cause:" in text
        assert "Resolution:" in text
        assert "0.78" in text

    def test_persist_and_load(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir)
            rca = _sample_rca()
            runbook = normalize_rca(rca, "trace-003", "legacy")

            path = persist_normalized(runbook, base_dir)
            assert path.exists()

            loaded = load_normalized("legacy", base_dir)
            assert len(loaded) == 1
            assert loaded[0].incident_id == "INC0000001"
            assert loaded[0].trace_id == "trace-003"

    def test_persist_appends(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir)
            for i in range(3):
                rca = _sample_rca(incident_id=f"INC000000{i}")
                runbook = normalize_rca(rca, f"trace-{i}", "legacy")
                persist_normalized(runbook, base_dir)

            loaded = load_normalized("legacy", base_dir)
            assert len(loaded) == 3

    def test_extract_job_name_from_trigger(self):
        assert _extract_job_name({"trigger_event": "job MYAPP_DAILY ended NOTOK"}) == "MYAPP_DAILY"

    def test_extract_job_name_from_summary(self):
        assert _extract_job_name({"trigger_event": "", "summary": "Process data_loader crashed"}) == "data_loader"

    def test_extract_job_name_missing(self):
        assert _extract_job_name({"trigger_event": "Something went wrong"}) == ""

    def test_error_signatures_extracted(self):
        rca = _sample_rca()
        rca["trigger_evidence"][0]["quote"] = "ORA-12154: TNS:could not resolve"
        sigs = _extract_error_signatures(rca)
        assert any("ORA-12154" in s for s in sigs)

    def test_schema_validates(self):
        runbook = NormalizedRunbook(
            runbook_id="fb-test",
            trace_id="test",
            incident_id="INC0000001",
            date="2026-05-14",
            confidence=0.8,
        )
        assert runbook.runbook_id == "fb-test"
        assert runbook.to_embedding_text().startswith("Incident: INC0000001")
