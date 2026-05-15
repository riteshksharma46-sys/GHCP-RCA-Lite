# GHCP-RCA-Lite Setup Guide

First-time setup instructions for running GHCP-RCA-Lite on a new machine.

## Prerequisites

| Dependency | Version | Notes |
|---|---|---|
| Python | 3.11+ | Required for MCP servers, Streamlit UI, and tooling |
| Node.js | 18+ (24 recommended) | Required for the Copilot SDK orchestrator |
| ChromaDB | Latest | Vector store for knowledge base |
| Git | Any recent | Source control |
| Microsoft Edge | Latest | Required on Windows for SSO cookie extraction |

**Windows-only prerequisites:**
- PowerShell 5.1+ (ships with Windows)
- Playwright msedge channel (`python -m playwright install msedge`)
- GitHub Copilot CLI (`copilot auth login`)

## Installation

### 1. Clone the repository

```powershell
git clone https://github.com/<your-org>/GHCP-RCA-Lite.git $env:USERPROFILE\LLM\GHCP-RCA-Lite
cd $env:USERPROFILE\LLM\GHCP-RCA-Lite
```

### 2. Python environment

```powershell
python -m venv .venv
.venv\Scripts\activate        # Windows
# source .venv/bin/activate   # Mac/Linux
pip install -r requirements.txt
```

### 3. Node dependencies

```powershell
npm install
```

### 4. Playwright (Windows work machine only)

```powershell
python -m playwright install msedge
```

## Configuration

### Environment variables

```powershell
copy .env.example .env
```

Edit `.env` and fill in your org-specific values:
- `SERVICENOW_BASE_URL` -- your ServiceNow instance URL
- `SPLUNK_HOST` -- your Splunk host
- `SPLUNK_APP_INDEXES` -- comma-separated list of relevant indexes
- `BITBUCKET_BASE_URL` -- your Bitbucket URL
- `BITBUCKET_USERNAME` -- your Bitbucket username
- `JIRA_BASE_URL` -- your Jira URL
- `CONFLUENCE_BASE_URL` -- your Confluence URL
- `CONTROLM_XML_REPO` -- Bitbucket repo name for Control-M XML plans

### Secrets (via keyring)

Store credentials securely using the keyring manager. Run each command and enter the value when prompted:

```powershell
python manage_secrets.py set BITBUCKET_TOKEN
python manage_secrets.py set JIRA_PAT
python manage_secrets.py set CONFLUENCE_PAT
python manage_secrets.py set SPLUNK_SSO_EMAIL
python manage_secrets.py set SPLUNK_PASSWORD
python manage_secrets.py set SERVICENOW_PASSWORD
```

### Copilot CLI authentication (Windows work machine)

```powershell
copilot auth login
```

### PowerShell profile

Append the contents of `scripts/profile_example.ps1` into your PowerShell profile (`$PROFILE`). This sets up the following aliases:

| Alias | Function | Description |
|---|---|---|
| `rca-start` | `Start-RCAAll` | Start all services |
| `rca-stop` | `Stop-RCAAll` | Stop all services |
| `rca-status` | `Get-RCAStatus` | Show service status |
| `rca-sso` | `Invoke-RCA-SSO` | Refresh SSO cookies |
| `rca-doctor` | -- | Run diagnostics |

## Starting Services

### All at once (recommended)

```powershell
rca-start
# or directly:
.\scripts\start_all.ps1
```

### Individual services

Start each in a separate terminal:

```powershell
# 1. ChromaDB (vector store)
.\scripts\start_chroma.ps1

# 2. Embedding server
.\scripts\start_llama_server.ps1

# 3. Copilot orchestrator
node scripts/copilot_orchestrator.mjs

# 4. Streamlit UI
streamlit run app.py
```

### Service ports

| Service | Port | Purpose |
|---|---|---|
| ChromaDB | 8000 | Vector store for knowledge base |
| Embedding server | 8081 | Local embedding model |
| Copilot orchestrator | 3100 | SDK orchestrator (SSE API) |
| Streamlit UI | 8501 | Web interface |

## Running on Mac vs Windows

### Mac (development/build mode)

On Mac, set `MOCK_MODE=true` in your `.env` file. This makes all MCP servers read from test fixtures in `tests/fixtures/` instead of calling real APIs. You cannot:
- Call real ServiceNow, Splunk, Bitbucket, Jira, or Confluence (corporate firewall)
- Run SSO flows (no Edge, no Windows Kerberos)
- Authenticate Copilot SDK as the work GitHub user

Mac is for building, testing structure, and running unit tests with mocks.

### Windows (production/runtime mode)

On the Windows work machine with network access to corporate services:
1. Ensure `.env` has `MOCK_MODE=false` (or unset)
2. Run `rca-sso` to refresh authentication cookies
3. Run `rca-start` to bring up all services
4. Open `http://localhost:8501`

## Vendor Docs Ingestion (one-time)

Copy your vendor PDF documentation into the appropriate directories:

```
data/vendor_docs/legacy/    # Legacy platform docs
data/vendor_docs/new/       # New platform docs
```

Then run the ingestion script:

```powershell
python -m ingestion.vendor_docs
```

Re-run after adding new vendor documentation.

## Verifying Setup

### Diagnostics

```powershell
python scripts/doctor.py
# or via alias:
rca-doctor
```

This checks:
- All required environment variables are set
- All service ports are responding
- ChromaDB connection and collection status
- Keyring credentials are accessible

On Mac with `MOCK_MODE=true`, most services will show as STOPPED -- this is expected.

### Service status

```powershell
.\scripts\status.ps1
# or via alias:
rca-status
```

Reports running/stopped state and PIDs for all four services.

### Post-clone smoke test (Windows)

After cloning to the work machine, verify the full stack:

1. `rca-doctor` -- all checks green
2. `rca-sso` -- refresh cookies
3. `rca-start` -- start all services
4. Open `http://localhost:8501`
5. Enter a known historical incident ID and click Analyze
6. Verify tool calls stream in the "Tools used" panel
7. Verify the structured RCA appears with a confidence badge

## Troubleshooting

**"Stale credentials" error during analysis:**
Run `rca-sso` in PowerShell to refresh ServiceNow and Splunk cookies. The agent cannot auto-refresh credentials.

**ChromaDB won't start:**
Ensure port 8000 is free. Check that `data/chroma/` exists (it will be created on first run).

**Embedding server errors:**
Verify the embedding model is available. Check `uvicorn` is installed (`pip install uvicorn`).

**Tests fail on Mac:**
Ensure `MOCK_MODE=true` is set. Tests require fixture files in `tests/fixtures/`.
