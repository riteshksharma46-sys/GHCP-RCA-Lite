---
name: splunk_query_patterns
description: Advanced Splunk query patterns for RTCE incident investigation beyond the basics.
triggers: ["splunk", "query", "pattern", "spl", "advanced"]
universe: ["legacy", "new"]
version: 1
auto_load: false
---

# Advanced Splunk Query Patterns

## List all Control-M jobs run in last X hours

```spl
index={{splunk_indexes}} host IN ({{splunk_hosts}})
sourcetype="{{splunk_sourcetypes_sysout}}"
| rex field=source "sysout/(?<job_name>[^/]+)_LOG[^/]*"
| stats count earliest(_time) as first_seen latest(_time) as last_seen by job_name
| sort job_name
```

## Get execution duration for completed jobs

```spl
index={{splunk_indexes}} host IN ({{splunk_hosts}})
sourcetype="{{splunk_sourcetypes_sysout}}"
| rex field=source "sysout/(?<job_name>[^/]+)_LOG[^/]*"
| rex field=_raw "(?i)(?<status_text>'/.*Completed')"
| stats earliest(_time) as start latest(_time) as end values(exit_code) as exit_code by job_name
| sort start
```

## RTCE processes summary by source-app

```spl
index={{splunk_indexes}} sourcetype IN (ps, ps_ext)
host IN ({{splunk_hosts}})
| eval src_app=case(
    match(ARGS, "Algobatch"), "Algobatch",
    match(ARGS, "Citron"),    "Citron",
    match(ARGS, "RAG"),       "RAG",
    true(),                   "other"
  )
| stats count by src_app
```

## Correlate by timestamp across sources

When you have a failure time from Control-M, search across ALL sourcetypes
in a narrow window to see what else was happening:

```spl
index={{splunk_indexes}} host IN ({{splunk_hosts}})
earliest="<failure_time - 5m>" latest="<failure_time + 5m>"
(ERROR OR FATAL OR Exception OR "exit code" OR NOTOK)
| stats count by sourcetype source
| sort -count
```
