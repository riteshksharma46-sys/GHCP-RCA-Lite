---
name: legacy_controlm_jobs
description: Legacy Control-M batch hierarchy, naming convention, and known sysout-unreliability workaround. Auto-loads for legacy universe incidents.
triggers: ["S1PN_RTCE", "control-m", "controlm", "batch", "sysout", "legacy"]
universe: ["legacy"]
version: 1
auto_load: true
---

# Legacy Control-M Jobs (RTCE)

## Naming
Jobs follow `S1PN_RTCE_<phase>_<function>`. Phase numbers correlate roughly to
time of batch (01 = start of batch, 07 = pre-close checks).

| Phase | Folder | Function |
|---|---|---|
| 01 | S1PN_RTCE_01_START_RUNUP | Start batch services, EOD flags |
| 02 | S1PN_RTCE_02_OPEN_CO_RECON | Co-recon batch |
| 03 | S1PN_RTCE_03_SIMULATION | Simulator (DCM-FF, MMS, lever_pricing) |
| 04 | S1PN_RTCE_04_STRESS_TEST | Stress tests (FXVHN, Citron, Calypso, Murex) |
| 05 | S1PN_RTCE_05_TLM_CALYPSO_DAILY | Daily batch (LDR pre-pull, prep, settle) |
| 06 | S1PN_RTCE_06_DAILY_BATCH | TLM_LDR_*, RBSN, monthly preload, RHF1 |
| 07 | S1PN_RTCE_07_CHECK_RUNTIME | Run-time checks (rate, exchange) |

## CRITICAL: Sysout is ~80% unreliable

In the legacy environment, ~80% of jobs fail to write to their `sysout` path.
Splunk searches against `sourcetype="{{splunk_sourcetypes_sysout}}"`
will frequently return nothing for jobs that ran successfully.

**Do NOT conclude "job didn't run" from sysout absence.** Treat sysout absence
as inconclusive, not as evidence.

## Investigation order for legacy incidents

1. Read the SNOW incident (snow_mcp/get_incident). Extract the named job.
2. Fetch the Control-M XML plan (bitbucket_mcp/get_xml_plan). Extract the
   <COMMAND> element — that's the script path.
3. Fetch the script source (bitbucket_mcp/get_file). Understand what it does
   and what it calls.
4. Search Splunk for the script execution by `ps` (splunk_mcp/search with
   sourcetype IN (ps, ps_ext) and ARGS matching the script name/path).
   THIS IS THE PRIMARY EVIDENCE SOURCE, not sysout.
5. Optionally search sysout for the job, knowing it may be empty (~80%).
6. For downstream impact, search application logs in the same time window.

## Hosts
- `{{splunk_hosts}}` — Prod Primary and DR/Standby
Always query both with `host IN (...)`.
