# Testing

Each layer catches a different kind of problem, from cheapest to most realistic.

| Layer | What | How | Runs in CI |
|---|---|---|---|
| 1. Unit tests | Domain logic: parsing, header map, validation, SQL, search | `pytest tests/test_<server>_<domain>.py` | yes |
| 2. Contract tests | The server through a real MCP client, in-process: tools, prompts, results, errors | `pytest tests/test_<server>_server.py` | yes |
| 3. MCP Inspector | Manual and visual: click through tools and prompts, no LLM | see below | no |
| 4. HTTP in Docker | The server as deployed, over streamable HTTP | `docker compose up -d <service>` + `mcp.Client(url)` | no |
| 5. Real MCP host | Claude Code using the tools through the gateway (phase 6) | `claude mcp add ...` | no |

Run layers 1 and 2 with `pytest -q`. The knowledge tests use a hash embedder (fast, offline)
except `tests/test_knowledge_eval.py`, which runs the retrieval eval with the real model and
fails if recall@5 or MRR drops below a floor. They use data from `scripts/make_data.generate(tmp_path)`,
so they never depend on your local `data/` folder.

## MCP Inspector

The Inspector is a developer tool for MCP servers, like Postman for HTTP APIs. It starts your
server and opens a web page where you call it by hand, with no LLM involved.

```bash
. .venv/bin/activate
python scripts/make_data.py
npx @modelcontextprotocol/inspector python -m servers.test_data.server
# opens http://localhost:6274
```

| Tab | Shows | Example |
|---|---|---|
| Tools | Each tool's name, description and input form; run it and see the raw result | `compare_runs` with `run_id = lab_007` returns the thermal rollover summary |
| Prompts | Each prompt and the text it produces | `summary` shows the instructions the model would get |
| Resources | Data the server exposes for reading | `knowledge://repos` lists indexed repos and chunk counts |
| History | Every request and response | Exactly what was sent when something fails |

Why use it:

- **Debug without an LLM.** If a result is wrong here, the bug is in the server, not in the
  model's choice of tool.
- **See what the LLM sees.** Tool names, descriptions and input schemas appear exactly as the
  model reads them. A description that is unclear here is unclear to the model.
- **Demo.** A visual way to show each department's tools before showing Claude Code using them.

Layer 2 tests do the same checks in code and run on every push; the Inspector is for exploring.

There is also a CLI mode for quick checks without a browser:

```bash
npx @modelcontextprotocol/inspector --cli python -m servers.test_data.server \
  --method tools/call --tool-name compare_runs --tool-arg run_id=lab_007
```

### Requirement on WSL

The Inspector needs Node.js **inside WSL**. A Windows Node.js on the PATH
(`/mnt/c/Program Files/nodejs/`) fails from WSL with `npm error code ERR_INVALID_URL`. Install it in
WSL, for example `sudo apt install nodejs npm`, and check with `which npx` (it should not point
under `/mnt/c/`).
