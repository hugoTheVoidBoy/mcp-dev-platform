"""Unit tests for the lab pipeline against generated data (no MCP)."""

import shutil
from pathlib import Path

import pytest

from scripts import make_data as md
from servers.test_data import pipeline as p

HEADER_MAP = Path(p.__file__).with_name("header_map.yaml")


@pytest.fixture(scope="module")
def hmap() -> p.HeaderMap:
    return p.HeaderMap.load(HEADER_MAP)


@pytest.fixture(scope="module")
def loaded(tmp_path_factory: pytest.TempPathFactory, hmap: p.HeaderMap) -> tuple[Path, dict]:
    out = tmp_path_factory.mktemp("data")
    md.generate(out, seed=7)
    db = out / "testdata.db"
    report = p.ingest_inbox(out / "lab_inbox", db, hmap).as_dict()
    return db, report


def lab(n: int) -> str:
    return f"lab_{n:03d}"


def test_loads_good_runs_and_rejects_mw_run(loaded: tuple[Path, dict]) -> None:
    _, report = loaded
    expected = [lab(n) for n in range(1, md.N_LAB_RUNS + 1) if n != md.MW_LAB_RUN]
    assert report["loaded"] == expected
    assert list(report["rejected"]) == [lab(md.MW_LAB_RUN)]
    assert "mW" in report["rejected"][lab(md.MW_LAB_RUN)]


def test_hot_run_is_loaded_not_rejected(loaded: tuple[Path, dict]) -> None:
    """A real hardware failure is a result to report, not bad data."""
    _, report = loaded
    assert lab(md.HOT_LAB_RUN) in report["loaded"]


def test_both_header_versions_map_to_same_schema(loaded: tuple[Path, dict]) -> None:
    db, _ = loaded
    runs = {r["run_id"]: r for r in p.list_runs(db)["runs"]}
    assert runs[lab(1)]["protocol"] == "v1"
    assert runs[lab(2)]["protocol"] == "v2"
    for run_id in (lab(1), lab(2)):
        rows = p.query_metrics(db, run_id, limit=500)["rows"]
        assert len(rows) == md.LAB_SAMPLES
        assert set(rows[0]) == {"t_s", "input_power_dbm", "output_power_dbm", "temp_c"}
        assert [r["t_s"] for r in rows] == sorted(r["t_s"] for r in rows)
        assert rows[0]["t_s"] == 0.0


def test_reingest_skips_unchanged_runs(tmp_path: Path, hmap: p.HeaderMap) -> None:
    md.generate(tmp_path, seed=7)
    db = tmp_path / "t.db"
    p.ingest_inbox(tmp_path / "lab_inbox", db, hmap)
    second = p.ingest_inbox(tmp_path / "lab_inbox", db, hmap).as_dict()
    assert second["loaded"] == [] and second["rejected"] == {}
    assert len(second["skipped"]) == md.N_LAB_RUNS


def test_unknown_header_is_rejected(tmp_path: Path, hmap: p.HeaderMap) -> None:
    md.generate(tmp_path, seed=7)
    inbox = tmp_path / "lab_inbox"
    power = inbox / "lab_001_power.csv"
    lines = power.read_text().splitlines()
    power.write_text("\n".join(["Time,P_in,P_out", *lines[1:]]) + "\n")
    report = p.ingest_inbox(inbox, tmp_path / "t.db", hmap).as_dict()
    assert "unknown power header" in report["rejected"][lab(1)]


def test_missing_pair_file_is_rejected(tmp_path: Path, hmap: p.HeaderMap) -> None:
    md.generate(tmp_path, seed=7)
    inbox = tmp_path / "lab_inbox"
    (inbox / "lab_002_temp.csv").unlink()
    report = p.ingest_inbox(inbox, tmp_path / "t.db", hmap).as_dict()
    assert report["rejected"][lab(2)] == "missing temp file"


def test_compare_finds_thermal_rollover(loaded: tuple[Path, dict]) -> None:
    db, _ = loaded
    result = p.compare_runs(db, lab(md.HOT_LAB_RUN))
    assert 70.0 <= result["deviation_starts_at_temp_c"] <= 73.0
    assert result["worst_residual_db"] < -1.5
    assert result["baseline_trend"]["slope_db_per_c"] == pytest.approx(
        -md.TEMP_COEFF_DB_PER_C, abs=0.01
    )
    assert "extrapolated" in result["summary"]


@pytest.mark.parametrize("n", [2, 3, 4, 5, 6, 8, 10])
def test_compare_normal_runs_follow_trend(loaded: tuple[Path, dict], n: int) -> None:
    db, _ = loaded
    result = p.compare_runs(db, lab(n))
    assert result["deviation_starts_at_temp_c"] is None
    assert result["worst_residual_db"] > -0.5


def test_query_metrics_filters_and_caps(loaded: tuple[Path, dict]) -> None:
    db, _ = loaded
    result = p.query_metrics(db, lab(md.HOT_LAB_RUN), ["temp_c"], min_temp_c=70, limit=3)
    assert result["columns"] == ["t_s", "temp_c"]
    assert result["row_count"] > 3 and result["truncated"]
    assert len(result["rows"]) == 3
    assert all(r["temp_c"] >= 70 for r in result["rows"])
    assert "lab_007" in result["source"]


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"run_id": "lab_999"}, "unknown run_id lab_999"),
        ({"run_id": "lab_7"}, "must look like lab_007"),
        ({"run_id": "lab_009"}, "unknown run_id lab_009"),
        ({"run_id": "lab_001", "columns": ["voltage"]}, "unknown columns"),
        ({"run_id": "lab_001; DROP TABLE runs"}, "must look like lab_007"),
    ],
)
def test_query_metrics_errors(loaded: tuple[Path, dict], kwargs: dict, message: str) -> None:
    db, _ = loaded
    with pytest.raises(p.PipelineError, match=message):
        p.query_metrics(db, **kwargs)


def test_queries_before_ingest_explain_what_to_do(tmp_path: Path) -> None:
    with pytest.raises(p.PipelineError, match="run ingest_inbox first"):
        p.list_runs(tmp_path / "none.db")


def test_read_only_connection_cannot_write(loaded: tuple[Path, dict], tmp_path: Path) -> None:
    db = tmp_path / "copy.db"
    shutil.copy(loaded[0], db)
    with p.connect(db, read_only=True) as conn, pytest.raises(Exception, match="readonly"):
        conn.execute("DELETE FROM runs")
