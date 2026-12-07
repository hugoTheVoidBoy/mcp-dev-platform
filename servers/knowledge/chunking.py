"""Split source files into chunks by structure: Python per function or class, Markdown per heading.

A chunk keeps its line range so search results can be cited as path:start-end.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass

MAX_CHUNK_LINES = 80  # longer classes are split into their methods; text files into windows
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)")


@dataclass
class Chunk:
    path: str  # relative to the repo root
    start: int  # 1-based, inclusive
    end: int
    kind: str  # function | class | method | module | section | text
    title: str
    text: str


def _lines(text: str, start: int, end: int) -> str:
    return "\n".join(text.splitlines()[start - 1 : end])


def _signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    return f"def {node.name}({ast.unparse(node.args)})"


def chunk_python(path: str, text: str) -> list[Chunk]:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return chunk_text(path, text)
    chunks: list[Chunk] = []
    defs = [
        n for n in tree.body if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
    ]
    covered: set[int] = set()
    for node in defs:
        start = min([node.lineno] + [d.lineno for d in node.decorator_list])
        end = node.end_lineno or node.lineno
        covered.update(range(start, end + 1))
        if isinstance(node, ast.ClassDef):
            if end - start + 1 <= MAX_CHUNK_LINES:
                chunks.append(
                    Chunk(path, start, end, "class", f"class {node.name}", _lines(text, start, end))
                )
                continue
            methods = [
                m for m in node.body if isinstance(m, ast.FunctionDef | ast.AsyncFunctionDef)
            ]
            head_end = (methods[0].lineno - 1) if methods else end
            chunks.append(
                Chunk(
                    path,
                    start,
                    head_end,
                    "class",
                    f"class {node.name}",
                    _lines(text, start, head_end),
                )
            )
            for m in methods:
                m_start = min([m.lineno] + [d.lineno for d in m.decorator_list])
                m_end = m.end_lineno or m.lineno
                title = f"{node.name}.{_signature(m)[4:]}"
                chunks.append(
                    Chunk(path, m_start, m_end, "method", title, _lines(text, m_start, m_end))
                )
        else:
            chunks.append(
                Chunk(path, start, end, "function", _signature(node), _lines(text, start, end))
            )

    # Module level: docstring, imports, constants. Kept as one chunk if it has any content.
    rest = [i for i, line in enumerate(text.splitlines(), 1) if i not in covered and line.strip()]
    if rest:
        body = "\n".join(text.splitlines()[i - 1] for i in rest)
        chunks.append(Chunk(path, rest[0], rest[-1], "module", f"module {path}", body))
    return sorted(chunks, key=lambda c: c.start)


def chunk_markdown(path: str, text: str) -> list[Chunk]:
    lines = text.splitlines()
    heads = [
        (i + 1, len(m[1]), m[2].strip())
        for i, line in enumerate(lines)
        if (m := HEADING_RE.match(line))
    ]
    if not heads:
        return chunk_text(path, text)
    chunks: list[Chunk] = []
    doc_title = heads[0][2] if heads[0][1] == 1 else path
    if heads[0][0] > 1 and any(line.strip() for line in lines[: heads[0][0] - 1]):
        chunks.append(
            Chunk(path, 1, heads[0][0] - 1, "section", doc_title, _lines(text, 1, heads[0][0] - 1))
        )
    for n, (line_no, _level, heading) in enumerate(heads):
        end = heads[n + 1][0] - 1 if n + 1 < len(heads) else len(lines)
        while end > line_no and not lines[end - 1].strip():
            end -= 1
        title = heading if heading == doc_title else f"{doc_title} > {heading}"
        chunks.append(Chunk(path, line_no, end, "section", title, _lines(text, line_no, end)))
    # A heading directly followed by a subheading carries no text of its own.
    return [c for c in chunks if c.end > c.start or c.kind != "section"]


def chunk_text(path: str, text: str) -> list[Chunk]:
    lines = text.splitlines()
    return [
        Chunk(
            path,
            s,
            min(s + MAX_CHUNK_LINES - 1, len(lines)),
            "text",
            path,
            _lines(text, s, s + MAX_CHUNK_LINES - 1),
        )
        for s in range(1, len(lines) + 1, MAX_CHUNK_LINES)
    ]


def chunk_file(path: str, text: str) -> list[Chunk]:
    if path.endswith(".py"):
        return chunk_python(path, text)
    if path.endswith(".md"):
        return chunk_markdown(path, text)
    return chunk_text(path, text)
