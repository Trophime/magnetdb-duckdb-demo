# Plan: checks and tags for overview records (pupitre ↔ Overview)

**Status (2026-11-18): approved, in progress.**

Related:
- [PLAN_file_check_rules.md](PLAN_file_check_rules.md): rules, tags and
  colours for pupitre experiments; this plan is its follow-ups "Rules and tags
  for `operationaldata`" (Overview part only) and "Cross-source checks".
- [PLAN_header_field_factor_study.md](PLAN_header_field_factor_study.md):
  `Champ_magn` [mT] = `Field` [T] × 1000 by design; clock lag pupitre ↔
  pigbrother (+33 s on `M9_Overview_260508-0900`).

## Goal

Each overview record with Overview TDMS files gets rule checks on its
Overview channels, a Field ↔ Champ_magn cross-check against its pupitre
files, and one clock lag per pupitre file stored in `sync_info`. Failed
checks write `record_tags` rows (`record_table = 'overview_records'`), which
then colour the overview-record tables and selector like the experiment
tables.

## Decisions

| Topic | Decision |
|---|---|
| Channel naming (option A) | Overview columns renamed to their pupitre alias (`Courant_A1`→`Idcct1`, `Champ_magn`→`Field`, converted to the pupitre unit); channels without an alias keep their bare name (`Tension_A1`), so `Tension_A1 - Tension_A2` only needs a `rule add`. Bare names are unique within the Overview groups |
| Overview rules | `check_rules` rows with `applies_to='overview_records'`, `sources=['overview']`; existing stats (`max_abs`/`p99_abs`/`mean_abs`) on the record's Overview files joined end to end; same precedence (global/housing/assembly/magnet) |
| Rule identity | `applies_to` is part of a rule's identity (`_SAME_RULE`, `remove_rule`): an overview rule never replaces a pupitre rule of the same name |
| Lag | One lag per pupitre file against the record's Overview data, `Idcct1`/`Courant_A1` (fallback `Idcct3`/`Courant_A3`), `resample_1s`. Stored in `sync_info["pupitre_lags"][<file>] = {lag_s, method, reference}` or `{error}`; other `sync_info` keys untouched |
| Cross-check | Built-in, Field only. Each pupitre file shifted by its lag, Overview `Field` interpolated onto it, rows with `\|Field\| > 1 T`. Per file: scale = `\|median(ratio) − 1\|` ≤ 0.5 %; time = `p95(\|ΔB\|/\|Field\|)` ≤ tol (measured in step 5). **Worst file**: the record fails if any file fails; its value is the worst file's. A file without rows above 1 T, with an all-zero Overview field, or whose lag fails is `ok: None` and does not count; the record is `ok: None` only when every file is |
| Cross-check tags | Seeded by `ensure_schema`: `check:field_scale_mismatch` `#cff4fc` severity 2, `check:field_time_mismatch` `#f7d6e6` severity 1 |
| Storage | `overview_records.checks JSON DEFAULT '[]'`, `overview_records.checked_at TIMESTAMP`; `record_key` = `filename` |
| Scope | Non-merged records with Overview files and ≥ 1 pupitre file. Out: Archive files, TDMS file integrity on `operationaldata`, Overview-only records |
| Persistence | `pupitre_checks.json` rules accept optional `applies_to` / `sources` |

## Files affected

| File | Action |
|---|---|
| `plans/PLAN_overview_record_checks.md` | create: this plan |
| `python_magnetrun/python_magnetrun/analysis/record_checks.py` | create |
| `python_magnetrun/tests/analysis/test_record_checks.py` | create |
| python_magnetrun submodule | bump |
| `to_duckdb/schema.py` | edit: columns, seeded tags |
| `to_duckdb/etl_spec.py` | edit: rule identity, `add_rule`, `_merged_rules`, `replace_record_tags`, checks file keys |
| `to_duckdb/magnetdb.py` | edit: `rule add --applies-to` |
| `to_duckdb/check_overview_records.py` | create |
| `to_duckdb/tests/test_check_overview_records.py`, `test_tags.py`, `test_etl_spec.py`, `test_schema.py` | create / edit |
| `to_duckdb/docs/schema.md`, `PLAN_file_check_rules.md` | edit |
| `apps/dashboards/magnetdb/src/magnetdb_analysis.py` | edit: `get_file_tags(…, record_table)`, `checks` in overview queries |
| `apps/dashboards/magnetdb/src/dash_selectors.py` | edit: overview flag / option / note helpers, legend without integrity chips |
| `apps/dashboards/magnetdb/src/pages/assembly_stats.py` | edit: coloured Overview records table |
| `apps/dashboards/magnetdb/src/pages/overview_records.py` | edit: coloured record options, note |
| `apps/dashboards/magnetdb/src/locales/*/magnetdb.po` | edit |
| `apps/dashboards/magnetdb/tests/…` | edit / create |

## Steps

1. Baseline → verify: to_duckdb, python_magnetrun, dashboard tests pass; counts recorded.
2. Tests first → verify: they fail.
3. `record_checks.py` → verify: python_magnetrun tests pass.
4. Schema, `etl_spec`, CLI, `check_overview_records.py` → verify: to_duckdb tests pass.
5. Measure on a scratch copy of `magnetdb-2026-11-16.duckdb` (latest DB; 2 813
   non-merged records with Overview + pupitre: M10 1145, M9 1469, M8 112,
   M5 78, M7 9; 3 083 Overview + 3 963 pupitre files, all resolved through
   `operationaldata`) → verify: lag ≈ +33 s and ratio ≈ 0.9997 on `M9_Overview_260508-0900`; distributions. **Stop: user sets the time tolerance.**
6. Full run on the scratch copy → verify: tags, `pupitre_lags`, M19 `ok: None`.
7. Dashboard tests first → verify: they fail.
8. Helpers, queries, pages, `.po` → verify: tests pass; user checks the running app.
9. Docs → verify: `magnetdb.py rule add --help`.

## Results

1. (2026-11-18) Baseline: to_duckdb 874 passed, 3 skipped; python_magnetrun
   1480 passed, 19 skipped, plus the known 10 failed / 24 errors (Git LFS
   pointers); dashboard 224 passed (`--ignore=tests/mrun_test.py`).
   Lag: `resample_1s` (`compute_lag`) returns an index shift between the two
   slices, so the Overview is cropped to each pupitre file's window before
   the lag is computed (otherwise a short file inside a long Overview adds
   its start offset to the lag).
2. (2026-11-18) Tests written: python_magnetrun `test_record_checks.py`
   (25), to_duckdb `test_tags.py` (+10), `test_schema.py` (+2),
   `test_check_overview_records.py` (6); all failed before the code.
3. (2026-11-18, **stopped for re-plan**) `record_checks.py` written: 23/25
   tests pass. The two failures are the lag: on a synthetic ramp/plateau
   current with a true lag of 33 s, both cross-correlation methods of
   `synchronization.py` are biased toward 0 (crop + `resample_1s` and
   `interpolated` without crop give the same: 24 s for a 500 s pupitre file,
   17 s for 300 s, 0 s for 400 s, 7 s for a file covering the whole
   Overview); a least-squares search over ±300 s gives 33 s exactly (rms
   0 A). Unnormalised correlation of finite windows of plateau signals
   favours small shifts.
