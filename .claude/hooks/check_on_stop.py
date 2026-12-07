"""Stop: run the fast checks before Claude finishes; if they fail, Claude keeps working.

Skipped when the stop was already caused by this hook (stop_hook_active), so it never loops.
"""

import subprocess
import sys

from _common import PROJECT, VENV_BIN, block, read_input

if read_input().get("stop_hook_active"):
    sys.exit(0)

ruff, pytest = VENV_BIN / "ruff", VENV_BIN / "pytest"
if not ruff.exists() or not pytest.exists():
    sys.exit(0)  # no venv yet: nothing to check with

checks = [
    [ruff, "check", "."],
    [ruff, "format", "--check", "."],
    [pytest, "-q", "-x", "--no-header"],
]
for cmd in checks:
    result = subprocess.run(cmd, cwd=PROJECT, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        output = (result.stdout + result.stderr).strip()[-3000:]
        block(f"Checks failed: {' '.join(str(c) for c in cmd[1:])}\n{output}")
