---
name: splunk_indexes
description: Splunk indexes, sourcetypes, hosts, and canonical SPL patterns for the RTCE environment.
triggers: ["splunk", "spl", "logs", "search", "ps", "sysout"]
universe: ["legacy", "new"]
version: 1
auto_load: true
---

# Splunk Reference (RTCE)

## Indexes

| Index | Contents | Use for |
|---|---|---|
| {{splunk_indexes}} | All RTCE application + Control-M + process logs | Production incidents |

## Sourcetypes

| Sourcetype | Source |
|---|---|
| `{{splunk_sourcetypes_sysout}}` | Control-M job sysout — ~80% unreliable for legacy |
| `ps`, `ps_ext` | Process listings — primary evidence source for job execution |

## Hosts (legacy)

`{{splunk_hosts}}`. Always query both.

## Canonical patterns

### Search by script name (PRIMARY for legacy job RCA)

```spl
index={{splunk_indexes}} sourcetype IN (ps, ps_ext) host IN ({{splunk_hosts}})
ARGS="*<script_name>*"
| sort _time
| table _time, host, USER, COMMAND, ARGS, PID, ELAPSED
```

### Search Control-M sysout for a specific job (may be empty)

```spl
index={{splunk_indexes}} host IN ({{splunk_hosts}})
sourcetype="{{splunk_sourcetypes_sysout}}"
| rex field=source "sysout/(?<job_name>[^/]+)_LOG[^/]*"
| where job_name="<JOB_NAME>"
| sort _time
| table _time, _raw
```

### Find failed jobs in a time window

```spl
index={{splunk_indexes}} host IN ({{splunk_hosts}})
sourcetype="{{splunk_sourcetypes_sysout}}"
| rex field=source "sysout/(?<job_name>[^/]+)_LOG[^/]*"
| rex field=_raw "(?i)(?<status_text>'/.*Failed')"
| where match(status_text, "Failed")
| stats earliest(_time) as start latest(_time) as end by job_name
```

### Time format

Use ISO 8601 with timezone offset, or Splunk relative time syntax:
- Absolute: `earliest="2026-05-05T05:00:00" latest="2026-05-05T06:00:00"`
- Relative: `earliest=-1h latest=now`

The current production system has had an `earliest_time` HTTP 400 bug — always
test the format with a one-minute window before running a full search.
