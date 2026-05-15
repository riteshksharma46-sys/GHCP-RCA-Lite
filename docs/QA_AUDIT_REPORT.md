# GHCP-RCA-Lite — Production Readiness QA Audit Report

**Date:** 2026-05-14
**Auditor:** Claude Opus 4.6 (acting as senior QA architect, SRE, security reviewer, AI platform architect)
**Scope:** Full platform audit after major enhancement cycle (Milestones 1-7 + Batch 1-4)

---

## Project Context Summary

GHCP-RCA-Lite is an interim Root Cause Analysis platform built on the GitHub Copilot SDK (v0.1.32). It investigates production incidents by orchestrating MCP-protocol tool servers (ServiceNow, Splunk, Bitbucket, Jira, Confluence, Knowledge/ChromaDB) through a Node.js orchestrator, with a Streamlit UI frontend and Python sidecar for validation.

### Architecture

- **Frontend:** Streamlit (`app.py`) + multi-page (`pages/1_Onboarding.py`, `pages/2_Infra_Health.py`)
- **Orchestrator:** Node.js HTTP server (`scripts/copilot_orchestrator.mjs`) — bridges Streamlit to Copilot SDK via SSE
- **Sidecar:** Python HTTP server (`scripts/python_sidecar.py`) — handles preflight, feedback, validation, SNOW posting
- **MCP Servers:** Python stdio servers for each integration (snow, splunk, bitbucket, jira, confluence, knowledge, skills)
- **Config:** `config.yaml` (central), `agent/guidance/agent_profile.yaml` (identity/behavior), `agent/guidance/investigation.yaml` (app-specific investigation context)
- **Prompt system:** `agent/prompts/base_system.md` + behavioral instructions + app context + known error patterns + prompt library (YAML templates with `inject_into_system_prompt`) + skills (markdown)
- **Secret resolution:** 3-layer: os.environ → OS keyring (via `keyring` package) → default/raise
- **LLM interaction:** Copilot SDK `sendAndWait({prompt})` — prompt-only, no native function calling; tools via `SessionConfig.tools` and `SessionConfig.mcpServers`
- **Key constraint:** "May need to test with apps other than RTCE first (simpler applications for approval grant). Hence it needs to be configurable."

### Completed Work (Prior Sessions)

**Milestones 1-7:** Core platform — MCP servers, RCA schema, confidence overrides, audit logging, feedback loop, skill system, Streamlit UI, preflight checks, MOCK_MODE pattern.

**Batch 1 (Enhancements A-E):**
- A) Feedback knowledge normalization — `NormalizedRunbook` Pydantic model, `agent/normalizer.py`, structured JSONL persistence before vectorization
- B) Repo search strategy — `mcp_servers/_clients/repo_manager.py` with local-first clone/grep + API fallback
- C) Centralized configuration — YAML-driven guidance system (`agent/guidance/`), app-agnostic identity/behavior config
- D) Ready-made prompt library — 6 YAML templates in `agent/prompts/library/` (rca, knowledge, maintenance, summarization, confidence, operations)
- E) Credential/keyring management — Streamlit sidebar for OS keyring credentials

**Batch 2:** Mandatory investigation steps — prompt guardrails forcing past-incident search and recent-commits check before `submit_rca`

**Batch 3:** Comprehensive QA audit — identified 5 high-priority bugs

**Batch 4 (Bug fixes + new features):**
- Fix 1: execSync command injection → Python HTTP sidecar (DONE)
- Fix 2: Credential UI infinite rerun loop → explicit Save button (DONE)
- Fix 3: Non-incident question handling → `/ask` SSE endpoint + `ask_stream` client (DONE)
- Fix 4: Feedback note text field → `st.text_area` with key `fb_note` (DONE)
- Fix 5: Node PII scrubbing → `scrubPii()` with config patterns (DONE)
- Intent detection → `agent/intent.py` with keyword-based classifier (DONE)
- Universe configurability → auto-hide radio when single universe (DONE)
- Onboarding wizard → `pages/1_Onboarding.py` 5-step setup (DONE)
- Infrastructure health → `pages/2_Infra_Health.py` + `agent/infra_health.py` with 10 SPL templates (DONE)

### Key Files

| File | Purpose |
|------|---------|
| `app.py` | Main Streamlit UI (856 lines) |
| `scripts/copilot_orchestrator.mjs` | Node orchestrator with /analyze, /ask, /feedback, /post-rca, /health, /skills, /preflight |
| `scripts/python_sidecar.py` | Python HTTP sidecar for validation/feedback/SNOW posting |
| `agent/config.py` | Config loader with 3-layer secret resolution |
| `agent/intent.py` | Lightweight intent classifier (rca/knowledge/health/general) |
| `agent/infra_health.py` | Server group definitions, SPL templates, metric dataclasses |
| `agent/schemas.py` | RCAOutput + NormalizedRunbook Pydantic models |
| `agent/normalizer.py` | RCA → NormalizedRunbook extraction |
| `agent/feedback.py` | Feedback capture + runbook ingestion |
| `agent/orchestrator_client.py` | Python HTTP client for Node orchestrator (analyze_stream, ask_stream, etc.) |
| `agent/guidance/__init__.py` | YAML guidance loader with @lru_cache |
| `agent/guidance/agent_profile.yaml` | Agent identity, incident pattern, behavioral instructions, analysis prompt template |
| `agent/guidance/investigation.yaml` | App context, Splunk guidance, known error patterns |
| `agent/prompts/base_system.md` | Base system prompt with mandatory investigation steps |
| `pages/1_Onboarding.py` | 5-step onboarding wizard |
| `pages/2_Infra_Health.py` | Infra health dashboard with Splunk queries |
| `config.yaml` | Central config (orchestrator, LLM, MCP servers, universes, audit, etc.) |
| `skills/canonical_investigation.md` | 7-phase investigation protocol |

### Test Coverage

78 tests passing: schema validation (7), confidence overrides (6), normalizer (9), guidance loader (17), intent classification (12), repo manager (4), config resolution, e2e smoke, Streamlit imports.

---

## Overall Production Readiness Score: 5.5 / 10

| Area | Score | Notes |
|------|-------|-------|
| Security | 6/10 | Injection fixed, residual issues (CORS, body limits, TLS) |
| Onboarding UX | 4/10 | Framework exists, destructive config overwrite bug |
| RCA Quality | 7/10 | Strong schema + guardrails, LLM-dependent |
| Infra Health | 3/10 | Scaffold only, no summarization, bypasses MCP |
| Intent Classification | 4/10 | Too naive, no downstream effect on routing |
| Knowledge System | 6/10 | Normalization good, retrieval untested |
| Operational Readiness | 5/10 | Core path works, fragile edges |
| Architecture | 7/10 | Sound separation, some coupling issues |
| Testing | 4/10 | Good unit tests, zero integration tests |

---

## 1. Security Findings

### Fixed (Verified)
- **execSync injection:** 3 calls replaced with fetch() to Python sidecar. No shell involved. CONFIRMED.
- **PII scrubbing on Node path:** `scrubPii()` at orchestrator:394-399 applies config patterns before audit write. CONFIRMED.
- **Credential rerun loop:** Explicit Save button at app.py:493. CONFIRMED.

### Residual Vulnerabilities

**S1 — MEDIUM: `execSync` import still present** (orchestrator:19)
`import { execSync } from "node:child_process"` is imported but unused. Latent risk if a developer adds a call. Remove entirely.

**S2 — MEDIUM: `readBody()` has no size limit** (orchestrator:424-429)
Unbounded POST body accumulation. Can exhaust Node memory. All 5 POST endpoints vulnerable. Must cap at ~1MB.

**S3 — MEDIUM: CORS `Access-Control-Allow-Origin: *`** (orchestrator:419, orchestrator:464, sidecar:45)
Both servers allow all origins. Any page in a browser on the same machine can call /analyze, /post-rca, /feedback. Should restrict to 127.0.0.1 or use shared-secret header.

**S4 — MEDIUM: TLS verification disabled everywhere** (7 occurrences of `verify=False`)
All outbound HTTP to Splunk, ServiceNow, preflight. Allows MITM on bearer tokens. Make configurable.

**S5 — LOW: Credential masking shows first 3-4 chars** (app.py:480, 1_Onboarding.py:180)
`val[:3] + "***"` reveals token prefix. Use fixed mask `•••••••`.

**S6 — LOW: Sidecar binds 127.0.0.1 but no auth** (sidecar:124)
Anyone on localhost can call /post-rca to post to ServiceNow. No API key, no session token.

**S7 — LOW: No input sanitization on onboarding regex** (1_Onboarding.py:113-116)
User-supplied `incident_pattern` compiled with re.search(). ReDoS risk. Validate or timeout.

---

## 2. Onboarding UX Findings

### What Works
- 5-step wizard with step indicator
- Credentials in OS keyring (not config files)
- Single vs. multi-universe toggle with explanation
- Connection validation at step 5

### Critical Gaps

**O1 — CRITICAL: Onboarding overwrites config.yaml destructively** (1_Onboarding.py:422-458)
`_save_config()` replaces the `universes` key entirely (line 429: `config["universes"] = {}`), destroying existing universe-level config: source_code, controlm, splunk.services, splunk.hosts, feedback_runbook, vendor_docs with custom chunk sizes. Running the wizard on an existing RTCE setup destroys the configuration.

**O2 — HIGH: No backup before overwriting configs**
No .bak copy of config.yaml, agent_profile.yaml, or investigation.yaml before overwrite. No recovery path.

**O3 — HIGH: Missing onboarding steps**
Does NOT collect: repository mappings, Control-M XML path/repo, Splunk host-per-universe, source code mode, server groups for infra health, MCP server enable/disable, LLM preferences, ServiceNow cookies path. Operator completing wizard still has broken setup.

**O4 — MEDIUM: No pre-population from existing config**
Opening wizard on configured system shows blank fields. Should pre-populate from existing values.

**O5 — MEDIUM: Multi-universe form has IndexError risk** (1_Onboarding.py:253)
Changing universe count up/down causes key misalignment between form and dict.

**O6 — LOW: "Next" button has no validation gate**
Steps 2-4 allow empty progression. User can finish with zero credentials.

---

## 3. RCA Quality Findings

### Strengths
- Structured `RCAOutput` Pydantic schema with min_length=1 on evidence lists
- 4 deterministic confidence overrides (evidence count, cause similarity, no knowledge gaps, no past search)
- Mandatory investigation guardrails in base prompt and canonical skill
- Feedback-to-runbook loop (normalize → persist → embed)

### Concerns

**R1 — MEDIUM: All guardrails are prompt-based, not deterministic**
LLM can skip mandatory steps. Confidence override partially compensates (caps at 0.7 if past-incident tools weren't called) but doesn't reject the RCA.

**R2 — MEDIUM: No timeout on RCA session**
`session.sendAndWait()` (orchestrator:744) can run indefinitely. Pathological tool loop ties up single-session orchestrator.

**R3 — LOW: Confidence override references `rca.confidence` not `conf`** (orchestrator:299)
Mixed usage of original vs running confidence value. Logically harmless but confusing.

---

## 4. Infra Health Reporting Findings

### Assessment: Scaffold only — not production-usable

**I1 — CRITICAL: Direct Splunk REST API bypasses MCP architecture** (2_Infra_Health.py:148-163)
Direct httpx.post() to Splunk with verify=False. Bypasses Splunk MCP (auth, retries, error normalization). Duplicates credential resolution logic.

**I2 — CRITICAL: No intelligent summarization**
`summarize_report()` dumps raw data rows as Python dicts. No anomaly detection, no thresholds, no LLM summarization. User asked for "summarize findings intelligently" and "identify probable infra bottlenecks."

**I3 — HIGH: SPL templates assume `index=os_metrics`**
All 10 queries use SA-nix sourcetypes. Returns zero results in most enterprise environments without customization.

**I4 — HIGH: `__import__("os")` anti-pattern** (2_Infra_Health.py:125,133,134)
Fragile inline import. Replace with top-level import.

**I5 — MEDIUM: Overall status based on query success, not metric values** (2_Infra_Health.py:173-179)
"healthy" means query succeeded, not metrics are normal. Server at 99% CPU shows as "healthy."

**I6 — MEDIUM: No integration with RCA workflow**
Infra health page is completely isolated. No way to pull infra context into RCA investigation.

---

## 5. Intent Classification Findings

### Assessment: Too naive for real workloads

**IC1 — HIGH: Only 4 intents implemented, 9 were requested**
Only rca, knowledge, health, general. Missing: operational Q&A, troubleshooting, configuration lookup, dependency tracing, historical incident lookup.

**IC2 — HIGH: Critical misclassifications**
- "why did PAYROLL_EOD fail?" → classified as **general** (no INC ID). Should be RCA-type investigation.
- "find similar incidents" → **general**. Should trigger ServiceNow search.
- "is Kafka lag causing failures?" → **general**. Should use Splunk + investigation tools.
- "what changed in repo yesterday?" → **general**. Should call bitbucket.

**IC3 — HIGH: `/ask` endpoint has `tools: []`** (orchestrator:823)
General questions sent to LLM with empty tools array. LLM cannot call any MCP tools. Knowledge and health intents classified but treated identically to "hello."

**IC4 — MEDIUM: Knowledge intent doesn't route to vector retrieval**
Classified as knowledge but goes to same /ask handler with no tools. Intent classification adds overhead but no value.

**IC5 — LOW: Keyword patterns lack domain specificity**
`\bhow\s+(do|does|to|is)\b` catches non-domain queries.

---

## 6. Knowledge System Findings

### Strengths
- Clean `NormalizedRunbook` schema with `to_embedding_text()` output
- Good metadata extraction (job names, error signatures, related systems)
- Durable JSONL persistence before embedding
- `collection.upsert()` prevents duplicates

### Concerns

**K1 — MEDIUM: No stale KB handling**
No mechanism to expire, archive, or re-rank old runbook entries.

**K2 — MEDIUM: No retrieval explainability**
When past RCA surfaces during investigation, no indication of why it matched.

**K3 — LOW: Embedding errors silently lost**
If embedder is down, normalized runbook persists to JSONL but never embeds. No retry mechanism.

---

## 7. Operational Readiness Findings

**OP1 — HIGH: No startup validation**
No single command validates entire stack (Node orchestrator + Python sidecar + Streamlit). Need startup script with health gates.

**OP2 — HIGH: Config cache never invalidated** (config.py:71-78)
`load_config()` caches in module-level variable. After onboarding writes new config, running app reads old cache. Requires full restart.

**OP3 — MEDIUM: Single-threaded orchestrator with no session lock**
`max_concurrent_sessions: 1` configured but not enforced. Two simultaneous /analyze requests both get sessions.

**OP4 — MEDIUM: No structured logging**
Both servers use console.log/print. No JSON logging, no correlation IDs, no log levels.

**OP5 — LOW: Mock mode inconsistent across components**
Different check patterns in different files. Minimal fixture data.

---

## 8. Architecture Findings

### Strengths
- Clean MCP separation per integration
- YAML guidance system is genuinely application-agnostic
- Three-layer secret resolution is production-appropriate
- Sidecar pattern correctly eliminates shell-injection vector class

### Concerns

**A1 — HIGH: Prompt sprawl risk**
System prompt assembled from 5+ sources with no token counting or truncation. Can exceed effective context window.

**A2 — MEDIUM: Duplicated SSE parsing**
`analyze_stream()` and `ask_stream()` in orchestrator_client.py are identical except URL/payload. Should be shared helper.

**A3 — MEDIUM: `/ask` has no audit trail**
/analyze writes detailed audit entries. /ask writes nothing. General questions untracked.

**A4 — LOW: Import inside request handler** (sidecar:79-80)
Every POST to /preflight does lazy import. Minor latency.

---

## 9. Testing Findings

78 tests passing: schema (7), confidence overrides (6), normalizer (9), guidance (17), intent (12), repo manager (4), misc.

### Critical Gaps

**T1 — No tests for onboarding wizard** — `_save_config()` writes 3 YAML files with complex merge logic. Zero tests.

**T2 — No tests for infra health** — `render_spl()`, `get_server_groups()`, `get_metric_queries()`, `summarize_report()` untested.

**T3 — No integration tests** — No orchestrator-sidecar-MCP pipeline tests even with mocks.

**T4 — No tests for `/ask` endpoint** — New handler + SSE flow untested.

**T5 — No tests for feedback flow** — capture_feedback → ingest_to_runbook → normalize → embed untested beyond normalizer.

**T6 — Intent classification missing ambiguous cases** — No tests for failure descriptions without INC IDs.

---

## 10. Major Risks

| # | Risk | Likelihood | Impact |
|---|------|-----------|--------|
| 1 | Onboarding overwrites existing config | HIGH | CRITICAL |
| 2 | Intent misclassification sends RCA queries to empty-tool /ask | HIGH | HIGH |
| 3 | Infra health queries fail in non-SA-nix environments | CERTAIN | MEDIUM |
| 4 | Unbounded POST body crashes orchestrator | LOW | HIGH |
| 5 | No concurrent session control | MEDIUM | HIGH |

---

## 11. Missing Capabilities

1. Repository mapping in onboarding (Bitbucket repos, branches, Control-M paths)
2. LLM summarization of infra metrics (intelligent analysis, not raw tables)
3. Intent-specific tool routing (classified intents don't change tool availability)
4. Retry/queue for failed embeddings
5. Export/share RCA (PDF/email/Slack)
6. Startup script (launch all 3 processes with health gates)
7. Session history (review past investigations)
8. Rate limiting / auth on local HTTP APIs

---

## 12. High Priority Fixes

1. **Fix `_save_config()` to merge, not replace universes** — Back up config, preserve existing keys wizard doesn't touch
2. **Add body size limit to `readBody()`** — Cap at 1MB, return 413
3. **Give `/ask` access to MCP tools** — Pass `mcpServers` to session, just omit `submit_rca`
4. **Remove `import { execSync }` from orchestrator** — Unused import, latent risk
5. **Add intent-based RCA detection without INC ID** — Match job name patterns, failure keywords
6. **Add tests for `_save_config()`** — Verify it preserves existing config keys

---

## 13. Low Effort / High Impact Improvements

1. **Add `_sse_stream()` helper** — Deduplicate analyze_stream/ask_stream (5 min)
2. **Pre-populate onboarding from existing config** — Read config.yaml in step init (30 min)
3. **Replace credential masking with fixed `•••••••`** — Two lines (5 min)
4. **Add backup before onboarding save** — Copy to *.bak before overwriting (15 min)
5. **Remove `__import__("os")` in infra health** — Top-level import (5 min)
6. **Add `/ask` audit logging** — Reuse writeAuditEntry with mode: "ask" (15 min)
7. **Invalidate config cache after onboarding** — Call reset_config_cache() (5 min)
8. **Add startup health check script** — Validate all 3 processes are up (30 min)

---

## 14. Technical Debt Assessment

| Debt Item | Severity | Effort |
|-----------|----------|--------|
| Duplicated SSE parser in orchestrator_client.py | Low | 15 min |
| verify=False on all HTTP calls (7 occurrences) | Medium | 1 hr |
| No structured logging (JSON with trace IDs) | Medium | 2 hrs |
| Prompt assembly with no token budget | Medium | 2 hrs |
| Single-threaded orchestrator with no session lock | Medium | 1 hr |
| CORS * on local APIs | Medium | 15 min |
| No onboarding tests | High | 2 hrs |
| No infra health tests | Medium | 1 hr |

---

## 15. Suggested Next Iteration Roadmap

### Week 1 — Critical Fixes
1. Fix onboarding config merge (O1)
2. Add body size limit (S2)
3. Remove execSync import (S1)
4. Give /ask MCP tool access (IC3)
5. Add intent-based RCA detection for job-name queries (IC2)
6. Add onboarding + infra health unit tests (T1, T2)

### Week 2 — Infra Health v2
1. Route infra queries through Splunk MCP (not direct API)
2. Add threshold-based anomaly detection (CPU > 90% = critical)
3. Add LLM summarization of metrics via /ask with context
4. Integrate infra context into RCA workflow
5. Collect server groups and SPL templates in onboarding

### Week 3 — Operational Hardening
1. Startup script with health gates
2. JSON structured logging with trace IDs
3. Session concurrency lock
4. Config backup/restore mechanism
5. CORS restriction to localhost
6. Integration test suite with mock mode

### Week 4 — UX Polish
1. Pre-populate onboarding from existing config
2. Session history page
3. Export RCA to PDF/text
4. Retry failed embeddings
5. Intent confidence display in UI

---

## 16. Final Verdict

**Is this realistically deployable internally?**
Yes, for a supervised pilot with the RTCE team only, provided the onboarding config-overwrite bug (O1) is fixed first. Do not let operators run the onboarding wizard on a system with existing config.

**What will fail first under real operator usage?**
An operator will type "PAYROLL_EOD failed last night" without an INC number. The intent classifier routes to /ask with no tools. The LLM halluccinates an answer with zero evidence. Operator loses trust immediately.

**What will confuse operators most?**
1. Infra health page returning zero results (default SPL templates don't match their Splunk)
2. Running onboarding wizard and discovering existing config is gone
3. Intent classification implying specialized handling but everything non-INC getting same empty-tool response

**What improvements would dramatically increase trust/usability?**
1. **Give `/ask` full MCP tool access** — Makes knowledge, health, troubleshooting queries actually work. Biggest bang for buck.
2. **Fix onboarding to merge, not replace** — Prevents most catastrophic operator error.
3. **Add failure-keyword RCA detection** — Let operators describe problems by job name without knowing INC number.
4. **Add metric thresholds to infra health** — Turn raw numbers into red/yellow/green. Operators want "disk at 94%" not a table.

---

## 17. Reference: Finding ID Index

For quick lookup in follow-up sessions:

- **Security:** S1-S7
- **Onboarding:** O1-O6
- **RCA Quality:** R1-R3
- **Infra Health:** I1-I6
- **Intent Classification:** IC1-IC5
- **Knowledge System:** K1-K3
- **Operational Readiness:** OP1-OP5
- **Architecture:** A1-A4
- **Testing:** T1-T6
- **Major Risks:** 1-5
- **Missing Capabilities:** 1-8
- **High Priority Fixes:** 1-6
- **Low Effort/High Impact:** 1-8
- **Technical Debt:** 8 items
- **Roadmap:** 4 weeks, 20 items
