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

## Run

```bash
python scripts/make_data.py                 # synthetic CI runs and lab data into data/
python -m servers.test_data.server          # test_data server over stdio
python -m servers.ci_triage.server          # ci_triage server over stdio
python -m servers.knowledge.server          # knowledge server over stdio (indexes samples/netlab)
docker compose up -d                        # all over HTTP: :8101 knowledge, :8102 ci-triage, :8103 test-data
python evals/run_eval.py                    # retrieval eval: keyword vs vector vs hybrid
npx @modelcontextprotocol/inspector python -m servers.test_data.server   # browse it
```

The last line starts the **MCP Inspector**, a web page for calling a server's tools and prompts by
hand with no LLM (like Postman for MCP). It needs Node.js installed inside WSL. Testing layers and
Inspector details: [docs/TESTING.md](docs/TESTING.md).

## Status

Full plan, decisions and phase details: [docs/PLAN.md](docs/PLAN.md).

- [x] Phase 0: setup
- [x] Phase 1: mock data
- [x] Phase 2: test-data server
- [x] Phase 3: ci-triage server
- [x] Phase 4: knowledge server
- [ ] Phase 5: gateway
- [ ] Phase 6: integrate and demo
