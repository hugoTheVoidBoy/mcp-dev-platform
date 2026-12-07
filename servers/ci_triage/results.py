"""CI results: parse JUnit XML, run metadata and console logs. No MCP code here.

Each run is a folder: <runs_dir>/run_006/{junit.xml, console.log, run.json}. The files are the
source of truth and are small, so they are parsed on every call: no database, no cache.
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

RUN_ID_RE = re.compile(r"^run_\d{3}$")
# "netlab/power.py:49: in check_output_power" (pytest's short traceback format)
FRAME_RE = re.compile(r"^(?P<file>[\w./-]+\.py):(?P<line>\d+): in (?P<function>\w+)")
# "2026-11-24T02:00:08.082Z ERROR tests/test_link.py::test_link_stable FAILED (5.04s)"
LOG_LINE_RE = re.compile(r"^\d{4}-\d\d-\d\dT\S+Z (?P<level>DEBUG|INFO|WARN|ERROR)\s")
LEVELS = ["DEBUG", "INFO", "WARN", "ERROR"]
MAX_LOG_LINES = 500


class CiError(Exception):
    """An expected error whose message the caller (and the model) should see."""


@dataclass
class CaseResult:
    name: str
    classname: str
    file: str
    line: int
    time_s: float
    status: str  # passed | failed | skipped
    failure_type: str = ""
    failure_message: str = ""
    traceback: str = ""


@dataclass
class Run:
    run_id: str
    repo: str
    commit: str
    message: str
    branch: str
    started_at: str
    tests: list[CaseResult] = field(default_factory=list)

    @property
    def failed(self) -> list[CaseResult]:
        return [t for t in self.tests if t.status == "failed"]


# --- loading -------------------------------------------------------------------------------


def _run_ids(runs_dir: Path) -> list[str]:
    if not runs_dir.is_dir():
        raise CiError(f"no CI results found at {runs_dir}")
    return sorted(p.name for p in runs_dir.iterdir() if RUN_ID_RE.match(p.name))


def _check_run(runs_dir: Path, run_id: str) -> Path:
    if not RUN_ID_RE.match(run_id):
        raise CiError(f"invalid run_id {run_id!r}; expected a form like run_006")
    path = runs_dir / run_id
    if not path.is_dir():
        known = _run_ids(runs_dir)
        valid = f"{known[0]}..{known[-1]}" if known else "none"
        raise CiError(f"unknown run_id {run_id}; valid: {valid}")
    return path


def _parse_case(el: ET.Element) -> CaseResult:
    case = CaseResult(
        name=el.get("name", ""),
        classname=el.get("classname", ""),
        file=el.get("file", ""),
        line=int(el.get("line", 0)),
        time_s=float(el.get("time", 0)),
        status="passed",
    )
    problem = el.find("failure")
    if problem is None:
        problem = el.find("error")
    if problem is not None:
        case.status = "failed"
        case.failure_type = problem.get("type", "")
        case.failure_message = problem.get("message", "")
        case.traceback = (problem.text or "").strip()
    elif el.find("skipped") is not None:
        case.status = "skipped"
    return case


def load_run(runs_dir: Path, run_id: str) -> Run:
    path = _check_run(runs_dir, run_id)
    meta = json.loads((path / "run.json").read_text())
    root = ET.parse(path / "junit.xml").getroot()
    suites = [root] if root.tag == "testsuite" else root.findall("testsuite")
    run = Run(
        run_id=run_id,
        repo=suites[0].get("name", "") if suites else "",
        commit=meta.get("commit", ""),
        message=meta.get("message", ""),
        branch=meta.get("branch", ""),
        started_at=meta.get("started_at", ""),
    )
    for suite in suites:
        run.tests.extend(_parse_case(el) for el in suite.iter("testcase"))
    return run


def load_runs(runs_dir: Path) -> list[Run]:
    runs = [load_run(runs_dir, r) for r in _run_ids(runs_dir)]
    return sorted(runs, key=lambda r: (r.started_at, r.run_id))


def code_locations(traceback: str) -> list[dict]:
    """Frames of a pytest traceback, innermost last, as paths relative to the tested repo."""
    return [
        {"file": m["file"], "line": int(m["line"]), "function": m["function"]}
        for m in map(FRAME_RE.match, traceback.splitlines())
        if m
    ]


def _commit(run: Run) -> dict:
    return {"run_id": run.run_id, "commit": run.commit, "message": run.message}


# --- tools ---------------------------------------------------------------------------------


def list_runs(runs_dir: Path) -> dict:
    runs = load_runs(runs_dir)
    return {
        "runs": [
            {
                "run_id": r.run_id,
                "started_at": r.started_at,
                "commit": r.commit,
                "message": r.message,
                "branch": r.branch,
                "passed": sum(t.status == "passed" for t in r.tests),
                "failed": [t.name for t in r.failed],
            }
            for r in runs
        ],
        "source": "ci_runs/*/run.json, ci_runs/*/junit.xml",
    }


def get_failed_tests(runs_dir: Path, run_id: str) -> dict:
    run = load_run(runs_dir, run_id)
    return {
        "run_id": run.run_id,
        "repo": run.repo,
        "commit": run.commit,
        "message": run.message,
        "total": len(run.tests),
        "failed": [
            {
                "name": t.name,
                "test": f"{t.file}:{t.line}",
                "failure_type": t.failure_type,
                "failure_message": t.failure_message,
                "traceback": t.traceback,
                "code_locations": code_locations(t.traceback),
            }
            for t in run.failed
        ],
        "source": f"ci_runs/{run.run_id}/junit.xml",
    }


def classify(statuses: list[str]) -> str:
    """Classify a test from its per-run results, oldest first ('passed' / 'failed').

    stable: never failed. always_failing: never passed. regression: passed, then failed in
    every run since (two or more). new_failure: only the latest run failed, too early to tell.
    flaky: failed, then passed again later.
    """
    ran = [s for s in statuses if s in ("passed", "failed")]
    if "failed" not in ran:
        return "stable"
    if "passed" not in ran:
        return "always_failing"
    last_pass = max(i for i, s in enumerate(ran) if s == "passed")
    first_fail = ran.index("failed")
    if first_fail > last_pass:
        return "regression" if len(ran) - first_fail >= 2 else "new_failure"
    return "flaky"


def get_test_history(runs_dir: Path, test_name: str) -> dict:
    name = test_name.split("::")[-1].strip()
    runs = load_runs(runs_dir)
    history = []
    for run in runs:
        case = next((t for t in run.tests if t.name == name), None)
        history.append(
            {
                "run_id": run.run_id,
                "commit": run.commit,
                "status": case.status if case else "not_run",
                "failure_message": case.failure_message if case else "",
            }
        )
    if all(h["status"] == "not_run" for h in history):
        known = sorted({t.name for r in runs for t in r.tests})
        raise CiError(f"unknown test {test_name!r}; known tests: {', '.join(known)}")

    statuses = [h["status"] for h in history]
    ran = [h for h in history if h["status"] in ("passed", "failed")]
    failed = [h for h in ran if h["status"] == "failed"]
    kind = classify(statuses)
    result: dict = {
        "test": name,
        "classification": kind,
        "runs": len(ran),
        "failures": len(failed),
        "failure_rate": round(len(failed) / len(ran), 2) if ran else 0.0,
        "failed_runs": [h["run_id"] for h in failed],
        "history": history,
        "source": "ci_runs/*/junit.xml, ci_runs/*/run.json",
    }
    if kind in ("regression", "new_failure"):
        first = next(r for r in runs if r.run_id == failed[0]["run_id"])
        last_good = [h for h in ran if h["status"] == "passed"][-1]
        result["first_failing_run"] = _commit(first)
        result["last_passing_run"] = {"run_id": last_good["run_id"], "commit": last_good["commit"]}
        result["summary"] = (
            f"{name} passed until {last_good['run_id']} and has failed in every run since "
            f"{first.run_id}; suspect commit {first.commit}: {first.message!r}"
        )
    elif kind == "flaky":
        result["summary"] = (
            f"{name} failed {len(failed)} of {len(ran)} runs ({', '.join(result['failed_runs'])}) "
            "and passed in between: flaky, not caused by one commit"
        )
    else:
        result["summary"] = f"{name} is {kind.replace('_', ' ')} across {len(ran)} runs"
    return result


def _ranges(numbers: list[int]) -> list[str]:
    out: list[str] = []
    start = prev = None
    for n in numbers:
        if prev is not None and n == prev + 1:
            prev = n
            continue
        if start is not None:
            out.append(f"{start}-{prev}" if start != prev else f"{start}")
        start = prev = n
    if start is not None:
        out.append(f"{start}-{prev}" if start != prev else f"{start}")
    return out


def get_run_log(
    runs_dir: Path,
    run_id: str,
    test_name: str | None = None,
    level: str | None = None,
    context: int = 3,
    max_lines: int = 200,
) -> dict:
    """Return console log lines verbatim, numbered, with source line ranges to cite.

    test_name: only that test's entries (with its traceback). level: that level and above.
    context: extra lines before and after each match. With no filter, the whole log (capped).
    """
    path = _check_run(runs_dir, run_id) / "console.log"
    if level is not None and level.upper() not in LEVELS:
        raise CiError(f"invalid level {level!r}; valid: {', '.join(LEVELS)}")
    if not 0 <= context <= 20:
        raise CiError("context must be between 0 and 20 lines")
    max_lines = max(1, min(max_lines, MAX_LOG_LINES))
    lines = path.read_text().splitlines()

    # Group lines into entries: a timestamped line plus its untimestamped continuation lines.
    entries: list[tuple[int, int, str]] = []  # (first index, last index, level)
    for i, text in enumerate(lines):
        m = LOG_LINE_RE.match(text)
        if m or not entries:
            entries.append((i, i, m["level"] if m else "INFO"))
        else:
            first, _, lvl = entries[-1]
            entries[-1] = (first, i, lvl)

    selected = entries
    if test_name:
        name = test_name.split("::")[-1].strip()
        selected = [e for e in selected if f"::{name} " in lines[e[0]]]
        if not selected:
            raise CiError(f"test {name!r} does not appear in {run_id}/console.log")
    if level:
        min_rank = LEVELS.index(level.upper())
        selected = [e for e in selected if LEVELS.index(e[2]) >= min_rank]

    keep: set[int] = set()
    filtered = bool(test_name or level)
    for first, last, _ in selected:
        lo, hi = (first - context, last + context) if filtered else (first, last)
        keep.update(range(max(lo, 0), min(hi, len(lines) - 1) + 1))
    numbers = sorted(keep)
    truncated = len(numbers) > max_lines
    numbers = [n + 1 for n in numbers[:max_lines]]  # 1-based, as editors show them
    source = f"ci_runs/{run_id}/console.log"
    return {
        "run_id": run_id,
        "lines": [f"{n}: {lines[n - 1]}" for n in numbers],
        "sources": [f"{source}:{r}" for r in _ranges(numbers)],
        "total_lines": len(lines),
        "truncated": truncated,
    }
