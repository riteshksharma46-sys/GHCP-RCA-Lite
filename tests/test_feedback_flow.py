"""Tests for the feedback capture and runbook ingestion flow."""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.audit import generate_trace_id, start_entry, write_entry, update_feedback, _audit_file, _audit_dir
from agent.feedback import capture_feedback


@pytest.fixture
def mock_config(tmp_path):
    with patch("agent.audit.load_config") as mock_cfg, \
         patch("agent.feedback.load_config") as mock_fb_cfg, \
         patch("agent.audit._audit_dir", return_value=tmp_path):
        config = {
            "default_universe": "legacy",
            "audit": {"directory": str(tmp_path), "pii_scrub_patterns": []},
            "universes": {
                "legacy": {
                    "feedback_runbook": {"collection": "feedback_runbook_legacy"},
                }
            },
        }
        mock_cfg.return_value = config
        mock_fb_cfg.return_value = config
        yield config, tmp_path


class TestAuditLifecycle:
    def test_generate_trace_id_unique(self):
        ids = {generate_trace_id() for _ in range(100)}
        assert len(ids) == 100

    def test_start_entry_structure(self):
        entry = start_entry("trace-1", "INC001", "legacy", ["skill1"])
        assert entry["trace_id"] == "trace-1"
        assert entry["incident_id"] == "INC001"
        assert entry["universe"] == "legacy"
        assert entry["skills_loaded"] == ["skill1"]
        assert entry["tool_calls"] == []
        assert entry["rca_output"] is None

    def test_write_and_update_feedback(self, mock_config):
        _, tmp_path = mock_config
        entry = start_entry("trace-42", "INC999", "legacy", [])
        write_entry(entry)

        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        audit_file = tmp_path / f"{today}.jsonl"
        assert audit_file.exists()

        lines = audit_file.read_text().strip().split("\n")
        assert len(lines) == 1
        parsed = json.loads(lines[0])
        assert parsed["trace_id"] == "trace-42"
        assert parsed["user_feedback"] is None


class TestFeedbackCapture:
    def test_capture_close_feedback(self, mock_config):
        _, tmp_path = mock_config

        entry = start_entry("trace-100", "INC100", "legacy", [])
        write_entry(entry)

        with patch("agent.feedback.update_feedback") as mock_update:
            result = capture_feedback("trace-100", "close", note="Almost right")
            assert result["ok"] is True
            mock_update.assert_called_once_with("trace-100", "close", "Almost right")

    def test_capture_incorrect_logs(self, mock_config):
        _, tmp_path = mock_config
        with patch("agent.feedback.update_feedback"), \
             patch("agent.feedback._log_incorrect") as mock_log:
            result = capture_feedback("trace-200", "incorrect", note="Wrong root cause",
                                      rca_payload={"incident_id": "INC200"})
            assert result["ok"] is True
            mock_log.assert_called_once()

    def test_capture_spot_on_triggers_ingestion(self, mock_config):
        _, tmp_path = mock_config
        rca = {
            "incident_id": "INC300",
            "summary": "Test RCA",
            "root_cause": "Config error",
            "job_name": "BATCH_001",
        }
        with patch("agent.feedback.update_feedback"), \
             patch("agent.feedback._ingest_to_runbook") as mock_ingest:
            result = capture_feedback("trace-300", "spot_on", rca_payload=rca, universe="legacy")
            assert result["ok"] is True
            mock_ingest.assert_called_once_with("trace-300", rca, None, "legacy")

    def test_capture_spot_on_ingestion_failure_still_ok(self, mock_config):
        with patch("agent.feedback.update_feedback"), \
             patch("agent.feedback._ingest_to_runbook", side_effect=RuntimeError("chromadb down")):
            result = capture_feedback("trace-400", "spot_on",
                                      rca_payload={"incident_id": "INC400"}, universe="legacy")
            assert result["ok"] is True
            assert "ingestion failed" in result["detail"]
