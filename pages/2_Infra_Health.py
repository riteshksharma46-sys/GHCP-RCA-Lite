"""Infrastructure Health Report — server metrics from Splunk.

Queries Splunk for CPU, RAM, disk, I/O, network, and other metrics
across configured server groups. Presents a summary dashboard with
threshold-based anomaly detection and intelligent analysis.
"""

import os
import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.config import env, load_config
from agent.infra_health import (
    DEFAULT_METRIC_QUERIES,
    MetricResult,
    ServerGroupReport,
    determine_overall_status,
    evaluate_metric,
    get_metric_queries,
    get_server_groups,
    get_thresholds,
    render_spl,
    summarize_report,
)

st.set_page_config(page_title="Infra Health", page_icon="🖥️", layout="wide")

st.markdown(
    """<style>
    #MainMenu {visibility: hidden;} footer {visibility: hidden;}
    [data-testid="stToolbar"] {visibility: hidden;} header {visibility: hidden;}
    .stApp { background-color: #0e1117; color: #fafafa; }
    </style>""",
    unsafe_allow_html=True,
)

cfg = load_config()
infra_cfg = cfg.get("infra_health", {})

st.title("🖥️ Infrastructure Health Report")

if not infra_cfg.get("enabled", False):
    st.info(
        "Infrastructure health reporting is not enabled. "
        "Add an `infra_health` section to config.yaml with `enabled: true` and `server_groups`."
    )
    st.stop()

# ── Universe / server group selection ───────────────────────────────
universes_cfg = cfg.get("universes", {})
universe_options = [u for u in universes_cfg if universes_cfg[u].get("enabled", True)]
universe_labels = {u: universes_cfg[u].get("label", u) for u in universe_options}

has_per_universe_infra = any(
    universes_cfg.get(u, {}).get("infra_health", {}).get("server_groups")
    for u in universe_options
)

col_univ, col_time = st.columns([2, 2])
with col_univ:
    if has_per_universe_infra and len(universe_options) > 1:
        universe = st.selectbox(
            "Universe", universe_options,
            format_func=lambda u: universe_labels.get(u, u),
        )
    elif universe_options:
        universe = universe_options[0]
    else:
        universe = None

with col_time:
    time_range = st.selectbox(
        "Time range",
        ["-15m", "-30m", "-1h", "-4h", "-12h", "-24h"],
        index=2,
    )

# Get server groups
server_groups = get_server_groups(universe)

if not server_groups:
    st.warning(
        "No server groups configured. Add `server_groups` to the `infra_health` "
        "section in config.yaml, or configure them in the Onboarding wizard."
    )

    st.markdown("### Manual Server Entry")
    manual_hosts = st.text_input(
        "Enter hostnames (comma-separated)",
        placeholder="server1.corp.com, server2.corp.com",
    )
    manual_group_name = st.text_input("Group name", value="ad-hoc")

    if manual_hosts and manual_group_name:
        server_groups = {manual_group_name: [h.strip() for h in manual_hosts.split(",") if h.strip()]}
    else:
        st.stop()

# ── Metric selection ────────────────────────────────────────────────
metric_queries = get_metric_queries(universe)
all_metric_names = list(metric_queries.keys())

selected_metrics = st.multiselect(
    "Metrics to query",
    all_metric_names,
    default=["cpu_usage", "memory_usage", "disk_usage", "load_average"],
    help="Select which metrics to retrieve from Splunk",
)

if not selected_metrics:
    st.info("Select at least one metric to query.")
    st.stop()

# ── Run queries ─────────────────────────────────────────────────────
if st.button("Run Health Check", type="primary", use_container_width=True):
    thresholds = get_thresholds(universe)
    reports: list[ServerGroupReport] = []

    mock_mode = cfg.get("mock_mode", False) or os.environ.get("MOCK_MODE", "").lower() in ("1", "true")

    splunk_host = env("SPLUNK_HOST", default="")
    splunk_token = env("SPLUNK_TOKEN", default="")

    for group_name, hosts in server_groups.items():
        report = ServerGroupReport(group_name=group_name, hosts=hosts)
        st.markdown(f"### Server Group: {group_name}")
        st.caption(f"Hosts: {', '.join(hosts)}")

        progress = st.progress(0, text="Querying metrics...")
        total = len(selected_metrics)

        for idx, metric_name in enumerate(selected_metrics):
            spl_template = metric_queries.get(metric_name, "")
            spl = render_spl(spl_template, hosts, earliest=time_range, latest="now")

            result = MetricResult(name=metric_name, spl=spl)

            try:
                if mock_mode:
                    import random
                    mock_data = []
                    for h in hosts:
                        row = {"host": h}
                        if metric_name == "cpu_usage":
                            row["avg_cpu_used"] = str(round(random.uniform(15, 92), 1))
                            row["max_cpu_used"] = str(round(random.uniform(40, 99), 1))
                        elif metric_name == "memory_usage":
                            row["avg_mem_pct"] = str(round(random.uniform(40, 95), 1))
                            row["max_mem_pct"] = str(round(random.uniform(60, 99), 1))
                        elif metric_name == "disk_usage":
                            row["Filesystem"] = "/dev/sda1"
                            row["max_disk_pct"] = str(round(random.uniform(50, 96), 1))
                        elif metric_name == "load_average":
                            row["avg_load_1m"] = str(round(random.uniform(0.5, 6.0), 2))
                            row["max_load_1m"] = str(round(random.uniform(1.0, 12.0), 2))
                        elif metric_name == "swap_usage":
                            row["avg_swap_pct"] = str(round(random.uniform(0, 45), 1))
                        else:
                            row["value"] = "mock_data"
                        mock_data.append(row)
                    result.data = mock_data
                    result.status = "ok"
                else:
                    import httpx

                    if not splunk_host:
                        result.status = "error"
                        result.error = "SPLUNK_HOST not configured — set via Onboarding or .env"
                    else:
                        tls_verify = cfg.get("infra_health", {}).get("tls_verify", False)
                        resp = httpx.post(
                            f"https://{splunk_host}:8089/services/search/jobs",
                            data={"search": f"search {spl}", "output_mode": "json", "exec_mode": "oneshot", "count": 50},
                            headers={"Authorization": f"Bearer {splunk_token}"},
                            verify=tls_verify,
                            timeout=60,
                        )
                        if resp.status_code == 200:
                            body = resp.json()
                            result.data = body.get("results", [])
                            result.status = "ok"
                        else:
                            result.status = "error"
                            result.error = f"HTTP {resp.status_code}"

            except Exception as e:
                result.status = "error"
                result.error = str(e)

            evaluate_metric(result, thresholds)
            report.metrics.append(result)
            progress.progress((idx + 1) / total, text=f"Queried {metric_name}...")

        determine_overall_status(report)
        reports.append(report)

    # ── Display results ──────────────────────────────────────────
    st.markdown("---")
    st.markdown("## Results")

    for report in reports:
        status_icon = {"healthy": "🟢", "degraded": "🟡", "critical": "🔴"}.get(report.overall_status, "⚪")
        st.markdown(f"### {status_icon} {report.group_name} — {report.overall_status.upper()}")

        if report.findings:
            for finding in report.findings:
                if finding.startswith("CRITICAL"):
                    st.error(finding)
                elif finding.startswith("WARNING"):
                    st.warning(finding)
                else:
                    st.info(finding)

        for m in report.metrics:
            if m.status == "critical" and m.data:
                with st.expander(f"🔴 {m.name} — CRITICAL ({m.summary})", expanded=True):
                    for a in m.anomalies:
                        st.error(a)
                    st.dataframe(m.data, use_container_width=True)
                    with st.expander("SPL query used"):
                        st.code(m.spl, language="spl")
            elif m.status == "warning" and m.data:
                with st.expander(f"🟡 {m.name} — WARNING ({m.summary})", expanded=True):
                    for a in m.anomalies:
                        st.warning(a)
                    st.dataframe(m.data, use_container_width=True)
                    with st.expander("SPL query used"):
                        st.code(m.spl, language="spl")
            elif m.status == "ok" and m.data:
                with st.expander(f"🟢 {m.name} — OK ({m.summary})"):
                    st.dataframe(m.data, use_container_width=True)
                    with st.expander("SPL query used"):
                        st.code(m.spl, language="spl")
            elif m.status == "ok" and not m.data:
                st.info(f"ℹ️ {m.name}: no data returned (check SPL template matches your Splunk environment)")
            elif m.status == "error":
                st.error(f"❌ {m.name}: {m.error}")
                with st.expander("SPL query attempted"):
                    st.code(m.spl, language="spl")

        with st.expander("📋 Full analysis (copy-pastable)"):
            st.code(summarize_report(report), language="markdown")

# ── Query preview ───────────────────────────────────────────────────
with st.expander("🔍 Preview SPL queries"):
    for group_name, hosts in server_groups.items():
        st.markdown(f"**{group_name}**")
        for metric_name in selected_metrics:
            spl = render_spl(metric_queries.get(metric_name, ""), hosts, earliest=time_range)
            st.code(spl, language="spl")
