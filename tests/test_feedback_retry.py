"""Tests for embedding retry queue and stale KB management."""

import json
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.feedback import _queue_for_retry, retry_failed_embeddings


@pytest.fixture
def retry_dir(tmp_path):
    with patch("agent.feedback.EMBEDDING_RETRY_DIR", tmp_path):
        yield tmp_path


class TestRetryQueue:
    def test_queue_creates_file(self, retry_dir):
        _queue_for_retry("trace-1", {"incident_id": "INC001"}, "legacy")
        files = list(retry_dir.glob("*.json"))
        assert len(files) == 1
        data = json.loads(files[0].read_text())
        assert data["trace_id"] == "trace-1"
        assert data["attempts"] == 1

    def test_retry_succeeds_removes_file(self, retry_dir):
        _queue_for_retry("trace-2", {"incident_id": "INC002"}, "legacy")

        with patch("agent.feedback._ingest_to_runbook"):
            result = retry_failed_embeddings()

        assert result["retried"] == 1
        assert result["succeeded"] == 1
        assert list(retry_dir.glob("*.json")) == []

    def test_retry_fails_increments_attempts(self, retry_dir):
        _queue_for_retry("trace-3", {"incident_id": "INC003"}, "legacy")

        with patch("agent.feedback._ingest_to_runbook", side_effect=RuntimeError("down")):
            result = retry_failed_embeddings()

        assert result["retried"] == 1
        assert result["failed"] == 1
        data = json.loads(list(retry_dir.glob("*.json"))[0].read_text())
        assert data["attempts"] == 2

    def test_retry_skips_over_max_retries(self, retry_dir):
        entry = {"trace_id": "t", "rca_payload": {}, "universe": "legacy", "attempts": 3}
        (retry_dir / "t.json").write_text(json.dumps(entry))

        with patch("agent.feedback._ingest_to_runbook") as mock:
            result = retry_failed_embeddings(max_retries=3)

        assert result["retried"] == 0
        mock.assert_not_called()

    def test_retry_empty_dir(self, retry_dir):
        result = retry_failed_embeddings()
        assert result == {"retried": 0, "succeeded": 0, "failed": 0}
