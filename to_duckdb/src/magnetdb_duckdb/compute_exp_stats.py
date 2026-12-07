"""
compute_exp_stats.py
====================
Ingest per-file experiment statistics into DuckDB.

For each experiments file not yet processed (files checked as 'unreadable',
or with fewer than 2 data rows, by check_experiment_files.py are left out)
this script:
  1. Loads the record file (via python_magnetrun or pandas fallback); rows
     from the first corrupt timestamp on (crash tail) are dropped.
  2. Computes per-run scalar stats   → exp_run_scalars
       'energy_j'            = sum(Ptot[W] * dt)  (Ptot stored in MW, ×1e6)
       'heat_extracted_j'    = sum((tsb - teb) * Q_m3s * rho_cp * dt)
       'duration_s'          = sum(dt)
       'duration_field_on_s' = sum(dt) where abs(Field) > field_threshold
       'field_max'           = max(Field)
       'field_mean'          = sum(Field * dt) / sum(dt)            (time-weighted)
       'field_std'           = sqrt(sum(Field^2 * dt)/sum(dt) - field_mean^2)  (time-weighted)
       'field_median'        = time-weighted median of Field (no interpolation)
  3. Computes assembly-level field-bin stats → exp_assembly_bin_stats
       channels: Pmagnet, Ptot, tsb, teb, debitbrut  (configurable)
  4. Computes per-part field-bin stats  → exp_part_bin_stats
       channels: Icoil, Ucoil, hoop_stress_proxy (= I^2)
       only rows where |Icoil| > current_threshold are counted
  5. Marks the file as processed in exp_stats_processed (idempotent).

Usage
-----
    python compute_exp_stats.py --db magnetdb.duckdb --assembly M10_A250429_00
    python compute_exp_stats.py --db magnetdb.duckdb --assembly M10_A250429_00 --reprocess

Physical constants
------------------
    debitbrut is assumed to be in m³/h.
    Override with --flow-to-m3s if your data uses different units.
    Water: rho = 1000 kg/m³, cp = 4186 J/(kg·K)  →  rho_cp = 4 186 000 J/(m³·K)
"""

from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from magnetdb_duckdb.file_stats import (
    ASSEMBLY_CHANNELS,
    DEFAULT_BINS,
    DEFAULT_RECORDS_BASE,
    FIELD_COL,
    FLOW_TO_M3S,
    RHO_CP,
    StatsTarget,
    common_parser,
    compute_common_scalars,
    exit_on_failure,
    ingest_files,
    parse_common_args,
)
from magnetdb_duckdb.populate import _SRV_SUBDIR as DEFAULT_SRV_SUBDIR
from magnetdb_duckdb.schema import ensure_schema

TARGET = StatsTarget(prefix="exp", id_column="experiment_id")


def get_experiments(con, assembly_name: str) -> pd.DataFrame:
    """Experiments of *assembly_name* that have statistics to compute.

    Leaves out files checked as ``unreadable`` and files with fewer than 2
    data rows (``file_checks.rows_read``): a single row has no time span.
    Experiments not checked yet are kept.

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Open connection.
    assembly_name : str
        Assembly name.

    Returns
    -------
    :class:`~pandas.DataFrame`
        Columns ``id``, ``name``, ``file``, ``housing``, ordered by name.
    """
    return con.execute(
        """
        SELECT e.id, e.name, e.file, s.housing
        FROM experiments e
        JOIN assemblies s ON s.name = e.assembly_name
        WHERE e.assembly_name = ?
          AND e.file_integrity IS DISTINCT FROM 'unreadable'
          AND COALESCE(CAST(e.file_checks->>'rows_read' AS INTEGER), 2) >= 2
        ORDER BY e.name
        """,
        [assembly_name],
    ).df()


def _weighted_median(x: pd.Series, dt: pd.Series) -> float:
    """Time-weighted median: the value where cumulative ``dt`` reaches half its total."""
    order = np.argsort(x.to_numpy())
    x_sorted = x.to_numpy()[order]
    dt_sorted = dt.to_numpy()[order]
    cum_dt = np.cumsum(dt_sorted)
    half = cum_dt[-1] / 2.0
    idx = int(np.searchsorted(cum_dt, half))
    idx = min(idx, len(x_sorted) - 1)
    return float(x_sorted[idx])


def compute_scalars(
    df: pd.DataFrame,
    flow_to_m3s: float = FLOW_TO_M3S,
    rho_cp: float = RHO_CP,
    units: dict | None = None,
) -> dict[str, float]:
    """Scalars of one experiment: the common ones and the field statistics.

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
        Those of :func:`file_stats.compute_common_scalars`, and ``field_max``,
        ``field_mean``, ``field_std``, ``field_median`` [T].
    """
    scalars = compute_common_scalars(df, flow_to_m3s, rho_cp, units)

    dt = df["dt"].astype(float)
    field = df[FIELD_COL].astype(float)
    sum_dt = float(dt.sum())
    sum_field_dt = float((field * dt).sum())
    field_mean = sum_field_dt / sum_dt
    field_var = float((field**2 * dt).sum()) / sum_dt - field_mean**2
    scalars["field_max"] = float(field.max())
    scalars["field_mean"] = field_mean
    scalars["field_std"] = (max(field_var, 0.0)) ** 0.5
    scalars["field_median"] = _weighted_median(field, dt)
    return scalars


def _experiment_path(file: str, housing: str, records_base: str, srv_subdir: str) -> Path:
    """Path of an experiments.file value; an absolute one is used as is."""
    f = Path(file)
    return f if f.is_absolute() else Path(records_base) / srv_subdir / housing / file


def ingest_assembly(
    assembly_name: str,
    db_path: str,
    records_base: str = DEFAULT_RECORDS_BASE,
    srv_subdir: str = DEFAULT_SRV_SUBDIR,
    bins: list[tuple] = DEFAULT_BINS,
    assembly_channels: list[str] = ASSEMBLY_CHANNELS,
    flow_to_m3s: float = FLOW_TO_M3S,
    rho_cp: float = RHO_CP,
    reprocess: bool = False,
    verbose: bool = True,
) -> dict:
    """Process all experiment files for *assembly_name* and persist stats.

    experiments.file stores only the filename; the full path is reconstructed
    as records_base / srv_subdir / housing / filename.
    If experiments.file is already an absolute path it is used as-is (migration
    backward-compatibility).

    Parameters
    ----------
    assembly_name : str
        Assembly whose experiments are processed.
    db_path : str
        DuckDB file.
    records_base : str, optional
        Root of the records tree.
    srv_subdir : str, optional
        Subdirectory of *records_base* holding the pupitre TXT files.
    bins : list of tuple, optional
        Field bins ``(low, high)`` [T].
    assembly_channels : list of str, optional
        Assembly-level channels to aggregate per bin.
    flow_to_m3s : float, optional
        Conversion factor from ``debitbrut`` to [m³/s].
    rho_cp : float, optional
        Volumetric heat capacity of water [J/(m³·K)].
    reprocess : bool, optional
        Re-compute files that were already processed.
    verbose : bool, optional
        Print per-file progress and a final summary.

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
                _experiment_path(row["file"], row["housing"], records_base, srv_subdir),
            )
            for _, row in get_experiments(con, assembly_name).iterrows()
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
            on_processed=lambda exp_id: con.execute(
                "UPDATE experiments SET status = 'STATS DONE' WHERE id = ?", [exp_id]
            ),
        )


def main() -> None:
    parser = common_parser("Ingest experiment statistics into DuckDB.", __doc__)
    parser.add_argument(
        "--srv-subdir",
        default=DEFAULT_SRV_SUBDIR,
        dest="srv_subdir",
        help=f"Subdirectory under records-base for pupitre TXT files (default: {DEFAULT_SRV_SUBDIR})",
    )
    args, options = parse_common_args(parser)
    results = ingest_assembly(records_base=args.records_base, srv_subdir=args.srv_subdir, **options)
    exit_on_failure(results, args.records_base)


if __name__ == "__main__":
    main()
