---
name: snow_navigation
description: How to interpret ServiceNow incident fields and navigate related records for RCA context.
triggers: ["servicenow", "snow", "incident", "INC", "PRB", "KB"]
universe: ["legacy", "new"]
version: 1
auto_load: false
---

# ServiceNow Navigation for RCA

## Key Incident Fields

- `short_description` — often contains the job name and error code
- `description` — more detail, sometimes with timestamps or error output
- `work_notes` — chronological investigation log from L1/L2 teams
- `close_notes` — what was done to resolve (most valuable for RCA)
- `close_code` — "Solved (Workaround)" vs "Solved (Permanently)" matters
- `problem_id` — link to PRB record if one exists
- `u_host` — which server was involved
- `u_application` — which application/service

## Using Work Notes

Work notes are chronological. Read them bottom-to-top (newest first) for:
- What the team already tried
- Any error messages they pasted
- Hostnames or job names they identified
- Whether a rerun was attempted

## Related Records

- `search_past_incidents(text)` — find prior incidents with the same error signature
- `search_problems(text)` — find open PRB tickets that may already be tracking this
- `search_kb(text)` — find knowledge base articles with resolution steps
