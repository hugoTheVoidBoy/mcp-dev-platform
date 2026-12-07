"""Retrieval eval as a regression guard, with the real embedding model (downloaded once)."""

import tempfile
from pathlib import Path

import pytest
import yaml

from evals.run_eval import QUESTIONS, evaluate
from servers.knowledge import index as ix
from servers.knowledge.embed import FastEmbedder

NETLAB = Path(__file__).resolve().parents[1] / "samples" / "netlab"


@pytest.fixture(scope="module")
def report() -> dict:
    questions = yaml.safe_load(QUESTIONS.read_text())["questions"]
    embedder = FastEmbedder()
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "knowledge.db"
        ix.build_index(db, [ix.Repo("netlab", NETLAB)], embedder)
        return evaluate(db, embedder, questions)


@pytest.mark.parametrize("mode", ix.MODES)
def test_recall_floor(report: dict, mode: str) -> None:
    # Floors a bit under today's scores (evals/results.md): catch regressions, not noise.
    assert report[mode]["all"]["recall@5"] >= 0.85
    assert report[mode]["all"]["mrr"] >= 0.75
