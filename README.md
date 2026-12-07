# mcp-dev-platform

MCP gateway that gives AI assistants governed access to CI results, lab data, and code search.

Engineers connect their MCP client (e.g. Claude Code) to one gateway. Behind it, each
"department" runs its own MCP server; the gateway merges their tools and enforces auth,
redaction and audit logging on every call.

```
Claude Code / IDE ──► gateway :8000 ──► knowledge  (platform team: RAG over code and docs)
                                    ├─► ci_triage  (CI team: test results and logs)
                                    └─► test_data  (lab team: measurements)
```

All data is synthetic. Generate it with `python scripts/make_data.py` (writes `data/`).

## Development

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
ruff check . && ruff format --check . && pytest -q
```

## Status

Full plan, decisions and phase details: [docs/PLAN.md](docs/PLAN.md).

- [x] Phase 0: setup
- [x] Phase 1: mock data
- [ ] Phase 2: test-data server
- [ ] Phase 3: ci-triage server
- [ ] Phase 4: knowledge server
- [ ] Phase 5: gateway
- [ ] Phase 6: integrate and demo
