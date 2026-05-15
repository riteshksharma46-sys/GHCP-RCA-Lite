"""MCP server: ServiceNow — stdio transport, JSON-RPC 2.0.

Tools: health_check, get_incident, search_kb, search_problems,
       search_past_incidents, get_problem.
"""

import json
import os

from mcp.server import Server
from mcp.types import TextContent, Tool

from mcp_servers._clients.snow_client import SnowClient

server = Server("snow")

_client: SnowClient | None = None


BASE_URL = os.environ.get("SERVICENOW_BASE_URL")
if not BASE_URL:
    raise RuntimeError("SERVICENOW_BASE_URL env var is required")


def _get_client() -> SnowClient:
    global _client
    if _client is None:
        _client = SnowClient(
            base_url=BASE_URL,
            cookies_path=os.environ.get("SERVICENOW_COOKIES_PATH", "./data/cookies/servicenow.json"),
        )
    return _client


@server.list_tools()
async def list_tools():
    return [
        Tool(
            name="health_check",
            description="Verify SNOW is reachable and authenticated. Returns {ok, detail, ms}.",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="get_incident",
            description=(
                "Fetch a ServiceNow incident by number. This should be the FIRST tool "
                "called when investigating any incident. Returns: short_description, "
                "description, work_notes, priority, assignment_group, opened_at, "
                "resolved_at, related_problem_id, configuration_item. "
                "Do not guess incident details; always fetch first."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "incident_id": {
                        "type": "string",
                        "description": "Incident number like INC0012345",
                    }
                },
                "required": ["incident_id"],
            },
        ),
        Tool(
            name="search_kb",
            description=(
                "Search ServiceNow knowledge base for articles matching text. "
                "Use after identifying the failure pattern to find documented resolutions."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "Search text"},
                    "limit": {"type": "integer", "default": 10},
                },
                "required": ["text"],
            },
        ),
        Tool(
            name="search_problems",
            description="Search PRB tickets matching text. Use to find open problem records.",
            inputSchema={
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "limit": {"type": "integer", "default": 10},
                },
                "required": ["text"],
            },
        ),
        Tool(
            name="search_past_incidents",
            description=(
                "Search resolved incidents matching text within last N days. "
                "Use to check if this failure has occurred before and how it was resolved."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "since_days": {"type": "integer", "default": 90},
                    "limit": {"type": "integer", "default": 10},
                },
                "required": ["text"],
            },
        ),
        Tool(
            name="search_changes",
            description=(
                "Search recent change records (CHG tickets) in ServiceNow. "
                "Use this to find deployments, config changes, or infrastructure "
                "modifications that may have caused or contributed to an incident. "
                "~60-70%% of incidents are caused by recent changes — always check."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Search text — service name, app name, or description keywords",
                    },
                    "window_days": {
                        "type": "integer",
                        "default": 7,
                        "description": "How many days back to search (default 7)",
                    },
                    "limit": {"type": "integer", "default": 10},
                },
                "required": ["query"],
            },
        ),
        Tool(
            name="get_problem",
            description="Fetch a specific PRB by number.",
            inputSchema={
                "type": "object",
                "properties": {
                    "prb_id": {"type": "string", "description": "Problem number like PRB0104152"},
                },
                "required": ["prb_id"],
            },
        ),
    ]


@server.call_tool()
async def call_tool(name: str, arguments: dict):
    client = _get_client()

    if name == "health_check":
        result = client.health_check()
    elif name == "get_incident":
        result = client.get_incident(arguments["incident_id"])
    elif name == "search_kb":
        result = client.search_kb(arguments["text"], arguments.get("limit", 10))
    elif name == "search_problems":
        result = client.search_problems(arguments["text"], arguments.get("limit", 10))
    elif name == "search_past_incidents":
        result = client.search_past_incidents(
            arguments["text"],
            arguments.get("since_days", 90),
            arguments.get("limit", 10),
        )
    elif name == "search_changes":
        result = client.search_changes(
            arguments["query"],
            arguments.get("window_days", 7),
            arguments.get("limit", 10),
        )
    elif name == "get_problem":
        result = client.get_problem(arguments["prb_id"])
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
