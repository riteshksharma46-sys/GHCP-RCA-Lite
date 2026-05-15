---
name: output_format
description: Requirements for the structured RCA output that submit_rca expects.
triggers: ["output", "format", "submit", "rca"]
universe: ["legacy", "new"]
version: 1
auto_load: false
---

# RCA Output Format

## Required Fields

When calling `submit_rca`, you must provide:

- `incident_id` — the INC number being investigated
- `summary` — one-paragraph executive summary (max 600 chars)
- `trigger_event` — what event started the failure chain
- `trigger_evidence` — at least one evidence citation for the trigger
- `immediate_cause` — what directly broke
- `immediate_cause_evidence` — at least one citation
- `root_cause` — why it could break (design flaw, missing check, etc.)
- `root_cause_evidence` — at least one citation
- `hypotheses_considered` — at least one hypothesis with supporting/refuting evidence
- `confidence` — 0.0 to 1.0, honestly assessed
- `confidence_rationale` — explain your confidence level
- `remediation_actions` — at least one action (tactical or strategic)

## Evidence Citations

Every `evidence_id` must reference a real piece of data you retrieved during investigation.
Format: `<source>-<identifier>`, e.g., `snow-INC0000001`, `splunk-evt-001`.

Each citation needs:
- `source` — which MCP server provided it (snow_mcp, splunk_mcp, etc.)
- `quote` — relevant excerpt (max 500 chars)
- `relevance` — why this evidence matters for the claim

## Distinguishing Causes

- **Immediate cause**: "The merge_mag_catalogue.sh script failed because input file was missing"
- **Root cause**: "The upstream prep job does not validate output before signaling completion"

These MUST be meaningfully different. If they're too similar, your confidence will be capped.

## Knowledge Gaps

Be honest. Common gaps:
- "Splunk SSO was expired; could not verify log evidence"
- "No sysout data available for the failed job (~80% unreliable in legacy)"
- "Could not find the upstream job's execution history"
