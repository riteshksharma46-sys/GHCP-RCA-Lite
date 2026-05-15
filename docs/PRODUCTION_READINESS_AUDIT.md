# GHCP-RCA-Lite Production Readiness Audit

**Date:** 2026-05-14
**Scope:** Full production-grade validation — UI, config governance, architecture, RCA consistency, Windows/Linux hybrid, docs, test coverage
**Codebase:** 42 Python source files (9,069 LOC), 1 Node.js orchestrator (1,211 LOC), 8 skill files, 5 PowerShell scripts, 175 tests across 21 test files

---

## 1. EXECUTIVE SUMMARY

GHCP-RCA-Lite is a well-architected, genuinely configuration-driven RCA platform that has made significant progress from its initial hardcoded state. The recent configuration integrity remediation addressed the worst dead-config and hardcoding issues. However, the platform is **not yet production-ready** for enterprise deployment.

**Three critical blockers prevent deployment:**
1. **Temperature not passed to the LLM** — `config.yaml` defines `temperature: 0.1` but the orchestrator never sends it to the Copilot SDK, meaning every investigation runs at uncontrolled temperature, destroying RCA reproducibility.
2. **Skill template placeholders not resolved** — Auto-loaded skills contain `{{splunk_indexes}}`, `{{splunk_hosts}}` placeholders that may reach the LLM as literal text, causing every Splunk query to fail or hallucinate.
3. **Windows process management uses PS Job IDs instead of OS PIDs** — `Start-Job` returns PowerShell job IDs, not process IDs. When the terminal closes, child processes become orphans that cannot be stopped by `stop_all.ps1`.

Beyond these blockers, there are 5 injection vulnerabilities in API clients (SPL, SNOW query, CQL, JQL, git URL credential exposure), no session timeout enforcement despite config support, and a single-threaded Python sidecar that will block under concurrent requests.

**Bottom line:** The architecture is sound, the configuration governance is largely correct, the RCA schema is well-designed, and the prompt system is sophisticated. But the gap between config-defined behavior and actually-consumed behavior remains the platform's fundamental weakness. Fix the three blockers, address the injection vulnerabilities, and this platform is deployable for internal use.

---

## 2. SCORECARDS

### Overall Readiness Score: 52/100

| Category | Score | Assessment |
|---|---|---|
| **Windows Compatibility** | 45/100 | PS Job ID bug, no health polling before ready, execution policy undocumented, Defender exclusions missing, OneDrive interference undocumented |
| **Linux Operational Awareness** | 72/100 | Control-M XML, shell tracing, Linux SPL queries are good. Script tracer misses .ksh/.bash extensions. Path normalization produces backslashes on Windows for Linux paths |
| **RCA Quality** | 68/100 | Strong schema, strong override system. Evidence cross-referencing missing. Empty hypothesis evidence passes. Summary/rationale can be empty strings |
| **RCA Consistency** | 35/100 | Temperature not passed (CRITICAL). Non-deterministic prompt library ordering. `output_format` skill not auto-loaded. No determinism tests |
| **Operational Readiness** | 40/100 | No session timeout. No concurrency control. No SSE keepalive. Single-threaded sidecar. No orchestrator health banner on main page |
| **Security** | 38/100 | 5 injection vectors (SPL, SNOW, CQL, JQL, git URL). TLS disabled in prod config. Credential in git clone URL. Splunk max_results uncapped |
| **Knowledge Retrieval** | 60/100 | ChromaDB integration works. Skill placeholders unresolved. knowledge_mcp uses v1 API while preflight probes v2. Collection names frozen at import |
| **UX / Onboarding** | 55/100 | Onboarding wizard is comprehensive but no skip-to-step. No orchestrator health banner. Universe change doesn't clear stale state. Credential save gives no visual feedback |
| **Infrastructure Reporting** | 62/100 | Health page is functional. Hardcoded Splunk port :8089. Uses httpx directly instead of SplunkClient. Own TLS setting instead of global |
| **Intent Classification** | 70/100 | Intent hints in orchestrator are well-designed. Knowledge queries enforce dual-source search. No fallback for unrecognized intents |
| **Configuration Governance** | 72/100 | Major improvement from baseline. Centralized helpers in config.py. 3 dead LLM config keys remain (temperature, max_iterations, max_tokens_per_run). bitbucket_client.py still has `universe: str = "new"` in 3 signatures |
| **Documentation Accuracy** | 45/100 | README says 96 tests (actual: 175). SETUP references nonexistent scripts. No Mac/Linux setup instructions. Stale audit reports in docs/ |
| **UI Reliability** | 50/100 | Index stats computed on every rerun. SystemExit silently swallowed. Error indicators missing for ChromaDB failures. Dual ingestion/refresh confusion |
| **Architecture Quality** | 70/100 | Good MCP isolation. Good separation of concerns. Missing: session timeouts, concurrency limits, SSE keepalive, log rotation for service stdout |

---

## 3. MAJOR STRENGTHS

1. **Genuinely configuration-driven architecture.** Config.yaml is the single source of truth for 95%+ of operational parameters. Centralized helpers (`get_tls_verify`, `get_timeout`, `get_default_universe`, `get_chroma_client`) prevent duplication.

2. **Sophisticated RCA quality enforcement.** 8 confidence override rules that read from config, enforce mandatory investigation steps, and cap confidence when the LLM shortcuts the protocol. Dual validation (Pydantic + JSON Schema).

3. **Strong prompt engineering.** Layered system prompt (base_system.md + behavioral instructions + investigation guidance + known error patterns + prompt library + skills). Configurable via YAML without code changes.

4. **Good MCP server isolation.** Each MCP server runs as a separate stdio process. A crash in one cannot crash another. Mock mode is consistent across all servers via `MOCK_MODE` env var.

5. **Comprehensive audit trail.** Every investigation logs trace_id, incident_id, universe, skills loaded, tool calls with timing, token usage, RCA output, confidence overrides, and duration. PII scrubbing with 9 regex patterns.

6. **Feedback learning loop.** Spot-on feedback triggers ingestion into the feedback_runbook collection, creating a growing knowledge base of verified RCAs. Stale entry management with configurable age threshold.

7. **Human ownership gate for ServiceNow posting.** Named reviewer required, ownership acknowledgment checkbox, minimum confidence threshold, and clear AI-disclosure template.

---

## 4. MAJOR RISKS

| Risk | Severity | Impact |
|---|---|---|
| Temperature not passed to SDK | CRITICAL | Every investigation runs at uncontrolled temperature — RCA outputs are non-reproducible |
| Skill template placeholders unresolved | CRITICAL | Auto-loaded skills may pass `{{splunk_indexes}}` literally to LLM — Splunk queries fail or hallucinate |
| PS Job IDs not OS PIDs | CRITICAL | Terminal close orphans all service processes; stop_all.ps1 cannot clean up |
| SPL injection via `search()` tool | CRITICAL | LLM-generated SPL executed without sanitization — data exfiltration possible |
| SNOW query injection | CRITICAL | Unsanitized text in sysparm_query — query logic manipulation possible |
| Credential embedded in git clone URL | CRITICAL | Token visible in process table, .git/config, and error messages |
| No session timeout enforcement | HIGH | Hung investigation blocks the server indefinitely |
| Single-threaded Python sidecar | HIGH | Concurrent validation/preflight/feedback requests block each other |
| No orchestrator health check on main page | HIGH | Users see raw ConnectError when orchestrator is down |
| Inline validator fallback checks only 7 of 12+ fields | HIGH | Python sidecar down → weak validation → malformed RCAs accepted |

---

## 5. CRITICAL FUNCTIONAL BREAKAGES

### 5.1 Temperature Not Consumed (CRITICAL)
**Files:** `config.yaml:25`, `scripts/copilot_orchestrator.mjs:738`
`config.yaml` defines `temperature: 0.1`, `max_iterations: 30`, `max_tokens_per_run: 200000`. None are read or passed to `client.createSession()`. The SDK uses its default temperature (likely 1.0). This completely undermines RCA consistency.
**Fix:** Pass `{ temperature: CONFIG.llm?.temperature ?? 0.1, maxTokens: CONFIG.llm?.max_tokens_per_run, maxIterations: CONFIG.llm?.max_iterations }` to `createSession()`.

### 5.2 Skill Placeholder Resolution (CRITICAL)
**Files:** `skills/canonical_investigation.md:55`, `skills/splunk_indexes.md`, `mcp_servers/skills_mcp.py`
Skills contain `{{splunk_indexes}}` and `{{splunk_hosts}}` placeholders. The `_resolve_skill_templates()` function exists in skills_mcp.py but may not be called consistently in the orchestrator's `buildSystemPrompt` path which reads skills directly from disk via `fs.readFile`. The Node path at orchestrator line 196 reads raw markdown and strips frontmatter — it does NOT call the Python skills_mcp template resolver.
**Fix:** Either implement template resolution in the JS orchestrator, or have the orchestrator call skills_mcp to load skills instead of reading files directly.

### 5.3 PS Job ID vs OS PID (CRITICAL)
**File:** `scripts/start_all.ps1:113-121`
`Start-Job` returns PS job IDs. `stop_all.ps1` tries `Stop-Job -Id` with stale IDs. On terminal close, child processes (chroma, node, python, streamlit) become unmanaged orphans.
**Fix:** Replace `Start-Job` with `Start-Process -PassThru` to capture real OS PIDs. Write PIDs to `.rca_jobs`. Use `Stop-Process -Id` in stop_all.ps1.

---

## 6. HIDDEN WINDOWS-SPECIFIC RISKS

| # | Risk | Files | Severity |
|---|------|-------|----------|
| W1 | Start-Job doesn't propagate full environment to child processes | start_all.ps1:52-55 | HIGH |
| W2 | No port conflict detection before starting services | start_all.ps1:50-105 | MEDIUM |
| W3 | No graceful shutdown — force-kill with no drain period | stop_all.ps1:50-59 | HIGH |
| W4 | No shutdown ordering — ChromaDB killed before orchestrator | stop_all.ps1:42-59 | MEDIUM |
| W5 | PowerShell execution policy not documented | SETUP.md | MEDIUM |
| W6 | Windows Defender may block unsigned executables/listeners | undocumented | HIGH |
| W7 | OneDrive sync interference with ChromaDB persistence | undocumented | MEDIUM |
| W8 | `msvcrt.locking` locks only 1 byte — concurrent audit writes corrupt | agent/audit.py:175 | HIGH |
| W9 | Long path (>260 char) support not documented | general | LOW |
| W10 | `_Kill-Port` kills ALL processes on port, not just RCA services | profile_example.ps1:68-80 | MEDIUM |
| W11 | Python config one-liners duplicated across 5 PS scripts, fail silently | all PS scripts | HIGH |
| W12 | `code_search.py:85` produces backslash paths for Linux repo files on Windows | code_search.py | MEDIUM |

---

## 7. HIDDEN LINUX-INVESTIGATION RISKS

| # | Risk | Files | Severity |
|---|------|-------|----------|
| L1 | Script tracer only detects `.sh` extensions — misses `.ksh`, `.bash`, extensionless | script_tracer.py:14-23 | MEDIUM |
| L2 | `search_failed_jobs` SPL has malformed logic (`exit_code!=* OR exit_code>0`) | splunk_client.py:182 | MEDIUM |
| L3 | Infra Health hardcodes Splunk port :8089 | 2_Infra_Health.py:177 | HIGH |
| L4 | Infra Health uses httpx directly instead of SplunkClient — no SPL sanitization | 2_Infra_Health.py:175-188 | MEDIUM |
| L5 | Infra Health reads own `tls_verify` from `infra_health.tls_verify`, not global | 2_Infra_Health.py:174 | MEDIUM |
| L6 | `bitbucket_client.py` still has `universe: str = "new"` hardcoded in 3 method signatures | bitbucket_client.py:84,190,261 | HIGH |

---

## 8. LOOPHOLES AND EDGE CASES

1. **Universe change doesn't invalidate cached state** — Switching universe in sidebar leaves stale preflight, index stats, and ingestion output from the previous universe. (`app.py:367-384`)

2. **Cross-midnight feedback lost** — `audit.py:_update_entry` only searches today's file. RCA at 23:58, feedback at 00:02 → feedback silently lost. (`audit.py:199`)

3. **LLM can submit empty confidence_rationale** — No min_length on the field. Passes both Pydantic and JSON Schema validation. (`schemas.py:65`)

4. **Hypothesis with zero supporting evidence passes** — `supporting_evidence` is a required list but has no min_length constraint. (`schemas.py:20`)

5. **knowledge_mcp collections frozen at import** — Collection names resolved once at module load. Config changes require MCP server restart. (`knowledge_mcp.py:62`)

6. **`_get_index_stats` called on every page interaction** — ChromaDB queried as a default arg on every Streamlit rerun. (`app.py:566`)

7. **Ingestion `SystemExit` silently swallowed** — `except SystemExit: pass` in `_run_ingestion` hides fatal errors. (`app.py:228-229`)

8. **Mock fixture schemas may diverge from real API responses** — No schema validation on fixtures. Tests pass but production could break. (all test fixtures)

---

## 9. SECURITY FINDINGS

| # | Finding | Severity | File |
|---|---------|----------|------|
| S1 | SPL injection — `search()` tool passes raw SPL from LLM to Splunk | CRITICAL | splunk_mcp.py:172, splunk_client.py:133 |
| S2 | SNOW query injection — unsanitized text in sysparm_query | CRITICAL | snow_client.py:105,119,144,176 |
| S3 | Credential embedded in git clone URL (visible in ps, .git/config) | CRITICAL | repo_manager.py:77-79 |
| S4 | CQL injection in Confluence client | CRITICAL | confluence_client.py:61-63 |
| S5 | JQL injection — raw JQL from LLM to Jira API | CRITICAL | jira_client.py:62-70 |
| S6 | TLS disabled in production config (`tls_verify: false`) | HIGH | config.yaml:27 |
| S7 | No MCP tool call exception handling — stack traces may leak to LLM | HIGH | all *_mcp.py call_tool handlers |
| S8 | Splunk max_results uncapped — resource exhaustion possible | MEDIUM | splunk_client.py:117 |
| S9 | Jira/Confluence clients don't honor global `tls_verify` setting | HIGH | jira_client.py:27, confluence_client.py:24 |
| S10 | `post_to_snow.render_disclosure` vulnerable to format string injection | MEDIUM | post_to_snow.py:47 |
| S11 | `generated_at` timestamp is LLM-provided, not server-generated | HIGH | schemas.py:44, orchestrator:700-718 |
| S12 | No SNOW `post_work_note` rate limiting — LLM loop could flood tickets | MEDIUM | snow_client.py:214 |

---

## 10. RCA QUALITY FINDINGS

1. **Empty strings pass for critical fields** — `summary`, `root_cause`, `immediate_cause`, `trigger_event`, `confidence_rationale` all accept empty strings. Add `min_length=1`.

2. **Hypothesis min_length is 1, not 2** — All prompts say "at least 2-3 hypotheses" but schema allows 1. The `single_hypothesis` override caps at 0.7 but doesn't reject.

3. **Evidence fabrication possible** — Evidence IDs are LLM-generated strings with no cross-reference to actual tool responses. No automated verification.

4. **Inline fallback validator is weak** — When sidecar is down, only 7 top-level fields checked. Evidence structure, hypothesis structure, remediation structure all skipped.

---

## 11. RCA CONSISTENCY FINDINGS

1. **CRITICAL: Temperature not passed** — The single largest consistency risk. Fix immediately.

2. **Non-deterministic prompt library ordering** — `fs.readdir()` returns OS-dependent ordering. Different file system states → different system prompts → different outputs.

3. **`output_format` skill not auto-loaded** — LLM relies solely on tool schema for format, producing variation in optional field population.

4. **No prompt hash in audit trail** — Cannot determine if the effective system prompt changed between investigations.

5. **Python/JS confidence override divergence** — `no_vendor_docs_search` and `no_feedback_search` rules have different matching logic between Python (checks args string) and JS (checks tool name only). The JS path is live.

---

## 12. KNOWLEDGE SYSTEM FINDINGS

1. **ChromaDB API version mismatch** — knowledge_mcp uses `/api/v1/` paths. Preflight probes `/api/v2/heartbeat`. Upgrade will break knowledge_mcp.

2. **Skill placeholders unresolved in orchestrator path** — The JS orchestrator reads skills directly from disk, bypassing Python's `_resolve_skill_templates()`.

3. **Collection names frozen at import time** — `_COLLECTION_MAP` in knowledge_mcp resolved once. No hot-reload.

4. **vendor_docs default extensions miss PDF/DOCX** — Hardcoded fallback is `[".txt", ".md"]` while config defines 7 extensions including PDF and DOCX.

5. **HTML ingestion returns raw tags** — Config includes `.html`/`.htm` in extensions but no HTML text extractor exists.

---

## 13. INFRA REPORTING FINDINGS

1. **Hardcoded Splunk port :8089** — `2_Infra_Health.py:177` bypasses SplunkClient with direct httpx calls.
2. **Uses own TLS setting** — Reads `infra_health.tls_verify` instead of global `tls_verify`.
3. **No auth error detection** — 401 responses show generic "HTTP 401" with no SSO refresh guidance.
4. **No cached results** — Requires manual button click on every page visit. No auto-run or last-run cache.

---

## 14. SKILLS SYSTEM FINDINGS

1. **Placeholder resolution gap** — Critical path (orchestrator reading skills) does not call `_resolve_skill_templates()`.
2. **Universe arrays hardcode only "legacy" and "new"** — New universes get no auto-loaded skills without editing every skill file.
3. **No wildcard universe support** — No `universe: ["*"]` syntax for skills that apply everywhere.
4. **`output_format` skill not auto-loaded** — Should be `auto_load: true` to anchor RCA structure.

---

## 15. UI/UX FINDINGS

| # | Finding | Severity | File |
|---|---------|----------|------|
| U1 | No orchestrator health check on main page — raw ConnectError when down | CRITICAL | app.py |
| U2 | Universe change doesn't clear stale session state | HIGH | app.py:367-384 |
| U3 | `_get_index_stats` called on every rerun (ChromaDB hit per click) | HIGH | app.py:566 |
| U4 | Ingestion runs synchronously, blocking Streamlit main thread | HIGH | app.py:217-232 |
| U5 | Onboarding step 1 blocks navigation if app_name empty — user stuck | MEDIUM | 1_Onboarding.py:351 |
| U6 | Credential save in Onboarding calls st.rerun(), wiping st.success() | MEDIUM | 1_Onboarding.py:460 |
| U7 | "Refresh now" label collision between connections and ingestion | HIGH | app.py:553,583 |
| U8 | Onboarding wizard has no skip-to-step capability | MEDIUM | 1_Onboarding.py:169 |
| U9 | No Knowledge Search page despite capability in config | LOW | config.yaml:57 |
| U10 | Credential management duplicated between sidebar and Onboarding | MEDIUM | app.py:677, 1_Onboarding.py:361 |
| U11 | `rca-sso` command referenced but doesn't exist in project | HIGH | app.py:268-286 |

---

## 16. AMBIGUOUS CONFIGURATION FINDINGS

1. **Branding references "RTCE"** — `display_name`, `tagline`, `post_header`, `disclosure_template` all hardcode "RTCE AI Lite". Operators deploying for other apps must find all references.

2. **`default_universe: "legacy"` ships as default** — New deployments may not have a "legacy" universe. `get_default_universe()` validates existence but the shipped config creates an assumption.

3. **Onboarding repos field is comma-delimited free text** — Users must enter `name, path, branch` per line. No validation, no examples, high error rate.

4. **Onboarding multi-universe mode lacks per-universe Splunk config** — Single-universe Splunk hosts/indexes are applied to all universes.

5. **Skills auto_load list hardcodes skill names** — `["canonical_investigation", "legacy_controlm_jobs", "splunk_indexes"]`. New skills require manual config edit.

---

## 17. HARDCODED / NON-PARAMETERIZED FINDINGS

| # | Value | File:Line | Fix |
|---|-------|-----------|-----|
| H1 | `universe: str = "new"` (3 methods) | bitbucket_client.py:84,190,261 | Use `get_default_universe()` |
| H2 | `temperature: 0.1` never consumed | config.yaml:25 → orchestrator | Pass to SDK |
| H3 | `max_iterations: 30` never consumed | config.yaml:23 → orchestrator | Pass to SDK |
| H4 | `max_tokens_per_run: 200000` never consumed | config.yaml:24 → orchestrator | Pass to SDK |
| H5 | Splunk port `:8089` in Infra Health | 2_Infra_Health.py:177 | Read from config |
| H6 | `infra_health.tls_verify` separate from global | 2_Infra_Health.py:174 | Use global `tls_verify` |
| H7 | knowledge_mcp env hardcodes endpoints | config.yaml:216-217 | Use `${VARIABLE}` references |
| H8 | Vendor docs default extensions `[".txt", ".md"]` | vendor_docs.py:84 | Match config defaults |
| H9 | `|| "legacy"` fallback in orchestrator (2 sites) | orchestrator:496,846 | Fatal error if missing |

---

## 18. DOCUMENTATION DRIFT FINDINGS

| # | Finding | Where |
|---|---------|-------|
| D1 | README says "96 tests" — actual count is 175 | README.md:115 |
| D2 | SETUP references `start_chroma.ps1`, `start_llama_server.ps1` — don't exist | SETUP.md:116-124 |
| D3 | No Mac/Linux setup instructions in SETUP.md | SETUP.md:24-50 |
| D4 | `SPLUNK_TOKEN` missing from SETUP secrets list | SETUP.md:72-79 |
| D5 | docs/ contains 5 versions of QA audit report — only latest should exist | docs/ |
| D6 | CONFIG_INTEGRITY_AUDIT.md findings partially stale after remediation | docs/ |
| D7 | `start.sh` not mentioned in README | README.md:64 |
| D8 | USER_GUIDE says `streamlit run pages/1_Onboarding.py` — may not work standalone | USER_GUIDE.md:81 |

---

## 19. ARCHITECTURE WEAKNESSES

1. **No session timeout enforcement** — `session_timeout_sec: 300` is in config but never read. A hung investigation blocks the single-concurrent-session server indefinitely.

2. **No concurrency control** — `max_concurrent_sessions: 1` in config but unenforced. Multiple `/analyze` requests all proceed simultaneously.

3. **No SSE keepalive** — 5-minute investigations with tool-call gaps. Corporate proxies timeout idle connections at 60-120s.

4. **Single-threaded sidecar** — `HTTPServer` blocks on each request. Concurrent preflight + validation requests queue.

5. **Non-atomic audit log writes on Windows** — `msvcrt.locking` locks 1 byte. Concurrent writes can interleave JSONL lines.

6. **No MCP server crash detection mid-investigation** — Preflight runs once. If an MCP server dies during analysis, failures surface only on the next tool call.

7. **Duplicate confidence override logic** — Python (`confidence.py`) and JS (`orchestrator`) both implement the same 8 rules with subtle differences. Single source of truth violated.

---

## 20. TEST COVERAGE GAPS

| Area | Status | Gap |
|------|--------|-----|
| Schema validation | Covered | — |
| Confidence overrides | Rules tested | Config-driven rules NOT tested |
| Config resolution | Basic tests | No test verifies runtime code reads config (not hardcodes) |
| MCP clients (mock) | Basic coverage | No schema drift detection on fixtures |
| Feedback flow | Happy path covered | Ingestion chunking/embedding untested |
| Ingestion modules | **NOT TESTED** | No test file exists |
| UI/Streamlit | Syntax check only | No rendering/interaction tests |
| Windows paths | **NOT TESTED** | Zero Windows-specific tests |
| RCA determinism | **NOT TESTED** | No same-input consistency test |
| Prompt safety | **NOT TESTED** | No adversarial/injection tests |
| Skill placeholder resolution | **NOT TESTED** | Critical gap given CRITICAL finding |
| E2E (real) | Mislabeled | `test_e2e_smoke.py` is component test, not E2E |

---

## 21. MAINTAINABILITY RISKS

1. **Python config one-liners in 5 PS scripts** — Fragile pattern duplicated everywhere. One malformed config.yaml silently falls back to wrong ports.

2. **Dual confidence override implementations** — Python and JS must stay in sync manually. Drift has already occurred for `no_vendor_docs_search` and `no_feedback_search`.

3. **Prompt library auto-injection** — Any `.yaml` file dropped in library/ with `inject_into_system_prompt: true` silently changes the system prompt. No review gate.

4. **No conftest.py** — Common test fixtures duplicated across files. Module-level `os.environ` mutations in tests can cause order-dependent failures.

---

## 22. HIGH PRIORITY FIXES (Do First)

| # | Fix | Impact | Effort |
|---|-----|--------|--------|
| 1 | Pass temperature/max_iterations/max_tokens to SDK | RCA consistency | Low — 3 lines in orchestrator |
| 2 | Implement skill template resolution in JS orchestrator | Splunk queries work | Medium — port Python resolver logic |
| 3 | Replace `Start-Job` with `Start-Process -PassThru` | Process management works | Medium — rewrite start_all.ps1 |
| 4 | Add SPL sanitization/allowlist to `search()` tool | Block injection | Medium |
| 5 | Sanitize SNOW sysparm_query parameters | Block injection | Low — escape `^`, `OR`, `NQ` |
| 6 | Use `GIT_ASKPASS` instead of URL credential embedding | Block credential exposure | Medium |
| 7 | Add session timeout with `Promise.race` in orchestrator | Prevent hung sessions | Low — 10 lines |
| 8 | Switch sidecar to `ThreadingHTTPServer` | Unblock concurrent requests | Trivial — 1 line |
| 9 | Add `min_length=1` to critical RCA string fields | Prevent empty RCAs | Low — 5 edits in schemas.py |
| 10 | Fix `_get_index_stats` call-on-every-rerun | Stop ChromaDB flooding | Low — 3 lines in app.py |

---

## 23. LOW EFFORT / HIGH IMPACT IMPROVEMENTS

1. **Add orchestrator health banner on main page** — 10 lines. Prevents the most common "why is nothing working" confusion.
2. **Sort prompt library files alphabetically** — 1 line. Ensures deterministic prompt construction.
3. **Make `output_format` skill `auto_load: true`** — 1 line in config. Anchors RCA structure.
4. **Add prompt hash to audit log** — 5 lines. Enables reproducibility debugging.
5. **Clear session state on universe change** — 5 lines. Prevents stale cross-universe data.
6. **`datetime.utcnow()` → `datetime.now(timezone.utc)`** — 2 call sites. Fixes deprecation.
7. **Add `tests/conftest.py` with shared fixtures** — Reduces duplication, fixes env pollution.

---

## 24. TECHNICAL DEBT ASSESSMENT

**Debt category breakdown:**
- **Dead config (3 keys):** `llm.temperature`, `llm.max_iterations`, `llm.max_tokens_per_run` — defined but never consumed.
- **Duplicate logic:** Confidence overrides in both Python and JS. Config reading one-liners in 5 PS scripts.
- **Stale docs:** 5 versions of QA audit report. README test count. SETUP referencing nonexistent scripts.
- **Missing abstractions:** Infra Health bypasses SplunkClient. No centralized mock mode detection. No shared test fixtures.
- **Hardcoded remnants:** 3 `universe: str = "new"` in bitbucket_client.py. Splunk :8089 in Infra Health. vendor_docs default extensions.

**Estimated remediation:** 2-3 sprints for a single developer to address all HIGH and CRITICAL findings.

---

## 25. SUGGESTED NEXT ITERATION ROADMAP

### Sprint 1 — Blockers & Security (1 week)
- [ ] Pass LLM config (temperature, max_iterations, max_tokens) to SDK
- [ ] Implement skill template resolution in JS orchestrator
- [ ] Replace Start-Job with Start-Process -PassThru in PS scripts
- [ ] Add SPL sanitization/allowlist
- [ ] Sanitize SNOW, CQL, JQL query parameters
- [ ] Use GIT_ASKPASS for git clone credentials
- [ ] Add session timeout enforcement
- [ ] Switch sidecar to ThreadingHTTPServer

### Sprint 2 — RCA Quality & Consistency (1 week)
- [ ] Add min_length=1 to critical schema fields
- [ ] Change hypotheses_considered min_length to 2
- [ ] Add evidence_id cross-reference against tool responses
- [ ] Align JS/Python confidence override implementations (consider removing Python, keep JS only)
- [ ] Sort prompt library alphabetically
- [ ] Auto-load output_format skill
- [ ] Add prompt hash to audit log
- [ ] Generate `generated_at` server-side

### Sprint 3 — Windows & Operational (1 week)
- [ ] Add health polling loops in start_all.ps1
- [ ] Add shutdown ordering in stop_all.ps1
- [ ] Centralize PS config reading into helper script
- [ ] Document Defender exclusions, execution policy, OneDrive avoidance
- [ ] Fix msvcrt.locking to lock full file
- [ ] Add SSE keepalive in orchestrator
- [ ] Add concurrency control in orchestrator
- [ ] Add orchestrator health banner on main page

### Sprint 4 — Testing & Docs (1 week)
- [ ] Add config-consumption integration tests
- [ ] Add skill placeholder resolution test
- [ ] Add ingestion module tests
- [ ] Add Windows path tests
- [ ] Add Streamlit AppTest UI tests
- [ ] Add RCA determinism test (same input → same structure)
- [ ] Fix README/SETUP documentation drift
- [ ] Create conftest.py with shared fixtures
- [ ] Clean up stale docs/ files

---

## 26. FINAL ASSESSMENT QUESTIONS

**Is this realistically deployable for internal Windows users?**
Not yet. The three CRITICAL blockers (temperature, skill placeholders, PS process management) must be fixed first. After Sprint 1, it would be deployable for supervised internal use with a small pilot team.

**What will fail first under real-world usage?**
Skill template placeholders reaching the LLM as literal `{{splunk_indexes}}` text, causing Splunk queries to fail on every investigation. Users will see "no log evidence found" and lose trust immediately.

**What workflows are still fragile?**
The investigation flow when the Python sidecar is down (falls back to weak inline validation). The feedback flow across midnight (lost updates). Universe switching (stale state). Ingestion on large document sets (blocks Streamlit thread).

**What operator mistakes are most likely?**
1. Starting services without running `rca-sso` first → auth failures everywhere.
2. Closing the PowerShell terminal → orphan processes holding ports.
3. Cloning into an OneDrive-synced folder → ChromaDB file locking failures.
4. Changing config.yaml without restarting the Node orchestrator → stale config.

**Which UI workflows are most dangerous/confusing?**
The "Refresh now" label collision (connections vs ingestion). Running ingestion without confirmation on a large doc set. Seeing stale data after switching universes.

**Where are hidden hardcoded assumptions still embedded?**
`bitbucket_client.py` (3 sites with `universe="new"`), Infra Health Splunk port, vendor_docs fallback extensions, knowledge_mcp environment endpoints in config.yaml, `|| "legacy"` fallback in orchestrator.

**Can new environments/universes truly be onboarded without code changes?**
Almost. The Onboarding wizard creates universe config correctly. But: (1) skills must be manually edited to include the new universe name, (2) `bitbucket_client.py` defaults to "new", (3) the orchestrator falls back to "legacy" if default_universe is unset. Add universe wildcard support in skills and fix the 3 bitbucket_client defaults.

**Are RCA outputs sufficiently consistent for enterprise operations?**
No — until temperature is passed to the SDK, outputs are non-reproducible. After that fix, with `temperature: 0.1`, they will be highly consistent in structure (enforced by tool schema) and mostly consistent in content (low but non-zero variance).

**Does the architecture scale operationally?**
For single-operator use (1 concurrent investigation), yes. For team use, no — no concurrency control, no session queuing, file-based audit logging becomes a bottleneck, and the single-threaded sidecar will block.

**What hidden support burden exists?**
SSO cookie refresh (manual process, error-prone), ChromaDB corruption recovery (no built-in repair), audit log rotation (only 14-day retention by default), and the fragile PS config one-liners that fail silently and produce wrong ports.

**What would dramatically improve trust, usability, maintainability, and RCA consistency?**
1. **Trust:** Fix temperature passthrough + add evidence cross-referencing + add RCA integrity hash.
2. **Usability:** Add orchestrator health banner + auto-run preflight on page load + fix universe state clearing.
3. **Maintainability:** Eliminate dual confidence override implementations + centralize PS config reading + add conftest.py.
4. **Consistency:** Fix temperature + sort prompt library + auto-load output_format + add prompt hash to audit.
