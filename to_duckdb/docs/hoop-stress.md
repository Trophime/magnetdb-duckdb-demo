# Hoop-stress analysis — `magnetdb.py hoop-stress`

Per-part hoop-stress statistics are computed from pupitre time-series files and stored in four `hoop_stress_*` tables (`hoop_stress_processed`, `hoop_stress_bin_stats`, `hoop_stress_fatigue`, `hoop_stress_fatigue_bins`). The `hoop-stress` group of subcommands covers both the computation pipeline and the visualisation tools.

---

## Stress bins

Bins are specified as **edge values in MPa** — a comma-separated list of N values defining N-1 consecutive intervals:

```
--bins 0,100,200,300,400,500,600   →  [(0,100), (100,200), ..., (500,600)]
```

The default is `0,100,200,300,400,500,600` (6 bins spanning 0–600 MPa in 100 MPa steps).

The legacy pair format `0:100,100:200,...` is still accepted for backward compatibility.

### Bin config tracking

The bin configuration is stored in `hoop_stress_processed` as a canonical edges string (e.g. `"0.0,100.0,200.0,300.0,400.0,500.0,600.0"`). **An experiment has one bin configuration at a time**: the statistics tables carry no bin configuration, so results for different bins cannot coexist. Re-running with other `--bins` skips the experiments already processed, with a warning:

```
[WARN] [42] 2025.04.30 - 13:06:03: previously processed with different bin(s):
       ['0.0,100.0,200.0,300.0,400.0,500.0,600.0']. Skipped — use --reprocess to replace them.
```

`--reprocess` deletes **all** hoop-stress rows of each experiment, whatever their magnet type, before inserting the new ones; keep `--magnet-type all` (the default) when using it. Experiments marked stale by an update are recomputed without `--reprocess`, with the `--bins` of that run (see [Tracking the impact of updates](../README.md#tracking-the-impact-of-updates)).

### Experiment status

After processing, `experiments.status` gets `"HOOP STRESS DONE"` appended — comma-joined with whatever's already there (e.g. `"STATS DONE"` from `exp-stats compute`) so both pipelines' completion stays visible. A `status` of `"pending"` or empty is replaced outright rather than appended to, since it carries no information. This is idempotent: reprocessing an experiment that already carries the token leaves it unchanged.

---

## Evaluation point (z0)

Both Helix and Bitter parts are internally divided into axial sections (turn-groups/plates) with their own current density, but hoop stress is reported **once per DB part**, not once per section. For each part, the section whose z-extent actually contains an observation point `z0` is selected — Bz and current density are both sampled there — instead of an arbitrary "middle" section by array index.

`z0` defaults to `0.0` per part (assumes magnets are centered on z=0) but is resolved **per magnet** from `assembly_magnets.z_offset` via `resolve_z0_by_type()`, so a magnet installed off-center within an assembly is evaluated at its own true axial position, not the assembly's. This is automatic — there is no `--z0` flag; update `assembly_magnets.z_offset` in the DB if a magnet is misaligned.

Bitter parts are additionally grouped from their physical plates (`BMagnets`) into one representative value per part via `mt.create_Bstack()`, so `B1_fast`, `B2_fast`, … correspond to DB parts, matching `H1_fast`, `H2_fast`, ….

---

## `hoop-stress compute`

Processes all experiment files for one or more assemblies and persists results in `hoop_stress_bin_stats`, `hoop_stress_fatigue` and `hoop_stress_fatigue_bins`.

```bash
# One assembly (default bins)
python magnetdb.py hoop-stress compute --assembly M10_A250429_00 --db student.duckdb

# All assemblies
python magnetdb.py hoop-stress compute --all --db student.duckdb

# Custom bin edges
python magnetdb.py hoop-stress compute --assembly M10_A250429_00 \
    --bins 0,150,300,450,600 --db student.duckdb

# Re-process already-computed experiments
python magnetdb.py hoop-stress compute --assembly M10_A250429_00 --reprocess

# Dry run — discover files without writing
python magnetdb.py hoop-stress compute --assembly M10_A250429_00 --dry-run
```

| Option | Default | Description |
|--------|---------|-------------|
| `--db` | `test-magnetdb.duckdb` | DuckDB file |
| `--assembly` | — | Assembly to process; repeat for several |
| `--all` | — | Process every assembly |
| `--bins` | `0,100,200,300,400,500,600` | Bin edges in MPa |
| `--magnet-type` | `all` | Restrict to `H` (helix), `B` (bitter), `S` (supra), or `all` |
| `--parquet-dir` | `<db dir>/hoop_parquet` | Directory for Parquet output files |
| `--geometries` | — | Override geometry YAML directory |
| `--reprocess` | — | Recompute already-processed experiments, replacing all their hoop-stress rows |
| `--dry-run` | — | Discover files without writing |
| `--use-mrun` | — | Load files via `python_magnetrun.MagnetRun.load_mrun()` |
| `--records-base DIR` | parent of python_magnetrun's `PUPITRE_DATA_DIR` | Root of the records tree |
| `--srv-subdir` | `srv-data-install` | Subdirectory of `--records-base` holding the pupitre TXT files (`<housing>/<file>`) |
| `--quiet` | — | Suppress per-file output |

---

## `hoop-stress part-history`

Aggregates a part's hoop-stress bin-stats and fatigue proxy across every experiment (and assembly) it has contributed to, and persists a chronologically-sorted concatenation of its raw stress time series.

```bash
python magnetdb.py hoop-stress part-history H12082401 --db student.duckdb
```

Reads `hoop_stress_bin_stats`/`hoop_stress_fatigue` for the part (joined to `experiments` for the assembly/experiment list), and each contributing experiment's Parquet file — resolved via `hoop_stress_processed.parquet_path` — for the raw series; `t0`/`assembly_name` come from that file's own metadata (see `hoop-stress compute` above). Experiments whose Parquet predates the part-name column rename (no column named after the part) are skipped with a `[WARN]`.

Writes `<parquet_dir>/parts/<part_name>.parquet` (`timestamp`, `hoop_stress_MPa`, `experiment_id`, `assembly_name`), sorted by `timestamp`.

| Option | Default | Description |
|--------|---------|-------------|
| `--db` | `test-magnetdb.duckdb` | DuckDB file |
| `--parquet-dir` | `<db dir>/hoop_parquet` | Directory Parquet files live in; output goes to `<parquet_dir>/parts/` |

### Is fatigue additive across experiments?

`part_history_stats` sums each contributing experiment's own `hoop_stress_fatigue.n_cycles`/`sum_range3` rather than rainflow-counting the full concatenated series `build_part_history_series` writes. Checked against 3 real parts spanning the same 71 real experiments (`test-magnetdb.duckdb`, assembly `M9_A230608_00`):

- `sum_range3` (the Miner's-rule-style cumulative damage proxy) agrees with a single rainflow pass on the concatenated series to float64 rounding (~1e-6 absolute out of ~1e9) — safe to treat as additive in practice.
- `n_cycles` is close but not exact: off by 8 out of ~260,000 (~0.003%), concatenated always ≤ summed in all 3 parts checked.

The mechanism (confirmed with small synthetic series): each real experiment's raw series starts and ends at 0 MPa (magnets ramp down between runs), but not every experiment's own turning-point sequence fully "closes" internally — 16 of the 71 real experiments leave an unresolved half-cycle residual (fractional `n_cycles`) even though their endpoints are both zero. Those leftover residuals pair up differently across a file boundary when the series is processed as one continuous whole versus counted per file, producing the small `n_cycles` gap; the affected cycles' ranges are small, so `sum_range3` barely moves.

This additivity is **not** a general rainflow-counting guarantee — it depends on experiments idling near the same reference stress between runs. If an experiment's series doesn't return close to zero before the next one starts, summing per-experiment stats can diverge substantially from the true concatenated count (demonstrated with a synthetic boundary-discontinuity case in `tests/test_compute_hoop_stats.py`). For this codebase's real usage pattern, summing is a good approximation; `build_part_history_series`'s raw output remains the source of truth if exact fatigue cycle counts are ever needed.

---

## `hoop-stress barchart`

Bar chart of per-part hoop stress at specific nominal currents, compared against the material Rpe limit.

```bash
python magnetdb.py hoop-stress barchart M10_A250429_00 --db student.duckdb

# Specify operating currents
python magnetdb.py hoop-stress barchart M10_A250429_00 --i-h 26000 --i-b 0
```

| Option | Default | Description |
|--------|---------|-------------|
| `--db` | `test-magnetdb.duckdb` | DuckDB file |
| `--geometries` | `geometries/` | Directory of YAML geometry files |
| `--debug` | — | Enable debug output from `magnet_setup()` |
| `--i-h` | `20000` | Helix current [A] |
| `--i-b` | `0` | Bitter current [A] |
| `--i-s` | `0` | Supra current [A] |

---

## `hoop-stress history`

Normalised hoop-stress vs time plot from a pupitre measurement file.

```bash
python magnetdb.py hoop-stress history M10_A250429_00 --db student.duckdb

# Explicit pupitre file
python magnetdb.py hoop-stress history M10_A250429_00 \
    --pupitre /path/to/file.txt

# Use python_magnetrun loader (supports .tdms and path auto-resolution)
python magnetdb.py hoop-stress history M10_A250429_00 --use-mrun
```

---

## `hoop-stress stats`

Descriptive statistics (mean, std, peak) of the hoop-stress time series.

```bash
python magnetdb.py hoop-stress stats M10_A250429_00 --db student.duckdb

# Save to CSV
python magnetdb.py hoop-stress stats M10_A250429_00 --output stats.csv
```

---

## `hoop-stress fatigue`

Rainflow cycle counting on the hoop-stress time series (fatigue assessment).

```bash
python magnetdb.py hoop-stress fatigue M10_A250429_00 --db student.duckdb

# Change number of histogram bins
python magnetdb.py hoop-stress fatigue M10_A250429_00 --bins 20
```

---

## Shared options (history / stats / fatigue)

| Option | Default | Description |
|--------|---------|-------------|
| `--db` | `test-magnetdb.duckdb` | DuckDB file |
| `--geometries` | `geometries/` | Directory of YAML geometry files |
| `--debug` | — | Enable debug output from `magnet_setup()` |
| `--pupitre FILE ...` | — | Explicit pupitre file(s); omit to use all experiments for the assembly |
| `--records-base DIR` | parent of python_magnetrun's `PUPITRE_DATA_DIR` | Root of the records tree |
| `--srv-subdir` | `srv-data-install` | Subdirectory of `--records-base` holding the pupitre TXT files (`<housing>/<file>`) |
| `--use-mrun` | — | Load via `python_magnetrun.MagnetRun.load_mrun()` |
| `--check` | — | Validate fast results row by row against `bmap.getHoop` |
| `--magnet-type` | `all` | Coil type(s): `H`, `B`, `S`, or `all` |

`stats` also takes `--output CSV` (default: print only), and `fatigue` takes `--bins N`, the number of histogram bins (default `15`).

---

## Standalone pipeline (`compute_hoop_stats.py`)

The `hoop-stress compute` subcommand delegates to `compute_hoop_stats.py`, which can also be run directly (`python -m magnetdb_duckdb.compute_hoop_stats`):

```bash
python -m magnetdb_duckdb.compute_hoop_stats --assembly M9_A230801_00 --db student.duckdb
python -m magnetdb_duckdb.compute_hoop_stats --assembly M9_A230801_00 --bins 0,150,300,450,600 \
    --db student.duckdb --reprocess
```

---

## `hoop_stress_processed` — idempotency table

| Column | Type | Description |
|--------|------|-------------|
| `experiment_id` | INTEGER | FK → experiments(id) |
| `bin_config` | VARCHAR | Canonical edges string, e.g. `"0.0,100.0,..."` — part of composite PK |
| `processed_at` | TIMESTAMP | When this row was written |
| `magnet_type` | VARCHAR | `H`, `B`, `S`, or `all` |
| `parquet_path` | VARCHAR | Path to the Parquet time-series file (if saved) |
| `stale_since` | TIMESTAMP | Set when an update changed an input of this result; NULL = up to date |
| `stale_reason` | INTEGER | `operation_log.id` of that update |

Primary key: `(experiment_id, bin_config)`.

---

## `hoop_stress_fatigue_bins` — rainflow matrix

`hoop_stress_fatigue.n_cycles`/`sum_range3` are scalar totals per (experiment, part) — enough to gauge relative fatigue activity, but they discard each cycle's *mean* stress, which mean-stress-aware analysis (Goodman/FKM correction, a real S-N-curve-based Palmgren-Miner damage sum) needs. `hoop_stress_fatigue_bins` persists a small rainflow matrix instead: cycle counts binned jointly by range and mean, so that analysis can be done later directly from the database without re-deriving cycles from the raw per-experiment Parquet.

| Column | Type | Description |
|--------|------|-------------|
| `experiment_id` | INTEGER | FK → experiments(id) |
| `part_name` | VARCHAR | FK → parts(name) |
| `range_bin_low` / `range_bin_high` | DOUBLE | Cycle range bin edges [MPa]; `range_bin_low` is part of the PK |
| `mean_bin_low` / `mean_bin_high` | DOUBLE | Cycle mean-stress bin edges [MPa]; `mean_bin_low` is part of the PK |
| `count` | DOUBLE | Summed cycle count in this cell; may be fractional (rainflow half-cycles are 0.5) |

Both axes reuse the same `--bins` edges as `hoop_stress_bin_stats` (range and mean are stress magnitudes in the same MPa domain) — there is no separate bin configuration for the fatigue matrix. With the default 6 bins, at most 36 rows are written per (experiment, part). Cycles whose range or mean falls outside every bin are silently dropped, the same convention `hoop_stress_bin_stats` already uses for the stress-value histogram.

Primary key: `(experiment_id, part_name, range_bin_low, mean_bin_low)`.
