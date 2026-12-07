"""PreToolUse (Bash): block risky shell commands.

- sudo: give the user the command to run instead
- force push: history on main must not be rewritten
- reading or sourcing .env: secrets stay out of the conversation
- recursive delete of /, ~ or $HOME
"""

import re
import sys

from _common import block, read_input

command = read_input().get("tool_input", {}).get("command", "")

START = r"(^|[;&|(]|\$\()\s*"  # start of a command, so text in messages is not matched
READERS = r"cat|less|more|head|tail|source|grep|rg|sed|awk|bat|cut|strings|xxd|od|cp|mv|vi|vim|nano"
DOT_ENV = r"(?<![\w.-])\.env\b"  # .env as its own path part, not x.env or .venv

RULES = [
    (START + r"sudo\s", "sudo is not allowed. Give the user the command to run themselves."),
    (
        r"\bgit\s+push\b[^;&|]*(\s--force\b|\s--force-with-lease\b|\s-f\b|\s\+\S)",
        "Force push is not allowed. Make a new commit instead.",
    ),
    (
        START + rf"(({READERS})\s[^;&|]*|\.\s+\S*|[^;&|]*<\s*\S*){DOT_ENV}",
        ".env holds secrets. Do not read, source or print it.",
    ),
    (
        r"\brm\s+(-[a-zA-Z]*r[a-zA-Z]*\s+|--recursive\s+)+(/|~|\$HOME)/?(\s|$)",
        "Recursive delete of /, ~ or $HOME is not allowed.",
    ),
]

for pattern, message in RULES:
    if re.search(pattern, command):
        block(message)

sys.exit(0)
