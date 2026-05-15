"""Local code search using Python regex (cross-platform, no grep dependency).

Methods:
    grep_repos(pattern, repos_root, file_extensions=None)
        -> list of {repo, file_path, line_number, match_line}
    read_file(repos_root, repo, path)
        -> str (file content)
"""

import re
from pathlib import Path

_BINARY_EXTENSIONS = frozenset({
    ".pyc", ".pyo", ".so", ".dll", ".exe", ".bin", ".o", ".a",
    ".jar", ".class", ".zip", ".gz", ".tar", ".bz2", ".xz",
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".svg",
    ".woff", ".woff2", ".ttf", ".eot", ".pdf",
})

_MAX_FILE_SIZE = 2 * 1024 * 1024  # 2 MB — skip files larger than this


def grep_repos(
    pattern: str,
    repos_root: str,
    file_extensions: list[str] | None = None,
) -> list[dict]:
    """Search for *pattern* across all repos under *repos_root*.

    Args:
        pattern:         Regex pattern (Python re syntax).
        repos_root:      Directory that contains individual repo subdirs.
        file_extensions: Optional list like ["sh", "py", "xml"].
                         When omitted, all text files are searched.

    Returns:
        List of dicts with keys: repo, file_path, line_number, match_line.
    """
    root = Path(repos_root)
    if not root.is_dir():
        return []

    try:
        compiled = re.compile(pattern)
    except re.error as exc:
        return [{"error": f"Invalid regex pattern: {exc}"}]

    normalized_exts: set[str] | None = None
    if file_extensions:
        normalized_exts = set()
        for ext in file_extensions:
            ext = ext.lstrip(".")
            normalized_exts.add(f".{ext}")

    results: list[dict] = []
    max_results = 500

    for filepath in root.rglob("*"):
        if not filepath.is_file():
            continue
        if filepath.suffix.lower() in _BINARY_EXTENSIONS:
            continue
        if normalized_exts and filepath.suffix.lower() not in normalized_exts:
            continue
        try:
            if filepath.stat().st_size > _MAX_FILE_SIZE:
                continue
        except OSError:
            continue

        try:
            text = filepath.read_text(encoding="utf-8", errors="replace")
        except (OSError, PermissionError):
            continue

        for line_number, line in enumerate(text.splitlines(), start=1):
            if compiled.search(line):
                try:
                    rel = filepath.relative_to(root)
                except ValueError:
                    rel = filepath

                parts_rel = rel.parts
                repo = parts_rel[0] if parts_rel else ""
                file_path = str(Path(*parts_rel[1:])) if len(parts_rel) > 1 else str(rel)

                results.append({
                    "repo": repo,
                    "file_path": file_path,
                    "line_number": line_number,
                    "match_line": line,
                })

                if len(results) >= max_results:
                    return results

    return results


def read_file(repos_root: str, repo: str, path: str) -> str:
    """Read a file from *repos_root*/*repo*/*path*.

    Returns the file content as a string, or an error message prefixed with
    "ERROR:" if the file cannot be read.
    """
    root = Path(repos_root).resolve()
    full = (root / repo / path).resolve()
    # Prevent path traversal — resolved path must stay under repos_root
    if not str(full).startswith(str(root)):
        return "ERROR: path traversal blocked — path escapes repository root"
    if not full.exists():
        return f"ERROR: file not found: {full}"
    try:
        return full.read_text(encoding="utf-8", errors="replace")
    except Exception as exc:
        return f"ERROR: {exc}"
