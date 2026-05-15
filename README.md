# GHCP-RCA-Lite

An interim Root Cause Analysis (RCA) tool for RTCE, built on the GitHub Copilot SDK with MCP (Model Context Protocol) servers. Replaces the previous LangGraph-based `rca-agent-GHCP` with a simpler, more maintainable architecture.

## What it does

GHCP-RCA-Lite investigates production incidents by:

1. Pulling incident details from ServiceNow
2. Tracing job dependencies in Control-M XML plans via Bitbucket
3. Searching Splunk logs for errors, failed jobs, and related events
4. Querying a local knowledge base of vendor docs and past RCA feedback
5. Optionally checking Jira and Confluence for related context
6. Producing a structured RCA with root cause, impact, resolution steps, and confidence score

The output can be reviewed, adjusted, and posted back to ServiceNow as a work note with a human-ownership disclosure.

## Architecture

```
Streamlit UI (app.py)
    |
    v  HTTP/SSE
Copilot Orchestrator (Node.js, copilot_orchestrator.mjs)
    |
    v  Copilot SDK + MCP (stdio)
+------------------+------------------+------------------+
| snow_mcp.py      | bitbucket_mcp.py | splunk_mcp.py    |
| knowledge_mcp.py | skills_mcp.py    | jira_mcp.py      |
| confluence_mcp.py|                  |                  |
+------------------+------------------+------------------+
    |                    |                   |
    v                    v                   v
ServiceNow API     Bitbucket API       Splunk API
ChromaDB           Local skills/       Jira/Confluence
                   markdown files
```

- **Copilot SDK** handles LLM interaction and tool dispatch (no LangGraph)
- **MCP servers** expose domain tools via JSON-RPC over stdio
- **Skills** are markdown files with investigation procedures loaded on demand
- **Knowledge base** is ChromaDB with embedded vendor docs and past RCA feedback

## Quick Start

```bash
# 1. Clone and install
git clone https://github.com/<your-org>/GHCP-RCA-Lite.git
cd GHCP-RCA-Lite
python -m venv .venv && source .venv/bin/activate  # or .venv\Scripts\activate on Windows
pip install -r requirements.txt
npm install

# 2. Configure
cp .env.example .env
# Edit .env with your org-specific URLs and settings

# 3. Store secrets
python manage_secrets.py set BITBUCKET_TOKEN
python manage_secrets.py set SPLUNK_SSO_EMAIL
# ... (see SETUP.md for full list)

# 4. Start services
./scripts/start_all.ps1   # Windows
# On Mac: set MOCK_MODE=true in .env for development

# 5. Open the UI
# Navigate to http://localhost:8501
```

See [SETUP.md](SETUP.md) for full installation and configuration instructions.

## Project Structure

```
GHCP-RCA-Lite/
  agent/                  # Core agent logic
    config.py             # Configuration loading (env + keyring + config.yaml)
    schemas.py            # Pydantic models (RCAOutput, NormalizedRunbook, etc.)
    normalizer.py         # Feedback normalization (RCA → structured runbook)
    confidence.py         # Confidence scoring and override logic
    preflight.py          # Pre-flight checks (credentials, services)
    post_to_snow.py       # Post RCA back to ServiceNow
    feedback.py           # Feedback loop into knowledge base
    guidance/             # Centralized configuration and guidance
      agent_profile.yaml  # Agent identity, behavioral instructions, investigation defaults
      investigation.yaml  # Application-specific investigation context
    prompts/
      base_system.md      # Base system prompt
      loader.py           # Prompt template loader
      library/            # Ready-made prompt templates (YAML)
  mcp_servers/            # MCP server implementations
    _clients/             # API client classes
      repo_manager.py     # Repository clone/pull/sync management
      code_search.py      # Local grep-based code search
      ...                 # snow, splunk, bitbucket, jira, confluence clients
    snow_mcp.py           # ServiceNow tools
    splunk_mcp.py         # Splunk tools
    bitbucket_mcp.py      # Bitbucket + Control-M tools
    knowledge_mcp.py      # ChromaDB knowledge base tools
    skills_mcp.py         # Skills directory tools
    jira_mcp.py           # Jira tools (optional)
    confluence_mcp.py     # Confluence tools (optional)
  ingestion/              # Data ingestion pipelines
    vendor_docs.py        # Vendor doc chunking and embedding
    feedback_runbook.py   # Feedback runbook normalization and embedding
  scripts/                # Startup, diagnostics, and automation
    copilot_orchestrator.mjs  # Node.js orchestrator (Copilot SDK)
    repo_sync.py          # Repository sync CLI
    start_all.ps1         # Start all services
    stop_all.ps1          # Stop all services
    status.ps1            # Check service status
    doctor.py             # Diagnostics and health checks
  skills/                 # Markdown skill files (loaded by skills_mcp)
  tests/                  # Pytest test suite (96 tests)
    fixtures/             # Mock response payloads for MOCK_MODE
  data/                   # Runtime data (gitignored)
    chroma/               # ChromaDB storage
    normalized_runbooks/  # Durable normalized feedback records
    vendor_docs/          # Source PDFs for knowledge ingestion
  config.yaml             # Infrastructure configuration
  .env.example            # Environment variable template
  app.py                  # Streamlit UI (with credential management)
```

## Testing

Run the test suite with mock mode enabled:

```bash
MOCK_MODE=true pytest -v
```

Tests cover:
- Pydantic schema validation (RCAOutput, NormalizedRunbook)
- Feedback normalization pipeline
- Confidence override logic
- Configuration resolution
- Centralized guidance and prompt library
- Repository manager operations
- MCP server tool responses (using mock fixtures)
- Streamlit import verification

On Mac, all tests run against mock fixtures. On the Windows work machine, integration tests can run against real services with `MOCK_MODE=false`.

## Adapting for a Different Application

This tool is designed to be configurable for any application, not just RTCE:

1. **Edit `agent/guidance/agent_profile.yaml`** — Change identity, greeting, incident ID pattern, behavioral instructions
2. **Edit `agent/guidance/investigation.yaml`** — Change target application, tech stack, Splunk queries, error patterns
3. **Edit `config.yaml`** — Change universe definitions, repo lists, Splunk indexes, collection names
4. **Edit `skills/*.md`** — Add/modify investigation procedures for your application
5. **Edit `agent/prompts/library/*.yaml`** — Customize prompt templates

No code changes needed for basic application switching.

## Repo Sync (Code Search)

For local-first code search during RCA investigations:

```bash
# Sync repos for a universe
python scripts/repo_sync.py --universe legacy

# Check sync status
python scripts/repo_sync.py --universe legacy --status
```

Configure repos in `config.yaml` under `universes.<universe>.source_code.repos`.

## Development

- **Linting:** `ruff check .`
- **Type checking:** `mypy agent/ mcp_servers/`
- **Formatting:** `npx prettier --check .`
- **Diagnostics:** `python scripts/doctor.py --dry-run`
