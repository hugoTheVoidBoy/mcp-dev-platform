"""Retrieval eval: recall@1, recall@5 and MRR per search mode over evals/questions.yaml.

python evals/run_eval.py            # builds a fresh index of samples/netlab in a temp dir
python evals/run_eval.py --write    # also writes evals/results.md
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from servers.knowledge import index as ix  # noqa: E402
from servers.knowledge.embed import Embedder, FastEmbedder  # noqa: E402

QUESTIONS = Path(__file__).with_name("questions.yaml")
K = 5


def is_hit(result: dict, expect: list[str]) -> bool:
    for e in expect:
        path, line = e.rsplit(":", 1)
        if result["path"] == path and result["start_line"] <= int(line) <= result["end_line"]:
            return True
    return False


def evaluate(db: Path, embedder: Embedder, questions: list[dict]) -> dict[str, dict]:
    """Per mode: recall@1, recall@5, MRR overall and per question type, plus misses."""
    report: dict[str, dict] = {}
    for mode in ix.MODES:
        rows = []
        for q in questions:
            results = ix.search(db, q["q"], embedder, mode=mode, k=K)["results"]
            rank = next((r["rank"] for r in results if is_hit(r, q["expect"])), None)
            rows.append((q, rank))

        def score(subset: list) -> dict:
            n = len(subset) or 1
            return {
                "recall@1": round(sum(r == 1 for _, r in subset) / n, 2),
                f"recall@{K}": round(sum(r is not None for _, r in subset) / n, 2),
                "mrr": round(sum(1 / r for _, r in subset if r) / n, 2),
            }

        report[mode] = {
            "all": score(rows),
            **{t: score([x for x in rows if x[0]["type"] == t]) for t in ("exact", "paraphrase")},
            "misses": [q["q"] for q, r in rows if r is None],
        }
    return report


def to_markdown(report: dict[str, dict], n: int) -> str:
    out = [
        f"# Retrieval eval ({n} questions, samples/netlab)",
        "",
        "| Mode | Questions | recall@1 | recall@5 | MRR |",
        "|---|---|---|---|---|",
    ]
    for mode, r in report.items():
        for part in ("all", "exact", "paraphrase"):
            s = r[part]
            out.append(f"| {mode} | {part} | {s['recall@1']} | {s[f'recall@{K}']} | {s['mrr']} |")
    out.append("")
    for mode, r in report.items():
        out.append(f"Misses ({mode}): " + ("; ".join(r["misses"]) or "none"))
        out.append("")
    return "\n".join(out)


def main() -> None:
    questions = yaml.safe_load(QUESTIONS.read_text())["questions"]
    embedder = FastEmbedder()
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "knowledge.db"
        ix.build_index(db, [ix.Repo("netlab", ROOT / "samples" / "netlab")], embedder)
        report = evaluate(db, embedder, questions)
    md = to_markdown(report, len(questions))
    print(md)
    if "--write" in sys.argv:
        (Path(__file__).with_name("results.md")).write_text(md)


if __name__ == "__main__":
    main()
