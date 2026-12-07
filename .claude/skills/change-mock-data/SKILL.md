---
name: change-mock-data
description: How to safely change the synthetic data or the netlab sample code - planted problems, run counts, header versions, the regression or flaky test. Use when editing scripts/make_data.py or samples/netlab/, or when a server needs data the generator does not produce yet.
---

# Change mock data or the netlab sample

The demo story depends on three things staying in sync:

1. `samples/netlab/`: the code under test, including the planted bug in
   `check_output_power` (it ignores `threshold_at()`) and the docs that describe correct behaviour.
2. `scripts/make_data.py`: generates `data/` from that code. It reads test names, line numbers
   and constants (`MIN_OUTPUT_DBM`, `TEMP_COEFF_DB_PER_C`) from the sample code.
3. `docs/PLAN.md`, "Phase 1 planted problems" table: what each server is expected to find.

## Rules

- Never edit files in `data/`. They are generated and git-ignored (a hook blocks it).
- Change planted problems through the constants at the top of `make_data.py`
  (`REGRESSION_FROM_RUN`, `FLAKY_RUNS`, `SECRET_RUN`, `HOT_LAB_RUN`, `MW_LAB_RUN`, ...).
- Keep values derived, not typed in: use `sample_constant()` and `healthy_output_dbm()`
  instead of numbers like 13.0 or 12.1, so data cannot drift from the code.
- Editing `samples/netlab/` asks the user first (a hook). Explain what in the story changes.
- Keep netlab small, believable and synthetic. No real company names.
- Output must stay deterministic for a given seed (`test_deterministic`).

## After any change

```bash
python scripts/make_data.py
pytest -q tests/test_make_data.py
(cd samples/netlab && pytest -q -p no:cacheprovider .)
```

Then update the planted problems table in docs/PLAN.md if a problem was added, moved or removed,
and check every server test that relies on it (`grep -rn "run_006\|lab_007" tests servers`).
