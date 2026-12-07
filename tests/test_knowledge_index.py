"""Unit tests: chunking, incremental indexing, search modes and safe file reads."""

import shutil
from pathlib import Path

import pytest

from servers.knowledge import index as ix
from servers.knowledge.chunking import chunk_markdown, chunk_python
from tests.fake_embedder import HashEmbedder

NETLAB = Path(__file__).resolve().parents[1] / "samples" / "netlab"
DOT_ENV = "." + "env"


@pytest.fixture
def repo(tmp_path: Path) -> ix.Repo:
    root = tmp_path / "netlab"
    shutil.copytree(NETLAB, root, ignore=shutil.ignore_patterns("__pycache__"))
    return ix.Repo("netlab", root)


@pytest.fixture
def db(tmp_path: Path, repo: ix.Repo) -> Path:
    path = tmp_path / "knowledge.db"
    ix.build_index(path, [repo], HashEmbedder())
    return path


def test_python_chunks_per_function() -> None:
    src = (NETLAB / "netlab" / "power.py").read_text()
    chunks = {c.title.split("(")[0]: c for c in chunk_python("netlab/power.py", src)}
    check = chunks["def check_output_power"]
    assert (check.start, check.end, check.kind) == (45, 51, "function")
    module = chunks["module netlab/power.py"]
    assert "MIN_OUTPUT_DBM = 13.0" in module.text  # constants stay findable


def test_long_class_split_into_methods() -> None:
    body = "\n".join(f"        x{i} = {i}" for i in range(90))
    src = f"class Big:\n    def a(self):\n{body}\n\n    @staticmethod\n    def b():\n        pass\n"
    kinds = [(c.kind, c.title) for c in chunk_python("big.py", src)]
    assert ("method", "Big.a(self)") in kinds and ("method", "Big.b()") in kinds


def test_markdown_chunks_per_heading() -> None:
    chunks = chunk_markdown("docs/power.md", (NETLAB / "docs" / "power.md").read_text())
    titles = [c.title for c in chunks]
    assert "Output power > Temperature compensation" in titles
    temp = chunks[titles.index("Output power > Temperature compensation")]
    assert "threshold_at(72.5)" in temp.text


def test_incremental_reindex(db: Path, repo: ix.Repo) -> None:
    again = ix.build_index(db, [repo], HashEmbedder())
    assert again["added"] == again["updated"] == again["removed"] == []
    (repo.root / "docs" / "power.md").write_text("# Output power\n\nChanged.\n")
    (repo.root / "docs" / "bench.md").unlink()
    report = ix.build_index(db, [repo], HashEmbedder())
    assert report["updated"] == ["netlab:docs/power.md"]
    assert report["removed"] == ["netlab:docs/bench.md"]


def test_new_model_rebuilds(db: Path, repo: ix.Repo) -> None:
    other = HashEmbedder()
    other.name = "another-model"
    files = ix.repo_stats(db)["repos"][0]["files"]
    assert len(ix.build_index(db, [repo], other)["added"]) == files


def test_secrets_and_hidden_files_not_indexed(repo: ix.Repo) -> None:
    (repo.root / DOT_ENV).write_text("TOKEN=x\n")
    (repo.root / "secrets.yaml").write_text("token: x\n")
    (repo.root / ".git").mkdir()
    (repo.root / ".git" / "config.toml").write_text("x = 1\n")
    paths = [p for p, _ in ix.iter_files(repo)]
    assert "netlab/power.py" in paths
    assert not {DOT_ENV, "secrets.yaml", ".git/config.toml"} & set(paths)


def test_keyword_search_finds_function(db: Path) -> None:
    res = ix.search(db, "check_output_power", HashEmbedder(), mode="keyword", k=3)
    assert res["results"][0]["source"] == "netlab:netlab/power.py:45-51"


@pytest.mark.parametrize("mode", ix.MODES)
def test_search_modes_return_sources(db: Path, mode: str) -> None:
    res = ix.search(db, "heat soak output power", HashEmbedder(), mode=mode, k=4)
    assert 1 <= len(res["results"]) <= 4
    first = res["results"][0]
    assert first["source"] == f"netlab:{first['path']}:{first['start_line']}-{first['end_line']}"


def test_fts_syntax_is_neutralised(db: Path) -> None:
    for q in ['power" OR *', "NEAR(a b)", "-- ; drop table chunks", "???"]:
        ix.search(db, q, HashEmbedder(), mode="keyword")  # must not raise an FTS syntax error


def test_rrf_prefers_agreement() -> None:
    assert ix.rrf([[1, 2, 3], [2, 3, 1]])[0] == 2
    assert ix.rrf([[1], []]) == [1]


def test_read_file(db: Path, repo: ix.Repo) -> None:
    res = ix.read_file(db, [repo], "netlab", "netlab/power.py", 45, 51)
    assert res["source"] == "netlab:netlab/power.py:45-51"
    assert res["lines"][4] == "49:         raise PowerBelowThreshold("


@pytest.mark.parametrize(
    ("args", "msg"),
    [
        (("netlab", "../../etc/passwd"), "not an indexed file"),
        (("netlab", "/etc/passwd"), "not an indexed file"),
        (("netlab", DOT_ENV), "not an indexed file"),
        (("other", "netlab/power.py"), "unknown repo"),
    ],
)
def test_read_file_refuses(db: Path, repo: ix.Repo, args: tuple, msg: str) -> None:
    (repo.root / DOT_ENV).write_text("TOKEN=x\n")
    with pytest.raises(ix.KnowledgeError, match=msg):
        ix.read_file(db, [repo], *args)


def test_search_errors(db: Path, tmp_path: Path) -> None:
    with pytest.raises(ix.KnowledgeError, match="invalid mode"):
        ix.search(db, "x", HashEmbedder(), mode="magic")
    with pytest.raises(ix.KnowledgeError, match="unknown repo 'nope'; indexed: netlab"):
        ix.search(db, "x", HashEmbedder(), repo="nope")
    with pytest.raises(ix.KnowledgeError, match="reindex"):
        ix.search(tmp_path / "missing.db", "x", HashEmbedder())
