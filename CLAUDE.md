# mcp-dev-platform

Mock internal AI platform: an MCP gateway in front of department MCP servers.
Small and simple: an interview demo, not production. No web UI; MCP clients are the UI.

**Plan, decisions and phase status: [docs/PLAN.md](docs/PLAN.md).** Read it before starting a
phase, and tick the phase off there and in README.md when it is done.
Testing layers and the MCP Inspector: [docs/TESTING.md](docs/TESTING.md).

## Layout
- `gateway/`: MCP server facing clients; proxies to department servers listed in `registry.yaml`.
- `servers/_mcp.py`: shared plumbing (errors to `ToolError`, stdio/HTTP startup).
- `servers/knowledge/`: RAG over mounted repos and docs (SQLite FTS5 + vectors).
- `servers/ci_triage/`: JUnit results and logs.
- `servers/test_data/`: lab measurements (header map → clean → validate → SQLite).
- `scripts/make_data.py`: generates synthetic data into `data/` (git-ignored).
- `evals/`: retrieval eval. `tests/`: unit and MCP contract tests.

## Claude Code setup (`.claude/`)
- Skills: `add-mcp-server` (building servers), `change-mock-data` (data and netlab),
  `finish-phase` (closing a phase).
- Hooks: ruff format + lint after each Python edit; `data/` and `.env` edits blocked;
  `samples/netlab/` edits ask first; force-push, reading `.env` and `rm -rf ~` blocked;
  ruff + pytest run before Claude stops.

## Rules
- Python 3.12+, type hints, keep modules small.
- Each server owns its own data; the gateway never reads another server's DB.
- All data is synthetic. No real company names or internal information.
- Before finishing: `ruff check . && ruff format --check . && pytest -q`.
