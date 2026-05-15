# GHCP-RCA-Lite User Guide

**RTCE AI Lite** — AI-powered Root Cause Analysis agent built on the GitHub Copilot SDK.

---

## Table of Contents

1. [Prerequisites](#1-prerequisites)
2. [Installation](#2-installation)
3. [First-Time Setup (Onboarding Wizard)](#3-first-time-setup-onboarding-wizard)
4. [Starting the System](#4-starting-the-system)
5. [The Chat Interface](#5-the-chat-interface)
6. [Running an Incident Investigation](#6-running-an-incident-investigation)
7. [Asking General Questions](#7-asking-general-questions)
8. [Using Skills](#8-using-skills)
9. [Infrastructure Health Reports](#9-infrastructure-health-reports)
10. [Posting RCAs to ServiceNow](#10-posting-rcas-to-servicenow)
11. [Feedback and Learning](#11-feedback-and-learning)
12. [Universe Management](#12-universe-management)
13. [Configuration Reference](#13-configuration-reference)
14. [Troubleshooting](#14-troubleshooting)

---

## 1. Prerequisites

Before installing, make sure you have these on your machine:

| Tool | Version | Check |
|------|---------|-------|
| Python | 3.11+ | `python --version` |
| Node.js | 18+ | `node --version` |
| npm | 9+ | `npm --version` |
| Git | any | `git --version` |
| GitHub Copilot CLI | latest | `copilot auth status` |

**Service accounts you will need:**

- **ServiceNow** — cookie-based authentication (see Section 3)
- **Splunk** — bearer token with search permissions
- **Bitbucket** — personal access token with repo read access
- **Jira** (optional) — personal access token
- **Confluence** (optional) — personal access token

---

## 2. Installation

```bash
# Clone the repository
git clone <your-repo-url> GHCP-RCA-Lite
cd GHCP-RCA-Lite

# Install Python dependencies
pip install -r requirements.txt

# Install Node dependencies
npm install

# Authenticate with GitHub Copilot
copilot auth login
```

Verify everything is installed:

```bash
python -c "import streamlit; print('Streamlit OK')"
node -e "console.log('Node OK')"
copilot auth status
```

---

## 3. First-Time Setup (Onboarding Wizard)

The onboarding wizard walks you through all configuration in a browser UI.

```bash
streamlit run pages/1_Onboarding.py
```

Open `http://127.0.0.1:8501` in your browser. The wizard has 8 steps:

### Step 1: Welcome

Overview of what the system does and what you will configure.

### Step 2: Application Identity

Set the display name, tagline, and greeting message. These appear in the chat UI header. Defaults are fine for most users.

### Step 3: Connections and Credentials

Configure credentials for each service. The system resolves secrets in this order:

1. **Environment variable** (e.g., `SPLUNK_TOKEN`) — checked first
2. **OS keyring** (Windows Credential Manager / macOS Keychain) — checked second
3. **`.env` file** in the project root — checked third

For each service, enter the required values:

| Service | Required Fields |
|---------|----------------|
| ServiceNow | Base URL, cookies file path |
| Splunk | Host, bearer token, app indexes |
| Bitbucket | Base URL, username, personal access token |
| Jira | Base URL, personal access token |
| Confluence | Base URL, personal access token |

**ServiceNow cookies:** This system uses cookie-based auth for ServiceNow. To get cookies:

1. Log into ServiceNow in your browser
2. Run the `rca-sso` PowerShell/bash script to export cookies
3. Cookies are saved to `./data/cookies/servicenow.json`
4. Cookies expire periodically — re-run `rca-sso` when you see 401 errors

### Step 4: Source Code and Repositories

Configure where the agent finds source code:

- **Local mode** — repos cloned to `./data/repos/<universe>/`
- **Live Bitbucket mode** — queries Bitbucket API directly

Add each repository with its name, path, and default branch.

### Step 5: Universe Setup

Universes are isolated environments (e.g., "legacy" and "new"). Each universe has its own:

- Splunk indexes and hosts
- Source code repositories
- Control-M configuration
- ChromaDB vector collections
- Enabled capabilities (RCA, knowledge search, ingestion)

### Step 6: Skills Manager

Skills are markdown files in `./skills/` that give the agent domain knowledge. You can:

- View all available skills
- Toggle which skills auto-load for every session
- See which universes each skill applies to

Default auto-load skills: `canonical_investigation`, `legacy_controlm_jobs`, `splunk_indexes`.

### Step 7: Investigation Hints

Configure investigation defaults:

- Log search time window (before/after incident)
- Maximum trace depth for script dependencies
- Number of days to look back for recent code commits
- Maximum past incidents to consider

### Step 8: Validate and Save

The wizard validates your configuration, tests connections where possible, and saves `config.yaml`. A backup of the previous config is created automatically.

---

## 4. Starting the System

### Quick Start (Recommended)

```bash
./start.sh
```

This script:

1. Checks that `python`, `node`, and `streamlit` are installed
2. Validates `config.yaml` exists
3. Starts the **Python sidecar** (validation service on port 3101)
4. Starts the **Node orchestrator** (Copilot SDK bridge on port 3100)
5. Starts the **Streamlit UI** on port 8501
6. Waits for each service to be healthy before starting the next
7. Prints all URLs and PIDs
8. Handles clean shutdown on `Ctrl+C`

### Manual Start (Advanced)

If you need to start services individually:

```bash
# Terminal 1: Python sidecar
python scripts/python_sidecar.py

# Terminal 2: Node orchestrator
node scripts/copilot_orchestrator.mjs

# Terminal 3: Streamlit UI
streamlit run app.py --server.port 8501
```

### Verifying Services

```bash
# Check orchestrator
curl http://127.0.0.1:3100/health

# Check sidecar
curl http://127.0.0.1:3101/health

# Check preflight (tests all integrations)
curl http://127.0.0.1:3100/preflight
```

Open the UI at **http://127.0.0.1:8501**.

---

## 5. The Chat Interface

The main page is a chat interface with these elements:

### Sidebar

- **Universe selector** — switch between configured universes (e.g., Legacy, New)
- **Skills panel** — toggle skills on/off for the current session
- **Preflight status** — shows green/red/yellow for each integration (ServiceNow, Splunk, Bitbucket, Knowledge Base)

### Chat Input

Type your question in the input box at the bottom. The system automatically detects what you are asking:

| You type | Detected intent | What happens |
|----------|----------------|--------------|
| `INC0012345` | RCA | Full incident investigation via `/analyze` |
| `PAYROLL_EOD job failed with timeout error` | RCA | Investigation without explicit INC ID |
| `How do I configure the batch scheduler?` | Knowledge | Searches vendor docs and verified RCAs |
| `Check server CPU and memory` | Health | Routes to infrastructure metrics |
| `Getting an error on the dashboard` | Failure | Searches past incidents and changes |
| `Hello` | General | Free-form conversation |

### Status Indicators

While the system is working, you will see real-time status updates:

- `Initializing investigation...` — connecting to the Copilot SDK
- `Reading incident from ServiceNow...` — fetching the SNOW ticket
- `Searching Splunk logs...` — querying log data
- `Checking past incidents...` — searching for similar failures
- `Checking recent change records...` — looking for recent deployments
- `Searching verified RCAs and vendor docs...` — querying the knowledge base
- `Synthesizing findings...` — the LLM is writing its analysis
- `Investigation complete (42.3s)` — done, with total duration

A progress bar and tool call expander show detailed timing for each tool call.

---

## 6. Running an Incident Investigation

### Starting an Investigation

Type an incident number:

```
What happened with INC0012345?
```

Or describe the failure:

```
The PAYROLL_EOD batch job failed last night around 2am with a timeout error
```

### What the Agent Does

The agent follows a structured investigation protocol:

1. **Reads the incident** from ServiceNow
2. **Identifies the failed component** from the description and work notes
3. **Fetches the Control-M plan** (if applicable) to understand the job configuration
4. **Reads the source code** for the failed script
5. **Traces dependencies** — what the script calls, what calls it
6. **Searches Splunk logs** for errors during the incident window
7. **Searches for similar past failures** (mandatory):
   - Past resolved incidents in ServiceNow
   - Open/closed problem records (PRB tickets)
   - Knowledge base articles
   - Vendor documentation
   - Previously verified RCAs from human feedback
8. **Checks recent changes** (mandatory):
   - Code commits in the last 14 days
   - ServiceNow change records (deployments, config changes)
9. **Generates competing hypotheses** — at least 2-3 with evidence for/against each
10. **Submits the structured RCA** with confidence score

### Reading the RCA Output

The RCA includes:

- **Summary** — one-paragraph executive summary
- **Trigger event** — what started the chain of failure
- **Immediate cause** — what directly broke
- **Root cause** — why it could break (the underlying issue)
- **Hypotheses considered** — competing theories with evidence and verdicts
- **Confidence score** — 0.0 to 1.0, with server-side caps if evidence is weak
- **Similar past incidents** — matches from ServiceNow history
- **Remediation actions** — tactical (quick fix) and strategic (long-term)
- **Knowledge gaps** — what data was missing

### Confidence Overrides

The system automatically caps confidence when evidence is insufficient:

| Rule | Cap | When |
|------|-----|------|
| Fewer than 3 evidence citations | 0.6 | Not enough evidence gathered |
| Immediate cause = root cause text | 0.5 | Agent didn't distinguish the two |
| No knowledge gaps with >0.9 confidence | 0.8 | Suspiciously high confidence |
| No past incident search | 0.7 | Skipped mandatory search step |
| No change record search | 0.75 | Didn't check recent changes/commits |
| No knowledge base search | 0.75 | Didn't search vendor docs or verified RCAs |
| Single hypothesis only | 0.7 | Didn't consider alternative explanations |

If overrides were applied, they appear in the RCA output so you know why confidence was reduced.

---

## 7. Asking General Questions

For non-incident questions, just type naturally:

```
How does the RTCE clearance process work?
```

```
What are the Splunk index conventions for the legacy environment?
```

```
Search the knowledge base for Oracle connection pooling
```

The system will:

1. Classify your question by intent (knowledge, health, failure, general)
2. Add intent-specific instructions to the LLM — e.g., for knowledge questions, it **must** search the vector database before answering
3. Show real-time status as tools run
4. Return an answer grounded in retrieved evidence

### Enforcing Skills with /commands

If you want to force the agent to use a specific skill, prefix your question with `/skill_name`:

```
/splunk_indexes What index should I use for batch job logs?
```

```
/canonical_investigation /splunk_query_patterns Investigate why the nightly ETL is slow
```

This loads the specified skill into the session regardless of the intent classifier. The default behavior (automatic intent classification) still works when you do not use `/` prefixes.

Available skill names match the filenames in `./skills/` (without `.md`):

- `canonical_investigation`
- `legacy_controlm_jobs`
- `splunk_indexes`
- `splunk_query_patterns`
- `controlm_basics`
- `rtce_architecture`
- `snow_navigation`
- `output_format`

---

## 8. Using Skills

Skills are domain knowledge documents that get injected into the LLM's system prompt. They teach the agent how your specific environment works.

### Viewing Skills

Skills are shown in the sidebar under the universe selector. Each skill shows:

- Name and description
- Which universes it applies to
- Whether it auto-loads

### Auto-Load vs Manual

- **Auto-load skills** are loaded for every session automatically. Configure these in the Onboarding Wizard or in `config.yaml` under `skills.auto_load`.
- **Manual skills** can be toggled on/off per session from the sidebar, or enforced via `/skill_name` in the chat input.

### Creating Custom Skills

Create a new `.md` file in `./skills/`:

```markdown
---
name: my_custom_skill
description: Domain knowledge for the payments service
triggers: ["payment", "transaction", "settlement"]
universe: ["legacy", "new"]
version: 1
auto_load: false
---

# Payments Service Knowledge

## Architecture
The payments service runs on...

## Common Failure Modes
1. Database connection timeout — usually caused by...
2. Queue overflow — happens when...

## Splunk Queries
To find payment errors:
\`\`\`
index=prod_applog sourcetype=payment_gateway ERROR
\`\`\`
```

The skill will be available in the sidebar immediately. No restart required.

---

## 9. Infrastructure Health Reports

Navigate to **Infra Health** in the sidebar (or visit `http://127.0.0.1:8501/Infra_Health`).

This page queries Splunk for server metrics across your configured server groups:

- **CPU usage** — with warning (80%) and critical (95%) thresholds
- **Memory usage** — with warning (85%) and critical (95%) thresholds
- **Disk usage** — with warning (80%) and critical (90%) thresholds
- **I/O wait** — with warning (15%) and critical (30%) thresholds
- **Network errors** — with warning (10) and critical (100) thresholds
- **Process count** — with warning (500) and critical (1000) thresholds

### Reading the Report

Each metric is shown in a color-coded expander:

- **Green** — all values within normal range
- **Yellow** — one or more values in the warning zone
- **Red** — one or more values in the critical zone

The overall status uses the worst-case metric status. An AI-generated analysis summary explains key findings and suggests actions.

### Customizing Thresholds

Override default thresholds in `config.yaml`:

```yaml
infra_health:
  thresholds:
    cpu_usage:
      warning: 75
      critical: 90
    memory_usage:
      warning: 80
      critical: 92
```

### Customizing Server Groups

```yaml
infra_health:
  server_groups:
    batch_servers:
      - "server-hostname-1"
      - "server-hostname-2"
    web_servers:
      - "web-01"
      - "web-02"
```

---

## 10. Posting RCAs to ServiceNow

After an investigation completes, you can post the RCA back to the ServiceNow incident as a work note.

### Requirements

All three conditions must be met:

1. **Confidence above threshold** — default minimum is 0.7 (configurable)
2. **Reviewer name** — you must enter your full name (minimum 2 characters)
3. **Ownership acknowledgment** — you must check the box confirming you reviewed and take ownership of the AI-generated content

### What Gets Posted

The system posts a formatted work note containing:

1. **Disclosure header** — clearly marks the content as AI-generated, names the reviewer, and shows confidence score
2. **RCA summary** — the complete analysis including trigger, causes, evidence, and remediation

### Post-to-SNOW Flow

1. Review the RCA output in the UI
2. Click the **Post to ServiceNow** button
3. Enter your reviewer name
4. Check the ownership acknowledgment box
5. Confirm the post

The post button is disabled if confidence is below the threshold. This prevents posting unreliable analyses to production tickets.

---

## 11. Feedback and Learning

After every investigation, rate the RCA quality:

| Verdict | What it does |
|---------|-------------|
| **Spot-on** | RCA is embedded into the knowledge base as a verified runbook. Future investigations will find this RCA when similar failures occur. |
| **Close** | Logged for analytics. Not embedded. |
| **Incorrect** | Logged AND embedded as a **counter-example** with a `[DO NOT REPEAT]` flag. Future investigations will see this as a warning: "A similar situation was previously misdiagnosed as X." |

### How Feedback Improves Accuracy

1. You mark an RCA as "spot-on" for incident INC0012345
2. The RCA is normalized (job name, error codes, resolution extracted) and stored in ChromaDB
3. Six months later, a similar failure occurs
4. During investigation, the agent calls `knowledge_search(sources=["feedback_runbook"])`
5. Your verified RCA surfaces as strong evidence — the agent references it and builds on the known resolution

Negative feedback works similarly but as a guard rail: if a diagnosis was wrong before, the agent is warned not to repeat it.

### Retry Queue

If embedding fails (e.g., ChromaDB is temporarily down), the RCA is queued in `./logs/embedding_retry/`. The system automatically retries on the next run, up to 3 attempts.

---

## 12. Universe Management

Universes let you isolate configurations for different environments.

### Switching Universes

Use the dropdown in the sidebar. Each universe has independent:

- Splunk indexes and hosts
- Source code repositories
- Control-M XML paths
- ChromaDB collections (`vendor_docs_<universe>`, `feedback_runbook_<universe>`)
- Capability flags (RCA enabled/disabled, knowledge search, ingestion)

### Default Configuration

```yaml
universes:
  legacy:
    label: "Legacy (4.9)"
    enabled: true
    capabilities:
      rca: true              # Full investigation available
      knowledge_search: true  # Vector search available
      ingestion: true         # Can ingest vendor docs

  new:
    label: "New (5.3)"
    enabled: true
    capabilities:
      rca: false              # Investigation not yet available
      knowledge_search: true
      ingestion: true
```

### Adding a New Universe

Add a new block under `universes:` in `config.yaml`:

```yaml
universes:
  staging:
    label: "Staging"
    enabled: true
    capabilities:
      rca: true
      knowledge_search: true
      ingestion: true
    vendor_docs:
      collection: "vendor_docs_staging"
      ingest_path: "./data/vendor_docs/staging"
    feedback_runbook:
      collection: "feedback_runbook_staging"
    splunk:
      default_indexes: ["staging_applog"]
      hosts: ["staging-server-01"]
```

---

## 13. Configuration Reference

All configuration lives in `config.yaml`. Here are the key sections:

### Orchestrator

```yaml
orchestrator:
  host: "127.0.0.1"
  port: 3100               # Node orchestrator port
  validator_port: 3101      # Python sidecar port
  session_timeout_sec: 300  # Max time for a single investigation
  max_concurrent_sessions: 1
```

### LLM Settings

```yaml
llm:
  provider: "copilot_sdk"
  model: "gpt-4.1"          # Model used via Copilot SDK
  max_iterations: 30        # Max tool call rounds per session
  max_tokens_per_run: 200000
  temperature: 0.1          # Low temperature for deterministic analysis
```

### Skills

```yaml
skills:
  directory: "./skills"
  auto_load: ["canonical_investigation", "legacy_controlm_jobs", "splunk_indexes"]
  manual_load_max: 5        # Max skills a user can toggle on per session
```

### RCA Validation

```yaml
rca:
  schema_version: 1
  min_evidence_per_cause: 1
  min_hypotheses: 1
  max_words_summary: 500
  confidence_overrides:     # Server-side confidence caps
    - rule: "evidence_count_lt_3"
      cap: 0.6
    - rule: "cause_similarity_high"
      cap: 0.5
    - rule: "no_past_incident_search"
      cap: 0.7
```

### Post to ServiceNow

```yaml
post_to_snow:
  min_confidence: 0.7
  require_name: true
  require_ownership_acknowledgment: true
```

### Audit Logging

```yaml
audit:
  enabled: true
  directory: "./logs/audit"
  rotate: "daily"
  pii_scrub_patterns:       # Regex patterns scrubbed from logs
    - "(?i)(bearer\\s+[A-Za-z0-9_\\-\\.]+)"
    - "(?i)(password['\"]?\\s*[:=]\\s*\\S+)"
```

Every investigation creates an audit entry in `./logs/audit/` with: timestamp, trace ID, tool calls (with duration), token usage, PII-scrubbed question, and outcome.

### Environment Variables

Set these in `.env` or your OS keyring:

| Variable | Required | Description |
|----------|----------|-------------|
| `SERVICENOW_BASE_URL` | Yes | e.g., `https://your-instance.service-now.com` |
| `SPLUNK_HOST` | Yes | Splunk search head hostname |
| `SPLUNK_TOKEN` | Yes | Splunk bearer token |
| `SPLUNK_APP_INDEXES` | Yes | Comma-separated index list |
| `BITBUCKET_BASE_URL` | Yes | e.g., `https://bitbucket.your-org.com` |
| `BITBUCKET_USERNAME` | Yes | Your Bitbucket username |
| `BITBUCKET_TOKEN` | Yes | Bitbucket personal access token |
| `JIRA_BASE_URL` | No | Jira server URL |
| `JIRA_PAT` | No | Jira personal access token |
| `CONFLUENCE_BASE_URL` | No | Confluence server URL |
| `CONFLUENCE_PAT` | No | Confluence personal access token |

---

## 14. Troubleshooting

### "ServiceNow returned 401 — cookies expired"

Your ServiceNow session cookies have expired. Re-run the SSO refresh:

```bash
# Windows (PowerShell)
.\rca-sso.ps1

# macOS/Linux
./rca-sso.sh
```

Then retry your investigation.

### "Copilot auth error"

Your GitHub Copilot session has expired:

```bash
copilot auth login
```

Then restart the orchestrator (`Ctrl+C` and re-run `./start.sh`).

### Orchestrator fails to start

Check that ports 3100 and 3101 are free:

```bash
lsof -i :3100
lsof -i :3101
```

Kill any process using those ports, then retry.

### "No relevant information found in the knowledge base"

The vector store may be empty. Ingest vendor documents:

1. Place `.pdf`, `.docx`, or `.md` files in `./data/vendor_docs/<universe>/`
2. The ingestion pipeline processes them on startup (if `capabilities.ingestion: true`)

Or check that ChromaDB is running:

```bash
curl http://127.0.0.1:8000/api/v1/heartbeat
```

### Low confidence scores

If every RCA gets low confidence, check:

1. **Are all tool calls succeeding?** Expand the tool call panel in the UI to see green/red status.
2. **Is Splunk SSO active?** If Splunk queries fail, the agent has no log evidence.
3. **Are past incidents searchable?** Test with `curl http://127.0.0.1:3100/preflight`.

### Tests

Run the test suite to verify your installation:

```bash
python -m pytest tests/ -q
```

Expected: 164+ tests passing, 2 skipped (MCP package optional).

### Logs

- **Orchestrator logs** — terminal output where `start.sh` is running
- **Audit trail** — `./logs/audit/` (one JSONL file per day)
- **Feedback log** — `./logs/feedback/incorrect.jsonl` (incorrect RCA records)
- **Embedding retry queue** — `./logs/embedding_retry/` (failed embeddings)
- **Application log** — `./logs/agent.log` (general application logging)

---

## Quick Reference Card

| Action | How |
|--------|-----|
| Investigate an incident | Type `INC0012345` in the chat |
| Ask a knowledge question | Type your question naturally |
| Enforce a specific skill | Prefix with `/skill_name` |
| Check infra health | Click **Infra Health** in sidebar |
| Switch universe | Use the dropdown in the sidebar |
| Post RCA to ServiceNow | Click **Post to ServiceNow** after investigation |
| Rate an RCA | Click Spot-on / Close / Incorrect after investigation |
| Start all services | `./start.sh` |
| Run tests | `python -m pytest tests/ -q` |
| Refresh SNOW cookies | Run `rca-sso` |
| Refresh Copilot auth | `copilot auth login` |
