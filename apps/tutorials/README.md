# Tutorials

Standalone scripts for exploring the student MagnetDB DuckDB without the full
MagnetDB / Django infrastructure.

They import the `magnetdb_duckdb` package, so install it first, from the
repository root:

```bash
uv pip install -e ./to_duckdb
```

The commands below are run from `to_duckdb/`, where the `.duckdb` files are.

---

## Scripts

| File | Description |
|------|-------------|
| `queries.py` | Ready-to-run DuckDB query examples — copy cells into a Jupyter notebook as a starting point |
| `query_cumstats.py` | Cumulative statistics (energy, heat, hours per field bin) per assembly, magnet or part |
| `stress_map.py` | Backward-compatibility shim — same hoop-stress commands as `magnetdb.py hoop-stress` |
| `statheures_demo.py` | Field-time histogram demo — **does not work with the current database**, see [below](#field-time-statistics-demo) |

---

## Query examples

`queries.py` covers:

- Full assembly → magnet → part → material hierarchy
- `Icoil` → part mapping for a specific magnet
- Experiment records for an assembly
- Helix material comparison
- Coil channel count per magnet
- Parts shared by several magnets
- Assemblies in which a magnet has been used
- Assemblies and magnets in which a part has been used

```bash
python ../apps/tutorials/queries.py                  # newest to_duckdb/magnetdb-*.duckdb
python ../apps/tutorials/queries.py --db FILE
```

The header of the script gives the connection cell to use in Jupyter.

---

## Cumulative statistics

`query_cumstats.py` reads only the pre-computed `op_*` and `exp_*` tables:

```bash
DB=$(ls -t magnetdb-*.duckdb | head -1)
python ../apps/tutorials/query_cumstats.py --db $DB --assembly M9_A190619_00 exp-scalars
python ../apps/tutorials/query_cumstats.py --db $DB --assembly M9_A190619_00 exp-assembly-bins \
    --channels Field --plot
```

Full reference: [query_cumstats.md](../../to_duckdb/docs/query_cumstats.md).

---

## Hoop-stress analysis

The hoop-stress commands are part of the main CLI:

```bash
python magnetdb.py hoop-stress barchart <assembly> [--i-h A] [--i-b A] [--i-s A]
python magnetdb.py hoop-stress history  <assembly> [--pupitre FILE ...] [--use-mrun]
python magnetdb.py hoop-stress stats    <assembly> [--pupitre FILE ...] [--output CSV]
python magnetdb.py hoop-stress fatigue  <assembly> [--pupitre FILE ...] [--bins N]
```

They need `magnettools`. `stress_map.py` accepts the same arguments for
backward compatibility. Full reference:
[hoop-stress.md](../../to_duckdb/docs/hoop-stress.md).

---

## Field-time statistics demo

`statheures_demo.py` was written for the former schema (`sites`,
`site_magnets`, `experiments.site_name`) and file names, and fails on current
databases. For the hours spent per field bin, use `query_cumstats.py
exp-assembly-bins --channels Field --plot` (above); its bins are those chosen
when the statistics were computed.
