"""Statistics of record files, shared by ``compute_exp_stats`` and ``compute_op_stats``.

Loads a pupitre file, computes its scalars and its statistics per field bin, and
stores them in the ``exp_*`` or ``op_*`` tables (:class:`StatsTarget`). The two
scripts choose the files and add their own scalars.
"""

import argparse
import json
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from magnetdb_duckdb.config import DEFAULT_DB, MW_TO_W, SCALAR_CHANNEL_UNITS
from magnetdb_duckdb.populate import _RECORDS_BASE
from magnetdb_duckdb.record_io import MAX_CONSECUTIVE_IO_FAILURES, is_io_error, load_with_retry

DEFAULT_RECORDS_BASE = str(_RECORDS_BASE)

FIELD_COL = "Field"
FIELD_THRESHOLD = 0.1  # T  — minimum field to count as "field on"
CURRENT_THRESHOLD = 0.1  # A  — minimum |Icoil| to count as "coil on"
FLOW_TO_M3S = 1.0 / 3600.0  # m³/h → m³/s
RHO_CP = 1_000.0 * 4_186.0  # J / (m³·K)  water

DEFAULT_BINS: list[tuple[float, float]] = [
    (0.0, 0.1),
    (0.1, 5.0),
    (5.0, 10.0),
    (10.0, 15.0),
    (15.0, 20.0),
    (20.0, 25.0),
    (25.0, 30.0),
    (30.0, 35.0),
    (35.0, 40.0),
    (40.0, 45.0),
]

ASSEMBLY_CHANNELS = ["Field", "Pmagnet", "Ptot", "tsb", "teb", "debitbrut"]


@dataclass(frozen=True)
class StatsTarget:
    """Tables that receive the statistics of one kind of record.

    Parameters
    ----------
    prefix : str
        Prefix of the tables: ``exp`` or ``op``.
    id_column : str
        Column of these tables that refers to the record.
    """

    prefix: str
    id_column: str


# ---------------------------------------------------------------------------
# File loading
# ---------------------------------------------------------------------------


def _compute_dt(df: pd.DataFrame) -> pd.Series:
    """Time step of each row [s], from Date + Time, else from ``t``, else 1 s."""
    if "Date" in df.columns and "Time" in df.columns:
        try:
            ts = pd.to_datetime(
                df["Date"].astype(str) + " " + df["Time"].astype(str),
                format="%Y.%m.%d %H:%M:%S",
            )
            dt = ts.diff().dt.total_seconds().fillna(0.0)
            return dt.clip(lower=0.0)
        except Exception as exc:
            print(f"  [WARN] could not parse Date/Time columns ({exc}); falling back to 't' column")
    if "t" in df.columns:
        return df["t"].diff().fillna(0.0).clip(lower=0.0)
    return pd.Series(1.0, index=df.index)


def load_file(path: Path) -> tuple[pd.DataFrame, dict] | None:
    """Load a record file into a DataFrame with a ``dt`` column added.

    Tries :func:`python_magnetrun.magnetdata.load_magnetdata`, then
    :func:`pandas.read_csv`. Either way, rows from the first corrupt
    Date/Time on (crash tail) are dropped.

    Parameters
    ----------
    path : Path
        Record file.

    Returns
    -------
    tuple or None
        The :class:`~pandas.DataFrame`, with ``dt`` [s], and the units by
        column (empty with the pandas reader); ``None`` when the file is
        missing, unreadable or has no ``Field`` column.

    Raises
    ------
    OSError
        On an I/O error of the records mount (:func:`record_io.is_io_error`).
    """
    if not path.exists():
        print(f"  [SKIP] not found: {path}")
        return None
    try:
        from python_magnetrun.magnetdata import load_magnetdata

        md = load_magnetdata(str(path))
        md.Units()
        data = md.Data
        df = data.to_pandas() if hasattr(data, "to_pandas") else data.copy()
        units = md.units
    except Exception as exc:
        if is_io_error(exc):
            raise
        print(f"  [WARN] python_magnetrun could not load {path.name} ({exc}); falling back to pandas")
        try:
            # Old pupitre files start with a preamble line before the header.
            with open(path) as fh:
                first = fh.readline().rstrip("\n").split("\t")
            skiprows = 0 if FIELD_COL in first else 1
            df = pd.read_csv(path, sep="\t", skiprows=skiprows, low_memory=False)
            if "Date" in df.columns and "Time" in df.columns:
                from python_magnetrun.utils.validation import count_valid_pupitre_rows

                df = df.iloc[: count_valid_pupitre_rows(df["Date"], df["Time"])]
            units = {}
        except Exception as exc:
            if is_io_error(exc):
                raise
            print(f"  [ERROR] cannot read {path.name}: {exc}")
            return None

    if FIELD_COL not in df.columns:
        print(f"  [SKIP] no '{FIELD_COL}' column in {path.name}")
        return None

    df["dt"] = _compute_dt(df)
    return df, units


# ---------------------------------------------------------------------------
# Statistics
# ---------------------------------------------------------------------------


def _assign_bins(field: pd.Series, bins: list[tuple]) -> pd.Series:
    """Lower edge of the bin of each row, NaN outside every bin."""
    out = pd.Series(np.nan, index=field.index)
    for low, high in bins:
        mask = (field >= low) & (field < high)
        out[mask] = low
    return out


def _bin_agg(x: pd.Series, dt: pd.Series) -> dict:
    """Aggregate one channel over the rows of one bin."""
    x = x.astype(float)
    dt = dt.astype(float)
    return {
        "n_samples": len(x),
        "sum_dt": float(dt.sum()),
        "sum_x_dt": float((x * dt).sum()),
        "sum_x2_dt": float((x**2 * dt).sum()),
        "min_x": float(x.min()),
        "max_x": float(x.max()),
    }


def _conversion_factor(units: dict, key: str, target_unit, ureg) -> float | None:
    """Scalar multiplier from ``key``'s declared field unit to ``target_unit``.

    Returns ``None`` when ``key``'s unit is unknown (e.g. CSV fallback load
    path), so the caller can fall back to its historical default. Raises
    ``pint.DimensionalityError`` if the declared unit is incompatible with
    ``target_unit``.
    """
    entry = units.get(key)
    declared_unit = entry[1] if entry else None
    if declared_unit is None:
        return None
    return (1.0 * declared_unit).to(target_unit).magnitude


def compute_common_scalars(
    df: pd.DataFrame,
    flow_to_m3s: float = FLOW_TO_M3S,
    rho_cp: float = RHO_CP,
    units: dict | None = None,
) -> dict[str, float]:
    """Scalars of one run that both scripts store.

    Parameters
    ----------
    df : :class:`~pandas.DataFrame`
        Record with ``Field`` [T] and ``dt`` [s] (:func:`load_file`).
    flow_to_m3s : float, optional
        Factor from ``debitbrut`` to [m³/s], used when its unit is unknown.
    rho_cp : float, optional
        Volumetric heat capacity of water [J/(m³·K)].
    units : dict, optional
        Units by column, from :func:`load_file`.

    Returns
    -------
    dict
        ``duration_s``, ``duration_field_on_s``, and ``energy_j`` /
        ``heat_extracted_j`` when their columns exist.
    """
    from python_magnetrun.magnetdata_base import _make_ureg

    ureg = _make_ureg()
    units = units or {}

    dt = df["dt"].astype(float)
    scalars: dict[str, float] = {}

    scalars["duration_s"] = float(dt.sum())

    # absolute value: a reversed magnet is on too
    field_on = df[FIELD_COL].astype(float).abs() > FIELD_THRESHOLD
    scalars["duration_field_on_s"] = float(dt[field_on].sum())

    if "Ptot" in df.columns:
        ptot_to_w = _conversion_factor(units, "Ptot", ureg.watt, ureg)
        if ptot_to_w is None:
            ptot_to_w = MW_TO_W
        scalars["energy_j"] = float((df["Ptot"].astype(float) * ptot_to_w * dt).sum())

    if all(c in df.columns for c in ("tsb", "teb", "debitbrut")):
        for key in ("tsb", "teb"):
            entry = units.get(key)
            if (
                entry
                and entry[1] is not None
                and entry[1].dimensionality != ureg.degC.dimensionality
            ):
                raise ValueError(
                    f"compute_scalars: expected a temperature unit for {key!r}, got {entry[1]}"
                )
        delta_t = df["tsb"].astype(float) - df["teb"].astype(float)

        debit_to_m3s = _conversion_factor(
            units, "debitbrut", ureg.meter**3 / ureg.second, ureg
        )
        if debit_to_m3s is None:
            debit_to_m3s = flow_to_m3s
        flow_m3s = df["debitbrut"].astype(float) * debit_to_m3s
        scalars["heat_extracted_j"] = float((delta_t * flow_m3s * rho_cp * dt).sum())

    return scalars


def compute_assembly_bin_stats(
    df: pd.DataFrame, bins: list[tuple], channels: list[str]
) -> list[dict]:
    """Statistics of each channel per field bin.

    Samples whose field is in no bin, a negative one included, are left out.

    Parameters
    ----------
    df : :class:`~pandas.DataFrame`
        Record with ``Field`` [T] and ``dt`` [s].
    bins : list of tuple
        Field bins ``(low, high)`` [T].
    channels : list of str
        Columns to aggregate; those missing from *df* are skipped.

    Returns
    -------
    list of dict
        Rows for :func:`insert_assembly_bin_stats`.
    """
    field = df[FIELD_COL].astype(float)
    bin_low = _assign_bins(field, bins)
    rows = []
    for low, high in bins:
        mask = bin_low == low
        sub = df[mask]
        if sub.empty:
            continue
        for ch in channels:
            if ch not in sub.columns:
                continue
            agg = _bin_agg(sub[ch], sub["dt"])
            rows.append(
                {"field_bin_low": low, "field_bin_high": high, "channel": ch, **agg}
            )
    return rows


def compute_part_bin_stats(
    df: pd.DataFrame, bins: list[tuple], part_name: str, coil_index: int
) -> list[dict]:
    """Statistics of one coil per field bin.

    Channels: ``Icoil``, ``Ucoil`` and ``hoop_stress_proxy`` (I², proportional
    to the hoop stress). Only rows with ``|Icoil| > CURRENT_THRESHOLD`` count,
    so that idle periods do not dilute the distributions.

    Parameters
    ----------
    df : :class:`~pandas.DataFrame`
        Record with ``Field`` [T], ``dt`` [s] and ``Icoil<n>`` [A].
    bins : list of tuple
        Field bins ``(low, high)`` [T].
    part_name : str
        Part the coil belongs to.
    coil_index : int
        Number *n* of the ``Icoil<n>`` / ``Ucoil<n>`` columns.

    Returns
    -------
    list of dict
        Rows for :func:`insert_part_bin_stats`; empty without ``Icoil<n>``.
    """
    i_col = f"Icoil{coil_index}"
    u_col = f"Ucoil{coil_index}"
    if i_col not in df.columns:
        return []

    field = df[FIELD_COL].astype(float)
    icoil = df[i_col].astype(float)
    active = icoil.abs() > CURRENT_THRESHOLD
    bin_low = _assign_bins(field, bins)

    rows = []
    for low, high in bins:
        mask = (bin_low == low) & active
        sub = df[mask]
        if sub.empty:
            continue

        i_sub = sub[i_col].astype(float)
        dt_sub = sub["dt"]

        rows.append(
            {
                "part_name": part_name,
                "field_bin_low": low,
                "field_bin_high": high,
                "channel": "Icoil",
                **_bin_agg(i_sub, dt_sub),
            }
        )

        if u_col in sub.columns:
            rows.append(
                {
                    "part_name": part_name,
                    "field_bin_low": low,
                    "field_bin_high": high,
                    "channel": "Ucoil",
                    **_bin_agg(sub[u_col].astype(float), dt_sub),
                }
            )

        rows.append(
            {
                "part_name": part_name,
                "field_bin_low": low,
                "field_bin_high": high,
                "channel": "hoop_stress_proxy",
                **_bin_agg(i_sub**2, dt_sub),
            }
        )

    return rows


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------


def get_assembly_parts(con, assembly_name: str) -> pd.DataFrame:
    """Parts of the magnets of an assembly that have a coil index.

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Open connection.
    assembly_name : str
        Assembly name.

    Returns
    -------
    :class:`~pandas.DataFrame`
        Columns ``part_name``, ``coil_index``, ``magnet_name``.
    """
    return con.execute(
        """
        SELECT p.name AS part_name, mp.coil_index, mp.magnet_name
        FROM assembly_magnets sm
        JOIN magnet_parts mp ON mp.magnet_name = sm.magnet_name
        JOIN parts p         ON p.name = mp.part_name
        WHERE sm.assembly_name = ?
          AND mp.coil_index IS NOT NULL
        ORDER BY mp.coil_index
        """,
        [assembly_name],
    ).df()


def is_processed(con, target: StatsTarget, record_id: int) -> bool:
    """Tell whether a record was already processed.

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Open connection.
    target : StatsTarget
        Tables to use.
    record_id : int
        Id of the record.

    Returns
    -------
    bool
        ``True`` when its statistics are stored.
    """
    return (
        con.execute(
            f"SELECT 1 FROM {target.prefix}_stats_processed WHERE {target.id_column} = ?", [record_id]
        ).fetchone()
        is not None
    )


def mark_processed(con, target: StatsTarget, record_id: int, df: pd.DataFrame, bins: list[tuple]) -> None:
    """Note that a record was processed.

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Open connection.
    target : StatsTarget
        Tables to use.
    record_id : int
        Id of the record.
    df : :class:`~pandas.DataFrame`
        The record, with ``dt`` [s].
    bins : list of tuple
        Field bins used [T].

    Returns
    -------
    None
    """
    dt_median = float(df["dt"][df["dt"] > 0].median()) if (df["dt"] > 0).any() else 0.0
    con.execute(
        f"""
        INSERT OR REPLACE INTO {target.prefix}_stats_processed
            ({target.id_column}, processed_at, n_rows, dt_median, bin_config)
        VALUES (?, now(), ?, ?, ?)
        """,
        [record_id, len(df), dt_median, json.dumps(bins)],
    )


def insert_scalars(con, target: StatsTarget, record_id: int, scalars: dict[str, float]) -> None:
    """Store the scalars of a record, replacing existing values.

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Open connection.
    target : StatsTarget
        Tables to use.
    record_id : int
        Id of the record.
    scalars : dict
        Value by channel (units in ``config.SCALAR_CHANNEL_UNITS``).

    Returns
    -------
    None
    """
    for channel, value in scalars.items():
        con.execute(
            f"INSERT OR REPLACE INTO {target.prefix}_run_scalars VALUES (?, ?, ?, ?)",
            [record_id, channel, value, SCALAR_CHANNEL_UNITS.get(channel)],
        )


def insert_assembly_bin_stats(con, target: StatsTarget, record_id: int, rows: list[dict]) -> None:
    """Store rows of :func:`compute_assembly_bin_stats`, replacing existing ones.

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Open connection.
    target : StatsTarget
        Tables to use.
    record_id : int
        Id of the record.
    rows : list of dict
        Rows to store.

    Returns
    -------
    None
    """
    for r in rows:
        con.execute(
            f"""
            INSERT OR REPLACE INTO {target.prefix}_assembly_bin_stats
                ({target.id_column}, field_bin_low, field_bin_high, channel,
                 n_samples, sum_dt, sum_x_dt, sum_x2_dt, min_x, max_x)
            VALUES (?,?,?,?,?,?,?,?,?,?)
            """,
            [
                record_id,
                r["field_bin_low"],
                r["field_bin_high"],
                r["channel"],
                r["n_samples"],
                r["sum_dt"],
                r["sum_x_dt"],
                r["sum_x2_dt"],
                r["min_x"],
                r["max_x"],
            ],
        )


def insert_part_bin_stats(con, target: StatsTarget, record_id: int, rows: list[dict]) -> None:
    """Store rows of :func:`compute_part_bin_stats`, replacing existing ones.

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Open connection.
    target : StatsTarget
        Tables to use.
    record_id : int
        Id of the record.
    rows : list of dict
        Rows to store.

    Returns
    -------
    None
    """
    for r in rows:
        con.execute(
            f"""
            INSERT OR REPLACE INTO {target.prefix}_part_bin_stats
                ({target.id_column}, part_name, field_bin_low, field_bin_high, channel,
                 n_samples, sum_dt, sum_x_dt, sum_x2_dt, min_x, max_x)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)
            """,
            [
                record_id,
                r["part_name"],
                r["field_bin_low"],
                r["field_bin_high"],
                r["channel"],
                r["n_samples"],
                r["sum_dt"],
                r["sum_x_dt"],
                r["sum_x2_dt"],
                r["min_x"],
                r["max_x"],
            ],
        )


def ingest_files(
    con,
    target: StatsTarget,
    assembly_name: str,
    files: Iterable[tuple[int, str, Path]],
    compute_scalars: Callable[..., dict[str, float]],
    bins: list[tuple] = DEFAULT_BINS,
    assembly_channels: list[str] = ASSEMBLY_CHANNELS,
    flow_to_m3s: float = FLOW_TO_M3S,
    rho_cp: float = RHO_CP,
    reprocess: bool = False,
    verbose: bool = True,
    on_processed: Callable[[int], None] | None = None,
) -> dict:
    """Compute and store the statistics of the record files of an assembly.

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Open connection, schema up to date.
    target : StatsTarget
        Tables to fill.
    assembly_name : str
        Assembly the files belong to; gives the parts.
    files : iterable of tuple
        ``(id, file name as stored, path)`` of each record.
    compute_scalars : callable
        Called as ``compute_scalars(df, flow_to_m3s, rho_cp, units)``.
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
    on_processed : callable, optional
        Called with the id of each record once its statistics are stored.

    Returns
    -------
    dict
        ``{"new": int, "skipped": int, "errors": list, "missing": int,
        "io_errors": int, "aborted": bool}``; ``missing`` counts the entries
        of ``errors`` whose file does not exist, ``io_errors`` those still
        failing with an I/O error after the retries of
        :func:`record_io.load_with_retry` (not marked processed, so the next
        run retries them). ``aborted`` is True when the run stopped after
        :data:`record_io.MAX_CONSECUTIVE_IO_FAILURES` such files in a row.
    """
    parts = get_assembly_parts(con, assembly_name)

    results = {"new": 0, "skipped": 0, "errors": [], "missing": 0, "io_errors": 0, "aborted": False}
    consecutive_io_failures = 0

    for record_id, filename, path in files:
        if not reprocess and is_processed(con, target, record_id):
            results["skipped"] += 1
            continue

        try:
            result = load_with_retry(load_file, path, verbose=verbose)
            missing = result is None and not path.exists()
        except OSError as exc:
            if not is_io_error(exc):
                raise
            results["errors"].append((filename, str(exc)))
            results["io_errors"] += 1
            consecutive_io_failures += 1
            print(f"  [IOERR] giving up on {path.name}: {exc}")
            if consecutive_io_failures >= MAX_CONSECUTIVE_IO_FAILURES:
                print(f"  [IOERR] {consecutive_io_failures} files in a row failed: mount looks down, stopping.")
                results["aborted"] = True
                break
            continue
        consecutive_io_failures = 0
        if result is None:
            results["errors"].append(filename)
            if missing:
                results["missing"] += 1
            continue
        df, units = result

        if verbose:
            print(f"  processing {path.name}  ({len(df)} rows)")

        try:
            scalars = compute_scalars(df, flow_to_m3s, rho_cp, units)
            insert_scalars(con, target, record_id, scalars)

            assembly_rows = compute_assembly_bin_stats(df, bins, assembly_channels)
            insert_assembly_bin_stats(con, target, record_id, assembly_rows)

            for _, part in parts.iterrows():
                part_rows = compute_part_bin_stats(
                    df, bins, part["part_name"], int(part["coil_index"])
                )
                insert_part_bin_stats(con, target, record_id, part_rows)

            mark_processed(con, target, record_id, df, bins)
            if on_processed is not None:
                on_processed(record_id)

            results["new"] += 1

        except Exception as exc:
            results["errors"].append((filename, str(exc)))
            if verbose:
                print(f"  [ERROR] {path.name}: {exc}")

    if verbose:
        print(
            f"\nDone — {results['new']} processed, "
            f"{results['skipped']} skipped, "
            f"{len(results['errors'])} errors"
        )
    return results


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------


def _parse_bins(s: str) -> list[tuple[float, float]]:
    """Parse '0:0.1,0.1:5,5:10' into [(0.0, 0.1), (0.1, 5.0), (5.0, 10.0)]."""
    bins = []
    for pair in s.split(","):
        lo, hi = pair.strip().split(":")
        bins.append((float(lo), float(hi)))
    return bins


def common_parser(description: str, epilog: str | None) -> argparse.ArgumentParser:
    """Parser with the options common to both scripts.

    Parameters
    ----------
    description : str
        One-line description of the script.
    epilog : str or None
        Text after the options, e.g. the docstring of the script.

    Returns
    -------
    argparse.ArgumentParser
        Parser to complete, then pass to :func:`parse_common_args`.
    """
    parser = argparse.ArgumentParser(
        description=description,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=epilog,
    )
    parser.add_argument("--db", default=DEFAULT_DB, help="DuckDB file path")
    parser.add_argument("--assembly", default=None, help="Assembly name (FK)")
    parser.add_argument(
        "--site", dest="assembly", help=argparse.SUPPRESS
    )  # deprecated alias — keep for one release cycle, then remove
    parser.add_argument(
        "--records-base",
        default=DEFAULT_RECORDS_BASE,
        dest="records_base",
        help=f"Root directory for record files (default: {DEFAULT_RECORDS_BASE})",
    )
    parser.add_argument(
        "--bins",
        default=None,
        help="Field bins as 'low1:high1,low2:high2,...' (default: built-in 10-bin set)",
    )
    parser.add_argument(
        "--channels",
        default=",".join(ASSEMBLY_CHANNELS),
        help="Comma-separated assembly-level channels",
    )
    parser.add_argument(
        "--flow-to-m3s",
        type=float,
        default=FLOW_TO_M3S,
        help="Unit conversion: debitbrut → m³/s (default 1/3600 for m³/h input)",
    )
    parser.add_argument(
        "--reprocess", action="store_true", help="Re-compute already-processed files"
    )
    parser.add_argument("--quiet", action="store_true", help="Suppress per-file output")
    return parser


def parse_common_args(parser: argparse.ArgumentParser) -> tuple[argparse.Namespace, dict]:
    """Parse the command line of a statistics script.

    Parameters
    ----------
    parser : argparse.ArgumentParser
        Parser from :func:`common_parser`.

    Returns
    -------
    tuple
        The arguments, and the keyword arguments they give to the
        ``ingest_assembly`` of both scripts.
    """
    args = parser.parse_args()
    if args.assembly is None:
        parser.error("the following arguments are required: --assembly")

    bins = _parse_bins(args.bins) if args.bins else DEFAULT_BINS
    channels = [c.strip() for c in args.channels.split(",") if c.strip()]

    return args, {
        "assembly_name": args.assembly,
        "db_path": args.db,
        "bins": bins,
        "assembly_channels": channels,
        "flow_to_m3s": args.flow_to_m3s,
        "reprocess": args.reprocess,
        "verbose": not args.quiet,
    }


def exit_on_failure(results: dict, records_base: str) -> None:
    """Exit with code 1 when the run was aborted or found none of its files.

    Parameters
    ----------
    results : dict
        Result of :func:`ingest_files`.
    records_base : str
        Root of the records tree, for the message.

    Returns
    -------
    None
    """
    if results["aborted"]:
        sys.exit(1)
    # every attempted file missing: the records base is most likely wrong
    attempted = results["new"] + len(results["errors"])
    if attempted and results["missing"] == attempted:
        print(
            f"Error: none of the {attempted} file(s) were found under {records_base}; "
            "check --records-base or ~/.config/python_magnetrun/data_dirs.json."
        )
        sys.exit(1)
