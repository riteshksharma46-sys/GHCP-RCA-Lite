"""MCP server: Confluence — stdio transport, JSON-RPC 2.0.

Tools: health_check, search, get_page.
"""

import json
import os

from mcp.server import Server
from mcp.types import TextContent, Tool

from mcp_servers._clients.confluence_client import ConfluenceClient

server = Server("confluence")

_client: ConfluenceClient | None = None


BASE_URL = os.environ.get("CONFLUENCE_BASE_URL")
if not BASE_URL:
    raise RuntimeError("CONFLUENCE_BASE_URL env var is required")


def _get_client() -> ConfluenceClient:
    global _client
    if _client is None:
        _client = ConfluenceClient(
            base_url=BASE_URL,
            pat=os.environ.get("CONFLUENCE_PAT", ""),
        )
    return _client


@server.list_tools()
async def list_tools():
    return [
        Tool(
            name="health_check",
            description="Verify Confluence is reachable and the PAT is valid. Returns {ok, detail, ms}.",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="search",
            description=(
                "Search Confluence pages by text. Returns matching pages with "
                "id, title, space, and excerpt. Use to find runbooks, postmortems, "
                "or technical documentation relevant to an incident."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "text": {
                        "type": "string",
                        "description": "Text to search for in Confluence pages.",
                    },
                    "space": {
                        "type": "string",
                        "description": "Optional Confluence space key to restrict the search (e.g. 'RTCE').",
                        "default": "",
                    },
                    "limit": {
                        "type": "integer",
                        "default": 10,
                        "description": "Maximum number of results to return.",
                    },
                },
                "required": ["text"],
            },
        ),
        Tool(
            name="get_page",
            description=(
                "Fetch the full content of a Confluence page by its ID. "
                "Returns the page body, title, space, and version information."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "page_id": {
                        "type": "string",
                        "description": "Confluence page ID (numeric string, e.g. '12345678').",
                    }
                },
                "required": ["page_id"],
            },
        ),
    ]


@server.call_tool()
async def call_tool(name: str, arguments: dict):
    client = _get_client()

    if name == "health_check":
        result = client.health_check()
    elif name == "search":
        result = client.search(
            arguments["text"],
            arguments.get("space", ""),
            arguments.get("limit", 10),
        )
    elif name == "get_page":
        result = client.get_page(arguments["page_id"])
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
