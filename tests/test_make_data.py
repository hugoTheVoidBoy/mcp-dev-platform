import csv
import re
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from scripts import make_data as md


@pytest.fixture(scope="module")
def data(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("data")
    md.generate(out, seed=7)
    return out


def failed_tests(run_dir: Path) -> dict[str, str]:
    root = ET.parse(run_dir / "junit.xml").getroot()
    return {
        case.get("name"): case.find("failure").text
        for case in root.iter("testcase")
        if case.find("failure") is not None
    }


def read_csv(path: Path) -> tuple[list[str], list[list[str]]]:
    with open(path, newline="") as f:
        header, *rows = list(csv.reader(f))
    return header, rows


def test_ci_runs_created(data: Path) -> None:
    runs = sorted((data / "ci_runs").iterdir())
    assert len(runs) == md.N_CI_RUNS
    for run in runs:
        assert {p.name for p in run.iterdir()} == {"junit.xml", "console.log", "run.json"}


def test_junit_matches_sample_suite(data: Path) -> None:
    root = ET.parse(data / "ci_runs" / "run_001" / "junit.xml").getroot()
    names = {case.get("name") for case in root.iter("testcase")}
    assert names == {t.name for t in md.discover_tests()}
    assert {md.REGRESSION_TEST, md.FLAKY_TEST} <= names


def test_regression_from_run_6(data: Path) -> None:
    for run in range(1, md.N_CI_RUNS + 1):
        failed = failed_tests(data / "ci_runs" / f"run_{run:03d}")
        assert (md.REGRESSION_TEST in failed) == (run >= md.REGRESSION_FROM_RUN)


def test_flaky_test(data: Path) -> None:
    for run in range(1, md.N_CI_RUNS + 1):
        failed = failed_tests(data / "ci_runs" / f"run_{run:03d}")
        assert (md.FLAKY_TEST in failed) == (run in md.FLAKY_RUNS)


def test_tracebacks_point_at_real_code(data: Path) -> None:
    trace = failed_tests(data / "ci_runs" / "run_006")[md.REGRESSION_TEST]
    line = int(re.search(r"netlab/power\.py:(\d+)", trace).group(1))
    source = (md.NETLAB / "netlab" / "power.py").read_text().splitlines()
    assert "raise PowerBelowThreshold(" in source[line - 1]


def test_secret_only_in_run_8(data: Path) -> None:
    for run in range(1, md.N_CI_RUNS + 1):
        log = (data / "ci_runs" / f"run_{run:03d}" / "console.log").read_text()
        assert ("LAB_API_TOKEN=" in log) == (run == md.SECRET_RUN)


def test_lab_header_versions(data: Path) -> None:
    for run in range(1, md.N_LAB_RUNS + 1):
        header, _ = read_csv(data / "lab_inbox" / f"lab_{run:03d}_power.csv")
        expected = md.HEADERS["v1" if run % 2 else "v2"]["power"]
        assert header == expected


def test_hot_run_drops_power_above_70c(data: Path) -> None:
    for run in range(1, md.N_LAB_RUNS + 1):
        _, power = read_csv(data / "lab_inbox" / f"lab_{run:03d}_power.csv")
        _, temp = read_csv(data / "lab_inbox" / f"lab_{run:03d}_temp.csv")
        temps = [float(r[1]) for r in temp]
        if run != md.HOT_LAB_RUN:
            assert max(temps) < 70
            continue
        # Hot samples sit well below the expected 0.05 dB/C drift.
        hot = [(float(p[2]), t) for p, t in zip(power, temps, strict=True) if t > 72]
        assert hot
        for pout, t in hot:
            assert md.healthy_output_dbm(t) - pout > 0.8


def test_ci_failure_matches_code_and_lab_physics(data: Path) -> None:
    trace = failed_tests(data / "ci_runs" / "run_006")[md.REGRESSION_TEST]
    output, limit = map(float, re.search(r"power ([\d.]+) dBm below ([\d.]+) dBm", trace).groups())
    assert limit == md.sample_constant("netlab/power.py", "MIN_OUTPUT_DBM")
    assert output == pytest.approx(md.healthy_output_dbm(md.HEAT_SOAK_C), abs=0.15)


def test_mw_run_out_of_dbm_range(data: Path) -> None:
    for run in range(1, md.N_LAB_RUNS + 1):
        _, power = read_csv(data / "lab_inbox" / f"lab_{run:03d}_power.csv")
        max_pout = max(float(r[2]) for r in power)
        assert (max_pout > 20) == (run == md.MW_LAB_RUN)


def test_deterministic(tmp_path: Path) -> None:
    md.generate(tmp_path / "a", seed=7)
    md.generate(tmp_path / "b", seed=7)
    files_a = sorted(p.relative_to(tmp_path / "a") for p in (tmp_path / "a").rglob("*.*"))
    files_b = sorted(p.relative_to(tmp_path / "b") for p in (tmp_path / "b").rglob("*.*"))
    assert files_a == files_b
    for rel in files_a:
        assert (tmp_path / "a" / rel).read_bytes() == (tmp_path / "b" / rel).read_bytes()
