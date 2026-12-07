# MagnetDB DuckDB Tooling

Helper scripts for building and populating a standalone [DuckDB](https://duckdb.org/) database from MagnetDB data.

No Django, PostgreSQL, MinIO, or any other MagnetDB service needs to be running. The result is a single portable `magnetdb.duckdb` file that can be queried directly from Python or Jupyter notebooks.

These scripts are **admin tools** — they are not part of `python_magnetdb`. Only the generated `.duckdb` file (and the record files) need to be distributed to end users.

---

## Directory layout

```
to_duckdb/
├── README.md                    ← this file
├── pyproject.toml               ← package `magnetdb_duckdb`, deps, ruff/ty/bandit config
├── magnetdb.py                  ← wrapper → magnetdb_duckdb.magnetdb (unified CLI, use this)
├── compute_exp_stats.py         ← wrapper → magnetdb_duckdb.compute_exp_stats
├── compute_op_stats.py          ← wrapper → magnetdb_duckdb.compute_op_stats
├── check_experiment_files.py    ← wrapper → magnetdb_duckdb.check_experiment_files
├── src/magnetdb_duckdb/         ← the package (imported as magnetdb_duckdb.<module>)
│   ├── schema.py                ← canonical DDL (single source of truth)
│   ├── schema_diagram.py        ← text summary + graphical ER diagram
│   ├── crud/                    ← low-level CRUD helpers, one module per entity
│   ├── populate.py              ← filesystem scanning for TDMS / pupitre files
│   ├── magnetdb.py              ← unified CLI (entry point)
│   ├── commands/                ← its commands: handlers and options, one module per command
│   ├── compute_exp_stats.py     ← ingest per-file experiment statistics
│   ├── compute_op_stats.py      ← ingest per-file operational statistics
│   ├── file_stats.py            ← code shared by the two scripts above
│   ├── compute_hoop_stats.py    ← ingest per-file hoop-stress statistics
│   ├── stress_map.py            ← hoop-stress analysis library (geometry, plots)
│   ├── impact.py                ← impact of updates on stored results (stale marking)
│   ├── suggest_rings.py         ← propose rings for insert magnets that have none
│   ├── setup_simulation.py      ← Feel++ simulation setup for an assembly or magnet
│   └── ...                      ← config, enums, checks, etl_spec, record_io, ...
├── demos/                       ← standalone scripts (users table, linking reports, plots)
├── migrations/                  ← one-off database migrations
├── docs/
│   ├── loading.md               ← adding magnets, assemblies, materials
│   ├── populate.md              ← populate subcommands
│   ├── statistics.md            ← operational statistics (compute + query)
│   ├── query_cumstats.md        ← query_cumstats.py full CLI + API reference
│   ├── hoop-stress.md           ← hoop-stress compute and visualisation
│   └── schema.md                ← database schema reference + JSON formats
├── tests/                       ← pytest suite (conftest.py holds the fixtures)
└── plans/                       ← design notes and plans
```

Modules without a root wrapper run as `python -m magnetdb_duckdb.<module>`,
e.g. `python -m magnetdb_duckdb.suggest_rings --help`.

---

## Requirements

```bash
cd to_duckdb/
python3 -m venv venv
source venv/bin/activate   # Windows: venv\Scripts\activate
pip install -e ".[test,notebook,cli]"
```

The install is editable (`-e`): `magnetdb_duckdb` is then importable from
any directory, and edits under `src/` take effect without reinstalling. With
the repository's uv-managed `.venv`, run
`uv pip install --python ../.venv/bin/python -e ".[test,notebook,cli,lint]"`.
Reinstall once after pulling a change to `pyproject.toml`.

### Linting

Static checks (ruff, ty, bandit) are configured in `pyproject.toml` and
installed with the `lint` extra. Run them from `to_duckdb/` with the venv
activated (ty finds the interpreter through `VIRTUAL_ENV`):

```bash
pip install -e ".[lint]"
ruff check .                     # lint (add --fix for safe autofixes)
ty check                         # type check
bandit -c pyproject.toml -r .    # security
```

---

## Unified CLI — `magnetdb.py`

```
python magnetdb.py <entity> <action> [arguments] [--db PATH]
```

Default DB: `test-magnetdb.duckdb` in the current directory (`config.DEFAULT_DB`).

### Quick reference

| Command | Description | Detail |
|---------|-------------|--------|
| `list` | List all objects in the DB | — |
| `check [--entity ...] [--name ...] [--fix]` | Validate DB contents (parts' geometry_data, magnet geometry rebuilt from parts, magnet type consistency, file existence) | below |
| `db create` | Create DB and initialise schema | [loading.md](docs/loading.md) |
| `db delete [--yes]` | Delete DB file | [loading.md](docs/loading.md) |
| `db drop-table --table TABLE [TABLE ...] [--yes] [--dry-run]` | Drop one or more tables from the DB | [loading.md](docs/loading.md) |
| `material add/view/update/delete` | Manage materials; `update` corrects properties from JSON | [loading.md](docs/loading.md), [below](#tracking-the-impact-of-updates) |
| `part view/update/update-status` | View a part, refresh descriptive/geometry fields (including the material of a linked part) from JSON, or change lifecycle status | [loading.md](docs/loading.md), [below](#tracking-the-impact-of-updates) |
| `magnet add/view/update/delete` | Manage magnets; `add` refuses an existing magnet whose parts differ | [loading.md](docs/loading.md) |
| `magnet check-geometry NAME` | Report the `geometry_data` coverage of a magnet and its parts | [below](#magnet-geometry) |
| `magnet update-status/update-status-from-file` | Change a magnet's lifecycle status, or apply a JSON list of `{magnet, status, dead_parts, retired_parts, description, changed_at, attachments}` changes in file order (stops at the first rejected one); `retired_parts` names parts retired with the magnet instead of going back to `in_stock` | [schema.md](docs/schema.md) |
| `assembly add/view/update/delete` | Manage assemblies + experiment records; `add --status-file` applies known retirements/deaths when parts are reused | [loading.md](docs/loading.md), [schema.md](docs/schema.md) |
| `assembly update-magnet` | Patch positional/temporal `assembly_magnets` fields | [loading.md](docs/loading.md) |
| `assembly decommission` | Close an assembly; its magnets and their parts go back to `in_stock` | [schema.md](docs/schema.md#lifecycle) |
| `housing view` | List housing configs, or show one with its versions | [loading.md](docs/loading.md#housing-configs) |
| `housing sync [--dry-run]` | Add the housings and versions missing from the DB, from the JSON bundled with python_magnetrun; differing versions are only reported | — |
| `etl import FILE [--dry-run]` / `etl dump FILE` | Load (all or nothing, rows absent from the file kept) or write the pupitre check tags, rules and magnet wirings; the build loads `hifimagnet-projects/magnetdb.json/pupitre_checks.json` (step `etl-config`); an insert without a stored wiring gets the pair-layout wiring of its helix count | [PLAN_pupitre_checks_file.md](../plans/PLAN_pupitre_checks_file.md) |
| `etl set-magnet` | Insert or replace the wiring of a magnet for one housing version | [PLAN_pupitre_checks_file.md](../plans/PLAN_pupitre_checks_file.md) |
| `etl show/export ASSEMBLY [--version V \| --at DATE]` | Print an assembly's Pupitre ETL spec, or write it as `<assembly>.<version>.pupitre-etl.json` | — |
| `tag add/update/remove/list` | File tags (colour, severity) attached by failed check rules | [schema.md](docs/schema.md#file-checks-and-tags) |
| `rule add/remove/show [--housing H \| --assembly A [--magnet M]] [--version V]` | Check rules on pupitre files; without `--housing` / `--assembly` a rule is global (every housing; narrower rules override it) | [PLAN_file_check_rules.md](../plans/PLAN_file_check_rules.md) |
| `experiments view` | List experiment records | [populate.md](docs/populate.md#experiments-view) |
| `operationaldata view` | List operationaldata records | [populate.md](docs/populate.md#operationaldata-view) |
| `overview-records view` | List overview_records | [populate.md](docs/populate.md#overview-records-view) |
| `populate operationaldata [--assembly ASSEMBLY\|--all]` | Register TDMS/pupitre files from filesystem | [populate.md](docs/populate.md) |
| `populate operationaldata-metadata [--assembly ASSEMBLY\|--all]` | Store each registered file's start/end time (and Overview mode) once | [populate.md](docs/populate.md) |
| `populate experiments [--assembly ASSEMBLY\|--all]` | Discover additional pupitre TXT files | [populate.md](docs/populate.md) |
| `populate overview-records [--assembly ASSEMBLY\|--all]` | Process Overview TDMS via python_magnetrun | [populate.md](docs/populate.md) |
| `populate overview-records-from-archive [--assembly ASSEMBLY\|--all]` | Same from Archive TDMS, for sessions without an Overview file (e.g. M9 before 2019) | — |
| `populate overview-records-from-json` | Load overview_records from a summary JSON | [populate.md](docs/populate.md) |
| `populate overview-records-from-operationaldata [--assembly ASSEMBLY\|--all]` | Build overview_records with SQL over `operationaldata` (no file read) | [populate.md](docs/populate.md) |
| `populate overview-records-infer` | Fill housing, `t0`, assembly, duration, `teb` and `bp` of the rows missing an assembly | [populate.md](docs/populate.md) |
| `hoop-stress compute` | Compute and persist hoop-stress bin stats + fatigue; recomputes stale experiments; one bin configuration per experiment | [hoop-stress.md](docs/hoop-stress.md), [below](#tracking-the-impact-of-updates) |
| `hoop-stress part-history PART` | Aggregate a part's stress bins and fatigue over all its experiments, and save its concatenated time series | [hoop-stress.md](docs/hoop-stress.md) |
| `hoop-stress barchart` | Bar chart: stress at given currents vs Rpe | [hoop-stress.md](docs/hoop-stress.md) |
| `hoop-stress history` | Normalised stress vs time from pupitre file | [hoop-stress.md](docs/hoop-stress.md) |
| `hoop-stress stats` | Descriptive statistics of stress time series | [hoop-stress.md](docs/hoop-stress.md) |
| `hoop-stress fatigue` | Rainflow cycle counting | [hoop-stress.md](docs/hoop-stress.md) |
| `log view [--table ...] [--operation ...] [--record ...]` | Show the `operation_log` audit trail (inserts, updates with old → new values) | [below](#tracking-the-impact-of-updates) |

### View filters

| Command | Filter options |
|---|---|
| `experiments view` | `--assembly`, `--magnet`, `--part`, `--from`/`--to` |
| `operationaldata view` | `--assembly`, `--type`, `--magnet`, `--part`, `--from`/`--to` |
| `overview-records view` | `--assembly`, `--magnet`, `--part`, `--from`/`--to`, `--signatures` (extra output flag, not a filter) |
| `material view [name]` | positional `name`, `--nuance` |
| `part view [name]` | positional `name`, `--type`, `--status` |
| `magnet view [name]` | positional `name`, `--type`, `--status` |
| `assembly view [name]` | positional `name`, `--housing`, `--status` |
| `housing view [name]` | positional `name`, `--at` |
| `log view` | `--table`, `--operation`, `--record`, `--status`, `--from`/`--to` (on the log time), `--limit` |

`--from`/`--to` accept `YYYY-MM-DD` or `YYYY-MM-DD HH:MM:SS`; except for `log view`, they filter on the timestamp encoded in the record's filename. See [populate.md](docs/populate.md) and [loading.md](docs/loading.md) for details.

---

## Validating the database — `check`

`magnetdb.py check` scans the DB for data that is present but not usable, so
problems surface before they break `hoop-stress compute` or a query further
down the pipeline:

- **parts** — flags rows missing `geometry` and/or `geometry_data`. `--fix`
  can populate a part's `geometry_data` from its recorded `geometry` file
  path.
- **magnets** — rebuilds each magnet's geometry from its parts (as
  `hoop-stress compute` does) and flags a magnet whose geometry cannot be
  rebuilt, a stored `geometry_problem` that is out of date, a `type` that
  isn't a valid `MagnetType` (`insert`/`bitters`/`supras`), or a linked part
  whose `type` doesn't belong to that magnet type. `magnets.geometry_data`
  is not checked: it stays unset by design (see
  [Magnet geometry](#magnet-geometry)).
- **experiments** / **operationaldata** — flags rows whose `file` is unset or
  doesn't exist on disk.
- **dates** (only with `--entity dates`, not part of a plain `check`) — lists
  rows with a missing date: `magnets.assembled_at`, `parts.manufactured_at`,
  live `overview_records.t0`, `assemblies.commissioned_at` (`in_study`
  assemblies exempt), and experiments whose `file` has no parsable
  timestamp. Each comes with a hint (first commissioned assembly, earliest
  experiment, `t0` from the filename + `populate overview-records-infer`).
  Date columns with no gaps print one OK summary line. Report-only:
  `--fix` changes nothing here; set the dates with `magnet update`,
  `part update` or `assembly update`.

```bash
# Check everything
python magnetdb.py check --db $DB

# Restrict to one entity, or one named object
python magnetdb.py check --db $DB --entity magnet
python magnetdb.py check --db $DB --entity magnet --name M19071101

# Rows with a missing date (report-only)
python magnetdb.py check --db $DB --entity dates

# Load a part's geometry_data from its geometry file, where missing
python magnetdb.py check --db $DB --entity part --fix

# Refresh the stored magnets.geometry_problem (adds the column to an older DB)
python magnetdb.py check --db $DB --entity magnet --fix

# Fix everything in one pass — parts are fixed before magnets, so a magnet
# whose parts were only just repaired is rebuilt from them in the same run
python magnetdb.py check --db $DB --fix
```

`check` exits non-zero if any problem remains unresolved, so it can gate a
setup script. `--fix` can populate `parts.geometry_data` from an
already-recorded `geometry` file path and refresh `magnets.geometry_problem`;
it never writes `magnets.geometry_data`, never invents a missing `geometry`
path for parts, experiments, or operationaldata, and never "fixes" a magnet
whose `type` isn't a valid `MagnetType` — that's a data-inconsistency bug to
fix by hand, not something to paper over.

### Magnet geometry

`parts.geometry_data` is the only geometry stored. A magnet's geometry is
always rebuilt from its parts (`magnet_geometry.py`), and an assembly's from
its magnets plus the `assembly_magnets` offsets (`stress_map.py`);
`magnets.geometry_data` stays unset. Whether the rebuild works is stored in
`magnets.geometry_problem` (NULL = it does, else the error), which the
dashboard shows in light red:

| When | What happens |
|---|---|
| `magnet add` (and the magnets loaded by `assembly add`) | rebuilt and stored; a failure prints `[WARN]` but the magnet is still loaded |
| `part update` changing `geometry_data` | every magnet holding the part is rebuilt and stored, in the same transaction; the update is refused if a magnet that rebuilt before no longer does (not checked with `--dry-run`) |
| `check --entity magnet` | rebuilt and compared with the stored value; `--fix` refreshes it |

A change of the stored value is logged in `operation_log` as
`{"geometry_problem": [old, new]}`. A DB built before this column existed
reads as "no problem" until `check --fix` has run once.

---

## Tracking the impact of updates

Stored hoop-stress results (`hoop_stress_bin_stats`, `hoop_stress_fatigue`,
`hoop_stress_fatigue_bins`) are computed from materials, part and magnet
geometry, and magnet positions. When an `update` command changes one of these
inputs, the results computed from it are **marked stale** — never deleted —
and `hoop-stress compute` recomputes them.

Every update writes only the fields whose value actually changes, and records
them in `operation_log` as `{"changes": {field: [old, new]}, "stale": {...}}`
(`geometry_data` is recorded as `"changed"`). Re-applying identical values
prints `(no change)` and logs nothing. The write, the log row and the stale
marks happen in one transaction.

| Command | Changes that mark results stale | Scope |
|---|---|---|
| `material update` | any property (not `description`) | every assembly containing a part made of that material |
| `part update` | `material_name`, `geometry_data` (compared on content, not on the `geometry` path) | every assembly containing a magnet that holds the part |
| `magnet update` | `geometry_data` | every assembly containing the magnet |
| `assembly update-magnet` | `z_offset`, `commissioned_at` (orders the magnets, hence the column → part mapping) | that assembly |
| `assembly update`, `*-status` | — (logged only) | — |

The scope is the whole assembly, all parts: the total field B couples every
coil, so a change on one part affects the stresses of the others.

```bash
# Preview: what would change, and what would become stale
python magnetdb.py material update MAT_COPPER.json --db $DB --dry-run

# Apply — prints the stale experiments and the command to recompute them
python magnetdb.py material update MAT_COPPER.json --db $DB
#   ~ material  MAT_COPPER  updated: electrical_conductivity
#   ! hoop-stress results now stale (electrical_conductivity changed): 1 assembly, 2 experiment(s)
#       hoop_stress_bin_stats: 2 row(s)
#       ...
#     recompute with: python magnetdb.py hoop-stress compute --assembly M9_A190619_00

# Audit trail of updates
python magnetdb.py log view --operation update --db $DB

# Recompute: only stale (and never-processed) experiments are processed
python magnetdb.py hoop-stress compute --assembly M9_A190619_00 --db $DB
```

Stale experiments can also be listed directly:
`SELECT * FROM hoop_stress_processed WHERE stale_since IS NOT NULL`
(`stale_reason` is the `operation_log.id` of the change).

**What `log view` covers.** Every subcommand that changes the database
appends at least one `operation_log` row (`ok`, or `error` with the message):
`db create` / `drop-table`, every `add` / `update` / `delete` /
`update-status` / `decommission`, `check --fix`, the `populate` commands
(`overview-records-infer` as one summary row per run) and `hoop-stress
compute` (one row per assembly run). Read-only commands (`view`, `list`,
`check` without `--fix`, the hoop-stress plots) log nothing, and
`db delete` removes the log with the file. `db drop-table operation_log` is
refused unless `--force`. A test (`test_every_subcommand_has_a_logging_decision`)
fails when a new subcommand is added without one of these decisions.

**One bin configuration per experiment.** The stats tables carry no bin
configuration, so configurations must not mix: `hoop-stress compute` with
other `--bins` skips already-processed experiments with a warning, and
`--reprocess` deletes *all* hoop rows of each experiment before inserting the
new ones. Since this also drops the rows of magnet types not being computed,
reprocess with `--magnet-type all` (the default).

**Related safeguards.**

- `part update` can correct the material of a part already linked to a
  magnet: `parts.material_name` has no foreign key (DuckDB runs an `UPDATE`
  of a foreign-key column as delete + insert, which fails once the part is
  referenced), and the material's existence is checked in Python instead.
  Databases created before this change keep the foreign key until rebuilt.
- `magnet add` on an existing magnet whose parts (names or order) differ from
  the JSON is refused — it would otherwise silently link new parts and shift
  the coil → part mappings. Re-adding identical content is accepted.
- `assembly decommission` lists the experiments, operationaldata and
  overview_records dated after the new end date that are still assigned to
  the assembly (`populate` never reassigns files).

Known gaps and next steps (angles, magnet bores, updating the inputs that
have no `update` command yet, …) are listed in
[PLAN_update_impact_tracking.md](../plans/PLAN_update_impact_tracking.md#follow-ups-not-in-this-plan-each-needs-its-own-plan-and-approval).

---

## Rings for insert magnets — `suggest_rings.py`

Some insert magnets have helices but no rings. `suggest_rings.py` proposes a
ring for each gap between consecutive helices (H1H2, H2H3, …), taken from the
ring JSON files when one fits, otherwise a placeholder ring. Rules and
background: [PLAN_insert_rings.md](../plans/PLAN_insert_rings.md).

- **Fit**: every radius within `--tolerance` (default 0.1 mm) of helix i's
  `r` followed by helix i+1's `r`, and the same drawing number, revision
  letter ignored, as the closest `Ring-*.yaml`.
- **Sharing**: a ring never goes to two magnets whose lifetimes overlap
  (`assembled_at` → first `retired`/`dead` event; an end on the next start
  date is a handover and is allowed). Real rings are used first; placeholders
  are shared by magnets that do not overlap. They are named
  `R<YYMMDD><NN>` with the creation date, like the other ring files, and
  their description starts with "IA guessed".
- **Excluded**: rings held by `EXCLUDED_HOLDERS` (`M25032101`) are never used.

Targets are insert magnets with no ring, neither in the database nor in their
JSON. The database is only read; build it from the current JSON first (e.g.
`scripts/build_from_scratch.sh --to statuses --db <scratch>`).

```bash
# Report: choice per slot, alternatives with the magnets holding them,
# placeholders, excluded rings, existing violations
python -m magnetdb_duckdb.suggest_rings --db ../magnetdb-scratch --json-dir ../../hifimagnet-projects/magnetdb.json

# Insert the rings after the last helix of each target JSON and create the
# placeholder ring files; a second run finds no target and changes nothing
python -m magnetdb_duckdb.suggest_rings --db ../magnetdb-scratch --json-dir ../../hifimagnet-projects/magnetdb.json --write
```

`--magnet NAME` restricts the run to one target. The ring geometry files are
searched under the parent of `--json-dir`.

---

## Feel++ setup from DuckDB — `setup_simulation.py`

Writes the Feel++ setup files of an assembly, or of one of its magnets, from
the DuckDB configuration, geometry and materials. It calls
`python_magnetsetup.setup.setup()` locally: no magnetdb server, no Postgres,
no magnettools. Plan and results:
[PLAN_setup_simulation.md](plans/PLAN_setup_simulation.md).

```bash
DB=$(ls -t magnetdb-*.duckdb | head -1)   # newest database (opened read-only)
WD=$HOME/setups                            # one empty directory per setup

# One magnet (e.g. its own inductance)
python -m magnetdb_duckdb.setup_simulation --db $DB --assembly M9_A230801_00 \
    --magnet M23072801 --current M23072801=31000 \
    --model thmag_hcurl --cooling gradHZ --wd $WD/M23072801

# The whole assembly: one --current per magnet
python -m magnetdb_duckdb.setup_simulation --db $DB --assembly M9_A230801_00 \
    --current M23072801=31000 --current M9Bitters-newBi08=33000 \
    --model thmag_hcurl --cooling gradHZ --wd $WD/M9_A230801_00
```

Written in `--wd` (refused if not empty, unless `--force`):

- `<target>-<method>-<model>-<geom>-sim.cfg` / `.json`, the generic material
  jsons, and the csv files written by the setup;
- `geometries/*.yaml`, the geometry the CAD step reads;
- `setup.json`: a new UUID, the simulation descriptors (`kind`,
  `target_type`, `target_name`, `method`, `model`, `geometry`, `cooling`,
  `static`, `non_linear`, `currents` [A]), the provenance (DB path and
  sha256, python_magnetsetup and python_magnetgeo versions) and the
  geometry fingerprint (sha256 of `geometries/*.yaml`).

Other options: `--method` (default `cfpdes`), `--geom` (default `Axi`),
`--cooling` (default `mean`), `--transient`, `--nonlinear`, `--debug`.

- Run it on a copy or a snapshot of the database. The setup directory holds
  geometry and material values: it is as confidential as the database.
- CAD (Salome), mesh (gmsh) and solve (Feel++) are separate steps.
- Needs python_magnetsetup `f1cf3d7` or later (json templates and multi-part
  Bitters fixed). M8 assemblies (supra magnet) fail until the Supra branch of
  python_magnetsetup is fixed (ROADMAP E1).

---

## Typical full setup

```bash
cd to_duckdb/
DB=magnetdb.duckdb
JSON=/home/myuser/hifimagnet-projects/magnetdb.json
RECORDS=/mnt/LNCMIG-Data/records
```

> [!NOTE]
> The default variables `$DB`, `$JSON`, and `$RECORDS` need to be adjusted to point to your local JSON and record directories.

```bash
# 0. Create the database
python magnetdb.py db create --db $DB

# 1. Load assemblies (magnets auto-resolved from the same JSON directory)
for f in $JSON/M9_A190619_00.json $JSON/M10_A250429_00.json; do
    python magnetdb.py assembly add "$f" --db $DB
done

# 2. Verify
python magnetdb.py list --db $DB
python magnetdb.py check --db $DB   # flags missing geometry_data, bad file paths, etc.

# 3. Populate operationaldata from the filesystem
python magnetdb.py populate operationaldata --all --db $DB \
    --records-base $RECORDS --type Archive Overview Pupitre
# or for a single assembly:
# python magnetdb.py populate operationaldata --assembly M9_A190619_00 --db $DB \
#     --records-base $RECORDS --type Archive Overview Pupitre

# 4. Ingest per-file operational statistics (idempotent)
python -c "
import duckdb
con = duckdb.connect('$DB', read_only=True)
for (s,) in con.execute('SELECT name FROM assemblies ORDER BY name').fetchall():
    print(s)
" | while read ASSEMBLY; do
    python compute_op_stats.py --db $DB \
        --records-base $RECORDS \
        --assembly "$ASSEMBLY" --type Pupitre
done

# 5. Ingest hoop-stress statistics (idempotent; also recomputes experiments
#    marked stale by an update — see "Tracking the impact of updates")
python magnetdb.py hoop-stress compute --all --db $DB

# 6. Query
python ../apps/tutorials/queries.py --db $DB
python ../apps/tutorials/query_cumstats.py --db $DB --assembly M9_A190619_00 scalars
python ../apps/tutorials/query_cumstats.py --db $DB --assembly M9_A190619_00 assembly-bins \
    --channels Ptot,tsb --plot
python magnetdb.py hoop-stress barchart M9_A190619_00 --db $DB
python magnetdb.py hoop-stress fatigue  M9_A190619_00 --db $DB

# 7. Distribute magnetdb.duckdb + raw record files
```

---

## Detailed documentation

| Topic | File |
|-------|------|
| Adding magnets, assemblies, materials | [docs/loading.md](docs/loading.md) |
| Populating TDMS / pupitre / overview tables | [docs/populate.md](docs/populate.md) |
| Operational statistics (compute + query) | [docs/statistics.md](docs/statistics.md) |
| Cumulative query CLI + Python API | [docs/query_cumstats.md](docs/query_cumstats.md) |
| Hoop-stress analysis | [docs/hoop-stress.md](docs/hoop-stress.md) |
| Database schema + JSON formats | [docs/schema.md](docs/schema.md) |
| Demo scripts | [demos/README.md](demos/README.md) |
| Tutorials | [../apps/tutorials/README.md](../apps/tutorials/README.md) |

---

## Viewing the database structure

`schema_diagram.py` introspects a live `.duckdb` file (or falls back to
`schema.py` if no file is found) and produces either a plain-text schema
summary or a graphical ER diagram (PNG / SVG / PDF).

```bash
# Text summary — all 29 tables with columns, types, and PK/FK markers
python -m magnetdb_duckdb.schema_diagram --text

# Graphical ER diagram saved to schema_diagram.png (default)
python -m magnetdb_duckdb.schema_diagram

# Custom DB file and output path
python -m magnetdb_duckdb.schema_diagram --db /path/to/magnetdb.duckdb --output er.svg
```

The diagram colour-codes tables by role:

| Colour | Group |
|--------|-------|
| Green  | Reference tables (`materials`, `housing_config`) |
| Blue   | Assembly tables (`parts`, `magnets`, `assemblies`, junction tables) |
| Yellow | Data tables (`experiments`, `operationaldata`, `overview_records`) |
| Red    | Statistics tables (`*_processed`, `*_scalars`, `*_bin_stats`, `*_fatigue*`) and every other table (`users`, `tags`, `check_rules`, `record_tags`, `operation_log`, `housing_config_versions`, `pupitre_etl_magnet`) |

---

## Example queries

[`apps/tutorials/queries.py`](../apps/tutorials/queries.py) contains ready-to-run examples covering:

1. Full assembly hierarchy (assembly → magnet → parts → materials)
2. `Icoil_N → part` mapping for a specific magnet
3. Experiment records for an assembly
4. Material comparison across all helices
5. Coil channel count per magnet
6. Parts shared across multiple magnets
7. All assemblies in which a magnet has been used
8. Assemblies and magnets in which a given part has been used

```bash
python ../apps/tutorials/queries.py
```

`--db` defaults to the newest `to_duckdb/magnetdb-*.duckdb`. When copying the numbered blocks into Jupyter, open the connection first:

```python
from magnetdb_duckdb.cli_helpers import latest_db, open_db

con = open_db(latest_db())   # or open_db("path/to/file.duckdb")
```
