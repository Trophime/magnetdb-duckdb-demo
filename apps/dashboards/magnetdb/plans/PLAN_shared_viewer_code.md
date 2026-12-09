# Plan: packaging fixes, then shared viewer code (ROADMAP C11)

**Status (2026-12-09): done. Defect 4 fixed on 2026-12-09; defect 3 left as described.**

Related:
- [REVIEW_readability_maintainability.md](../../../../REVIEW_readability_maintainability.md) §1 (copied
  pages) and "Smaller items" (undeclared dependencies).
- [PLAN_csv_download.md](PLAN_csv_download.md) (C9), [PLAN_hybrid_viewer.md](PLAN_hybrid_viewer.md) (C10)
  and [PLAN_live_m8_viewer.md](../../../../plans/PLAN_live_m8_viewer.md) (C14) build on the result.

## Goal

1. A new environment gets an editable `magnetdb_duckdb`, and the dashboard
   declares every package it imports directly.
2. The code copied between the dashboard pages exists once, in
   `src/viewer_common.py`, and users see no difference.

**Out of scope**
- Any behaviour change, except the fixes of defects 1 and 2 in step 12 (see
  "Defects found").
- C12: the dashboard does not import `magnetdb_duckdb`; no Dockerfile change.
- The rest of C13 (stale paths, dead code, French comments in code that does
  not move).
- `update_graphs` of Overview records and Defaults & Spikes, and the main
  callbacks of the stats pages: they are too different to merge.
- Deployment on calcul18.

Paths below are relative to `apps/dashboards/magnetdb/` unless they start
with `/`, which means the repository root.

## Context (checked 2026-12-07, read-only)

**Packaging**
- `/.devcontainer/setup-basic.sh:84` and `/.devcontainer/setup-uv.sh:136`
  install `./to_duckdb` without `-e`. Since `6ac526a` this is a real package,
  so a new environment gets a frozen copy and ignores later edits.
- The dashboard imports `pint`, `scipy` and `natsort`. They are installed only
  because `python_magnetrun` requires them.

**Copied code**

| Code | Pages | State of the copies |
|---|---|---|
| Zoom sync, cursor pin and clear | 5 | same logic; the two record pages also protect the incident shapes |
| Reading the zoom range from `relayoutData` | 5 | 14 copies, plus 5 inside the zoom sync |
| Housing / year / status filters → assembly list | 5 | identical apart from ids |
| Magnets table callback | 5 | identical apart from ids |
| Sensor group block (checklist + graph) | 5 | identical apart from ids; the record pages set an initial figure |
| Sensor menus, figures, CSV, checklist reset, style context | 3 viewers | File viewer adds Hybrid `I_BOB`; Signal Stats viewer has no SUPERVISION |
| `_empty_fig`, `_resolve_t0_reference`, end of the CSV export | 2 record pages | identical |
| `load_overview_records`, `overview_record_columns`, `_overview_records_section` | 3 stats pages | identical apart from a docstring (the columns also in `stats_research_area.py`) |
| `assembly_history_columns` | Magnet, Part stats | identical |

- "5 pages": File, Overview/Archive and Signal Stats viewers (`fv`, `opv`,
  `sv`), plus the record pages Overview records and Defaults & Spikes
  (`ov`, `ds`).
- The File viewer's ids have no prefix (`dd-file`, `dynamic-graph`, …), unlike
  `opv-` and `sv-`. No other source file, CSS or JS uses them. No component
  uses Dash persistence, so renaming them loses no saved state.
- `style_editor.register_callbacks(id_prefix, ...)` already registers shared
  callbacks per page. This plan uses the same pattern.

**Baselines**
- Tests: 236 passed, without `tests/mrun_test.py` (57 s).
- `ruff check .`: 63 findings.

## Design

`src/viewer_common.py` is one new flat module. It cannot go in `src/pages/`,
which Dash scans for pages. It has two layers:

- **Plain functions**, tested directly: `zoom_range`, `first_zoom_range`,
  `to_utc_range`, `sync_zoom`, `pin_cursor`, `clear_cursors`,
  `filter_assemblies`, `sensor_group_block`, and the menu, figure and CSV
  builders.
- **Registration functions**, called once by each page:
  - `register_zoom_cursor(graph_type, toggle_id, clear_id, x_axis_id)`: 5 pages.
  - `register_assembly_filters(housing_id, year_id, status_id, assembly_id, magnets_table_id)`: 5 pages.
  - `register_sensor_callbacks(prefix, supervision=True, hybrid=False)`:
    3 viewers (`fv`: `hybrid=True`; `sv`: `supervision=False`).

What differs stays in the page: layout, file list, file statistics banner and
file-check note. Two flags cover the known differences; there is no plug-in
mechanism.

The stats-page code goes to existing modules: the query to
`magnetdb_analysis.py`, the columns and section to `dash_selectors.py`.

## Files affected

| File | Action |
|---|---|
| `/.devcontainer/setup-basic.sh`, `/.devcontainer/setup-uv.sh` | edit: `-e` for `to_duckdb` |
| `pyproject.toml` | edit: add `pint`, `scipy`, `natsort` |
| `src/viewer_common.py` | create |
| `src/pages/file_viewer.py` | edit: `fv-` ids, use the shared code |
| `src/pages/operational_viewer.py`, `src/pages/stats_viewer.py` | edit: use the shared code |
| `src/pages/overview_records.py`, `src/pages/defaults_spikes.py` | edit: use the shared code |
| `src/pages/magnet_stats.py`, `src/pages/part_stats.py`, `src/pages/assembly_stats.py`, `src/pages/stats_research_area.py` | edit: use the shared code |
| `src/magnetdb_analysis.py` | edit: receives `load_overview_records` |
| `src/dash_selectors.py` | edit: receives the columns and section functions |
| `tests/viewer_common_test.py` | create |
| `tests/viewer_pages_test.py` | create: current behaviour of the 5 pages |
| `tests/file_viewer_sync_zoom_test.py` | delete: its 3 cases move to `viewer_common_test.py` |
| `tests/operational_viewer_test.py` | edit: the assembly-list test calls `filter_assemblies` |
| `/ROADMAP.md` | edit: C11 and C13 status |
| `/plans/PLAN_live_m8_viewer.md` | edit: `sensor_group_block` is in `viewer_common.py` (that plan moves it to `dash_selectors.py`) |
| this file | edit: status and results |

## Steps

One commit per step, with only that step's files staged (the working tree has
unrelated changes in `to_duckdb/` and `scripts/`). No push.

### Part 1: packaging

1. Add `-e` to the `to_duckdb` line of both setup scripts.
   → verify: `bash -n` on both; in a temporary venv, the edited install line
   with `--no-deps` makes `magnetdb_duckdb.__file__` point to `to_duckdb/src/`.
2. Declare `pint>=0.17,<1.0`, `scipy>=1.14.1,<2.0` and `natsort>=8.0.2,<9.0`
   (the lower bounds are those of `python_magnetrun`).
   → verify: `uv pip install --dry-run` of the dashboard in `.venv` changes no
   third-party package.

### Part 2: shared viewer code

3. **Record the current behaviour**, before any change:
   - `tests/viewer_pages_test.py` runs the menu, figure and CSV callbacks of
     the 5 pages on the sample pupitre, Overview and Archive files already in
     `tests/`, with a small temporary DuckDB for the record pages. It covers
     no zoom and zoomed, both x-axes, and SUPERVISION and Hybrid with patched
     loaders.
   - A temporary script outside the repository dumps every registered
     callback (outputs, inputs, states, initial-call flag) of the 8 pages
     concerned and `stats_research_area.py`.

   → verify: the tests pass on the unchanged code; two dumps are identical.
4. **Rename the File viewer ids** to `fv-…` (`dd-file` → `fv-file`,
   `dynamic-graph` → `fv-dynamic-graph`, …). `dd-database` is app-wide and
   stays. URLs do not change.
   → verify: the callback dump differs only by these names; tests pass.
5. **Zoom and cursors, 5 pages**: tests first in `viewer_common_test.py`, then
   the functions and `register_zoom_cursor`; replace the copies, including the
   14 zoom-range readings.
   → verify: new tests fail, then pass. The dump is identical except for one
   expected difference: "Clear cursors" of the 3 viewers reads the figures
   instead of the graph ids, as the record pages do to keep incident shapes.
   The viewers have no such shapes, so the result is the same.
6. **Filters and magnets table, 5 pages**: same method.
   → verify: dump identical; tests pass.
7. **Sensor group block, 5 pages**, then **menus, figures, CSV, checklist
   reset and style context, 3 viewers** (`register_sensor_callbacks`).
   → verify: dump identical; `viewer_pages_test.py` passes with unchanged
   expected values.
8. **Record pages**: `_empty_fig`, `_resolve_t0_reference` and the end of the
   CSV export.
   → verify: as step 7.
9. **Stats pages**: the overview-records query, columns and section, and
   `assembly_history_columns`.
   → verify: dump identical; stats-page tests pass; on the newest local
   database, opened read-only, the query returns the same rows as before.
10. **Final checks**:
    - full test suite (236 baseline tests, less the 3 moved, plus the new ones);
    - `ruff check .`: no more than 63 findings, none in `viewer_common.py`;
    - the translation catalogues still cover every message: extraction into a
      temporary file gives the same message list as before;
    - the app runs locally, and **you check in the browser**: on each of the 5
      pages, select a file or record, zoom, pin and clear a cursor, download a
      CSV; on an M8 file, check `I_BOB`.
11. Update ROADMAP, the C14 plan and this file.
    → verify: links resolve; results recorded below.

12. **Fix defects 1 and 2**, after the refactoring is verified, one commit each:
    - the File viewer passes the selected database to `assembly_has_supra` and
      `get_hybrid_khz_source`;
    - the CSV download includes `I_BOB [Hybrid]`, also when it is the only
      checked sensor.

    → verify: a test for each fails before the fix and passes after; the dump
    differs only by the `dd-database` state or input added to the File viewer.

Expected result: about 1,800 to 2,000 fewer lines in the pages (estimate).

**Stop and re-plan** if a dump or an expected value differs in any way not
listed above.

## Defects found

Steps 1–11 keep them as they are. Step 12 fixes defects 1 and 2, and 5 (added
by the user on 2026-12-08); defects 3 and 4 stay open.

1. **`I_BOB` uses the default database.** `file_viewer.py` calls
   `assembly_has_supra` and `get_hybrid_khz_source` without the selected
   database in `update_sensors_menus` and `update_outputs`. With another
   database selected, the option can be missing or wrong.
2. **`I_BOB` is not in the CSV.** The File viewer plots it, but the download
   leaves it out; with only `I_BOB` checked, the button does nothing.
3. **`MAGNETDB_DISPLAY_TZ` is ignored by the graphs** (2026-12-09: wider than the
   zoom). Curves, incident lines, default ranges and zoom all use Paris time, so
   they agree with each other; only the tables follow the setting. No effect while
   it keeps its default, the case on calcul18. Left as is (user, 2026-12-09); the
   README says so.
4. **Elapsed time crashes on some records** (found in step 3).
   `_resolve_t0_reference` in `overview_records.py` and `defaults_spikes.py`
   tests `info.get(key) or []` on a NumPy array, which raises `ValueError`
   when the array is empty or has several files. It happens with `t` as the
   x-axis (on Overview records, only with incidents shown). **Fixed 2026-12-09**:
   3 tests; of the 1 939 outputs of the comparison, the 84 that ended with this
   error now give graphs and CSV files (Defaults & Spikes 76, Overview records 8),
   and no other output changes.
5. **The CSV of a graph that followed a zoom holds the whole file** (found in
   step 10, in the old version too). The zoom is applied to the other graphs,
   but the browser does not report it as theirs (`relayoutData`), and the
   download reads only the group's own graph. The CSV of the graph the user
   zoomed is right.

## Assumptions and open questions

1. **Defects**: decided 2026-12-07, step 12 fixes 1 and 2.
2. **Stats pages (step 9)**: included (default kept), as in ROADMAP C11.
3. **Comments**: comments that move to `viewer_common.py` are written in
   English, and its functions get NumPy docstrings.
4. **Parallel work:** `to_duckdb` changes in other sessions do not overlap.
   Steps 7–8 of [PLAN_overview_record_checks.md](../../../../plans/PLAN_overview_record_checks.md)
   edit four of the same dashboard files: they start after this plan is done.
5. The `print` calls in the moved callbacks are kept; logging is A30.

## Results

1. (2026-12-07) `ef97652`: editable `to_duckdb` in both setup scripts; checked
   in a temporary venv.
2. (2026-12-07) `f51decf`: the dry run changes no third-party package.
3. (2026-12-07) `00f73a6`: `viewer_pages_test.py`, 35 tests, pass on the
   unchanged code. The dump covers the callback wiring, the layouts and 1,939
   callback outputs (newest database, `magnetdb-2026-11-16-m8hybrid.duckdb`,
   read-only); two runs are identical. 84 outputs are the error of defect 4.
4. (2026-12-07) File viewer ids renamed: wiring, layouts and outputs identical
   apart from the names.
5. (2026-12-08) Zoom and cursors in `viewer_common.py`: 28 tests; the only wiring
   change is the expected one ("Clear cursors" of the 3 viewers), layouts and
   outputs identical. The 5 pages lose about 860 lines.
6. (2026-12-08) Filters and magnets table: 9 tests; no new difference.
7. (2026-12-08) Sensor group block (5 pages), then menus, figures, CSV, checklist
   reset and style context (3 viewers): no new difference, the expected values
   of `viewer_pages_test.py` unchanged. The viewers have 235–281 lines each
   (873–1,097 before step 5). The log lines of the shared callbacks start with
   the page prefix (`[fv]`) instead of the file name.
8. (2026-12-08) Empty figure, elapsed-time origin and CSV of the record pages:
   5 tests; no new difference. Defect 4 kept as it was.
9. (2026-12-08) Overview-record query, columns and section, and assembly-history
   columns: no new difference; the query returns the same 3,071 rows.
10. (2026-12-08) Automatic checks, then the user's browser check:
    - 310 tests passed; `ruff check .`: 43 findings (63 before), none in
      `viewer_common.py`; the same 202 translatable messages;
    - the version of `af2585c` and the new one driven side by side in headless
      Chrome on the 5 pages and on an M8 file with `I_BOB`: same curves, zoom
      sync, cursors and zoom kept after a new sensor, no browser or server error,
      12 CSV files identical byte for byte;
    - about 2,050 fewer lines in `src/`.
11. (2026-12-08) ROADMAP, C14 plan and this file.
12. (2026-12-08) Defects 1, 2 and 5 fixed, after the user's browser check:
    `41230db`, `4ffbeeb`, `dd7f11f`, with a test that failed before each fix.
    Of the 1,939 outputs, only the 5 CSV files with `I_BOB` checked differ; the
    wiring differs by the selected database (File viewer) and by the zoom that
    the graphs now share. In Chrome, on the 5 pages and an M8 file: the CSV of
    every graph matches the zoom shown, after a zoom or a reset made on another
    graph. 317 tests pass.
