# GHCP-RCA-Lite Production Readiness Audit — V3

**Audit Date:** 2026-05-14
**Auditor Perspective:** SRE, Security Reviewer, AI Platform Architect, Incident Commander, Support Lead
**Scope:** Post-enhancement-cycle comprehensive review covering security, UX, accuracy, infra health, intent classification, knowledge management, operational readiness, architecture, and testing.
**Test Suite Baseline:** 164 tests passing, 2 skipped (optional MCP package)

---

## 1. Executive Summary

GHCP-RCA-Lite has matured significantly through multiple enhancement cycles. The platform now features a complete onboarding wizard, multi-intent routing, infrastructure health reporting, feedback-driven learning (including negative feedback), change record correlation, multi-hypothesis enforcement, and real-time UI status indicators.

**The system is deployable for internal use** with a small number of caveats. The architecture is clean (MCP separation, config-driven behavior, skill injection), the RCA workflow is thorough (10-step protocol with hard gates), and the feedback loop now genuinely closes. The primary risks are: TLS verification disabled by default in 3 of 4 MCP clients, no test coverage for the Node.js orchestrator, and the onboarding wizard requires too many individual clicks for credential entry.

**Overall Production Readiness: 8.1 / 10**

---

## 2. Overall Production Readiness Score

| Area | Score | Trend |
|------|-------|-------|
| Security | 7.5 / 10 | Improved (execSync removed, CORS restricted, PII scrubbing added) |
| Onboarding UX | 8.0 / 10 | Strong (8-step wizard, keyring storage, config backup) |
| RCA Quality | 8.5 / 10 | Strong (multi-hypothesis, change correlation, feedback loop) |
| Infra Health Reporting | 8.0 / 10 | Good (threshold-based anomaly detection, color-coded UI) |
| Intent Classification | 8.0 / 10 | Good (6 intents, priority ordering, borderline handling) |
| Knowledge System | 7.5 / 10 | Improved (feedback loop closes, negative learning, knowledge_ask fixed) |
| Operational Readiness | 8.0 / 10 | Good (start.sh, health gates, audit trail, PID tracking) |
| Architecture | 8.5 / 10 | Strong (MCP separation, config-driven, skill injection) |
| Testing | 7.0 / 10 | Adequate unit coverage, weak integration and zero orchestrator tests |

**Composite: 8.1 / 10**

---

## 3. Security Findings — 7.5 / 10

### Fixed Since Last Audit
- **execSync command injection: FIXED.** No `execSync`, `eval()`, or `Function()` calls found in the orchestrator. MCP servers are spawned via the Copilot SDK's managed stdio transport, not raw shell commands.
- **CORS: FIXED.** Hardcoded to `http://127.0.0.1:8501` instead of wildcard. Both Node orchestrator and Python sidecar enforce this.
- **PII scrubbing: IMPLEMENTED.** Regex-based patterns in both Python (`audit.py`) and Node (`copilot_orchestrator.mjs`). Patterns configured in `config.yaml`.
- **Body size limits: IMPLEMENTED.** Python sidecar enforces 1MB limit. Node orchestrator uses `readBody()` with bounded reads.
- **File locking: IMPLEMENTED.** Audit log updates use `fcntl.LOCK_EX` for atomic read-modify-write.
- **Permission whitelisting: IMPLEMENTED.** `onPermissionRequest` checks against allowed permission types.

### Remaining Issues

**CRITICAL:**
- **TLS verification disabled by default in 3 clients.** `snow_client.py` (line 48, 246), `splunk_client.py` (line 76), and `bitbucket_client.py` (line 46) all use `verify=False`. The `preflight.py` module reads `_tls_verify()` from config but defaults to `False`. In an enterprise network, this makes every API call MITM-vulnerable. `snow_client.py` and `splunk_client.py` don't even read the config flag — they're hardcoded `verify=False`.

**HIGH:**
- **PII scrubbing is regex-only, no built-in patterns for emails or IPs.** The 4 default patterns catch bearer tokens, passwords, credit card numbers, and SSNs. But email addresses, IP addresses, hostnames, and API keys in non-standard formats will leak to audit logs. The patterns are also not anchored, creating false positive risk.
- **Credential exposure in preflight error messages.** If a Splunk health check fails, the error message (which may contain the bearer token URL) is returned to the client in the JSON response. No token redaction in error paths.
- **Cookie path traversal.** `SERVICENOW_COOKIES_PATH` is read from env without path validation. A value like `../../etc/passwd` would be read and parsed as JSON (failing safely, but still an arbitrary file read attempt).

**MEDIUM:**
- **Permission whitelist is coarse.** `allowedPerms = ["read", "search", "query", "write"]` grants all four types to every MCP server. No per-server or per-universe scoping. The `write` permission is needed for `submit_rca` but grants write to all servers.
- **Config cache never invalidates.** `_config_cache` in `config.py` is set once per process. Credential rotation, config changes, or universe updates require a full process restart.
- **Keyring errors silently swallowed.** Line 55 of `config.py` catches all exceptions from keyring. If the keyring backend is unavailable (headless server, locked vault), the system silently falls through to default values without warning.

### Verdict
The command injection and CORS vulnerabilities are fixed. The remaining TLS issue is the most critical — it should be flipped to `verify=True` by default with a config override for dev environments. PII scrubbing is functional but needs email/IP patterns added.

---

## 4. Onboarding UX Findings — 8.0 / 10

### What Works Well
- **8-step guided wizard** covers all configuration needs: identity, credentials, repos, universes, skills, investigation hints, validation.
- **OS keyring for credentials** — secrets never written to config files. Uses `keyring.set_password(KEYRING_SERVICE, key)` with fallback to `.env`.
- **Config backup** — `shutil.copy2` creates `.bak` files before overwrite.
- **Config merge** — uses `setdefault()` to preserve existing values, not wholesale replace.
- **Cache reset** — calls `reset_config_cache()` after save.
- **Preflight validation** — Step 8 tests all connections before save.
- **Skill creation** — template-based skill creation with YAML frontmatter and regex validation.

### Issues Found

**HIGH:**
- **No mid-wizard persistence.** All onboarding state lives in `st.session_state.onboard_data`. If the Streamlit process crashes or the browser tab closes during Step 5, all data from Steps 1-4 is lost. For an 8-step wizard that may take 15+ minutes, this is a real risk.
- **Credential entry requires per-field save clicks.** For Splunk alone, the user must enter host, token, indexes, email — each with its own "Save to Keyring" button. Five services means 15+ individual save clicks. This feels tedious compared to a single "Save All" button per step.

**MEDIUM:**
- **No connection test during credential entry.** Credentials are saved to keyring in Step 3, but connection testing only happens in Step 8 (Validate). A user who enters a wrong Splunk token won't know until they reach the final step and must navigate back.
- **Repository parsing is fragile.** Repos are entered as text and parsed assuming `name, path, branch` format. Missing commas or extra spaces cause silent data drops — no error message, the repo just disappears.
- **Skill creation is buried.** The "Create New Skill" feature is inside an expander in Step 6. First-time users may never discover it.
- **No "go back" from Welcome.** Once the wizard starts, there's no way to exit without completing or abandoning.

**LOW:**
- **Multi-universe count capped at 5.** Hardcoded range 2-5 in the UI. Most users need 1-2, but the cap is arbitrary.
- **No progress indicator across steps.** User sees which step they're on but not total completion percentage.

### Can a new operator set this up without documentation?
**Mostly yes.** The wizard is self-explanatory for someone who knows their ServiceNow URL, Splunk token, and Bitbucket credentials. The main confusion point is understanding "universes" — the concept is domain-specific and not well-explained in the wizard. Adding a 2-sentence tooltip ("A universe is an isolated environment like 'production' or 'staging' — most teams need just one") would help significantly.

---

## 5. RCA Quality Findings — 8.5 / 10

### What Works Well
- **10-step investigation protocol** is thorough and prescriptive — leaves little room for the LLM to skip steps.
- **6 mandatory gates** before `submit_rca`: past incidents, verified RCAs, change records, code commits, knowledge base, hypothesis comparison.
- **7 confidence override rules** catch common LLM mistakes: insufficient evidence (cap 0.6), cause similarity (cap 0.5), missing past incident search (cap 0.7), missing change search (cap 0.75), missing knowledge search (cap 0.75), single hypothesis (cap 0.7), overconfidence without gaps (cap 0.8).
- **Multi-hypothesis enforcement** — prompt now requires 2-3 competing hypotheses with evidence for/against each. Schema already supports it (`hypotheses_considered` with `supporting_evidence`, `refuting_evidence`, `verdict`).
- **Change record correlation** — new `search_changes` tool queries ServiceNow CHG table. Addresses the ~60-70% of incidents caused by recent changes.
- **Feedback loop closes** — verified RCAs are embedded in ChromaDB and explicitly searched during future investigations (Phase 6, step 5 in canonical_investigation.md).
- **Negative learning** — incorrect RCAs embedded with `[INCORRECT RCA — DO NOT REPEAT]` prefix and `verdict: "incorrect"` metadata.
- **Chain-of-thought instruction** — "Reasoning approach" section at top of system prompt requires step-by-step thinking with evidence citation.

### Issues Found

**MEDIUM:**
- **No RCA regression testing.** There are no golden-file tests that verify "given this incident data, the LLM produces an RCA that contains X." The prompt changes are tested structurally (template loading, variable substitution) but never against actual LLM output quality. This is the hardest gap to fill but the most impactful for accuracy.
- **Hypothesis quality is unverifiable.** The system requires 2+ hypotheses, but there's no check that they're meaningfully different. The LLM could generate "database timeout" and "database connection timeout" as two hypotheses to satisfy the count.
- **Evidence quality is unweighted.** All evidence citations are treated equally. A direct Splunk log match and a tangential KB article both count as "1 evidence." No evidence quality scoring.
- **Infra-vs-app differentiation is prompt-only.** The system prompt mentions distinguishing infra failures from app failures, but there's no structural mechanism. The `failure` intent route searches past incidents and changes, but doesn't explicitly query infra metrics or correlate with the Infra Health page.

**LOW:**
- **Contributing factors are free-text.** No validation that contributing factors are distinct from root cause. The LLM sometimes lists the root cause rephrased as a contributing factor.
- **Remediation actions lack ownership tracking.** `suggested_owner` is optional and rarely populated by the LLM without explicit prompting.

### Verdict
RCA quality is the strongest area. The multi-hypothesis enforcement, change correlation, and feedback loop closure are significant improvements over the previous iteration. The main gap is the absence of output regression tests — you're relying entirely on prompt engineering and confidence overrides to maintain quality.

---

## 6. Infra Health Reporting Findings — 8.0 / 10

### What Works Well
- **Threshold-based anomaly detection** with per-metric warning/critical levels (CPU 80/95, memory 85/95, disk 80/90, IO wait 15/30, network errors 10/100, process count 500/1000).
- **Color-coded UI** — red/yellow/green expanders with critical/warning auto-expanded, OK collapsed.
- **Per-universe thresholds** — configurable via `config.yaml` with defaults.
- **Structured analysis** — `summarize_report()` generates markdown with key findings, per-metric status, and anomaly details.
- **SPL templates are pre-defined** — no dynamic query building, no injection risk.
- **Mock mode** — realistic random data per metric type for development/demo.
- **`evaluate_metric()`** — checks each data row against thresholds, sets status + anomalies list. `determine_overall_status()` uses worst-case across all metrics.

### Issues Found

**MEDIUM:**
- **No historical comparison.** Metrics are point-in-time snapshots with no baseline comparison. "CPU at 82%" triggers a warning, but if CPU has been 80-85% for weeks, it's normal. No trend detection.
- **SPL query failures are opaque.** If a Splunk query returns 0 results (wrong index, wrong hosts, wrong time range), the UI shows "No data" without suggesting why. A hint like "Check that hosts [X, Y] exist in index [Z]" would be actionable.
- **No auto-correlation with RCA.** If an infra health report shows CPU critical during the same window as an incident, there's no automatic linkage. The user must manually check both pages.
- **Server groups are static.** Defined in config, no dynamic discovery. Adding a new server requires config edit + restart.

**LOW:**
- **Metric list is not extensible without code changes.** The 6 metrics (CPU, memory, disk, IO, network, process) are hardcoded in `DEFAULT_METRIC_QUERIES`. Adding custom metrics (e.g., JVM heap, queue depth) requires editing `infra_health.py`.
- **TLS disabled by default** for Splunk API calls (same issue as Section 3).

### Would infra teams trust these summaries?
**For triage, yes.** The threshold-based approach is transparent — operators can see exactly why a metric is flagged. For deep analysis, no — the lack of historical comparison and trend detection means the summaries can't distinguish "this is always high" from "this just spiked." Adding a 24h baseline comparison would significantly increase trust.

---

## 7. Intent Classification Findings — 8.0 / 10

### What Works Well
- **6 intents** with clear priority ordering: INC ID (0.95) > knowledge (0.85, 2+ keywords) > RCA (0.75, 2+ failure keywords) > failure (0.55, 1 keyword) > health (0.7-0.9) > knowledge (0.6, 1 keyword) > general (0.8).
- **Knowledge-before-failure prioritization** — "how do I configure X timeout?" correctly routes to knowledge, not RCA.
- **Failure intent for borderline cases** — single failure keyword gets routed to `/ask` with failure-aware hints (past incident search, change records) rather than full RCA.
- **Intent-specific INTENT_HINTS** in the orchestrator — knowledge, health, failure, and general each get tailored tool-usage instructions.
- **`/skill_name` enforcement** — explicit override bypasses intent classifier.

### Test Results for Specified Prompts

| Prompt | Expected | Actual | Correct? |
|--------|----------|--------|----------|
| "why did PAYROLL_EOD fail?" | RCA | RCA (rca_hits=1 "fail" + ctx_hits=1 "why did") | Yes |
| "show CPU issues for settlement servers" | Health | Health (health_hits=1 "cpu") | Yes |
| "what does vendor doc say about MQ retry handling?" | Knowledge | Knowledge (knowledge_hits=2 "vendor" + "what does") | Yes |
| "find similar incidents" | RCA/General | RCA (rca_hits=1 "incident" + ctx_hits=0) → failure | Partial — routes to failure-aware /ask, not full RCA. Acceptable but imprecise. |
| "is Kafka lag causing failures?" | RCA | RCA (rca_hits=1 "failure" + ctx_hits=1 "is...causing") | Yes |
| "what changed in repo yesterday?" | Knowledge | Knowledge (knowledge_hits=1 "what" + query length >3) | Partial — routes to knowledge but should arguably route to a code/change search |
| "show infra health for app X" | Health | Health (health_hits=2 "infra" + "health") | Yes |

### Issues Found

**MEDIUM:**
- **"find similar incidents" misroutes.** The word "incident" is an RCA keyword, but "find similar" is a lookup intent, not a diagnosis intent. It routes to `failure` intent (single RCA keyword) which is suboptimal — it should search past incidents without starting a full investigation.
- **No "change" or "commit" intent.** "what changed in repo yesterday?" routes to knowledge (via "what"), but the user wants Bitbucket commit history, not a vector search. A dedicated `change` intent would help.
- **Health intent doesn't trigger Infra Health page.** Typing "show infra health" in the chat routes to `/ask` with health hints, but doesn't redirect to the actual Infra Health dashboard. The user gets a text response instead of the rich metric UI.
- **No intent confidence shown to user.** The classified intent and confidence are logged in audit but not displayed in the UI. Users can't see why a question was routed a certain way.

**LOW:**
- **Single-word queries with RCA keywords are too aggressive.** Typing just "error" classifies as `failure` (0.55 confidence). This is debatable — could be a general question about error handling.
- **No intent disambiguation.** If confidence is low (e.g., 0.55), the system should ask "Did you mean to investigate an incident, or ask a general question?" instead of guessing.

---

## 8. Knowledge System Findings — 7.5 / 10

### What Works Well
- **Feedback loop now closes end-to-end.** Spot-on RCAs are normalized → embedded → stored in `feedback_runbook_<universe>` → explicitly searched in Phase 6 of future investigations.
- **Negative learning implemented.** Incorrect RCAs embedded with `[INCORRECT RCA — DO NOT REPEAT]` prefix and `verdict: "incorrect"` metadata. Counter-examples surface during future knowledge searches.
- **`knowledge_ask` stub fixed.** Now returns all 5 retrieved chunks with source and score annotations instead of just the top chunk.
- **Normalized ingestion is structured.** `normalize_rca()` extracts job name, failure reason, root cause, resolution, related systems, error signatures (ORA-, java exceptions, exit codes, errno).
- **Retry queue for failed embeddings.** JSONL-based queue with max 3 retries.
- **Stale entry management.** `get_stale_entries()` finds entries older than 90 days; `archive_stale_entries()` moves them to archive collection.

### Issues Found

**HIGH:**
- **No deduplication in feedback_runbook.** If the same RCA is marked spot-on twice (e.g., user clicks twice, or two users review the same incident), it's embedded twice with different `runbook_id`s. Over time, this creates duplicates that inflate search results.
- **Negative RCAs are not deduplicated either.** An incorrect RCA re-submitted creates `neg-fb-<trace_id>` — unique per trace, but the same failure pattern could accumulate many negative entries.

**MEDIUM:**
- **Embedding quality is unmonitored.** No metrics on: retrieval precision, recall, embedding drift, collection size, or query latency. As the collection grows, search quality may degrade without anyone noticing.
- **No relevance threshold on search results.** `knowledge_search` returns the top N chunks by similarity score, but doesn't filter out low-relevance results. A score of 0.2 (barely relevant) is returned alongside 0.9 (highly relevant).
- **ChromaDB is single-node.** No replication, no backup strategy. If the ChromaDB data directory is lost, all verified RCAs and vendor docs are gone.

**LOW:**
- **Vendor doc ingestion pipeline is config-only.** Documents placed in `./data/vendor_docs/<universe>/` are ingested, but there's no UI for uploading or managing vendor docs. It's a file-drop workflow.
- **No embedding model versioning.** If the embedding model (`nomic-embed-text-v1.5`) is upgraded, existing embeddings become incompatible. No re-embedding pipeline exists.

---

## 9. Operational Readiness Findings — 8.0 / 10

### What Works Well
- **`start.sh`** handles dependency checks, config validation, sequential service startup with health gate polling (10 retries per service), PID tracking, and clean shutdown via `trap`.
- **Preflight endpoint** — `/preflight` tests all integrations (SNOW, Splunk, Bitbucket, Knowledge) and returns structured status.
- **Audit trail** — daily JSONL files with PII scrubbing, tool call timing, token usage, confidence scores, feedback, and SNOW post records.
- **Health endpoints** — both orchestrator (`/health`) and sidecar (`/health`) expose health checks.
- **Mock mode** — `MOCK_MODE=true` enables development without live credentials. All MCP servers and the infra health page support it.
- **Error visibility** — orchestrator errors include `actionable_hint` (e.g., "Run: copilot auth login").

### Issues Found

**HIGH:**
- **No log rotation.** Audit logs in `./logs/audit/` grow indefinitely. Config says `rotate: "daily"` but the code only creates daily files — it never deletes or compresses old ones. After months of use, the logs directory will consume significant disk.
- **No process supervisor.** `start.sh` starts 3 processes and traps SIGINT, but doesn't restart crashed services. If the orchestrator dies, the UI continues to run but all queries fail silently until the user notices and manually restarts.

**MEDIUM:**
- **`max_concurrent_sessions: 1`** — only one investigation can run at a time. If two operators use the same instance, the second query will block or fail. This is documented in config but not enforced with a user-friendly error.
- **No disk space monitoring.** ChromaDB, audit logs, and normalized runbooks all write to disk with no space checks. If disk fills up, multiple components fail simultaneously with opaque errors.
- **No alerting.** Service health is check-on-demand only. No proactive notification if Splunk SSO expires, SNOW cookies go stale, or ChromaDB becomes unreachable.

**LOW:**
- **Cross-platform: partial.** `fcntl.flock` in `audit.py` is Unix-only. On Windows, the import will fail. The `start.sh` script is bash-only. Windows users need manual startup.
- **Config reload requires restart.** The global `_config_cache` is never invalidated. After editing `config.yaml`, all three services must be restarted.

---

## 10. Architecture Findings — 8.5 / 10

### What Works Well
- **Clean MCP separation.** Each integration (SNOW, Splunk, Bitbucket, Jira, Confluence, Knowledge, Skills) is a standalone MCP server with its own client, tool definitions, and mock mode. Adding a new integration means adding one MCP server file and a config block.
- **Config-driven behavior.** Universes, skills, thresholds, investigation defaults, LLM settings, PII patterns, and post-to-SNOW rules are all in `config.yaml`. No code changes needed for most customizations.
- **Skill injection via system prompt.** Skills are markdown files loaded at session start. The `buildSystemPrompt(skills)` function concatenates base prompt + agent profile + skills. New domain knowledge is added by dropping a `.md` file.
- **Three-layer secret resolution** (env → keyring → default) is elegant and handles multiple deployment scenarios.
- **SSE streaming** — both `/analyze` and `/ask` use Server-Sent Events for real-time streaming of tool calls, results, assistant deltas, and completion events.
- **Audit trail design** — every session gets a trace ID, tool calls are timed, tokens counted, PII scrubbed, and feedback linked.

### Issues Found

**MEDIUM:**
- **Prompt sprawl across 4 locations.** System prompt content lives in: `base_system.md`, `agent_profile.yaml` (behavioral_instructions), `canonical_investigation.md` (skill), and `INTENT_HINTS` in `copilot_orchestrator.mjs`. A developer changing the investigation protocol must update at least 2-3 of these files. Consolidation or clear documentation of the prompt assembly chain would help.
- **Python sidecar is underutilized.** It handles validation and some routing, but most heavy lifting is in the Node orchestrator. Its role is unclear — is it a validation proxy or a future expansion point? If the former, it could be merged into the orchestrator.
- **No API versioning.** The orchestrator endpoints (`/analyze`, `/ask`, `/feedback`, `/post-rca`) have no version prefix. Adding breaking changes requires coordinating client and server deployments.

**LOW:**
- **Session timeout is configurable but not enforced.** `session_timeout_sec: 300` is in config but the orchestrator doesn't enforce it — the Copilot SDK manages its own session lifecycle.
- **Skills are loaded from disk on every session.** No caching of parsed skill content. For auto-loaded skills that rarely change, this adds unnecessary filesystem reads.

---

## 11. Testing Findings — 7.0 / 10

### Coverage Summary

| Category | Tests | Files | Coverage |
|----------|-------|-------|----------|
| Confidence overrides | 8 | test_confidence_overrides.py | Strong — all 7 rules tested |
| Intent classification | 18 | test_intent.py | Strong — all 6 intents + edge cases |
| Schemas | 7 | test_schemas.py | Adequate — validation, rejection |
| Config resolution | 8 | test_config_resolution.py | Good — env, keyring, universe |
| E2E smoke | 13 | test_e2e_smoke.py | Good — full pipeline sans orchestrator |
| Infra health | 20 | test_infra_health.py | Strong — SPL, thresholds, status |
| Guidance/prompts | 17 | test_guidance.py | Good — loading, rendering |
| Normalizer | 9 | test_normalizer.py | Good — extraction, persistence |
| Feedback flow | 7 | test_feedback_flow.py | Adequate — lifecycle, verdicts |
| Feedback retry | 5 | test_feedback_retry.py | Adequate — queue, retry, max |
| MCP servers (all) | 24 | test_mcp_*.py | Mock-only — no real API tests |
| Preflight | 9 | test_preflight.py | Good — SNOW, Splunk, TLS |
| Post-to-SNOW | 6 | test_post_to_snow.py | Good — validation, rendering |
| Onboarding | 5 | test_onboarding_save.py | Minimal — merge logic only |
| Orchestrator client | 6 | test_orchestrator_client.py | Partial — SSE parsing only |
| Repo manager | 4 | test_repo_manager.py | Minimal |
| Streamlit imports | 2 | test_streamlit_imports.py | Syntax-only |
| **Total** | **168** | **22 files** | |

### Critical Gaps

1. **No orchestrator server tests.** The Node.js orchestrator (`copilot_orchestrator.mjs`, ~1120 lines) has zero tests. This is the most critical single file in the system — it handles session creation, MCP spawning, SSE streaming, CORS, PII scrubbing, prompt assembly, and audit logging. Any regression here affects every workflow.
2. **No prompt regression tests.** No golden-file tests that verify LLM output quality given specific inputs. Prompt changes are structurally tested (loads correctly, variables substitute) but never validated for actual RCA quality.
3. **No Streamlit UI tests.** `app.py` (1033 lines) has only import checks. No component testing, no form submission testing, no streaming simulation.
4. **MCP servers are mock-only.** All 5 MCP server test files use mock mode. No integration tests against real APIs (even with test credentials).
5. **Missing tests for new features:**
   - `search_changes` in `snow_client.py` — no dedicated test
   - `_ingest_negative` in `feedback.py` — no dedicated test
   - `knowledge_ask` fixed implementation — no dedicated test
   - `failure` intent routing — only 2 basic tests

---

## 12. Major Risks

| Risk | Likelihood | Impact | Mitigation |
|------|-----------|--------|------------|
| TLS disabled → credential interception on enterprise network | High | Critical | Flip to `verify=True` default; add CA bundle config |
| Orchestrator regression with no tests | Medium | Critical | Add basic HTTP test suite for /health, /analyze, /ask |
| ChromaDB data loss (no backup) | Low | High | Add backup script; document recovery procedure |
| Log directory fills disk | High | Medium | Implement actual rotation (delete/compress >30 days) |
| Stale SNOW cookies causing cascading auth failures | High | Medium | Add proactive cookie freshness check in preflight |
| Single-user session limit blocks team use | Medium | Medium | Document limitation; add queue or error message |

---

## 13. Missing Capabilities

| Capability | Priority | Effort |
|-----------|----------|--------|
| Timeline reconstruction in RCA output | High | Medium |
| Blast radius / CMDB dependency mapping | High | Medium |
| Infra metric historical baseline comparison | Medium | Medium |
| RCA-to-infra-health auto-correlation | Medium | Low |
| Vendor doc upload UI (not file-drop) | Medium | Low |
| Intent disambiguation when confidence < 0.6 | Medium | Low |
| Health intent → Infra Health page redirect | Low | Low |
| Embedding model versioning / re-embedding pipeline | Low | High |
| Multi-user session support | Medium | Medium |
| Proactive alerting (cookie expiry, disk space) | Medium | Medium |

---

## 14. High Priority Fixes

1. **Enable TLS verification by default.** Change `verify=False` to `verify=_tls_verify()` in `snow_client.py`, `splunk_client.py`, and `bitbucket_client.py`. Set `tls_verify: true` as default in config. Add `tls_ca_bundle` config option for custom CA certificates.

2. **Add log rotation.** Implement actual deletion or compression of audit logs older than 30 days. The `rotate: "daily"` config key exists but does nothing.

3. **Add orchestrator tests.** At minimum: health endpoint, /analyze with mock MCP, /ask with intent hints, CORS rejection, PII scrubbing, SSE event format.

4. **Add tests for new features.** Dedicated tests for `search_changes`, `_ingest_negative`, `knowledge_ask` (multi-chunk), `failure` intent edge cases.

5. **Add PII patterns for emails and IPs.** Add `([\w.-]+@[\w.-]+\.\w+)` and `(\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b)` to default `pii_scrub_patterns`.

---

## 15. Low Effort / High Impact Improvements

| Improvement | Effort | Impact |
|------------|--------|--------|
| Add "Save All Credentials" button per onboarding step | 30 min | Reduces 15+ clicks to 5 |
| Show classified intent in chat UI as a caption | 15 min | Users understand routing decisions |
| Add "Test Connection" button next to each credential field | 1 hour | Catches bad credentials before Step 8 |
| Add relevance threshold filter to knowledge_search (drop <0.3) | 15 min | Reduces noise in retrieved chunks |
| Add tooltip explaining "universe" in onboarding Step 5 | 5 min | Eliminates main confusion point |
| Add deduplication check in feedback ingestion (by incident_id) | 30 min | Prevents duplicate embeddings |
| Show override reasons inline with confidence score in UI | 15 min | Already available in data, just needs display |

---

## 16. Technical Debt Assessment

| Debt Item | Severity | Accumulated From |
|-----------|----------|-----------------|
| TLS verify=False hardcoded in 3 clients | High | Initial implementation |
| No log rotation despite config key | Medium | Start.sh iteration |
| Prompt content split across 4 files | Medium | Organic growth over 4 iterations |
| Python sidecar role unclear | Low | Architecture decision |
| `datetime.utcnow()` deprecation warnings (14 occurrences) | Low | Python 3.12 migration |
| Config cache never invalidates | Medium | Original design |
| fcntl Unix-only (blocks Windows) | Low | Original design |
| Mock mode in MCP servers duplicates logic | Low | Test infrastructure growth |

---

## 17. Suggested Next Iteration Roadmap

### Iteration 5 — Security + Testing Hardening (1-2 days)
- [ ] Fix TLS verification (all 3 clients + default config)
- [ ] Add email/IP PII patterns
- [ ] Add orchestrator test suite (5-10 tests)
- [ ] Add tests for search_changes, _ingest_negative, knowledge_ask
- [ ] Implement log rotation (delete >30 days)

### Iteration 6 — UX Polish (1-2 days)
- [ ] Onboarding: "Save All" button per step, "Test Connection" per credential
- [ ] Chat UI: show intent classification, show override reasons inline
- [ ] Knowledge search: relevance threshold filter
- [ ] Feedback: deduplication by incident_id
- [ ] Add "universe" tooltip in onboarding

### Iteration 7 — RCA Accuracy (2-3 days)
- [ ] Timeline reconstruction (schema + prompt + UI)
- [ ] Blast radius / CMDB queries
- [ ] Infra-to-RCA auto-correlation
- [ ] Prompt regression test framework (golden files)

### Iteration 8 — Operational Maturity (2-3 days)
- [ ] Process supervisor (auto-restart crashed services)
- [ ] Proactive alerting (cookie/token expiry, disk space)
- [ ] Multi-user session queuing
- [ ] Infra health historical baselines
- [ ] ChromaDB backup script

---

## 18. Final Verdict

### Is this realistically deployable internally?
**Yes.** The system is functional, well-structured, and covers the core RCA workflow thoroughly. The 10-step investigation protocol with 7 confidence override rules provides genuine guardrails. The feedback loop closes. The onboarding wizard reduces setup from a multi-page runbook to a guided 15-minute flow. For a team of 2-5 operators sharing a single instance, this is deployable today with the TLS fix applied.

### What will fail first under real operator usage?
**ServiceNow cookie expiry.** Operators will hit 401 errors when cookies expire (typically every 8-24 hours) and won't immediately know how to refresh them. The error message says "Run rca-sso" but the process of refreshing cookies is still outside the system. A proactive "Your SNOW session expires in ~2 hours" warning in the sidebar would prevent this from being a daily irritation.

### What will confuse operators most?
**The "universe" concept.** Most operators coming from a single-environment background will not understand why they need to pick a universe. The default should work silently (single universe = no selector shown, which is already the case), but the onboarding wizard presents multi-universe as a prominent choice in Step 5 without enough context. Second confusion point: when an RCA gets low confidence, operators won't understand why unless override reasons are shown inline (they're available in the data but only visible in the raw JSON expander).

### What improvements would dramatically increase trust/usability?
1. **Show the investigation reasoning in real-time** — the "Reasoning approach" section tells the LLM to think step-by-step, but the assistant_delta stream only shows the final narrative. If the LLM's intermediate reasoning (hypothesis formation, evidence evaluation) were streamed as it works, operators would trust the output far more. This is a Copilot SDK limitation — `sendAndWait` returns the final response, not intermediate chain-of-thought.
2. **Inline confidence explanations** — when confidence is capped at 0.7 because no past incident search was done, show that reason next to the score in the main UI (not hidden in JSON). Operators need to know *why* the system is uncertain.
3. **One-click cookie refresh** — integrate the `rca-sso` flow into the UI or provide a "Refresh SNOW Session" button that handles it.
4. **Historical comparison for infra metrics** — "CPU at 83%" means nothing without context. "CPU at 83%, up from 45% baseline" is actionable.
