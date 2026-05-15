"""Tests for centralized guidance and prompt library."""

import pytest

from agent.guidance import (
    get_identity,
    get_incident_pattern,
    get_behavioral_instructions,
    get_investigation_defaults,
    get_splunk_guidance,
    get_known_error_patterns,
    get_application_context,
    get_posting_config,
    reset_guidance_cache,
    load_agent_profile,
    load_investigation_guidance,
)
from agent.prompts.loader import list_templates, load_template, render_template


class TestGuidance:
    def setup_method(self):
        reset_guidance_cache()

    def test_agent_profile_loads(self):
        profile = load_agent_profile()
        assert "identity" in profile
        assert "behavioral_instructions" in profile

    def test_identity_has_required_fields(self):
        identity = get_identity()
        assert "display_name" in identity
        assert "banner" in identity
        assert "greeting" in identity

    def test_incident_pattern_is_regex(self):
        import re
        pattern = get_incident_pattern()
        assert re.search(pattern, "INC0012345")
        assert not re.search(pattern, "hello world")

    def test_behavioral_instructions_nonempty(self):
        instructions = get_behavioral_instructions()
        assert len(instructions) > 50

    def test_investigation_defaults(self):
        defaults = get_investigation_defaults()
        assert "log_search_window_minutes_before" in defaults
        assert "max_trace_depth" in defaults

    def test_investigation_guidance_loads(self):
        guidance = load_investigation_guidance()
        assert "application" in guidance
        assert "splunk" in guidance

    def test_known_error_patterns(self):
        patterns = get_known_error_patterns()
        assert isinstance(patterns, list)
        assert len(patterns) > 0
        assert "pattern" in patterns[0]
        assert "category" in patterns[0]

    def test_application_context(self):
        ctx = get_application_context()
        assert "name" in ctx

    def test_splunk_guidance(self):
        splunk = get_splunk_guidance()
        assert "default_queries" in splunk or splunk == {}


class TestPromptLibrary:
    def test_list_templates(self):
        templates = list_templates()
        assert isinstance(templates, list)
        assert len(templates) >= 5
        names = [t["name"] for t in templates]
        assert "RCA Investigation" in names
        assert "Knowledge Retrieval" in names
        assert "Summarization" in names

    def test_load_template_by_filename(self):
        tmpl = load_template("rca_investigation")
        assert tmpl is not None
        assert "template" in tmpl
        assert "{incident_id}" in tmpl["template"]

    def test_load_template_by_name(self):
        tmpl = load_template("Summarization")
        assert tmpl is not None

    def test_load_template_not_found(self):
        tmpl = load_template("nonexistent_template_xyz")
        assert tmpl is None

    def test_render_template(self):
        result = render_template(
            "rca_investigation",
            incident_id="INC0012345",
            universe="legacy",
            skills="canonical_investigation",
        )
        assert "INC0012345" in result
        assert "legacy" in result

    def test_render_template_with_defaults(self):
        result = render_template(
            "knowledge_retrieval",
            query="batch failure",
            universe="legacy",
        )
        assert "batch failure" in result
        assert "5" in result  # default max_results

    def test_render_template_not_found(self):
        with pytest.raises(ValueError, match="not found"):
            render_template("nonexistent_xyz", foo="bar")

    def test_system_prompt_templates_have_content(self):
        templates = list_templates()
        injected = [t for t in templates if t.get("inject_into_system_prompt")]
        assert len(injected) >= 2  # confidence_scoring and operational_guidance
