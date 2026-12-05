#!/usr/bin/env python
"""Compare overview-file Energy against pupitre-derived Energy_j, per overview record.

For each live (``merged_into IS NULL``) ``overview_records`` row:

- Reads the TDMS ``Infos/Energy`` scalar [MWh] from every file in
  ``sources_overview`` and sums them. The column stores bare filenames; each
  is looked up under ``<records-base>/pbsurv/<housing>/Overview/``.
- Matches every file in ``sources_pupitre`` to its ``experiments`` row (by
  ``(assembly_name, basename)``) and sums the matched rows' ``energy_j``
  [J] from ``exp_run_scalars``, converting the total to MWh.

Prints one row per overview record with both totals and their difference.
Rows/files that are missing on disk, unmatched, or not yet processed by
``compute_exp_stats.py`` are counted rather than raising.

Run from the repository root, e.g.::

    python to_duckdb/demos/compare_overview_pupitre_energy.py
    python to_duckdb/demos/compare_overview_pupitre_energy.py --assembly M10_A200122_00
    python to_duckdb/demos/compare_overview_pupitre_energy.py --csv energy_compare.csv
"""

import argparse
from pathlib import Path

import pandas as pd

from magnetdb_duckdb.cli_helpers import add_db_argument, open_db, resolve_record_path
from magnetdb_duckdb.config import J_TO_MWH
from magnetdb_duckdb.populate import _RECORDS_BASE


def _load_experiment_index(con, assembly: str | None) -> dict[tuple[str, str], int]:
    """Map ``(assembly_name, basename(file))`` to ``experiments.id``, warning once on collisions."""
    where = "WHERE assembly_name = ?" if assembly else ""
    params = [assembly] if assembly else []
    rows = con.execute(
        f"SELECT id, assembly_name, file FROM experiments {where}", params
    ).fetchall()

    index: dict[tuple[str, str], int] = {}
    collisions = 0
    for exp_id, assembly_name, file in rows:
        key = (assembly_name, Path(file).name)
        if key in index:
            collisions += 1
            continue
        index[key] = exp_id
    if collisions:
        print(f"  [WARN] {collisions} duplicate (assembly, basename) experiment file names ignored")
    return index


def _load_energy_by_experiment(con) -> dict[int, float]:
    """Map ``experiments.id`` to its ``energy_j`` value from ``exp_run_scalars``."""
    rows = con.execute(
        "SELECT experiment_id, value FROM exp_run_scalars WHERE channel = 'energy_j'"
    ).fetchall()
    return dict(rows)


def sum_overview_energy_mwh(paths: list[str]) -> tuple[float, int, int]:
    """Sum the TDMS ``Infos/Energy`` scalar [MWh] across *paths*.

    Parameters
    ----------
    paths : list of str
        Overview TDMS file paths, already resolved on disk.

    Returns
    -------
    tuple
        ``(total_mwh, n_ok, n_failed)``.
    """
    from python_magnetrun.magnetdata import load_magnetdata

    total = 0.0
    n_ok = 0
    n_failed = 0
    for path in paths:
        try:
            md = load_magnetdata(path)
            total += float(md.Groups["Infos"]["Energy"][:][0])
            n_ok += 1
        except Exception as exc:
            print(f"  [SKIP] overview {path}: {exc}")
            n_failed += 1
    return total, n_ok, n_failed


def sum_pupitre_energy_mwh(
    paths: list[str],
    assembly_name: str,
    exp_index: dict[tuple[str, str], int],
    energy_by_exp: dict[int, float],
) -> tuple[float, int, int, int]:
    """Sum ``energy_j`` [converted to MWh] for the experiments matched to *paths*.

    Parameters
    ----------
    paths : list of str
        Pupitre file names (``overview_records.sources_pupitre``).
    assembly_name : str
        Assembly the overview record belongs to; used to scope the
        ``(assembly_name, basename)`` experiment lookup.
    exp_index : dict
        ``(assembly_name, basename(file))`` -> ``experiments.id``, from
        :func:`_load_experiment_index`.
    energy_by_exp : dict
        ``experiments.id`` -> ``energy_j`` [J], from
        :func:`_load_energy_by_experiment`.

    Returns
    -------
    tuple
        ``(total_mwh, n_matched, n_unmatched, n_no_energy)``.
    """
    total_j = 0.0
    n_matched = 0
    n_unmatched = 0
    n_no_energy = 0
    for path in paths:
        exp_id = exp_index.get((assembly_name, Path(path).name))
        if exp_id is None:
            n_unmatched += 1
            continue
        value = energy_by_exp.get(exp_id)
        if value is None:
            n_no_energy += 1
            continue
        total_j += value
        n_matched += 1
    return total_j / J_TO_MWH, n_matched, n_unmatched, n_no_energy


def _overview_paths(names: list[str], housing: str | None, records_base: Path) -> list[str]:
    """Resolve stored overview filenames on disk; unknown layouts are kept as is."""
    paths = []
    for name in names:
        resolved = resolve_record_path(name, housing or "", records_base)
        paths.append(str(resolved[0]) if resolved else name)
    return paths


def compare_records(
    con, assembly: str | None = None, records_base: Path = _RECORDS_BASE
) -> pd.DataFrame:
    """Build the per-overview-record energy comparison table.

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Read-only connection to the magnetdb database.
    assembly : str, optional
        Restrict to ``overview_records.assembly_name = assembly`` when given.
    records_base : :class:`~pathlib.Path`, optional
        Root of the records tree, where the overview TDMS files are looked up.

    Returns
    -------
    :class:`~pandas.DataFrame`
        One row per live overview record, with overview/pupitre energy
        totals [MWh], their difference, and match/skip counts.
    """
    where = "WHERE merged_into IS NULL"
    params: list[str] = []
    if assembly:
        where += " AND assembly_name = ?"
        params.append(assembly)

    records = con.execute(
        f"SELECT filename, assembly_name, housing, sources_overview, sources_pupitre "
        f"FROM overview_records {where} ORDER BY filename",
        params,
    ).fetchall()

    exp_index = _load_experiment_index(con, assembly)
    energy_by_exp = _load_energy_by_experiment(con)

    rows = []
    for filename, assembly_name, housing, sources_overview, sources_pupitre in records:
        print(f"processing {filename}")
        ovr_mwh, ovr_ok, ovr_failed = sum_overview_energy_mwh(
            _overview_paths(sources_overview or [], housing, records_base)
        )
        pup_mwh, pup_matched, pup_unmatched, pup_no_energy = sum_pupitre_energy_mwh(
            sources_pupitre or [], assembly_name, exp_index, energy_by_exp
        )
        diff_mwh = ovr_mwh - pup_mwh
        rel_diff_pct = (diff_mwh / ovr_mwh * 100.0) if ovr_mwh else float("nan")

        rows.append(
            {
                "filename": filename,
                "assembly_name": assembly_name,
                "overview_energy_mwh": ovr_mwh,
                "overview_files_ok": ovr_ok,
                "overview_files_failed": ovr_failed,
                "pupitre_energy_mwh": pup_mwh,
                "pupitre_files_matched": pup_matched,
                "pupitre_files_unmatched": pup_unmatched,
                "pupitre_files_no_energy": pup_no_energy,
                "diff_mwh": diff_mwh,
                "rel_diff_pct": rel_diff_pct,
            }
        )

    return pd.DataFrame(rows)


def main() -> None:
    """Print, and optionally save as CSV, the per-overview-record energy comparison.

    Returns
    -------
    None
        Exits with status 1 if the database does not exist.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    add_db_argument(parser)
    parser.add_argument("--assembly", default=None, help="Restrict to this assembly_name")
    parser.add_argument(
        "--records-base", type=Path, default=_RECORDS_BASE, dest="records_base",
        help=f"Root of the records tree (default: {_RECORDS_BASE})",
    )
    parser.add_argument("--csv", default=None, help="Optional path to write results as CSV")
    args = parser.parse_args()

    with open_db(args.db) as con:
        df = compare_records(con, assembly=args.assembly, records_base=args.records_base)

    if df.empty:
        print("No live overview_records rows found.")
        return

    print()
    print(df.to_string(index=False))

    if args.csv:
        df.to_csv(args.csv, index=False)
        print(f"\nWrote {len(df)} rows to {args.csv}")


if __name__ == "__main__":
    main()
