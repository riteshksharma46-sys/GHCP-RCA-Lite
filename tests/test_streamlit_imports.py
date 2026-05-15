"""Tests to verify app.py syntax and key imports resolve."""

import os
import sys

# Ensure the project root is on the path
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)


def test_app_syntax():
    import ast

    app_path = os.path.join(PROJECT_ROOT, "app.py")
    with open(app_path, encoding="utf-8") as f:
        ast.parse(f.read())


def test_agent_imports():
    from agent.config import load_config
    from agent.orchestrator_client import health_check
    from agent.post_to_snow import validate_post_request
    from agent.feedback import capture_feedback
