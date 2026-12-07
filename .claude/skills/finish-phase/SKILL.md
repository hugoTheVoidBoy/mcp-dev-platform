---
name: finish-phase
description: Checklist to close a phase of docs/PLAN.md - run all checks, update the plan and README status, write the commit. Use when a phase's "done when" criteria seem met, or when the user says a phase is finished or asks to wrap up and commit a phase.
---

# Finish a phase

1. **Re-read the phase row** in docs/PLAN.md. Check each "Done when" item and say how it was
   verified (test name, command output, Inspector check). If one is not met, stop and report it.

2. **Run every check** and read the output:
   ```bash
   . .venv/bin/activate
   ruff check . && ruff format --check . && pytest -q
   python scripts/make_data.py            # data still generates
   ```
   For server phases, also start the server once and list its tools.

3. **Update the docs**:
   - docs/PLAN.md: add ✅ to the phase row; record any new decision under "Decisions" and any
     change to tools, ports or planted problems in the matching table.
   - README.md: tick the phase checkbox; add a run command if the phase added one.

4. **Report to the user** before committing: what was built, what was verified, anything
   skipped or deferred, and what the next phase starts with.

5. **Commit only when the user asks.** Message format:
   ```
   Phase N: <short summary>

   <what was added and why, 2-5 lines>
   ```
   Push to `origin main` only when asked. Never force-push.
