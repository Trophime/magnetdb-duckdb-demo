# Statistics pipeline

Rather than loading all raw record files on every analysis, statistics are computed once per file and stored in pre-aggregated tables. Cumulative results for any scope (assembly, magnet, part, date range) are then obtained by pure SQL aggregation — no raw files are re-read.

Two parallel pipelines exist:

| Pipeline | Source table | Stats tables | Script |
|----------|-------------|--------------|--------|
| Operational | `operationaldata` | `op_run_scalars`, `op_assembly_bin_stats`, `op_part_bin_stats`, `op_stats_processed` | `compute_op_stats.py` |
| Experiment | `experiments` | `exp_run_scalars`, `exp_assembly_bin_stats`, `exp_part_bin_stats`, `exp_stats_processed` | `compute_exp_stats.py` |

Both scripts use the same code (`magnetdb_duckdb/file_stats.py`: loading, calculations, database writes, common options) and produce identical column structures; they differ in the files they choose and in a few scalars (see [Computed quantities](#computed-quantities-both-pipelines)).

---

## Design

Each `op_assembly_bin_stats` / `op_part_bin_stats` row stores five aggregation primitives per *(file, field bin, channel)*:

| Column | Use |
|--------|-----|
| `n_samples` | row count |
| `sum_dt` | total time in bin (s) — directly gives operating hours |
| `sum_x_dt` | `Σ(X·dt)` — divide by `sum_dt` for time-weighted mean |
| `sum_x2_dt` | `Σ(X²·dt)` — combined with above gives time-weighted std; also fatigue input (e.g. `Σ(I²·dt)`) |
| `min_x` / `max_x` | extremes — take `MIN`/`MAX` across files |

These are **additive**: summing over any subset of files gives the cumulative result without re-reading raw data.

The statistics of a file are stored in one transaction: completely, or not at all if an error occurs.

---

## Ingesting statistics — `compute_op_stats.py`

Run after the `operationaldata` table has been populated (see [populate.md](populate.md)).

```bash
# Process all operationaldata files for an assembly
python compute_op_stats.py --db magnetdb.duckdb --records-base /path/to/records \
    --assembly M9_A230801_00

# Pupitre TXT files only
python compute_op_stats.py --db magnetdb.duckdb --records-base /path/to/records \
    --assembly M9_A230801_00 --type Pupitre

# Custom field bins as low:high pairs, comma-separated. Leave no gap: samples
# whose field is in no bin (a negative one included) are dropped from the bin
# statistics
python compute_op_stats.py --db magnetdb.duckdb --records-base /path/to/records \
    --assembly M9_A230801_00 --bins "0:0.1,0.1:5,5:10,10:15,15:20,20:25,25:30,30:35,35:40,40:45"

# Re-compute already-processed files (e.g. after changing bins)
python compute_op_stats.py --db magnetdb.duckdb --records-base /path/to/records \
    --assembly M9_A230801_00 --reprocess
```

| Option | Default | Description |
|--------|---------|-------------|
| `--db` | `test-magnetdb.duckdb` | DuckDB file |
| `--records-base` | parent of python_magnetrun's `PUPITRE_DATA_DIR` | Root of the records tree (`operationaldata.file` is relative to it) |
| `--assembly` | *(required)* | Assembly name (FK into `assemblies`) |
| `--type` | all | Filter `operationaldata` by type (`Pupitre`, `Archive`, …) |
| `--bins` | 10-bin set (0–45 T) | Field bins as `lo:hi,lo:hi,...` pairs in Tesla |
| `--channels` | `Field,Pmagnet,Ptot,tsb,teb,debitbrut` | Assembly-level channels for `op_assembly_bin_stats` |
| `--flow-to-m3s` | `1/3600` | Unit conversion for `debitbrut` → m³/s (default assumes m³/h) |
| `--reprocess` | off | Compute already-processed files again; all their previous rows are replaced, also with other `--bins` |
| `--quiet` | off | Suppress per-file progress output |

---

## Ingesting experiment statistics — `compute_exp_stats.py`

Run after the `experiments` table has been populated (`magnetdb.py populate experiments`, see [populate.md](populate.md)).

`experiments.file` stores only the filename (e.g. `2025.04.30 - 13:06:03.txt`). The full path is reconstructed as `records-base / srv-subdir / housing / filename`, where `housing` is read from `assemblies.housing` for the experiment's assembly.

```bash
# Process all experiment files for an assembly (defaults match the standard filesystem layout)
python compute_exp_stats.py --db magnetdb.duckdb --assembly M10_A250429_00

# Override the root if your records are elsewhere
python compute_exp_stats.py --db magnetdb.duckdb --assembly M10_A250429_00 \
    --records-base /mnt/LNCMIG-Data/records --srv-subdir srv-data-install

# Custom field bins
python compute_exp_stats.py --db magnetdb.duckdb --assembly M10_A250429_00 \
    --bins "0:0.1,0.1:5,5:10,10:15,15:20,20:25,25:30,30:35,35:40,40:45"

# Re-compute already-processed experiments
python compute_exp_stats.py --db magnetdb.duckdb --assembly M10_A250429_00 --reprocess
```

| Option | Default | Description |
|--------|---------|-------------|
| `--db` | `test-magnetdb.duckdb` | DuckDB file |
| `--assembly` | *(required)* | Assembly name (FK into `assemblies`) |
| `--records-base` | parent of python_magnetrun's `PUPITRE_DATA_DIR` | Root directory for record files |
| `--srv-subdir` | `srv-data-install` | Subdirectory under `records-base` containing pupitre TXT files |
| `--bins` | 10-bin set (0–45 T) | Field bins as `lo:hi,lo:hi,...` pairs in Tesla |
| `--channels` | `Field,Pmagnet,Ptot,tsb,teb,debitbrut` | Assembly-level channels for `exp_assembly_bin_stats` |
| `--flow-to-m3s` | `1/3600` | Unit conversion for `debitbrut` → m³/s (default assumes m³/h) |
| `--reprocess` | off | Compute already-processed experiments again; all their previous rows are replaced, also with other `--bins` |
| `--quiet` | off | Suppress per-file progress output |

### Computed quantities (both pipelines)

*Scalars (`op_run_scalars` / `exp_run_scalars`)* — one value per run, no field binning:

| Channel | Formula | Use |
|---------|---------|-----|
| `energy_j` | `Σ(Ptot · dt)` | Electricity billing |
| `heat_extracted_j` | `Σ((tsb−teb) · Q_m³s · ρ·cₚ · dt)` | Heat given to the river water; overestimated, see [below](#heat-extracted-exceeds-the-electrical-energy) |
| `duration_s` | `Σ(dt)` | Total run duration |
| `duration_field_on_s` | `Σ(dt)` where `abs(Field) > 0.1 T` | Magnet-on time, whatever the polarity (`op_run_scalars` computed before 2026-12-07 used the signed field: 12 short M5, M7 and M8 files are at 0) |
| `field_max`, `field_mean`, `field_median`, `field_std` | statistics of `Field` over the run | `exp_run_scalars` only |
| `teb_mean`, `teb_count`, `bp_mean`, `bp_count` | mean and sample count of `teb` / `BP` | `op_run_scalars` only; used by [`populate overview-records-from-operationaldata`](populate.md#populate-overview-records-from-operationaldata) |

Only the first four are additive; `query_cumstats.py` totals no other.

#### Heat extracted exceeds the electrical energy

`heat_extracted_j` is larger than `energy_j` on every housing. This is a measurement bias, not a computation error, and the stored values are not corrected. Ratio of the totals over all experiments (`magnetdb-2026-11-16-m8hybrid.duckdb`):

| Housing | M8 | M9 | M10 | M7 | M5 |
|---|---|---|---|---|---|
| heat / electricity | 1.16 | 1.25 | 1.28 | 1.38 | 1.74 |

The heat is measured on the river side of the heat exchanger only (`debitbrut`, `teb`, `tsb`). The energy balance made in the magnet-scipy project (`examples/energy_balance.py`; `examples/README.md`, "Heat exchanger does not close") gives, over 5000 M9/M10 plateaus, `Q_river ≈ 1.06–1.08 · Ptot + 1.3–1.5 MW`. Likely causes:

- a constant offset of about 0.8 K on `tsb − teb`, present even at rest without current, worth 0.9–1.5 MW. It weighs most at low power;
- about 9 % more once that offset is removed: `debitbrut` scale or gain of the temperature sensors.

The flowmeters of the closed magnet loop are also off (about 11 % low, most likely), but they do not enter `heat_extracted_j`. Do not use this value as the heat available for recovery without a correction.

*Assembly-level bins (`op_assembly_bin_stats` / `exp_assembly_bin_stats`)* — one row per (file, bin, channel):
`Field`, `Pmagnet`, `Ptot`, `tsb`, `teb`, `debitbrut` (configurable via `--channels`).

*Per-part bins (`op_part_bin_stats` / `exp_part_bin_stats`)* — one row per (file, part, bin, channel):
`Icoil`, `Ucoil`, `hoop_stress_proxy` (= I², proportional to σ_θ).
Only rows where `|Icoil| > 0.1 A` are included so idle periods do not dilute the distributions.

---

## Querying cumulative statistics — `query_cumstats.py`

All queries are read-only. Operational and experiment subcommands follow the same pattern; full reference in [query_cumstats.md](query_cumstats.md).

```bash
# ── Operational data ─────────────────────────────────────────────────────────

# Scalar totals for an assembly (energy, heat, duration)
python ../apps/tutorials/query_cumstats.py --db magnetdb.duckdb --assembly M9_A190619_00 scalars

# Field-bin distributions at assembly level (all channels)
python ../apps/tutorials/query_cumstats.py --db magnetdb.duckdb --assembly M9_A190619_00 assembly-bins

# Selected channels with bar-chart plots
python ../apps/tutorials/query_cumstats.py --db magnetdb.duckdb --assembly M9_A190619_00 assembly-bins \
    --channels Ptot,tsb --plot

# Per-part stats for all parts of a magnet
python ../apps/tutorials/query_cumstats.py --db magnetdb.duckdb --magnet M9Bitters magnet-bins --plot

# Stats for a single part across all runs and assemblies
python ../apps/tutorials/query_cumstats.py --db magnetdb.duckdb --part M9Bi part-bins \
    --channels Icoil,hoop_stress_proxy --plot

# ── Experiment data ──────────────────────────────────────────────────────────

# Scalar totals across all experiments for an assembly
python ../apps/tutorials/query_cumstats.py --db magnetdb.duckdb --assembly M10_A250429_00 exp-scalars

# Assembly-level field-bin distributions from experiment data
python ../apps/tutorials/query_cumstats.py --db magnetdb.duckdb --assembly M10_A250429_00 exp-assembly-bins

# Filter to a single experiment by name
python ../apps/tutorials/query_cumstats.py --db magnetdb.duckdb --assembly M10_A250429_00 \
    --experiment "2025.04.30 - 13:06:03" exp-assembly-bins

# Per-part field-bin distributions for a specific part
python ../apps/tutorials/query_cumstats.py --db magnetdb.duckdb --part M10Bi exp-part-bins \
    --channels Icoil,hoop_stress_proxy --plot
```

| Subcommand | Required flag | Source table |
|------------|--------------|--------------|
| `scalars` | `--assembly` or `--magnet` | `op_run_scalars` |
| `assembly-bins` | `--assembly` | `op_assembly_bin_stats` |
| `magnet-bins` | `--magnet` | `op_part_bin_stats` |
| `part-bins` | `--part` | `op_part_bin_stats` |
| `exp-scalars` | `--assembly` or `--magnet` | `exp_run_scalars` |
| `exp-assembly-bins` | `--assembly` | `exp_assembly_bin_stats` |
| `exp-magnet-bins` | `--magnet` | `exp_part_bin_stats` |
| `exp-part-bins` | `--part` | `exp_part_bin_stats` |

Add `--channels ch1,ch2` to restrict the channel output.  
Add `--plot` to save PNG bar charts alongside the tabular output.  
Add `--experiment <name>` (exp-* subcommands only) to filter to a single experiment.

---

## Aggregation reference

| Derived quantity | SQL expression |
|-----------------|----------------|
| Operating time (h) | `SUM(sum_dt) / 3600` |
| Time-weighted mean | `SUM(sum_x_dt) / SUM(sum_dt)` |
| Time-weighted std | `sqrt(SUM(sum_x2_dt)/SUM(sum_dt) − mean²)` |
| Cumulative integral | `SUM(sum_x_dt)` (energy, heat, …) |
| Peak value ever | `MAX(max_x)` |
| Fatigue proxy | `SUM(sum_x2_dt)` where channel = `hoop_stress_proxy` gives `Σ(I²·dt)` |
