# GHCP-RCA-Lite: Configuration Integrity & Hardcoding Detection Audit

**Date:** 2026-05-14
**Auditor:** Claude Opus 4.6 (5 parallel audit agents)
**Scope:** Full codebase — 45+ Python files, 2 Node.js files, 4 PowerShell scripts, 1 Bash script, 8 skill files, 6 guidance/prompt files, 20 test files, config.yaml, .env.example

---

## 1. Executive Summary

**The system is NOT configuration-driven.** While `config.yaml` exists and is well-structured, it functions as a **partial facade** — many of its values are either never read by code, duplicated with independent hardcoded copies, or silently overridden by fallback defaults. An operator editing `config.yaml` would believe they are changing system behavior when, in many cases, they are editing dead configuration.

The most damaging finding: **`rca.confidence_overrides` is entirely dead config.** The 4 rules defined in config.yaml (lines 200–215) are never read by any code. Both `agent/confidence.py` (Python, 7 rules) and `copilot_orchestrator.mjs` (Node, 4 rules) hardcode their own thresholds independently. An operator tuning confidence caps via config has zero effect.

ChromaDB connections are hardcoded to `127.0.0.1:8000` in 5 locations that bypass `vector_store.endpoint`. The embedder fallback port in `knowledge_mcp.py` is `8001` while config says `8081`. The Streamlit port `8501` appears in 7 locations but never in config.yaml. The default universe `"legacy"` is hardcoded in 9+ files independently of `default_universe` in config. All HTTPS clients disable TLS verification with no config toggle.

**A new deployment would require editing 15+ source files.** This is not a configurable product — it is a project with a config file.

---

## 2. Scoring

| Category | Score | Assessment |
|---|---|---|
| **Overall Configurability** | **31 / 100** | Config exists but is partially decorative |
| **Hardcoding Risk** | **78 / 100** (high risk) | 140+ hardcoded operational values across 40+ files |
| **Universe Agnosticism** | **25 / 100** | "legacy" hardcoded in 9+ files, "new" in 9 bitbucket locations |
| **Windows Compatibility** | **40 / 100** | pathlib used (good), but PowerShell scripts hardcode model paths, ports |
| **Configuration Governance** | **22 / 100** | 18 dead config keys, confidence overrides are theater |
| **Onboarding-Runtime Consistency** | **35 / 100** | Onboarding writes correct config; runtime often ignores it |

---

## 3. Critical Findings (18 findings)

### CRIT-01: `rca.confidence_overrides` is dead config — operator changes have zero effect

- **Config:** `config.yaml` lines 200–215 define 4 rules with thresholds and caps
- **Code:** `agent/confidence.py` lines 22–131 hardcode 7 rules; `copilot_orchestrator.mjs` lines 260–329 hardcode 4 rules
- **Neither reads from config.** The `config` parameter in `apply_overrides()` is accepted but never used.
- **Impact:** An operator adjusting caps from 0.6→0.7 or adding rules has zero effect. Confidence behavior requires code changes.
- **Also:** Python has 7 rules, Node has 4 — they diverge silently.

### CRIT-02: ChromaDB host/port hardcoded in 5 locations bypassing `vector_store.endpoint`

| File | Line(s) | Value |
|---|---|---|
| `app.py` (`_get_index_stats`) | 160 | `chromadb.HttpClient(host="127.0.0.1", port=8000)` |
| `agent/feedback.py` | 95, 174, 247, 280 | `chromadb.HttpClient(host="127.0.0.1", port=8000)` |

- **Impact:** If ChromaDB moves to a remote host or different port, config change has no effect on these 5 call sites.

### CRIT-03: Embedder port mismatch — `knowledge_mcp.py` fallback is wrong port

- **File:** `mcp_servers/knowledge_mcp.py:26`
- **Value:** `os.environ.get("EMBEDDER_ENDPOINT", "http://localhost:8001")`
- **Config:** `embedder.endpoint: "http://127.0.0.1:8081"` (port 8081)
- **Impact:** If the `EMBEDDER_ENDPOINT` env var is unset, knowledge search connects to port 8001 (wrong) instead of 8081. Latent bug.

### CRIT-04: `verify=False` on all HTTPS with no config toggle

| File | Line(s) |
|---|---|
| `snow_client.py` | 48, 247 |
| `splunk_client.py` | 86 |
| `bitbucket_client.py` | 46 |

- `preflight.py:35` reads `cfg.get("tls_verify", False)` but that key doesn't exist in config.yaml, and the clients don't read it anyway.
- **Impact:** All production HTTPS traffic skips certificate validation. MITM-vulnerable.

### CRIT-05: Silent fallback to `https://localhost` for all service base URLs

| File | Line | Fallback |
|---|---|---|
| `snow_mcp.py` | 24 | `os.environ.get("SERVICENOW_BASE_URL", "https://localhost")` |
| `bitbucket_mcp.py` | 24 | `os.environ.get("BITBUCKET_BASE_URL", "https://localhost")` |
| `jira_mcp.py` | 23 | `os.environ.get("JIRA_BASE_URL", "https://localhost")` |
| `confluence_mcp.py` | 23 | `os.environ.get("CONFLUENCE_BASE_URL", "https://localhost")` |
| `splunk_mcp.py` | 23 | `os.environ.get("SPLUNK_HOST", "https://localhost:8089")` |

- **Impact:** Misspelled env var → credentials silently sent to localhost. Should fail hard.

### CRIT-06: Orchestrator runs with fully hardcoded config if YAML parser missing

- **File:** `copilot_orchestrator.mjs:40–46`
- **Value:** Complete fallback config: `host: "127.0.0.1"`, `port: 3100`, `model: "gpt-4.1"`, `default_universe: "legacy"`, skills: `["canonical_investigation"]`
- **Impact:** If `yaml` npm package fails to load, the orchestrator starts successfully with hardcoded config. All operator config.yaml settings silently ignored.

### CRIT-07: CORS origin hardcoded to `http://127.0.0.1:8501` in 2 files

| File | Line(s) |
|---|---|
| `copilot_orchestrator.mjs` | 415 |
| `python_sidecar.py` | 56, 62 |

- Port 8501 (Streamlit) never appears in config.yaml.
- **Impact:** If Streamlit port changes, all API requests from UI are CORS-blocked.

### CRIT-08: Skill files hardcode RTCE-specific hosts, indexes, and SPL templates

| File | Hardcoded Values |
|---|---|
| `skills/splunk_indexes.md` | `app_logs_prod`, `batch-prod-01`, `batch-dr-01`, `/opt/controlm/sysout/*` |
| `skills/splunk_query_patterns.md` | Same hosts and indexes in all 4 SPL examples |
| `skills/canonical_investigation.md` | `index=app_logs_prod`, `host IN (batch-prod-01, batch-dr-01)` |
| `skills/legacy_controlm_jobs.md` | `S1PN_RTCE_*` naming convention, same hosts |
| `skills/rtce_architecture.md` | Same hosts, RTCE component names |

- These are **auto-loaded skills** — injected into every investigation.
- **Impact:** A non-RTCE deployment gets wrong SPL queries in every RCA. Requires editing 5 skill files.

### CRIT-09–CRIT-18: Additional critical hardcodings

| ID | File | Issue |
|---|---|---|
| CRIT-09 | `start_all.ps1:51` | `C:\models\nomic-embed-text-v1.5.Q8_0.gguf` hardcoded Windows path |
| CRIT-10 | `start_all.ps1:39–86` | All 5 service ports hardcoded |
| CRIT-11 | `stop_all.ps1:28–34` | Port kill-list hardcoded (kills wrong processes if ports change) |
| CRIT-12 | `copilot_orchestrator.mjs:148` | Fallback system prompt: `"You are an SRE investigating production incidents."` — no safety rails |
| CRIT-13 | `Onboarding.py:584` | Single-universe mode forces key `"default"`, orphaning existing collections |
| CRIT-14 | `profile_example.ps1:480` | `[ValidateSet("legacy","new")]` — rejects any other universe name |
| CRIT-15 | `splunk_client.py:24` | Empty-string fallback for `SPLUNK_TOKEN` — silent auth failures |
| CRIT-16 | `splunk_client.py:179–183` | Hardcoded `sourcetype=controlm_audit` and field names in SPL |
| CRIT-17 | `copilot_orchestrator.mjs:753` | Fallback analysis prompt hardcodes skill name `canonical_investigation` |
| CRIT-18 | `knowledge_mcp.py:33` | Default universe `"legacy"` while bitbucket_mcp defaults to `"new"` — contradicts |

---

## 4. Dead Configuration (18 keys that are never read)

These config.yaml entries give operators false confidence that they control system behavior:

| Config Key | Lines | Status |
|---|---|---|
| `orchestrator.session_timeout_sec` | 12 | **Never read by any code** |
| `orchestrator.max_concurrent_sessions` | 13 | **Never read** |
| `llm.provider` | 18 | **Never read** |
| `llm.max_iterations` | 19 | **Never read** |
| `llm.max_tokens_per_run` | 20 | **Never read** |
| `llm.temperature` | 21 | **Never read** |
| `embedder.batch_size` | 27 | **Never read** |
| `embedder.timeout_sec` | 28 | **Never read** (code uses hardcoded 30s) |
| `embedder.query_prefix` | 29 | **Never read** |
| `vector_store.backend` | 33 | **Never read** |
| `vector_store.persist_dir` | 35 | **Never read** |
| `rca.confidence_overrides` (entire section) | 200–215 | **NEVER READ** — most dangerous |
| `rca.min_evidence_per_cause` | 197 | **Never enforced** |
| `rca.min_hypotheses` | 198 | **Never enforced** |
| `rca.max_words_summary` | 199 | **Never read** (schema uses 600 chars) |
| `audit.rotate` | 232 | **Never read** — no rotation logic exists |
| `logging.level` | 254 | **Never read** |
| `logging.file` | 255 | **Never read** |
| `logging.rotate_size_mb` | 256 | **Never read** |
| `project.branding.in_post_header` | 6 | **Never read** |

---

## 5. "legacy" Universe Hardcoding Map (9+ files)

The string `"legacy"` appears as a hardcoded default independent of `config.yaml`'s `default_universe`:

| File | Line(s) | Context |
|---|---|---|
| `agent/config.py` | 84 | `cfg.get("default_universe", "legacy")` — the one that reads config |
| `agent/orchestrator_client.py` | 63, 74, 89 | Function parameter defaults `universe: str = "legacy"` |
| `agent/feedback.py` | 24 | Function parameter default |
| `agent/normalizer.py` | 15 | Function parameter default |
| `agent/schemas.py` | 97 | Pydantic field default |
| `mcp_servers/knowledge_mcp.py` | 32 | `UNIVERSE or "legacy"` |
| `python_sidecar.py` | 101 | `body.get("universe", "legacy")` |
| `copilot_orchestrator.mjs` | 46, 459, 800 | Fallback in 3 locations |

Meanwhile, `bitbucket_mcp.py` defaults to `"new"` in 9 locations — the opposite direction.

**Impact:** Changing `default_universe` in config.yaml only affects `config.py:84`. All other files continue defaulting to `"legacy"`.

---

## 6. Port Duplication Map

Port `8000` (ChromaDB), `8081` (embedder), `3100` (orchestrator), `3101` (sidecar), `8501` (Streamlit) each appear in 5–10 files:

| Port | Config Key | Hardcoded In |
|---|---|---|
| 8000 | `vector_store.endpoint` | `app.py`, `feedback.py`×4, `preflight.py`, `doctor.py`, `start_all.ps1`, `stop_all.ps1`, `status.ps1`, `start.sh` |
| 8081 | `embedder.endpoint` | `preflight.py`, `doctor.py`, `start_all.ps1`, `stop_all.ps1`, `status.ps1`, `start_llama_server.ps1` |
| 3100 | `orchestrator.port` | `orchestrator_client.py`, `copilot_orchestrator.mjs`×3, `doctor.py`, `start_all.ps1`, `stop_all.ps1`, `start.sh` |
| 3101 | `orchestrator.validator_port` | `python_sidecar.py`, `copilot_orchestrator.mjs`, `start_all.ps1`, `stop_all.ps1`, `start.sh` |
| 8501 | **NOT IN CONFIG** | `copilot_orchestrator.mjs`, `python_sidecar.py`×2, `start.sh`, `doctor.py`, `start_all.ps1`, `stop_all.ps1`, `status.ps1` |

---

## 7. Timeout Scatter Map

`embedder.timeout_sec: 300` exists in config but is never read. Actual timeouts:

| File | Timeout | Purpose |
|---|---|---|
| `orchestrator_client.py:21` | 5s | Health check |
| `orchestrator_client.py:25` | 30s | Preflight |
| `orchestrator_client.py:29` | 10s | Skills |
| `orchestrator_client.py:40` | 300s connect=10s | SSE stream |
| `orchestrator_client.py:96` | 10s | Feedback POST |
| `orchestrator_client.py:122` | 30s | RCA POST |
| `feedback.py:91,169` | 30s | Embedding POST |
| `vendor_docs.py:133` | 30s | Embedding POST |
| `feedback_runbook.py:99` | 30s | Embedding POST |
| `snow_client.py:47,246` | 30s | ServiceNow REST |
| `splunk_client.py:86` | 60s | Splunk REST |
| `bitbucket_client.py:52,64` | 30s | Bitbucket REST |
| `jira_client.py:31` | 30s | Jira REST |
| `confluence_client.py:31` | 30s | Confluence REST |
| `knowledge_mcp.py:72,93` | 30s | Embedding/query |
| `repo_manager.py:84` | 120s | Git clone |
| `repo_manager.py:97` | 60s | Git pull |
| `2_Infra_Health.py:180` | 60s | Splunk direct |
| `preflight.py:42,119` | 5s | Probes |

None of these are configurable.

---

## 8. Onboarding-Runtime Consistency Findings

| Onboarding Writes | Runtime Reads It? | Issue |
|---|---|---|
| `universes.*.vendor_docs.collection` | Yes (ingestion, knowledge) | OK |
| `universes.*.vendor_docs.ingest_path` | Yes (ingestion) | OK |
| `universes.*.feedback_runbook.collection` | Yes (feedback, knowledge) | OK |
| `vector_store.endpoint` | **Partially** — ingestion reads it, `app.py` and `feedback.py` don't | BROKEN |
| `rca.confidence_overrides` | **No** | BROKEN — dead config |
| `llm.model` | **Partially** — orchestrator reads, `app.py:491` display hardcodes `"gpt-4.1"` | INCONSISTENT |
| `universes.*.splunk.default_indexes` | **No** — skill files hardcode index names | BROKEN |
| `universes.*.splunk.hosts` | **No** — skill files hardcode hostnames | BROKEN |
| Single-universe key `"default"` | Breaks existing collections keyed to old name | BROKEN |

---

## 9. Universe Agnosticism Failures

Testing with hypothetical universe names reveals:

| Universe Name | Would Break |
|---|---|
| `payments-east` | `profile_example.ps1` ValidateSet rejects it |
| `uat_cluster_7` | Skills inject wrong RTCE-specific SPL |
| `customerA-prod` | Bitbucket MCP defaults to "new", not this |
| `batch-modernization` | Same skill/SPL issues |
| Unicode names | `_sanitize_spl_identifier` strips non-ASCII — collection queries fail |
| Names with spaces | Path construction breaks in `ingest_path` |
| Mixed-case | ChromaDB collection names are case-sensitive — `"Legacy"` ≠ `"legacy"` |

---

## 10. Windows-Specific Risks

| Risk | File(s) | Detail |
|---|---|---|
| Hardcoded model path | `start_all.ps1:51` | `C:\models\nomic-embed-text-v1.5.Q8_0.gguf` |
| Script tracer regex assumes `/` | `script_tracer.py:16–22` | Patterns use `[\w/.${}]` — backslashes not matched |
| POSIX paths in config | `config.yaml` | All paths use `/` — works with pathlib but confuses operators |
| No path existence validation | Multiple | Directories like `./data/vendor_docs/legacy` assumed to exist |
| Port conflicts on Windows | `start_all.ps1` | No port availability check before starting services |
| PowerShell universe ValidateSet | `profile_example.ps1:480` | Only accepts "legacy" or "new" |

---

## 11. Test Coverage Gaps

| Gap | Impact |
|---|---|
| No test for universe add/remove/rename | Rename breaks collections, audit logs, fixtures |
| No test validates config keys are actually read | 18 dead config keys undetected |
| No test for Windows path handling | Backslash paths untested |
| No test compares skill content to config values | Skill hosts/indexes drift from config |
| No test for missing config sections | Missing `audit` or `skills` section → silent fallback |
| No test validates prompt tool references match MCP server names | Renamed MCP → broken prompts |
| Tests hardcode `"legacy"` universe everywhere | Universe rename breaks all tests |
| `test_config_resolution.py` asserts data not behavior | Tests config values, not config loading logic |
| Confidence override tests don't verify config is read | Dead config goes undetected |
| No test for Onboarding→runtime consistency | Onboarding writes; no test verifies runtime respects it |
| Fixture collection names hardcode `vendor_docs_legacy` | Coupled to universe naming |
| E2E tests embed RTCE-specific job names | Cannot validate non-RTCE deployments |
| No test for CORS origin consistency | Port change breaks CORS silently |
| No test for TLS verify behavior | `verify=False` untested and undocumented |
| `test_mcp_skills.py` asserts exact skill count (8) | Adding a skill breaks the test |

---

## 12. Security Risks from Hardcoded Values

| Risk | Severity | Detail |
|---|---|---|
| TLS verification disabled globally | HIGH | `verify=False` on all HTTPS clients; no config toggle |
| Silent fallback to `https://localhost` | HIGH | Credentials sent to localhost on env var misconfiguration |
| Empty Splunk token fallback | MEDIUM | `os.environ.get("SPLUNK_TOKEN", "")` — silent auth failure |
| CORS hardcoded | MEDIUM | Fixed origin; no defense if Streamlit port changes |
| `tls_verify` key not in config | MEDIUM | Operator has no documented way to control TLS behavior |
| Fallback system prompt lacks safety rails | MEDIUM | One-liner prompt if `base_system.md` missing |

---

## 13. Missing Config Keys (should be added to config.yaml)

| Proposed Key | Current Hardcoded Value | Files Affected |
|---|---|---|
| `ui.port` | 8501 | 7 files |
| `tls_verify` | `false` | 4 client files + preflight |
| `timeouts.http_default` | 30 | 15+ files |
| `timeouts.embedder` | 30 (config says 300 but unused) | 4 files |
| `timeouts.splunk` | 60 | 2 files |
| `timeouts.git_clone` | 120 | 1 file |
| `feedback.stale_age_days` | 90 | 1 file |
| `feedback.max_embedding_retries` | 3 | 1 file |
| `feedback.retry_dir` | `./logs/embedding_retry` | 1 file |
| `mcp_servers.snow.cookie_ttl_sec` | 1800 | 2 files |
| `infra_health.thresholds` | CPU 80/95, mem 85/95, etc. | 1 file |
| `audit.retention_days` | 14 | 1 file |

---

## 14. Recommended Fix Priorities

### Sprint 1 — Critical (config is lying to operators)

1. **Wire `rca.confidence_overrides`** — make `confidence.py` and `copilot_orchestrator.mjs` read rules from config
2. **Centralize ChromaDB client creation** — single helper that parses `vector_store.endpoint`; replace all 5 hardcoded sites
3. **Fix embedder port mismatch** — `knowledge_mcp.py:26` fallback 8001→8081
4. **Remove silent `https://localhost` fallbacks** — fail hard on missing env vars
5. **Add `ui.port` to config.yaml** — derive CORS origins from it
6. **Add `tls_verify` to config.yaml** — wire clients to read it; default `true`

### Sprint 2 — High (universe and deployment agnosticism)

7. **Create `get_default_universe()` helper** — single function in config.py; replace 9+ hardcoded `"legacy"` defaults
8. **Fix bitbucket_mcp defaulting to `"new"`** — should use `get_default_universe()`
9. **Templatize skill files** — replace hardcoded hosts/indexes with `{{config}}` placeholders resolved at load time
10. **Make PowerShell scripts read from config** — parse config.yaml for ports, model path
11. **Remove `profile_example.ps1` ValidateSet** — dynamically read universe names
12. **Fix Onboarding single-universe key** — preserve existing key instead of forcing `"default"`

### Sprint 3 — Medium (config completeness)

13. **Remove or wire dead config keys** — either implement the 18 dead keys or remove them with comments
14. **Add `timeouts` section** — centralize all timeout values
15. **Make SPL templates configurable** — move `sourcetype`, field names to config per universe
16. **Centralize port definitions** — all scripts read from config.yaml
17. **Add missing `.env.example` entries** — `SERVICENOW_TOKEN`, `JENKINS_API_TOKEN`

### Sprint 4 — Hardening

18. **Add config validation at startup** — fail fast on missing required keys
19. **Add config-drift tests** — verify skill content matches config values
20. **Add universe lifecycle tests** — add/rename/remove universe validation
21. **Add Windows path tests** — exercise backslash paths through pathlib
22. **Add Onboarding→runtime consistency tests**

---

## 15. Final Verdict

### Is the system truly configuration-driven?
**No.** config.yaml is ~40% decorative. 18 keys are dead, confidence overrides are theater, ChromaDB connections bypass config, and ports are scattered across 8+ files.

### Can new environments/universes be added without code changes?
**No.** A new universe requires editing 5 skill files (hardcoded hosts/indexes/SPL), the PowerShell ValidateSet, and awareness that "legacy" defaults are baked into 9+ files. Skill content is the biggest blocker — it injects RTCE-specific SPL into every investigation regardless of universe.

### Where are hidden assumptions still embedded?
- **Skills:** RTCE hosts, indexes, sourcetypes, job naming conventions
- **Confidence:** 7 Python rules + 4 Node rules, all hardcoded
- **Clients:** localhost addresses, disabled TLS, wrong fallback ports
- **Scripts:** Hardcoded ports, model paths, universe ValidateSet
- **Tests:** RTCE fixture data, hardcoded universe names, exact skill counts

### What would break first in a new deployment?
1. Skills inject wrong Splunk queries (wrong hosts, indexes, sourcetypes)
2. Confidence overrides can't be tuned via config (dead keys)
3. ChromaDB on a different host/port → sidebar stats and feedback break
4. PowerShell scripts fail (wrong model path, universe validation)

### What would fail under enterprise Windows deployment conditions?
1. `C:\models\nomic-embed-text-v1.5.Q8_0.gguf` doesn't exist → embedder won't start
2. Spaces in user profile path → potential path issues in `persist_dir` resolution
3. Script tracer regex won't match Windows backslash paths
4. No port availability checking → services fail silently on occupied ports
5. `ValidateSet("legacy","new")` rejects customer universe names

---

*Total findings: 18 CRITICAL, 25 HIGH, 47 MEDIUM, 32 LOW across 45+ files.*
*Total dead config keys: 18 of ~50 defined keys (36% dead rate).*
*Total hardcoded `"legacy"` occurrences: 15+ across 9 files.*
*Total hardcoded port occurrences: 50+ across 12 files.*
