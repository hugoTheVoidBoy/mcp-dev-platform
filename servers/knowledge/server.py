"""knowledge MCP server: the platform team's search over code and docs (RAG retrieval).

Thin MCP layer over index.py. Run:
    python -m servers.knowledge.server                       # stdio (local clients, Inspector)
    MCP_TRANSPORT=streamable-http python -m servers.knowledge.server   # HTTP on :8101
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from servers._mcp import call, serve
from servers.knowledge import index
from servers.knowledge.embed import FastEmbedder

ROOT = Path(__file__).resolve().parents[2]
READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)
embedder = FastEmbedder()  # the model loads on first use


def _run(fn: Callable[..., Any], *args: Any) -> Any:
    return call(fn, index.KnowledgeError, *args)


def _repos() -> list[index.Repo]:
    default = f"netlab={ROOT / 'samples' / 'netlab'}"
    return _run(index.parse_repos, os.environ.get("KNOWLEDGE_REPOS", default))


def _db() -> Path:
    return Path(os.environ.get("KNOWLEDGE_DB", ROOT / "data" / "db" / "knowledge.db"))


def _ensure_index() -> None:
    """Build the index on first use, so a fresh deployment answers without a manual step."""
    if not _db().exists():
        _run(index.build_index, _db(), _repos(), embedder)


mcp = MCPServer(
    name="knowledge",
    title="Code and docs search",
    instructions=(
        "Search over the indexed source repos (code and docs), e.g. the netlab repo. Use search "
        "with a question or with names from a traceback (function, file, error), then read_file "
        "for the surrounding lines. Paths are relative to the repo root (netlab/power.py), the "
        "same form CI tracebacks use. Cite the 'source' field: repo:path:start-end."
    ),
)


@mcp.tool(annotations=READ_ONLY)
def search(query: str, repo: str | None = None, mode: str = "hybrid", k: int = 5) -> dict:
    """Search code and docs; returns the k best chunks (a function, class or doc section) with
    source (repo:path:start-end), title and text.

    query: a natural-language question or identifiers (check_output_power PowerBelowThreshold).
    repo: limit to one repo, e.g. netlab. mode: hybrid (default: keyword + semantic), keyword
    (exact names) or vector (meaning). k: 1-20.
    """
    _ensure_index()
    return _run(index.search, _db(), query, embedder, mode, k, repo)


@mcp.tool(annotations=READ_ONLY)
def read_file(
    path: str, repo: str = "netlab", start_line: int = 1, end_line: int | None = None
) -> dict:
    """Return numbered lines of an indexed file (at most 300 per call), e.g. to read around a
    search hit or a traceback line such as netlab/power.py:49. path is relative to the repo root.
    """
    _ensure_index()
    return _run(index.read_file, _db(), _repos(), repo, path, start_line, end_line)


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, idempotent_hint=True))
def reindex() -> dict:
    """Update the search index from the repos on disk (this WRITES the index). Only changed
    files are re-chunked and re-embedded. Returns files added, updated and removed.
    """
    return _run(index.build_index, _db(), _repos(), embedder)


@mcp.resource("knowledge://repos", title="Indexed repos", mime_type="application/json")
def repos() -> dict:
    """The repos this server indexes, with their file and chunk counts."""
    _ensure_index()
    return _run(index.repo_stats, _db())


def main() -> None:
    serve(mcp, default_port=8101)


if __name__ == "__main__":
    main()
