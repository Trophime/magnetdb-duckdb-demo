# Database schema reference

## Table overview

```
materials            physical properties of conductor alloys (rpe in Pa)
parts                individual physical components (helix, bitter, supra, ring, screen, lead)
magnets              groups of parts, by type: insert, bitters or supras
magnet_parts         ordered parts within a magnet, with coil_index
housing_config       wiring layout for a magnet housing (GR1/GR2 coil assignment)
housing_config_versions  wiring changes of a housing over time: from valid_from
                     (TIMESTAMPTZ), overrides (JSON, HousingConfig fields) apply to
                     the base wiring — loaded from the bundled JSON "versions"
                     (e.g. M8-260305: M8 Bitters read on Ucoil14)
pupitre_etl_magnet   magnet wiring of the Pupitre ETL spec, one per (assembly, magnet,
                     housing version): channels, remove, add
                     (experiments.etl_checks / etl_checked_at hold the ETL check results)
tags                 file tags: name (<category>:<name>), color, severity, description
                     (seeded: check:channel_not_empty, check:field_scale_mismatch,
                     check:field_time_mismatch) — see "File checks and tags"
check_rules          check rules: expr, stat, tol, unit, tag; global, housing,
                     assembly or magnet level, optionally one housing version;
                     applies_to: experiments or overview_records
record_tags          tags attached to records: (record_table, record_key, tag, rule)
                     with the failing value and tolerance
assemblies           operational configurations (housing, commissioning dates)
assembly_magnets     magnets active in an assembly — positional & temporal metadata
experiments          operational records (pupitre TXT files) attached to an assembly
operationaldata      discovered record files (TDMS/TXT) linked to an assembly, with type tag
                     and start/end time (IDs auto-assigned via sequence operationaldata_id_seq)
overview_records     processed overview file metadata (OverviewRecord, no raw data)
users                one row per EXPERIENCES_LOG session (acronym, housing, hstart, hstop),
                     joined (fuzzy) with proposal data: research area, call number,
                     access mode; experiments_ids / overview_records_ids link its records
operation_log        audit trail — one row per crud.py/populate.py mutating call, with
                     status (ok/error) and minimal details (IDs via operation_log_id_seq)

── Operational statistics ───────────────────────────────────────────────────
op_stats_processed   idempotency guard — which files have been ingested and with which bins
op_run_scalars       per-run scalar totals: energy (billing), heat extracted, duration
op_assembly_bin_stats  assembly-level field-bin distributions: Pmagnet, Ptot, tsb, teb, debitbrut
op_part_bin_stats    per-part field-bin distributions: Icoil, Ucoil, hoop_stress_proxy

── Experiment statistics (same content, per experiments row) ────────────────
exp_stats_processed     idempotency guard
exp_run_scalars         per-experiment scalar totals
exp_assembly_bin_stats  assembly-level field-bin distributions
exp_part_bin_stats      per-part field-bin distributions

── Hoop-stress statistics ───────────────────────────────────────────────────
hoop_stress_processed   idempotency guard — PK (experiment_id, bin_config), but one bin
                        configuration per experiment; stale_since / stale_reason mark
                        results whose inputs changed
hoop_stress_bin_stats   per-part stress-bin distributions: n_samples, sum_dt, sum_x_dt,
                        sum_x2_dt, min_x, max_x — PK (experiment_id, part_name, stress_bin_low)
hoop_stress_fatigue     per-part rainflow cycle counts: n_cycles, sum_range3 (Miner proxy)
                        PK (experiment_id, part_name)
hoop_stress_fatigue_bins  per-part rainflow matrix: cycle counts by (range, mean) bin
                        PK (experiment_id, part_name, range_bin_low, mean_bin_low)
```

The authoritative DDL is in [`schema.py`](../src/magnetdb_duckdb/schema.py).

---

## File checks and tags

Each pupitre file is checked twice by `check_experiment_files.py` (build steps
`file-check` and `etl-check`):

| `experiments` column | Filled by | Content |
|---|---|---|
| `header_class` | plain run | first line: `full`, `short`, `data` or `empty` |
| `file_integrity` | plain run | `ok`, `truncated` (rows dropped from a corrupt tail) or `unreadable` |
| `file_checks` | plain run | JSON: `reason`, `rows_read`, `rows_dropped` |
| `etl_checks` | `--etl` | JSON list of the `prepare_pupitre` results: `housing_version`, one `rule` per check rule, one `channel` per removed channel, or a single `load` result when the file cannot be loaded |
| `file_checked_at`, `etl_checked_at` | each run | time of the check |

A failed rule with a `tag`, and a failed `channel` check
(`check:channel_not_empty`), add a `record_tags` row (`record_table =
'experiments'`, `record_key` = the experiment id); re-checking a file replaces
its rows. Rules and tags are defined with `magnetdb.py rule` / `tag` and kept
across rebuilds in `hifimagnet-projects/magnetdb.json/pupitre_checks.json`
(`etl import` / `etl dump`).

The dashboards' experiment tables show `File integrity` and `ETL checks` and
colour the experiment by precedence: `unreadable` or a `load` error
(`#f1aeb5`), `truncated` (`#ffe5d0`), then the tag with the highest
`severity` (its `color`). A tag cannot use these two colours, the geometry-problem
colour `#f8d7da`, the missing-date colour `#fff3cd`, or another tag's colour.

### Overview records

`check_overview_records.py` checks each live overview record that has Overview
and pupitre files (not part of the build yet):

| `overview_records` column | Content |
|---|---|
| `checks` | JSON list: one `rule` result per rule with `applies_to = 'overview_records'` (`magnetdb.py rule add --applies-to overview_records`), then the two `cross` results below; or a single `load` result when a file cannot be read |
| `checked_at` | time of the check |
| `sync_info` | its `pupitre_lags` key: per pupitre file, `lag_s` [s] (pupitre clock ahead when positive), `reference`, `residual_a` [A], `residual_rel`, `clock_ratio`, or `error` when no lag fits |

The pupitre `Field` is compared with the Overview `Champ_magn`, in absolute
value, above 1 T, once the pigbrother clock drift and the lag are removed. The
worst pupitre file of the record decides:

| Check | Value | Tolerance | Tag (`record_table = 'overview_records'`, `record_key` = `filename`) |
|---|---|---|---|
| `Field_scale` | `\|median(Overview / pupitre) − 1\|` | 0.5 % | `check:field_scale_mismatch`: different field factors in the two systems |
| `Field_time` | p95 of the relative difference | 1 % | `check:field_time_mismatch`: timing, or wrong file attached; also fails with a scale mismatch |

Method and results:
[PLAN_overview_record_checks.md](../../plans/PLAN_overview_record_checks.md).

---

## Lifecycle

`assemblies`, `magnets`, and `parts` each carry a rule-driven `status`, with
cascades keeping the three in sync as assemblies get commissioned and
disassembled. Solid arrows below are automatic cascades; dashed arrows are
explicit `... update-status` calls.

```{mermaid}
flowchart TB
    subgraph ASM["Assembly — status derived from decommissioned_at"]
        direction LR
        A_study(["in_study (opt-out)"])
        A_op(["in_operation"])
        A_dis(["disassembled"])
        A_op -->|"decommission_assembly()<br/>or auto-close on add"| A_dis
    end

    subgraph MAG["Magnet"]
        direction LR
        M_study(["in_study"])
        M_stock(["in_stock"])
        M_op(["in_operation"])
        M_ret(["retired"])
        M_dead(["dead"])
        M_stock -->|"linked to an active assembly"| M_op
        M_op -->|"assembly disassembled"| M_stock
        M_study -.->|"update-status"| M_stock
        M_stock -.->|"update-status"| M_ret
        M_stock -.->|"update-status"| M_dead
        M_op -.->|"update-status"| M_ret
        M_op -.->|"update-status"| M_dead
    end

    subgraph PRT["Part"]
        direction LR
        P_study(["in_study"])
        P_stock(["in_stock"])
        P_op(["in_operation"])
        P_ret(["retired"])
        P_dead(["dead"])
        P_stock -->|"parent magnet commissioned"| P_op
        P_op -->|"parent magnet → retired/dead"| P_stock
        P_study -.->|"update-status"| P_stock
        P_stock -.->|"update-status"| P_ret
        P_stock -.->|"update-status, or named as magnet's --dead-part"| P_dead
        P_op -.->|"update-status"| P_ret
        P_op -.->|"update-status"| P_dead
    end
```

Invariants not shown above:

- **Per-housing no-overlap**: two non-`in_study` assemblies on the same
  housing can't have overlapping `[commissioned_at, decommissioned_at)`
  windows. Adding a new assembly auto-closes a still-open predecessor on
  that housing (via `decommission_assembly()`) when it started first;
  otherwise the add is rejected.
- **One active assembly per magnet**: a magnet can't be openly linked
  (`assembly_magnets.decommissioned_at IS NULL`) to two assemblies at once.
- **Dead-part requirement**: `magnet update-status <name> --status dead`
  requires at least one `--dead-part PART` (repeatable) — each named part is
  set (or confirmed) dead in the same call, before the magnet itself.
  `--dead-part ALL` (used alone) marks every part linked to the magnet dead.
  Re-confirming a part that's already dead prints a warning.
- **`status_history`**: every entity has an append-only JSON log
  (`status`, `date`, `description`, `attachments`) recording each status
  change, viewable via `part view`/`magnet view`/`assembly view`.

### Status vocabularies

`assemblies.status` — `AssemblyStatus` ([`enums.py`](../src/magnetdb_duckdb/enums.py)), derived, not
free text:

| Value | Meaning |
|---|---|
| `in_study` | Explicit opt-out — assembly still being planned; skips the no-overlap/auto-close/derivation rules entirely. |
| `in_operation` | Derived: `decommissioned_at IS NULL`. |
| `disassembled` | Derived: `decommissioned_at` is set. |

`magnets.status` / `parts.status` — `LifecycleStatus` ([`enums.py`](../src/magnetdb_duckdb/enums.py)),
set directly (by insert, cascade, or `update-status`):

| Value | Meaning |
|---|---|
| `in_study` | Still being designed; not yet in stock. |
| `in_stock` | Available, not installed in an active assembly. Default for a newly-inserted part/magnet when no status is given. |
| `in_operation` | Installed in a currently active (non-`in_study`, `decommissioned_at IS NULL`) assembly. |
| `retired` | Taken out of service, not dead. |
| `dead` | Failed. For a magnet, requires at least one linked part already/simultaneously `dead` (see above). |

### `status_history` entry shape

Each `status_history` column (`assemblies`, `parts`, `magnets`) holds a JSON
array; every status change appends one entry:

```json
{
    "status":      "dead",
    "date":        "2026-08-14T10:32:05.123456",
    "description": "Coil burst during ramp-up — see incident report.",
    "attachments": [
        {"kind": "report", "path": "/mnt/incidents/2026-08-14-M9-coil-burst.pdf"}
    ]
}
```

`date` defaults to the current time if not given explicitly (e.g. via
`--changed-at`/`--decommissioned-at`); `attachments` defaults to `[]` and is
populated from repeated `--attachment KIND=PATH` CLI flags.

---

## assembly_magnets columns

| Column | Type | Default | Description |
|--------|------|---------|-------------|
| `assembly_name` | VARCHAR | — | FK → assemblies |
| `magnet_name` | VARCHAR | — | FK → magnets |
| `z_offset` | DOUBLE | 0.0 | Axial offset of the magnet in the assembly [m] |
| `r_offset` | DOUBLE | 0.0 | Radial offset of the magnet in the assembly [m] |
| `parallax` | DOUBLE | 0.0 | Parallax angle |
| `commissioned_at` | TIMESTAMP | NULL | When this magnet was commissioned in this assembly (NULL = same as the assembly) |
| `decommissioned_at` | TIMESTAMP | NULL | When removed (NULL = link still open) |
| `metadata` | JSON | `{}` | Free-form key/value store |

Primary key: `(assembly_name, magnet_name)`.

---

## coil_index

The `magnet_parts.coil_index` column numbers the coil parts of a magnet; for helix and bitter parts it gives the `Icoil<N>` column of the pupitre records:

- Assigned 1-based, in the order parts appear in the magnet definition
- Only `helix`, `bitter` and `supra` parts (`schema.COIL_TYPES`) receive a coil_index
- `ring`, `screen` and `lead` parts get `NULL`

Example query to retrieve the mapping:

```python
import duckdb
con = duckdb.connect("magnetdb.duckdb", read_only=True)

con.execute("""
    SELECT 'Icoil' || mp.coil_index AS column,
           p.name AS part,
           p.type,
           mat.nuance,
           mat.rpe / 1e6 AS rpe_MPa
    FROM magnet_parts mp
    JOIN parts     p   ON p.name   = mp.part_name
    JOIN magnets   m   ON m.name   = mp.magnet_name
    LEFT JOIN materials mat ON mat.name = p.material_name
    WHERE m.name = 'M19061901'
      AND mp.coil_index IS NOT NULL
    ORDER BY mp.coil_index
""").df()
```

---

## Assembly JSON format

The JSON expected by `magnetdb.py assembly add` matches the format produced by `python_magnetapi`. Only `name` and a non-empty `magnets` list are required; a typical file is:

```json
{
    "name":              "M10_A250429_00",
    "status":            "disassembled",
    "housing":           "M10",
    "commissioned_at":   "2025-04-29 08:00:00",
    "decommissioned_at": "2025-10-14 07:00:00",
    "magnets": [
        "M19071101",
        "M10Bitters"
    ],
    "records": [
        {
            "name":        "2025.04.30 - 13:06:03",
            "description": "",
            "file":        "2025.04.30 - 13:06:03.txt"
        }
    ]
}
```

Each entry in `magnets` is either a **plain string** (name only — positional fields default to `0.0`, metadata to `{}`) or a **dict** with the `assembly_magnets` fields:

```json
"magnets": [
    "M19071101",
    {
        "name":               "M10Bitters",
        "z_offset":           0.0,
        "r_offset":           0.0,
        "parallax":           0.0,
        "commissioned_at":    "2025-04-29 08:00:00",
        "decommissioned_at":  "2025-10-14 07:00:00",
        "metadata":           {"current_max_A": 26000}
    }
]
```

Notes:
- The file must be named after the assembly: `M10_A250429_00.json` for the example above.
- `magnets` contains magnet **names** — magnets must already be in the DB (or resolvable from a JSON file in the same directory).
- `decommissioned_at` can be `null`, `"None"` or omitted for an active assembly.
- `status` is derived from `decommissioned_at` (`in_operation` / `disassembled`), overriding the file's value, unless it is `in_study`.
- `housing` is a `housing_config` name; a missing one is created from the JSON bundled with `python_magnetrun`.
- Re-adding an existing assembly is accepted only with the same housing and magnets, and the same dates where the file gives them.
- `records` is inserted into the `experiments` table automatically; it can be an empty list `[]` or omitted (`populate experiments` finds the files on disk).

---

## Part and magnet dates in JSON

`parts.manufactured_at` and `magnets.assembled_at` are read from the part /
magnet JSON (`magnet add`, and `assembly add` for the magnets it resolves):

```json
{ "name": "M9Bi",      "type": "bitter", "manufactured_at": "2013-01-19", ... }
{ "name": "M9Bitters", "assembled_at": "2013-01-29", "parts": ["M9_Bi", "M9_Be"] }
```

Format: `YYYY-MM-DD` or `YYYY-MM-DD HH:MM:SS`; `null`, `""` and `"None"`
count as missing. The value is resolved by `crud.resolve_manufactured_at` /
`crud.resolve_assembled_at`:

| Case | Result |
|---|---|
| JSON date present and valid | used |
| no JSON date, coded name (`[HR]YYMMDDXX` part, `MYYMMDDXX` magnet) | date from the name, with a `[WARN]` |
| no JSON date, uncoded name (e.g. `M9Bitters`) | error — nothing written for that magnet |
| JSON date not in the format above | error |
| date before 1980-01-01 or after today | error |
| JSON date and name date both present but different | JSON date used, with a `[WARN]` |

`magnet add` checks these before writing anything (also with `--dry-run`),
so an error leaves the database untouched.

Two ordering checks only print a `[WARN]` (the link is made anyway), comparing
calendar days:

- a part linked to a magnet was manufactured after the magnet was assembled;
- a magnet linked to an assembly was assembled after the assembly was
  commissioned.

The magnet's stored `assembled_at` also dates the status events written while
linking: a part's "Attached to magnet", and the "Superseded by" retirement
(and automatic assembly closure) when a part is reclaimed from another magnet.

`assembly add --status-file magnet_status.json` (used by
`scripts/build_from_scratch.sh`) changes that reclaim: when the magnet holding
the part has a known `retired`/`dead` entry in the file dated on or before the
new magnet's `assembled_at`, it gets that entry (status, date, description,
`dead_parts`, `retired_parts`) instead of "Superseded by", and its open
assembly links close at that date. The parts of a dead magnet die with it, so
reusing one is refused and the assembly file fails to load. `retired_parts`
(with `status: "retired"` only) names parts withdrawn with the magnet: they
become `retired` instead of going back to `in_stock`, and cannot be reused
either; the other parts are freed as usual (e.g. M9Bitters retired with its
inner coil `M9Bi`, while the outer `M9Be` goes on in M9Bitters-newBi08).
`magnet update-status-from-file` later skips the entries already applied this
way.

---

## Magnet geometry

`parts.geometry_data` is the only geometry stored. `magnets.geometry_data`
stays unset by design (and there is no assembly-level geometry column): a
magnet's geometry is rebuilt from its parts, an assembly's from its magnets
plus the `assembly_magnets` offsets.

| Column | Type | Meaning |
|---|---|---|
| `magnets.geometry_problem` | VARCHAR | NULL when the magnet's geometry can be rebuilt from its parts, else the rebuild error |

It is written by `magnet add`, by `part update` when `geometry_data` changes,
and by `check --fix`; see the README section
[Magnet geometry](../README.md#magnet-geometry).

---

## Material JSON format

The JSON produced by `python_magnetapi` for a material record:

```json
{
    "name":                    "MA20072304",
    "description":             "",
    "nuance":                  "CuCrZr",
    "t_ref":                   293,
    "volumic_mass":            9000.0,
    "specific_heat":           385,
    "alpha":                   0.0036,
    "electrical_conductivity": 47200000.0,
    "thermal_conductivity":    380,
    "magnet_permeability":     1,
    "young":                   117000000000.0,
    "poisson":                 0.33,
    "expansion_coefficient":   1.8e-05,
    "rpe":                     324000000.0
}
```

All fields except `name` are optional. `rpe` is stored in Pa.
