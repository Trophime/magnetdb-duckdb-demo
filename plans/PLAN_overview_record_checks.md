# Plan: checks and tags for overview records (pupitre ↔ Overview)

**Status (2026-12-07): approved, in progress. Steps 1–6 done, see the
[full run](#full-run-2026-12-07). Next: user review of its results, then the
dashboard (steps 7–8).**

Related:
- [PLAN_file_check_rules.md](PLAN_file_check_rules.md): rules, tags and
  colours for pupitre experiments; this plan is its follow-ups "Rules and tags
  for `operationaldata`" (Overview part only) and "Cross-source checks".
- [PLAN_header_field_factor_study.md](PLAN_header_field_factor_study.md):
  `Champ_magn` [mT] = `Field` [T] × 1000 by design; clock lag pupitre ↔
  pigbrother (+33 s on `M9_Overview_260508-0900`, an average over the drift).
- magnet-scipy `benchmarks/clock_alignment/README.md` (2026-12-03): offsets
  and drifts of the pupitre, pigbrother, Cirrus and dmesg clocks.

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
| Lag (revised 2026-12-07) | pigbrother drift removed per Overview file, then one offset per pupitre file by least squares on `Idcct1`/`Courant_A1` (fallback `Idcct3`/`Courant_A3`); see [Lag method](#lag-method-decided-2026-12-07). Stored in `sync_info["pupitre_lags"][<file>]`: offset, drift used, residual, reference, or `{error}`; other `sync_info` keys untouched |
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
   `operationaldata`) → verify: offset ≈ 0 s after drift removal and ratio ≈ 0.9997 on `M9_Overview_260508-0900`; distributions. **Stop: user sets the time tolerance.**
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

   **Done 2026-12-07** (python_magnetrun `38075ff`): drift removed from each
   Overview file, lag by least squares. 38 tests pass, the two lag tests
   included. The to_duckdb tests are committed as expected failures
   (`xfail(strict=True)`) in `test_tags.py` and `test_schema.py`;
   `test_check_overview_records.py` needs the module of step 4.

   Run on 183 real pairs (M8, M9, M10, 2019–2026, the same as in the test
   below):
   - 182 lags, the last file has no varying current (error, as intended);
     residual 11 A (median), at most 0.56 % of the current range for a limit
     of 2 %; +3378 s on the three files of June 2020 (`lag_s` is positive when
     the pupitre clock is ahead, the opposite of the offsets below).
   - Files before late 2021 had no reference current: their group is
     `Courants et Ref. Alimentations`, renamed by the TDMS reader but not
     here. Fixed.
   - **Field values** (171 pairs), for the tolerances:

     | | Pairs with `Field_scale` > 0.5 % | `Field_time` of the others, p50 / p95 / max |
     |---|---|---|
     | signed fields (current code) | 21 | — |
     | absolute values | 19 | 0.16 % / 0.46 % / 1.14 % (152 pairs) |

     The pigbrother field is negative when the polarity is reversed, the
     pupitre field never is: 4 pairs fail for that reason only. With absolute
     values, a time tolerance of 1 % flags 1 pair of 152, 0.5 % flags 7.
   - **The 19 scale mismatches are real differences between the two systems**,
     not timing: e.g. M10 from 2025-11-27 to 2026-02-23, where the pigbrother
     field is 0.54 times the pupitre one (3.293 against 7.332 G/A on GR2);
     M10 2025-03-15, the reverse; M9 in February 2020, 14 % (5 pairs). To be
     looked at once all records are checked.

4. (2026-12-07) Schema, rules, CLI and `check_overview_records.py`: to_duckdb
   964 passed, 4 skipped, no expected failure left. Fields compared in absolute
   value; time tolerance 1 % (user).
5. (2026-12-07) `M9_Overview_260508-0900`: `lag_s` 0.2 s, ratio within 0.03 %
   of 1, as expected.
6. (2026-12-07) Full run on a scratch copy of
   `magnetdb-2026-11-16-m8hybrid.duckdb`: the 2 813 records are done, see
   [below](#full-run-2026-12-07). No overview rule is stored yet, so only the
   field check and the lags were exercised. The database has no M19 record, so
   that item could not be verified.

### Full run (2026-12-07)

| Housing | Agree | `Field_scale` > 0.5 % | `Field_time` > 1 % only | Not comparable |
|---|---|---|---|---|
| M10 | 817 | 132 | 34 | 162 |
| M9 | 1157 | 60 | 29 | 223 |
| M8 | 83 | 8 | 1 | 20 |
| M5 | 25 | 23 | 6 | 24 |
| M7 | 0 | 5 | 0 | 4 |
| **All** | **2082** | **228** | **70** | **433** |

Tags written: 228 `check:field_scale_mismatch`, 291 `check:field_time_mismatch`.

**Causes found for the scale mismatches.** Factors fitted on one to three
records per group, in G/A; on M10, GR1 feeds the Bitters and GR2 the insert, the
reverse on M9.

| Records | Finding |
|---|---|
| `M10_A251112_00` (56 of 56 comparable), `M10_A261102_00` (10 of 10, in service since 2026-11-02) | **Wrong insert factor in pigbrother**: 3.29 against 7.33 in the pupitre; same Bitters factor (3.41). With the same insert (M19071101) pigbrother used 7.34 in 2025, so the pupitre is very probably right. On 2026-11-16: 18.8 T against 30.0 T. The setting is to be checked on site |
| `M10_A250429_00`, 17 of 19 | **Insert and Bitters opposed** (13 and 20–26 May, 16–24 September 2025). pigbrother subtracts the two contributions, the pupitre adds them, so the pupitre field is too high. On 16 records the sign of the voltages predicts the difference to 0.3 %; on the 17th (`250526-1853`) only one short pupitre file is concerned. See [PLAN_magnet_polarity.md](PLAN_magnet_polarity.md) |
| `M10_A250429_00`, the 2 others | `250430-1306`: 0.457, as with the wrong insert factor above. `250723-1345`: first pupitre file only, not explained |
| `M9_A200122_00` (20 of 22) | insert 7.48 (pigbrother) against 6.31, Bitters 4.60 against 4.25 |
| `M9_A200220_00` (15 of 373) | July 2021: insert 4.87 against 7.17, Bitters 5.68 against 5.09 |
| `M10_A210414_00` (10 of 10) | insert 2.94 against 3.44, Bitters 1.98 against 1.39: only 1 % apart on the total |
| `M10_A210519_00` (9 of 42) | July 2021: insert 1.21 against 3.05, Bitters 7.84 against 7.70 |
| M5 (23), M7 (5), M8 (8) and the other M9 / M10 records | not examined |

For the M9 and M10 groups of 2020–2021, which system is right is not known.

**Lags**: found for 2 956 of 3 962 pupitre files, median residual 0.09 % of the
current range. Clocks about one hour apart: M9 and M10 in May–June 2020 (24
records), **M5 from 8 to 13 July 2024 (11 records)** and `M8_Overview_241108-1011`.

**Not comparable** (433 records):

| Reason | Records |
|---|---|
| Current varies by less than 500 A: no lag | 208 |
| No lag fits the current (residual > 2 %) | 97 |
| Field never above 1 T | 35 |
| No time overlap between the pupitre file and the Overview | 34 |
| No field channel (33 of them M9 in 2019) | 30 |
| Several of these, or Overview field at zero | 28 |
| Unreadable: `M10_Overview_250922-1121`, an Overview of zero duration | 1 |

**To look at in the database**: `M10_A260326_00` lists the Bitters only, but
`M10_Overview_260624-2124` reaches 28 T with current in GR2 and an insert factor
of 7.33. Its insert is probably missing.

## Lag method (decided 2026-12-07)

### Decision

1. **Remove the drift.** The time since the start of **each** Overview file is
   divided by 1.001732, before the files of a record are joined (the drift
   starts again at each file).
2. **One offset per pupitre file**, by least squares on the current over
   ±600 s; tried again one hour away when the fit is poor.
3. **Store** the offset, the drift used and the residual of each file.
4. **In the lag step only.** The TDMS reader keeps returning the times
   declared in the file.

This replaces the constant lag by least squares over ±300 s recommended on
2026-11-18 (ROADMAP Q15).

### The drift is in the files, not in their reading

magnet-scipy found that pigbrother time runs fast by 0.173 % (6.23 s/h) within
a file, the same on M8, M9 and M10, Overview and Archive. Both projects read
TDMS files with python_magnetrun, so the reading was checked on 2026-12-07:

- `t = i · wf_increment + wf_start_offset` (`addTdmsTime`): the step comes from
  the file (1 s, 1/120 s, 1/4800 s). Only the offset is set by file type
  (0.5 s Overview, 1/240 s Archive), which cannot produce a drift.
- On 3 Overview files (2020, 2024, 2026) the reader returns exactly the stored
  values, none lost or repeated.
- **Mains frequency**, raw files read with nptdms: in 81 Default and ManuelTrig
  captures of M8, M9 and M10 (2013–2026), the 50 Hz grid appears at
  49.9135 ± 0.0026 Hz. A step 0.1732 % too long predicts 49.9135 Hz; a correct
  one, 50 Hz. This uses no computer clock and no pupitre data.
- Write time of 437 Archive files: earlier than the nominal end by 6.0 s per
  hour of recording (95 % interval 5.6–6.2). Inconclusive on Overview files,
  which are written after a delay that depends on their length.

So pigbrother samples at about 4808 Hz and declares 4800 Hz. Default and
ManuelTrig files are affected too.

**Is the drift constant?** Short-time Fourier transform of the mains line in
two M9 Archive files (120 Hz, 2 min windows, the 53 fast channels combined,
2026-12-07):

| File | Duration | Line (median) | Step error | Spread between windows |
|---|---|---|---|---|
| `M9_Archive_261104-1818` | 4.2 h | 49.917 Hz | 0.166 % | 19 mHz |
| `M9_Archive_261028-1741` | 4.6 h | 49.923 Hz | 0.154 % | 17 mHz |

The hourly medians stay within 49.91–49.93 Hz: no variation beyond what the
grid itself does (about ±20 mHz, 0.04 %). The method sees the clock and the
grid together, so it cannot show smaller clock variations, and one file gives
the drift to about ±0.02 % only. The current ramps against Cirrus or the
pupitre are more sensitive (a straight line within 0.1 s over several hours,
magnet-scipy). One channel alone is too weak: the spread rises to 70–90 mHz.
A constant ratio is justified.

### Why a constant lag is not enough

On `magnetdb-2026-11-16-m8hybrid.duckdb` (4 233 pupitre / Overview pairs), the
drift over the common time exceeds 6 s for half of the pairs and 30 s for 22 %.
On `M9_Overview_260508-0900` the lag grows from 0 to 49 s: the +33 s measured
before is an average; the offset is −0.2 s once the drift is removed.

Test on 181 pairs of at least 30 min common time (M8 25, M9 90, M10 66; 2019–2026,
records with one Overview file), medians:

| Method | Residual on the current (rms) | p95 of the relative difference (rows above 1 T) |
|---|---|---|
| `resample_1s` (current code; 30 of the pairs) | 174 A | — |
| least squares, constant lag, ±300 s | 61 A | 3.1 % |
| **drift removed, then least squares** | **9 A** | **0.24 %** |

- Removing the drift is better on 99 % of the pairs; p95 is below 1 % for 95 %
  of them, against 10 % with a constant lag.
- The median lag given by `resample_1s` is 0 s, where least squares gives
  21 s: the bias seen on synthetic data is confirmed.

### Offsets, and the search range

| Period | Offset after drift removal (pupitre time + offset = pigbrother time) |
|---|---|
| M9, M10, most periods | within about 1 s |
| 2020 Q1 | +221 s, both housings |
| 14 May – 16 June 2020 | **−3378 s**: +222 s, and the summer-time hour missing on the pigbrother clock. Fitted on 3 files; 29 Overview files (M9 20, M10 9) have their pupitre file about 56 min later |
| 2022 | pupitre clocks walking, up to some ±200 s |
| from mid-2026 | pigbrother clock sliding by about −1 s/day, with resets; down to −33 s |
| M8, 2022–2026 | wanders between −253 and +170 s in the sample (−191 s on 2026-10-30) |

Hence ±600 s, and the second search one hour away.

### Limits and open points

- The p95 above is on the **current**; for the field, see the
  [full run](#full-run-2026-12-07).
- 1.001732 is the value since late 2020; before, magnet-scipy finds 0.170 %, a
  difference of about 0.1 s/h.
- Not checked: Spike files (1 s, too short for the mains test) and the Hybrid
  clock (#27).
- The stored times of Overview files (`operationaldata.t_start` / `t_end`) have
  two errors: the start is the minute of the file name (37 s early, median of
  627 files), and the duration uses the declared step. The end is off by −16 s
  (median; 90 % between −58 and +32 s), more when the clock itself is wrong.
  They are used to attach files to records (ROADMAP A37).
