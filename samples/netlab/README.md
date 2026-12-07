# netlab

Sample codebase for the demo (synthetic). Bench software that screens line-card ports:
output power checks, link settling and port configuration.

- `netlab/`: library code
- `tests/`: unit tests and bench tests (bench tests need lab hardware and are skipped elsewhere)
- `docs/`: how screening works

The CI runs and lab measurements in `data/` (from `scripts/make_data.py`) are results of
running these tests and benches.
