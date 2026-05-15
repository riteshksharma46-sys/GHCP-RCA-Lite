"""Onboarding Wizard — step-by-step setup for new applications.

Walks the user through configuring the agent for their application:
  1. Welcome / Quick start
  2. Application Identity
  3. Connections & Credentials
  4. Source Code & Repositories
  5. Universe Setup
  6. Skills Manager
  7. Investigation Hints
  8. Validate & Save
"""

import json
import os
import re
import shutil
import sys
from pathlib import Path

import streamlit as st
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.config import load_config, reset_config_cache

st.set_page_config(page_title="Onboarding Wizard", page_icon="🧙", layout="wide")

st.markdown(
    """<style>
    #MainMenu {visibility: hidden;} footer {visibility: hidden;}
    [data-testid="stToolbar"] {visibility: hidden;}
    .step-card {
        background: var(--secondary-background-color, #f0f2f6);
        border: 1px solid var(--secondary-background-color, #ddd);
        border-radius: 10px; padding: 16px; margin: 6px 0;
    }
    .step-card h4 { margin: 0 0 4px 0; }
    .skill-card {
        background: var(--secondary-background-color, #f0f2f6);
        border: 1px solid var(--secondary-background-color, #ddd);
        border-radius: 8px; padding: 12px; margin: 8px 0;
    }
    .badge-auto { background: #22c55e22; color: #22c55e; padding: 2px 8px;
                   border-radius: 12px; font-size: 0.8em; }
    .badge-manual { background: #3b82f622; color: #3b82f6; padding: 2px 8px;
                    border-radius: 12px; font-size: 0.8em; }
    .badge-off { background: #6b728022; color: #6b7280; padding: 2px 8px;
                 border-radius: 12px; font-size: 0.8em; }
    </style>""",
    unsafe_allow_html=True,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = PROJECT_ROOT / "config.yaml"
PROFILE_PATH = PROJECT_ROOT / "agent" / "guidance" / "agent_profile.yaml"
INVESTIGATION_PATH = PROJECT_ROOT / "agent" / "guidance" / "investigation.yaml"
SKILLS_DIR = PROJECT_ROOT / "skills"

# ── Pre-populate from existing config ──────────────────────────────
def _load_existing_config() -> dict:
    """Read existing config files and return pre-populated onboard_data."""
    d: dict = {}
    try:
        cfg = load_config()
    except Exception:
        return d

    branding = cfg.get("project", {}).get("branding", {})
    d["display_name"] = branding.get("display_name", "")

    # Read from agent_profile.yaml
    if PROFILE_PATH.exists():
        try:
            profile = yaml.safe_load(PROFILE_PATH.read_text(encoding="utf-8")) or {}
            identity = profile.get("identity", {})
            d["display_name"] = d["display_name"] or identity.get("display_name", "")
            d["incident_pattern"] = profile.get("incident_id_pattern", r"(INC\d{7,})")
        except Exception:
            pass

    # Read from investigation.yaml
    if INVESTIGATION_PATH.exists():
        try:
            inv = yaml.safe_load(INVESTIGATION_PATH.read_text(encoding="utf-8")) or {}
            app_info = inv.get("application", {})
            d["app_name"] = app_info.get("name", "")
            d["app_full_name"] = app_info.get("full_name", "")
            d["app_description"] = app_info.get("description", "")
            tech = app_info.get("tech_stack", [])
            if isinstance(tech, list):
                d["tech_stack"] = ", ".join(tech)

            splunk_q = inv.get("splunk", {}).get("default_queries", {})
            d["spl_process_listing"] = splunk_q.get("process_listing", "")
            d["spl_error_search"] = splunk_q.get("error_search", "")

            patterns = inv.get("known_error_patterns", [])
            if patterns:
                d["error_patterns_raw"] = "\n".join(
                    f"{p.get('pattern','')} | {p.get('category','')} | {p.get('guidance','')}"
                    for p in patterns
                )
        except Exception:
            pass

    # Read universes
    univs = cfg.get("universes", {})
    if univs:
        d["multi_universe"] = len(univs) > 1
        d["num_universes"] = len(univs)
        d["universes"] = {}
        for ukey, uval in univs.items():
            d["universes"][ukey] = {
                "label": uval.get("label", ukey),
                "enabled": uval.get("enabled", True),
                "capabilities": uval.get("capabilities", {}),
            }
        d["default_universe"] = cfg.get("default_universe", list(univs.keys())[0])

        # Splunk hosts from default universe
        default_u = d["default_universe"]
        default_splunk = univs.get(default_u, {}).get("splunk", {})
        d["splunk_hosts"] = ", ".join(default_splunk.get("hosts", []))
        d["splunk_indexes"] = ", ".join(default_splunk.get("default_indexes", []))

        # Source code from default universe
        sc = univs.get(default_u, {}).get("source_code", {})
        d["source_mode"] = sc.get("mode", "local")
        d["repos_root"] = sc.get("repos_root", "./data/repos")
        d["bitbucket_project"] = sc.get("bitbucket_project", "")
        repos = sc.get("repos", [])
        if repos:
            lines = []
            for r in repos:
                if isinstance(r, dict):
                    # "master" is a UI placeholder default for display purposes
                    lines.append(f"{r.get('name','')}, {r.get('path','')}, {r.get('branch','master')}")
            d["repos_raw"] = "\n".join(lines)
            d["_repos_loaded"] = True

        # Control-M from default universe
        ctm = univs.get(default_u, {}).get("controlm", {})
        d["controlm_mode"] = ctm.get("mode", "none")
        d["controlm_xml_path"] = ctm.get("xml_path", "")
        d["controlm_repo"] = ctm.get("repo", "")

    return d


# ── Session state defaults ──────────────────────────────────────────
if "onboard_step" not in st.session_state:
    st.session_state.onboard_step = 0
if "onboard_data" not in st.session_state:
    st.session_state.onboard_data = _load_existing_config()

STEPS = [
    ("Welcome", "👋"),
    ("App Identity", "🏷️"),
    ("Connections", "🔌"),
    ("Repositories", "📦"),
    ("Universes", "🌐"),
    ("Skills", "🧩"),
    ("Investigation", "🔍"),
    ("Save", "✅"),
]


# ── Step indicator (clickable) ──────────────────────────────────────
def _step_indicator():
    cols = st.columns(len(STEPS))
    for i, (col, (name, icon)) in enumerate(zip(cols, STEPS)):
        with col:
            if i < st.session_state.onboard_step:
                if st.button(f"✓ {name}", key=f"step_nav_{i}", use_container_width=True):
                    st.session_state.onboard_step = i
                    st.rerun()
            elif i == st.session_state.onboard_step:
                st.button(f"{icon} {name}", key=f"step_nav_{i}", type="primary",
                          use_container_width=True, disabled=True)
            else:
                st.button(f"{i+1}. {name}", key=f"step_nav_{i}",
                          use_container_width=True, disabled=True)


def _nav_buttons(can_finish=False, next_label="Next →", back_label="← Back"):
    c1, c2, c3 = st.columns([1, 6, 1])
    with c1:
        if st.session_state.onboard_step > 0:
            if st.button(back_label):
                st.session_state.onboard_step -= 1
                st.rerun()
    with c3:
        if can_finish:
            if st.button("Save & Finish ✓", type="primary"):
                return "finish"
        else:
            if st.button(next_label, type="primary"):
                st.session_state.onboard_step += 1
                st.rerun()
    return None


# ── Helper: load all skills from disk ────────────────────────────────
def _load_skills_from_disk() -> list[dict]:
    """Read all .md files in skills/ and parse their frontmatter."""
    skills = []
    if not SKILLS_DIR.exists():
        return skills
    for f in sorted(SKILLS_DIR.glob("*.md")):
        text = f.read_text(encoding="utf-8")
        fm_match = re.match(r"^---\n(.*?)\n---", text, re.DOTALL)
        if not fm_match:
            continue
        fm = {}
        for line in fm_match.group(1).split("\n"):
            parts = line.split(":", 1)
            if len(parts) == 2:
                key = parts[0].strip()
                val = parts[1].strip()
                if val.startswith("["):
                    try:
                        val = json.loads(val.replace("'", '"'))
                    except Exception:
                        val = [v.strip().strip("\"'") for v in val.strip("[]").split(",")]
                elif val == "true":
                    val = True
                elif val == "false":
                    val = False
                fm[key] = val
        body = text[fm_match.end():].strip()
        # Extract first paragraph as preview
        preview = ""
        for line in body.split("\n"):
            stripped = line.strip()
            if stripped and not stripped.startswith("#"):
                preview = stripped[:120]
                break
        skills.append({
            "file": f.name,
            "name": fm.get("name", f.stem),
            "description": fm.get("description", ""),
            "triggers": fm.get("triggers", []),
            "universe": fm.get("universe", []),
            "auto_load": fm.get("auto_load", False),
            "version": fm.get("version", 1),
            "preview": preview,
            "body": body,
        })
    return skills


# ══════════════════════════════════════════════════════════════════════
# Step 0: Welcome
# ══════════════════════════════════════════════════════════════════════
def step_welcome():
    st.subheader("👋 Welcome to the Onboarding Wizard")

    st.markdown("""
    This wizard will help you set up the AI agent for **your** application in a few minutes.

    **What you'll need handy:**
    """)

    col1, col2 = st.columns(2)
    with col1:
        st.markdown("""
        <div class="step-card">
        <h4>📋 Application info</h4>
        App name, description, tech stack
        </div>
        """, unsafe_allow_html=True)
        st.markdown("""
        <div class="step-card">
        <h4>🔑 Access credentials</h4>
        Splunk token, Bitbucket PAT, ServiceNow URL
        </div>
        """, unsafe_allow_html=True)
    with col2:
        st.markdown("""
        <div class="step-card">
        <h4>📦 Repository details</h4>
        Bitbucket project name, repo names, branches
        </div>
        """, unsafe_allow_html=True)
        st.markdown("""
        <div class="step-card">
        <h4>🧩 Skills to install</h4>
        SPL queries, investigation patterns (we have templates!)
        </div>
        """, unsafe_allow_html=True)

    st.info(
        "**Don't have everything?** That's fine — you can skip steps and come back later. "
        "Each step saves independently."
    )

    _nav_buttons(next_label="Let's get started →")


# ══════════════════════════════════════════════════════════════════════
# Step 1: Application Identity
# ══════════════════════════════════════════════════════════════════════
def step_identity():
    st.subheader("🏷️ Application Identity")
    st.caption("Tell us about the application this agent will support.")

    d = st.session_state.onboard_data

    col1, col2 = st.columns(2)
    with col1:
        d["app_name"] = st.text_input(
            "Application short name *",
            value=d.get("app_name", ""),
            placeholder="e.g. RTCE, PayHub, BatchOps",
            help="This is used throughout the UI and in prompts.",
        )
        d["app_full_name"] = st.text_input(
            "Full application name",
            value=d.get("app_full_name", ""),
            placeholder="e.g. Real-Time Clearing Engine",
        )
    with col2:
        d["display_name"] = st.text_input(
            "Agent display name",
            value=d.get("display_name", f"{d.get('app_name', '')} AI Lite".strip()),
            placeholder="e.g. RTCE AI Lite",
            help="Shown in the header and branding.",
        )
        d["tech_stack"] = st.text_input(
            "Tech stack (comma-separated)",
            value=d.get("tech_stack", ""),
            placeholder="e.g. Java, Oracle, Control-M, Linux",
            help="Helps the agent understand your environment.",
        )

    d["app_description"] = st.text_area(
        "Brief description",
        value=d.get("app_description", ""),
        placeholder="What does this application do? (1-2 sentences)",
        height=80,
    )

    with st.expander("Advanced", expanded=False):
        d["incident_pattern"] = st.text_input(
            "Incident ID regex pattern",
            value=d.get("incident_pattern", r"(INC\d{7,})"),
            help="Regex to detect incident IDs in user questions. Default matches ServiceNow INC numbers.",
        )

    if not d.get("app_name"):
        st.info("Enter at least an application short name to continue.")
        return

    _nav_buttons()


# ══════════════════════════════════════════════════════════════════════
# Step 2: Connections & Credentials
# ══════════════════════════════════════════════════════════════════════
def step_connections():
    st.subheader("🔌 Connections & Credentials")
    st.caption(
        "Set up connections to your data sources. "
        "Credentials are stored securely in your **OS keyring** (not in config files)."
    )

    _SERVICES = [
        {
            "name": "Splunk",
            "icon": "🔍",
            "required": True,
            "why": "Used to search application logs, process listings, and infrastructure metrics.",
            "keys": [
                {"key": "SPLUNK_HOST", "label": "Splunk REST API host", "placeholder": "splunk.corp.com", "secret": False},
                {"key": "SPLUNK_TOKEN", "label": "Bearer token", "placeholder": "your-splunk-token", "secret": True},
            ],
        },
        {
            "name": "ServiceNow",
            "icon": "🎫",
            "required": True,
            "why": "Fetches incident tickets, past incidents, KB articles, and posts RCA results.",
            "keys": [
                {"key": "SERVICENOW_BASE_URL", "label": "Instance URL", "placeholder": "https://yourcompany.service-now.com", "secret": False},
            ],
        },
        {
            "name": "Bitbucket",
            "icon": "📦",
            "required": True,
            "why": "Reads source code, Control-M job definitions, and recent commits.",
            "keys": [
                {"key": "BITBUCKET_BASE_URL", "label": "Server URL", "placeholder": "https://bitbucket.corp.com", "secret": False},
                {"key": "BITBUCKET_USERNAME", "label": "Username", "placeholder": "your.username", "secret": False},
                {"key": "BITBUCKET_TOKEN", "label": "Personal access token", "placeholder": "your-bitbucket-pat", "secret": True},
            ],
        },
        {
            "name": "Jira",
            "icon": "📝",
            "required": False,
            "why": "Optional — links incidents to Jira tickets for tracking.",
            "keys": [
                {"key": "JIRA_BASE_URL", "label": "Jira URL", "placeholder": "https://jira.corp.com", "secret": False},
                {"key": "JIRA_PAT", "label": "Personal access token", "placeholder": "your-jira-pat", "secret": True},
            ],
        },
        {
            "name": "Confluence",
            "icon": "📚",
            "required": False,
            "why": "Optional — searches Confluence for runbooks and documentation.",
            "keys": [
                {"key": "CONFLUENCE_BASE_URL", "label": "Confluence URL", "placeholder": "https://confluence.corp.com", "secret": False},
                {"key": "CONFLUENCE_PAT", "label": "Personal access token", "placeholder": "your-confluence-pat", "secret": True},
            ],
        },
    ]

    try:
        import keyring as _kr
        from agent.config import KEYRING_SERVICE
    except ImportError:
        st.error("**keyring** package not installed. Run: `pip install keyring`")
        _nav_buttons()
        return

    for svc in _SERVICES:
        req_tag = " *(required)*" if svc["required"] else " *(optional)*"
        with st.expander(f"{svc['icon']} **{svc['name']}**{req_tag}", expanded=svc["required"]):
            st.caption(svc["why"])

            all_set = True
            for key_info in svc["keys"]:
                key = key_info["key"]
                existing = _kr.get_password(KEYRING_SERVICE, key)
                if not existing:
                    all_set = False

                c1, c2, c3 = st.columns([4, 4, 1])
                with c1:
                    if existing:
                        masked = existing[:4] + "•••" if len(existing) > 4 else "•••"
                        st.markdown(f"**{key_info['label']}** — `{masked}`")
                    else:
                        st.markdown(f"**{key_info['label']}** — :red[not set]")
                with c2:
                    st.text_input(
                        key_info["label"],
                        type="password" if key_info["secret"] else "default",
                        key=f"ob_cred_{key}",
                        label_visibility="collapsed",
                        placeholder=key_info["placeholder"],
                    )
                with c3:
                    if st.button("Save", key=f"ob_save_{key}"):
                        new_val = st.session_state.get(f"ob_cred_{key}", "")
                        if new_val and new_val.strip():
                            _kr.set_password(KEYRING_SERVICE, key, new_val.strip())
                            st.success("Saved!")
                            st.rerun()
                        else:
                            st.warning("Empty")

            if all_set:
                st.success(f"All {svc['name']} credentials are configured.")

    _nav_buttons()


# ══════════════════════════════════════════════════════════════════════
# Step 3: Source Code & Repositories
# ══════════════════════════════════════════════════════════════════════
def step_repositories():
    st.subheader("📦 Source Code & Repositories")
    st.caption(
        "Tell the agent where your code lives so it can read scripts, "
        "trace function calls, and check recent commits during investigations."
    )

    d = st.session_state.onboard_data

    source_mode = st.radio(
        "How does the agent access source code?",
        ["Local clone (files on this machine)", "Live Bitbucket (fetched on demand)"],
        index=0 if d.get("source_mode", "local") == "local" else 1,
        horizontal=True,
    )
    d["source_mode"] = "local" if "Local" in source_mode else "live_bitbucket"

    if d["source_mode"] == "local":
        d["repos_root"] = st.text_input(
            "Local repos root directory",
            value=d.get("repos_root", "./data/repos"),
            help="Path where git repos are cloned on this machine.",
        )
    else:
        d["bitbucket_project"] = st.text_input(
            "Bitbucket project key",
            value=d.get("bitbucket_project", ""),
            placeholder="e.g. RTCE, PAYMENT_BATCH",
            help="The Bitbucket project that contains your repos.",
        )

    st.markdown("**Repositories**")
    st.caption("Add the repos the agent should be able to read. One per line: `name, path, branch`")

    repos_raw = d.get("repos_raw", "")
    if not repos_raw and not d.get("_repos_loaded"):
        # Pre-populate from existing config
        cfg = load_config()
        for ukey, uval in cfg.get("universes", {}).items():
            sc = uval.get("source_code", {})
            for repo in sc.get("repos", []):
                if isinstance(repo, dict):
                    # "master" is a UI placeholder default for display purposes
                    repos_raw += f"{repo.get('name', '')}, {repo.get('path', '')}, {repo.get('branch', 'master')}\n"
        d["_repos_loaded"] = True

    d["repos_raw"] = st.text_area(
        "Repositories (name, path, branch)",
        value=repos_raw,
        placeholder="rtce-batch, rtce-batch, master\npayment-engine, payment-engine, main",
        height=120,
        label_visibility="collapsed",
    )

    st.markdown("**Control-M Job Definitions**")
    ctm_options = ["Local directory", "Bitbucket repo", "Not applicable"]
    ctm_default = 0
    existing_ctm = d.get("controlm_mode", "local")
    if existing_ctm == "live_bitbucket":
        ctm_default = 1
    elif existing_ctm == "none":
        ctm_default = 2
    ctm_mode = st.radio(
        "Where are Control-M XML plans?",
        ctm_options,
        index=ctm_default,
        horizontal=True,
        key="ctm_mode_radio",
    )

    if "Local" in ctm_mode:
        d["controlm_mode"] = "local"
        d["controlm_xml_path"] = st.text_input(
            "Path to Control-M XML files",
            value=d.get("controlm_xml_path", "./data/controlm_xml"),
        )
    elif "Bitbucket" in ctm_mode:
        d["controlm_mode"] = "live_bitbucket"
        d["controlm_repo"] = st.text_input(
            "Bitbucket repo name for Control-M plans",
            value=d.get("controlm_repo", ""),
            placeholder="e.g. CONTROLM_PLANS",
        )
    else:
        d["controlm_mode"] = "none"

    _nav_buttons()


# ══════════════════════════════════════════════════════════════════════
# Step 4: Universe Setup
# ══════════════════════════════════════════════════════════════════════
def step_universes():
    st.subheader("🌐 Universe Setup")

    st.info(
        "**What is a universe?** A 'universe' represents a version or environment of your application. "
        "Most teams need **just one**. Use multiple universes only if you run major versions side-by-side "
        "(e.g. v4.9 legacy and v5.3 new)."
    )

    d = st.session_state.onboard_data

    multi = st.toggle(
        "Enable multiple universes",
        value=d.get("multi_universe", False),
    )
    d["multi_universe"] = multi

    if not multi:
        st.success("Single universe mode — all queries go to one environment.")
        # Preserve the existing universe key if there's exactly one already configured,
        # so we don't orphan its collections. Only fall back to "default" for fresh configs.
        existing_cfg = load_config()
        existing_universes = existing_cfg.get("universes", {})
        if len(existing_universes) == 1:
            uni_key = list(existing_universes.keys())[0]
        else:
            uni_key = "default"
        d["universes"] = {
            uni_key: {
                "label": d.get("app_name", "Default"),
                "enabled": True,
                "capabilities": {"rca": True, "knowledge_search": True, "ingestion": True},
            }
        }
        d["default_universe"] = uni_key

        st.markdown("**Splunk Configuration**")
        col1, col2 = st.columns(2)
        with col1:
            hosts = st.text_input(
                "Splunk hosts (comma-separated)",
                value=d.get("splunk_hosts", ""),
                placeholder="e.g. server1.corp.com, server2.corp.com",
                help="Servers where Splunk forwarders collect your app logs.",
            )
            d["splunk_hosts"] = hosts
        with col2:
            indexes = st.text_input(
                "Splunk indexes (comma-separated)",
                value=d.get("splunk_indexes", ""),
                placeholder="e.g. prod_applog",
                help="The Splunk indexes that contain your application logs.",
            )
            d["splunk_indexes"] = indexes
    else:
        existing_keys = list(d.get("universes", {}).keys())
        default_num = max(len(existing_keys), 2)
        num = st.number_input("How many universes?", min_value=2, max_value=5, value=d.get("num_universes", default_num))
        d["num_universes"] = num
        d["universes"] = d.get("universes", {})

        for i in range(num):
            existing_key = existing_keys[i] if i < len(existing_keys) else f"univ_{i+1}"
            existing_univ = d["universes"].get(existing_key, {})

            with st.expander(f"Universe {i + 1}: {existing_univ.get('label', existing_key)}", expanded=True):
                key = st.text_input(
                    "Universe key",
                    value=existing_key,
                    key=f"ukey_{i}",
                )
                label = st.text_input(
                    "Label",
                    value=existing_univ.get("label", ""),
                    key=f"ulabel_{i}",
                    placeholder="e.g. Legacy (4.9)",
                )
                rca_default = existing_univ.get("capabilities", {}).get("rca", True)
                rca_on = st.checkbox("RCA enabled", value=rca_default, key=f"urca_{i}")
                d["universes"][key] = {
                    "label": label or key,
                    "enabled": True,
                    "capabilities": {"rca": rca_on, "knowledge_search": True, "ingestion": True},
                }

        d["default_universe"] = list(d["universes"].keys())[0] if d["universes"] else "default"

    _nav_buttons()


# ══════════════════════════════════════════════════════════════════════
# Step 5: Skills Manager
# ══════════════════════════════════════════════════════════════════════
def step_skills():
    st.subheader("🧩 Skills Manager")
    st.caption(
        "Skills teach the agent **how** to investigate your application. "
        "Each skill is a set of instructions, SPL queries, or patterns the agent follows."
    )

    d = st.session_state.onboard_data
    skills = _load_skills_from_disk()
    cfg = load_config()
    auto_load_cfg = cfg.get("skills", {}).get("auto_load", [])

    if "skill_modes" not in d:
        d["skill_modes"] = {}
        for s in skills:
            if s["name"] in auto_load_cfg:
                d["skill_modes"][s["name"]] = "auto"
            elif s.get("auto_load"):
                d["skill_modes"][s["name"]] = "auto"
            else:
                d["skill_modes"][s["name"]] = "on-demand"

    # ── Installed skills ────────────────────────────────────────
    st.markdown("### Installed Skills")

    if not skills:
        st.warning("No skill files found in `./skills/`. Create one below!")
    else:
        for s in skills:
            mode = d["skill_modes"].get(s["name"], "on-demand")
            mode_badge = {
                "auto": '<span class="badge-auto">AUTO-LOAD</span>',
                "on-demand": '<span class="badge-manual">ON-DEMAND</span>',
                "disabled": '<span class="badge-off">DISABLED</span>',
            }.get(mode, "")

            with st.expander(f"**{s['name']}** {mode_badge}  —  {s['description'][:80]}", expanded=False):
                st.caption(s["description"])

                if s["triggers"]:
                    triggers_str = ", ".join(f"`{t}`" for t in s["triggers"])
                    st.markdown(f"**Triggers:** {triggers_str}")
                if s["universe"]:
                    skill_univs = s["universe"] if isinstance(s["universe"], list) else [s["universe"]]
                    cfg_univs = cfg.get("universes", {})
                    univ_str = ", ".join(
                        cfg_univs.get(u, {}).get("label", u) for u in skill_univs
                    )
                    st.markdown(f"**Universes:** {univ_str}")

                new_mode = st.radio(
                    "Load mode",
                    ["auto", "on-demand", "disabled"],
                    index=["auto", "on-demand", "disabled"].index(mode),
                    horizontal=True,
                    key=f"skill_mode_{s['name']}",
                    help="**Auto**: loaded for every query. **On-demand**: user picks it in the sidebar. **Disabled**: hidden.",
                )
                d["skill_modes"][s["name"]] = new_mode

                with st.expander("Preview content", expanded=False):
                    st.markdown(s["body"][:2000])

    # ── Create new skill ────────────────────────────────────────
    st.markdown("---")
    st.markdown("### Create a New Skill")
    st.caption(
        "A skill is a markdown file with SPL queries, investigation steps, or reference data. "
        "The agent reads it as instructions."
    )

    with st.expander("Create new skill", expanded=False):
        new_name = st.text_input(
            "Skill name (lowercase, underscores)",
            placeholder="e.g. server_performance, payment_batch_jobs",
            key="new_skill_name",
        )
        new_desc = st.text_input(
            "Description",
            placeholder="e.g. SPL queries for server CPU, memory, disk, and load metrics",
            key="new_skill_desc",
        )
        new_triggers = st.text_input(
            "Trigger keywords (comma-separated)",
            placeholder="e.g. cpu, memory, disk, performance, server",
            key="new_skill_triggers",
            help="When the user's question contains these words, this skill is suggested.",
        )

        # Universe picker
        universes_cfg = cfg.get("universes", {})
        univ_options = list(universes_cfg.keys()) if universes_cfg else ["default"]
        univ_labels = {u: universes_cfg.get(u, {}).get("label", u) for u in univ_options}
        new_universe = st.multiselect(
            "Available in universes",
            univ_options,
            default=univ_options,
            format_func=lambda u: univ_labels.get(u, u),
            key="new_skill_universe",
        )

        new_auto = st.radio(
            "Load mode",
            ["auto", "on-demand"],
            horizontal=True,
            key="new_skill_auto",
            help="**Auto**: included in every query. **On-demand**: user selects it when needed.",
        )

        # Template selector
        template = st.selectbox(
            "Start from a template",
            ["Blank", "SPL Queries (server metrics)", "Investigation Protocol", "Reference Data"],
            key="new_skill_template",
        )

        template_content = ""
        if template == "SPL Queries (server metrics)":
            template_content = """# Server Performance Queries

## CPU Usage by Host

```spl
index=os_metrics sourcetype=cpu host IN ({hosts}) earliest={earliest} latest=now
| stats avg(pctIdle) as avg_idle, min(pctIdle) as min_idle by host
| eval avg_cpu_used=round(100-avg_idle, 1)
| eval max_cpu_used=round(100-min_idle, 1)
| table host avg_cpu_used max_cpu_used
```

## Memory Usage

```spl
index=os_metrics sourcetype=vmstat host IN ({hosts}) earliest={earliest} latest=now
| stats avg(memUsedPct) as avg_mem_pct, max(memUsedPct) as max_mem_pct by host
| eval avg_mem_pct=round(avg_mem_pct, 1)
| table host avg_mem_pct max_mem_pct
```

## Disk Usage (>70%)

```spl
index=os_metrics sourcetype=df host IN ({hosts}) earliest={earliest} latest=now
| stats max(UsePct) as max_disk_pct by host, Filesystem
| where max_disk_pct > 70
| table host Filesystem max_disk_pct
```

## Load Average

```spl
index=os_metrics sourcetype=vmstat host IN ({hosts}) earliest={earliest} latest=now
| stats avg(loadavg1) as avg_load_1m, max(loadavg1) as max_load_1m by host
| eval avg_load_1m=round(avg_load_1m, 2)
| table host avg_load_1m max_load_1m
```

## How to use these

Use `{hosts}` as a placeholder — the agent replaces it with the actual server hostnames.
Use `{earliest}` for the time range start (e.g. `-1h`, `-24h`).
"""
        elif template == "Investigation Protocol":
            template_content = """# Investigation Protocol for [Your Service]

## When to use this skill

Use this protocol when investigating failures in [describe the service/component].

## Step 1: Get the incident context

1. Fetch the ServiceNow ticket and read the description.
2. Note the failure time, affected service, and any error codes.

## Step 2: Check logs

Search Splunk for errors around the failure time:

```spl
index=prod_applog host IN ({hosts}) earliest="{failure_time}-30m" latest="{failure_time}+1h"
(ERROR OR FATAL OR Exception)
| stats count by sourcetype source
| sort -count
```

## Step 3: Check the process

```spl
index=prod_applog sourcetype IN (ps, ps_ext) host IN ({hosts})
ARGS="*{script_name}*"
| sort _time
| table _time, host, USER, COMMAND, ARGS, PID, ELAPSED
```

## Step 4: Analyze and conclude

- Correlate the error with recent code changes.
- Check if this has happened before (search past incidents).
- Provide root cause and remediation.
"""
        elif template == "Reference Data":
            template_content = """# Reference Data for [Your Service]

## Servers

| Hostname | Role | Environment |
|----------|------|-------------|
| server1.corp.com | Primary | Production |
| server2.corp.com | Standby | DR |

## Key Indexes

| Index | Contents | Use for |
|-------|----------|---------|
| prod_applog | Application logs | Error search |

## Common Error Codes

| Code | Meaning | Action |
|------|---------|--------|
| ORA-00001 | Unique constraint violation | Check for duplicate keys |

## Important Paths

- Application home: `/opt/app/myservice`
- Log directory: `/var/log/myservice`
- Config: `/etc/myservice/config.yaml`
"""

        new_content = st.text_area(
            "Skill content (Markdown with SPL code blocks)",
            value=template_content,
            height=350,
            key="new_skill_content",
            help="Write instructions, SPL queries, or reference data. Use ```spl``` for Splunk queries.",
        )

        if st.button("Install Skill", type="primary", key="install_skill"):
            if not new_name or not new_name.strip():
                st.error("Skill name is required.")
            elif not re.match(r"^[a-z][a-z0-9_]*$", new_name.strip()):
                st.error("Skill name must be lowercase letters, numbers, and underscores.")
            elif not new_content.strip():
                st.error("Skill content cannot be empty.")
            else:
                name = new_name.strip()
                triggers_list = [t.strip() for t in new_triggers.split(",") if t.strip()] if new_triggers else []
                universe_list = new_universe if new_universe else ["default"]

                frontmatter = (
                    f"---\n"
                    f"name: {name}\n"
                    f"description: {new_desc or name}\n"
                    f"triggers: {json.dumps(triggers_list)}\n"
                    f"universe: {json.dumps(universe_list)}\n"
                    f"version: 1\n"
                    f"auto_load: {'true' if new_auto == 'auto' else 'false'}\n"
                    f"---\n\n"
                )

                skill_path = SKILLS_DIR / f"{name}.md"
                SKILLS_DIR.mkdir(parents=True, exist_ok=True)
                skill_path.write_text(frontmatter + new_content.strip() + "\n", encoding="utf-8")

                d["skill_modes"][name] = "auto" if new_auto == "auto" else "on-demand"

                st.success(f"Skill **{name}** installed to `skills/{name}.md`!")
                st.rerun()

    _nav_buttons()


# ══════════════════════════════════════════════════════════════════════
# Step 6: Investigation Hints
# ══════════════════════════════════════════════════════════════════════
def step_investigation():
    st.subheader("🔍 Investigation Hints")
    st.caption(
        "Help the agent understand **how** to investigate incidents for your application. "
        "These become part of the system prompt the agent reads before every investigation."
    )

    d = st.session_state.onboard_data

    st.markdown("**Sample Splunk Queries**")
    st.caption(
        "Provide example SPL queries the agent should use as starting points. "
        "Use `{host}` and `{script}` as placeholders — the agent fills them in."
    )
    col1, col2 = st.columns(2)
    with col1:
        d["spl_process_listing"] = st.text_area(
            "Process listing query",
            value=d.get("spl_process_listing", 'index=prod_applog sourcetype IN (ps, ps_ext) host IN ({host}) ARGS="*{script}*"'),
            height=100,
            help="Used to check if a script/job was actually running.",
        )
    with col2:
        d["spl_error_search"] = st.text_area(
            "Error search query",
            value=d.get("spl_error_search", 'index=prod_applog host IN ({host}) (ERROR OR FATAL OR Exception) "{script}"'),
            height=100,
            help="Used to find error messages around the failure time.",
        )

    st.markdown("**Known Error Patterns**")
    st.caption(
        "Common error signatures the agent should recognize immediately. "
        "Format: `pattern | category | what to do`"
    )
    d["error_patterns_raw"] = st.text_area(
        "Error patterns",
        value=d.get("error_patterns_raw",
                     "ORA-00001 | database | Unique constraint violation — check for duplicate key\n"
                     "java.lang.OutOfMemoryError | jvm | Heap exhaustion — check -Xmx settings"),
        height=120,
        label_visibility="collapsed",
    )

    st.markdown("**Behavioral Notes**")
    st.caption("Extra instructions the agent should always follow.")
    d["extra_behavioral"] = st.text_area(
        "Additional instructions for the agent",
        value=d.get("extra_behavioral", ""),
        placeholder="e.g. 'Always check the batch scheduler logs before concluding a job didn't run.'",
        height=100,
    )

    _nav_buttons()


# ══════════════════════════════════════════════════════════════════════
# Step 7: Validate & Save
# ══════════════════════════════════════════════════════════════════════
def step_validate_save():
    st.subheader("✅ Review & Save")

    d = st.session_state.onboard_data

    # ── Summary cards ─────────────────────────────────────────
    st.markdown("### Configuration Summary")

    col1, col2, col3 = st.columns(3)
    with col1:
        st.markdown(f"""
        <div class="step-card">
        <h4>🏷️ Application</h4>
        <strong>{d.get('app_name', '—')}</strong><br>
        {d.get('app_full_name', '')}<br>
        Display: {d.get('display_name', '—')}
        </div>
        """, unsafe_allow_html=True)
    with col2:
        num_univ = len(d.get("universes", {}))
        st.markdown(f"""
        <div class="step-card">
        <h4>🌐 Universes</h4>
        <strong>{num_univ}</strong> universe{'s' if num_univ != 1 else ''}<br>
        Mode: {'Multi' if d.get('multi_universe') else 'Single'}<br>
        Tech: {d.get('tech_stack', '—')}
        </div>
        """, unsafe_allow_html=True)
    with col3:
        skill_modes = d.get("skill_modes", {})
        auto_count = sum(1 for v in skill_modes.values() if v == "auto")
        ondemand_count = sum(1 for v in skill_modes.values() if v == "on-demand")
        st.markdown(f"""
        <div class="step-card">
        <h4>🧩 Skills</h4>
        <strong>{auto_count}</strong> auto-loaded<br>
        <strong>{ondemand_count}</strong> on-demand<br>
        {auto_count + ondemand_count} total active
        </div>
        """, unsafe_allow_html=True)

    # ── Skills summary ────────────────────────────────────────
    if skill_modes:
        with st.expander("Skills configuration detail", expanded=False):
            for name, mode in sorted(skill_modes.items()):
                badge = {"auto": "🟢 auto", "on-demand": "🔵 on-demand", "disabled": "⚫ disabled"}.get(mode, mode)
                st.markdown(f"- **{name}** — {badge}")

    # ── Connection check ──────────────────────────────────────
    st.markdown("### Connection Check")
    st.caption("Verify your credentials work before saving.")

    if st.button("Run connection check", type="secondary", use_container_width=True):
        with st.spinner("Checking connections..."):
            try:
                from agent.orchestrator_client import get_preflight, health_check
                h = health_check()
                if h.get("ok"):
                    st.success("Orchestrator: connected")
                else:
                    st.warning("Orchestrator: not responding — start it with `node scripts/copilot_orchestrator.mjs`")
            except Exception as e:
                st.error(f"Orchestrator: {e}")

            try:
                pf = get_preflight()
                for name, info in pf.get("integrations", {}).items():
                    status = info.get("status", "unknown") if isinstance(info, dict) else "unknown"
                    if status == "ok":
                        st.success(f"{name}: connected")
                    else:
                        detail = info.get("detail", "") if isinstance(info, dict) else ""
                        st.warning(f"{name}: {status} — {detail}")
            except Exception as e:
                st.warning(f"Preflight check failed: {e}")

    st.markdown("---")

    result = _nav_buttons(can_finish=True)

    if result == "finish":
        _save_config(d)
        st.success("Configuration saved! Restart the application to apply changes.")
        st.balloons()
        st.session_state.onboard_step = 0
        st.session_state.onboard_data = {}


# ══════════════════════════════════════════════════════════════════════
# Save logic
# ══════════════════════════════════════════════════════════════════════
def _save_config(d: dict):
    """Write onboarding data to config files."""

    # Backup existing configs before overwriting
    for p in [CONFIG_PATH, PROFILE_PATH, INVESTIGATION_PATH]:
        if p.exists():
            shutil.copy2(p, p.with_suffix(p.suffix + ".bak"))

    # 1. Update agent_profile.yaml
    profile = {}
    if PROFILE_PATH.exists():
        profile = yaml.safe_load(PROFILE_PATH.read_text(encoding="utf-8")) or {}

    profile.setdefault("identity", {})
    profile["identity"]["display_name"] = d.get("display_name", "AI Lite")
    profile["identity"]["tagline"] = f"RCA + support assistant for {d.get('app_name', 'your app')}"
    profile["identity"]["banner"] = f"Ask anything about {d.get('app_name', 'your application')}"
    profile["incident_id_pattern"] = d.get("incident_pattern", r"(INC\d{7,})")

    if d.get("extra_behavioral"):
        existing = profile.get("behavioral_instructions", "")
        if d["extra_behavioral"] not in existing:
            profile["behavioral_instructions"] = existing + "\n  " + d["extra_behavioral"]

    PROFILE_PATH.parent.mkdir(parents=True, exist_ok=True)
    PROFILE_PATH.write_text(yaml.dump(profile, default_flow_style=False, sort_keys=False), encoding="utf-8")

    # 2. Update investigation.yaml
    inv = {}
    if INVESTIGATION_PATH.exists():
        inv = yaml.safe_load(INVESTIGATION_PATH.read_text(encoding="utf-8")) or {}

    inv.setdefault("application", {})
    inv["application"]["name"] = d.get("app_name", "")
    inv["application"]["full_name"] = d.get("app_full_name", "")
    inv["application"]["description"] = d.get("app_description", "")
    if d.get("tech_stack"):
        inv["application"]["tech_stack"] = [t.strip() for t in d["tech_stack"].split(",") if t.strip()]

    inv.setdefault("splunk", {})
    inv["splunk"].setdefault("default_queries", {})
    if d.get("spl_process_listing"):
        inv["splunk"]["default_queries"]["process_listing"] = d["spl_process_listing"]
    if d.get("spl_error_search"):
        inv["splunk"]["default_queries"]["error_search"] = d["spl_error_search"]

    if d.get("error_patterns_raw"):
        patterns = []
        for line in d["error_patterns_raw"].strip().split("\n"):
            parts = [p.strip() for p in line.split("|")]
            if len(parts) >= 3:
                patterns.append({"pattern": parts[0], "category": parts[1], "guidance": parts[2]})
        if patterns:
            inv["known_error_patterns"] = patterns

    INVESTIGATION_PATH.parent.mkdir(parents=True, exist_ok=True)
    INVESTIGATION_PATH.write_text(yaml.dump(inv, default_flow_style=False, sort_keys=False), encoding="utf-8")

    # 3. Update config.yaml — merge, not replace
    if CONFIG_PATH.exists():
        config = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}
    else:
        config = {}

    if d.get("universes"):
        config.setdefault("universes", {})
        for ukey, uval in d["universes"].items():
            existing = config["universes"].get(ukey, {})
            existing["label"] = uval.get("label", ukey)
            existing["enabled"] = True
            existing["capabilities"] = uval.get("capabilities", {"rca": True, "knowledge_search": True, "ingestion": True})
            # For vendor_docs defaults, prefer settings from an existing universe
            # as a template rather than hardcoding values.
            _all_univs = config.get("universes", {})
            _template_vd = {}
            for _euk, _euv in _all_univs.items():
                if "vendor_docs" in _euv:
                    _template_vd = _euv["vendor_docs"]
                    break
            existing.setdefault("vendor_docs", {
                "collection": f"vendor_docs_{ukey}",
                "ingest_path": f"./data/vendor_docs/{ukey}",
                "chunk_size_tokens": _template_vd.get("chunk_size_tokens", 500),
                "chunk_overlap_tokens": _template_vd.get("chunk_overlap_tokens", 50),
                "include_extensions": _template_vd.get("include_extensions",
                    [".pdf", ".docx", ".md", ".markdown", ".html", ".htm", ".txt"]),
            })
            existing.setdefault("feedback_runbook", {"collection": f"feedback_runbook_{ukey}"})

            # Source code config
            if d.get("source_mode"):
                existing["source_code"] = existing.get("source_code", {})
                existing["source_code"]["mode"] = d["source_mode"]
                if d["source_mode"] == "local":
                    existing["source_code"]["repos_root"] = d.get("repos_root", "./data/repos")
                else:
                    existing["source_code"]["bitbucket_project"] = d.get("bitbucket_project", "")

                if d.get("repos_raw"):
                    repos = []
                    for line in d["repos_raw"].strip().split("\n"):
                        parts = [p.strip() for p in line.split(",")]
                        if len(parts) >= 2:
                            repos.append({
                                "name": parts[0],
                                "path": parts[1],
                                # "master" is a UI placeholder default for the branch field
                                "branch": parts[2] if len(parts) > 2 else "master",
                            })
                    if repos:
                        existing["source_code"]["repos"] = repos

            # Control-M config
            if d.get("controlm_mode") and d["controlm_mode"] != "none":
                existing["controlm"] = existing.get("controlm", {})
                existing["controlm"]["mode"] = d["controlm_mode"]
                if d["controlm_mode"] == "local":
                    existing["controlm"]["xml_path"] = d.get("controlm_xml_path", "")
                else:
                    existing["controlm"]["repo"] = d.get("controlm_repo", "")

            if d.get("splunk_hosts"):
                existing.setdefault("splunk", {})
                existing["splunk"]["default_indexes"] = [idx.strip() for idx in d.get("splunk_indexes", "").split(",") if idx.strip()]
                existing["splunk"]["hosts"] = [h.strip() for h in d["splunk_hosts"].split(",") if h.strip()]
            config["universes"][ukey] = existing

    if d.get("default_universe"):
        config["default_universe"] = d["default_universe"]

    # Update branding
    config.setdefault("project", {}).setdefault("branding", {})
    config["project"]["branding"]["display_name"] = d.get("display_name", "AI Lite")
    config["project"]["branding"]["tagline"] = f"RCA + support assistant for {d.get('app_name', 'your app')}"

    # 4. Update skills auto_load in config.yaml
    skill_modes = d.get("skill_modes", {})
    auto_load_list = sorted([name for name, mode in skill_modes.items() if mode == "auto"])
    config.setdefault("skills", {})
    config["skills"]["auto_load"] = auto_load_list

    # Update each skill file's auto_load frontmatter
    for name, mode in skill_modes.items():
        skill_path = SKILLS_DIR / f"{name}.md"
        if skill_path.exists():
            content = skill_path.read_text(encoding="utf-8")
            if mode == "auto":
                content = re.sub(r"^(auto_load:\s*)false", r"\1true", content, flags=re.MULTILINE)
            else:
                content = re.sub(r"^(auto_load:\s*)true", r"\1false", content, flags=re.MULTILINE)
            skill_path.write_text(content, encoding="utf-8")

    CONFIG_PATH.write_text(yaml.dump(config, default_flow_style=False, sort_keys=False), encoding="utf-8")

    reset_config_cache()


# ══════════════════════════════════════════════════════════════════════
# Main
# ══════════════════════════════════════════════════════════════════════

st.title("🧙 Onboarding Wizard")
st.caption("Set up this agent for your application — credentials, repos, skills, and more.")

_step_indicator()
st.markdown("---")

step = st.session_state.onboard_step
if step == 0:
    step_welcome()
elif step == 1:
    step_identity()
elif step == 2:
    step_connections()
elif step == 3:
    step_repositories()
elif step == 4:
    step_universes()
elif step == 5:
    step_skills()
elif step == 6:
    step_investigation()
elif step == 7:
    step_validate_save()
