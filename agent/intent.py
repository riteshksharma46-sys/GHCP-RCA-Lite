"""Lightweight intent classifier for user queries.

Classifies queries into one of:
  - rca:        Incident investigation (contains INC number)
  - knowledge:  Vendor docs / knowledge base lookup
  - health:     Infrastructure health report request
  - general:    Everything else (routed to /ask)

Uses pattern matching — no LLM call needed.
"""

import re
from dataclasses import dataclass

from agent.guidance import get_incident_pattern


@dataclass
class Intent:
    name: str  # rca | knowledge | health | general
    confidence: float
    incident_id: str | None = None
    detail: str = ""


_RCA_KEYWORDS = [
    r"\b(?:fail(?:ed|ure|ing)?)\b",
    r"\b(?:crash(?:ed|ing)?)\b",
    r"\b(?:down|outage|degraded)\b",
    r"\b(?:error(?:ed|s)?)\b",
    r"\b(?:abort(?:ed|ing)?)\b",
    r"\b(?:broke|broken)\b",
    r"\b(?:incident|issue|problem)\b",
    r"\b(?:root\s*cause|rca)\b",
    r"\b(?:timed?\s*out|timeout)\b",
    r"\b(?:not\s+(?:running|working|responding|starting))\b",
]

_RCA_CONTEXT_KEYWORDS = [
    r"\bwhy\s+(?:did|does|is|was|were|has)\b",
    r"\bwhat\s+(?:caused|happened|went\s+wrong)\b",
    r"\binvestigat(?:e|ion)\b",
    r"\bdiagnos(?:e|tic|is)\b",
    r"\bjob\b", r"\bbatch\b", r"\bprocess\b", r"\bservice\b",
]

_HEALTH_KEYWORDS = [
    r"\bhealth\b", r"\binfra\b", r"\binfrastructure\b",
    r"\bcpu\b", r"\bram\b", r"\bmemory\b", r"\bdisk\b",
    r"\bnetwork\b", r"\bi/?o\b", r"\bserver[s]?\s+(status|health|metric)",
    r"\bperformance\s+(report|check|metric)",
    r"\bsystem\s+(health|status|check)",
]

_KNOWLEDGE_KEYWORDS = [
    r"\bdoc(?:s|umentation)?\b", r"\bknowledge\s*base\b",
    r"\bvendor\b", r"\bkb\b", r"\brunbook\b",
    r"\bhow\s+(do|does|to|is)\b", r"\bwhat\s+(is|are|does)\b",
    r"\bexplain\b", r"\btell\s+me\s+about\b",
    r"\bsearch\s+(docs|knowledge|vendor)\b",
    r"\bconfigur(?:e|ing|ation)\b", r"\bset\s*up\b", r"\bguide\b",
]


def classify(query: str) -> Intent:
    """Classify a user query into an intent."""
    q = query.strip()
    if not q:
        return Intent(name="general", confidence=1.0)

    # 1. Check for incident ID → RCA
    pattern = get_incident_pattern()
    inc_match = re.search(pattern, q, re.IGNORECASE)
    if inc_match:
        return Intent(
            name="rca",
            confidence=0.95,
            incident_id=inc_match.group(1).upper(),
        )

    q_lower = q.lower()

    # 2. Check for knowledge/docs keywords (before failure detection,
    #    because "how do I configure X timeout?" is knowledge, not RCA)
    knowledge_hits = sum(1 for kw in _KNOWLEDGE_KEYWORDS if re.search(kw, q_lower))
    if knowledge_hits >= 2:
        return Intent(name="knowledge", confidence=0.85, detail="multiple knowledge keywords")

    # 3. Check for failure descriptions (RCA without explicit INC ID)
    rca_hits = sum(1 for kw in _RCA_KEYWORDS if re.search(kw, q_lower))
    rca_ctx_hits = sum(1 for kw in _RCA_CONTEXT_KEYWORDS if re.search(kw, q_lower))
    if rca_hits >= 2 or (rca_hits >= 1 and rca_ctx_hits >= 1):
        return Intent(
            name="rca",
            confidence=0.75 if rca_hits >= 2 else 0.65,
            detail="failure description without incident ID",
        )

    # 3b. Single failure keyword — not enough for full RCA, but route to failure-aware /ask
    if rca_hits == 1:
        return Intent(
            name="failure",
            confidence=0.55,
            detail="single failure keyword — routed to failure-aware ask",
        )

    # 4. Check for health/infra keywords
    health_hits = sum(1 for kw in _HEALTH_KEYWORDS if re.search(kw, q_lower))
    if health_hits >= 2:
        return Intent(name="health", confidence=0.9, detail="multiple health keywords")
    if health_hits == 1:
        return Intent(name="health", confidence=0.7, detail="single health keyword")

    # 5. Single knowledge keyword (lower confidence, checked after health)
    if knowledge_hits == 1 and len(q.split()) > 3:
        return Intent(name="knowledge", confidence=0.6, detail="single knowledge keyword")

    # 6. Default to general
    return Intent(name="general", confidence=0.8)
