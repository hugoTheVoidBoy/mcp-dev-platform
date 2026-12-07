"""Unit tests: CI results parsing and classification, on freshly generated data."""

import re
from pathlib import Path

import pytest

from scripts import make_data as md
from servers.ci_triage import results as r


@pytest.fixture(scope="module")
def runs(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("data")
    md.generate(out, seed=7)
    return out / "ci_runs"


def test_list_runs(runs: Path) -> None:
    listed = r.list_runs(runs)["runs"]
    assert [x["run_id"] for x in listed] == [f"run_{i:03d}" for i in range(1, md.N_CI_RUNS + 1)]
    assert md.REGRESSION_TEST in listed[md.REGRESSION_FROM_RUN - 1]["failed"]
    assert listed[0]["failed"] == []


def test_failed_tests_point_at_code(runs: Path) -> None:
    res = r.get_failed_tests(runs, "run_006")
    assert res["source"] == "ci_runs/run_006/junit.xml"
    assert res["message"].startswith("power: use flat output threshold")
    [failed] = res["failed"]
    assert failed["name"] == md.REGRESSION_TEST
    assert failed["failure_type"] == "netlab.power.PowerBelowThreshold"
    assert {"file": "netlab/power.py", "line": 49, "function": "check_output_power"} in failed[
        "code_locations"
    ]


def test_regression_names_suspect_commit(runs: Path) -> None:
    h = r.get_test_history(runs, md.REGRESSION_TEST)
    assert h["classification"] == "regression"
    assert h["first_failing_run"]["run_id"] == "run_006"
    assert "flat output threshold" in h["first_failing_run"]["message"]
    assert h["last_passing_run"]["run_id"] == "run_005"


def test_flaky_test(runs: Path) -> None:
    h = r.get_test_history(runs, f"tests/test_link.py::{md.FLAKY_TEST}")
    assert h["classification"] == "flaky"
    assert h["failed_runs"] == [f"run_{i:03d}" for i in sorted(md.FLAKY_RUNS)]
    assert "first_failing_run" not in h


def test_stable_test(runs: Path) -> None:
    assert r.get_test_history(runs, "test_parse_config")["classification"] == "stable"


@pytest.mark.parametrize(
    ("statuses", "kind"),
    [
        (["passed", "passed"], "stable"),
        (["failed", "failed"], "always_failing"),
        (["passed", "failed", "failed"], "regression"),
        (["passed", "passed", "failed"], "new_failure"),
        (["passed", "failed", "passed"], "flaky"),
        (["passed", "not_run", "failed", "failed"], "regression"),
    ],
)
def test_classify(statuses: list[str], kind: str) -> None:
    assert r.classify(statuses) == kind


def test_run_log_for_one_test(runs: Path) -> None:
    log = r.get_run_log(runs, "run_002", test_name=md.FLAKY_TEST, context=0)
    assert re.search(rf"::{md.FLAKY_TEST} FAILED \(\d+\.\d+s\)$", log["lines"][0])
    assert any("LinkTimeout" in line for line in log["lines"])
    [source] = log["sources"]
    assert source.startswith("ci_runs/run_002/console.log:")


def test_run_log_is_verbatim(runs: Path) -> None:
    # Redaction is the gateway's job (phase 5); this server returns the log as written.
    log = r.get_run_log(runs, f"run_{md.SECRET_RUN:03d}", level="DEBUG")
    assert any("LAB_API_TOKEN=tok_" in line for line in log["lines"])


def test_run_log_cap(runs: Path) -> None:
    log = r.get_run_log(runs, "run_001", max_lines=3)
    assert len(log["lines"]) == 3 and log["truncated"]
    assert log["sources"] == ["ci_runs/run_001/console.log:1-3"]


@pytest.mark.parametrize(
    ("call", "msg"),
    [
        (lambda d: r.get_failed_tests(d, "run_999"), "valid: run_001..run_010"),
        (lambda d: r.get_failed_tests(d, "../etc"), "invalid run_id"),
        (lambda d: r.get_test_history(d, "test_nope"), "known tests:"),
        (lambda d: r.get_run_log(d, "run_001", level="LOUD"), "invalid level"),
        (lambda d: r.get_run_log(d, "run_001", test_name="test_nope"), "does not appear"),
    ],
)
def test_errors(runs: Path, call, msg: str) -> None:
    with pytest.raises(r.CiError, match=msg):
        call(runs)
