"""MCP server: Splunk — stdio transport, JSON-RPC 2.0.

Tools: health_check, search, search_job_logs, search_failed_jobs, get_metrics.
"""

import json
import os

from mcp.server import Server
from mcp.types import TextContent, Tool

from mcp_servers._clients.splunk_client import SplunkClient

server = Server("splunk")

_client: SplunkClient | None = None


SPLUNK_HOST = os.environ.get("SPLUNK_HOST")
if not SPLUNK_HOST:
    raise RuntimeError("SPLUNK_HOST env var is required")

SPLUNK_TOKEN = os.environ.get("SPLUNK_TOKEN")
if not SPLUNK_TOKEN:
    raise RuntimeError("SPLUNK_TOKEN env var is required")


def _get_client() -> SplunkClient:
    global _client
    if _client is None:
        _client = SplunkClient(
            host=SPLUNK_HOST,
            token=SPLUNK_TOKEN,
        )
    return _client


@server.list_tools()
async def list_tools():
    return [
        Tool(
            name="health_check",
            description="Verify Splunk is reachable and the token is valid. Returns {ok, detail, ms}.",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="search",
            description=(
                "Run a Splunk search (SPL). "
                "Reference skills/splunk_indexes.md for index choice. "
                "earliest and latest must be ISO 8601 (2026-05-05T05:00:00) "
                "or a Splunk relative token (-1h, -30m, -7d, now)."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "spl": {
                        "type": "string",
                        "description": "SPL query string (without leading 'search' keyword).",
                    },
                    "earliest": {
                        "type": "string",
                        "description": "Start of time range. ISO 8601 or Splunk relative (-1h, -7d).",
                    },
                    "latest": {
                        "type": "string",
                        "description": "End of time range. ISO 8601 or Splunk relative (now).",
                    },
                    "index": {
                        "type": "string",
                        "description": "Optional Splunk index name. See splunk_indexes.md.",
                        "default": "",
                    },
                    "max_results": {
                        "type": "integer",
                        "description": "Maximum rows to return.",
                        "default": 100,
                    },
                },
                "required": ["spl", "earliest", "latest"],
            },
        ),
        Tool(
            name="search_job_logs",
            description=(
                "Convenience search for Control-M job log lines. "
                "Searches for log entries associated with *job_name* in the batch log indexes."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "job_name": {
                        "type": "string",
                        "description": "Control-M job name, e.g. S1PN_RTCE_MERGE_MAG_CATALOGUE.",
                    },
                    "earliest": {
                        "type": "string",
                        "description": "Start of time range. ISO 8601 or Splunk relative.",
                    },
                    "latest": {
                        "type": "string",
                        "description": "End of time range. ISO 8601 or Splunk relative.",
                    },
                },
                "required": ["job_name", "earliest", "latest"],
            },
        ),
        Tool(
            name="search_failed_jobs",
            description=(
                "List Control-M jobs that ended with a non-zero exit code "
                "within the given time window. Useful for identifying cascading failures."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "earliest": {
                        "type": "string",
                        "description": "Start of time range. ISO 8601 or Splunk relative.",
                    },
                    "latest": {
                        "type": "string",
                        "description": "End of time range. ISO 8601 or Splunk relative.",
                    },
                    "indexes": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional list of Splunk indexes to search.",
                        "default": [],
                    },
                },
                "required": ["earliest", "latest"],
            },
        ),
        Tool(
            name="get_metrics",
            description="Fetch a host metric from the Splunk metrics index (mstats).",
            inputSchema={
                "type": "object",
                "properties": {
                    "host": {
                        "type": "string",
                        "description": "Hostname, e.g. batch-prod-01.",
                    },
                    "earliest": {
                        "type": "string",
                        "description": "Start of time range. ISO 8601 or Splunk relative.",
                    },
                    "latest": {
                        "type": "string",
                        "description": "End of time range. ISO 8601 or Splunk relative.",
                    },
                    "metric": {
                        "type": "string",
                        "description": "Metric name, e.g. cpu.pct_user or disk.pct_used.",
                    },
                },
                "required": ["host", "earliest", "latest", "metric"],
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
            spl=arguments["spl"],
            earliest=arguments["earliest"],
            latest=arguments["latest"],
            index=arguments.get("index", ""),
            max_results=arguments.get("max_results", 100),
        )

    elif name == "search_job_logs":
        result = client.search_job_logs(
            job_name=arguments["job_name"],
            earliest=arguments["earliest"],
            latest=arguments["latest"],
        )

    elif name == "search_failed_jobs":
        result = client.search_failed_jobs(
            earliest=arguments["earliest"],
            latest=arguments["latest"],
            indexes=arguments.get("indexes", []),
        )

    elif name == "get_metrics":
        result = client.get_metrics(
            host=arguments["host"],
            earliest=arguments["earliest"],
            latest=arguments["latest"],
            metric=arguments["metric"],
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
