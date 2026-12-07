"""Shared helpers for this repo's Claude Code hooks (standard library only)."""

import json
import os
import sys
from pathlib import Path

PROJECT = Path(os.environ.get("CLAUDE_PROJECT_DIR", Path(__file__).resolve().parents[2]))
VENV_BIN = PROJECT / ".venv" / "bin"


def read_input() -> dict:
    """The hook payload Claude Code sends on stdin."""
    try:
        return json.load(sys.stdin)
    except json.JSONDecodeError:
        return {}


def rel_path(file_path: str) -> str | None:
    """Path relative to the project, or None if the file is outside it."""
    try:
        return Path(file_path).resolve().relative_to(PROJECT.resolve()).as_posix()
    except ValueError:
        return None


def block(message: str) -> None:
    """Exit code 2: the action is blocked and the message goes back to Claude."""
    print(message, file=sys.stderr)
    sys.exit(2)
