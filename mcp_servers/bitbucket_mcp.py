"""MCP server: Bitbucket — stdio transport, JSON-RPC 2.0.

Tools: health_check, list_jobs_in_app, get_xml_plan, search_xml_plans,
       get_file, search_callers, trace_script_calls, recent_commits.
"""

import json
import os

from mcp.server import Server
from mcp.types import TextContent, Tool

from agent.config import load_config, get_default_universe
from mcp_servers._clients.bitbucket_client import BitbucketClient

server = Server("bitbucket")

_client: BitbucketClient | None = None


BASE_URL = os.environ.get("BITBUCKET_BASE_URL")
if not BASE_URL:
    raise RuntimeError("BITBUCKET_BASE_URL env var is required")


def _get_client() -> BitbucketClient:
    global _client
    if _client is None:
        _client = BitbucketClient(
            base_url=BASE_URL,
            username=os.environ.get("BITBUCKET_USERNAME", ""),
            token=os.environ.get("BITBUCKET_TOKEN", ""),
            local_repos_root=os.environ.get("LOCAL_REPOS_ROOT", ""),
        )
    return _client


@server.list_tools()
async def list_tools():
    return [
        Tool(
            name="health_check",
            description="Verify Bitbucket is reachable and the token is valid. Returns {ok, detail, ms}.",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="list_jobs_in_app",
            description=(
                "List Control-M job names defined in a given application. "
                "Searches XML plan files in the repo clone root."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "app": {
                        "type": "string",
                        "description": "Control-M APPLICATION name, e.g. S1PN_RTCE_03_SIMULATION.",
                    },
                    "universe": {
                        "type": "string",
                        "description": "Universe / environment label.",
                    },
                },
                "required": ["app"],
            },
        ),
        Tool(
            name="get_xml_plan",
            description=(
                "Fetch and parse the Control-M XML plan for a job. "
                "Returns: job_name, command, host, incond, outcond, application, sub_application."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "job_name": {
                        "type": "string",
                        "description": "Control-M job name, e.g. S1PN_RTCE_MERGE_MAG_CATALOGUE.",
                    },
                },
                "required": ["job_name"],
            },
        ),
        Tool(
            name="search_xml_plans",
            description="Search across Control-M XML plan files by keyword or pattern.",
            inputSchema={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Keyword or regex pattern to search for in XML files.",
                    },
                    "universe": {
                        "type": "string",
                        "description": "Universe / environment label.",
                    },
                },
                "required": ["query"],
            },
        ),
        Tool(
            name="get_file",
            description="Fetch a file from a Bitbucket repo. Returns file content as a string.",
            inputSchema={
                "type": "object",
                "properties": {
                    "repo": {
                        "type": "string",
                        "description": "Repo slug or project/repo, e.g. rtce-batch or RTCE/rtce-batch.",
                    },
                    "path": {
                        "type": "string",
                        "description": "Path within the repo, e.g. scripts/merge_mag_catalogue.sh.",
                    },
                    "branch": {
                        "type": "string",
                        "description": "Branch name (default: master).",
                        "default": "master",
                    },
                },
                "required": ["repo", "path"],
            },
        ),
        Tool(
            name="search_callers",
            description=(
                "Find files that reference a symbol (function name, script name, variable). "
                "Searches .sh, .py, .xml, .ksh, .bash files in the local repo clones."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "symbol": {
                        "type": "string",
                        "description": "Symbol or pattern to search for.",
                    },
                    "repos": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional list of repo names to restrict the search.",
                        "default": [],
                    },
                    "universe": {
                        "type": "string",
                        "description": "Universe / environment label.",
                    },
                },
                "required": ["symbol"],
            },
        ),
        Tool(
            name="trace_script_calls",
            description=(
                "Recursively trace source/exec/script-call chains starting from a shell script. "
                "Returns a graph: {root, edges: [{from, to, line, type}], cycles: []}."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "script_path": {
                        "type": "string",
                        "description": (
                            "Path to the script relative to LOCAL_REPOS_ROOT, "
                            "e.g. rtce-batch/scripts/merge_mag_catalogue.sh."
                        ),
                    },
                    "max_depth": {
                        "type": "integer",
                        "description": "Maximum recursion depth (default: 3).",
                        "default": 3,
                    },
                },
                "required": ["script_path"],
            },
        ),
        Tool(
            name="recent_commits",
            description="List recent commits touching a file path in a repo.",
            inputSchema={
                "type": "object",
                "properties": {
                    "repo": {
                        "type": "string",
                        "description": "Repo slug or project/repo.",
                    },
                    "path": {
                        "type": "string",
                        "description": "File or directory path within the repo.",
                    },
                    "days": {
                        "type": "integer",
                        "description": "How many days of history to retrieve (default: 14).",
                        "default": 14,
                    },
                },
                "required": ["repo", "path"],
            },
        ),
    ]


@server.call_tool()
async def call_tool(name: str, arguments: dict):
    client = _get_client()

    if name == "health_check":
        result = client.health_check()

    elif name == "list_jobs_in_app":
        result = client.list_jobs_in_app(
            app=arguments["app"],
            universe=arguments.get("universe", get_default_universe()),
        )

    elif name == "get_xml_plan":
        result = client.get_xml_plan(job_name=arguments["job_name"])

    elif name == "search_xml_plans":
        result = client.search_xml_plans(
            query=arguments["query"],
            universe=arguments.get("universe", get_default_universe()),
        )

    elif name == "get_file":
        result = client.get_file(
            repo=arguments["repo"],
            path=arguments["path"],
            branch=arguments.get("branch", "master"),
        )

    elif name == "search_callers":
        result = client.search_callers(
            symbol=arguments["symbol"],
            repos=arguments.get("repos", []),
            universe=arguments.get("universe", get_default_universe()),
        )

    elif name == "trace_script_calls":
        result = client.trace_script_calls(
            script_path=arguments["script_path"],
            max_depth=arguments.get("max_depth", 3),
        )

    elif name == "recent_commits":
        result = client.recent_commits(
            repo=arguments["repo"],
            path=arguments["path"],
            days=arguments.get("days", 14),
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
