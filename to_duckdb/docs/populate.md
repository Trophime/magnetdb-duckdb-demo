# Populating data tables — `magnetdb.py populate`

`magnetdb.py populate` fills the file-level tables from the filesystem or from pre-computed JSON summaries. All subcommands take `--db` (default `test-magnetdb.duckdb`) and, except `overview-records-from-json` and `overview-records-infer`, one or more assembly names (`--assembly`) **or** `--all` to process every assembly in the DB. They need `python_magnetrun`.

---

## `populate operationaldata`

Scans the storage server for TDMS and pupitre TXT files within each assembly's operational window and registers them in the `operationaldata` table. File IDs are assigned automatically via a database sequence.

```bash
# Dry run — preview file counts without writing
python magnetdb.py populate operationaldata --assembly M10_A250429_00 --dry-run

# Scan all types for one assembly
python magnetdb.py populate operationaldata --assembly M10_A250429_00 --db student.duckdb

# Restrict to specific types
python magnetdb.py populate operationaldata --assembly M10_A250429_00 --type Archive Overview

# Process all assemblies in the DB
python magnetdb.py populate operationaldata --all --db student.duckdb

# DB timestamps stored as French local time instead of UTC
python magnetdb.py populate operationaldata --all --db-tz Europe/Paris
```

| Option | Default | Description |
|--------|---------|-------------|
| `--assembly ASSEMBLY` | — | Assembly name to process (repeat for multiple) |
| `--all` | — | Process every assembly |
| `--type` | all | Restrict to one or more of `Overview Archive Spike Default SignalStats Trigger Pupitre` (`SignalStats`: pigbrother Stats files in `Fichiers_stats`; `Trigger`: ManuelTrig files in `Fichiers_Manuel_Trig`) |
| `--records-base` | parent of python_magnetrun's `PUPITRE_DATA_DIR` | Root of the records tree |
| `--srv-subdir` | `srv-data-install` | Subdirectory of `records-base` for pupitre TXT files |
| `--pbsurv` | `pbsurv` | Subdirectory of `records-base` for TDMS files |
| `--db-tz` | `UTC` | Timezone of `commissioned_at` / `decommissioned_at` in the DB |
| `--dry-run` | — | Match files without writing to the DB |
| `--skip-file FILE` | — | Pupitre files not to register (see [skip list](#pupitre-skip-list)); their count is added to the `operation_log` row |

---

## `populate operationaldata-metadata`

Stores the start and end time (`t_start`, `t_end`) of each file registered in `operationaldata`, and the operating `mode` (`NORMAL`, `ECO`, `UNKNOWN`) of Overview files, so that later steps need not read the files again. `populate overview-records-from-operationaldata` needs it.

- Overview, Archive, SignalStats and Pupitre: times read from the file metadata; only Overview files are loaded, once, for their mode.
- Spike, Default and Trigger: not read, both times are the one in the file name. The Default and Trigger files named less than 90 s before an Overview start are then read for their real end.

Only rows without `t_end` are processed, and each row is written as soon as it is computed, so an interrupted run resumes where it stopped. A full run takes about 3 to 3.5 h over the records mount.

```bash
python magnetdb.py populate operationaldata-metadata --assembly M10_A250429_00 --dry-run
python magnetdb.py populate operationaldata-metadata --all --db student.duckdb
python magnetdb.py populate operationaldata-metadata --all --type Overview --reprocess --db student.duckdb
```

| Option | Default | Description |
|--------|---------|-------------|
| `--assembly ASSEMBLY` | — | Assembly name to process (repeat for multiple) |
| `--all` | — | Process every assembly |
| `--type` | all | Restrict to one or more of `Overview Archive Spike Default SignalStats Trigger Pupitre` |
| `--records-base` | parent of python_magnetrun's `PUPITRE_DATA_DIR` | Root of the records tree |
| `--db-tz` | `UTC` | Timezone of the stored `t_start` / `t_end` |
| `--reprocess` | — | Recompute the rows that already have `t_end` |
| `--dry-run` | — | Compute without writing to the DB (the files are still read) |

---

## `populate experiments`

Scans the pupitre TXT directory and registers matching files in the `experiments` table. The operation is idempotent — rows already present are skipped.

> **Note:** `assembly add` already inserts the `records` field from the assembly JSON into `experiments`. Use `populate experiments` to discover additional pupitre files that were not listed in the original JSON export.

```bash
python magnetdb.py populate experiments --assembly M10_A250429_00 --dry-run
python magnetdb.py populate experiments --assembly M10_A250429_00 --db student.duckdb
python magnetdb.py populate experiments --all --db student.duckdb
python magnetdb.py populate experiments --all --db-tz Europe/Paris
```

| Option | Default | Description |
|--------|---------|-------------|
| `--assembly ASSEMBLY` | — | Assembly name to process (repeat for multiple) |
| `--all` | — | Process every assembly |
| `--records-base` | parent of python_magnetrun's `PUPITRE_DATA_DIR` | Root of the records tree |
| `--srv-subdir` | `srv-data-install` | Subdirectory of `records-base` for pupitre TXT files |
| `--db-tz` | `UTC` | Timezone of `commissioned_at` / `decommissioned_at` in the DB |
| `--dry-run` | — | Match files without writing to the DB |
| `--skip-file FILE` | — | Pupitre files not to insert (see [skip list](#pupitre-skip-list)); an `operation_log` row `skip` lists them |

### Pupitre skip list

Some pupitre files are byte-identical copies stored under the wrong housing folder; loading them would insert their experiment twice, under two assemblies (data issue #18). They cannot be removed from the records server, so the build leaves them out with `--skip-file hifimagnet-projects/magnetdb.json/pupitre_skip.json` (`populate experiments` and `populate operationaldata`):

```json
{
  "description": "...",
  "files": [
    {"file": "M5/2019.12.04 - 00:46:53.txt",
     "reason": "byte-identical copy of M10/2019.12.04 - 00:46:53.txt (header M19071101, M10_A190429_00)"}
  ]
}
```

`file` is `<housing>/<file name>` relative to `srv-data-install`: the original, with the same name in its own housing folder, is kept. Each entry needs a `reason`; a listed file that does not exist only prints a warning.

---

## `populate overview-records`

Scans the filesystem for the Overview TDMS files within each assembly's operational window, processes them with the `python_magnetrun` analysis pipeline and inserts the results into `overview_records`. `operationaldata` is not used to find the files and need not be populated first.

The build does not use this command: it loads `overview_records` with `overview-records-from-json`, then `overview-records-from-operationaldata` and `overview-records-infer`.

```bash
python magnetdb.py populate overview-records --assembly M10_A250429_00 --db student.duckdb
python magnetdb.py populate overview-records --all --db student.duckdb
python magnetdb.py populate overview-records --all --reprocess
python magnetdb.py populate overview-records --assembly M10_A250429_00 --dry-run
```

| Option | Default | Description |
|--------|---------|-------------|
| `--assembly ASSEMBLY` | — | Assembly name to process (repeat for multiple) |
| `--all` | — | Process every assembly |
| `--records-base` | parent of python_magnetrun's `PUPITRE_DATA_DIR` | Root of the records tree |
| `--pbsurv` | `pbsurv` | Subdirectory of `records-base` for TDMS files |
| `--db-tz` | `UTC` | Timezone of `commissioned_at` / `decommissioned_at` in the DB |
| `--reprocess` | — | Overwrite existing `overview_records` rows (upsert instead of skip) |
| `--dry-run` | — | List files without processing or writing to the DB |

Data directories used by `python_magnetrun` are resolved from environment variables:

```bash
export MAGNETRUN_PUPITRE_DATA_DIR=/data/records/srv-data-install
python magnetdb.py populate overview-records --all --db student.duckdb
```

---

## `populate overview-records-from-archive`

Same as `populate overview-records`, but from Archive TDMS files, for sessions that have no Overview file (e.g. M9 before 2019). The row is named after the Archive file; `t0` and `duration` come from it, and the pupitre and incident files around it fill the `sources_*` lists. `sources_overview` stays empty, which tells these rows apart, and `mode` is `Archive`; the operating mode, `teb`, `bp` and the JSON columns are not computed.

An Archive file already listed in the `sources_archive` of any row is skipped, **even with `--reprocess`**: delete the row first to process it again.

```bash
python magnetdb.py populate overview-records-from-archive --assembly M9_A181109_00 --dry-run
python magnetdb.py populate overview-records-from-archive --assembly M9_A181109_00 --db student.duckdb
```

| Option | Default | Description |
|--------|---------|-------------|
| `--assembly ASSEMBLY` | — | Assembly name to process (repeat for multiple) |
| `--all` | — | Process every assembly |
| `--records-base` | parent of python_magnetrun's `PUPITRE_DATA_DIR` | Root of the records tree |
| `--pbsurv` | `pbsurv` | Subdirectory of `records-base` for TDMS files |
| `--db-tz` | `UTC` | Timezone of `commissioned_at` / `decommissioned_at` in the DB |
| `--reprocess` | — | Overwrite an existing row of the same name (see the limit above) |
| `--dry-run` | — | List files without processing or writing to the DB |

---

## `populate overview-records-from-json`

Loads `overview_records` from a pre-computed summary JSON file, without running the analysis pipeline. Use this when a summary has already been produced (see [below](#producing-a-summary-file)) or when the TDMS files are not accessible.

- Without `--assembly` or an `assembly_name` in the record, the assembly (and `t0`) is found from the file name, as in [`overview-records-infer`](#populate-overview-records-infer).
- The Overview file is read only for what is missing: `duration`, and `mode` when `operationaldata` does not have it. If it cannot be read, `duration` is 0 with a `[WARN]`.

```bash
python magnetdb.py populate overview-records-from-json summary-2026.json \
    --assembly M10_A250429_00 --db student.duckdb

python magnetdb.py populate overview-records-from-json summary-2026.json \
    --assembly M10_A250429_00 --dry-run

python magnetdb.py populate overview-records-from-json summary-2026.json \
    --assembly M10_A250429_00 --reprocess --db student.duckdb

# Assembly taken from each record, or found from its file name
python magnetdb.py populate overview-records-from-json summary-2026.json \
    --db student.duckdb
```

| Option | Default | Description |
|--------|---------|-------------|
| `--assembly ASSEMBLY` | — | Assembly name to assign to all loaded records; overrides any `assembly_name` in the JSON |
| `--db-tz` | `UTC` | Timezone of `commissioned_at` / `decommissioned_at` in the DB |
| `--reprocess` | — | Overwrite existing rows (upsert instead of skip) |
| `--dry-run` | — | Preview records without writing to the DB |

### Producing a summary file

A summary covers one housing and one year. It is written by the
`python_magnetrun` analysis command from that year's Overview TDMS files:

```bash
source .venv/bin/activate
magnetrun analysis 'M9_Overview_25*.tdms' --housing M9 --output-dir /tmp/M9_2025 > M9_2025.log
mv /tmp/M9_2025/summary.json Data/M9_summary-2025.json
```

- A pattern without a directory is looked up in the current directory, then
  in the pigbrother data directory under `<housing>/Overview`.
- The command always names its output `summary.json` (in `--output-dir`,
  default: the current directory). Rename it `<housing>_summary-<YYYY>.json`:
  `scripts/build_from_scratch.sh` only loads `Data/M*_summary-YYYY.json` files
  (step `overview-json`).

### Accepted JSON format

The file must contain a top-level JSON array. Each element is a dict with the following fields (all optional except `filename`):

| Field | Type | Description |
|-------|------|-------------|
| `filename` | string | **Required.** Base filename without extension (primary key) |
| `housing` | string | Housing identifier (`M8`, `M9`, `M10`, …) |
| `mode` | string | Operating mode: `NORMAL`, `ECO` or `UNKNOWN` |
| `t0` | string \| null | Start timestamp (`"YYYY-MM-DD HH:MM:SS"` or ISO 8601) |
| `duration` | float | Run duration in seconds |
| `teb` | float | Pupitre inlet water temperature (°C) |
| `bp` | float | Pupitre pressure (bar) |
| `sources_overview` | list\[str\] \| csv | Overview TDMS file path(s) |
| `sources_archive` | list\[str\] \| csv | Archive TDMS file path(s) |
| `sources_pupitre` | list\[str\] \| csv | Pupitre TXT file path(s) |
| `sources_default` | list\[str\] \| csv | Default incident file path(s) |
| `sources_trigger` | list\[str\] \| csv | Trigger incident file path(s) |
| `sources_spike` | list\[str\] \| csv | Spike incident file path(s) |
| `sources_signal_stats` | list\[str\] \| csv | Pigbrother Stats TDMS file path(s): mean, standard deviation and PSD bands of each signal over 1 s (formerly `sources_stats`; the `stats` key of older `summary.json` files is still read) |
| `sources_hybrid_kHz` | list\[str\] \| csv | Hybrid kHz file path(s) |
| `sources_hybrid_rms` | list\[str\] \| csv | Hybrid RMS file path(s) |
| `sources_hybrid_trigger` | list\[str\] \| csv | Hybrid trigger file path(s) |
| `sources_hybrid_vprocess` | list\[str\] \| csv | Hybrid vprocess file path(s) |
| `sources_pigbrother_runlog` | list\[str\] \| csv | Pigbrother run-log file path(s) |
| `sources_pupitre_runlog` | list\[str\] \| csv | Pupitre Cirrus run-log file path(s) |
| `signatures` | dict | Per-channel signature statistics |
| `sync_info` | dict | Synchronisation metadata |
| `flow_params` | dict | Computed flow parameters |
| `metrics` | dict | Distance / correlation metrics |
| `debitbrut` | dict | Raw flow-rate data |
| `assembly_name` | string | Assembly FK (overridden by `--assembly` when supplied) |

Each `sources_*` field accepts either a Python list of paths or a comma-separated string. The short alias without the `sources_` prefix (e.g. `overview` instead of `sources_overview`) is also accepted. Only the file names are stored, without their directory.

**Example:**

```json
[
  {
    "filename": "M10_Overview_261105-1530",
    "housing":  "M10",
    "t0":       "2026-11-05 15:30:00",
    "duration": 182.4,
    "teb":      14.2,
    "bp":       9.8,
    "sources_overview": ["/data/records/pbsurv/M10/Overview/M10_Overview_261105-1530.tdms"],
    "signatures": {"Courant_GR1": {"min": 0.0, "max": 26100.0, "mean": 25980.3}}
  }
]
```

---

## `populate overview-records-infer`

Fills in `housing`, `t0`, `assembly_name`, `duration`, `teb`, and `bp` for `overview_records` rows that were loaded bare from a manifest (typically via `populate overview-records-from-json`) and still have `assembly_name IS NULL`.

`housing` and `t0` are parsed directly from the row's `filename`, which must follow python_magnetrun's `<housing>_Overview_<YYMMDD-HHMM>` convention (e.g. `M9_Overview_220127-1756`). `assembly_name` is the unique `assemblies` row of that `housing` whose `commissioned_at`/`decommissioned_at` window contains `t0`; if zero or more than one assembly matches, the row is skipped (left for manual resolution, e.g. via `overview-records-from-json --assembly` or `attach_assembly_to_overview_record`).

`duration` is estimated only when the stored value is 0: the duration of the `sources_overview` file, or, when there are several, the end of the last one minus the start of the first. `teb` and `bp` are the samples-weighted mean of the `teb`/`BP` columns across **every** existing file in `sources_pupitre` (files are concatenated before averaging, so longer runs contribute more samples — not averaged per-file).

`mode` is then set, from `operationaldata.mode` when stored, else from the Overview file. The JSON columns (`signatures`, `sync_info`, `flow_params`, `metrics`, `debitbrut`, `plateaux`) are left untouched — they require the full `populate overview-records` processing pipeline.

Finally, the whole table is searched for duplicates: of two live rows of the same assembly that share a pupitre file and are at most `--max-gap-seconds` apart, the later one is merged into the earlier one. It is kept, with `merged_into` set to the surviving row.

```bash
# Preview which rows would be processed
python magnetdb.py populate overview-records-infer --dry-run --db student.duckdb

# Infer fields for all rows still missing an assembly_name
python magnetdb.py populate overview-records-infer --db student.duckdb

# Re-infer rows that already have an assembly_name too
python magnetdb.py populate overview-records-infer --reprocess --db student.duckdb

# DB timestamps stored as French local time instead of UTC
python magnetdb.py populate overview-records-infer --db-tz Europe/Paris --db student.duckdb
```

| Option | Default | Description |
|--------|---------|-------------|
| `--db-tz` | `UTC` | Timezone of `commissioned_at` / `decommissioned_at` in the DB |
| `--reprocess` | — | Re-infer rows that already have an `assembly_name` (default: only `NULL` ones) |
| `--max-gap-seconds` | `60.0` | Max gap between two pupitre-sharing rows for them to be merged |
| `--dry-run` | — | List rows that would be processed without writing to the DB |

---

## `populate overview-records-from-operationaldata`

Builds `overview_records` rows with SQL over `operationaldata`, without reading any file. It needs the per-file `t_start` / `t_end` / `mode` stored by `populate operationaldata-metadata`, and, for `teb` / `bp`, the `teb_*` / `bp_*` scalars that `compute_op_stats` writes to `op_run_scalars`.

One row per `Overview` file of the assembly that has `t_start` and `t_end`:

| Column | Value |
|--------|-------|
| `filename` | the Overview file stem |
| `t0` | time in the file name (minute precision), in `--db-tz` |
| `duration` | `t_end − t_start` [s] |
| `sources_*` | files of the same housing (any assembly) whose `[t_start, t_end]` strictly overlaps the overview's; Archive and Pupitre files of 30 s or less are left out. Default, Spike and Trigger files are points in time, kept when `ov.t_start <= t_start < ov.t_end`. A Default or Trigger capture starts at its name time and lasts 30 to 90 s: `populate operationaldata-metadata` reads the end of those named less than 90 s before an Overview start, and they are also kept when that end is after `ov.t_start` |
| `teb`, `bp` | `SUM(mean · count) / SUM(count)` over the pupitre sources; `0.0` when the scalars are missing |
| `mode` | `operationaldata.mode` of the Overview file |

Run-log lists and the JSON columns stay empty. Hybrid files (M8) are not in `operationaldata`: a new row has empty hybrid lists, and a row replaced with `--reprocess` keeps the hybrid lists it had (loaded from `summary.json` by `overview-records-from-json`). Existing rows are skipped unless `--reprocess`; with it, the rewritten row and the rows merged into it become live again (`merged_into = NULL`). The pupitre-duplicate merge of `overview-records-infer` then runs over the table.

```bash
# Preview the rows of one assembly
python magnetdb.py populate overview-records-from-operationaldata --assembly M9_A260505_00 --dry-run --db student.duckdb

# Build for every assembly
python magnetdb.py populate overview-records-from-operationaldata --all --db student.duckdb
```

| Option | Default | Description |
|--------|---------|-------------|
| `--assembly ASSEMBLY` | — | Assembly name to process (repeat for multiple) |
| `--all` | — | Process every assembly |
| `--db-tz` | `UTC` | Timezone of the stored timestamps |
| `--reprocess` | — | Replace existing rows (default: skip them) |
| `--max-gap-seconds` | `60.0` | Max gap between two pupitre-sharing rows for them to be merged |
| `--dry-run` | — | Compute the rows without writing to the DB |

---

## Inspecting the data tables

### `experiments view`

Lists rows in the `experiments` table — pupitre files (and any other records) associated with each assembly. The table is populated by `assembly add` (from the `records` field of the assembly JSON) and by `populate experiments`.

```bash
# List all experiments across all assemblies
python magnetdb.py experiments view --db student.duckdb

# Filter by assembly
python magnetdb.py experiments view --assembly M10_A250429_00 --db student.duckdb

# Filter by magnet (all assemblies/campaigns where that magnet was installed)
python magnetdb.py experiments view --magnet M19071101 --db student.duckdb

# Filter by part (all assemblies/campaigns where that part was installed)
python magnetdb.py experiments view --part H15013001 --db student.duckdb

# Filter by time range (timestamp extracted from pupitre filename)
python magnetdb.py experiments view --from 2026-03-01 --to 2026-03-31 --db student.duckdb
python magnetdb.py experiments view --from "2026-03-01 08:00:00" --db student.duckdb

# Combine filters freely
python magnetdb.py experiments view \
    --magnet M19071101 --from 2026-01-01 --to 2026-12-31 --db student.duckdb
```

| Option | Description |
|--------|-------------|
| `--assembly ASSEMBLY` | Filter by assembly name |
| `--magnet MAGNET` | Filter by magnet name (joins via `assembly_magnets`) |
| `--part PART` | Filter by part name (joins via `assembly_magnets → magnet_parts`) |
| `--from DATETIME` | Include records at or after this date/time (`YYYY-MM-DD` or `YYYY-MM-DD HH:MM:SS`) |
| `--to DATETIME` | Include records at or before this date/time (inclusive) |

> **Note:** For `experiments`, the timestamp is extracted from the pupitre filename (`YYYY.MM.DD - HH:MM:SS.txt`). Records with non-matching filenames are excluded when `--from` or `--to` is used.

**Example output:**

```
experiments  assembly=M10_A250429_00  (230 row(s))

ID     Assembly       File                      Status
-----------------------------------------------------
2105   M10_A250429_00 2025.04.30 - 13:06:03.txt STATS DONE
2106   M10_A250429_00 2025.04.30 - 13:16:29.txt STATS DONE
2107   M10_A250429_00 2025.05.06 - 17:34:45.txt STATS DONE
...
```

---

### `operationaldata view`

Lists rows in the `operationaldata` table — every TDMS and pupitre file registered for an assembly, with its type and status. Populated by `populate operationaldata`.

```bash
# List all records
python magnetdb.py operationaldata view --db student.duckdb

# Filter by assembly
python magnetdb.py operationaldata view --assembly M10_A250429_00 --db student.duckdb

# Filter by file type (Overview, Archive, Spike, Default, SignalStats, Trigger, Pupitre)
python magnetdb.py operationaldata view --type Pupitre --db student.duckdb

# Filter by magnet or part
python magnetdb.py operationaldata view --magnet M19071101 --db student.duckdb
python magnetdb.py operationaldata view --part H15013001 --db student.duckdb

# Filter by time range
python magnetdb.py operationaldata view --from 2026-03-01 --to 2026-03-31 --db student.duckdb

# Combine filters
python magnetdb.py operationaldata view \
    --assembly M10_A250429_00 --type Overview --from 2026-01-01 --db student.duckdb
```

| Option | Description |
|--------|-------------|
| `--assembly ASSEMBLY` | Filter by assembly name |
| `--type TYPE` | Filter by file type: `Overview`, `Archive`, `Spike`, `Default`, `SignalStats`, `Trigger`, `Pupitre` |
| `--magnet MAGNET` | Filter by magnet name (joins via `assembly_magnets`) |
| `--part PART` | Filter by part name (joins via `assembly_magnets → magnet_parts`) |
| `--from DATETIME` | Include records at or after this date/time |
| `--to DATETIME` | Include records at or before this date/time (inclusive) |

> **Note:** For `operationaldata`, the timestamp is extracted from the filename. Pupitre TXT files use `YYYY.MM.DD - HH:MM:SS`; TDMS Overview/Archive files use `YYMMDD-HHMM`; TDMS Spike/Default/ManuelTrig files use `YYMMDD-HHMMSS`; Stats files use `YYMMDD-HHMMSS` or, in some legacy names, `YYMMDD-HHMM`. Records whose filenames don't match any known pattern are excluded when `--from`/`--to` is used.

**Example output (assembly + type filter):**

```
operationaldata  assembly=M10_A250429_00  type=Overview  (156 row(s))

ID     Assembly       Type     File                                              Status
---------------------------------------------------------------------------------------
7558   M10_A250429_00 Overview pbsurv/M10/Overview/M10_Overview_250430-1306.tdms pending
7559   M10_A250429_00 Overview pbsurv/M10/Overview/M10_Overview_250506-1106.tdms pending
...
```

---

### `overview-records view`

Lists rows in the `overview_records` table — processed summaries derived from Overview TDMS files. Populated by the `populate overview-records*` commands.

```bash
# List all overview records
python magnetdb.py overview-records view --db student.duckdb

# Filter by assembly, magnet, or part
python magnetdb.py overview-records view --assembly M10_A250429_00 --db student.duckdb
python magnetdb.py overview-records view --magnet M19071101 --db student.duckdb
python magnetdb.py overview-records view --part H15013001 --db student.duckdb

# Filter by time range (uses the t0 column directly, stored in UTC)
python magnetdb.py overview-records view --from 2026-03-01 --to 2026-03-31 --db student.duckdb
python magnetdb.py overview-records view --from "2026-03-01 08:00:00" --db student.duckdb

# Combine filters
python magnetdb.py overview-records view \
    --magnet M19071101 --from 2026-01-01 --to 2026-12-31 --db student.duckdb

# Include per-record channel signatures and sync details
python magnetdb.py overview-records view \
    --assembly M10_A250429_00 --signatures --db student.duckdb
```

| Option | Description |
|--------|-------------|
| `--assembly ASSEMBLY` | Filter by assembly name |
| `--magnet MAGNET` | Filter by magnet name (joins via `assembly_magnets`) |
| `--part PART` | Filter by part name (joins via `assembly_magnets → magnet_parts`) |
| `--from DATETIME` | Include records where `t0 >=` this date/time (`YYYY-MM-DD` or `YYYY-MM-DD HH:MM:SS`) |
| `--to DATETIME` | Include records where `t0 <=` this date/time (inclusive) |
| `--signatures` | Include per-channel min/max/mean and sync timeshift for each record |

**Example output:**

```
overview_records  assembly=M10_A250429_00  (152 row(s))

Filename                  t0                   Duration  Mode     teb    bp
-----------------------------------------------------------------------------------------
M10_Overview_250430-1306  2025-04-30 11:06:00  01:35:08  ECO       12.1    3.8
    sources: overview=1 archive=1 pupitre=1 default=4 spike=6 signal_stats=1
M10_Overview_250506-1106  2025-05-06 09:06:00  03:14     NORMAL     0.0    0.0
    sources: overview=1 archive=1 signal_stats=1
...
```

Each row is followed by a `sources:` line listing the non-empty `sources_*` columns and their file counts (columns with zero files are omitted).

With `--signatures`, each row is also followed by per-channel min/max/mean statistics and sync timeshift, for the rows that have them (only `populate overview-records` and some summary files fill them):

```
M10_Overview_261105-1530  2026-11-05 14:30:00  03:02     ECO       14.2    9.8
    sources: overview=1 archive=1 pupitre=1
    Courant_GR1: min=0.00  max=26100.00  mean=25980.30
    sync timeshift: 0.012 s
```

**Columns:**

| Column | Description |
|--------|-------------|
| `Filename` | Base filename without extension (primary key) |
| `t0` | Run start timestamp (UTC) |
| `Duration` | Run duration `HH:MM:SS` or `MM:SS` |
| `Mode` | Operating mode: `NORMAL`, `ECO` or `UNKNOWN` (`Archive` for rows built from an Archive file) |
| `teb` | Inlet water temperature (°C) |
| `bp` | Water pressure (bar) |
| `sources:` | Per-`sources_*`-column file counts (zero-count columns omitted) |
