# Demos

Standalone demo scripts for the student MagnetDB DuckDB.

They import the `magnetdb_duckdb` package, so install it first
(`uv pip install -e ./to_duckdb`, see `../README.md`); they then run from any
directory. `--db` defaults to the most recently modified
`to_duckdb/magnetdb-*.duckdb` (`--help` shows which one), **for reading
only**: a run that writes (`users_table_demo.py` except `--list`/`--view`,
`find_research_area_candidates.py --apply-tech-staff`) stops with a usage
error unless `--db` is given. `Data/...` defaults are the repository's `Data/`
folder, wherever the script is run from. The shared option handling is in
`magnetdb_duckdb.cli_helpers`.

---

## users_table_demo.py

Builds and populates the `users` table from `Data/EXPERIENCES_LOG.csv`,
fuzzy-matched against a proposals CSV (`Data/proposals.csv` by
default) to fill in `research_area`, `call_number`, `access_mode`, `country`,
and `local_contact`. The "internal"/"external" variants of a housing
(e.g. `M9i`/`M9e`) count as one housing: overlapping sessions of the same
acronym on one housing become a single `users` row spanning all of them,
whatever the variant; sessions of different acronyms are never merged.
Before building rows, per-row acronym typos in the log are fixed from
`acronym_corrections.csv` (next to the script, override with
`--corrections`). Each correction targets one log row by its `hstart`
(the log's `HStart`, with milliseconds), `magnet` and current `acronym`,
and must give a `reason`; duplicate rows,
an empty `reason`, or a `corrected_acronym` that appears nowhere in the
log abort the run. Applied corrections are printed, and a correction that
matches no row only warns (e.g. once the row is fixed upstream). By
default the table's contents are fully replaced; pass `--sync` to instead
add only new rows and correct mismatched existing ones in place (leaving
`experiments_ids`/`overview_records_ids` untouched). After (re)populating,
the script backfills `experiments_ids` by matching each row's housing and
`[hstart, hstop]` range against `experiments`' file-embedded timestamp
(experiments left unlinked then get a `--margin`-minute fallback, 5 by
default: linked to the nearest row only when the rows within the margin
all belong to one acronym; exact links are never changed), and
`overview_records_ids` the same way against `overview_records.t0` —
converted from UTC (its storage timezone) to Europe/Paris local time
before comparing, since `hstart`/`hstop` are naive Europe/Paris local
time — pass `--no-link` to skip both steps. Pass `--link-only` to skip
the CSV rebuild entirely and just re-run that backfill against the
table's current contents (e.g. after populating new
`experiments`/`overview_records` rows with nothing changed on the
users/sessions side) — mutually exclusive with `--sync` and `--no-link`.
Pass `--housing M9 M10` to restrict rebuilding to those housings; sessions
for any other housing are skipped, and in full-replace mode only the
listed housings' existing `users` rows are deleted before reinserting —
other housings' rows are left untouched. Mutually exclusive with
`--link-only`. Not wired into `magnetdb.py populate` yet — run standalone
from the repository root.

Linking prints a detailed coverage report: `users` records with
`hstop IS NULL` (unlinkable — only closed sessions are matched) per
housing; matched/unmatched `experiments_ids`/`overview_records_ids`
counts with a per-housing `matched / total (%)` breakdown; how many
*distinct* `experiments`/`overview_records` rows got linked at all, per
housing, against the total available; rows linked to neither table, per
housing; and how many `sources_pupitre` entries inside `overview_records`
are also reflected in `experiments`, per housing and year. Pass
`--no-rows` to keep the summary counts/breakdowns but suppress the full
per-row listings.

```bash
python to_duckdb/demos/users_table_demo.py --db to_duckdb/test-magnetdb.duckdb
python to_duckdb/demos/users_table_demo.py --db to_duckdb/test-magnetdb.duckdb --from 2020-01-01
python to_duckdb/demos/users_table_demo.py --db to_duckdb/test-magnetdb.duckdb --fuzzy-cutoff 0.8 --sample 10
python to_duckdb/demos/users_table_demo.py --db to_duckdb/test-magnetdb.duckdb --housing M9 M10
python to_duckdb/demos/users_table_demo.py --db to_duckdb/test-magnetdb.duckdb --sync
python to_duckdb/demos/users_table_demo.py --db to_duckdb/test-magnetdb.duckdb --no-link
python to_duckdb/demos/users_table_demo.py --db to_duckdb/test-magnetdb.duckdb --link-only
python to_duckdb/demos/users_table_demo.py --db to_duckdb/test-magnetdb.duckdb --link-only --no-rows
python to_duckdb/demos/users_table_demo.py --db to_duckdb/test-magnetdb.duckdb --link-only --margin 0
python to_duckdb/demos/users_table_demo.py --list
python to_duckdb/demos/users_table_demo.py --view GSO02
```

| Flag | Default | Description |
|---|---|---|
| `--db` | newest `to_duckdb/magnetdb-*.duckdb`, for `--list`/`--view` only | Target DuckDB file; required by every mode that writes |
| `--log` | repository `Data/EXPERIENCES_LOG.csv` | Input EXPERIENCES_LOG CSV |
| `--proposals` | repository `Data/proposals.csv` | Input proposals CSV |
| `--from` | none (no filtering) | Discard entries before this date (Europe/Paris local time), e.g. `2020-01-01` |
| `--fuzzy-cutoff` | `0.8` | `difflib` similarity cutoff for fuzzy acronym matching |
| `--corrections` | `demos/acronym_corrections.csv` | Per-row EXPERIENCES_LOG acronym corrections (`hstart,magnet,acronym,corrected_acronym,reason`) |
| `--margin` | `5` | Fallback window [min] around `[hstart, hstop]` for experiments no row contains exactly; `0` disables it |
| `--sample` | `20` | Number of resulting `users` rows to print |
| `--housing` | `ALL` (no filtering) | Restrict rebuilding to these housings (e.g. `M9 M10`); other housings' existing rows are left untouched in full-replace mode. Mutually exclusive with `--link-only` |
| `--sync` | off (full replace) | Add new rows and fix mismatched existing rows instead of replacing the whole table's contents |
| `--no-link` | off (linking runs) | Skip backfilling `experiments_ids`/`overview_records_ids` after (re)populating |
| `--link-only` | off | Skip the CSV rebuild entirely; just re-run the `experiments_ids`/`overview_records_ids` backfill against the table's current contents. Mutually exclusive with `--sync`/`--no-link` |
| `--no-rows` | off (rows shown) | Skip the full per-row listings in the coverage/unlinked reports (summary counts and breakdowns are always printed) |
| `--list` | off | List the distinct acronyms in `users` and exit (read-only) |
| `--view [ACRONYM]` | off | Show all users, or one acronym's detail, and exit (read-only) |

---

## find_research_area_candidates.py

Helps resolve `users` rows with `research_area IS NULL`. Splits them into
two buckets:

- **Tech Staff**: acronym is `"EXPLOIT."`, contains `"test"`, or starts
  with `"mainten"` (MAINTENANCE codes, including the typo `MAINTENABCE`), all
  case-insensitive — internal LNCMI exploitation, testing and maintenance
  sessions, never backed by a real proposal. Reported only by default; pass
  `--apply-tech-staff` to write `research_area = "LNCMI Tech Staff"` for
  these rows (only `research_area` is touched).

  The build applies it as its last step, `tech-staff`
  (`scripts/build_from_scratch.sh`), because rewriting `users` drops the tag:
  `users_table_demo.py` (default mode and `--sync`) ends with a warning and the
  `--apply-tech-staff` command to run, and a build run that rebuilds `users`
  without `tech-staff` (e.g. `--from users --to users`) ends with a warning and
  `scripts/build_from_scratch.sh --from tech-staff --db <DB>`.
- **Candidate search**: the remaining genuinely-unmatched acronyms
  (`research_area`/`call_number`/`access_mode` all `NULL`) are searched
  against `proposals.csv` for proposals whose date coverage (exact
  `Experiment Start/End Date`, or `Experiment Year` when dates are blank)
  overlaps that acronym's session `hstart`/`hstop`, ranked by acronym
  similarity (`difflib.SequenceMatcher` ratio). Read-only — prints
  candidates for manual review, never writes.

```bash
python to_duckdb/demos/find_research_area_candidates.py
python to_duckdb/demos/find_research_area_candidates.py --apply-tech-staff --db to_duckdb/test-magnetdb.duckdb
python to_duckdb/demos/find_research_area_candidates.py --acronym GSO02
python to_duckdb/demos/find_research_area_candidates.py --top 5 --min-score 0.5
```

| Flag | Default | Description |
|---|---|---|
| `--db` | newest `to_duckdb/magnetdb-*.duckdb` | Target DuckDB file |
| `--proposals` | repository `Data/proposals.csv` | Input proposals CSV |
| `--top` | `10` | Maximum candidates printed per acronym |
| `--acronym` | none (all acronyms) | Restrict the candidate search to a single acronym |
| `--min-score` | `0.0` | Minimum acronym-similarity score for a candidate to be shown |
| `--apply-tech-staff` | off (dry run) | Write `research_area='LNCMI Tech Staff'` for the tech-staff bucket (EXPLOIT., *test* and MAINTENANCE acronyms); requires an explicit `--db` |

---

## find_linking_candidates.py

Companion to `find_research_area_candidates.py`. For `users` rows with no
`experiments_ids` (resp. no `overview_records_ids`), searches same-housing
`experiments` (resp. live `overview_records`) for the nearest file(s) by
the timestamp embedded in the filename, and scores them by proximity to
`[hstart, hstop]`. Both the pupitre filename
(`"YYYY.MM.DD - HH:MM:SS.txt"`) and the Overview filename
(`"<housing>_Overview_YYMMDD-HHMM"`) embed Europe/Paris local time
directly, same as `hstart`/`hstop` — this reads the raw filename rather
than the `overview_records.t0` column (which is stored in UTC), so no
timezone conversion is needed. Distance `0` means the candidate's
timestamp falls inside `[hstart, hstop]`; otherwise it's the time to the
nearer window edge, converted to a score (`1 / (1 + distance_hours)`).
Read-only — prints candidates for manual review, never writes.

```bash
python to_duckdb/demos/find_linking_candidates.py
python to_duckdb/demos/find_linking_candidates.py --acronym GIS0122
python to_duckdb/demos/find_linking_candidates.py --top 5 --max-distance-hours 6
```

| Flag | Default | Description |
|---|---|---|
| `--db` | newest `to_duckdb/magnetdb-*.duckdb` | Target DuckDB file |
| `--top` | `3` | Maximum candidates printed per row |
| `--max-distance-hours` | `24.0` | Only show candidates within this many hours of the session window |
| `--acronym` | none (all acronyms) | Restrict the search to a single acronym |

---

## report_experiments_linking.py

The experiments-side view of linking, run after `users_table_demo.py`.
Two read-only reports:

- **Unlinked experiments**: per housing, how many experiments since
  `--from` appear in no `users.experiments_ids`, then one line per file
  with the nearest same-housing session (acronym and signed distance in
  minutes: negative = before `hstart`, positive = after `hstop`) and any
  other housing with a session covering that time.
- **Clock drift**: per session, the offset of the nearest experiment file
  (within ±90 min) from `hstart`, summarised as median [q25, q75] per
  housing and year. Normally the first file starts a few minutes *after*
  `hstart`; sessions whose file starts more than `--drift-threshold`
  minutes *before* it are listed, as they suggest the acquisition PC clock
  lags behind EXPERIENCES_LOG (seen on M5 in 2023–2026). Nothing is
  corrected.

```bash
python to_duckdb/demos/report_experiments_linking.py
python to_duckdb/demos/report_experiments_linking.py --housing M5
python to_duckdb/demos/report_experiments_linking.py --drift-threshold 10 --no-rows
```

| Flag | Default | Description |
|---|---|---|
| `--db` | newest `to_duckdb/magnetdb-*.duckdb` | Target DuckDB file |
| `--housing` | `ALL` | Restrict both reports to these housings |
| `--from` | `2018-01-01` | Ignore experiments/sessions before this date |
| `--drift-threshold` | `5` | Flag sessions whose nearest file starts more than this many minutes before `hstart` |
| `--no-rows` | off (rows shown) | Print only the summaries |

---

## list_users_unlinked.py

Prints `users` rows where both `experiments_ids` and `overview_records_ids`
are `NULL` — i.e. sessions that couldn't be linked to any `experiments` or
`overview_records` row.

```bash
python to_duckdb/demos/list_users_unlinked.py
python to_duckdb/demos/list_users_unlinked.py --db to_duckdb/test-magnetdb.duckdb
```

| Flag | Default | Description |
|---|---|---|
| `--db` | newest `to_duckdb/magnetdb-*.duckdb` | Target DuckDB file |

---

## list_experiments_ts.py

Prints every `experiments` row's `file` next to the timestamp parsed from it
(`crud._EXP_FILE_TS`, the pupitre `"YYYY.MM.DD - HH:MM:SS"` pattern), in
`experiments.id` order; `None` when the filename does not match. Read-only.

```bash
python to_duckdb/demos/list_experiments_ts.py
```

| Flag | Default | Description |
|---|---|---|
| `--db` | newest `to_duckdb/magnetdb-*.duckdb` | Target DuckDB file |

---

## magnet-assembly-history.py

Prints the assemblies a magnet has been part of, in commissioning order:
assembly, housing, status, the magnet's window
(`COALESCE(assembly_magnets.commissioned_at, assemblies.commissioned_at)` →
the same for `decommissioned_at`) and `n_exp`, the number of experiments of
the whole assembly. Exits with status 1 if the magnet is unknown. Read-only.

```bash
python to_duckdb/demos/magnet-assembly-history.py --magnet M10Bitters
```

| Flag | Default | Description |
|---|---|---|
| `--magnet` | *(required)* | Magnet name (`magnets.name`) |
| `--db` | newest `to_duckdb/magnetdb-*.duckdb` | Target DuckDB file |

---

## list_proposal_keywords.py

Prints the sorted distinct non-empty values of some `proposals.csv` columns,
to spot typos and variants before relying on them as enums (e.g. the
`Supra`/`Supra` exclusion in `users_table_demo.py`). Reads only the CSV, no
database.

```bash
python to_duckdb/demos/list_proposal_keywords.py
python to_duckdb/demos/list_proposal_keywords.py --columns Type
```

| Flag | Default | Description |
|---|---|---|
| `--proposals` | repository `Data/proposals.csv` | Input proposals CSV |
| `--columns` | `Type` `Access Mode` `Research Area` | CSV columns to list values for |

---

## plot_magnet_stress.py

Plots magnetic field and hoop stress for a magnet across a given list of
experiments. For each `--experiments` entry: loads the raw pupitre file via
`python_magnetrun.MagnetRun.load_mrun()` (same call the dashboard's File
Viewer page uses) and plots its `Field` [T] channel, then looks up
`hoop_stress_processed.parquet_path` for that experiment and, **only if the
Parquet file already exists on disk**, loads it and plots the hoop-stress
[MPa] columns for the magnet's parts (`magnet_parts`/`parts`). No hoop-stress
computation is performed — if the Parquet is missing (recorded or not), that
panel is skipped with a hint pointing at `magnetdb.py hoop-stress compute`.
Missing experiments, missing pupitre files, or a magnet with no parts are all
skipped with a warning rather than raising. One PNG (Field on top, hoop
stress on bottom, sharing the time axis) is saved per experiment.

```bash
python to_duckdb/demos/plot_magnet_stress.py --magnet M19061901 \
    --experiments "2019.06.19 - 17:00:45" "2019.06.19 - 17:04:21"
python to_duckdb/demos/plot_magnet_stress.py --magnet M19061901 \
    --experiments "2019.06.20 - 14:36:30" --db to_duckdb/test-magnetdb.duckdb \
    --output-dir stage/
```

| Flag | Default | Description |
|---|---|---|
| `--magnet` | *(required)* | Magnet name (`magnets.name`) |
| `--experiments` | *(required)* | One or more experiment names (`experiments.name`) |
| `--db` | newest `to_duckdb/magnetdb-*.duckdb` | Target DuckDB file |
| `--output-dir` | `.` | Directory to save PNG figures into |

---

## plot_magnet_fatigue.py

Plots rainflow fatigue cycles for a magnet's parts across a given list of
experiments, reading the already-persisted `hoop_stress_fatigue` (per-part
cycle totals) and `hoop_stress_fatigue_bins` (per-part rainflow range-bin
matrix) tables written by `magnetdb.py hoop-stress compute`. No fatigue
computation is performed here — pairs with no rows in either table are
skipped with a hint pointing at that command.

`--parts` is optional: when omitted (or empty), it defaults to every part of
`--magnet` whose type is `helix`, `bitter`, or `supra`; when given
explicitly, the same type filter is applied and anything else (wrong type,
or not found in `parts`) is dropped with a warning.

For each part, three PNGs are produced (all given experiments combined onto
a single figure each): `fatigue_cycles_<magnet>_<part>.png` (cycle count per
experiment), `fatigue_histogram_<magnet>_<part>.png` (cycle histogram over
stress-range bins, grouped by experiment), and
`fatigue_combined_<magnet>_<part>.png` (the same histogram summed across the
whole experiment list). A cycle-count table (experiments x parts, with
row/column totals and a grand-total `TOTAL` row) is printed to stdout.

```bash
python to_duckdb/demos/plot_magnet_fatigue.py --magnet M9Bitters \
    --experiments "2023.06.09 - 09:43:40" "2023.06.09 - 10:21:37"
python to_duckdb/demos/plot_magnet_fatigue.py --magnet M9Bitters \
    --parts M9Be --experiments "2023.06.09 - 09:43:40" \
    --db to_duckdb/test-magnetdb.duckdb --output-dir stage/
```

| Flag | Default | Description |
|---|---|---|
| `--magnet` | *(required)* | Magnet name (`magnets.name`) |
| `--experiments` | *(required)* | One or more experiment names (`experiments.name`) |
| `--parts` | all `helix`/`bitter`/`supra` parts of `--magnet` | Part names (`parts.name`) to analyze, restricted to `helix`/`bitter`/`supra` types |
| `--db` | newest `to_duckdb/magnetdb-*.duckdb` | Target DuckDB file |
| `--output-dir` | `.` | Directory to save PNG figures into |

---

## archive_magnet_data.py

Builds a `.tar.xz` of every data file recorded while a magnet was part of an
assembly. The magnet's history comes from `assembly_magnets`; per assembly
the window is `COALESCE(assembly_magnets.commissioned_at,
assemblies.commissioned_at)` → `COALESCE(assembly_magnets.decommissioned_at,
assemblies.decommissioned_at)`, where a NULL end means "until now" (bounds
inclusive; commission dates read in `--db-tz`). Inside each window it
collects the assembly's `experiments` (dated by the Europe/Paris timestamp
in the pupitre filename) and live `overview_records` (`merged_into IS NULL`,
dated by `t0` in UTC) with all files of their `sources_*` columns. Records
whose date cannot be determined are excluded with a warning;
`sources_hybrid_*`/`sources_*_runlog` files are skipped (no on-disk layout
defined yet, see `../PLAN_archive_magnet_hybrid_runlog.md`).

Archive members keep their path relative to the records root
(`srv-data-install/<housing>/…txt`, `pbsurv/<housing>/<Overview|Fichiers_*>/…tdms`),
so the archive extracts straight into a records tree. Each file is stored
once even when several records reference it. Files missing on disk are
listed and skipped; the script exits non-zero if none exist. Compression is
xz (better than zstd on TDMS files, see `../PLAN_archive_magnet_data.md`),
via the system `xz -T0` when available, else Python's single-threaded
`lzma`. Two manifests are appended at the archive root:

- `MANIFEST_<magnet>.md5` — `md5sum -c` format; after extracting, run
  `md5sum -c MANIFEST_<magnet>.md5` to verify every file.
- `MANIFEST_<magnet>.csv` — provenance, one row per (record, file):
  `assembly, record_kind, record_name, source_type, path, size_bytes, md5,
  status` (`archived`/`missing`).

```bash
python to_duckdb/demos/archive_magnet_data.py --magnet M10Bitters --dry-run
python to_duckdb/demos/archive_magnet_data.py --magnet M19061901 \
    --db to_duckdb/magnetdb.duckdb --output stage/M19061901.tar.xz
tar -xJf stage/M19061901.tar.xz -C /path/to/records && \
    (cd /path/to/records && md5sum -c MANIFEST_M19061901.md5)
```

| Flag | Default | Description |
|---|---|---|
| `--magnet` | *(required)* | Magnet name (`magnets.name`) |
| `--db` | newest `to_duckdb/magnetdb-*.duckdb` | Target DuckDB file |
| `--db-tz` | `UTC` | Timezone of `commissioned_at`/`decommissioned_at` in the DB |
| `--records-base` | parent of python_magnetrun's `PUPITRE_DATA_DIR` | Root of the records tree |
| `--output` | `<magnet>.tar.xz` | Output archive |
| `--level` | `6` | xz compression preset (0–9) |
| `--dry-run` | off | Print the selection and the CSV manifest to stdout; write no archive |

---

## magnet_first_signatures.py

Prints, for each magnet, the `Field` signature of its first "real"
experiment. A magnet's experiments are those of the assemblies that contain
it (`assembly_magnets`), tried in order of experiment name. An experiment is
skipped while it is too short (`--min-duration`) or its field never exceeds
`--min-field`: the first file of a new magnet is often a run without field.
The next one is then tried, up to `--max-tries`. Only `Date`, `Time` and
`Field` are read to test these rules; the chosen file is loaded with
`python_magnetrun.MagnetRun.load_mrun()`.

The signature comes from python_magnetrun:
`Signature.from_mdata(md, "Field", "t", threshold)` then `compact()`, which
merges consecutive identical regimes. It is a string of regimes `U` (up),
`P` (plateau) and `D` (down). A sample is `U` or `D` when the field changes by
at least `--threshold` since the previous sample, so with pupitre files
(1 Hz) the threshold is a ramp rate in T/s: **slower ramps are seen as
plateaux**. A file ramped at 1–3 T/min then gives a single `P` although its
field goes up to 10 T. Such entries are flagged ⚠ and rerun at the
`--fallback` thresholds in a second table. No single threshold fits every
file: too high hides slow ramps, too low merges the steps of a staircase
(plateau noise counts as a ramp).

Repeated units are compressed: `(PU)33` = 33 times `PU`, `(PUPD)12` = 12
times `PUPD`. A long staircase such as `(PU)33(PD)32` (setpoints held one
after the other) is typical of the reference-resistance measurements made
when a new magnet is commissioned. The 2014 / 2018 rows are each housing's
first recorded file, not a commissioning. Both tables are printed to stdout
as Markdown.

```bash
python to_duckdb/demos/magnet_first_signatures.py --db to_duckdb/magnetdb-2026-10-08.duckdb
python to_duckdb/demos/magnet_first_signatures.py --db to_duckdb/magnetdb-2026-10-08.duckdb \
    --magnet M25012001 M19020601 --min-field 1.5 --fallback 0.03 0.02
```

| Flag | Default | Description |
|---|---|---|
| `--db` | newest `to_duckdb/magnetdb-*.duckdb` | Target DuckDB file |
| `--records-base` | parent of python_magnetrun's `PUPITRE_DATA_DIR` | Root of the records tree; pupitre files in `<records-base>/srv-data-install/<housing>/` (an absolute `experiments.file` is used as is) |
| `--min-duration` | `120` | [s] files shorter than this are skipped |
| `--min-field` | `1.0` | [T] the field must exceed this |
| `--threshold` | `0.1` | [T per sample] signature threshold (T/s at 1 Hz) |
| `--fallback` | `0.05 0.02 0.01 0.005` | [T per sample] thresholds tried for single-`P` entries |
| `--max-tries` | `300` | Experiments tried per magnet |
| `--magnet` | all magnets | Only these magnets (`magnets.name`) |

---

## find_experiments_by_signature.py

Finds experiments whose `Field` signature matches a pattern and whose
highest plateau is in a given field range and lasts long enough. An
experiment matches when:

1. if `--pattern` is given, its compacted signature (`U`/`P`/`D` string,
   same computation as `magnet_first_signatures.py`) **fully** matches that
   regular expression; without `--pattern` any signature is accepted;
2. its *max plateau*, the `P` regime with the highest mean field, has a
   mean field in `[--bmin, --bmax]` [T];
3. that plateau lasts at least `--min-plateau` [s].

Pattern examples: `P?(UP)+(DP)*DP?` is a staircase (`UPUP…UP` up to the
top plateau, then `DPD…PD` back down, with optional zero-field plateaux at
both ends); `P?UPDP?` is a single plateau; `P?(UP)+D.*` is a staircase up,
anything after.

No signature is stored in the DB (`overview_records.signatures` is empty),
so the pupitre file of each candidate is loaded, which takes about 0.7 s per
file on the records mount. To keep that small, a SQL pre-filter on
`exp_run_scalars` loads only experiments with `field_max` in
`[bmin, bmax + overshoot]` and `duration_field_on_s >= min_plateau`; narrow
it further with `--housing`, `--assembly`, `--from`/`--to` and `--limit`.

As in `magnet_first_signatures.py`, `--threshold` is a ramp rate at 1 Hz:
ramps slower than it are seen as plateaux, so a slow staircase may come out
as a single `P` and miss the pattern. Lower it for such files. Read-only:
prints a Markdown table and a count summary (candidates, loaded, pattern
matches, final matches); unreadable files are reported on stderr and
skipped.

```bash
python to_duckdb/demos/find_experiments_by_signature.py \
    --db to_duckdb/magnetdb-2026-11-16.duckdb --housing M9 \
    --pattern 'P?(UP)+(DP)*DP?' --bmin 30 --bmax 32 --min-plateau 300
python to_duckdb/demos/find_experiments_by_signature.py \
    --db to_duckdb/magnetdb-2026-11-16.duckdb --housing M9 \
    --bmin 30 --bmax 32 --min-plateau 300
python to_duckdb/demos/find_experiments_by_signature.py \
    --db to_duckdb/magnetdb-2026-11-16.duckdb --pattern 'P?UPDP?' \
    --bmin 35 --bmax 37 --from 2024-01-01 --to 2025-01-01
```

| Flag | Default | Description |
|---|---|---|
| `--db` | newest `to_duckdb/magnetdb-*.duckdb` | Target DuckDB file |
| `--records-base` | parent of python_magnetrun's `PUPITRE_DATA_DIR` | Root of the records tree; pupitre files in `<records-base>/srv-data-install/<housing>/` |
| `--pattern` | none (any signature) | Regex the whole compacted signature must match, e.g. `P?(UP)+(DP)*DP?` for a staircase |
| `--bmin` | *(required)* | [T] lower bound of the max-plateau mean field |
| `--bmax` | *(required)* | [T] upper bound of the max-plateau mean field |
| `--min-plateau` | `60` | [s] minimum duration of the max plateau |
| `--overshoot` | `0.5` | [T] `field_max` may exceed `--bmax` by this in the SQL pre-filter |
| `--threshold` | `0.1` | [T per sample] signature threshold (T/s at 1 Hz) |
| `--housing` | all | Only these housings |
| `--assembly` | all | Only these assemblies (`assemblies.name`) |
| `--from` / `--to` | none | Only experiments with a name timestamp on/after `--from` and before `--to` |
| `--limit` | none | At most this many candidates are loaded |

---

## compare_overview_pupitre_energy.py

Per live `overview_records` row, compares the overview TDMS `Infos/Energy`
[MWh] summed over `sources_overview` with the `exp_run_scalars.energy_j` of
the experiments matching `sources_pupitre` (by assembly and file name),
converted to MWh. `sources_overview` holds bare filenames, looked up under
`<records-base>/pbsurv/<housing>/Overview/`. Files that fail to load,
unmatched pupitre files and experiments without `energy_j` are counted per
row. Read-only.

```bash
python to_duckdb/demos/compare_overview_pupitre_energy.py --assembly M10_A210721_00
python to_duckdb/demos/compare_overview_pupitre_energy.py --csv energy_compare.csv
```

| Flag | Default | Description |
|---|---|---|
| `--db` | newest `to_duckdb/magnetdb-*.duckdb` | Target DuckDB file |
| `--assembly` | all | Only this assembly's overview records |
| `--records-base` | parent of python_magnetrun's `PUPITRE_DATA_DIR` | Root of the records tree |
| `--csv` | none | Also write the table to this CSV file |

---

## Building `Data/unmatched_users.csv`

This file is a report of `EXPERIENCES_LOG` acronyms that `users_table_demo.py`
could not match to any proposal — useful for spotting genuine typos that fell
outside `--fuzzy-cutoff`, versus codes that were never real proposal acronyms
(test/maintenance codes, etc.). It's a manual recipe run against an existing
populated `users` table, not a saved script.

Note: `find_research_area_candidates.py` above automates finding candidates
for this same unmatched set (same base query as step 1, and the same
fuzzy-score technique as step 3), but does date/year-based proposal matching
rather than producing a flat CSV. Use this recipe instead when you
specifically want a standalone `Data/unmatched_users.csv` file (e.g. to share
or filter further by hand).

**1. Base report** — one row per unmatched acronym, with the magnets used,
session count, and session date range:

```python
import csv
import re
from datetime import datetime

import duckdb

HLOG_TS_RE = re.compile(r"^(\d{1,2}/\d{1,2}/\d{2})\s+(\d{1,2}:\d{2}:\d{2}\.\d+)\s*(AM|PM)?$")


def parse_hlog_ts(raw: str):
    """Parse HStart/HStop: 24h time with a spurious trailing AM/PM tag."""
    raw = raw.strip()
    m = HLOG_TS_RE.match(raw)
    if not m:
        return None
    date_part, time_part, _ampm = m.groups()
    try:
        return datetime.strptime(f"{date_part} {time_part}", "%m/%d/%y %H:%M:%S.%f")
    except ValueError:
        return None


con = duckdb.connect("to_duckdb/test-magnetdb.duckdb", read_only=True)
rows = con.execute(
    "SELECT acronym, housing FROM users "
    "WHERE research_area IS NULL AND call_number IS NULL AND access_mode IS NULL"
).fetchall()
con.close()

unmatched = {acronym: housing for acronym, housing in rows}
session_count = {a: 0 for a in unmatched}
first_hstart = {a: None for a in unmatched}
last_hstop = {a: None for a in unmatched}

with open("Data/EXPERIENCES_LOG.csv", newline="", encoding="utf-8") as f:
    for row in csv.DictReader(f):
        acronym = row["UserCode"].strip()
        if acronym not in unmatched:
            continue
        session_count[acronym] += 1

        ts = datetime.fromisoformat(row["timestamp"].strip())
        if first_hstart[acronym] is None or ts < first_hstart[acronym]:
            first_hstart[acronym] = ts

        hstop = parse_hlog_ts(row["HStop"])
        if hstop is not None and (last_hstop[acronym] is None or hstop > last_hstop[acronym]):
            last_hstop[acronym] = hstop

with open("Data/unmatched_users.csv", "w", newline="", encoding="utf-8") as f:
    writer = csv.writer(f)
    writer.writerow(["acronym", "magnets", "session_count", "first_hstart", "last_hstop"])
    for acronym in sorted(unmatched):
        writer.writerow(
            [
                acronym,
                ";".join(unmatched[acronym]),
                session_count[acronym],
                first_hstart[acronym].isoformat(sep=" ") if first_hstart[acronym] else "",
                last_hstop[acronym].isoformat(sep=" ") if last_hstop[acronym] else "",
            ]
        )
```

**2. Date filter** — keep only rows with `first_hstart` on or after a cutoff
(e.g. `2018-01-01`):

```python
import csv

cutoff = "2018-01-01"
with open("Data/unmatched_users.csv", newline="", encoding="utf-8") as f:
    reader = csv.reader(f)
    header = next(reader)
    rows = [r for r in reader if r[3] >= cutoff]

with open("Data/unmatched_users.csv", "w", newline="", encoding="utf-8") as f:
    writer = csv.writer(f)
    writer.writerow(header)
    writer.writerows(rows)
```

**3. Fuzzy-score enrichment** — add `closest_proposal_acronym`/`fuzzy_score`
(no cutoff this time) to show how close each unmatched acronym came to a real
proposal acronym:

```python
import csv
import difflib

with open("Data/proposals.csv", newline="", encoding="utf-8-sig") as f:
    candidates = sorted({row["Acronym"].strip() for row in csv.DictReader(f) if row["Acronym"].strip()})

with open("Data/unmatched_users.csv", newline="", encoding="utf-8") as f:
    reader = csv.reader(f)
    header = next(reader)
    rows = list(reader)

out_rows = []
for row in rows:
    acronym = row[0]
    close = difflib.get_close_matches(acronym, candidates, n=1, cutoff=0.0)
    best = close[0] if close else ""
    score = difflib.SequenceMatcher(None, acronym, best).ratio() if best else 0.0
    out_rows.append(row + [best, f"{score:.3f}"])

with open("Data/unmatched_users.csv", "w", newline="", encoding="utf-8") as f:
    writer = csv.writer(f)
    writer.writerow(header + ["closest_proposal_acronym", "fuzzy_score"])
    writer.writerows(out_rows)
```
