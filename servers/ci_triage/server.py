"""ci_triage MCP server: the CI team's test results and console logs.

Thin MCP layer over results.py. Run:
    python -m servers.ci_triage.server                       # stdio (local clients, Inspector)
    MCP_TRANSPORT=streamable-http python -m servers.ci_triage.server   # HTTP on :8102
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from servers._mcp import call, serve
from servers.ci_triage import results

ROOT = Path(__file__).resolve().parents[2]
READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)


def _run(fn: Callable[..., Any], *args: Any) -> Any:
    return call(fn, results.CiError, *args)


def _runs_dir() -> Path:
    return Path(os.environ.get("CI_RUNS_DIR", ROOT / "data" / "ci_runs"))


mcp = MCPServer(
    name="ci-triage",
    title="CI test results",
    instructions=(
        "Nightly CI results for the netlab repo: JUnit test results, run metadata (commit, "
        "message) and console logs. Run IDs look like run_006. Start with list_runs or "
        "get_failed_tests; use get_test_history to tell a regression (with its suspect commit) "
        "from a flaky test; use get_run_log for the log around a failure. Code locations are "
        "paths in the netlab repo, ready for code search. Cite the 'source' fields."
    ),
)


@mcp.tool(annotations=READ_ONLY)
def list_runs() -> dict:
    """List CI runs, oldest first: run ID, start time, commit, commit message, passed count and
    the names of failed tests. Use this first to find the latest or a failing run.
    """
    return _run(results.list_runs, _runs_dir())


@mcp.tool(annotations=READ_ONLY)
def get_failed_tests(run_id: str) -> dict:
    """Return the failed tests of one CI run (e.g. run_006): test file:line, failure type and
    message, the traceback, and code_locations (file, line, function in the tested repo) to look
    up in code search.
    """
    return _run(results.get_failed_tests, _runs_dir(), run_id)


@mcp.tool(annotations=READ_ONLY)
def get_test_history(test_name: str) -> dict:
    """Return one test's pass/fail result in every CI run and classify it: stable, flaky
    (fails on and off), regression (fails in every run since a given run, with the suspect
    commit), new_failure (only the latest run failed) or always_failing.

    test_name: the test function name, e.g. test_link_stable (a pytest node ID also works).
    Call this before blaming a commit: a flaky failure is not caused by the latest change.
    """
    return _run(results.get_test_history, _runs_dir(), test_name)


@mcp.tool(annotations=READ_ONLY)
def get_run_log(
    run_id: str,
    test_name: str | None = None,
    level: str | None = None,
    context: int = 3,
    max_lines: int = 200,
) -> dict:
    """Return console log lines of one CI run, verbatim and numbered, with line ranges to cite.

    test_name: only that test's log entry and traceback. level: DEBUG, INFO, WARN or ERROR and
    above. context: lines before and after each match (0-20). max_lines: cap (1-500).
    With no filter, returns the whole log up to max_lines.
    """
    return _run(results.get_run_log, _runs_dir(), run_id, test_name, level, context, max_lines)


@mcp.prompt(title="Triage a CI run")
def triage(run_id: str) -> str:
    """Find the root cause of the failures in one CI run."""
    return (
        f"Triage CI run {run_id}.\n"
        f"1. Call get_failed_tests for {run_id}.\n"
        "2. For each failed test, call get_test_history: is it flaky, a regression or new?\n"
        "3. For a regression, note the suspect commit (first failing run) and its message.\n"
        "4. Call get_run_log with the test name to read the log around the failure.\n"
        "5. If a code search tool is available, look up the code_locations and the related docs "
        "to explain why the code fails.\n"
        "Report per failed test: classification, root cause (or 'flaky, not caused by this "
        "change'), evidence with sources (file:line, log line ranges, commit), and the next step. "
        "Never copy secrets from logs. Keep it under 250 words."
    )


def main() -> None:
    serve(mcp, default_port=8102)


if __name__ == "__main__":
    main()
