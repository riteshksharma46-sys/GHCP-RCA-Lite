"""Pydantic v2 schemas for structured RCA output."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class EvidenceRef(BaseModel):
    evidence_id: str = Field(
        ..., description="ID from a tool's response, e.g. 'snow-INC0012345' or 'splunk-evt-001'"
    )
    source: str = Field(..., description="Origin tool/server, e.g. 'snow_mcp', 'splunk_mcp'")
    quote: str = Field(..., max_length=500)
    relevance: str = Field(..., max_length=300)


class Hypothesis(BaseModel):
    hypothesis: str
    supporting_evidence: list[EvidenceRef]
    refuting_evidence: list[EvidenceRef] = Field(default_factory=list)
    verdict: Literal["accepted", "rejected", "inconclusive"]
    rationale: str


class RemediationAction(BaseModel):
    action: str
    type: Literal["tactical", "strategic"]
    rationale: str
    suggested_owner: str | None = None


class SimilarIncident(BaseModel):
    incident_id: str
    similarity_reasons: list[str]
    resolution_summary: str | None = None
    applies_here: bool
    why_or_why_not: str


class RCAOutput(BaseModel):
    schema_version: int = 1
    incident_id: str
    generated_at: datetime
    universe: str
    skills_loaded: list[str]
    model: str = ""

    summary: str = Field(..., max_length=600, description="One paragraph executive summary")

    trigger_event: str
    trigger_evidence: list[EvidenceRef] = Field(..., min_length=1)

    immediate_cause: str
    immediate_cause_evidence: list[EvidenceRef] = Field(..., min_length=1)

    root_cause: str
    root_cause_evidence: list[EvidenceRef] = Field(..., min_length=1)

    contributing_factors: list[str] = Field(default_factory=list)

    hypotheses_considered: list[Hypothesis] = Field(..., min_length=1)

    confidence: float = Field(..., ge=0.0, le=1.0)
    confidence_rationale: str

    knowledge_gaps: list[str] = Field(default_factory=list)

    similar_past_incidents: list[SimilarIncident] = Field(default_factory=list)
    remediation_actions: list[RemediationAction] = Field(..., min_length=1)

    applied_overrides: list[dict] = Field(default_factory=list)

    @field_validator("trigger_evidence", "immediate_cause_evidence", "root_cause_evidence")
    @classmethod
    def evidence_must_have_ids(cls, v):
        for e in v:
            if not e.evidence_id:
                raise ValueError("evidence_id is required and must be non-empty")
        return v


class NormalizedRunbook(BaseModel):
    """Structured representation of a feedback-verified RCA for clean vectorization."""

    runbook_id: str = Field(..., description="Unique ID, e.g. fb-<trace_id>")
    trace_id: str
    incident_id: str
    job_name: str = Field(default="", description="Primary failed job/process name")
    date: str = Field(..., description="ISO date of the incident")
    failure_reason: str = Field(default="", description="What went wrong (immediate cause)")
    resolution: str = Field(default="", description="How it was fixed (tactical remediation)")
    root_cause: str = Field(default="", description="Why it went wrong (root cause)")
    related_systems: list[str] = Field(default_factory=list, description="Systems/services involved")
    error_signatures: list[str] = Field(default_factory=list, description="Key error strings/codes")
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    universe: str = Field(default="")
    verified_at: str = Field(default="", description="ISO timestamp when feedback was given")
    source_summary: str = Field(default="", description="Original RCA summary for context")

    def to_embedding_text(self) -> str:
        """Produce a clean, structured text for vectorization."""
        parts = [
            f"Incident: {self.incident_id}",
        ]
        if self.job_name:
            parts.append(f"Job/Process: {self.job_name}")
        parts.append(f"Date: {self.date}")
        if self.failure_reason:
            parts.append(f"Failure Reason: {self.failure_reason}")
        if self.root_cause:
            parts.append(f"Root Cause: {self.root_cause}")
        if self.resolution:
            parts.append(f"Resolution: {self.resolution}")
        if self.related_systems:
            parts.append(f"Related Systems: {', '.join(self.related_systems)}")
        if self.error_signatures:
            parts.append(f"Error Signatures: {', '.join(self.error_signatures)}")
        parts.append(f"Confidence: {self.confidence:.2f}")
        return "\n".join(parts)
