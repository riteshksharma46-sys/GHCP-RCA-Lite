"""MCP server: Skills — stdio transport, JSON-RPC 2.0.

Reads skills/*.md files from disk and exposes them as tools.

Tools: list_skills, load_skill, suggest_skills.

Environment variables:
  SKILLS_DIR  — Path to the skills directory (default: ./skills)
"""

import json
import os
import re
from pathlib import Path

import yaml

from mcp.server import Server
from mcp.types import TextContent, Tool

SKILLS_DIR = Path(os.environ.get("SKILLS_DIR", "./skills"))

# ---------------------------------------------------------------------------
# Config loading
# ---------------------------------------------------------------------------

def _load_config() -> dict:
    """Load config.yaml from the project root."""
    config_path = Path(__file__).parents[1] / "config.yaml"
    if config_path.exists():
        with open(config_path, encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    return {}


def _resolve_skill_templates(content: str, universe: str, cfg: dict) -> str:
    """Replace {{placeholder}} tokens in skill content with config values.

    Supported placeholders:
      {{splunk_indexes}}              - comma-separated default indexes
      {{splunk_hosts}}                - comma-separated hosts
      {{splunk_sourcetypes_sysout}}   - sysout sourcetypes
    """
    uni_cfg = cfg.get("universes", {}).get(universe, {})
    splunk_cfg = uni_cfg.get("splunk", {})

    replacements = {
        "{{splunk_indexes}}": ", ".join(splunk_cfg.get("default_indexes", [])),
        "{{splunk_hosts}}": ", ".join(splunk_cfg.get("hosts", [])),
        "{{splunk_sourcetypes_sysout}}": ", ".join(
            splunk_cfg.get("services", {})
            .get("controlm_sysout", {})
            .get("sourcetypes", [])
        ),
    }

    for placeholder, value in replacements.items():
        if value:
            content = content.replace(placeholder, value)

    return content

server = Server("skills")


# ---------------------------------------------------------------------------
# Frontmatter parsing
# ---------------------------------------------------------------------------

def _parse_frontmatter(content: str) -> tuple[dict, str]:
    """Parse YAML frontmatter between --- delimiters.

    Returns (metadata_dict, body_without_frontmatter).
    If no frontmatter is present, returns ({}, content).
    """
    if not content.startswith("---"):
        return {}, content

    # Find the closing ---
    end = content.find("\n---", 3)
    if end == -1:
        return {}, content

    fm_block = content[3:end].strip()
    body = content[end + 4:].lstrip("\n")

    metadata: dict = {}
    for line in fm_block.splitlines():
        line = line.strip()
        if not line or ":" not in line:
            continue
        key, _, value = line.partition(":")
        key = key.strip()
        value = value.strip()

        # Parse simple YAML lists: ["a", "b", "c"]
        if value.startswith("[") and value.endswith("]"):
            inner = value[1:-1]
            # Split on commas, strip quotes and whitespace
            items = [
                re.sub(r'^["\']|["\']$', "", item.strip())
                for item in inner.split(",")
                if item.strip()
            ]
            metadata[key] = items
        elif value.isdigit():
            metadata[key] = int(value)
        elif value.lower() == "true":
            metadata[key] = True
        elif value.lower() == "false":
            metadata[key] = False
        else:
            # Strip surrounding quotes if present
            metadata[key] = re.sub(r'^["\']|["\']$', "", value)

    return metadata, body


def _load_all_skills() -> list[dict]:
    """Scan SKILLS_DIR and return a list of skill metadata dicts."""
    skills_dir = SKILLS_DIR
    if not skills_dir.is_absolute():
        # Resolve relative to the project root (two levels up from this file)
        skills_dir = Path(__file__).parents[1] / skills_dir

    if not skills_dir.exists():
        return []

    skills = []
    for md_file in sorted(skills_dir.glob("*.md")):
        content = md_file.read_text(encoding="utf-8")
        meta, _body = _parse_frontmatter(content)

        name = meta.get("name") or md_file.stem
        skills.append(
            {
                "name": name,
                "description": meta.get("description", ""),
                "triggers": meta.get("triggers", []),
                "universe": meta.get("universe", []),
                "version": meta.get("version", 1),
                "auto_load": meta.get("auto_load", False),
                "_path": str(md_file),
            }
        )
    return skills


def _skill_by_name(name: str) -> dict | None:
    """Find a skill entry by its name field."""
    for skill in _load_all_skills():
        if skill["name"] == name:
            return skill
    return None


# ---------------------------------------------------------------------------
# Tool handlers
# ---------------------------------------------------------------------------

def _handle_list_skills(universe: str | None) -> list[dict]:
    skills = _load_all_skills()
    if universe:
        skills = [
            s for s in skills
            if not s["universe"] or universe in s["universe"]
        ]
    return [
        {
            "name": s["name"],
            "description": s["description"],
            "triggers": s["triggers"],
            "version": s["version"],
            "auto_load": s["auto_load"],
        }
        for s in skills
    ]


def _handle_load_skill(name: str, universe: str | None = None) -> dict:
    skill = _skill_by_name(name)
    if skill is None:
        return {"ok": False, "detail": f"Skill '{name}' not found."}

    content = Path(skill["_path"]).read_text(encoding="utf-8")
    _meta, body = _parse_frontmatter(content)

    # Resolve template placeholders from config
    cfg = _load_config()
    resolve_universe = universe or cfg.get("default_universe", "legacy")
    body = _resolve_skill_templates(body, resolve_universe, cfg)

    return {"name": name, "content_markdown": body}


def _handle_suggest_skills(text: str, max_suggestions: int) -> list[dict]:
    """Simple keyword matching against skill triggers."""
    text_lower = text.lower()
    scored: list[dict] = []

    for skill in _load_all_skills():
        triggers = [t.lower() for t in skill["triggers"]]
        matched = [t for t in triggers if t in text_lower]
        if matched:
            score = round(len(matched) / max(len(triggers), 1), 3)
            scored.append(
                {
                    "name": skill["name"],
                    "score": score,
                    "reason": f"Matched trigger(s): {', '.join(matched)}",
                }
            )

    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored[:max_suggestions]


# ---------------------------------------------------------------------------
# MCP wiring
# ---------------------------------------------------------------------------

@server.list_tools()
async def list_tools():
    return [
        Tool(
            name="list_skills",
            description=(
                "List all available skills with their descriptions and trigger keywords. "
                "Optionally filter by universe ('legacy' or 'new'). "
                "Returns [{name, description, triggers, version, auto_load}]."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "universe": {
                        "type": "string",
                        "description": (
                            "Optional universe filter. "
                            "Skills without a universe field are always included."
                        ),
                    }
                },
            },
        ),
        Tool(
            name="load_skill",
            description=(
                "Load the full markdown content of a skill by name, "
                "with frontmatter stripped. "
                "Returns {name, content_markdown}."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "description": "Skill name as returned by list_skills.",
                    }
                },
                "required": ["name"],
            },
        ),
        Tool(
            name="suggest_skills",
            description=(
                "Given a text description (e.g. an incident description), "
                "suggest relevant skills using keyword matching against trigger fields. "
                "Returns [{name, score, reason}] sorted by relevance."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "text": {
                        "type": "string",
                        "description": "Text to match against skill triggers.",
                    },
                    "max_suggestions": {
                        "type": "integer",
                        "default": 3,
                        "description": "Maximum number of suggestions to return.",
                    },
                },
                "required": ["text"],
            },
        ),
    ]


@server.call_tool()
async def call_tool(name: str, arguments: dict):
    if name == "list_skills":
        result = _handle_list_skills(arguments.get("universe"))
    elif name == "load_skill":
        result = _handle_load_skill(arguments["name"])
    elif name == "suggest_skills":
        result = _handle_suggest_skills(
            arguments["text"],
            arguments.get("max_suggestions", 3),
        )
    else:
        raise ValueError(f"Unknown tool: {name}")

    return [TextContent(type="text", text=json.dumps(result, default=str))]


if __name__ == "__main__":
    import asyncio

    from mcp.server.stdio import stdio_server

    async def run():
        async with stdio_server() as (read, write):
            await server.run(read, write, server.create_initialization_options())

    asyncio.run(run())
