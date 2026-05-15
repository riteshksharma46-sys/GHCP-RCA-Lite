---
name: controlm_basics
description: How to identify and inspect Control-M jobs from incident notes and Bitbucket XML plans.
triggers: ["control-m", "controlm", "batch job", "job failed", "ctm"]
universe: ["legacy", "new"]
version: 1
auto_load: false
---

# Control-M Conventions

## XML Plan Structure

Each job is defined in a `<JOB>` element within a `<DEFTABLE>` XML file stored in Bitbucket.

Key elements:
- `<COMMAND>` — the script or command the job executes
- `<HOST>` — which server runs it
- `<INCOND>` — input conditions (dependencies from upstream jobs)
- `<OUTCOND>` — output conditions (signals to downstream jobs)
- `<ON STMT="*" CODE="NOTOK">` — what happens on failure (usually DOSHOUT alert)
- `<VARIABLE>` — job-level variables (ENV, LOG_DIR, etc.)

## Reading a Job Plan

1. Fetch via `bitbucket_mcp/get_xml_plan(job_name)`.
2. The response includes parsed fields: command, host, parents (INCOND), children (OUTCOND).
3. The command tells you what code to look at.
4. The dependencies tell you what must have succeeded first.
5. The children tell you what will be blocked if this job fails.

## Common Failure Patterns

- **Exit code 1**: Script-level error. Check the script's logic and error handling.
- **Exit code 127**: Command not found. The script path is wrong or missing.
- **NOTOK with no sysout**: The job ran but sysout capture failed (~80% in legacy).
- **Dependency not met**: An upstream INCOND was never satisfied — check the upstream job.
