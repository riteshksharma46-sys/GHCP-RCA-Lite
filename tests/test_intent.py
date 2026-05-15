"""Tests for agent.intent — query classification."""

import pytest
from agent.intent import classify, Intent


class TestClassify:
    def test_incident_id_detected(self):
        result = classify("What happened with INC0012345?")
        assert result.name == "rca"
        assert result.incident_id == "INC0012345"

    def test_incident_id_case_insensitive(self):
        result = classify("look at inc1234567")
        assert result.name == "rca"
        assert result.incident_id == "INC1234567"

    def test_health_multiple_keywords(self):
        result = classify("What is the CPU and memory usage for the batch servers?")
        assert result.name == "health"
        assert result.confidence >= 0.9

    def test_health_single_keyword(self):
        result = classify("check server health")
        assert result.name == "health"

    def test_health_infra_keyword(self):
        result = classify("infrastructure disk and network report")
        assert result.name == "health"

    def test_knowledge_docs_keyword(self):
        result = classify("search the vendor docs for Oracle connection pooling")
        assert result.name == "knowledge"

    def test_knowledge_how_to(self):
        result = classify("how do I configure the batch scheduler timeout?")
        assert result.name == "knowledge"

    def test_knowledge_explain(self):
        result = classify("explain the RTCE clearance process from the documentation")
        assert result.name == "knowledge"

    def test_general_fallback(self):
        result = classify("hello")
        assert result.name == "general"

    def test_empty_query(self):
        result = classify("")
        assert result.name == "general"
        assert result.confidence == 1.0

    def test_general_short_query(self):
        result = classify("hi there")
        assert result.name == "general"

    def test_rca_failure_description_two_keywords(self):
        result = classify("PAYROLL_EOD job failed with timeout error")
        assert result.name == "rca"
        assert result.incident_id is None

    def test_rca_failure_with_context(self):
        result = classify("why did the batch process crash last night?")
        assert result.name == "rca"
        assert result.incident_id is None

    def test_rca_what_caused(self):
        result = classify("what caused the outage on the payment service?")
        assert result.name == "rca"

    def test_rca_not_working(self):
        result = classify("the scheduler service is not running")
        assert result.name == "rca"

    def test_rca_takes_priority_over_health(self):
        result = classify("INC0012345 server CPU high")
        assert result.name == "rca"
        assert result.incident_id == "INC0012345"

    def test_failure_single_keyword(self):
        result = classify("something is broken in the report")
        assert result.name == "failure"

    def test_failure_error_keyword(self):
        result = classify("getting an error on the dashboard")
        assert result.name == "failure"
