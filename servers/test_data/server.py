"""test_data MCP server: the lab team's bench measurements (output power, temperature).

Thin MCP layer over pipeline.py. Run:
    python -m servers.test_data.server                       # stdio (local clients, Inspector)
    MCP_TRANSPORT=streamable-http python -m servers.test_data.server   # HTTP on :8103
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations

from servers.test_data import pipeline

ROOT = Path(__file__).resolve().parents[2]
READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)


def _run(fn: Callable[..., Any], *args: Any) -> Any:
    """Call pipeline code; expected errors go back to the model with their message.

    Any other exception is a crash: the SDK logs it and shows the model only a generic error.
    """
    try:
        return fn(*args)
    except pipeline.PipelineError as e:
        raise ToolError(str(e)) from e


def _inbox() -> Path:
    return Path(os.environ.get("TEST_DATA_INBOX", ROOT / "data" / "lab_inbox"))


def _db() -> Path:
    return Path(os.environ.get("TEST_DATA_DB", ROOT / "data" / "db" / "testdata.db"))


def _header_map() -> pipeline.HeaderMap:
    default = Path(__file__).with_name("header_map.yaml")
    return pipeline.HeaderMap.load(Path(os.environ.get("TEST_DATA_HEADER_MAP", default)))


mcp = MCPServer(
    name="test-data",
    title="Lab test data",
    instructions=(
        "Bench measurements from the hardware validation lab: per-run optical input and output "
        "power (dBm) and chamber temperature (C), sampled once per second. Run IDs look like "
        "lab_007. Start with list_runs; use compare_runs to check a run against the baseline "
        "trend and query_metrics for the raw samples. Cite the 'source' field of results."
    ),
)


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, idempotent_hint=True))
def ingest_inbox() -> dict:
    """Load new lab runs from the inbox into the database (this WRITES data).

    Maps each protocol's column names to the standard schema, cleans and validates the values,
    then inserts each run in one transaction. Unchanged runs are skipped; invalid runs (e.g.
    values recorded in mW under a dBm header) are rejected with a reason. Returns the run IDs
    that were loaded, rejected (with reasons) and skipped.
    """
    return _run(pipeline.ingest_inbox, _inbox(), _db(), _header_map()).as_dict()


@mcp.tool(annotations=READ_ONLY)
def list_runs() -> dict:
    """List loaded lab runs with protocol, sample count, temperature range (C) and output power
    range (dBm), plus runs rejected at ingest and why. Use this first to see what data exists.
    """
    return _run(pipeline.list_runs, _db())


@mcp.tool(annotations=READ_ONLY)
def query_metrics(
    run_id: str,
    columns: list[str] | None = None,
    min_temp_c: float | None = None,
    max_temp_c: float | None = None,
    limit: int = 50,
) -> dict:
    """Return measurement samples for one lab run (e.g. lab_007), sorted by time in seconds.

    columns: any of input_power_dbm, output_power_dbm, temp_c (default: all three).
    min_temp_c / max_temp_c: keep only samples in that chamber temperature range.
    limit: max rows returned (1-500); 'truncated' tells you if more matched.
    """
    return _run(pipeline.query_metrics, _db(), run_id, columns, min_temp_c, max_temp_c, limit)


@mcp.tool(annotations=READ_ONLY)
def compare_runs(run_id: str, baseline_run_id: str = "lab_001", threshold_db: float = 0.5) -> dict:
    """Check whether a lab run's output power follows the baseline run's temperature trend.

    Fits output power vs temperature on the baseline, then reports where the run falls more than
    threshold_db (dB) below that trend: the temperature where deviation starts, the worst
    deviation, and a one-line summary. Use it to find thermal problems such as power rollover.
    """
    return _run(pipeline.compare_runs, _db(), run_id, baseline_run_id, threshold_db)


@mcp.prompt(title="Lab test summary")
def summary(scope: str = "all runs") -> str:
    """Write a test result summary for the lab runs."""
    return (
        f"Write a lab test result summary for {scope}.\n"
        "1. Call list_runs to see loaded and rejected runs.\n"
        "2. Call compare_runs for each loaded run against the baseline (lab_001).\n"
        "3. For any run that deviates, call query_metrics around the temperature where the "
        "deviation starts to confirm it.\n"
        "Report: runs tested, pass/fail per run, each anomaly with the temperature and size in dB, "
        "rejected runs with the reason, and recommended next steps. Cite each result's 'source'. "
        "Keep it under 250 words."
    )


def main() -> None:
    transport = os.environ.get("MCP_TRANSPORT", "stdio")
    if transport == "stdio":
        mcp.run()
    else:
        host = os.environ.get("MCP_HOST", "127.0.0.1")
        port = int(os.environ.get("MCP_PORT", "8103"))
        # Bound to 0.0.0.0 (Docker), the SDK turns host checks off, so list allowed hosts
        # explicitly, e.g. MCP_ALLOWED_HOSTS="test-data:*,localhost:*".
        allowed = [h for h in os.environ.get("MCP_ALLOWED_HOSTS", "").split(",") if h]
        security = (
            TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=allowed)
            if allowed
            else None
        )
        mcp.run("streamable-http", host=host, port=port, transport_security=security)


if __name__ == "__main__":
    main()
