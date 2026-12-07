# Cumulative statistics queries — `query_cumstats.py`

[`apps/tutorials/query_cumstats.py`](../../apps/tutorials/query_cumstats.py) is a **read-only** tool that aggregates pre-computed statistics stored in the `op_*` and `exp_*` tables. No raw record files are ever re-read.

Two parallel families of subcommands are provided:

| Family | Source tables | Description |
|--------|--------------|-------------|
| `scalars`, `assembly-bins`, `magnet-bins`, `part-bins` | `op_run_scalars`, `op_assembly_bin_stats`, `op_part_bin_stats` | Cumulative stats from operational data files |
| `exp-scalars`, `exp-assembly-bins`, `exp-magnet-bins`, `exp-part-bins` | `exp_run_scalars`, `exp_assembly_bin_stats`, `exp_part_bin_stats` | Cumulative stats from experiment records |

Both families share identical aggregation logic, CLI flags, and output helpers.

---

## Prerequisites

The relevant compute step must have been run before querying:

- **Operational data** — `compute_op_stats.py` (see [statistics.md](statistics.md))
- **Experiment data** — `compute_exp_stats.py` (same approach, `exp_*` tables)

Hoop-stress results are not read here; see [hoop-stress.md](hoop-stress.md).

---

## CLI reference

Run from `to_duckdb/`:

```
python ../apps/tutorials/query_cumstats.py <subcommand> [options]
```

### Global options

| Flag | Default | Description |
|------|---------|-------------|
| `--db` | `test-magnetdb.duckdb` | Path to DuckDB file |
| `--assembly` | — | Assembly name (FK into `assemblies`) |
| `--magnet` | — | Magnet name |
| `--part` | — | Part name |
| `--channels` | all | Comma-separated channel filter, e.g. `Ptot,tsb` (ignored by `scalars` / `exp-scalars`) |
| `--experiment` | all | Filter `exp-*` commands to a single experiment by name |
| `--plot` | off | Show and save PNG bar charts alongside tabular output (`*-bins` commands) |

### Subcommands — operational data

| Subcommand | Required flag | Source table | Description |
|------------|--------------|-------------|-------------|
| `scalars` | `--assembly` or `--magnet` | `op_run_scalars` | Total scalar quantities (energy, heat, duration) |
| `assembly-bins` | `--assembly` | `op_assembly_bin_stats` | Field-bin distributions at assembly level |
| `magnet-bins` | `--magnet` | `op_part_bin_stats` | Per-part field-bin distributions for a magnet |
| `part-bins` | `--part` | `op_part_bin_stats` | Field-bin distributions for a single part |

### Subcommands — experiment data

| Subcommand | Required flag | Source table | Description |
|------------|--------------|-------------|-------------|
| `exp-scalars` | `--assembly` or `--magnet` | `exp_run_scalars` | Total scalar quantities across experiments |
| `exp-assembly-bins` | `--assembly` | `exp_assembly_bin_stats` | Field-bin distributions at assembly level |
| `exp-magnet-bins` | `--magnet` | `exp_part_bin_stats` | Per-part field-bin distributions for a magnet |
| `exp-part-bins` | `--part` | `exp_part_bin_stats` | Field-bin distributions for a single part |

---

## Examples

### Operational data

```bash
DB=$(ls -t magnetdb-*.duckdb | head -1)   # newest database

# Scalar totals for an assembly (energy, heat, duration)
python ../apps/tutorials/query_cumstats.py --db $DB --assembly M9_A190619_00 scalars

# Scalar totals aggregated over all runs of a magnet
python ../apps/tutorials/query_cumstats.py --db $DB --magnet M9Bitters scalars

# Field-bin distribution at assembly level — all channels, tabular
python ../apps/tutorials/query_cumstats.py --db $DB --assembly M9_A190619_00 assembly-bins

# Selected channels with bar-chart PNG
python ../apps/tutorials/query_cumstats.py --db $DB --assembly M9_A190619_00 assembly-bins \
    --channels Ptot,tsb --plot

# Per-part stats for all parts of a magnet
python ../apps/tutorials/query_cumstats.py --db $DB --magnet M9Bitters magnet-bins --plot

# Stats for a single part across all runs and assemblies
python ../apps/tutorials/query_cumstats.py --db $DB --part M9Bi part-bins \
    --channels Icoil,hoop_stress_proxy --plot
```

### Experiment data

```bash
# Scalar totals for an assembly from experiment records
python ../apps/tutorials/query_cumstats.py --db $DB --assembly M9_A190619_00 exp-scalars

# Field-bin distribution at assembly level
python ../apps/tutorials/query_cumstats.py --db $DB --assembly M9_A190619_00 exp-assembly-bins

# Restrict to a single named experiment
python ../apps/tutorials/query_cumstats.py --db $DB --assembly M9_A190619_00 \
    --experiment "2019.06.19 - 17:08:29" exp-assembly-bins

# Per-part field-bin stats for a magnet (with plot)
python ../apps/tutorials/query_cumstats.py --db $DB --magnet M9Bitters exp-magnet-bins --plot

# Stats for a single part across all experiments
python ../apps/tutorials/query_cumstats.py --db $DB --part M9Bi exp-part-bins \
    --channels Icoil,hoop_stress_proxy --plot

# Same part, restricted to one experiment
python ../apps/tutorials/query_cumstats.py --db $DB --part M9Bi \
    --experiment "2019.06.19 - 17:08:29" exp-part-bins
```

---

## Output formats

### Scalar output (`scalars` / `exp-scalars`)

```
───────────────────────────────────────────────────────
  Scalar statistics — M9_A190619_00
───────────────────────────────────────────────────────
  Field-on duration                    397.660  h  (192 files)
  Total duration                       475.270  h  (192 files)
  Electrical energy                   3905.357  MWh  (192 files)
  Heat extracted                      4694.308  MWh  (192 files)
```

Only these four channels are totalled: the other stored scalars (`field_max`, `teb_mean`, …) are per-run values that cannot be summed.

### Bin output (`assembly-bins`, `magnet-bins`, `part-bins` and `exp-*` variants)

```
──────────────────────────────────────────────────────────────────────
  Ptot — assembly M9_A190619_00
  Bin (T)             Hours         Mean        Std        Min        Max
──────────────────────────────────────────────────────────────────────
  0.0–0.1            77.603        0.033      0.563      0.000     19.850
  0.1–5.0            33.018        0.239      1.275      0.000     19.850
  5.0–10.0           35.123        1.453      1.399      0.000     19.850
  ...
```

### Plot output (`--plot`)

PNG files are written in the current directory:

- assembly-level commands: one figure, `cumstats_assembly_<assembly>.png`, with one graph per channel. `assembly-bins` and `exp-assembly-bins` use the same name, so the second run overwrites the first;
- magnet and part commands: one figure per channel, `cumstats_<scope>_<channel>.png` (e.g. `cumstats_magnet_M9Bitters_Icoil.png`), with one bar group per part.

---

## Python API

The query functions can be imported and called directly. The script is not part of the `magnetdb_duckdb` package, so its folder must be on the path (here from `to_duckdb/`):

```python
import sys

from magnetdb_duckdb.cli_helpers import latest_db, open_db

sys.path.insert(0, "../apps/tutorials")
from query_cumstats import (
    # Operational
    query_scalars,
    query_assembly_bins,
    query_magnet_bins,
    query_part_bins,
    # Experiment
    query_exp_scalars,
    query_exp_assembly_bins,
    query_exp_magnet_bins,
    query_exp_part_bins,
)

con = open_db(latest_db())   # newest to_duckdb/magnetdb-*.duckdb, read-only

# All functions return a pandas DataFrame.
df_scalars   = query_scalars(con, assembly_name="M9_A190619_00")
df_assembly  = query_assembly_bins(con, "M9_A190619_00", channels=["Ptot", "tsb"])
df_magnet    = query_magnet_bins(con, "M9Bitters")
df_part      = query_part_bins(con, "M9Bi", channels=["Icoil"])

# Experiment variants — identical signatures, extra experiment_name kwarg
df_exp_assembly = query_exp_assembly_bins(con, "M9_A190619_00", channels=["Ptot"])
df_exp_part     = query_exp_part_bins(con, "M9Bi", experiment_name="2019.06.19 - 17:08:29")

con.close()
```

The `*_bins` functions accept `channels: list[str] | None` to restrict output. The `exp_*` variants additionally accept `experiment_name: str | None`.

---

## Aggregation reference

These expressions are applied in every bin query:

| Derived quantity | SQL expression |
|-----------------|----------------|
| Operating time (h) | `SUM(sum_dt) / 3600` |
| Time-weighted mean | `SUM(sum_x_dt) / SUM(sum_dt)` |
| Time-weighted std | `sqrt(SUM(sum_x2_dt)/SUM(sum_dt) − mean²)` |
| Cumulative integral | `SUM(sum_x_dt)` (energy, heat, …) |
| Peak value | `MAX(max_x)` |

The five primitive columns (`sum_dt`, `sum_x_dt`, `sum_x2_dt`, `min_x`, `max_x`) are **additive**: summing over any subset of files or experiments produces a valid cumulative result without re-reading raw data.

---

## Related documentation

| Topic | File |
|-------|------|
| Ingesting operational statistics | [statistics.md](statistics.md) |
| Hoop-stress compute and visualisation | [hoop-stress.md](hoop-stress.md) |
| Database schema reference | [schema.md](schema.md) |
| Populating TDMS / pupitre tables | [populate.md](populate.md) |
