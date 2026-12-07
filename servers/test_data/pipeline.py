"""Lab measurement pipeline: header map -> clean -> validate -> insert into SQLite.

Plain Python with no MCP imports, so it can be tested and reused on its own. A lab run is a
pair of CSV files, `lab_NNN_power.csv` and `lab_NNN_temp.csv`, joined on time.
"""

from __future__ import annotations

import csv
import hashlib
import re
import sqlite3
import statistics
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import yaml

FILE_RE = re.compile(r"^(lab_\d{3})_(power|temp)\.csv$")
RUN_ID_RE = re.compile(r"^lab_\d{3}$")
MEASURE_COLUMNS = ("input_power_dbm", "output_power_dbm", "temp_c")
MAX_ROWS = 500

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    protocol TEXT NOT NULL,
    started_at TEXT,
    samples INTEGER NOT NULL,
    source_power TEXT NOT NULL,
    source_temp TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS measurements (
    run_id TEXT NOT NULL REFERENCES runs(run_id),
    t_s REAL NOT NULL,
    input_power_dbm REAL NOT NULL,
    output_power_dbm REAL NOT NULL,
    temp_c REAL NOT NULL,
    PRIMARY KEY (run_id, t_s)
);
CREATE TABLE IF NOT EXISTS ingest_log (
    run_id TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('loaded', 'rejected')),
    rows INTEGER NOT NULL,
    reason TEXT,
    ingested_at TEXT NOT NULL,
    PRIMARY KEY (run_id, sha256)
);
"""


class PipelineError(ValueError):
    """A run cannot be loaded or queried; the message says why."""


@dataclass(frozen=True)
class HeaderMap:
    protocols: dict[str, dict]
    limits: dict[str, object]

    @classmethod
    def load(cls, path: Path) -> HeaderMap:
        raw = yaml.safe_load(path.read_text())
        return cls(protocols=raw["protocols"], limits=raw["limits"])

    def detect(self, header: list[str], kind: str) -> str:
        """Return the protocol whose columns for this file kind match the header exactly."""
        for name, spec in self.protocols.items():
            if set(spec[kind]) == set(header):
                return name
        raise PipelineError(f"unknown {kind} header {header}; add it to header_map.yaml")


@dataclass
class IngestReport:
    loaded: list[str] = field(default_factory=list)
    rejected: dict[str, str] = field(default_factory=dict)
    skipped: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"loaded": self.loaded, "rejected": self.rejected, "skipped": self.skipped}


# ---------- reading and cleaning ----------


def _read_csv(path: Path) -> tuple[list[str], list[list[str]]]:
    with open(path, newline="") as f:
        rows = list(csv.reader(f))
    if not rows:
        raise PipelineError(f"{path.name} is empty")
    return rows[0], rows[1:]


def _to_seconds(values: list[str], time_format: str) -> tuple[list[float], str | None]:
    """Normalise a time column to seconds since the first sample; return the start time too."""
    if time_format == "seconds":
        return [float(v) for v in values], None
    stamps = [datetime.fromisoformat(v) for v in values]
    return [(s - stamps[0]).total_seconds() for s in stamps], stamps[0].isoformat()


def _mapped_columns(path: Path, kind: str, hmap: HeaderMap) -> tuple[str, dict[str, list[str]]]:
    header, rows = _read_csv(path)
    protocol = hmap.detect(header, kind)
    mapping = hmap.protocols[protocol][kind]
    columns = {mapping[name]: [row[i] for row in rows] for i, name in enumerate(header)}
    return protocol, columns


def read_run(power: Path, temp: Path, hmap: HeaderMap) -> tuple[str, str | None, list[dict]]:
    """Map headers, join power and temperature on time, convert types, sort by time.

    Returns (protocol, started_at, rows). Rows with a missing or non-numeric value are dropped.
    """
    protocol, pcols = _mapped_columns(power, "power", hmap)
    temp_protocol, tcols = _mapped_columns(temp, "temp", hmap)
    if temp_protocol != protocol:
        raise PipelineError(f"power file is {protocol} but temperature file is {temp_protocol}")

    time_format = hmap.protocols[protocol]["time_format"]
    p_times, started_at = _to_seconds(pcols["time"], time_format)
    t_times, _ = _to_seconds(tcols["time"], time_format)
    temp_by_time = {round(t, 3): v for t, v in zip(t_times, tcols["temp_c"], strict=True)}

    rows = []
    for i, t in enumerate(p_times):
        try:
            rows.append(
                {
                    "t_s": round(t, 3),
                    "input_power_dbm": float(pcols["input_power_dbm"][i]),
                    "output_power_dbm": float(pcols["output_power_dbm"][i]),
                    "temp_c": float(temp_by_time[round(t, 3)]),
                }
            )
        except (KeyError, ValueError):
            continue  # no matching temperature sample, or a value that is not a number
    rows.sort(key=lambda r: r["t_s"])
    return protocol, started_at, rows


# ---------- validation ----------


def validate(rows: list[dict], limits: dict) -> list[str]:
    """Return the reasons a run must be rejected; an empty list means it is valid."""
    problems = []
    if len(rows) < limits["min_samples"]:
        problems.append(f"only {len(rows)} valid samples (need {limits['min_samples']})")
        return problems

    times = [r["t_s"] for r in rows]
    if len(set(times)) != len(times):
        problems.append("duplicate timestamps")

    checks = {col: [r[col] for r in rows] for col in MEASURE_COLUMNS}
    checks["gain_db"] = [r["output_power_dbm"] - r["input_power_dbm"] for r in rows]
    too_high = False
    for col, values in checks.items():
        low, high = limits[col]
        bad = [v for v in values if not low <= v <= high]
        if bad:
            problems.append(
                f"{col} out of range [{low}, {high}] in {len(bad)} samples "
                f"(min {min(values):.2f}, max {max(values):.2f})"
            )
            too_high |= col in ("output_power_dbm", "gain_db") and max(values) > high
    if too_high:
        problems.append("values look like mW recorded under a dBm header")
    return problems


# ---------- database ----------


@contextmanager
def connect(db_path: Path, read_only: bool = False) -> Iterator[sqlite3.Connection]:
    """Open the test-data database and close it afterwards.

    Read-only connections cannot change anything (used by every query tool).
    """
    if read_only:
        if not db_path.exists():
            raise PipelineError("no data loaded yet; run ingest_inbox first")
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    else:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(db_path)
        conn.executescript(SCHEMA)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def _pair_digest(power: Path, temp: Path) -> str:
    h = hashlib.sha256()
    for path in (power, temp):
        h.update(path.read_bytes())
    return h.hexdigest()


def find_runs(inbox: Path) -> dict[str, dict[str, Path]]:
    """Group inbox files into runs: {run_id: {"power": path, "temp": path}}."""
    runs: dict[str, dict[str, Path]] = {}
    for path in sorted(inbox.glob("lab_*.csv")):
        match = FILE_RE.match(path.name)
        if match:
            runs.setdefault(match[1], {})[match[2]] = path
    return runs


def ingest_inbox(inbox: Path, db_path: Path, hmap: HeaderMap) -> IngestReport:
    """Load every new run from the inbox. Runs whose files are unchanged are skipped.

    Each run is one transaction: either all its rows are inserted, or none are.
    """
    report = IngestReport()
    now = datetime.now(UTC).isoformat(timespec="seconds")
    with connect(db_path) as conn:
        for run_id, files in find_runs(inbox).items():
            if set(files) != {"power", "temp"}:
                missing = {"power", "temp"} - set(files)
                report.rejected[run_id] = f"missing {', '.join(sorted(missing))} file"
                continue
            digest = _pair_digest(files["power"], files["temp"])
            seen = conn.execute(
                "SELECT 1 FROM ingest_log WHERE run_id = ? AND sha256 = ?", (run_id, digest)
            ).fetchone()
            if seen:
                report.skipped.append(run_id)
                continue

            try:
                protocol, started_at, rows = read_run(files["power"], files["temp"], hmap)
                problems = validate(rows, hmap.limits)
            except (PipelineError, ValueError) as e:
                problems, rows = [str(e)], []

            if problems:
                reason = "; ".join(problems)
                report.rejected[run_id] = reason
                with conn:
                    conn.execute(
                        "INSERT INTO ingest_log VALUES (?, ?, 'rejected', 0, ?, ?)",
                        (run_id, digest, reason, now),
                    )
                continue

            with conn:  # one transaction per run: all rows or none
                _insert_run(conn, run_id, digest, protocol, started_at, rows, files, now)
            report.loaded.append(run_id)
    return report


def _insert_run(
    conn: sqlite3.Connection,
    run_id: str,
    digest: str,
    protocol: str,
    started_at: str | None,
    rows: list[dict],
    files: dict[str, Path],
    now: str,
) -> None:
    """Replace a run's rows with the new ones (already sorted by time) and log the load."""
    conn.execute("DELETE FROM measurements WHERE run_id = ?", (run_id,))
    conn.execute(
        "INSERT OR REPLACE INTO runs VALUES (?, ?, ?, ?, ?, ?)",
        (run_id, protocol, started_at, len(rows), files["power"].name, files["temp"].name),
    )
    conn.executemany(
        "INSERT INTO measurements VALUES "
        "(:run_id, :t_s, :input_power_dbm, :output_power_dbm, :temp_c)",
        [{"run_id": run_id, **r} for r in rows],
    )
    conn.execute(
        "INSERT INTO ingest_log VALUES (?, ?, 'loaded', ?, NULL, ?)",
        (run_id, digest, len(rows), now),
    )


# ---------- queries (read-only) ----------


def _check_run(conn: sqlite3.Connection, run_id: str) -> None:
    if not RUN_ID_RE.match(run_id):
        raise PipelineError(f"run_id must look like lab_007, got {run_id!r}")
    if not conn.execute("SELECT 1 FROM runs WHERE run_id = ?", (run_id,)).fetchone():
        valid = [r[0] for r in conn.execute("SELECT run_id FROM runs ORDER BY run_id")]
        raise PipelineError(f"unknown run_id {run_id}; loaded runs: {', '.join(valid)}")


def list_runs(db_path: Path) -> dict:
    """Loaded runs with their ranges, plus runs that were rejected at ingest."""
    with connect(db_path, read_only=True) as conn:
        loaded = conn.execute(
            """
            SELECT r.run_id, r.protocol, r.started_at, r.samples,
                   ROUND(MIN(m.temp_c), 1) AS min_temp_c, ROUND(MAX(m.temp_c), 1) AS max_temp_c,
                   ROUND(MIN(m.output_power_dbm), 2) AS min_output_dbm,
                   ROUND(MAX(m.output_power_dbm), 2) AS max_output_dbm
            FROM runs r JOIN measurements m USING (run_id)
            GROUP BY r.run_id ORDER BY r.run_id
            """
        ).fetchall()
        rejected = conn.execute(
            """
            SELECT run_id, reason FROM ingest_log
            WHERE status = 'rejected' AND run_id NOT IN (SELECT run_id FROM runs)
            GROUP BY run_id ORDER BY run_id
            """
        ).fetchall()
    return {
        "runs": [dict(r) for r in loaded],
        "rejected": [dict(r) for r in rejected],
        "source": "testdata.db: runs, measurements, ingest_log",
    }


def query_metrics(
    db_path: Path,
    run_id: str,
    columns: list[str] | None = None,
    min_temp_c: float | None = None,
    max_temp_c: float | None = None,
    limit: int = 50,
) -> dict:
    """Measurement rows for one run, filtered by temperature, sorted by time."""
    columns = columns or list(MEASURE_COLUMNS)
    unknown = sorted(set(columns) - set(MEASURE_COLUMNS))
    if unknown:
        raise PipelineError(f"unknown columns {unknown}; valid: {', '.join(MEASURE_COLUMNS)}")
    limit = max(1, min(limit, MAX_ROWS))

    where, params = ["run_id = ?"], [run_id]
    if min_temp_c is not None:
        where.append("temp_c >= ?")
        params.append(min_temp_c)
    if max_temp_c is not None:
        where.append("temp_c <= ?")
        params.append(max_temp_c)

    with connect(db_path, read_only=True) as conn:
        _check_run(conn, run_id)
        # Column names come from the allow-list above, values are bound parameters.
        select = ", ".join(["t_s", *columns])
        sql = f"SELECT {select} FROM measurements WHERE {' AND '.join(where)} ORDER BY t_s"
        rows = [dict(r) for r in conn.execute(sql, params).fetchall()]

    return {
        "run_id": run_id,
        "columns": ["t_s", *columns],
        "row_count": len(rows),
        "truncated": len(rows) > limit,
        "rows": rows[:limit],
        "source": f"testdata.db: measurements where run_id = {run_id}",
    }


def _fit(conn: sqlite3.Connection, run_id: str) -> statistics.LinearRegression:
    rows = conn.execute(
        "SELECT temp_c, output_power_dbm FROM measurements WHERE run_id = ?", (run_id,)
    ).fetchall()
    return statistics.linear_regression([r[0] for r in rows], [r[1] for r in rows])


def compare_runs(
    db_path: Path, run_id: str, baseline_run_id: str = "lab_001", threshold_db: float = 0.5
) -> dict:
    """Compare a run's output power with what the baseline run's temperature trend predicts.

    The baseline's output-vs-temperature line gives the expected output at each temperature.
    Samples more than `threshold_db` below it are deviations (e.g. thermal rollover).
    """
    with connect(db_path, read_only=True) as conn:
        _check_run(conn, run_id)
        _check_run(conn, baseline_run_id)
        fit = _fit(conn, baseline_run_id)
        base_max_temp = conn.execute(
            "SELECT MAX(temp_c) FROM measurements WHERE run_id = ?", (baseline_run_id,)
        ).fetchone()[0]
        rows = conn.execute(
            "SELECT t_s, temp_c, output_power_dbm FROM measurements WHERE run_id = ? ORDER BY t_s",
            (run_id,),
        ).fetchall()

    residuals = [
        (r["t_s"], r["temp_c"], r["output_power_dbm"] - (fit.intercept + fit.slope * r["temp_c"]))
        for r in rows
    ]
    worst = min(residuals, key=lambda x: x[2])
    deviating = [x for x in residuals if x[2] < -threshold_db]
    first = min(deviating, key=lambda x: x[0]) if deviating else None
    max_temp = max(r["temp_c"] for r in rows)

    if first:
        summary = (
            f"{run_id} output power falls below the {baseline_run_id} trend from "
            f"{first[1]:.1f} C (t={first[0]:.0f} s); worst {worst[2]:.2f} dB at {worst[1]:.1f} C. "
            f"{len(deviating)} of {len(rows)} samples deviate by more than {threshold_db} dB."
        )
    else:
        summary = (
            f"{run_id} follows the {baseline_run_id} trend within {threshold_db} dB "
            f"(worst {worst[2]:.2f} dB at {worst[1]:.1f} C)."
        )
    if max_temp > base_max_temp:
        summary += (
            f" Note: {run_id} reaches {max_temp:.1f} C, beyond the baseline's "
            f"{base_max_temp:.1f} C, so the trend is extrapolated there."
        )

    return {
        "run_id": run_id,
        "baseline_run_id": baseline_run_id,
        "baseline_trend": {
            "slope_db_per_c": round(fit.slope, 4),
            "output_at_25c_dbm": round(fit.intercept + fit.slope * 25, 2),
        },
        "max_temp_c": round(max_temp, 1),
        "worst_residual_db": round(worst[2], 2),
        "worst_at_temp_c": round(worst[1], 1),
        "deviation_starts_at_temp_c": round(first[1], 1) if first else None,
        "deviating_samples": len(deviating),
        "samples": len(rows),
        "summary": summary,
        "source": f"testdata.db: measurements where run_id in ({run_id}, {baseline_run_id})",
    }
