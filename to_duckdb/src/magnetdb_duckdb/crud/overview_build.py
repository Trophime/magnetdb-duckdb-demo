"""Overview records: build from operationaldata, and merge of pupitre duplicates."""

import json
from datetime import timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from magnetdb_duckdb.crud.overview import (
    _OVERVIEW_JSON_COLUMNS,
    _OVERVIEW_RECORD_COLUMNS,
    _OVERVIEW_SOURCE_LIST_COLUMNS,
    _write_overview_record_row,
)
from magnetdb_duckdb.crud.overview_infer import _parse_overview_filename
from magnetdb_duckdb.populate import _NAME_ONLY_TYPES


def _row_end(row: dict) -> Any:
    """The row's own ``t0 + duration``, or ``None`` if ``t0`` is missing."""
    if row.get("t0") is None:
        return None
    return row["t0"] + timedelta(seconds=float(row.get("duration") or 0.0))


def _merge_overview_rows(existing: dict, incoming: dict) -> dict:
    """Combine two overview_records rows that share a pupitre source file.

    The row with the earlier ``t0`` supplies identity fields (``filename``,
    ``assembly_name``, ``housing``, ``mode``, ``t0``); every ``sources_*``
    column is unioned and de-duplicated; ``duration`` is the span from the
    earlier row's ``t0`` to the true end of whichever constituent ends
    latest (falling back to the sum of the two rows' ``duration`` values
    when either ``t0`` is missing); ``teb`` and ``bp`` become
    duration-weighted averages (weighted by each row's own ``duration``,
    not the merged span); the JSON dict columns are shallow-merged, with
    the earlier row's keys winning on conflict.

    Parameters
    ----------
    existing : dict
        One of the two rows being merged.
    incoming : dict
        The other row being merged.

    Returns
    -------
    dict
        The merged row, keyed like *existing*/*incoming*. ``merged["filename"]``
        is always one of the two input filenames (whichever has the lower
        ``t0``) — the survivor to update in place.
    """
    lower, higher = (
        (existing, incoming)
        if str(existing.get("t0") or "") <= str(incoming.get("t0") or "")
        else (incoming, existing)
    )
    merged = {
        "filename": lower["filename"],
        "assembly_name": lower["assembly_name"],
        "housing": lower["housing"],
        "mode": lower["mode"],
        "t0": lower["t0"],
    }
    for col in _OVERVIEW_SOURCE_LIST_COLUMNS:
        merged[col] = sorted(set(lower.get(col) or []) | set(higher.get(col) or []))

    d_lower = float(lower.get("duration") or 0.0)
    d_higher = float(higher.get("duration") or 0.0)
    total = d_lower + d_higher
    if total > 0:
        merged["teb"] = (
            float(lower.get("teb") or 0.0) * d_lower
            + float(higher.get("teb") or 0.0) * d_higher
        ) / total
        merged["bp"] = (
            float(lower.get("bp") or 0.0) * d_lower
            + float(higher.get("bp") or 0.0) * d_higher
        ) / total
    else:
        merged["teb"] = lower.get("teb")
        merged["bp"] = lower.get("bp")

    for col in _OVERVIEW_JSON_COLUMNS:
        merged[col] = {**(higher.get(col) or {}), **(lower.get(col) or {})}

    # Real end of the latest-in-time constituent absorbed so far — used both
    # to derive `duration` below and for adjacency checks against the next
    # candidate. Not itself a DB column (never persisted).
    ends = [
        e for e in (lower.get("_last_end") or _row_end(lower), higher.get("_last_end") or _row_end(higher))
        if e is not None
    ]
    merged["_last_end"] = max(ends) if ends else None

    first_t0 = lower.get("t0")
    if first_t0 is not None and merged["_last_end"] is not None:
        merged["duration"] = (merged["_last_end"] - first_t0).total_seconds()
    else:
        merged["duration"] = total

    return merged


def _overview_gap_seconds(row_a: dict, row_b: dict) -> float | None:
    """Seconds between the earlier row's real end and the later row's ``t0``.

    *row_a*/*row_b* are sorted by ``t0`` internally, so argument order does
    not matter. A negative result means the windows overlap. The earlier
    row's end is read from its ``_last_end`` key if present (set by
    :func:`_merge_overview_rows` for an already-merged composite, so a
    multi-hop chain compares against the true end of its latest constituent
    rather than a sum of durations that would silently swallow the small
    real dead-time gaps between them) — falling back to its own
    ``t0 + duration`` otherwise.

    Parameters
    ----------
    row_a : dict
        One of the two rows being compared.
    row_b : dict
        The other row being compared.

    Returns
    -------
    float or None
        The gap in seconds, or ``None`` if either row is missing ``t0``.
    """
    t0_a, t0_b = row_a.get("t0"), row_b.get("t0")
    if t0_a is None or t0_b is None:
        return None
    earlier, later = (row_a, row_b) if t0_a <= t0_b else (row_b, row_a)
    end_of_earlier = earlier.get("_last_end") or _row_end(earlier)
    return (later["t0"] - end_of_earlier).total_seconds()


def _find_pupitre_duplicate_pair(group: dict, max_gap_seconds: float) -> tuple[dict, dict] | None:
    """Return the first pair of rows in *group* sharing a pupitre source and time-adjacent.

    A pupitre source file can legitimately be referenced by many separate,
    unrelated Overview captures spanning hours (pupitre logs rotate on a
    much coarser cadence than pigbrother TDMS captures) — so sharing a
    ``sources_pupitre`` entry alone is not a reliable duplicate signal. A
    pair only counts as a duplicate if, in addition, the real gap between
    one row's end (``t0 + duration``) and the other's ``t0`` is within
    *max_gap_seconds* (see :func:`_overview_gap_seconds`) — consistent with
    two captures being one continuous session split across files, rather
    than two genuinely distinct experiments that happen to overlap the same
    pupitre log.

    Parameters
    ----------
    group : dict
        Maps ``filename`` to row dict, for rows already known to share the
        same ``(housing, assembly_name)``.
    max_gap_seconds : float
        Maximum real-time gap (seconds) between the two rows' windows for
        them to still count as adjacent.

    Returns
    -------
    tuple[dict, dict] or None
        The two matching rows, or ``None`` if no pair shares a
        ``sources_pupitre`` entry within *max_gap_seconds*.
    """
    filenames = list(group)
    for i, name_a in enumerate(filenames):
        row_a = group[name_a]
        pupitre_a = set(row_a.get("sources_pupitre") or [])
        if not pupitre_a:
            continue
        for name_b in filenames[i + 1:]:
            row_b = group[name_b]
            if not (pupitre_a & set(row_b.get("sources_pupitre") or [])):
                continue
            gap = _overview_gap_seconds(row_a, row_b)
            if gap is not None and gap <= max_gap_seconds:
                return row_a, row_b
    return None


def _apply_overview_record_merge_update(con, merged: dict) -> None:
    """UPDATE the surviving overview_records row in place with merged field values."""
    set_cols = [c for c in _OVERVIEW_RECORD_COLUMNS if c != "filename"]
    values = [
        json.dumps(merged[col]) if col in _OVERVIEW_JSON_COLUMNS else merged[col]
        for col in set_cols
    ]
    assignments = ", ".join(f"{col} = ?" for col in set_cols)
    con.execute(
        f"UPDATE overview_records SET {assignments} WHERE filename = ?",
        values + [merged["filename"]],
    )


def merge_duplicate_pupitre_records(
    con, verbose: bool = True, max_gap_seconds: float = 60.0
) -> dict:
    """Merge overview_records rows that share a pupitre source file and are time-adjacent.

    Table-wide sweep, intended to run from ``populate overview-records-infer``
    once ``housing``/``assembly_name``/``t0`` have been resolved for the rows
    involved — never at insert time, and never scoped by ``housing`` alone.

    A pupitre log can legitimately be referenced by several genuinely
    distinct Overview captures spanning hours (pupitre rotates on a much
    coarser cadence than pigbrother TDMS captures), so sharing a
    ``sources_pupitre`` entry alone does not mean two rows are duplicates —
    see :func:`_find_pupitre_duplicate_pair`, which additionally requires the
    real gap between the two rows' windows to be within *max_gap_seconds*.

    Live rows (``merged_into IS NULL``) are grouped by ``(housing, assembly_name)``;
    rows with ``assembly_name IS NULL`` form their own ``(housing, NULL)`` group
    and are only ever compared against each other, never against a row that
    already has a resolved ``assembly_name`` for that housing. Within each group,
    any qualifying pair is merged: the row with the lower ``t0`` is the
    survivor, updated in place (via :func:`_merge_overview_rows`); the other
    row is tombstoned — ``merged_into`` set to the survivor's filename —
    rather than deleted, so a later re-populate of its source file cannot
    resurrect and re-merge it. This repeats within each group until no more
    pairs are found, so chains (A–B share a file, B–C share a different
    file) all consolidate onto one survivor. If a row that other tombstoned
    rows already point ``merged_into`` at is itself absorbed into a new
    survivor, those pointers are flattened to the new survivor so
    ``merged_into`` is always exactly one hop from any tombstoned row to the
    current live row.

    Parameters
    ----------
    con:
        Open DuckDB connection.
    verbose : bool
        Print a status line per merge.
    max_gap_seconds : float
        Maximum real-time gap (seconds) between two pupitre-sharing rows'
        windows for them to still count as adjacent (default: 60.0).

    Returns
    -------
    dict
        ``{"groups_checked": int, "merges": int}``.
    """
    rows = con.execute(
        f"SELECT {', '.join(_OVERVIEW_RECORD_COLUMNS)} FROM overview_records "
        "WHERE merged_into IS NULL"
    ).fetchall()

    groups: dict[tuple, dict] = {}
    for values in rows:
        row = dict(zip(_OVERVIEW_RECORD_COLUMNS, values))
        for key in _OVERVIEW_JSON_COLUMNS:
            row[key] = json.loads(row[key]) if row[key] else {}
        groups.setdefault((row["housing"], row["assembly_name"]), {})[row["filename"]] = row

    n_merges = 0
    for group in groups.values():
        while True:
            pair = _find_pupitre_duplicate_pair(group, max_gap_seconds)
            if pair is None:
                break
            merged = _merge_overview_rows(*pair)
            survivor_filename = merged["filename"]
            absorbed_filename = next(
                f for f in (pair[0]["filename"], pair[1]["filename"]) if f != survivor_filename
            )

            _apply_overview_record_merge_update(con, merged)
            con.execute(
                "UPDATE overview_records SET merged_into = ? WHERE filename = ?",
                [survivor_filename, absorbed_filename],
            )
            con.execute(
                "UPDATE overview_records SET merged_into = ? WHERE merged_into = ?",
                [survivor_filename, absorbed_filename],
            )

            group.pop(absorbed_filename)
            group[survivor_filename] = merged
            n_merges += 1
            if verbose:
                print(
                    f"  ~ overview_record  {survivor_filename}  [{merged['housing']}]  "
                    f"merged with {absorbed_filename} (shared pupitre source), "
                    f"duration={merged['duration']:.1f}s"
                )

    if verbose:
        print(
            f"\noverview_records: {n_merges} pupitre-duplicate merge(s) "
            f"across {len(groups)} group(s)."
        )
    return {"groups_checked": len(groups), "merges": n_merges}


# operationaldata.type -> overview_records source column, for the SQL builder
_OPERATIONALDATA_SOURCE_COLUMNS = {
    "Archive": "sources_archive",
    "Pupitre": "sources_pupitre",
    "SignalStats": "sources_signal_stats",
    "Default": "sources_default",
    "Spike": "sources_spike",
    "Trigger": "sources_trigger",
}
# select_files' minimum duration, applied to these types only (as discovery does)
_MIN_DURATION_TYPES = ("Archive", "Pupitre")
# Hybrid files (M8) are not in operationaldata: a replaced row keeps these lists.
_HYBRID_SOURCE_COLUMNS = (
    "sources_hybrid_kHz", "sources_hybrid_rms", "sources_hybrid_trigger", "sources_hybrid_vprocess",
)
_MIN_SOURCE_DURATION_S = 30.0
_UTC = ZoneInfo("UTC")


def _sql_list(values) -> str:
    """Render constant strings as a SQL ``IN`` list."""
    return ", ".join(f"'{v}'" for v in values)


def _weighted_scalar(scalars: dict, od_ids: list[int], prefix: str) -> float:
    """``SUM(mean * count) / SUM(count)`` of ``<prefix>_mean`` over *od_ids*; 0.0 if none."""
    total, count = 0.0, 0.0
    for od_id in od_ids:
        values = scalars.get(od_id, {})
        if f"{prefix}_mean" in values and f"{prefix}_count" in values:
            total += values[f"{prefix}_mean"] * values[f"{prefix}_count"]
            count += values[f"{prefix}_count"]
    return total / count if count else 0.0


def build_overview_records_from_operationaldata(
    con,
    assembly_name: str,
    reprocess: bool = False,
    dry_run: bool = False,
    db_tz: ZoneInfo = _UTC,
    verbose: bool = True,
) -> dict:
    """Build ``overview_records`` rows of one assembly from ``operationaldata`` alone.

    One row per ``Overview`` file of the assembly with stored ``t_start`` /
    ``t_end`` (``populate operationaldata-metadata``); no file is read. Source
    files are the ``operationaldata`` rows of any assembly of the same housing
    whose ``[t_start, t_end]`` strictly overlaps the overview's, Archive and
    Pupitre files of 30 s or less excepted (as ``select_files``). Default,
    Spike and Trigger files are points in time, kept when
    ``ov.t_start <= t_start < ov.t_end``, or when their real end (read by
    ``populate operationaldata-metadata`` for Default / Trigger files named
    just before an Overview start) is after ``ov.t_start``. ``teb`` / ``bp`` are the
    sample-weighted means of the ``teb_*`` / ``bp_*`` scalars of the pupitre
    sources in ``op_run_scalars`` (0.0 when missing), and ``mode`` comes from
    ``operationaldata.mode`` through :func:`_postprocess_overview_record`.
    Hybrid files (M8) are not in ``operationaldata``: a new row has empty
    ``sources_hybrid_*`` lists, and a replaced row keeps the ones it had
    (loaded from ``summary.json`` by ``overview-records-from-json``). The
    pupitre-duplicate merge (:func:`merge_duplicate_pupitre_records`) is left
    to the caller.

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Open connection with the current schema.
    assembly_name : str
        Assembly whose Overview files are turned into rows.
    reprocess : bool, optional
        Replace existing rows (by default they are skipped), keeping their
        ``sources_hybrid_*`` lists. The rewritten row and the rows merged
        into it get ``merged_into = NULL``, so the next merge sweep rebuilds
        the merges.
    dry_run : bool, optional
        Compute the rows but write nothing.
    db_tz : :class:`~zoneinfo.ZoneInfo`, optional
        Timezone of the stored naive timestamps (default UTC); ``t0`` is the
        overview file-name time (minute precision) in this timezone.
    verbose : bool, optional
        Print one line per row.

    Returns
    -------
    dict
        ``{"written": int, "skipped_existing": int, "skipped_no_times": int}``;
        ``written`` counts the rows written (or that would be, with *dry_run*).
    """
    counts = {"written": 0, "skipped_existing": 0, "skipped_no_times": 0}
    housing_row = con.execute(
        "SELECT housing FROM assemblies WHERE name = ?", [assembly_name]
    ).fetchone()
    housing = housing_row[0] if housing_row else None

    (counts["skipped_no_times"],) = con.execute(
        "SELECT COUNT(*) FILTER (WHERE t_start IS NULL OR t_end IS NULL) "
        "FROM operationaldata WHERE assembly_name = ? AND type = 'Overview'",
        [assembly_name],
    ).fetchone()

    rows = con.execute(
        f"""
        WITH src AS (
            SELECT od.id, od.type, od.file, od.t_start, od.t_end
            FROM operationaldata od JOIN assemblies sa ON sa.name = od.assembly_name
            WHERE sa.housing = ? AND od.type IN ({_sql_list(_OPERATIONALDATA_SOURCE_COLUMNS)})
              AND od.t_start IS NOT NULL AND od.t_end IS NOT NULL
        )
        SELECT ov.name, ov.file, ov.t_start, ov.t_end, src.id, src.type, src.file
        FROM operationaldata ov
        LEFT JOIN src ON CASE
            WHEN src.type IN ({_sql_list(_NAME_ONLY_TYPES)})
                THEN src.t_start < ov.t_end
                    AND (src.t_start >= ov.t_start OR src.t_end > ov.t_start)
            ELSE src.t_start < ov.t_end AND src.t_end > ov.t_start
                AND (src.type NOT IN ({_sql_list(_MIN_DURATION_TYPES)})
                     OR epoch(src.t_end) - epoch(src.t_start) > {_MIN_SOURCE_DURATION_S})
        END
        WHERE ov.assembly_name = ? AND ov.type = 'Overview'
          AND ov.t_start IS NOT NULL AND ov.t_end IS NOT NULL
        ORDER BY ov.t_start, ov.name
        """,
        [housing, assembly_name],
    ).fetchall()

    overviews: dict[str, dict] = {}
    for name, ov_file, t_start, t_end, src_id, src_type, src_file in rows:
        ov = overviews.setdefault(name, {
            "file": ov_file, "t_start": t_start, "t_end": t_end,
            "sources": {col: [] for col in _OPERATIONALDATA_SOURCE_COLUMNS.values()},
            "pupitre_ids": [],
        })
        if src_id is None:
            continue
        ov["sources"][_OPERATIONALDATA_SOURCE_COLUMNS[src_type]].append(Path(src_file).name)
        if src_type == "Pupitre":
            ov["pupitre_ids"].append(src_id)

    scalars: dict[int, dict[str, float]] = {}
    for od_id, channel, value in con.execute(
        "SELECT s.operationaldata_id, s.channel, s.value FROM op_run_scalars s "
        "JOIN operationaldata od ON od.id = s.operationaldata_id "
        "JOIN assemblies sa ON sa.name = od.assembly_name "
        "WHERE sa.housing = ? AND od.type = 'Pupitre' "
        "AND s.channel IN ('teb_mean', 'teb_count', 'bp_mean', 'bp_count')",
        [housing],
    ).fetchall():
        scalars.setdefault(od_id, {})[channel] = value

    for name, ov in overviews.items():
        if not reprocess and con.execute(
            "SELECT 1 FROM overview_records WHERE filename = ?", [name]
        ).fetchone():
            counts["skipped_existing"] += 1
            continue

        _, t0_local = _parse_overview_filename(name)
        columns = {
            "filename": name,
            "assembly_name": assembly_name,
            "housing": housing,
            "mode": None,  # set by _postprocess_overview_record from operationaldata.mode
            "t0": t0_local.astimezone(db_tz).replace(tzinfo=None),
            "duration": (ov["t_end"] - ov["t_start"]).total_seconds(),
            "teb": _weighted_scalar(scalars, ov["pupitre_ids"], "teb"),
            "bp": _weighted_scalar(scalars, ov["pupitre_ids"], "bp"),
            **{col: [] for col in _OVERVIEW_SOURCE_LIST_COLUMNS},
            **{col: {} for col in _OVERVIEW_JSON_COLUMNS},
        }
        columns["sources_overview"] = [Path(ov["file"]).name]
        columns.update({col: sorted(names) for col, names in ov["sources"].items()})
        if reprocess:
            existing = con.execute(
                f"SELECT {', '.join(_HYBRID_SOURCE_COLUMNS)} FROM overview_records WHERE filename = ?",
                [name],
            ).fetchone()
            if existing:
                columns.update(
                    {col: list(v or []) for col, v in zip(_HYBRID_SOURCE_COLUMNS, existing, strict=True)}
                )
        counts["written"] += 1

        if dry_run:
            if verbose:
                n_sources = sum(len(v) for v in ov["sources"].values())
                print(
                    f"  [dry-run] overview_record  {name}  duration={columns['duration']:.1f}s  "
                    f"{n_sources} source file(s)"
                )
            continue
        if reprocess:
            con.execute(
                "UPDATE overview_records SET merged_into = NULL "
                "WHERE filename = ? OR merged_into = ?",
                [name, name],
            )
        _write_overview_record_row(
            con, columns, on_conflict="replace" if reprocess else "skip", verbose=verbose
        )
    return counts
