---
name: rtce_architecture
description: High-level architecture of the Real-Time Credit Engine batch processing environment.
triggers: ["rtce", "architecture", "kabosu", "algobatch", "citron"]
universe: ["legacy", "new"]
version: 1
auto_load: false
---

# RTCE Architecture Overview

## Batch Processing Pipeline

The RTCE batch runs daily, orchestrated by Control-M. The pipeline flows through
numbered phases (01 through 07), each containing multiple jobs.

## Key Components

- **Control-M**: Job scheduler. Manages dependencies, retries, and alerting.
- **PDcubes**: Data aggregation system. Generates merged catalogue files.
- **Algobatch**: Algorithmic batch processor for risk calculations.
- **Citron**: Trade lifecycle management component.
- **Kabosu**: Core service — if Kabosu is down, everything stops.

## Common Failure Modes

1. **Input file missing**: Upstream job succeeded but didn't produce expected output.
2. **Stale PDcubes**: Cached data not refreshed after config change.
3. **Host failover**: Job runs on DR host but paths assume Prod Primary.
4. **Dependency timeout**: Upstream job slow → downstream INCOND never met.
5. **Kabosu unavailability**: Network or database issue → all downstream fails.

## Hosts (Legacy)

- `{{splunk_hosts}}` — Prod Primary (active) and DR/Standby
- Jobs may run on either depending on failover state.
