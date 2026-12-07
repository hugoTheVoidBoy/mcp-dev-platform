"""Index repos into SQLite (FTS5 keyword index + embedding vectors) and search them.

Incremental: a file is re-chunked and re-embedded only when its sha256 changes.
Search modes: keyword (BM25), vector (cosine), hybrid (Reciprocal Rank Fusion of both).
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from servers.knowledge.chunking import Chunk, chunk_file
from servers.knowledge.embed import Embedder

INCLUDE_EXT = {".py", ".md", ".txt", ".rst", ".yaml", ".yml", ".toml", ".cfg", ".ini"}
SKIP_DIRS = {"__pycache__", "node_modules", "venv", "build", "dist"}
SECRET_NAME_RE = re.compile(r"^\.env|\.(pem|key|p12)$|secret|credential", re.I)
MAX_FILE_BYTES = 256_000
MAX_K = 20
CANDIDATES = 20  # per ranking, before fusion
RRF_K = 60  # standard RRF constant: dampens the weight of top ranks
SNIPPET_CHARS = 1500
MAX_READ_LINES = 300
MODES = ("hybrid", "keyword", "vector")
STOPWORDS = set(
    "a an and are as at be by can do does for from how i if in is it its of on or so that the "
    "their there this to was what when where which who why will with you".split()
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS files (
    repo TEXT NOT NULL, path TEXT NOT NULL, sha256 TEXT NOT NULL, PRIMARY KEY (repo, path)
);
CREATE TABLE IF NOT EXISTS chunks (
    id INTEGER PRIMARY KEY, repo TEXT NOT NULL, path TEXT NOT NULL,
    start_line INTEGER NOT NULL, end_line INTEGER NOT NULL,
    kind TEXT NOT NULL, title TEXT NOT NULL, text TEXT NOT NULL, embedding BLOB NOT NULL
);
CREATE INDEX IF NOT EXISTS chunks_file ON chunks (repo, path);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
    title, path, text, tokenize = 'porter unicode61'
);
"""


class KnowledgeError(Exception):
    """An expected error whose message the caller (and the model) should see."""


@dataclass(frozen=True)
class Repo:
    name: str
    root: Path


def parse_repos(spec: str) -> list[Repo]:
    """'netlab=/repos/netlab,platform=/repos/platform' -> repos."""
    repos = []
    for part in filter(None, (p.strip() for p in spec.split(","))):
        name, sep, root = part.partition("=")
        if not sep or not re.fullmatch(r"[\w-]+", name):
            raise KnowledgeError(f"bad repo spec {part!r}; expected name=/path")
        repos.append(Repo(name, Path(root)))
    return repos


@contextmanager
def connect(db_path: Path, read_only: bool = False) -> Iterator[sqlite3.Connection]:
    if read_only:
        if not db_path.exists():
            raise KnowledgeError("nothing indexed yet; call reindex first")
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    else:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(db_path)
        conn.executescript(SCHEMA)
    try:
        yield conn
    finally:
        conn.close()


def iter_files(repo: Repo) -> Iterator[tuple[str, Path]]:
    """Indexable files: known text types, no hidden or build folders, no secret-looking names."""
    for path in sorted(repo.root.rglob("*")):
        rel = path.relative_to(repo.root)
        if any(p.startswith(".") or p in SKIP_DIRS for p in rel.parts[:-1]):
            continue
        if (
            path.is_file()
            and path.suffix in INCLUDE_EXT
            and not rel.name.startswith(".")
            and not SECRET_NAME_RE.search(rel.name)
            and path.stat().st_size <= MAX_FILE_BYTES
        ):
            yield rel.as_posix(), path


def _embed_text(c: Chunk) -> str:
    return f"{c.path}\n{c.title}\n{c.text}"


def _delete_file(conn: sqlite3.Connection, repo: str, path: str) -> None:
    ids = [
        r[0] for r in conn.execute("SELECT id FROM chunks WHERE repo=? AND path=?", (repo, path))
    ]
    conn.executemany("DELETE FROM chunks_fts WHERE rowid=?", [(i,) for i in ids])
    conn.execute("DELETE FROM chunks WHERE repo=? AND path=?", (repo, path))
    conn.execute("DELETE FROM files WHERE repo=? AND path=?", (repo, path))


def build_index(db_path: Path, repos: list[Repo], embedder: Embedder) -> dict:
    """Add, update or remove indexed files so the index matches the repos on disk."""
    for repo in repos:
        if not repo.root.is_dir():
            raise KnowledgeError(f"repo {repo.name} not found at {repo.root}")
    report = {"added": [], "updated": [], "removed": [], "unchanged": 0}
    with connect(db_path) as conn:
        row = conn.execute("SELECT value FROM meta WHERE key='embed_model'").fetchone()
        if row and row[0] != embedder.name:  # vectors from another model are not comparable
            for table in ("chunks", "chunks_fts", "files"):
                conn.execute(f"DELETE FROM {table}")
        with conn:
            conn.execute("INSERT OR REPLACE INTO meta VALUES ('embed_model', ?)", (embedder.name,))
        known = {(r, p): h for r, p, h in conn.execute("SELECT repo, path, sha256 FROM files")}
        seen = set()
        for repo in repos:
            for rel, path in iter_files(repo):
                key = (repo.name, rel)
                seen.add(key)
                data = path.read_bytes()
                digest = hashlib.sha256(data).hexdigest()
                if known.get(key) == digest:
                    report["unchanged"] += 1
                    continue
                chunks = chunk_file(rel, data.decode("utf-8", errors="replace"))
                vectors = embedder.embed_documents([_embed_text(c) for c in chunks])
                with conn:  # one transaction per file
                    _delete_file(conn, repo.name, rel)
                    for c, v in zip(chunks, vectors, strict=True):
                        cur = conn.execute(
                            "INSERT INTO chunks (repo, path, start_line, end_line, kind, title,"
                            " text, embedding) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                            (
                                repo.name,
                                rel,
                                c.start,
                                c.end,
                                c.kind,
                                c.title,
                                c.text,
                                np.asarray(v, dtype=np.float32).tobytes(),
                            ),
                        )
                        conn.execute(
                            "INSERT INTO chunks_fts (rowid, title, path, text) VALUES (?, ?, ?, ?)",
                            (cur.lastrowid, c.title, rel, c.text),
                        )
                    conn.execute("INSERT INTO files VALUES (?, ?, ?)", (repo.name, rel, digest))
                report["updated" if key in known else "added"].append(f"{repo.name}:{rel}")
        # Files gone from disk, or from repos dropped from the config, leave the index.
        for key in sorted(set(known) - seen):
            with conn:
                _delete_file(conn, *key)
            report["removed"].append(f"{key[0]}:{key[1]}")
        report["chunks"] = conn.execute("SELECT count(*) FROM chunks").fetchone()[0]
        report["files"] = conn.execute("SELECT count(*) FROM files").fetchone()[0]
    return report


# --- search --------------------------------------------------------------------------------


def fts_query(query: str) -> str:
    """Natural language -> FTS5 OR query over quoted terms (so no FTS syntax gets through)."""
    terms = [t for t in re.findall(r"[a-z0-9]+", query.lower()) if t not in STOPWORDS]
    return " OR ".join(f'"{t}"' for t in dict.fromkeys(terms))


def _repo_filter(repo: str | None) -> tuple[str, tuple]:
    return ("AND c.repo = ?", (repo,)) if repo else ("", ())


def keyword_ranking(conn: sqlite3.Connection, query: str, repo: str | None, n: int) -> list[int]:
    match = fts_query(query)
    if not match:
        return []
    where, args = _repo_filter(repo)
    rows = conn.execute(
        # bm25 weights: title 4x, path 2x, body 1x. Lower bm25 = better.
        f"SELECT c.id FROM chunks_fts JOIN chunks c ON c.id = chunks_fts.rowid "
        f"WHERE chunks_fts MATCH ? {where} ORDER BY bm25(chunks_fts, 4.0, 2.0, 1.0) LIMIT ?",
        (match, *args, n),
    )
    return [r[0] for r in rows]


def vector_ranking(
    conn: sqlite3.Connection, query: str, repo: str | None, n: int, embedder: Embedder
) -> list[int]:
    where, args = _repo_filter(repo)
    rows = conn.execute(
        f"SELECT c.id, c.embedding FROM chunks c WHERE 1=1 {where}", args
    ).fetchall()
    if not rows:
        return []
    ids = np.array([r[0] for r in rows])
    matrix = np.stack([np.frombuffer(r[1], dtype=np.float32) for r in rows])
    scores = matrix @ embedder.embed_query(query)  # vectors are normalized: dot = cosine
    return ids[np.argsort(-scores)[:n]].tolist()


def rrf(rankings: list[list[int]], k: int = RRF_K) -> list[int]:
    """Reciprocal Rank Fusion: score = sum of 1 / (k + rank) over the rankings."""
    scores: dict[int, float] = {}
    for ranking in rankings:
        for rank, chunk_id in enumerate(ranking, 1):
            scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (k + rank)
    return sorted(scores, key=lambda i: -scores[i])


def search(
    db_path: Path,
    query: str,
    embedder: Embedder,
    mode: str = "hybrid",
    k: int = 5,
    repo: str | None = None,
) -> dict:
    if mode not in MODES:
        raise KnowledgeError(f"invalid mode {mode!r}; valid: {', '.join(MODES)}")
    if not query.strip():
        raise KnowledgeError("query is empty")
    k = max(1, min(k, MAX_K))
    with connect(db_path, read_only=True) as conn:
        repos = [r[0] for r in conn.execute("SELECT DISTINCT repo FROM files ORDER BY repo")]
        if repo and repo not in repos:
            raise KnowledgeError(f"unknown repo {repo!r}; indexed: {', '.join(repos) or 'none'}")
        kw = keyword_ranking(conn, query, repo, CANDIDATES) if mode != "vector" else []
        vec = vector_ranking(conn, query, repo, CANDIDATES, embedder) if mode != "keyword" else []
        ranked = {"keyword": kw, "vector": vec, "hybrid": rrf([kw, vec])}[mode][:k]
        rows = {
            r[0]: r
            for r in conn.execute(
                f"SELECT id, repo, path, start_line, end_line, kind, title, text FROM chunks "
                f"WHERE id IN ({','.join('?' * len(ranked))})",
                ranked,
            )
        }
    results = []
    for rank, chunk_id in enumerate(ranked, 1):
        _, rp, path, start, end, kind, title, text = rows[chunk_id]
        results.append(
            {
                "rank": rank,
                "source": f"{rp}:{path}:{start}-{end}",
                "repo": rp,
                "path": path,
                "start_line": start,
                "end_line": end,
                "kind": kind,
                "title": title,
                "text": text[:SNIPPET_CHARS],
                "text_truncated": len(text) > SNIPPET_CHARS,
                "keyword_rank": kw.index(chunk_id) + 1 if chunk_id in kw else None,
                "vector_rank": vec.index(chunk_id) + 1 if chunk_id in vec else None,
            }
        )
    return {"query": query, "mode": mode, "results": results}


def read_file(
    db_path: Path,
    repos: list[Repo],
    repo: str,
    path: str,
    start_line: int = 1,
    end_line: int | None = None,
) -> dict:
    """Numbered lines of an indexed file. Only indexed files can be read (no traversal, no
    excluded files such as secrets)."""
    roots = {r.name: r.root for r in repos}
    if repo not in roots:
        raise KnowledgeError(f"unknown repo {repo!r}; valid: {', '.join(roots)}")
    path = path.strip().removeprefix("./")
    with connect(db_path, read_only=True) as conn:
        found = conn.execute("SELECT 1 FROM files WHERE repo=? AND path=?", (repo, path)).fetchone()
    if not found:
        raise KnowledgeError(
            f"{repo}:{path} is not an indexed file; use search to find paths "
            "(paths are relative to the repo root, e.g. netlab/power.py)"
        )
    lines = (roots[repo] / path).read_text(errors="replace").splitlines()
    start = max(1, start_line)
    end = min(len(lines), end_line if end_line is not None else start + MAX_READ_LINES - 1)
    end = min(end, start + MAX_READ_LINES - 1)
    if start > len(lines):
        raise KnowledgeError(f"{path} has only {len(lines)} lines")
    return {
        "source": f"{repo}:{path}:{start}-{end}",
        "total_lines": len(lines),
        "lines": [f"{n}: {lines[n - 1]}" for n in range(start, end + 1)],
        "truncated": end < len(lines) and (end_line is None or end_line > end),
    }


def repo_stats(db_path: Path) -> dict:
    with connect(db_path, read_only=True) as conn:
        rows = conn.execute(
            "SELECT f.repo, count(DISTINCT f.path), "
            "(SELECT count(*) FROM chunks c WHERE c.repo = f.repo) FROM files f GROUP BY f.repo"
        ).fetchall()
        model = conn.execute("SELECT value FROM meta WHERE key='embed_model'").fetchone()
    return {
        "repos": [{"repo": r, "files": f, "chunks": c} for r, f, c in rows],
        "embed_model": model[0] if model else None,
    }
