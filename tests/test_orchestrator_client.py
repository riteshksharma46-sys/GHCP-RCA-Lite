"""Tests for orchestrator_client — SSE parsing, URL construction, API calls."""

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.orchestrator_client import _base_url, _sse_stream


class TestBaseUrl:
    def test_default_url(self):
        with patch("agent.orchestrator_client.load_config", return_value={}):
            assert _base_url() == "http://127.0.0.1:3100"

    def test_custom_url(self):
        cfg = {"orchestrator": {"host": "10.0.0.1", "port": 9999}}
        with patch("agent.orchestrator_client.load_config", return_value=cfg):
            assert _base_url() == "http://10.0.0.1:9999"


class TestSseStream:
    def _mock_stream(self, sse_text):
        """Create a mock httpx streaming response."""
        mock_response = MagicMock()
        mock_response.iter_text.return_value = [sse_text]
        mock_response.__enter__ = MagicMock(return_value=mock_response)
        mock_response.__exit__ = MagicMock(return_value=False)

        mock_client = MagicMock()
        mock_client.stream.return_value = mock_response
        mock_client.__enter__ = MagicMock(return_value=mock_client)
        mock_client.__exit__ = MagicMock(return_value=False)
        return mock_client

    def test_parses_single_event(self):
        sse = 'event: session_start\ndata: {"trace_id": "abc"}\n\n'
        mock_client = self._mock_stream(sse)

        with patch("agent.orchestrator_client.httpx.Client", return_value=mock_client):
            events = list(_sse_stream("POST", "/test", {}))

        assert len(events) == 1
        assert events[0] == ("session_start", {"trace_id": "abc"})

    def test_parses_multiple_events(self):
        sse = (
            'event: tool_call\ndata: {"tool": "splunk"}\n\n'
            'event: tool_result\ndata: {"ok": true}\n\n'
        )
        mock_client = self._mock_stream(sse)

        with patch("agent.orchestrator_client.httpx.Client", return_value=mock_client):
            events = list(_sse_stream("POST", "/test", {}))

        assert len(events) == 2
        assert events[0][0] == "tool_call"
        assert events[1][0] == "tool_result"

    def test_handles_malformed_json(self):
        sse = 'event: bad\ndata: not-json\n\n'
        mock_client = self._mock_stream(sse)

        with patch("agent.orchestrator_client.httpx.Client", return_value=mock_client):
            events = list(_sse_stream("POST", "/test", {}))

        assert len(events) == 1
        assert events[0][0] == "bad"
        assert events[0][1] == {"raw": "not-json"}

    def test_default_event_name(self):
        sse = 'data: {"msg": "hello"}\n\n'
        mock_client = self._mock_stream(sse)

        with patch("agent.orchestrator_client.httpx.Client", return_value=mock_client):
            events = list(_sse_stream("POST", "/test", {}))

        assert events[0][0] == "message"
