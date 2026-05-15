---
name: canonical_investigation
description: The standard sequence for investigating a production incident. Auto-loaded for all incident analyses.
triggers: ["incident", "failure", "RCA", "root cause"]
universe: ["legacy", "new"]
version: 1
auto_load: true
---

# Canonical Investigation Protocol

When investigating an incident, work through these phases. Adapt order if the
incident shape demands it, but never skip phases without explicit reasoning.

## Phase 1: Incident context (always first)

1. `snow_mcp/get_incident(id)` — fetch the ticket.
2. Read: short description, description, work notes, assignment group, priority.
3. Note the incident time, the reported service, any user-supplied job names.
4. Look for hints in work notes: "Job X failed", "BatchID: Y", error codes (ORA-, java.lang.X).

## Phase 2: Identify the failed component

1. If the incident text names a Control-M job → proceed to Phase 3 with that name.
2. If not, list candidate jobs in the affected app:
   `bitbucket_mcp/list_jobs_in_app(app)`
3. Match candidates against incident time + service mentioned in SNOW.

## Phase 3: Understand what failed

1. `bitbucket_mcp/get_xml_plan(job_name)` — get the Control-M plan XML.
2. Parse the `<COMMAND>` element — that's the script.
3. Note `<HOST>`, dependencies (`<INCOND>`, `<OUTCOND>`), and the application/group context.

## Phase 4: Read the code

1. `bitbucket_mcp/get_file(repo, path, branch)` — fetch the script.
2. Understand: what does it do? What does it call?
3. `bitbucket_mcp/trace_script_calls(script_path)` — recursive trace.
4. `bitbucket_mcp/search_callers(symbol)` — who else calls this?
5. Note recent commits: `bitbucket_mcp/recent_commits(path, days=14)`. Recent changes are often the cause.

## Phase 5: Find evidence in logs

**CRITICAL for LEGACY universe:** Control-M sysout logs are ~80% unreliable in the
legacy environment. Do NOT default to searching sysout first. See the
legacy_controlm_jobs skill for the full constraint.

For legacy incidents:

1. Use the script path extracted from the Control-M XML plan (Phase 3).
2. Search Splunk for ps/ps_ext sourcetype with ARGS matching the script basename:
   ```
   splunk_mcp/search(
     spl="index={{splunk_indexes}} sourcetype IN (ps, ps_ext) host IN ({{splunk_hosts}}) ARGS=\"*<script_basename>*\"",
     earliest=<incident_time - 30m>,
     latest=<incident_time + 1h>
   )
   ```
3. If ps evidence shows the script ran, check the script source for stdout/stderr
   redirect destinations and search those next.
4. Only after exhausting ps-based evidence, attempt sysout search as a secondary check.
   Absence in sysout is NOT evidence the job failed to run.

For new-universe incidents: sysout may be more reliable — try sysout first,
fall back to ps if empty.

For both universes:
- Reference the splunk_indexes skill for canonical SPL patterns.
- Always validate time format with a 1-minute window first.
- Look for: stack traces, ERROR/FATAL lines, the script name, downstream impact.
- Refine the query if first pass returns nothing useful.

## Phase 6: Check prior context [MANDATORY — do NOT skip]

This phase is MANDATORY. You must complete ALL of these searches before
calling submit_rca. Skipping any will cap your confidence at 0.7.

1. `snow_mcp/search_past_incidents(text)` — same error signature before?
   Search with: job name, error code, service name. Try multiple queries.
2. `snow_mcp/search_problems(text)` — open or resolved PRB ticket?
3. `snow_mcp/search_kb(text)` — KB article with known resolution?
4. `knowledge_mcp/knowledge_search(query, sources=["vendor_docs"])` — vendor documentation.
5. `knowledge_mcp/knowledge_search(query, sources=["feedback_runbook"])` — previously verified
   RCAs from human feedback. This is your strongest evidence source for recurring issues.
   If a past verified RCA matches the current failure pattern, reference it in
   similar_past_incidents and weight it heavily in your hypothesis ranking.

If results are found: reference them in similar_past_incidents or evidence.
If no results: state "Searched past incidents/problems/KBs/verified RCAs — no matches found."

## Phase 6b: Check recent changes [MANDATORY — do NOT skip]

1. `bitbucket_mcp/recent_commits(repo, path, days=14)` for the script/code
   identified in Phase 4.
2. `snow_mcp/search_changes(query, window_days=7)` — search for recent change
   records (deployments, config changes, infra modifications). Most incidents
   are caused by recent changes.
3. If recent commits or changes exist: evaluate each one — could it have caused
   or contributed to the failure? Include this analysis in your RCA.
4. If no recent commits or changes: state "No code changes in last 14 days
   and no recent change records found."

## Phase 7: Generate and rank hypotheses

1. Based on all evidence gathered, generate at least 2-3 competing hypotheses.
2. For each hypothesis:
   - List supporting evidence (with evidence_ids from tool responses).
   - List refuting evidence (with evidence_ids).
   - Assign a verdict: "accepted", "rejected", or "inconclusive".
   - Write a rationale explaining why.
3. The accepted hypothesis becomes your root cause. Rejected hypotheses show
   you considered alternatives — this is required for a thorough investigation.

## Phase 8: Synthesize and submit

1. Verify you completed Phases 6, 6b, and 7. If not, go back and do them now.
2. Distinguish immediate cause (what broke) from root cause (why it could break).
3. State confidence honestly. Declare knowledge gaps.
4. Call `submit_rca({...})` with the complete payload including all hypotheses.

## When NOT to follow this sequence

- Network-wide outages (kabosu down, database down): Splunk first, not Control-M.
- Performance degradation (no specific failure): start with Splunk metrics, then code.
- Data correctness issues (no error logs): start with Bitbucket — find what wrote wrong data.
