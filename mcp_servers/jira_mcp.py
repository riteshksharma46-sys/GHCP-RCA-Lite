"""MCP server: Jira — stdio transport, JSON-RPC 2.0.

Tools: health_check, search_issues, get_issue.
"""

import json
import os

from mcp.server import Server
from mcp.types import TextContent, Tool

from mcp_servers._clients.jira_client import JiraClient

server = Server("jira")

_client: JiraClient | None = None


BASE_URL = os.environ.get("JIRA_BASE_URL")
if not BASE_URL:
    raise RuntimeError("JIRA_BASE_URL env var is required")


def _get_client() -> JiraClient:
    global _client
    if _client is None:
        _client = JiraClient(
            base_url=BASE_URL,
            pat=os.environ.get("JIRA_PAT", ""),
        )
    return _client


@server.list_tools()
async def list_tools():
    return [
        Tool(
            name="health_check",
            description="Verify Jira is reachable and the PAT is valid. Returns {ok, detail, ms}.",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="search_issues",
            description=(
                "Search Jira issues using JQL (Jira Query Language). "
                "Returns a list of matching issues with key, summary, status, "
                "assignee, priority, and description."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "jql": {
                        "type": "string",
                        "description": (
                            "JQL query string, e.g. "
                            "'project=PROJ AND status=\"In Progress\" ORDER BY updated DESC'"
                        ),
                    },
                    "limit": {
                        "type": "integer",
                        "default": 20,
                        "description": "Maximum number of results to return.",
                    },
                },
                "required": ["jql"],
            },
        ),
        Tool(
            name="get_issue",
            description=(
                "Fetch a single Jira issue by its key (e.g. PROJ-123). "
                "Returns full issue details including description, status, "
                "assignee, priority, and timestamps."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "key": {
                        "type": "string",
                        "description": "Issue key like PROJ-123",
                    }
                },
                "required": ["key"],
            },
        ),
    ]


@server.call_tool()
async def call_tool(name: str, arguments: dict):
    client = _get_client()

    if name == "health_check":
        result = client.health_check()
    elif name == "search_issues":
        result = client.search_issues(
            arguments["jql"],
            arguments.get("limit", 20),
        )
    elif name == "get_issue":
        result = client.get_issue(arguments["key"])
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
