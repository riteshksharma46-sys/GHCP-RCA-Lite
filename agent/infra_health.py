"""Infrastructure health report — query Splunk for server metrics.

Defines server groups and SPL templates for common infra metrics
(CPU, RAM, disk, I/O, network). Queries are configurable via config.yaml.
Includes threshold-based anomaly detection and intelligent summarization.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from agent.config import load_config


_DEFAULT_METRIC_THRESHOLDS: dict[str, dict[str, float]] = {
    "cpu_usage": {"warning": 80.0, "critical": 95.0, "field": "avg_cpu_used"},
    "memory_usage": {"warning": 85.0, "critical": 95.0, "field": "avg_mem_pct"},
    "disk_usage": {"warning": 80.0, "critical": 90.0, "field": "max_disk_pct"},
    "disk_io": {"warning": 50.0, "critical": 200.0, "field": "avg_await_ms"},
    "load_average": {"warning": 4.0, "critical": 8.0, "field": "avg_load_1m"},
    "swap_usage": {"warning": 30.0, "critical": 60.0, "field": "avg_swap_pct"},
    "network_errors": {"warning": 10, "critical": 100, "field": "in_errors"},
}


def _load_metric_thresholds() -> dict[str, dict[str, float]]:
    """Load metric thresholds from config, falling back to defaults."""
    cfg = load_config()
    config_thresholds = cfg.get("infra_health", {}).get("thresholds", {})
    result = {}
    for metric, defaults in _DEFAULT_METRIC_THRESHOLDS.items():
        result[metric] = {**defaults, **(config_thresholds.get(metric, {}))}
    # Include any config-only thresholds not in defaults
    for metric, values in config_thresholds.items():
        if metric not in result:
            result[metric] = values
    return result


METRIC_THRESHOLDS = _load_metric_thresholds()


@dataclass
class MetricResult:
    name: str
    spl: str
    status: str = "pending"  # pending | ok | warning | critical | error
    data: list[dict] = field(default_factory=list)
    error: str = ""
    summary: str = ""
    anomalies: list[str] = field(default_factory=list)


@dataclass
class ServerGroupReport:
    group_name: str
    hosts: list[str]
    metrics: list[MetricResult] = field(default_factory=list)
    overall_status: str = "unknown"  # healthy | degraded | critical | unknown
    findings: list[str] = field(default_factory=list)


# Default SPL templates — each uses {hosts} and {earliest}/{latest} placeholders
DEFAULT_METRIC_QUERIES: dict[str, str] = {
    "cpu_usage": (
        'index=os_metrics sourcetype=cpu host IN ({hosts}) earliest={earliest} latest={latest}'
        ' | stats avg(pctIdle) as avg_idle, min(pctIdle) as min_idle by host'
        ' | eval avg_cpu_used=round(100-avg_idle, 1)'
        ' | eval max_cpu_used=round(100-min_idle, 1)'
        ' | table host avg_cpu_used max_cpu_used'
    ),
    "memory_usage": (
        'index=os_metrics sourcetype=vmstat host IN ({hosts}) earliest={earliest} latest={latest}'
        ' | stats avg(memUsedPct) as avg_mem_pct, max(memUsedPct) as max_mem_pct by host'
        ' | eval avg_mem_pct=round(avg_mem_pct, 1)'
        ' | table host avg_mem_pct max_mem_pct'
    ),
    "disk_usage": (
        'index=os_metrics sourcetype=df host IN ({hosts}) earliest={earliest} latest={latest}'
        ' | stats max(UsePct) as max_disk_pct by host, Filesystem'
        ' | where max_disk_pct > 70'
        ' | table host Filesystem max_disk_pct'
    ),
    "disk_io": (
        'index=os_metrics sourcetype=iostat host IN ({hosts}) earliest={earliest} latest={latest}'
        ' | stats avg(await) as avg_await_ms, max(await) as max_await_ms by host'
        ' | eval avg_await_ms=round(avg_await_ms, 1)'
        ' | table host avg_await_ms max_await_ms'
    ),
    "network_errors": (
        'index=os_metrics sourcetype=interfaces host IN ({hosts}) earliest={earliest} latest={latest}'
        ' | stats sum(ierrs) as in_errors, sum(oerrs) as out_errors by host, Name'
        ' | where in_errors > 0 OR out_errors > 0'
        ' | table host Name in_errors out_errors'
    ),
    "load_average": (
        'index=os_metrics sourcetype=vmstat host IN ({hosts}) earliest={earliest} latest={latest}'
        ' | stats avg(loadavg1) as avg_load_1m, max(loadavg1) as max_load_1m by host'
        ' | eval avg_load_1m=round(avg_load_1m, 2)'
        ' | table host avg_load_1m max_load_1m'
    ),
    "swap_usage": (
        'index=os_metrics sourcetype=vmstat host IN ({hosts}) earliest={earliest} latest={latest}'
        ' | stats avg(swapUsedPct) as avg_swap_pct by host'
        ' | where avg_swap_pct > 5'
        ' | eval avg_swap_pct=round(avg_swap_pct, 1)'
        ' | table host avg_swap_pct'
    ),
    "process_count": (
        'index=os_metrics sourcetype=top host IN ({hosts}) earliest={earliest} latest={latest}'
        ' | stats dc(pid) as process_count by host'
        ' | table host process_count'
    ),
    "zombie_processes": (
        'index=os_metrics sourcetype=ps host IN ({hosts}) earliest={earliest} latest={latest}'
        ' | search STAT="Z*"'
        ' | stats count as zombie_count by host'
        ' | where zombie_count > 0'
        ' | table host zombie_count'
    ),
    "uptime": (
        'index=os_metrics sourcetype=uptime host IN ({hosts}) earliest={earliest} latest={latest}'
        ' | stats latest(SystemUpTime) as uptime by host'
        ' | table host uptime'
    ),
}


def get_server_groups(universe: str | None = None) -> dict[str, list[str]]:
    """Return server groups from config.yaml infra_health section."""
    cfg = load_config()

    if universe:
        univ_cfg = cfg.get("universes", {}).get(universe, {})
        groups = univ_cfg.get("infra_health", {}).get("server_groups", {})
        if groups:
            return groups

    return cfg.get("infra_health", {}).get("server_groups", {})


def get_metric_queries(universe: str | None = None) -> dict[str, str]:
    """Return metric SPL templates, merging defaults with config overrides."""
    cfg = load_config()

    overrides = cfg.get("infra_health", {}).get("metric_queries", {})
    if universe:
        univ_overrides = cfg.get("universes", {}).get(universe, {}).get("infra_health", {}).get("metric_queries", {})
        overrides = {**overrides, **univ_overrides}

    return {**DEFAULT_METRIC_QUERIES, **overrides}


def get_thresholds(universe: str | None = None) -> dict[str, dict[str, float]]:
    """Return metric thresholds, merging defaults with config overrides."""
    cfg = load_config()

    overrides = cfg.get("infra_health", {}).get("thresholds", {})
    if universe:
        univ_overrides = cfg.get("universes", {}).get(universe, {}).get("infra_health", {}).get("thresholds", {})
        overrides = {**overrides, **univ_overrides}

    result = {}
    for metric, defaults in METRIC_THRESHOLDS.items():
        result[metric] = {**defaults, **(overrides.get(metric, {}))}
    return result


def render_spl(template: str, hosts: list[str], earliest: str = "-1h", latest: str = "now") -> str:
    """Render an SPL template with host list and time range."""
    host_str = ", ".join(hosts)
    return template.replace("{hosts}", host_str).replace("{earliest}", earliest).replace("{latest}", latest)


def evaluate_metric(metric: MetricResult, thresholds: dict[str, dict[str, float]]) -> None:
    """Evaluate metric data against thresholds and set status + anomalies."""
    if metric.status == "error" or not metric.data:
        return

    thresh = thresholds.get(metric.name)
    if not thresh:
        metric.status = "ok"
        metric.summary = f"{metric.name}: {len(metric.data)} rows returned (no thresholds defined)"
        return

    field_name = thresh.get("field", "")
    warning_val = thresh.get("warning", float("inf"))
    critical_val = thresh.get("critical", float("inf"))

    worst_status = "ok"
    anomalies = []

    for row in metric.data:
        raw = row.get(field_name)
        if raw is None:
            continue
        try:
            val = float(raw)
        except (ValueError, TypeError):
            continue

        host = row.get("host", "unknown")
        if val >= critical_val:
            worst_status = "critical"
            anomalies.append(f"CRITICAL: {host} {field_name}={val} (threshold: {critical_val})")
        elif val >= warning_val:
            if worst_status != "critical":
                worst_status = "warning"
            anomalies.append(f"WARNING: {host} {field_name}={val} (threshold: {warning_val})")

    metric.status = worst_status
    metric.anomalies = anomalies

    if anomalies:
        metric.summary = f"{metric.name}: {len(anomalies)} anomal{'y' if len(anomalies) == 1 else 'ies'} detected"
    else:
        metric.summary = f"{metric.name}: all {len(metric.data)} hosts within normal range"


def determine_overall_status(report: ServerGroupReport) -> None:
    """Determine overall status from metric results and generate findings."""
    error_count = sum(1 for m in report.metrics if m.status == "error")
    critical_count = sum(1 for m in report.metrics if m.status == "critical")
    warning_count = sum(1 for m in report.metrics if m.status == "warning")
    ok_count = sum(1 for m in report.metrics if m.status == "ok")

    findings = []

    if critical_count > 0:
        report.overall_status = "critical"
        for m in report.metrics:
            if m.status == "critical":
                findings.extend(m.anomalies)
    elif error_count == len(report.metrics):
        report.overall_status = "critical"
        findings.append("All metric queries failed — check Splunk connectivity and credentials")
    elif warning_count > 0 or error_count > 0:
        report.overall_status = "degraded"
        for m in report.metrics:
            if m.status == "warning":
                findings.extend(m.anomalies)
        if error_count > 0:
            failed = [m.name for m in report.metrics if m.status == "error"]
            findings.append(f"Failed queries: {', '.join(failed)}")
    else:
        report.overall_status = "healthy"
        findings.append(f"All {ok_count} metrics within normal thresholds")

    report.findings = findings


def summarize_report(report: ServerGroupReport) -> str:
    """Generate an intelligent text summary of a server group report."""
    lines = [f"## Infrastructure Health: {report.group_name}"]
    lines.append(f"Hosts: {', '.join(report.hosts)}")

    status_emoji = {"healthy": "GREEN", "degraded": "YELLOW", "critical": "RED"}.get(report.overall_status, "UNKNOWN")
    lines.append(f"Overall status: **{status_emoji} — {report.overall_status.upper()}**\n")

    if report.findings:
        lines.append("### Key Findings")
        for f in report.findings:
            lines.append(f"- {f}")
        lines.append("")

    for m in report.metrics:
        if m.status == "critical":
            lines.append(f"### {m.name} — CRITICAL")
            lines.append(m.summary)
            for a in m.anomalies:
                lines.append(f"  - {a}")
        elif m.status == "warning":
            lines.append(f"### {m.name} — WARNING")
            lines.append(m.summary)
            for a in m.anomalies:
                lines.append(f"  - {a}")
        elif m.status == "ok" and m.data:
            lines.append(f"### {m.name} — OK")
            lines.append(m.summary)
        elif m.status == "error":
            lines.append(f"### {m.name} — ERROR")
            lines.append(f"  {m.error}")
        elif m.status == "ok" and not m.data:
            lines.append(f"### {m.name} — No data")
            lines.append("  No results returned (check SPL template matches your Splunk environment)")

    return "\n".join(lines)
