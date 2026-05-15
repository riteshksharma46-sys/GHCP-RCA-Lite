"""MCP server: Knowledge Base — stdio transport, JSON-RPC 2.0.

Provides unified access to the ChromaDB vector store and embedder service.

Tools: health_check, knowledge_search, knowledge_ask, list_sources.

Environment variables:
  VECTOR_STORE_ENDPOINT  — ChromaDB HTTP endpoint (e.g. http://localhost:8000)
  EMBEDDER_ENDPOINT      — Embedder service endpoint (e.g. http://localhost:8001)
  UNIVERSE               — Collection namespace: "legacy" uses *_legacy collections,
                           anything else uses the default collection names.
  MOCK_MODE              — Set to "true" to read from tests/fixtures/knowledge_chunks.json
"""

import json
import os
from pathlib import Path

from mcp.server import Server
from mcp.types import TextContent, Tool

from agent.config import load_config, get_default_universe

MOCK_MODE = os.environ.get("MOCK_MODE", "false").lower() == "true"
FIXTURES_DIR = Path(__file__).parents[1] / "tests" / "fixtures"

VECTOR_STORE_ENDPOINT = os.environ.get("VECTOR_STORE_ENDPOINT", "http://127.0.0.1:8000")
EMBEDDER_ENDPOINT = os.environ.get("EMBEDDER_ENDPOINT", "http://127.0.0.1:8081")
UNIVERSE = os.environ.get("UNIVERSE", "")


def _build_collection_map() -> dict[str, str]:
    """Build collection name mapping from config.yaml, falling back to convention."""
    universe = UNIVERSE or get_default_universe()

    # Try to read config.yaml for the active universe's collection names
    config_path = Path(__file__).parents[1] / "config.yaml"
    try:
        import yaml

        with open(config_path, encoding="utf-8") as f:
            cfg = yaml.safe_load(f)
        univ_cfg = (cfg.get("universes") or {}).get(universe, {})
        vendor_col = (univ_cfg.get("vendor_docs") or {}).get("collection")
        feedback_col = (univ_cfg.get("feedback_runbook") or {}).get("collection")
        if vendor_col and feedback_col:
            return {
                "vendor_docs": vendor_col,
                "feedback_runbook": feedback_col,
            }
    except Exception:
        pass

    # Fallback: convention-based names
    return {
        "vendor_docs": f"vendor_docs_{universe}",
        "feedback_runbook": f"feedback_runbook_{universe}",
    }


# Collection name mapping per universe
_COLLECTION_MAP = _build_collection_map()

server = Server("knowledge")


def _get_embedding(text: str) -> list[float]:
    """Call the embedder service to get a vector for the given text."""
    import requests

    r = requests.post(
        f"{EMBEDDER_ENDPOINT}/embed",
        json={"text": text},
        timeout=30,
    )
    r.raise_for_status()
    return r.json()["embedding"]


def _chroma_query(
    collection_name: str,
    query_embedding: list[float],
    limit: int,
) -> list[dict]:
    """Query a ChromaDB collection and return structured results."""
    import requests

    r = requests.post(
        f"{VECTOR_STORE_ENDPOINT}/api/v1/collections/{collection_name}/query",
        json={
            "query_embeddings": [query_embedding],
            "n_results": limit,
            "include": ["documents", "metadatas", "distances"],
        },
        timeout=30,
    )
    r.raise_for_status()
    data = r.json()

    ids = (data.get("ids") or [[]])[0]
    documents = (data.get("documents") or [[]])[0]
    metadatas = (data.get("metadatas") or [[]])[0]
    distances = (data.get("distances") or [[]])[0]

    results = []
    for evidence_id, doc, meta, dist in zip(ids, documents, metadatas, distances):
        results.append(
            {
                "evidence_id": evidence_id,
                "source": meta.get("source", collection_name),
                "score": round(1.0 - float(dist), 4),
                "chunk_text": doc,
                "metadata": meta,
            }
        )
    return results


def _mock_search(sources: list[str], limit: int) -> list[dict]:
    """Return results from the fixture file, filtered to requested sources."""
    fp = FIXTURES_DIR / "knowledge_chunks.json"
    if not fp.exists():
        return []

    raw = json.loads(fp.read_text(encoding="utf-8"))
    ids = (raw.get("ids") or [[]])[0]
    documents = (raw.get("documents") or [[]])[0]
    metadatas = (raw.get("metadatas") or [[]])[0]
    distances = (raw.get("distances") or [[]])[0]

    # Normalise source names: strip _legacy suffix for matching
    def _strip_legacy(s: str) -> str:
        return s.replace("_legacy", "")

    normalised_sources = {_strip_legacy(s) for s in sources}

    results = []
    for evidence_id, doc, meta, dist in zip(ids, documents, metadatas, distances):
        meta_source = meta.get("source", "")
        if _strip_legacy(meta_source) in normalised_sources or not normalised_sources:
            results.append(
                {
                    "evidence_id": evidence_id,
                    "source": meta_source,
                    "score": round(1.0 - float(dist), 4),
                    "chunk_text": doc,
                    "metadata": meta,
                }
            )

    return results[:limit]


@server.list_tools()
async def list_tools():
    return [
        Tool(
            name="health_check",
            description=(
                "Verify that the vector store and embedder are reachable. "
                "Returns {ok, detail, ms}."
            ),
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="knowledge_search",
            description=(
                "Search vendor documentation and verified RCAs in the knowledge base. "
                "Returns ranked evidence chunks with source, score, and text. "
                "Use this in Phase 6 of investigation to find prior resolutions "
                "and authoritative documentation."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Natural language search query.",
                    },
                    "sources": {
                        "type": "array",
                        "items": {"type": "string"},
                        "default": ["vendor_docs", "feedback_runbook"],
                        "description": (
                            "Collections to search. Valid values: "
                            "'vendor_docs', 'feedback_runbook'."
                        ),
                    },
                    "limit": {
                        "type": "integer",
                        "default": 10,
                        "description": "Maximum number of chunks to return.",
                    },
                },
                "required": ["query"],
            },
        ),
        Tool(
            name="knowledge_ask",
            description=(
                "Ask a question and receive a synthesised answer grounded in "
                "the knowledge base. Unlike knowledge_search which returns raw "
                "chunks, this returns a single answer string."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "question": {
                        "type": "string",
                        "description": "The question to answer.",
                    },
                    "sources": {
                        "type": "array",
                        "items": {"type": "string"},
                        "default": ["vendor_docs", "feedback_runbook"],
                        "description": "Collections to search when building the answer.",
                    },
                },
                "required": ["question"],
            },
        ),
        Tool(
            name="list_sources",
            description=(
                "List the available knowledge base collections and their chunk counts. "
                "Returns [{collection, chunk_count}]."
            ),
            inputSchema={"type": "object", "properties": {}},
        ),
    ]


@server.call_tool()
async def call_tool(name: str, arguments: dict):
    if name == "health_check":
        result = _health_check()

    elif name == "knowledge_search":
        query = arguments["query"]
        sources = arguments.get("sources", ["vendor_docs", "feedback_runbook"])
        limit = arguments.get("limit", 10)
        result = _knowledge_search(query, sources, limit)

    elif name == "knowledge_ask":
        question = arguments["question"]
        sources = arguments.get("sources", ["vendor_docs", "feedback_runbook"])
        result = _knowledge_ask(question, sources)

    elif name == "list_sources":
        result = _list_sources()

    else:
        raise ValueError(f"Unknown tool: {name}")

    return [TextContent(type="text", text=json.dumps(result, default=str))]


# ---------------------------------------------------------------------------
# Implementation helpers
# ---------------------------------------------------------------------------

def _health_check() -> dict:
    if MOCK_MODE:
        return {"ok": True, "detail": "mock mode", "ms": 0}

    import time
    import requests

    start = time.monotonic()
    errors = []

    try:
        requests.get(f"{VECTOR_STORE_ENDPOINT}/api/v1/heartbeat", timeout=10).raise_for_status()
    except Exception as e:
        errors.append(f"vector_store: {e}")

    try:
        requests.get(f"{EMBEDDER_ENDPOINT}/health", timeout=10).raise_for_status()
    except Exception as e:
        errors.append(f"embedder: {e}")

    ms = int((time.monotonic() - start) * 1000)
    if errors:
        return {"ok": False, "detail": "; ".join(errors), "ms": ms}
    return {"ok": True, "detail": "vector store and embedder reachable", "ms": ms}


def _knowledge_search(query: str, sources: list[str], limit: int) -> list[dict]:
    if MOCK_MODE:
        return _mock_search(sources, limit)

    query_embedding = _get_embedding(query)

    all_results: list[dict] = []
    per_source_limit = max(1, limit)

    for source in sources:
        collection_name = _COLLECTION_MAP.get(source, source)
        try:
            results = _chroma_query(collection_name, query_embedding, per_source_limit)
            all_results.extend(results)
        except Exception as e:
            # Surface the error as a result entry so the caller knows
            all_results.append(
                {
                    "evidence_id": None,
                    "source": source,
                    "score": 0.0,
                    "chunk_text": f"[ERROR querying {source}: {e}]",
                    "metadata": {},
                }
            )

        # Also search the negative-examples collection for feedback_runbook
        # so the LLM can see previously rejected RCAs and avoid repeating them.
        if source == "feedback_runbook":
            neg_collection = f"{collection_name}_negative"
            try:
                neg_results = _chroma_query(neg_collection, query_embedding, per_source_limit)
                all_results.extend(neg_results)
            except Exception:
                pass  # negative collection may not exist yet

    # Sort by score descending and truncate to limit
    all_results.sort(key=lambda x: x["score"], reverse=True)
    return all_results[:limit]


def _knowledge_ask(question: str, sources: list[str]) -> dict:
    chunks = _knowledge_search(question, sources, limit=5)

    if not chunks:
        return {
            "answer": "No relevant information found in the knowledge base.",
            "sources_used": [],
            "chunks": [],
        }

    sources_used = []
    for chunk in chunks:
        if chunk["source"] not in sources_used:
            sources_used.append(chunk["source"])

    return {
        "answer": "\n\n---\n\n".join(
            f"[{c['source']} | score={c['score']}]\n{c['chunk_text']}"
            for c in chunks
        ),
        "context_chunks": len(chunks),
        "sources_used": sources_used,
        "chunks": chunks,
    }


def _list_sources() -> list[dict]:
    if MOCK_MODE:
        return [
            {"collection": "vendor_docs", "chunk_count": 2},
            {"collection": "feedback_runbook", "chunk_count": 1},
        ]

    import requests

    try:
        r = requests.get(
            f"{VECTOR_STORE_ENDPOINT}/api/v1/collections",
            timeout=10,
        )
        r.raise_for_status()
        collections = r.json()
    except Exception as e:
        return [{"error": str(e)}]

    results = []
    for col in collections:
        col_name = col.get("name", "")
        try:
            count_r = requests.get(
                f"{VECTOR_STORE_ENDPOINT}/api/v1/collections/{col_name}/count",
                timeout=10,
            )
            count_r.raise_for_status()
            chunk_count = count_r.json()
        except Exception:
            chunk_count = -1
        results.append({"collection": col_name, "chunk_count": chunk_count})
    return results


if __name__ == "__main__":
    import asyncio

    from mcp.server.stdio import stdio_server

    async def run():
        async with stdio_server() as (read, write):
            await server.run(read, write, server.create_initialization_options())

    asyncio.run(run())
