"""Generate synthetic CI runs and lab measurements.

Usage: python scripts/make_data.py [--out data] [--seed 7]

CI runs are results of running the samples/netlab test suite: test names, files and line
numbers are read from the real sample code, so tracebacks point at code that exists.
Everything is synthetic. Planted problems are listed in docs/PLAN.md (phase 1).
"""

from __future__ import annotations

import argparse
import ast
import csv
import json
import random
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parent.parent
NETLAB = ROOT / "samples" / "netlab"


def sample_constant(rel_path: str, name: str) -> float:
    """Read a module-level constant from the sample code, so data and code cannot drift."""
    for node in ast.parse((NETLAB / rel_path).read_text()).body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == name for t in node.targets
        ):
            return ast.literal_eval(node.value)
    raise ValueError(f"{name} not found in {rel_path}")


# Physics shared by CI runs and lab runs
MIN_OUTPUT_DBM = sample_constant("netlab/power.py", "MIN_OUTPUT_DBM")
TEMP_COEFF_DB_PER_C = sample_constant("netlab/power.py", "TEMP_COEFF_DB_PER_C")
NOMINAL_OUTPUT_DBM = 14.5  # healthy port output at 25 C


def healthy_output_dbm(temp_c: float) -> float:
    """Expected output power of a healthy port at a given temperature."""
    return NOMINAL_OUTPUT_DBM - TEMP_COEFF_DB_PER_C * max(0.0, temp_c - 25.0)


# CI runs
N_CI_RUNS = 10
REGRESSION_FROM_RUN = 6
REGRESSION_TEST = "test_output_power_threshold"
FLAKY_RUNS = frozenset({2, 5, 9})
FLAKY_TEST = "test_link_stable"
SECRET_RUN = 8
HEAT_SOAK_C = 72.5
CI_START = datetime(2026, 11, 23, 2, 0, tzinfo=UTC)
COMMIT_MESSAGES = [
    "config: allow comments at end of line",
    "link: poll every 0.5 s while settling",
    "docs: describe heat-soak screening",
    "power: add link_margin_db helper",
    "ci: run bench tests nightly",
    "power: use flat output threshold for stricter screening",  # run 6: the regression
    "config: validate port speed values",
    "bench: log connection details for debugging",  # run 8: leaks a token in the log
    "docs: fix typo in bench guide",
    "link: raise LinkTimeout with last swing",
]

# Lab runs
N_LAB_RUNS = 10
HOT_LAB_RUN = 7
MW_LAB_RUN = 9
LAB_SAMPLES = 60
LAB_START = datetime(2026, 11, 24, 10, 0)
HEADERS = {
    "v1": {"power": ["Timestamp", "Pin_dBm", "Pout_dBm"], "temp": ["Timestamp", "Temp_C"]},
    "v2": {
        "power": ["Time (s)", "Input Power (dBm)", "Output Power (dBm)"],
        "temp": ["Time (s)", "Temperature (C)"],
    },
}


@dataclass(frozen=True)
class SampleTest:
    file: str  # relative to samples/netlab, e.g. "tests/test_power.py"
    name: str
    line: int

    @property
    def classname(self) -> str:
        return self.file.removesuffix(".py").replace("/", ".")


def discover_tests() -> list[SampleTest]:
    """Read test functions from the sample code, so runs match the real suite."""
    tests = []
    for path in sorted((NETLAB / "tests").glob("test_*.py")):
        rel = path.relative_to(NETLAB).as_posix()
        for node in ast.parse(path.read_text()).body:
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
                tests.append(SampleTest(rel, node.name, node.lineno))
    return tests


def frame(rel_path: str, func: str, snippet: str) -> str:
    """One traceback frame, using the real line number and source line."""
    lines = (NETLAB / rel_path).read_text().splitlines()
    for number, text in enumerate(lines, start=1):
        if snippet in text:
            return f"{rel_path}:{number}: in {func}\n    {text.strip()}"
    raise ValueError(f"{snippet!r} not found in {rel_path}")


def regression_failure(rng: random.Random) -> tuple[str, str, str]:
    output = round(healthy_output_dbm(HEAT_SOAK_C) + rng.uniform(-0.1, 0.1), 2)
    message = f"output power {output:.2f} dBm below {MIN_OUTPUT_DBM:.2f} dBm at {HEAT_SOAK_C:.1f} C"
    kind = "netlab.power.PowerBelowThreshold"
    trace = "\n".join(
        [
            frame("tests/test_power.py", REGRESSION_TEST, "check_output_power(reading"),
            frame("netlab/power.py", "check_output_power", "raise PowerBelowThreshold("),
            f"E   {kind}: {message}",
        ]
    )
    return kind, message, trace


def flaky_failure(rng: random.Random) -> tuple[str, str, str]:
    swing = rng.uniform(1.3, 2.2)
    message = f"link did not settle within 5.0 s (last swing {swing:.1f} dB)"
    kind = "netlab.link.LinkTimeout"
    trace = "\n".join(
        [
            frame("tests/test_link.py", FLAKY_TEST, "wait_for_link(bench."),
            frame("netlab/link.py", "wait_for_link", "raise LinkTimeout("),
            f"E   {kind}: {message}",
        ]
    )
    return kind, message, trace


def make_ci_run(run: int, tests: list[SampleTest], rng: random.Random, out: Path) -> None:
    run_id = f"run_{run:03d}"
    commit = f"{rng.getrandbits(28):07x}"
    started = CI_START + timedelta(days=run - 1)
    run_dir = out / run_id
    run_dir.mkdir(parents=True)

    suite = ET.Element("testsuite", name="netlab", hostname="bench-03")
    props = ET.SubElement(suite, "properties")
    for key, value in [("run_id", run_id), ("commit", commit), ("branch", "main")]:
        ET.SubElement(props, "property", name=key, value=value)

    clock = started
    log: list[str] = []

    def emit(level: str, text: str) -> None:
        nonlocal clock
        clock += timedelta(milliseconds=rng.randint(50, 400))
        log.append(f"{clock:%Y-%m-%dT%H:%M:%S.%f}"[:-3] + f"Z {level:<5} {text}")

    emit("INFO", f"ci: {run_id} commit {commit} on main: {COMMIT_MESSAGES[run - 1]}")
    emit("INFO", f"ci: collected {len(tests)} tests")
    emit("INFO", f"bench: bench-03 ready, chamber at {HEAT_SOAK_C} C (heat soak)")
    if run == SECRET_RUN:
        emit("DEBUG", f"bench: connecting with LAB_API_TOKEN=tok_{rng.getrandbits(128):032x}")

    failures = 0
    total_time = 0.0
    for test in tests:
        failure = None
        if test.name == REGRESSION_TEST and run >= REGRESSION_FROM_RUN:
            failure = regression_failure(rng)
        elif test.name == FLAKY_TEST and run in FLAKY_RUNS:
            failure = flaky_failure(rng)

        seconds = 5.0 + rng.uniform(0.0, 0.1) if failure and test.name == FLAKY_TEST else None
        seconds = round(seconds or rng.uniform(0.01, 0.9), 3)
        total_time += seconds
        clock += timedelta(seconds=seconds)
        case = ET.SubElement(
            suite,
            "testcase",
            classname=test.classname,
            name=test.name,
            file=test.file,
            line=str(test.line),
            time=f"{seconds:.3f}",
        )
        node_id = f"{test.file}::{test.name}"
        if rng.random() < 0.15:
            emit("WARN", f"bench: fan 2 speed high ({rng.randint(4800, 5600)} rpm)")
        if failure:
            failures += 1
            kind, message, trace = failure
            ET.SubElement(case, "failure", message=message, type=kind).text = trace
            emit("ERROR", f"{node_id} FAILED ({seconds:.2f}s)")
            log.extend(trace.splitlines())
        else:
            emit("INFO", f"{node_id} PASSED ({seconds:.2f}s)")

    passed = len(tests) - failures
    emit("INFO", f"ci: {passed} passed, {failures} failed in {total_time:.2f}s")

    suite.set("tests", str(len(tests)))
    suite.set("failures", str(failures))
    suite.set("time", f"{total_time:.3f}")
    suite.set("timestamp", started.isoformat())
    tree = ET.ElementTree(ET.Element("testsuites"))
    tree.getroot().append(suite)
    ET.indent(tree)
    tree.write(run_dir / "junit.xml", encoding="utf-8", xml_declaration=True)

    (run_dir / "console.log").write_text("\n".join(log) + "\n")
    meta = {
        "run_id": run_id,
        "commit": commit,
        "message": COMMIT_MESSAGES[run - 1],
        "branch": "main",
        "started_at": started.isoformat(),
        "passed": passed,
        "failed": failures,
    }
    (run_dir / "run.json").write_text(json.dumps(meta, indent=2) + "\n")


def make_lab_run(run: int, rng: random.Random, out: Path) -> None:
    version = "v1" if run % 2 else "v2"
    peak = 78.0 if run == HOT_LAB_RUN else rng.uniform(38.0, 45.0)
    start = LAB_START + timedelta(days=run - 1)
    power_rows, temp_rows = [], []
    for i in range(LAB_SAMPLES):
        temp = 25.0 + (peak - 25.0) * i / (LAB_SAMPLES - 1) + rng.gauss(0, 0.2)
        pin = 3.0 + rng.gauss(0, 0.05)
        pout = healthy_output_dbm(temp) + rng.gauss(0, 0.05)
        if temp > 70.0:  # planted: thermal rollover, beyond the expected 0.05 dB/C
            pout -= min(2.0, (temp - 70.0) * 0.5)
        if run == MW_LAB_RUN:  # planted: recorded in mW, header still says dBm
            pin, pout = 10 ** (pin / 10), 10 ** (pout / 10)
        t = (start + timedelta(seconds=i)).isoformat() if version == "v1" else f"{i:.1f}"
        power_rows.append([t, f"{pin:.3f}", f"{pout:.3f}"])
        temp_rows.append([t, f"{temp:.2f}"])

    for kind, rows in [("power", power_rows), ("temp", temp_rows)]:
        with open(out / f"lab_{run:03d}_{kind}.csv", "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(HEADERS[version][kind])
            writer.writerows(rows)


def generate(out: Path, seed: int = 7) -> dict[str, int]:
    """Write ci_runs/ and lab_inbox/ under out, replacing any previous output."""
    rng = random.Random(seed)
    ci_dir, lab_dir = out / "ci_runs", out / "lab_inbox"
    for d in (ci_dir, lab_dir):
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True)

    tests = discover_tests()
    for run in range(1, N_CI_RUNS + 1):
        make_ci_run(run, tests, rng, ci_dir)
    for run in range(1, N_LAB_RUNS + 1):
        make_lab_run(run, rng, lab_dir)
    return {"ci_runs": N_CI_RUNS, "tests_per_run": len(tests), "lab_runs": N_LAB_RUNS}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=ROOT / "data")
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()
    summary = generate(args.out, args.seed)
    print(f"wrote {summary} to {args.out}")


if __name__ == "__main__":
    main()
