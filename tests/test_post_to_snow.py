"""Tests for post_to_snow module — validation and rendering."""

import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.post_to_snow import (
    PostValidationError,
    render_disclosure,
    render_rca_as_text,
    validate_post_request,
)


class TestValidatePostRequest:
    def test_valid_request(self):
        validate_post_request(
            rca_payload={"confidence": 0.85},
            reviewer_name="John Doe",
            ownership_acknowledged=True,
            config={"post_to_snow": {"min_confidence": 0.7}},
        )

    def test_no_ownership(self):
        with pytest.raises(PostValidationError, match="Ownership"):
            validate_post_request(
                rca_payload={"confidence": 0.85},
                reviewer_name="John",
                ownership_acknowledged=False,
                config={"post_to_snow": {}},
            )

    def test_short_name(self):
        with pytest.raises(PostValidationError, match="Reviewer name"):
            validate_post_request(
                rca_payload={"confidence": 0.85},
                reviewer_name="J",
                ownership_acknowledged=True,
                config={"post_to_snow": {}},
            )

    def test_low_confidence(self):
        with pytest.raises(PostValidationError, match="below threshold"):
            validate_post_request(
                rca_payload={"confidence": 0.5},
                reviewer_name="John Doe",
                ownership_acknowledged=True,
                config={"post_to_snow": {"min_confidence": 0.7}},
            )


class TestRenderRcaAsText:
    def test_basic_render(self):
        rca = {
            "summary": "Server crash due to OOM",
            "trigger_event": "Memory spike at 14:30",
            "immediate_cause": "JVM heap exhaustion",
            "root_cause": "Memory leak in cache module",
            "contributing_factors": ["No heap limit configured"],
            "remediation_actions": [
                {"action": "Set -Xmx4g", "type": "tactical"},
                {"action": "Fix cache eviction", "type": "strategic"},
            ],
            "knowledge_gaps": ["Unknown leak source"],
            "confidence": 0.82,
            "confidence_rationale": "Strong evidence chain",
        }
        text = render_rca_as_text(rca)
        assert "Server crash due to OOM" in text
        assert "JVM heap exhaustion" in text
        assert "[tactical] Set -Xmx4g" in text
        assert "[strategic] Fix cache eviction" in text
        assert "0.82" in text

    def test_empty_optional_fields(self):
        rca = {
            "summary": "Test",
            "trigger_event": "",
            "immediate_cause": "",
            "root_cause": "",
            "confidence": 0.5,
            "confidence_rationale": "",
        }
        text = render_rca_as_text(rca)
        assert "Test" in text
