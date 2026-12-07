# Plan: faster statistics scripts (`file_stats.py`)

**Status (2026-12-07): done, see [Results](#results-2026-12-07). Left: the time of a
full build on calcul22.**
First draft 2026-10-09, for `compute_exp_stats.py` only; since ROADMAP A28 the
code is in `file_stats.py` and serves both scripts.

## Goal

Bring the two statistics steps of a full build from about **26 h to 1–2 h**, with
the same rows in the database, and store the statistics of a file completely or
not at all.

## Findings (2026-12-07)

### The last full build (calcul22, 16–17 November 2026)

From `processed_at` in `magnetdb-2026-11-16-m8hybrid.duckdb`, gaps over 1 min
left out:

| Script | Files | Time | Per stored row | Share spent on rows |
|---|---|---|---|---|
| `compute_exp_stats.py` | 6 510 | 12.5 h | 58 ms | 94 % |
| `compute_op_stats.py` | 6 538 | 13.2 h | 62 ms | 94 % |

The time per file is a straight line in the number of rows stored (R² 0.99 on
more than 90 % of the files): 0.2–0.3 s, plus about 60 ms per row, plus 0.01 s
per 1 000 samples. A file has 112 rows on average, up to more than 200 for an
insert.

Each row is its own statement and its own transaction, so each one waits for the
disk. The 1.6 h estimated in October came from a scratch copy and missed this.

### Where the time goes, and what a prototype gains (calcul24)

| Assembly | Database on | Current code | Prototype |
|---|---|---|---|
| `M10_A190220_00` (30 files, 14 coils) | memory (`/tmp`) | 0.70 s/file | 0.20 s/file |
| `M10_A190220_00` | disk | 1.15 s/file | 0.17 s/file |
| `M9_A250121_00` (125 files, 16 coils) | memory (`/tmp`) | 0.94 s/file | 0.13 s/file |

On `M9_A250121_00`, current code: writes 70 %, bin statistics 20 %, reading the
files 8 %. With the prototype, reading is the largest part (65 %).

The prototype writes each table with one statement, in one transaction per file,
and computes the bins once per file with numpy. On both assemblies it gives
**exactly** the values of the current code (23 824 `exp_*` rows, no difference even
in the last digit).

Estimate for a full build: 0.3–0.5 s per file on calcul22, so 35–55 min per
script. Only a run there can confirm it.

## Decisions proposed

| Topic | Proposal |
|---|---|
| Writes | One `INSERT … SELECT` per table and per file |
| Transaction | One per file: delete its old rows, insert the new ones, mark it processed, set the status. An error cancels the whole file |
| Old rows | Deleted first. Today `--reprocess` with other `--bins` leaves the old bins next to the new ones |
| Bins | Rows of each bin found once per file, then used for every channel and coil |
| Reading each file once for both scripts | **Not done.** After this plan the second read costs about half an hour per build, and merging the two would mean reordering the build steps |

Behaviour changes:
- a file that fails halfway stores nothing (today, the rows already written stay
  and the dashboard shows them);
- a file whose `--reprocess` fails keeps its previous statistics.

## Files affected

| File | Action |
|---|---|
| `to_duckdb/src/magnetdb_duckdb/file_stats.py` | edit |
| `to_duckdb/tests/test_compute_stats.py`, `test_stats_exit_code.py` | edit |
| `to_duckdb/docs/statistics.md` | edit: `--reprocess` replaces all the rows of a file |
| `ROADMAP.md` | edit: A1 |
| this plan | edit: results |

Not changed: the two scripts, their options, the tables, the build script.

## Steps

1. Reference on scratch copies, both scripts: `M5_A140101_00`, `M7_A140101_00`,
   `M8_A211225_00`, `M10_A190220_00`, `M9_A250121_00` → verify: 970 tests pass;
   file counts as stored.
2. Tests first, both scripts: a file failing halfway stores nothing; a failed
   `--reprocess` keeps the old rows; `--reprocess` with other bins leaves no old
   bin; missing values in a channel; an experiment that has hoop-stress rows →
   verify: the first three fail, the others pass.
3. Writes and transaction → verify: all tests pass.
4. Bins → verify: all tests pass.
5. Same assemblies again → verify: every row identical to the reference (or
   within 1e-12 relative, differences listed); time per file on a disk, before
   and after.
6. Docs, ROADMAP, results here.

One commit, no push.

## Results (2026-12-07)

- **Same rows.** 864 experiments and 869 operational files of the five assemblies
  computed again with the old and the new code, from empty tables: no difference
  in any of the 8 tables, not even in the last digit. Same progress messages, and
  the same 3 unreadable files.
- **Time**, both scripts side by side, database in memory: 102 s instead of 465 s.
  One script alone, database on a disk (calcul24):

  | Assembly | Old code | New code |
  |---|---|---|
  | `M10_A190220_00` (30 files) | 0.73 s/file (1.15 in an earlier run) | 0.19–0.21 s/file |
  | `M9_A250121_00` (125 files) | 0.99 s/file | 0.14 s/file |

- **Tests**: 11 added (981 passed, 4 skipped). Besides those of step 2, an error
  in the middle of the writes cancels that file only.
- Rows are passed to DuckDB as an Arrow table: a DataFrame would turn the minimum
  and maximum of an empty channel from NaN into NULL.

## Assumptions

- DuckDB accepts, in one transaction, deleting the rows of a file and inserting
  them again with the same keys, then updating the experiment: checked with
  1.5.6, also when the experiment has hoop-stress rows. `pyproject.toml` allows
  1.1 and later; the tests of step 2 would fail on a version that refuses it.
- No reader depends on the order of the rows or on half-written files (checked
  2026-10-09).

## Follow-ups (each needs its own plan)

- Other build steps that write row by row (e.g. `populate operationaldata`,
  60 755 rows) probably wait for the disk in the same way: measure them on
  calcul22.
- `compute_hoop_stats.py`: not measured.
- File loading in python_magnetrun: each file is opened about 5 times, and the
  units are parsed again for each file (findings of 2026-10-09).
