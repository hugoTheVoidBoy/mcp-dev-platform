---
name: add-mcp-server
description: How to build or extend a department MCP server in servers/ (test_data, ci_triage, knowledge, or a new one) - layout, tool design rules, tests, registry and compose wiring. Use when starting phases 2-4, adding a tool, resource or prompt to a server, or adding a new department.
---

# Add or extend a department MCP server

Each server stands for one department that owns its data. Read docs/PLAN.md (Servers table)
for which tools the server is meant to have before writing code.

## Layout

```
servers/<name>/
  __init__.py
  <domain>.py      # plain Python logic: parsing, SQL, search. No MCP imports here.
  server.py        # thin MCP layer: FastMCP app, tools/resources/prompts call <domain>.py
tests/
  test_<name>_<domain>.py    # unit tests of the plain logic
  test_<name>_server.py      # contract tests through an MCP client session
```

Keep the MCP layer thin so the domain logic is testable without MCP.

## Tool design (the LLM picks tools by reading these, so this matters most)

- Name tools `verb_noun` in snake_case: `get_failed_tests`, `query_metrics`, `compare_runs`.
- Docstring = tool description: one sentence on what it returns, then when to use it.
  Mention units (dBm, C, seconds) and ID formats (`run_006`, `lab_007`).
- Typed parameters with defaults; no free-form `**kwargs`. Validate IDs and limits.
- Return small, focused, JSON-serialisable results. Cap row counts. Never dump whole files.
- Every result that is evidence carries a source ID the LLM can cite, e.g.
  `{"source": "data/ci_runs/run_006/junit.xml", ...}` or `"path:start-end"` for code.
- Read-only by default. A tool that writes (e.g. `ingest_inbox`) says so in its description.
- Errors: raise with a clear message ("unknown run_id run_999; valid: run_001..run_010").

## Data ownership

- The server reads only its own data (`data/<its folder>`) and its own SQLite file in
  `data/db/<name>.db`. It never reads another server's DB.
- Data paths come from an env var with a default (e.g. `TEST_DATA_DIR=data/lab_inbox`) so
  Docker can mount them.

## Ports and transport

| Server | Port |
|---|---|
| gateway | 8000 |
| knowledge | 8101 |
| ci_triage | 8102 |
| test_data | 8103 |

Run over stdio for local testing and streamable HTTP in Docker. A new department takes the
next free port (8104, ...).

## Tests (both are required)

1. Unit tests for the domain module against data from `scripts/make_data.generate(tmp_path)`.
   Assert the planted problems are found (see docs/PLAN.md, phase 1 table).
2. Contract tests: start the server in-memory with the mcp SDK's client session, then
   `list_tools` (names and descriptions present) and `call_tool` (results and errors).

## Wiring

- Add the dependency once: `mcp` in pyproject `dependencies`.
- Add a service to `docker-compose.yml` (internal network only; only the gateway is exposed).
- Add an entry to `registry.yaml` once the gateway exists (phase 5).
- Manual check: `npx @modelcontextprotocol/inspector python -m servers.<name>.server`.

When the server is done, use the finish-phase skill.
