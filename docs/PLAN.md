# Plan

## Goal

A small mock of an internal AI developer platform built on MCP. Engineers connect their MCP
client (e.g. Claude Code) to **one gateway**. Behind it, each "department" runs its own MCP
server. The gateway merges their tools and enforces shared rules on every call.

> Departments expose their data as MCP tools once; every engineer's AI assistant can use them
> safely through one governed endpoint, so nobody rebuilds RAG, auth and guardrails per team.

## Decisions

- **MCP-based, no web UI.** MCP clients (Claude Code, IDEs) are the UI.
- **The gateway does not call an LLM.** The client runs the model; the gateway provides tools,
  data and rules. See [How the LLM works](#how-the-llm-works).
- **The engineer's local repo is handled by Claude Code itself.** The gateway adds what the
  laptop does not have: CI results, lab data, history and org-wide code search.
- **Each server owns its own data.** The gateway never reads another server's database.
- **Security lives in the gateway** (it can't be bypassed); convenience lives client-side.
- **Numbers go to SQL, text goes to the search index.** Measurements are queried, never embedded.
- **All data is synthetic.**
- **Validation rejects bad data, never bad results.** Impossible values or unit mix-ups (mW under
  a dBm header) reject a run; a port that loses power when hot is a real result and is loaded.
- **Structured query tools, not raw SQL.** `query_metrics` takes a run ID, an allow-listed set of
  columns and ranges; every query connection is read-only.
- **Expected errors reach the model, crashes do not.** Servers raise MCP `ToolError` with a clear
  message (e.g. the valid run IDs); unexpected exceptions stay in the server log.
- **MCP Python SDK 2.x** (`MCPServer`, `mcp.Client`), pinned `mcp>=2.3,<3`.
- **CI results are read from the files, with no database.** JUnit XML, `run.json` and console
  logs are the CI system's own output and are small, so `ci_triage` parses them on every call.
  A database would only be a stale copy. (Lab data is different: it needs cleaning first.)
- **Flaky vs regression is a rule, not a guess.** Per test, oldest run first: never failed =
  stable; failed in every run since some run (2+) = regression, and that first failing run's
  commit is the suspect; only the latest run failed = new_failure; failed, then passed again =
  flaky; never passed = always_failing. The model gets the label and the evidence.
- **Servers return logs verbatim; the gateway redacts.** One redaction rule set in one place
  (phase 5) covers every department. Run 8's fake token is the test for it.
- **Code locations are repo-relative** (`netlab/power.py:49`), parsed from tracebacks, so the
  model can pass them straight to the knowledge server's search.
- **Local embedding model, baked into the image.** fastembed + bge-small (ONNX, CPU, no PyTorch,
  no API key). Downloaded at image build; containers run with `HF_HUB_OFFLINE=1`, so the
  knowledge server needs no internet and code never leaves the platform.
- **Vectors as BLOBs in SQLite, exact cosine in numpy, not sqlite-vec.** No native extension
  and exact results; brute force is fine to about 100k chunks. Beyond that, an ANN index.
- **`read_file` reads only indexed files.** An allow-list from the index, not path checks, so
  no traversal and no reading files the indexer skipped (secrets).
- **Search terms are quoted before FTS5** (`"power" OR "threshold"`), so query text can never be
  FTS syntax.
- **The netlab corpus was extended with look-alike content** (`netlab/thermal.py`,
  `docs/thermal.md`, `docs/troubleshooting.md`, `tests/test_thermal.py`). With only 39 chunks,
  a broad keyword search found every answer in its top 5, so the eval could not tell the
  methods apart. The new files reuse the same words ("threshold", "temperature", "screening")
  for other topics, as a real org's docs do. Planted problems are unchanged; CI runs now have
  12 tests.
- **Unit tests use a hash embedder; the eval test uses the real model** as a regression floor
  (CI caches the model).
- **Shared server plumbing in `servers/_mcp.py`:** domain errors to `ToolError`, and stdio or
  HTTP startup with the host allow-list. Each server keeps only its tools.

## Architecture

```
Claude Code / IDE ──► gateway :8000 ──► knowledge  :8101  platform team: RAG over code and docs
  (MCP client)        auth, allow-list,├─► ci_triage :8102  CI team: test results and logs
                      redaction, audit └─► test_data :8103  lab team: measurements
```

Each server speaks MCP over streamable HTTP and runs in its own container (Docker Compose).

## Servers

| Server | Represents | Responsible for | Tools | Prompt |
|---|---|---|---|---|
| `knowledge` | Platform / DevX team | Index code and docs, search quality, citable sources | `search`, `read_file`, `reindex`; resource `knowledge://repos` | |
| `ci_triage` | CI and test infrastructure team | Test results, logs, history (flaky vs regression) | `list_runs`, `get_failed_tests`, `get_test_history`, `get_run_log` | `/triage` |
| `test_data` | Hardware validation / lab team | Header map → clean → validate → SQLite; read-only access | `ingest_inbox`, `list_runs`, `query_metrics`, `compare_runs` | `/summary` |

**Gateway:** `registry.yaml` lists the servers. At startup it connects to each one, merges their
tools under a prefix (`ci_triage.get_failed_tests`), and on every call runs:
auth → allow-list → pre-call hooks → forward → post-call hooks → audit log.

## How the LLM works

The LLM is **not in our code**. It runs inside the engineer's MCP client (Claude Code calling
Claude). Our project provides **tools, data and rules**; the LLM does the reasoning and writes
the answer.

```
Engineer ─► Claude Code ─► Claude (LLM): reads question + our tool list, picks a tool call
                 ▲                        │
                 │            MCP call ─► gateway (auth → allow-list → forward → redact → audit)
                 │                        ─► department server runs the tool, returns evidence
                 └──── result back to the LLM; it calls more tools or writes the cited answer
```

| Part | Who |
|---|---|
| Understanding the question, choosing tools and their order | LLM (client side) |
| Running tools: parse JUnit, query SQL, search code | Our servers |
| Rules on every call | Our gateway |
| Retrieval (the "R" in RAG) | Our knowledge server |
| Generation (the "G" in RAG) | LLM |

The only model in our backend is the small local **embedding model** (phase 4), used for search.

**How we steer the LLM without calling it:** clear tool names and descriptions (the main
lever), focused tool results with source IDs to cite, MCP prompts (`/triage`, `/summary`), and
later the phase 7 skills.

**Why:** model-agnostic (any MCP client or model), no LLM cost or API keys on the server.
**Trade-off:** the gateway sees tool calls, never the final answer, so it cannot verify
citations after the fact; it can only make sure the evidence it returns is correct, labelled
and safe. Full control over answers would need a server-side agent that calls the LLM itself
(a possible extension, not planned).

## RAG (knowledge server)

1. **Ingest:** walk mounted repos, chunk by structure (Python `ast` per function or class, plus
   one module-level chunk for docstrings and constants; Markdown per heading), store in SQLite.
   Incremental by file hash; hidden folders and secret-looking files (`.env`, `*.key`) are skipped.
2. **Embed:** `BAAI/bge-small-en-v1.5` through fastembed (ONNX on CPU, 384 dimensions, 65 MB).
3. **Search:** keyword (FTS5, BM25, title weighted 4x) and vector (cosine) rankings, top 20
   each, merged with Reciprocal Rank Fusion (k = 60). Each result shows both ranks.
4. **Results** carry source IDs (`netlab:netlab/power.py:45-51`) so answers can cite them.
5. **Eval:** 23 questions in `evals/questions.yaml` (exact wording vs paraphrase), recall@1,
   recall@5 and MRR per mode. `python evals/run_eval.py --write` updates `evals/results.md`.
   Result: hybrid ranks the right chunk first more often than keyword (recall@1 0.83 vs 0.65,
   MRR 0.88 vs 0.80); keyword keeps recall@5 at 1.00 vs 0.96 because both hybrid and vector
   miss one paraphrase. The model reads the top results first, so recall@1 and MRR matter most.

## Phases

About 5½–6 focused days in total.

| # | Phase | Build | Done when | Time |
|---|---|---|---|---|
| 0 | Setup ✅ | Layout, pyproject, ruff, pytest, compose skeleton, CI, README, CLAUDE.md | Lint and tests pass | ½ day |
| 1 | Mock data ✅ | `scripts/make_data.py`: about 10 CI runs (JUnit + logs), about 10 lab runs (CSV), planted problems (below) | One command fills `data/`; a test checks the planted problems exist | ½ day |
| 2 | test_data server ✅ | Header map, clean, validate, SQLite insert; tools and `/summary` | Inspector ingests data and compares a run with the baseline; unit and contract tests pass | 1 day |
| 3 | ci_triage server ✅ | JUnit and log parsing; tools and `/triage` | Inspector shows failures and marks the flaky test | ½ day |
| 4 | knowledge server ✅ | Ingest and FTS5 search, then vectors + RRF, retrieval eval | `search` returns the right `file:line`; eval shows hybrid beats keyword-only on recall@1 and MRR | 1½ days |
| 5 | Gateway | Registry, merged catalog, proxy; hooks: token auth + allow-list, secret redaction, audit log | Contract tests: blocked tool denied, secret redacted, every call logged | 1 day |
| 6 | Integrate and demo | Compose for all 4 containers, `claude mcp add`, 10-question demo script, README diagram | From a clean clone, a failing CI run is explained correctly with sources | ½–1 day |

**If time runs short:** phases 0–3, then 5 without hooks, then 6, keyword search only. Cut in this
order: vectors and RRF, then `/summary`, then the audit log.

### Phase 1 planted problems

| Problem | Where | Found by |
|---|---|---|
| Output power drops when temperature passes 70 °C | lab run 7 | `test_data.compare_runs` |
| Two header versions: v1 `Pin_dBm`, v2 `Input Power (dBm)` | half the lab files each | `test_data` header map |
| One file in mW instead of dBm | lab run 9 | `test_data` validation rejects it |
| `test_link_stable` fails randomly (flaky) | about 3 of 10 CI runs | `ci_triage.get_test_history` |
| `test_output_power_threshold` fails from run 6 on (regression) | CI runs 6–10 | `ci_triage`, then `knowledge.search` |
| A fake `LAB_API_TOKEN` is written to the console log | CI run 8 | gateway redaction (phase 5) |

The regression's cause is findable: run 6's commit is "power: use flat output threshold for
stricter screening", and `check_output_power` in `samples/netlab/netlab/power.py` ignores
`threshold_at()`, which `samples/netlab/docs/power.md` says heat-soak screening must use.

**Sample codebase:** `samples/netlab/` is the code under test. The generator reads its real test
names and line numbers, so CI tracebacks point at code the knowledge server can cite. The
thermal module and the troubleshooting doc are deliberate look-alikes for the retrieval eval.

## Out of scope (for now)

Web UI, a change-impact server, CI integration (auto-triage on failed jobs), real login.

## Later: phase 7, Claude Code plugin (about 1 day)

Ship one Claude Code plugin that bundles:
- **The gateway connection** (MCP config).
- **Skills** (know-how the model follows): `ci-triage` (investigation order and report format),
  `lab-data-analysis` (always compare to a baseline, check units).
- **Hooks** (code that always runs): `SessionStart` adds the current branch and its latest CI
  run ID to the context; `UserPromptSubmit` redacts secrets before they leave the laptop.

Rule: security in the gateway (server side), convenience and consistency in the plugin (client side).
