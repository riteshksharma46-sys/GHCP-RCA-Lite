"""Prompt library loader.

Reads YAML prompt templates from agent/prompts/library/ and provides
a simple interface for loading and rendering them.

Templates support {variable} substitution. Variables are defined in
the template's `variables` section with optional defaults.
"""

from pathlib import Path

import yaml

LIBRARY_DIR = Path(__file__).parent / "library"


def list_templates() -> list[dict]:
    """List all available prompt templates with metadata."""
    templates = []
    if not LIBRARY_DIR.exists():
        return templates

    for f in sorted(LIBRARY_DIR.glob("*.yaml")):
        try:
            with open(f, encoding="utf-8") as fh:
                data = yaml.safe_load(fh)
            templates.append({
                "file": f.name,
                "name": data.get("name", f.stem),
                "description": data.get("description", ""),
                "category": data.get("category", ""),
                "inject_into_system_prompt": data.get("inject_into_system_prompt", False),
                "variables": [v["name"] for v in data.get("variables", [])],
            })
        except Exception:
            continue

    return templates


def load_template(name: str) -> dict | None:
    """Load a prompt template by name (filename without .yaml, or the 'name' field)."""
    if not LIBRARY_DIR.exists():
        return None

    for f in LIBRARY_DIR.glob("*.yaml"):
        try:
            with open(f, encoding="utf-8") as fh:
                data = yaml.safe_load(fh)
            if f.stem == name or data.get("name", "").lower() == name.lower():
                return data
        except Exception:
            continue

    return None


def render_template(name: str, **variables) -> str:
    """Load a template and substitute variables.

    Missing variables use defaults from the template definition.
    Returns the rendered prompt string.

    Raises:
        ValueError: If template not found or required variable missing.
    """
    tmpl = load_template(name)
    if tmpl is None:
        raise ValueError(f"Prompt template '{name}' not found in {LIBRARY_DIR}")

    text = tmpl.get("template", tmpl.get("content", ""))

    # Apply defaults for missing variables
    for var_def in tmpl.get("variables", []):
        var_name = var_def["name"]
        if var_name not in variables:
            if "default" in var_def:
                variables[var_name] = var_def["default"]
            elif var_def.get("required", False):
                raise ValueError(f"Required variable '{var_name}' not provided for template '{name}'")

    # Substitute variables
    for key, value in variables.items():
        text = text.replace(f"{{{key}}}", str(value))

    return text.strip()
