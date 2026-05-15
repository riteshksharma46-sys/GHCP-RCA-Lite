"""Recursive shell-script call tracer.

Detects: source / . (dot), exec, direct script invocations, and function calls.

Public API:
    trace_calls(script_content, script_path, max_depth=3)
        -> {"root": script_path, "edges": [{from, to, line, type}], "cycles": []}
"""

import re
from pathlib import Path

# Patterns that indicate one script references another
_CALL_PATTERNS = [
    # source /path/to/script.sh  or  . /path/to/script.sh
    (re.compile(r"^\s*(?:source|\.)\s+([\w/.${}\"'-]+\.sh\b)"), "source"),
    # exec /path/to/script.sh
    (re.compile(r"^\s*exec\s+([\w/.${}\"'-]+\.sh\b)"), "exec"),
    # Direct script call: /opt/rtce/scripts/foo.sh or ./foo.sh
    (re.compile(r"^\s*((?:\./|/[\w/.-]+/)[\w.-]+\.sh)\b"), "script_call"),
    # Variable-based call: $SCRIPT_DIR/foo.sh or ${SCRIPTS}/bar.sh
    (re.compile(r"^\s*(\$\{?[\w]+\}?/[\w/.-]+\.sh)\b"), "script_call"),
]

# Detect function definitions so we don't mistake them for external calls
_FUNC_DEF_RE = re.compile(r"^\s*(?:function\s+)?([\w]+)\s*\(\s*\)")

# Detect function calls (bare word that matches a known function name)
_FUNC_CALL_RE = re.compile(r"^\s*([\w]+)\s*(?:\s|$)")


def _extract_edges(
    script_content: str,
    script_path: str,
) -> list[dict]:
    """Return raw edges from *script_content*; does not recurse."""
    edges: list[dict] = []
    defined_funcs: set[str] = set()

    lines = script_content.splitlines()

    # First pass: collect defined function names
    for line in lines:
        m = _FUNC_DEF_RE.match(line)
        if m:
            defined_funcs.add(m.group(1))

    # Second pass: emit edges
    for lineno, line in enumerate(lines, start=1):
        stripped = line.strip()
        if stripped.startswith("#") or not stripped:
            continue

        matched = False
        for pattern, edge_type in _CALL_PATTERNS:
            m = pattern.match(line)
            if m:
                target = m.group(1).strip("\"'")
                edges.append(
                    {
                        "from": script_path,
                        "to": target,
                        "line": lineno,
                        "type": edge_type,
                    }
                )
                matched = True
                break

        if not matched:
            # Check for a local function call
            m = _FUNC_CALL_RE.match(line)
            if m:
                fname = m.group(1)
                if fname in defined_funcs:
                    edges.append(
                        {
                            "from": script_path,
                            "to": fname,
                            "line": lineno,
                            "type": "function_call",
                        }
                    )

    return edges


def trace_calls(
    script_content: str,
    script_path: str,
    max_depth: int = 3,
    _visited: frozenset[str] | None = None,
    _repos_root: str | None = None,
) -> dict:
    """Recursively trace script calls starting from *script_path*.

    Args:
        script_content: Text of the root script.
        script_path:    Logical path used as the graph root label.
        max_depth:      How many levels deep to follow file references.
        _visited:       Internal — set of already-visited paths (cycle guard).
        _repos_root:    When provided, attempt to resolve relative paths for
                        deeper recursion.

    Returns:
        {"root": script_path, "edges": [...], "cycles": [...]}
    """
    if _visited is None:
        _visited = frozenset()

    _visited = _visited | {script_path}

    all_edges: list[dict] = []
    cycles: list[str] = []

    direct_edges = _extract_edges(script_content, script_path)
    all_edges.extend(direct_edges)

    if max_depth > 0 and _repos_root:
        for edge in direct_edges:
            target = edge["to"]
            if edge["type"] not in ("source", "exec", "script_call"):
                continue
            if target in _visited:
                cycles.append(target)
                continue

            # Try to load the target file
            target_path = Path(target)
            if not target_path.is_absolute():
                # Resolve relative to the same directory as the current script
                parent = Path(script_path).parent
                target_path = Path(_repos_root) / parent / target

            if target_path.exists():
                try:
                    child_content = target_path.read_text(encoding="utf-8", errors="replace")
                    child_result = trace_calls(
                        child_content,
                        str(target),
                        max_depth=max_depth - 1,
                        _visited=_visited,
                        _repos_root=_repos_root,
                    )
                    all_edges.extend(child_result["edges"])
                    cycles.extend(child_result["cycles"])
                    _visited = _visited | {target}
                except Exception:
                    pass  # Non-readable file — skip silently

    return {
        "root": script_path,
        "edges": all_edges,
        "cycles": cycles,
    }
