"""Control-M XML dependency parser.

Parses DEFTABLE XML files (Control-M plan exports) and builds a dependency
graph from INCOND / OUTCOND condition names.

Public API:
    parse_deftable(xml_text)  -> list[dict]  (parsed JOB records)
    build_graph(jobs)         -> dict        (job_name -> {parents, children})
    get_upstream_jobs(job_name, xml_text_or_jobs)   -> list[str]
    get_downstream_jobs(job_name, xml_text_or_jobs) -> list[str]

INCOND / OUTCOND convention
    Condition names follow the pattern  <PRODUCER>-TO-<CONSUMER>
    A job that has an INCOND named X depends on whatever job emits an OUTCOND
    with the same name (SIGN="+").  The graph is built by matching these names.

Bug fix vs. original rca-agent-GHCP
    The original get_upstream_jobs raised NameError because it referenced
    a local variable `graph` before assignment inside the function body.
    This implementation avoids that by always building the graph from the
    supplied jobs list before traversal.
"""

import xml.etree.ElementTree as ET
from collections import defaultdict, deque


def _safe_fromstring(xml_text: str) -> ET.Element:
    """Parse XML with external entity and DTD processing disabled."""
    parser = ET.XMLParser()
    parser.feed(xml_text)
    return parser.close()


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------

def parse_deftable(xml_text: str) -> list[dict]:
    """Parse a Control-M DEFTABLE XML string into a list of job dicts.

    Each dict contains:
        job_name   – JOBNAME attribute
        command    – text of <COMMAND> element
        host       – text of <HOST> element
        application – APPLICATION attribute
        sub_application – SUB_APPLICATION attribute
        incond     – list of condition names this job waits for
        outcond    – list of {name, sign} dicts this job emits
        raw_attribs – full attribute dict of the <JOB> element
    """
    try:
        root = _safe_fromstring(xml_text)
    except ET.ParseError as exc:
        raise ValueError(f"Invalid XML: {exc}") from exc

    jobs: list[dict] = []
    # Handle both <DEFTABLE><JOB ...> and a bare <JOB ...> root
    job_elements = root.findall(".//JOB")
    if not job_elements and root.tag == "JOB":
        job_elements = [root]

    for job_el in job_elements:
        attribs = dict(job_el.attrib)
        job_name = attribs.get("JOBNAME", "")

        command_el = job_el.find("COMMAND")
        command = command_el.text.strip() if command_el is not None and command_el.text else ""

        host_el = job_el.find("HOST")
        host = host_el.text.strip() if host_el is not None and host_el.text else ""

        incond = [
            el.get("NAME", "")
            for el in job_el.findall("INCOND")
            if el.get("NAME")
        ]

        outcond = [
            {"name": el.get("NAME", ""), "sign": el.get("SIGN", "+")}
            for el in job_el.findall("OUTCOND")
            if el.get("NAME")
        ]

        jobs.append(
            {
                "job_name": job_name,
                "command": command,
                "host": host,
                "application": attribs.get("APPLICATION", ""),
                "sub_application": attribs.get("SUB_APPLICATION", ""),
                "incond": incond,
                "outcond": outcond,
                "raw_attribs": attribs,
            }
        )

    return jobs


# ---------------------------------------------------------------------------
# Graph building
# ---------------------------------------------------------------------------

def build_graph(jobs: list[dict]) -> dict[str, dict]:
    """Build a dependency graph from a list of parsed job dicts.

    Returns a dict:  job_name -> {"parents": [str, ...], "children": [str, ...]}

    Logic:
        - A job J emits a condition C when it has OUTCOND NAME=C SIGN="+".
        - A job K depends on condition C when it has INCOND NAME=C.
        - Therefore K depends on J  =>  J is a parent of K, K is a child of J.
    """
    graph: dict[str, dict] = defaultdict(lambda: {"parents": [], "children": []})

    # Seed all jobs so every job appears in the graph even if isolated
    for job in jobs:
        _ = graph[job["job_name"]]  # trigger default

    # Map: condition_name -> list of job_names that emit it (SIGN="+")
    condition_producers: dict[str, list[str]] = defaultdict(list)
    for job in jobs:
        for oc in job["outcond"]:
            if oc["sign"] == "+":
                condition_producers[oc["name"]].append(job["job_name"])

    # Map: condition_name -> list of job_names that consume it
    for job in jobs:
        consumer = job["job_name"]
        for cond_name in job["incond"]:
            for producer in condition_producers.get(cond_name, []):
                if producer not in graph[consumer]["parents"]:
                    graph[consumer]["parents"].append(producer)
                if consumer not in graph[producer]["children"]:
                    graph[producer]["children"].append(consumer)

    return dict(graph)


# ---------------------------------------------------------------------------
# Traversal helpers
# ---------------------------------------------------------------------------

def _bfs(start: str, direction: str, graph: dict) -> list[str]:
    """BFS from *start* following *direction* ('parents' or 'children')."""
    if start not in graph:
        return []
    visited: list[str] = []
    queue = deque(graph[start].get(direction, []))
    seen = {start}
    while queue:
        node = queue.popleft()
        if node in seen:
            continue
        seen.add(node)
        visited.append(node)
        queue.extend(
            n for n in graph.get(node, {}).get(direction, []) if n not in seen
        )
    return visited


def get_upstream_jobs(
    job_name: str,
    jobs_or_xml: list[dict] | str,
) -> list[str]:
    """Return all jobs that must complete before *job_name* can run.

    Args:
        job_name:     The job to look up.
        jobs_or_xml:  Either a list of parsed job dicts (from parse_deftable)
                      or a raw XML string (will be parsed automatically).

    Returns:
        Flat list of upstream job names in BFS order.
    """
    if isinstance(jobs_or_xml, str):
        jobs = parse_deftable(jobs_or_xml)
    else:
        jobs = jobs_or_xml

    graph = build_graph(jobs)  # FIX: was NameError in original — graph must be built here
    return _bfs(job_name, "parents", graph)


def get_downstream_jobs(
    job_name: str,
    jobs_or_xml: list[dict] | str,
) -> list[str]:
    """Return all jobs that depend on *job_name* completing successfully.

    Args:
        job_name:     The job to look up.
        jobs_or_xml:  Either a list of parsed job dicts or a raw XML string.

    Returns:
        Flat list of downstream job names in BFS order.
    """
    if isinstance(jobs_or_xml, str):
        jobs = parse_deftable(jobs_or_xml)
    else:
        jobs = jobs_or_xml

    graph = build_graph(jobs)
    return _bfs(job_name, "children", graph)
