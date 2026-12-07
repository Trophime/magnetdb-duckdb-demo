"""
check_overview_records.py
=========================
Check overview records against their pupitre files
(PLAN_overview_record_checks.md).

For each live overview record with Overview and pupitre files this script sets:
  checks      = results of the rules that apply to overview records
                (``magnetdb.py rule add --applies-to overview_records``), then
                Field_scale and Field_time: pupitre field against Overview field
  checked_at  = now()
  sync_info   = its ``pupitre_lags`` key: clock lag of each pupitre file
                (other keys untouched)
and replaces the record's tags (``record_tags``) by those of its failed checks.

Records with a missing file are left unchecked (the records base may just be
wrong) and counted.

Usage
-----
    python check_overview_records.py --db magnetdb-2026-11-16.duckdb
    python check_overview_records.py --db magnetdb-2026-11-16.duckdb --assembly M10_A251112_00 --recheck
"""

import argparse
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import duckdb
from python_magnetrun.analysis.loaders import FileSet
from python_magnetrun.analysis.processing import OverviewRecord
from python_magnetrun.analysis.record_checks import (
    FIELD_MIN_T,
    FIELD_SCALE_TOL,
    FIELD_TIME_TOL,
    check_overview_record,
)

from magnetdb_duckdb.cli_helpers import resolve_record_path
from magnetdb_duckdb.config import DEFAULT_DB
from magnetdb_duckdb.etl_spec import OVERVIEW_APPLIES_TO, overview_rules, replace_record_tags
from magnetdb_duckdb.parallel import parallel_map
from magnetdb_duckdb.populate import _RECORDS_BASE, as_aware
from magnetdb_duckdb.schema import ensure_schema

DEFAULT_RECORDS_BASE = str(_RECORDS_BASE)
_UTC = ZoneInfo("UTC")


def _paths(names: list[str], housing: str, records_base: Path) -> list[str] | None:
    """Paths of the stored file *names*; None when one has no known layout or does not exist."""
    resolved = [resolve_record_path(name, housing, records_base) for name in names]
    if any(r is None or not r[0].exists() for r in resolved):
        return None
    return [str(r[0]) for r in resolved if r is not None]


def check_records(
    db_path: str,
    assembly: str | None = None,
    records_base: str = DEFAULT_RECORDS_BASE,
    recheck: bool = False,
    verbose: bool = True,
    min_field: float = FIELD_MIN_T,
    scale_tol: float | None = FIELD_SCALE_TOL,
    time_tol: float | None = FIELD_TIME_TOL,
    jobs: int = 4,
) -> dict[str, int]:
    """Fill ``checks``, ``checked_at`` and ``sync_info.pupitre_lags`` of the overview records.

    Live records (``merged_into`` NULL) with an assembly, a ``t0``, and at
    least one Overview and one pupitre file are checked with
    :func:`~python_magnetrun.analysis.record_checks.check_overview_record`;
    their ``record_tags`` are replaced by the tags of the failed checks. A
    record that cannot be loaded gets a single ``load`` result, no tag, and
    keeps its ``sync_info``. Results are written after each batch, so an
    interrupted run resumes where it stopped.

    Parameters
    ----------
    db_path : str
        DuckDB file.
    assembly : str, optional
        Only check the records of this assembly; all when ``None``.
    records_base : str, optional
        Root of the records tree.
    recheck : bool, optional
        Also check records already checked.
    verbose : bool, optional
        Print the records with a failed check and a final summary.
    min_field : float, optional
        Only rows above this field [T] are compared.
    scale_tol, time_tol : float, optional
        Relative tolerances of ``Field_scale`` and ``Field_time``.
    jobs : int, optional
        Records checked at the same time.

    Returns
    -------
    dict[str, int]
        ``{"checked": int, "skipped": int, "missing": int}``.
    """
    results = {"checked": 0, "skipped": 0, "missing": 0}
    base = Path(records_base)
    with duckdb.connect(db_path) as con:
        ensure_schema(con)
        rows = con.execute(
            """
            SELECT filename, assembly_name, housing, t0, sources_overview, sources_pupitre,
                   checked_at IS NOT NULL
            FROM overview_records
            WHERE merged_into IS NULL AND assembly_name IS NOT NULL AND t0 IS NOT NULL
              AND len(sources_overview) > 0 AND len(sources_pupitre) > 0
              AND (? IS NULL OR assembly_name = ?)
            ORDER BY filename
            """,
            [assembly, assembly],
        ).fetchall()

        todo = []
        for filename, record_assembly, housing, t0, overview, pupitre, checked in rows:
            if checked and not recheck:
                results["skipped"] += 1
                continue
            overview_paths = _paths(overview, housing, base)
            pupitre_paths = _paths(pupitre, housing, base)
            if overview_paths is None or pupitre_paths is None:
                results["missing"] += 1
                continue
            record = OverviewRecord(
                filename=filename, housing=housing,
                sources=FileSet(overview=overview_paths, pupitre=pupitre_paths),
            )
            todo.append((record, overview_rules(con, housing, record_assembly, as_aware(t0, _UTC))))

        def check(item) -> tuple[list[dict], dict[str, dict] | None]:
            record, rules = item
            try:
                return check_overview_record(
                    record, rules, min_field=min_field, scale_tol=scale_tol, time_tol=time_tol
                )
            except Exception as exc:  # noqa: BLE001 — any unreadable file is recorded
                return [{"kind": "load", "reason": f"{type(exc).__name__}: {exc}", "ok": None}], None

        batch = 8 * jobs
        for start in range(0, len(todo), batch):
            items = todo[start:start + batch]
            for (record, _), (checks, lags) in zip(
                items, parallel_map(items, check, max_workers=jobs), strict=True
            ):
                con.execute(
                    "UPDATE overview_records SET checks = ?, checked_at = now() WHERE filename = ?",
                    [json.dumps(checks), record.filename],
                )
                if lags is not None:
                    stored = con.execute(
                        "SELECT sync_info FROM overview_records WHERE filename = ?", [record.filename]
                    ).fetchone()[0]
                    sync = {**json.loads(stored or "{}"), "pupitre_lags": lags}
                    con.execute(
                        "UPDATE overview_records SET sync_info = ? WHERE filename = ?",
                        [json.dumps(sync), record.filename],
                    )
                replace_record_tags(con, OVERVIEW_APPLIES_TO, record.filename, checks)
                results["checked"] += 1
                failed = [
                    f"{c['name']} {c['value']:.4g} > {c['tol']:g}" for c in checks if c["ok"] is False
                ]
                if verbose and failed:
                    print(f"  {record.filename}  {', '.join(failed)}")

    if verbose:
        print(
            f"\nDone — {results['checked']} checked, {results['skipped']} skipped, "
            f"{results['missing']} missing"
        )
    return results


def main() -> None:
    """Parse the command line and check the overview records.

    Returns
    -------
    None
    """
    parser = argparse.ArgumentParser(
        description="Check overview records against their pupitre files.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("--db", default=DEFAULT_DB, help="DuckDB file path")
    parser.add_argument("--assembly", default=None, help="Assembly name (default: all)")
    parser.add_argument(
        "--records-base", default=DEFAULT_RECORDS_BASE, dest="records_base",
        help=f"Root directory for record files (default: {DEFAULT_RECORDS_BASE})",
    )
    parser.add_argument("--recheck", action="store_true", help="Re-check records already checked")
    parser.add_argument(
        "--min-field", type=float, default=FIELD_MIN_T,
        help=f"Only compare rows above this field [T] (default: {FIELD_MIN_T:g})",
    )
    parser.add_argument(
        "--scale-tol", type=float, default=FIELD_SCALE_TOL,
        help=f"Relative tolerance of Field_scale (default: {FIELD_SCALE_TOL:g})",
    )
    parser.add_argument(
        "--time-tol", type=float, default=FIELD_TIME_TOL,
        help=f"Relative tolerance of Field_time (default: {FIELD_TIME_TOL:g})",
    )
    parser.add_argument("--jobs", type=int, default=4, help="Records checked at the same time (default: 4)")
    parser.add_argument("--quiet", action="store_true", help="Only print the summary")
    args = parser.parse_args()

    check_records(
        db_path=args.db, assembly=args.assembly, records_base=args.records_base,
        recheck=args.recheck, verbose=not args.quiet, min_field=args.min_field,
        scale_tol=args.scale_tol, time_tol=args.time_tol, jobs=args.jobs,
    )


if __name__ == "__main__":
    main()
