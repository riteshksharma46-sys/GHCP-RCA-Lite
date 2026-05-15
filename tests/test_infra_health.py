"""Tests for infra_health module — SPL rendering, thresholds, status evaluation."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.infra_health import (
    MetricResult,
    ServerGroupReport,
    determine_overall_status,
    evaluate_metric,
    get_thresholds,
    render_spl,
    summarize_report,
    METRIC_THRESHOLDS,
)


class TestRenderSpl:
    def test_basic_render(self):
        template = "index=os host IN ({hosts}) earliest={earliest} latest={latest}"
        result = render_spl(template, ["h1", "h2"], earliest="-1h", latest="now")
        assert result == "index=os host IN (h1, h2) earliest=-1h latest=now"

    def test_single_host(self):
        template = "host IN ({hosts})"
        result = render_spl(template, ["server1"])
        assert result == "host IN (server1)"

    def test_defaults(self):
        template = "earliest={earliest} latest={latest}"
        result = render_spl(template, [])
        assert "earliest=-1h" in result
        assert "latest=now" in result


class TestEvaluateMetric:
    def test_ok_within_thresholds(self):
        m = MetricResult(name="cpu_usage", spl="test", status="ok",
                         data=[{"host": "h1", "avg_cpu_used": "50.0"}])
        evaluate_metric(m, METRIC_THRESHOLDS)
        assert m.status == "ok"
        assert not m.anomalies

    def test_warning_threshold(self):
        m = MetricResult(name="cpu_usage", spl="test", status="ok",
                         data=[{"host": "h1", "avg_cpu_used": "85.0"}])
        evaluate_metric(m, METRIC_THRESHOLDS)
        assert m.status == "warning"
        assert len(m.anomalies) == 1
        assert "WARNING" in m.anomalies[0]

    def test_critical_threshold(self):
        m = MetricResult(name="cpu_usage", spl="test", status="ok",
                         data=[{"host": "h1", "avg_cpu_used": "97.5"}])
        evaluate_metric(m, METRIC_THRESHOLDS)
        assert m.status == "critical"
        assert "CRITICAL" in m.anomalies[0]

    def test_mixed_hosts(self):
        m = MetricResult(name="memory_usage", spl="test", status="ok",
                         data=[
                             {"host": "h1", "avg_mem_pct": "70.0"},
                             {"host": "h2", "avg_mem_pct": "96.0"},
                         ])
        evaluate_metric(m, METRIC_THRESHOLDS)
        assert m.status == "critical"
        assert len(m.anomalies) == 1

    def test_error_status_unchanged(self):
        m = MetricResult(name="cpu_usage", spl="test", status="error", error="fail")
        evaluate_metric(m, METRIC_THRESHOLDS)
        assert m.status == "error"

    def test_no_data(self):
        m = MetricResult(name="cpu_usage", spl="test", status="ok", data=[])
        evaluate_metric(m, METRIC_THRESHOLDS)
        assert m.status == "ok"

    def test_unknown_metric_no_thresholds(self):
        m = MetricResult(name="uptime", spl="test", status="ok",
                         data=[{"host": "h1", "uptime": "30 days"}])
        evaluate_metric(m, METRIC_THRESHOLDS)
        assert m.status == "ok"
        assert "no thresholds" in m.summary

    def test_non_numeric_value_skipped(self):
        m = MetricResult(name="cpu_usage", spl="test", status="ok",
                         data=[{"host": "h1", "avg_cpu_used": "N/A"}])
        evaluate_metric(m, METRIC_THRESHOLDS)
        assert m.status == "ok"

    def test_disk_io_warning(self):
        m = MetricResult(name="disk_io", spl="test", status="ok",
                         data=[{"host": "h1", "avg_await_ms": "75.0"}])
        evaluate_metric(m, METRIC_THRESHOLDS)
        assert m.status == "warning"


class TestDetermineOverallStatus:
    def test_all_ok(self):
        r = ServerGroupReport(group_name="test", hosts=["h1"])
        r.metrics = [
            MetricResult(name="cpu", spl="", status="ok"),
            MetricResult(name="mem", spl="", status="ok"),
        ]
        determine_overall_status(r)
        assert r.overall_status == "healthy"

    def test_has_critical(self):
        r = ServerGroupReport(group_name="test", hosts=["h1"])
        r.metrics = [
            MetricResult(name="cpu", spl="", status="ok"),
            MetricResult(name="mem", spl="", status="critical",
                         anomalies=["CRITICAL: h1 high"]),
        ]
        determine_overall_status(r)
        assert r.overall_status == "critical"

    def test_has_warning(self):
        r = ServerGroupReport(group_name="test", hosts=["h1"])
        r.metrics = [
            MetricResult(name="cpu", spl="", status="warning",
                         anomalies=["WARNING: h1 elevated"]),
            MetricResult(name="mem", spl="", status="ok"),
        ]
        determine_overall_status(r)
        assert r.overall_status == "degraded"

    def test_all_errors(self):
        r = ServerGroupReport(group_name="test", hosts=["h1"])
        r.metrics = [
            MetricResult(name="cpu", spl="", status="error"),
            MetricResult(name="mem", spl="", status="error"),
        ]
        determine_overall_status(r)
        assert r.overall_status == "critical"
        assert any("All metric queries failed" in f for f in r.findings)

    def test_partial_errors(self):
        r = ServerGroupReport(group_name="test", hosts=["h1"])
        r.metrics = [
            MetricResult(name="cpu", spl="", status="ok"),
            MetricResult(name="mem", spl="", status="error"),
        ]
        determine_overall_status(r)
        assert r.overall_status == "degraded"


class TestSummarizeReport:
    def test_healthy_report(self):
        r = ServerGroupReport(group_name="prod", hosts=["h1", "h2"],
                              overall_status="healthy",
                              findings=["All 2 metrics within normal thresholds"])
        r.metrics = [
            MetricResult(name="cpu", spl="test", status="ok",
                         data=[{"host": "h1"}], summary="cpu: all 1 hosts within normal range"),
        ]
        text = summarize_report(r)
        assert "GREEN" in text
        assert "prod" in text
        assert "normal thresholds" in text

    def test_critical_report(self):
        r = ServerGroupReport(group_name="batch", hosts=["h1"],
                              overall_status="critical",
                              findings=["CRITICAL: h1 avg_cpu_used=99"])
        r.metrics = [
            MetricResult(name="cpu", spl="test", status="critical",
                         data=[{"host": "h1"}], summary="cpu: 1 anomaly detected",
                         anomalies=["CRITICAL: h1 avg_cpu_used=99"]),
        ]
        text = summarize_report(r)
        assert "RED" in text
        assert "CRITICAL" in text

    def test_error_metric_in_summary(self):
        r = ServerGroupReport(group_name="test", hosts=["h1"],
                              overall_status="degraded", findings=[])
        r.metrics = [
            MetricResult(name="cpu", spl="test", status="error", error="HTTP 401"),
        ]
        text = summarize_report(r)
        assert "ERROR" in text
        assert "HTTP 401" in text
