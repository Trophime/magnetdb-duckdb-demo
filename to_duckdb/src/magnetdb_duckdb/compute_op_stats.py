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
       'duration_field_on_s' = sum(dt) where Field > field_threshold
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
    python compute_op_stats.py --db magnetdb.duckdb --records-base /mnt/LNCMIG-Data/records \\
    python compute_op_stats.py --db magnetdb.duckdb --records-base /mnt/LNCMIG-Data/records \\
        --assembly M9_M19061901
    python compute_op_stats.py --db magnetdb.duckdb --records-base /mnt/LNCMIG-Data/records \\
        --assembly M9_M19061901 --type Pupitre --reprocess
    python compute_op_stats.py --db magnetdb.duckdb --records-base /mnt/LNCMIG-Data/records \\
        --assembly M9_M19061901 --type Pupitre --reprocess

Physical constants
------------------
    debitbrut is assumed to be in m³/h.
    Override with --flow-to-m3s if your data uses different units.
    Water: rho = 1000 kg/m³, cp = 4186 J/(kg·K)  →  rho_cp = 4 186 000 J/(m³·K)
"""

import argparse
import json
import sys
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from magnetdb_duckdb.config import DEFAULT_DB, MW_TO_W, SCALAR_CHANNEL_UNITS
from magnetdb_duckdb.populate import _RECORDS_BASE, resolve_operationaldata_path
from magnetdb_duckdb.record_io import MAX_CONSECUTIVE_IO_FAILURES, is_io_error, load_with_retry
from magnetdb_duckdb.schema import ensure_schema

# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------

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

# ---------------------------------------------------------------------------
# File loading
# ---------------------------------------------------------------------------


def _compute_dt(df: pd.DataFrame) -> pd.Series:
    """Return a dt Series (seconds) using Date+Time columns or a 't' column."""
    if "Date" in df.columns and "Time" in df.columns:
        try:
            ts = pd.to_datetime(
                df["Date"].astype(str) + " " + df["Time"].astype(str),
                format="%Y.%m.%d %H:%M:%S",
            )
            dt = ts.diff().dt.total_seconds().fillna(0.0)
            dt = dt.clip(lower=0.0)
            return dt
        except Exception as exc:
            print(f"  [WARN] could not parse Date/Time columns ({exc}); falling back to 't' column")
    if "t" in df.columns:
        dt = df["t"].diff().fillna(0.0).clip(lower=0.0)
        return dt
    # fallback: constant interval from median of non-zero gaps
    if "t" in df.columns:
        median_dt = df["t"].diff().dropna()
        median_dt = median_dt[median_dt > 0].median()
        return pd.Series(
            float(median_dt) if pd.notna(median_dt) else 1.0, index=df.index
        )
    return pd.Series(1.0, index=df.index)


def load_file(path: Path) -> tuple[pd.DataFrame, dict] | None:
    """Load a record file into a DataFrame with a 'dt' column added.

    Tries python_magnetrun.magnetdata.load_magnetdata first; falls back to
    pd.read_csv for plain TSV files. Either way, rows from the first corrupt
    Date/Time on (crash tail) are dropped.
    """
    if not path.exists():
        print(f"  [SKIP] not found: {path.name}")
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
# Database helpers
# ---------------------------------------------------------------------------


def get_operationaldata(con, assembly_name: str, od_type: str | None) -> pd.DataFrame:
    """Return operationaldata rows for an assembly, optionally filtered by type."""
    q = "SELECT id, name, file FROM operationaldata WHERE assembly_name = ?"
    params = [assembly_name]
    if od_type:
        q += " AND type = ?"
        params.append(od_type)
    q += " ORDER BY name"
    return con.execute(q, params).df()


def get_assembly_parts(con, assembly_name: str) -> pd.DataFrame:
    """Return parts with their coil_index for all magnets at an assembly."""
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


def is_processed(con, od_id: int) -> bool:
    return (
        con.execute(
            "SELECT 1 FROM op_stats_processed WHERE operationaldata_id = ?", [od_id]
        ).fetchone()
        is not None
    )


def mark_processed(con, od_id: int, df: pd.DataFrame, bins: list[tuple]) -> None:
    dt_median = float(df["dt"][df["dt"] > 0].median()) if (df["dt"] > 0).any() else 0.0
    con.execute(
        """
        INSERT OR REPLACE INTO op_stats_processed
            (operationaldata_id, processed_at, n_rows, dt_median, bin_config)
        VALUES (?, now(), ?, ?, ?)
        """,
        [od_id, len(df), dt_median, json.dumps(bins)],
    )


# ---------------------------------------------------------------------------
# Stat computation
# ---------------------------------------------------------------------------


def _assign_bins(field: pd.Series, bins: list[tuple]) -> pd.Series:
    """Return the bin_low for each row, or NaN if outside every bin."""
    out = pd.Series(np.nan, index=field.index)
    for low, high in bins:
        mask = (field >= low) & (field < high)
        out[mask] = low
    return out


def _bin_agg(x: pd.Series, dt: pd.Series) -> dict:
    """Aggregate one channel over the rows already filtered to a single bin."""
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


# ── Scalars ─────────────────────────────────────────────────────────────────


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


def compute_scalars(
    df: pd.DataFrame,
    flow_to_m3s: float = FLOW_TO_M3S,
    rho_cp: float = RHO_CP,
    units: dict | None = None,
) -> dict[str, float]:
    """Return per-run scalar statistics."""
    from python_magnetrun.magnetdata_base import _make_ureg

    ureg = _make_ureg()
    units = units or {}

    dt = df["dt"].astype(float)
    scalars: dict[str, float] = {}

    scalars["duration_s"] = float(dt.sum())

    field_on = df[FIELD_COL].astype(float) > FIELD_THRESHOLD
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
        heat_w = delta_t * flow_m3s * rho_cp
        scalars["heat_extracted_j"] = float((heat_w * dt).sum())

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


def insert_scalars(con, od_id: int, scalars: dict[str, float]) -> None:
    for channel, value in scalars.items():
        con.execute(
            "INSERT OR REPLACE INTO op_run_scalars VALUES (?, ?, ?, ?)",
            [od_id, channel, value, SCALAR_CHANNEL_UNITS.get(channel)],
        )


# ── Assembly-level bin stats ─────────────────────────────────────────────────────


def compute_assembly_bin_stats(
    df: pd.DataFrame,
    bins: list[tuple],
    channels: list[str],
) -> list[dict]:
    """Return rows for op_assembly_bin_stats (missing channels are silently skipped)."""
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


def insert_assembly_bin_stats(con, od_id: int, rows: list[dict]) -> None:
    for r in rows:
        con.execute(
            """
            INSERT OR REPLACE INTO op_assembly_bin_stats
                (operationaldata_id, field_bin_low, field_bin_high, channel,
                 n_samples, sum_dt, sum_x_dt, sum_x2_dt, min_x, max_x)
            VALUES (?,?,?,?,?,?,?,?,?,?)
            """,
            [
                od_id,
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


# ── Per-part bin stats ────────────────────────────────────────────────────────


def compute_part_bin_stats(
    df: pd.DataFrame,
    bins: list[tuple],
    part_name: str,
    coil_index: int,
) -> list[dict]:
    """Return rows for op_part_bin_stats for one part/coil.

    Channels computed:
      Icoil             — coil current
      Ucoil             — coil voltage
      hoop_stress_proxy — I^2, proportional to hoop stress (sigma_theta ∝ I^2)

    Only rows where |Icoil| > CURRENT_THRESHOLD are included so that idle
    periods (field off, I ≈ 0) do not dilute the distributions.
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

        # Icoil
        rows.append(
            {
                "part_name": part_name,
                "field_bin_low": low,
                "field_bin_high": high,
                "channel": "Icoil",
                **_bin_agg(i_sub, dt_sub),
            }
        )

        # Ucoil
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

        # Hoop stress proxy (I^2)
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


def insert_part_bin_stats(con, od_id: int, rows: list[dict]) -> None:
    for r in rows:
        con.execute(
            """
            INSERT OR REPLACE INTO op_part_bin_stats
                (operationaldata_id, part_name, field_bin_low, field_bin_high, channel,
                 n_samples, sum_dt, sum_x_dt, sum_x2_dt, min_x, max_x)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)
            """,
            [
                od_id,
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


# ---------------------------------------------------------------------------
# Top-level ingestion
# ---------------------------------------------------------------------------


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
        ``{"new": int, "skipped": int, "errors": list, "missing": int,
        "io_errors": int, "aborted": bool}``; ``missing`` counts the entries
        of ``errors`` whose file does not exist, ``io_errors`` those still
        failing with an I/O error after the retries of
        :func:`record_io.load_with_retry` (not marked processed, so the next
        run retries them). ``aborted`` is True when the run stopped after
        :data:`record_io.MAX_CONSECUTIVE_IO_FAILURES` such files in a row.
    """
    con = duckdb.connect(db_path)
    ensure_schema(con)

    od_df = get_operationaldata(con, assembly_name, od_type)
    parts = get_assembly_parts(con, assembly_name)
    records_path = Path(records_dir)

    results = {"new": 0, "skipped": 0, "errors": [], "missing": 0, "io_errors": 0, "aborted": False}
    consecutive_io_failures = 0

    for _, row in od_df.iterrows():
        od_id = int(row["id"])
        filename = row["file"]

        if not reprocess and is_processed(con, od_id):
            results["skipped"] += 1
            continue

        path = resolve_operationaldata_path(filename, records_base=records_path)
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
            print(f"  processing {filename}  ({len(df)} rows)")

        try:
            # 1. Scalar stats
            scalars = compute_scalars(df, flow_to_m3s, rho_cp, units)
            insert_scalars(con, od_id, scalars)

            # 2. Assembly-level bin stats
            assembly_rows = compute_assembly_bin_stats(df, bins, assembly_channels)
            insert_assembly_bin_stats(con, od_id, assembly_rows)

            # 3. Per-part bin stats
            for _, part in parts.iterrows():
                part_rows = compute_part_bin_stats(
                    df, bins, part["part_name"], int(part["coil_index"])
                )
                insert_part_bin_stats(con, od_id, part_rows)

            mark_processed(con, od_id, df, bins)
            results["new"] += 1

        except Exception as exc:
            results["errors"].append((filename, str(exc)))
            if verbose:
                print(f"  [ERROR] {filename}: {exc}")

    con.close()

    if verbose:
        print(
            f"\nDone — {results['new']} processed, "
            f"{results['skipped']} skipped, "
            f"{len(results['errors'])} errors"
        )
    return results


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _parse_bins(s: str) -> list[tuple[float, float]]:
    """Parse '0:0.1,0.1:5,5:10' into [(0.0, 0.1), (0.1, 5.0), (5.0, 10.0)]."""
    bins = []
    for pair in s.split(","):
        lo, hi = pair.strip().split(":")
        bins.append((float(lo), float(hi)))
    return bins


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Ingest operational statistics into DuckDB.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("--db", default=DEFAULT_DB, help="DuckDB file path")
    parser.add_argument(
        "--records-base",
        default=DEFAULT_RECORDS_BASE,
        dest="records_base",
        help="Directory of record files",
    )
    parser.add_argument("--assembly", default=None, help="Assembly name (FK)")
    parser.add_argument(
        "--site", dest="assembly", help=argparse.SUPPRESS
    )  # deprecated alias — keep for one release cycle, then remove
    parser.add_argument(
        "--type", default=None, help="Filter operationaldata by type, e.g. 'pupitre'"
    )
    parser.add_argument(
        "--bins",
        default=None,
        help="Field bins as 'low1:high1,low2:high2,...' (default: built-in 7-bin set)",
    )
    parser.add_argument(
        "--channels",
        default=",".join(ASSEMBLY_CHANNELS),
        help="Comma-separated assembly-level channels (default: Pmagnet,Ptot,tsb,teb,debitbrut)",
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
    args = parser.parse_args()
    if args.assembly is None:
        parser.error("the following arguments are required: --assembly")

    bins = _parse_bins(args.bins) if args.bins else DEFAULT_BINS
    channels = [c.strip() for c in args.channels.split(",") if c.strip()]

    results = ingest_assembly(
        assembly_name=args.assembly,
        db_path=args.db,
        records_dir=args.records_base,
        od_type=args.type,
        bins=bins,
        assembly_channels=channels,
        flow_to_m3s=args.flow_to_m3s,
        reprocess=args.reprocess,
        verbose=not args.quiet,
    )
    if results["aborted"]:
        sys.exit(1)
    # every attempted file missing: the records base is most likely wrong
    attempted = results["new"] + len(results["errors"])
    if attempted and results["missing"] == attempted:
        print(
            f"Error: none of the {attempted} file(s) were found under {args.records_base}; "
            "check --records-base or ~/.config/python_magnetrun/data_dirs.json."
        )
        sys.exit(1)


if __name__ == "__main__":
    main()
