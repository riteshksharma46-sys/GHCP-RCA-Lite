"""RTCE AI Lite — Streamlit UI.

Streams SSE events from the Node orchestrator and renders the RCA
investigation in real time. Layout mirrors the production RTCE AI UI.
"""

import io
import json
import re
import time
from contextlib import redirect_stdout
from datetime import datetime, timezone

import streamlit as st

from agent.config import get_chroma_client, get_default_universe, load_config
from agent.guidance import get_identity, get_incident_pattern
from agent.intent import classify as classify_intent
from agent.orchestrator_client import (
    analyze_stream,
    ask_stream,
    get_preflight,
    get_skills,
    health_check,
    post_feedback,
    post_rca,
)

# ── Page config — hide deploy button, hamburger, footer ──────────────
st.set_page_config(
    page_title="RTCE AI Lite",
    page_icon="🔍",
    layout="wide",
    initial_sidebar_state="expanded",
    menu_items={
        "Get help": None,
        "Report a Bug": None,
        "About": "RTCE AI Lite — RCA + support assistant (interim build)",
    },
)

# Hide deploy button, hamburger menu, and footer
st.markdown(
    """
    <style>
    /* Hide deploy button and footer but keep header for sidebar toggle */
    #MainMenu {visibility: hidden;}
    footer {visibility: hidden;}
    [data-testid="stToolbar"] {visibility: hidden;}

    /* Connection status dot */
    .conn-ok { color: #22c55e; }
    .conn-err { color: #ef4444; }
    .conn-warn { color: #f59e0b; }

    /* Metric cards — adapt to theme */
    .metric-card {
        background: var(--secondary-background-color, #f0f2f6);
        border-radius: 8px;
        padding: 12px 16px;
        margin-bottom: 8px;
    }
    .metric-label {
        color: var(--text-color, inherit);
        opacity: 0.65;
        font-size: 0.85em;
        margin-bottom: 2px;
    }
    .metric-value {
        color: var(--text-color, inherit);
        font-size: 1.6em;
        font-weight: 600;
    }

    /* Feedback buttons */
    .feedback-btn {
        border: 1px solid var(--secondary-background-color, #ddd);
        background: var(--secondary-background-color, #f0f2f6);
        color: var(--text-color, inherit);
        padding: 8px 24px;
        border-radius: 6px;
        cursor: pointer;
        width: 100%;
        text-align: center;
    }

    /* Post-to-SNOW expander */
    .snow-expander {
        background: var(--secondary-background-color, #f0f2f6);
        border: 1px solid var(--secondary-background-color, #ddd);
        border-radius: 8px;
        padding: 16px;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


# ── Helper functions ─────────────────────────────────────────────────


def _render_evidence(label: str, evidence_list: list):
    if not evidence_list:
        return
    with st.expander(f"{label} ({len(evidence_list)})"):
        for e in evidence_list:
            _render_evidence_item(e)


def _render_evidence_item(e):
    if isinstance(e, dict):
        eid = e.get("evidence_id", "")
        source = e.get("source", "")
        quote = e.get("quote", "")
        relevance = e.get("relevance", "")
        st.markdown(f"**{eid}** ({source})")
        if quote:
            st.markdown(f"> {quote}")
        if relevance:
            st.caption(relevance)


def _send_feedback(verdict: str):
    note = st.session_state.get("fb_note", "")
    trace = st.session_state.trace_id
    if not trace:
        st.warning("No trace ID available")
        return
    try:
        current_universe = st.session_state.get("_universe") or get_default_universe()
        rca_payload = st.session_state.get("rca_result")
        post_feedback(trace, verdict, note or None, universe=current_universe, rca_payload=rca_payload)
        st.session_state.feedback_given = True
        st.rerun()
    except Exception as e:
        st.error(f"Feedback failed: {e}")


def _get_index_stats(universe: str, cfg: dict) -> dict:
    """Try to get ChromaDB collection doc counts for the current universe."""
    univ_cfg = cfg.get("universes", {}).get(universe, {})
    vd_collection = univ_cfg.get("vendor_docs", {}).get("collection", f"vendor_docs_{universe}")
    fb_collection = univ_cfg.get("feedback_runbook", {}).get("collection", f"feedback_runbook_{universe}")

    stats = {"vendor_docs": "—", "feedback_runbook": "—"}
    try:
        client = get_chroma_client(cfg)
        try:
            vd = client.get_collection(vd_collection)
            stats["vendor_docs"] = vd.count()
        except Exception:
            stats["vendor_docs"] = 0
        try:
            fb = client.get_collection(fb_collection)
            stats["feedback_runbook"] = fb.count()
        except Exception:
            stats["feedback_runbook"] = 0
    except Exception:
        pass
    return stats


def _get_runbook_progress(universe: str, cfg: dict) -> dict:
    """Read feedback audit logs for runbook progress stats."""
    from pathlib import Path
    from agent.config import PROJECT_ROOT

    progress = {"total_reviewed": 0, "spot_on": 0, "close": 0, "incorrect": 0, "period_days": 30}

    audit_dir = Path(cfg.get("audit", {}).get("directory", "./logs/audit"))
    if not audit_dir.exists():
        return progress

    cutoff = datetime.now(timezone.utc).timestamp() - (30 * 86400)

    for f in sorted(audit_dir.glob("*.jsonl"), reverse=True):
        try:
            for line in f.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                entry = json.loads(line)
                entry_universe = entry.get("universe", "")
                if entry_universe != universe:
                    continue
                fb = entry.get("user_feedback")
                if not fb:
                    continue
                ts = fb.get("ts", "")
                try:
                    entry_ts = datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
                except Exception:
                    entry_ts = 0
                if entry_ts < cutoff:
                    continue
                verdict = fb.get("verdict", "")
                progress["total_reviewed"] += 1
                if verdict in progress:
                    progress[verdict] += 1
        except Exception:
            continue

    return progress


def _run_ingestion(target: str, universe: str) -> str:
    """Run an ingestion target and return captured stdout."""
    buf = io.StringIO()
    try:
        with redirect_stdout(buf):
            if target == "vendor_docs":
                from ingestion.vendor_docs import ingest as ingest_vd
                ingest_vd(universe)
            elif target == "feedback_runbook":
                from ingestion.feedback_runbook import ingest as ingest_fb
                ingest_fb(universe)
    except SystemExit:
        pass
    except Exception as exc:
        buf.write(f"ERROR: {exc}\n")
    return buf.getvalue()


def _render_connection_status(name: str, status_info: dict):
    """Render a single connection status line matching the prod UI."""
    st_status = status_info.get("status", "unknown")
    detail = status_info.get("detail", "")
    ms = status_info.get("ms", 0)
    hint = status_info.get("hint", "")

    if st_status == "ok":
        dot = "🟢"
        label = f"{detail}"
        if ms:
            label += f" ({ms} ms)"
    elif st_status == "expired":
        dot = "🔴"
        label = detail
    elif st_status == "unreachable":
        dot = "🔴"
        label = detail
    elif st_status == "not_configured":
        dot = "🟡"
        label = detail
    else:
        dot = "⚪"
        label = detail

    st.markdown(f"{dot} **{name}** — {label}")
    if hint and st_status != "ok":
        st.caption(f"  → {hint}")


_SSO_RECOVERY_INSTRUCTIONS = {
    "snow": (
        "**ServiceNow session expired.** Your browser cookies have gone stale.\n\n"
        "**To fix:**\n"
        "1. Open a terminal (PowerShell on Windows, bash on Mac/Linux)\n"
        "2. Run: `rca-sso`\n"
        "3. Follow the prompts to log into ServiceNow\n"
        "4. Come back here and click **Check all connections** in the sidebar\n\n"
        "Cookies typically last **30 minutes**. If this happens often, "
        "consider increasing `SERVICENOW_COOKIE_TTL_SEC` in your `.env` file."
    ),
    "splunk": (
        "**Splunk session expired.** Your bearer token was rejected.\n\n"
        "**To fix:**\n"
        "1. Open a terminal\n"
        "2. Run: `rca-sso`\n"
        "3. Select the Splunk SSO option\n"
        "4. Come back here and click **Check all connections** in the sidebar\n\n"
        "If you use a long-lived API token instead of SSO, check that `SPLUNK_TOKEN` "
        "is set correctly in your `.env` file or OS keyring."
    ),
}


def _show_cookie_freshness_warning():
    """Show a proactive warning if SNOW cookies are close to expiry."""
    try:
        from pathlib import Path
        import time as _time

        cookies_path = Path(
            cfg.get("mcp_servers", {})
            .get("snow", {})
            .get("env", {})
            .get("SERVICENOW_COOKIES_PATH", "./data/cookies/servicenow.json")
        )
        if not cookies_path.exists():
            return
        mtime = cookies_path.stat().st_mtime
        age_sec = _time.time() - mtime
        from agent.config import env as _env
        ttl = int(_env("SERVICENOW_COOKIE_TTL_SEC", default="1800") or 1800)
        remaining = ttl - age_sec

        if remaining < 0:
            pass  # Already expired — handled by preflight
        elif remaining < 300:  # Less than 5 minutes left
            mins_left = max(1, int(remaining / 60))
            st.caption(f"⏰ Cookies expire in ~{mins_left}min — run `rca-sso` soon")
        elif remaining < 600:  # Less than 10 minutes
            mins_left = int(remaining / 60)
            st.caption(f"⏳ Cookies expire in ~{mins_left}min")
    except Exception:
        pass


def _is_sso_error(error_msg: str) -> str | None:
    """Detect if an error message indicates an SSO/auth failure. Returns service name or None."""
    if not error_msg:
        return None
    msg_lower = error_msg.lower()
    if "401" in msg_lower or "cookies expired" in msg_lower or "cookie" in msg_lower:
        if "servicenow" in msg_lower or "snow" in msg_lower:
            return "snow"
        if "splunk" in msg_lower:
            return "splunk"
        # Generic 401 — could be either, show both
        return "snow"
    if "expired" in msg_lower and "token" in msg_lower:
        return "splunk"
    if "rca-sso" in msg_lower:
        return "snow"
    return None


# ── Session state defaults ───────────────────────────────────────────
_DEFAULTS = {
    "rca_result": None,
    "rca_json": None,
    "trace_id": None,
    "tool_stream": [],
    "analysis_running": False,
    "analysis_done": False,
    "ask_running": False,
    "ask_done": False,
    "ask_response": "",
    "assistant_text": "",
    "error_msg": None,
    "preflight": None,
    "skills_list": None,
    "feedback_given": False,
}
for k, v in _DEFAULTS.items():
    if k not in st.session_state:
        st.session_state[k] = v

cfg = load_config()
branding = cfg.get("project", {}).get("branding", {})
_identity = get_identity()
universes_cfg = cfg.get("universes", {})

# ── Sidebar ──────────────────────────────────────────────────────────
with st.sidebar:
    # Universe toggle — only shown when multiple universes are configured
    universe_options = [u for u in universes_cfg if universes_cfg[u].get("enabled", True)]
    universe_labels = {u: universes_cfg[u].get("label", u) for u in universe_options}

    if len(universe_options) > 1:
        universe = st.radio(
            "Universe",
            universe_options,
            format_func=lambda u: universe_labels[u],
            horizontal=True,
            label_visibility="collapsed",
        )
        st.caption(f"Current universe: {universe_labels.get(universe, universe)}")
    elif universe_options:
        universe = universe_options[0]
    else:
        universe = get_default_universe(cfg)

    univ_caps = universes_cfg.get(universe, {}).get("capabilities", {})

    if not univ_caps.get("rca", False) and len(universe_options) > 1:
        st.warning(f"RCA is disabled for {universe_labels.get(universe, universe)}")

    # ── Skills picker ───────────────────────────────────────────
    skills_cfg = cfg.get("skills", {})
    auto_skills = skills_cfg.get("auto_load", [])

    # Fetch available skills from orchestrator (cached in session)
    if st.session_state.skills_list is None:
        try:
            st.session_state.skills_list = get_skills()
        except Exception:
            st.session_state.skills_list = []

    skills_by_name = {}
    for s in st.session_state.skills_list:
        name = s.get("name", s) if isinstance(s, dict) else s
        skills_by_name[name] = s if isinstance(s, dict) else {"name": name}

    available_skill_names = list(skills_by_name.keys())
    manual_choices = [s for s in available_skill_names if s not in auto_skills]

    with st.expander("🧩 Skills", expanded=True):
        # Auto-loaded — always active
        if auto_skills:
            st.caption("**Always loaded:**")
            for s in auto_skills:
                info = skills_by_name.get(s, {})
                desc = info.get("description", "")
                triggers = info.get("triggers", [])
                tooltip = desc[:60] if desc else s
                trigger_text = f" — triggers: {', '.join(triggers[:3])}" if triggers else ""
                st.markdown(f"🟢 **{s}**{trigger_text}")
                if desc:
                    st.caption(f"  {desc[:80]}")

        # On-demand — user selects
        if manual_choices:
            st.caption("**Pick for this query:**")
            extra_skills = st.multiselect(
                "Add skills",
                options=manual_choices,
                default=[],
                max_selections=skills_cfg.get("manual_load_max", 5),
                label_visibility="collapsed",
                help="Select skills to include for this analysis.",
            )

            # Show description of selected on-demand skills
            for s in extra_skills:
                info = skills_by_name.get(s, {})
                desc = info.get("description", "")
                if desc:
                    st.caption(f"🔵 {s}: {desc[:80]}")
        else:
            extra_skills = []

        st.session_state["_selected_skills"] = auto_skills + extra_skills

        # Quick-invoke: suggest skills based on question
        if st.session_state.get("_question"):
            q_lower = st.session_state["_question"].lower()
            suggested = []
            for s_name in manual_choices:
                if s_name in extra_skills:
                    continue
                info = skills_by_name.get(s_name, {})
                triggers = info.get("triggers", [])
                if any(re.search(rf"\b{re.escape(t.lower())}\b", q_lower) for t in triggers):
                    suggested.append(s_name)
            if suggested:
                st.markdown("---")
                st.caption("**Suggested for your question:**")
                for s_name in suggested:
                    info = skills_by_name.get(s_name, {})
                    st.markdown(f"💡 **{s_name}** — {info.get('description', '')[:60]}")

        # Link to onboarding for management
        st.caption("[Manage skills in Onboarding Wizard →](./Onboarding)")

    # ── Connections panel ────────────────────────────────────────
    with st.expander("🔗 Connections", expanded=True):
        st.caption("Check data sources. For SSO (Splunk, ServiceNow), run `rca-sso` from your terminal.")

        if st.button("Check all connections", use_container_width=True):
            with st.spinner("Checking..."):
                try:
                    st.session_state["_llm_health"] = None
                    st.session_state.preflight = get_preflight()
                except Exception as e:
                    st.error(f"Failed: {e}")

        if st.session_state.preflight:
            pf = st.session_state.preflight
            integrations = pf.get("integrations", {})

            # LLM proxy — if preflight returned data, the orchestrator proxied it,
            # so the orchestrator is reachable. Only call /health if we don't
            # already have proof the orchestrator is up.
            _llm_status = st.session_state.get("_llm_health")
            if _llm_status is None:
                try:
                    h = health_check()
                    _llm_status = {
                        "status": "ok" if h.get("ok") else "unreachable",
                        "detail": f"LLM proxy OK — {cfg.get('llm', {}).get('model', 'unknown')} ({cfg.get('llm', {}).get('provider', 'unknown')})" if h.get("ok") else "LLM proxy down",
                        "ms": h.get("ms", 0),
                    }
                except Exception:
                    _llm_status = {
                        "status": "unreachable",
                        "detail": "LLM proxy not responding",
                        "hint": "Start orchestrator: ./start.sh (or node scripts/copilot_orchestrator.mjs)",
                    }
                st.session_state["_llm_health"] = _llm_status
            _render_connection_status("llm", _llm_status)

            # Embedder
            if "embedder" in integrations:
                _render_connection_status("embedder", integrations["embedder"] if isinstance(integrations["embedder"], dict) else {"status": "unknown"})

            # Splunk
            if "splunk" in integrations:
                si = integrations["splunk"] if isinstance(integrations["splunk"], dict) else {"status": "unknown"}
                splunk_detail = si.get("detail", "")
                splunk_status = si.get("status", "unknown") if isinstance(si, dict) else "unknown"
                if splunk_status == "ok":
                    splunk_detail = "Splunk OK"
                _render_connection_status("splunk", {**si, "detail": splunk_detail})
                if splunk_status == "expired":
                    st.warning(
                        "**Action needed:** Run `rca-sso` in your terminal to refresh "
                        "Splunk session, then click **Refresh now** below.",
                        icon="🔑",
                    )

            # ServiceNow
            if "snow" in integrations:
                si = integrations["snow"] if isinstance(integrations["snow"], dict) else {"status": "unknown"}
                snow_detail = si.get("detail", "")
                snow_status = si.get("status", "unknown") if isinstance(si, dict) else "unknown"
                if snow_status == "ok":
                    snow_detail = "ServiceNow OK (Cookies)"
                    # Proactive cookie freshness warning
                    _show_cookie_freshness_warning()
                elif snow_status == "expired":
                    snow_detail = si.get("detail", "Cookies expired")
                _render_connection_status("servicenow", {**si, "detail": snow_detail})
                if snow_status == "expired":
                    st.warning(
                        "**Action needed:** Run `rca-sso` in your terminal to refresh "
                        "ServiceNow cookies, then click **Refresh now** below.",
                        icon="🔑",
                    )

            # Bitbucket
            if "bitbucket" in integrations:
                _render_connection_status("bitbucket", integrations["bitbucket"] if isinstance(integrations["bitbucket"], dict) else {"status": "unknown"})

            # Jira
            if "jira" in integrations:
                _render_connection_status("jira", integrations["jira"] if isinstance(integrations["jira"], dict) else {"status": "unknown"})

            # Confluence
            if "confluence" in integrations:
                _render_connection_status("confluence", integrations["confluence"] if isinstance(integrations["confluence"], dict) else {"status": "unknown"})

        else:
            st.caption("Click 'Check all connections' to verify integrations.")

        if st.button("Refresh now", key="refresh_conn"):
            with st.spinner("Refreshing..."):
                try:
                    st.session_state["_llm_health"] = None
                    st.session_state.preflight = get_preflight()
                    st.rerun()
                except Exception as e:
                    st.error(f"Refresh failed: {e}")

    # ── Index stats ──────────────────────────────────────────────
    with st.expander("📊 Index stats", expanded=True):
        if st.button("Load index stats", use_container_width=True, key="load_idx"):
            st.session_state["_index_stats"] = _get_index_stats(universe, cfg)

        idx_stats = st.session_state.get("_index_stats", _get_index_stats(universe, cfg))

        st.markdown(
            f"""
            <div class="metric-card">
                <div class="metric-label">vendor_docs</div>
                <div class="metric-value">{idx_stats.get('vendor_docs', '—')}</div>
            </div>
            <div class="metric-card">
                <div class="metric-label">feedback_runbook</div>
                <div class="metric-value">{idx_stats.get('feedback_runbook', '—')}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    # ── Refresh now (ingestion trigger) ───────────────────────────
    with st.expander("🔄 Refresh now", expanded=False):
        st.caption("Re-ingest documents into the knowledge base.")
        refresh_target = st.selectbox(
            "Collection to refresh",
            ["vendor_docs", "feedback_runbook"],
            label_visibility="collapsed",
            key="refresh_target",
        )

        # Show ingestion parameters from config (no hardcoded fallbacks)
        _univ_cfg = universes_cfg.get(universe, {})
        _emb_cfg = cfg.get("embedder", {})
        _target_cfg = _univ_cfg.get(refresh_target, {})

        if not _target_cfg:
            st.warning(f"No `{refresh_target}` config found for universe '{universe}'. Configure it in config.yaml or the Onboarding page.")
        elif refresh_target == "vendor_docs":
            _exts = ", ".join(_target_cfg.get("include_extensions", []))
            _collection = _target_cfg.get("collection", "—")
            _ingest_path = _target_cfg.get("ingest_path", "—")
            _chunk_size = _target_cfg.get("chunk_size_tokens", "—")
            _overlap = _target_cfg.get("chunk_overlap_tokens", "—")
            st.markdown(
                f"""
                <div class="metric-card" style="font-size:0.85em;">
                <b>Ingestion parameters</b><br>
                <span class="metric-label">Collection:</span> {_collection}<br>
                <span class="metric-label">Source path:</span> <code>{_ingest_path}</code><br>
                <span class="metric-label">Chunk size:</span> {_chunk_size} tokens<br>
                <span class="metric-label">Chunk overlap:</span> {_overlap} tokens<br>
                <span class="metric-label">Formats:</span> {_exts or '—'}<br>
                <span class="metric-label">Embedder:</span> {_emb_cfg.get('model_name', '—')} ({_emb_cfg.get('dimension', '?')}d)<br>
                <span class="metric-label">Doc prefix:</span> <code>{_emb_cfg.get('document_prefix', '—')}</code>
                </div>
                """,
                unsafe_allow_html=True,
            )
        else:
            _collection = _target_cfg.get("collection", "—")
            _audit_dir = cfg.get("audit", {}).get("directory", "—")
            st.markdown(
                f"""
                <div class="metric-card" style="font-size:0.85em;">
                <b>Ingestion parameters</b><br>
                <span class="metric-label">Collection:</span> {_collection}<br>
                <span class="metric-label">Source:</span> audit logs (<code>{_audit_dir}/*.jsonl</code>)<br>
                <span class="metric-label">Filter:</span> verdict = "spot_on" only<br>
                <span class="metric-label">Embedder:</span> {_emb_cfg.get('model_name', '—')} ({_emb_cfg.get('dimension', '?')}d)<br>
                <span class="metric-label">Doc prefix:</span> <code>{_emb_cfg.get('document_prefix', '—')}</code>
                </div>
                """,
                unsafe_allow_html=True,
            )

        if st.button("Run ingestion", use_container_width=True, key="run_ingest"):
            with st.spinner(f"Ingesting {refresh_target}..."):
                output = _run_ingestion(refresh_target, universe)
                st.session_state["_ingest_output"] = output
                st.session_state["_index_stats"] = _get_index_stats(universe, cfg)
        ingest_output = st.session_state.get("_ingest_output")
        if ingest_output:
            st.code(ingest_output, language=None)
            if st.button("Clear log", key="clear_ingest_log"):
                st.session_state.pop("_ingest_output", None)
                st.rerun()

    # ── Runbook progress ─────────────────────────────────────────
    with st.expander("📈 Runbook progress", expanded=True):
        progress = _get_runbook_progress(universe, cfg)
        st.caption(f"{progress['total_reviewed']} RCAs reviewed in last {progress['period_days']} days")

        p1, p2 = st.columns(2)
        with p1:
            st.markdown(
                f"""
                <div class="metric-card">
                    <div class="metric-label">✓ Spot-on</div>
                    <div class="metric-value">{progress['spot_on']}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
        with p2:
            st.markdown(
                f"""
                <div class="metric-card">
                    <div class="metric-label">≈ Close</div>
                    <div class="metric-value">{progress['close']}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )

    # ── Credentials / Settings ──────────────────────────────────
    with st.expander("🔑 Credentials", expanded=False):
        st.caption("Manage OS keyring credentials for MCP services.")

        # Map services to their credential keys
        _SERVICE_CREDS = {
            "Splunk": ["SPLUNK_TOKEN", "SPLUNK_PASSWORD", "SPLUNK_SSO_EMAIL"],
            "Bitbucket": ["BITBUCKET_TOKEN"],
            "ServiceNow": ["SERVICENOW_TOKEN", "SERVICENOW_PASSWORD"],
            "Jira": ["JIRA_PAT"],
            "Confluence": ["CONFLUENCE_PAT"],
            "Jenkins": ["JENKINS_API_TOKEN"],
        }

        try:
            import keyring as _kr
            from agent.config import KEYRING_SERVICE

            for svc_name, keys in _SERVICE_CREDS.items():
                with st.container():
                    st.markdown(f"**{svc_name}**")
                    for key in keys:
                        val = _kr.get_password(KEYRING_SERVICE, key)
                        col_status, col_input, col_btn = st.columns([3, 2, 1])
                        with col_status:
                            if val:
                                masked = val[:3] + "***" if len(val) > 3 else "***"
                                st.markdown(f"`{key}` — {masked}")
                            else:
                                st.markdown(f"`{key}` — _NOT SET_")
                        with col_input:
                            st.text_input(
                                f"Set {key}",
                                type="password",
                                key=f"cred_{key}",
                                label_visibility="collapsed",
                                placeholder="Enter value...",
                            )
                        with col_btn:
                            if st.button("Save", key=f"save_{key}"):
                                new_val = st.session_state.get(f"cred_{key}", "")
                                if new_val and new_val.strip():
                                    _kr.set_password(KEYRING_SERVICE, key, new_val.strip())
                                    st.success(f"Saved")
                                else:
                                    st.warning("Empty")
        except ImportError:
            st.warning("Install `keyring` package for credential management.")

# ── Skill command parser ─────────────────────────────────────────────

def _parse_skill_commands(text: str, known_skills: list[str]) -> tuple[list[str], str]:
    """Parse /skill_name prefixes from user input.

    Returns (enforced_skills, clean_question).
    Supports multiple: "/splunk_indexes /output_format what format?"
    Unknown /commands are left in the question text.
    """
    enforced = []
    words = text.split()
    remaining = []
    for word in words:
        if word.startswith("/") and len(word) > 1:
            skill_name = word[1:]
            if skill_name in known_skills:
                if skill_name not in enforced:
                    enforced.append(skill_name)
            else:
                remaining.append(word)
        else:
            remaining.append(word)
    return enforced, " ".join(remaining).strip()


# ── Main area ────────────────────────────────────────────────────────

# Header — driven by agent/guidance/agent_profile.yaml
st.markdown(f"### {_identity.get('banner', 'Ask anything about your prod')}")
st.markdown(f"🤖 {_identity.get('greeting', 'Hi — ask me about an incident or service.')}")
st.caption(f"🚀 Powered by {_identity.get('powered_by', 'GitHub Copilot SDK')}")

# Chat input
question = st.chat_input("Type your question — use /skill_name to enforce a skill...")

if question:
    # ── Parse /skill_name enforcement ──────────────────────────
    enforced_skills, clean_question = _parse_skill_commands(question, available_skill_names)

    if enforced_skills:
        st.session_state["_enforced_skills"] = enforced_skills

    intent = classify_intent(clean_question)
    st.session_state["_intent"] = intent.name

    # Merge enforced skills with sidebar selections
    selected = list(st.session_state.get("_selected_skills", cfg.get("skills", {}).get("auto_load", [])))
    for s in enforced_skills:
        if s not in selected:
            selected.append(s)

    if intent.name == "rca" and univ_caps.get("rca", False):
        st.session_state.analysis_running = True
        st.session_state.analysis_done = False
        st.session_state.rca_result = None
        st.session_state.rca_json = None
        st.session_state.trace_id = None
        st.session_state.tool_stream = []
        st.session_state.assistant_text = ""
        st.session_state.error_msg = None
        st.session_state.feedback_given = False
        st.session_state["_incident_id"] = intent.incident_id or ""
        st.session_state["_question"] = clean_question
        st.session_state["_universe"] = universe
        st.session_state["_skills"] = selected
        st.rerun()
    else:
        st.session_state.ask_running = True
        st.session_state.ask_done = False
        st.session_state.ask_response = ""
        st.session_state.error_msg = None
        st.session_state["_question"] = clean_question
        st.session_state["_incident_id"] = ""
        st.session_state["_universe"] = universe
        st.session_state["_ask_intent"] = intent.name
        st.session_state["_skills"] = selected
        st.rerun()

# Display completed ask response
if st.session_state.ask_done and not st.session_state.ask_running:
    q = st.session_state.get("_question", "")
    if q:
        with st.chat_message("user", avatar="🔴"):
            st.markdown(q)
            enforced = st.session_state.get("_enforced_skills", [])
            if enforced:
                st.caption(f"🔧 Enforced: {', '.join(enforced)}")
        with st.chat_message("assistant", avatar="🤖"):
            if st.session_state.error_msg:
                err = st.session_state.error_msg
                sso_service = _is_sso_error(err)
                st.error(f"Error: {err}")
                if sso_service:
                    st.info(_SSO_RECOVERY_INSTRUCTIONS.get(sso_service, _SSO_RECOVERY_INSTRUCTIONS["snow"]))
            elif st.session_state.ask_response:
                st.markdown(st.session_state.ask_response)
            else:
                st.info("No response received.")
        if st.button("Clear", key="clear_ask"):
            for k, v in _DEFAULTS.items():
                st.session_state[k] = v
            st.session_state.pop("_question", None)
            st.session_state.pop("_incident_id", None)
            st.session_state.pop("_enforced_skills", None)
            st.rerun()

# ── Streaming ask (general questions) ────────────────────────────────

if st.session_state.ask_running and not st.session_state.ask_done:
    question = st.session_state.get("_question", "")
    univ = st.session_state.get("_universe", universe)

    with st.chat_message("user", avatar="🔴"):
        st.markdown(question)
        enforced = st.session_state.get("_enforced_skills", [])
        if enforced:
            st.caption(f"🔧 Enforced: {', '.join(enforced)}")

    with st.chat_message("assistant", avatar="🤖"):
        status_placeholder = st.empty()
        text_placeholder = st.empty()
        tool_expander = st.expander("🔧 Tool calls", expanded=False)
        response_text = ""
        current_status = "Thinking..."

        status_placeholder.markdown(f"⏳ *{current_status}*")

        try:
            for event_name, data in ask_stream(question, univ, intent=st.session_state.get("_ask_intent", "general"), skills=st.session_state.get("_skills", [])):
                if event_name == "session_start":
                    current_status = "Connected — searching..."
                    status_placeholder.markdown(f"⏳ *{current_status}*")

                elif event_name == "tool_call":
                    tool_name = data.get("tool", "unknown")
                    friendly = tool_name.split("/")[-1] if "/" in tool_name else tool_name
                    current_status = f"Running {friendly}..."
                    status_placeholder.markdown(f"⏳ *{current_status}*")
                    with tool_expander:
                        ts = datetime.now(timezone.utc).strftime("%H:%M:%S")
                        st.markdown(f"`{ts}` **→ {tool_name}**")

                elif event_name == "tool_result":
                    ok = data.get("ok", True)
                    duration = data.get("duration_ms", "")
                    with tool_expander:
                        ts = datetime.now(timezone.utc).strftime("%H:%M:%S")
                        icon = "✅" if ok else "❌"
                        dur_text = f" ({duration}ms)" if duration else ""
                        st.markdown(f"`{ts}` {icon} Done{dur_text}")
                    current_status = "Analyzing results..."
                    status_placeholder.markdown(f"⏳ *{current_status}*")

                elif event_name == "assistant_delta":
                    if current_status != "Writing response...":
                        current_status = "Writing response..."
                        status_placeholder.empty()
                    chunk = data.get("text", data.get("delta", ""))
                    response_text += chunk
                    text_placeholder.markdown(response_text)

                elif event_name == "error":
                    err_msg = data.get("message", str(data))
                    st.session_state.error_msg = err_msg
                    sso_service = _is_sso_error(err_msg)
                    if sso_service:
                        status_placeholder.empty()
                        st.error(f"🔑 Authentication error: {err_msg}")
                        st.info(_SSO_RECOVERY_INSTRUCTIONS.get(sso_service, _SSO_RECOVERY_INSTRUCTIONS["snow"]))

                elif event_name == "session_end":
                    duration_sec = data.get("duration_sec", "")
                    if duration_sec:
                        status_placeholder.caption(f"Completed in {duration_sec:.1f}s")
                    else:
                        status_placeholder.empty()

            if not st.session_state.error_msg:
                status_placeholder.empty()
            st.session_state.ask_response = response_text
        except Exception as e:
            st.session_state.error_msg = str(e)
            status_placeholder.empty()

        st.session_state.ask_running = False
        st.session_state.ask_done = True
        st.rerun()

# ── Streaming analysis ───────────────────────────────────────────────

if st.session_state.analysis_running and not st.session_state.analysis_done:
    incident_id = st.session_state.get("_incident_id", "")
    skills_to_load = st.session_state.get("_skills", cfg.get("skills", {}).get("auto_load", []))
    question = st.session_state.get("_question", "")

    with st.chat_message("user", avatar="🔴"):
        st.markdown(question)

    with st.chat_message("assistant", avatar="🤖"):
        status_placeholder = st.empty()
        text_placeholder = st.empty()
        tool_expander = st.expander("🔧 Tool calls", expanded=False)
        progress_bar = st.progress(0, text="Starting analysis...")

        _TOOL_STATUS_MAP = {
            "get_incident": "Reading incident from ServiceNow...",
            "get_xml_plan": "Fetching Control-M plan...",
            "get_file": "Reading source code...",
            "search": "Searching Splunk logs...",
            "search_job_logs": "Searching job logs...",
            "search_failed_jobs": "Checking failed jobs...",
            "get_metrics": "Pulling infrastructure metrics...",
            "search_past_incidents": "Checking past incidents...",
            "search_problems": "Searching problem records...",
            "search_kb": "Searching knowledge base...",
            "search_changes": "Checking recent change records...",
            "knowledge_search": "Searching verified RCAs and vendor docs...",
            "knowledge_ask": "Querying knowledge base...",
            "recent_commits": "Checking recent code changes...",
            "trace_script_calls": "Tracing script dependencies...",
            "search_callers": "Finding upstream callers...",
            "list_jobs_in_app": "Listing application jobs...",
            "health_check": "Verifying service connectivity...",
        }

        status_placeholder.markdown("⏳ *Initializing investigation...*")

        try:
            step = 0
            for event_name, data in analyze_stream(incident_id, skills_to_load, universe):
                step += 1
                progress_pct = min(step * 3, 95)

                if event_name == "session_start":
                    st.session_state.trace_id = data.get("trace_id")
                    status_placeholder.markdown("⏳ *Connected — starting investigation...*")
                    progress_bar.progress(progress_pct, text="Connected")

                elif event_name == "tool_call":
                    tool_name = data.get("tool", "unknown")
                    friendly = tool_name.split("/")[-1] if "/" in tool_name else tool_name
                    status_text = _TOOL_STATUS_MAP.get(friendly, f"Running {friendly}...")
                    status_placeholder.markdown(f"⏳ *{status_text}*")
                    progress_bar.progress(progress_pct, text=status_text)

                    entry = {
                        "ts": datetime.now(timezone.utc).strftime("%H:%M:%S"),
                        "type": "call",
                        "tool": tool_name,
                        "args": data.get("arguments", {}),
                    }
                    st.session_state.tool_stream.append(entry)
                    with tool_expander:
                        st.markdown(f"`{entry['ts']}` **→ {entry['tool']}**")

                elif event_name == "tool_result":
                    entry = {
                        "ts": datetime.now(timezone.utc).strftime("%H:%M:%S"),
                        "type": "result",
                        "tool": data.get("tool", "unknown"),
                        "ok": data.get("ok", True),
                    }
                    st.session_state.tool_stream.append(entry)
                    with tool_expander:
                        icon = "✅" if entry["ok"] else "❌"
                        dur = data.get("duration_ms", "")
                        dur_text = f" ({dur}ms)" if dur else ""
                        st.markdown(f"`{entry['ts']}` {icon} ← {entry['tool']}{dur_text}")
                    status_placeholder.markdown("⏳ *Analyzing results...*")
                    progress_bar.progress(progress_pct, text="Analyzing results...")

                elif event_name == "assistant_delta":
                    status_placeholder.markdown("⏳ *Synthesizing findings...*")
                    chunk = data.get("text", data.get("delta", ""))
                    st.session_state.assistant_text += chunk
                    text_placeholder.markdown(st.session_state.assistant_text)

                elif event_name == "rca_complete":
                    status_placeholder.markdown("✅ *RCA complete*")
                    st.session_state.rca_result = data.get("rca", data)
                    st.session_state.rca_json = data.get("rca", data)
                    st.session_state.analysis_done = True

                elif event_name == "error":
                    status_placeholder.empty()
                    st.session_state.error_msg = data.get("message", str(data))
                    st.session_state.analysis_done = True

                elif event_name == "session_end":
                    duration_sec = data.get("duration_sec", "")
                    if duration_sec:
                        status_placeholder.caption(f"✅ Investigation complete ({duration_sec:.1f}s)")
                    else:
                        status_placeholder.markdown("✅ *Investigation complete*")
                    st.session_state.analysis_done = True

            progress_bar.progress(100, text="Analysis complete")
            st.session_state.analysis_running = False
            st.session_state.analysis_done = True
            time.sleep(0.3)
            st.rerun()

        except Exception as e:
            st.session_state.error_msg = str(e)
            st.session_state.analysis_running = False
            st.session_state.analysis_done = True
            st.rerun()


elif st.session_state.analysis_done:
    incident_id = st.session_state.get("_incident_id", "")
    question = st.session_state.get("_question", "")

    # Show the user's question
    if question:
        with st.chat_message("user", avatar="🔴"):
            st.markdown(question)

    # Error display
    if st.session_state.error_msg:
        with st.chat_message("assistant", avatar="🤖"):
            err = st.session_state.error_msg
            sso_service = _is_sso_error(err)
            if sso_service:
                st.error(f"Analysis failed: {err}")
                st.info(_SSO_RECOVERY_INSTRUCTIONS.get(sso_service, _SSO_RECOVERY_INSTRUCTIONS["snow"]))
            else:
                st.error(f"Analysis failed: {err}")
        if st.button("Clear"):
            for k, v in _DEFAULTS.items():
                st.session_state[k] = v
            st.session_state.pop("_question", None)
            st.session_state.pop("_incident_id", None)
            st.rerun()

    # RCA result display
    elif st.session_state.rca_result:
        rca = st.session_state.rca_result

        with st.chat_message("assistant", avatar="🤖"):
            # Answer section
            st.markdown("### Answer")

            # Summary as numbered list (matching prod UI)
            summary = rca.get("summary", "")
            st.markdown(summary)

            # Causal chain
            st.markdown(f"**Trigger:** {rca.get('trigger_event', '')}")
            st.markdown(f"**Immediate Cause:** {rca.get('immediate_cause', '')}")
            st.markdown(f"**Root Cause:** {rca.get('root_cause', '')}")

            # Contributing factors
            factors = rca.get("contributing_factors", [])
            if factors:
                st.markdown("**Contributing Factors:**")
                for f in factors:
                    st.markdown(f"- {f}")

            # Remediation
            st.markdown("**Remediation:**")
            for a in rca.get("remediation_actions", []):
                a_dict = a if isinstance(a, dict) else {"action": str(a)}
                a_type = a_dict.get("type", "tactical")
                st.markdown(f"- [{a_type}] {a_dict.get('action', '')}")

            # Knowledge gaps
            gaps = rca.get("knowledge_gaps", [])
            if gaps:
                st.markdown("**Knowledge Gaps:**")
                for g in gaps:
                    st.markdown(f"- {g}")

            # Confidence
            conf = rca.get("confidence", 0)
            overrides = rca.get("applied_overrides", [])

            if conf >= 0.8:
                conf_color = "🟢"
            elif conf >= 0.6:
                conf_color = "🟡"
            else:
                conf_color = "🔴"
            st.markdown(f"**Confidence:** {conf_color} {conf:.0%}")

            if conf < 0.5:
                st.error("⚠️ Low confidence — this RCA needs human review before any action is taken.")

            if overrides:
                with st.container():
                    st.markdown("**Why was confidence adjusted?**")
                    for o in overrides:
                        rule = o.get("rule", "")
                        reason = o.get("reason", "")
                        raw = o.get("raw", "")
                        cap = o.get("cap", "")
                        raw_str = f"{raw:.0%}" if isinstance(raw, (int, float)) else str(raw)
                        cap_str = f"{cap:.0%}" if isinstance(cap, (int, float)) else str(cap)
                        st.warning(
                            f"**{rule}** — {reason}\n\n"
                            f"Original: {raw_str} → Capped to: {cap_str}",
                            icon="📉",
                        )

            # References section
            st.markdown("### References")
            ref_parts = []
            for ev_list_name in ["trigger_evidence", "immediate_cause_evidence", "root_cause_evidence"]:
                for ev in rca.get(ev_list_name, []):
                    if isinstance(ev, dict):
                        ref_parts.append(f"[{ev.get('source', '')}:{ev.get('evidence_id', '')}]")
            if ref_parts:
                st.markdown(", ".join(ref_parts))

            # Hypotheses (collapsed)
            with st.expander("Hypotheses considered"):
                for h in rca.get("hypotheses_considered", []):
                    verdict = h.get("verdict", "")
                    icon = {"accepted": "✅", "rejected": "❌", "inconclusive": "❓"}.get(verdict, "•")
                    st.markdown(f"{icon} **{h.get('hypothesis', '')}** — {verdict}")
                    st.caption(h.get("rationale", ""))

            # Tool stream (collapsed)
            with st.expander("Tool calls log"):
                for entry in st.session_state.tool_stream:
                    if entry["type"] == "call":
                        st.markdown(f"`{entry['ts']}` **→ {entry['tool']}**")
                    else:
                        icon = "✅" if entry.get("ok", True) else "❌"
                        st.markdown(f"`{entry['ts']}` {icon} ← {entry['tool']}")

            # Raw JSON
            with st.expander("Raw RCA JSON"):
                st.json(rca)

        # ── Feedback row ─────────────────────────────────────────
        st.markdown("**Was this RCA useful? Your rating trains the runbook.**")
        if st.session_state.feedback_given:
            st.success("Thank you for your feedback!")
        else:
            st.text_area(
                "Note (optional)",
                key="fb_note",
                placeholder="What was wrong or missing? Any corrections?",
                height=80,
            )
            fb_cols = st.columns(3)
            with fb_cols[0]:
                if st.button("✓ Spot-on", use_container_width=True):
                    _send_feedback("spot_on")
            with fb_cols[1]:
                if st.button("≈ Close", use_container_width=True):
                    _send_feedback("close")
            with fb_cols[2]:
                if st.button("✗ Incorrect", use_container_width=True):
                    _send_feedback("incorrect")

        # ── Post to ServiceNow ───────────────────────────────────
        with st.expander("📮 Post this RCA to ServiceNow", expanded=False):
            post_cfg = cfg.get("post_to_snow", {})
            min_conf = post_cfg.get("min_confidence", 0.7)

            if conf < min_conf:
                st.warning(
                    f"Posting disabled — confidence {conf:.0%} is below "
                    f"the {min_conf:.0%} threshold."
                )
            else:
                pc1, pc2 = st.columns([3, 1])
                with pc1:
                    st.markdown(f"**Incident number**")
                    st.text(incident_id or rca.get("incident_id", ""))
                with pc2:
                    st.markdown("**Post as**")
                    post_as = st.radio(
                        "Post as",
                        ["Work notes (internal)", "Comments (customer-visible)"],
                        label_visibility="collapsed",
                    )
                    post_as_val = "work_notes" if "Work notes" in post_as else "additional_comments"

                # Preview
                with st.expander("Preview", expanded=True):
                    disclosure_tpl = post_cfg.get("disclosure_template", "")
                    disclosure = disclosure_tpl.format(
                        reviewer_name="[your name]",
                        confidence=f"{conf:.2f}",
                        skills_loaded=", ".join(rca.get("skills_loaded", [])),
                        tool_version="1.0",
                        generated_at=rca.get("generated_at", "unknown"),
                    )
                    from agent.post_to_snow import render_rca_as_text
                    rca_text = render_rca_as_text(rca)
                    st.code(f"=== Automated RCA (generated by RTCE AI) ===\n\n{rca_text}\n\n{disclosure}", language=None)

                with st.form("post_snow_form"):
                    reviewer_name = st.text_input("Your name (required)")
                    ownership = st.checkbox("I have reviewed this RCA and take ownership of its content.")

                    submitted = st.form_submit_button("Post RCA to ServiceNow", type="primary", use_container_width=True)

                    if submitted:
                        if not reviewer_name or len(reviewer_name.strip()) < 2:
                            st.error("Reviewer name required (minimum 2 characters).")
                        elif not ownership:
                            st.error("You must acknowledge ownership.")
                        else:
                            with st.spinner("Posting..."):
                                try:
                                    result = post_rca(
                                        incident_id=incident_id or rca.get("incident_id", ""),
                                        rca_payload=rca,
                                        reviewer_name=reviewer_name,
                                        ownership_acknowledged=ownership,
                                        post_as=post_as_val,
                                        trace_id=st.session_state.trace_id or "",
                                    )
                                    if result.get("ok"):
                                        st.success("RCA posted to ServiceNow!")
                                    else:
                                        st.error(f"Post failed: {result.get('detail', 'Unknown error')}")
                                except Exception as e:
                                    st.error(f"Post failed: {e}")
