"""PostToolUse (Edit/Write): format and lint the edited Python file with ruff.

Formatting and safe fixes are applied silently. Lint errors that remain are sent back to
Claude (exit 2) so it fixes them right away.
"""

import subprocess
import sys

from _common import VENV_BIN, block, read_input, rel_path

payload = read_input()
file_path = payload.get("tool_input", {}).get("file_path", "")
rel = rel_path(file_path) if file_path else None
ruff = VENV_BIN / "ruff"

if not rel or not rel.endswith(".py") or not ruff.exists():
    sys.exit(0)

subprocess.run([ruff, "format", "--quiet", file_path], check=False)
result = subprocess.run(
    [ruff, "check", "--fix", "--quiet", file_path], capture_output=True, text=True, check=False
)
if result.returncode != 0:
    block(f"ruff found problems in {rel}:\n{result.stdout}{result.stderr}")
