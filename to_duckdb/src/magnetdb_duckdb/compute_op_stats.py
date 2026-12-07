"""
compute_op_stats.py
===================
Ingest per-file operational statistics into DuckDB.

For each operationaldata file not yet processed this script:
  1. Loads the record file (via python_magnetrun or pandas fallback).
  2. Computes per-run scalar stats   → op_run_scalars
       'energy_j'            = sum(Ptot[W] * dt)  (Ptot stored in MW, ×1e6)
       'heat_extracted_j'    = sum((tsb - teb) * Q_m3s * rho_cp * dt)
       'duration_s'          = sum(dt)
       'duration_field_on_s' = sum(dt) where abs(Field) > field_threshold
       'teb_mean' / 'bp_mean'   = sample mean of teb [degC] / BP [bar] (non-NaN)
       'teb_count' / 'bp_count' = number of non-NaN samples behind each mean
  3. Computes assembly-level field-bin stats → op_assembly_bin_stats
       channels: Pmagnet, Ptot, tsb, teb, debitbrut  (configurable)
  4. Computes per-part field-bin stats  → op_part_bin_stats
       channels: Icoil, Ucoil, hoop_stress_proxy (= I^2)
       only rows where |Icoil| > current_threshold are counted
  5. Marks the file as processed in op_stats_processed (idempotent).

Usage
-----
    python compute_op_stats.py --db magnetdb.duckdb --assembly M10_A250429_00
    python compute_op_stats.py --db magnetdb.duckdb --assembly M10_A250429_00 \\
        --type Pupitre --reprocess

Physical constants
------------------
    debitbrut is assumed to be in m³/h.
    Override with --flow-to-m3s if your data uses different units.
    Water: rho = 1000 kg/m³, cp = 4186 J/(kg·K)  →  rho_cp = 4 186 000 J/(m³·K)
"""

from pathlib import Path

import duckdb
import pandas as pd

from magnetdb_duckdb.file_stats import (
    ASSEMBLY_CHANNELS,
    DEFAULT_BINS,
    FLOW_TO_M3S,
    RHO_CP,
    StatsTarget,
    common_parser,
    compute_common_scalars,
    exit_on_failure,
    ingest_files,
    parse_common_args,
)
from magnetdb_duckdb.populate import resolve_operationaldata_path
from magnetdb_duckdb.schema import ensure_schema

TARGET = StatsTarget(prefix="op", id_column="operationaldata_id")


def get_operationaldata(con, assembly_name: str, od_type: str | None) -> pd.DataFrame:
    """Operational data files of an assembly.

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Open connection.
    assembly_name : str
        Assembly name.
    od_type : str or None
        Keep this type only (e.g. ``"Pupitre"``); all types when ``None``.

    Returns
    -------
    :class:`~pandas.DataFrame`
        Columns ``id``, ``name``, ``file``, ordered by name.
    """
    q = "SELECT id, name, file FROM operationaldata WHERE assembly_name = ?"
    params = [assembly_name]
    if od_type:
        q += " AND type = ?"
        params.append(od_type)
    q += " ORDER BY name"
    return con.execute(q, params).df()


def compute_scalars(
    df: pd.DataFrame,
    flow_to_m3s: float = FLOW_TO_M3S,
    rho_cp: float = RHO_CP,
    units: dict | None = None,
) -> dict[str, float]:
    """Scalars of one operational file: the common ones and the ``teb`` / ``BP`` means.

    Parameters
    ----------
    df : :class:`~pandas.DataFrame`
        Record with ``Field`` [T] and ``dt`` [s] (:func:`file_stats.load_file`).
    flow_to_m3s : float, optional
        Factor from ``debitbrut`` to [m³/s], used when its unit is unknown.
    rho_cp : float, optional
        Volumetric heat capacity of water [J/(m³·K)].
    units : dict, optional
        Units by column, from :func:`file_stats.load_file`.

    Returns
    -------
    dict
        Those of :func:`file_stats.compute_common_scalars`, and ``teb_mean``
        [degC], ``bp_mean`` [bar] with their sample counts ``teb_count``,
        ``bp_count``, when their columns exist.
    """
    scalars = compute_common_scalars(df, flow_to_m3s, rho_cp, units)

    # plain sample means (as overview_records.teb / bp), with the sample
    # counts that weight several files together
    for column, prefix in (("teb", "teb"), ("BP", "bp")):
        if column not in df.columns:
            continue
        values = df[column].astype(float).dropna()
        if len(values):
            scalars[f"{prefix}_mean"] = float(values.mean())
            scalars[f"{prefix}_count"] = float(len(values))

    return scalars


def ingest_assembly(
    assembly_name: str,
    db_path: str,
    records_dir: str,
    od_type: str | None = None,
    bins: list[tuple] = DEFAULT_BINS,
    assembly_channels: list[str] = ASSEMBLY_CHANNELS,
    flow_to_m3s: float = FLOW_TO_M3S,
    rho_cp: float = RHO_CP,
    reprocess: bool = False,
    verbose: bool = True,
) -> dict:
    """Process all operationaldata files for *assembly_name* and persist stats.

    Parameters
    ----------
    assembly_name : str
        Assembly FK (must exist in the ``assemblies`` table).
    db_path : str
        Path to the DuckDB file.
    records_dir : str
        Root of the records tree; ``operationaldata.file`` values are
        resolved relative to it (see :func:`populate.resolve_operationaldata_path`).
    od_type : str, optional
        Filter operationaldata by type (e.g. ``"Pupitre"``), or None for all.
    bins : list of tuple
        List of (low, high) field bins in Tesla.
    assembly_channels : list of str
        Columns to track in ``op_assembly_bin_stats``.
    flow_to_m3s : float
        Unit conversion for debitbrut → m³/s (default: 1/3600 for m³/h).
    rho_cp : float
        Water rho*cp in J/(m³·K) (default: 4 186 000).
    reprocess : bool
        If True, overwrite already-processed files.
    verbose : bool
        Print progress lines.

    Returns
    -------
    dict
        Counts of the run, see :func:`file_stats.ingest_files`.
    """
    with duckdb.connect(db_path) as con:
        ensure_schema(con)
        files = (
            (
                int(row["id"]),
                row["file"],
                resolve_operationaldata_path(row["file"], records_base=Path(records_dir)),
            )
            for _, row in get_operationaldata(con, assembly_name, od_type).iterrows()
        )
        return ingest_files(
            con,
            TARGET,
            assembly_name,
            files,
            compute_scalars,
            bins=bins,
            assembly_channels=assembly_channels,
            flow_to_m3s=flow_to_m3s,
            rho_cp=rho_cp,
            reprocess=reprocess,
            verbose=verbose,
        )


def main() -> None:
    parser = common_parser("Ingest operational statistics into DuckDB.", __doc__)
    parser.add_argument(
        "--type", default=None, help="Filter operationaldata by type, e.g. 'Pupitre'"
    )
    args, options = parse_common_args(parser)
    results = ingest_assembly(records_dir=args.records_base, od_type=args.type, **options)
    exit_on_failure(results, args.records_base)


if __name__ == "__main__":
    main()
