"""Overview records: insert, attach to an assembly, view."""

import json
from pathlib import Path

from magnetdb_duckdb.crud.overview_infer import _postprocess_overview_record


def _duration_str(seconds: float | None) -> str:
    if seconds is None:
        return "?"
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def view_overview_records(
    con,
    assembly_name: str | None = None,
    show_signatures: bool = False,
    magnet_name: str | None = None,
    part_name: str | None = None,
    from_ts: str | None = None,
    to_ts: str | None = None,
) -> None:
    joins, conditions, params = [], ["ovr.merged_into IS NULL"], []

    if assembly_name:
        conditions.append("ovr.assembly_name = ?")
        params.append(assembly_name)
    if magnet_name or part_name:
        joins.append("JOIN assembly_magnets sm ON sm.assembly_name = ovr.assembly_name")
        if magnet_name:
            conditions.append("sm.magnet_name = ?")
            params.append(magnet_name)
    if part_name:
        joins.append("JOIN magnet_parts mp ON mp.magnet_name = sm.magnet_name")
        conditions.append("mp.part_name = ?")
        params.append(part_name)
    if from_ts:
        conditions.append("ovr.t0 >= CAST(? AS TIMESTAMP)")
        params.append(from_ts)
    if to_ts:
        conditions.append("ovr.t0 <= CAST(? AS TIMESTAMP)")
        params.append(to_ts)

    join_sql = " ".join(joins)
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    distinct = "DISTINCT " if (magnet_name or part_name) else ""

    source_cols_sql = ", ".join(f"ovr.{c}" for c in _OVERVIEW_SOURCE_LIST_COLUMNS)
    rows = con.execute(
        f"SELECT {distinct}ovr.filename, ovr.housing, ovr.mode, ovr.t0, ovr.duration, ovr.teb, ovr.bp, "
        f"{source_cols_sql}, "
        f"ovr.signatures, ovr.sync_info "
        f"FROM overview_records ovr {join_sql} {where} ORDER BY ovr.t0 NULLS LAST, ovr.filename",
        params,
    ).fetchall()

    labels = []
    if assembly_name:
        labels.append(f"assembly={assembly_name}")
    if magnet_name:
        labels.append(f"magnet={magnet_name}")
    if part_name:
        labels.append(f"part={part_name}")
    if from_ts:
        labels.append(f"from={from_ts}")
    if to_ts:
        labels.append(f"to={to_ts}")
    qualifier = "  " + "  ".join(labels) if labels else ""

    if not rows:
        print(f"No overview_records{qualifier.replace('  ', ' for ', 1).replace('  ', ', ')}.")
        return

    print(f"overview_records{qualifier}  ({len(rows)} row(s))\n")

    col_f = max((len(r[0]) for r in rows), default=20)
    col_m = max((len(r[2] or "") for r in rows), default=4)
    print(
        f"{'Filename':<{col_f}}  {'t0':<19}  {'Duration':<8}  {'Mode':<{col_m}}  teb    bp"
    )
    print("-" * (col_f + col_m + 58))

    n_source_cols = len(_OVERVIEW_SOURCE_LIST_COLUMNS)
    for row in rows:
        filename, housing, mode, t0, duration, teb, bp = row[:7]
        source_lists = row[7:7 + n_source_cols]
        sigs, sync = row[7 + n_source_cols:]

        t0_str = str(t0)[:19] if t0 else "—"
        dur_str = _duration_str(duration)
        print(
            f"{filename:<{col_f}}  {t0_str:<19}  {dur_str:<8}  {(mode or ''):<{col_m}}"
            f"  {teb or 0:5.1f}  {bp or 0:5.1f}"
        )

        counts = [
            (col.removeprefix("sources_"), len(src))
            for col, src in zip(_OVERVIEW_SOURCE_LIST_COLUMNS, source_lists)
            if src
        ]
        if counts:
            print("    sources: " + " ".join(f"{name}={n}" for name, n in counts))

        if show_signatures and sigs:
            if isinstance(sigs, str):
                sigs = json.loads(sigs)
            if isinstance(sigs, dict):
                for key, vals in sigs.items():
                    mn = vals.get("min", float("nan"))
                    mx = vals.get("max", float("nan"))
                    avg = vals.get("mean", float("nan"))
                    print(f"    {key}: min={mn:.2f}  max={mx:.2f}  mean={avg:.2f}")
            if sync:
                if isinstance(sync, str):
                    sync = json.loads(sync)
                ts = sync.get("timeshift_seconds") if isinstance(sync, dict) else None
                if ts is not None:
                    print(f"    sync timeshift: {ts:.3f} s")


def _fileset_lists(sources) -> dict[str, list[str]]:
    """Extract FileSet field lists, returning empty lists for None sources."""
    if sources is None:
        empty: list[str] = []
        return {k: empty for k in (
            "overview", "archive", "pupitre", "default", "trigger", "spike", "signal_stats",
            "hybrid_kHz", "hybrid_rms", "hybrid_trigger", "hybrid_vprocess",
            "pigbrother_runlog", "pupitre_runlog",
        )}
    return {
        "overview":           list(getattr(sources, "overview", []) or []),
        "archive":            list(getattr(sources, "archive", []) or []),
        "pupitre":            list(getattr(sources, "pupitre", []) or []),
        "default":            list(getattr(sources, "default", []) or []),
        "trigger":            list(getattr(sources, "trigger", []) or []),
        "spike":              list(getattr(sources, "spike", []) or []),
        "signal_stats":       list(getattr(sources, "signal_stats", []) or []),
        "hybrid_kHz":         list(getattr(sources, "hybrid_kHz", []) or []),
        "hybrid_rms":         list(getattr(sources, "hybrid_rms", []) or []),
        "hybrid_trigger":     list(getattr(sources, "hybrid_trigger", []) or []),
        "hybrid_vprocess":    list(getattr(sources, "hybrid_vprocess", []) or []),
        "pigbrother_runlog":  list(getattr(sources, "pigbrother_runlog", []) or []),
        "pupitre_runlog":     list(getattr(sources, "pupitre_runlog", []) or []),
    }


_OVERVIEW_SOURCE_LIST_COLUMNS = [
    "sources_overview", "sources_archive", "sources_pupitre",
    "sources_default", "sources_trigger", "sources_spike", "sources_signal_stats",
    "sources_hybrid_kHz", "sources_hybrid_rms", "sources_hybrid_trigger",
    "sources_hybrid_vprocess", "sources_pigbrother_runlog", "sources_pupitre_runlog",
]
_OVERVIEW_JSON_COLUMNS = [
    "signatures", "sync_info", "flow_params", "metrics", "debitbrut", "plateaux",
]
_OVERVIEW_RECORD_COLUMNS = (
    ["filename", "assembly_name", "housing", "mode", "t0", "duration", "teb", "bp"]
    + _OVERVIEW_SOURCE_LIST_COLUMNS
    + _OVERVIEW_JSON_COLUMNS
)


def _execute_overview_record_write(con, columns: dict) -> None:
    """INSERT OR REPLACE one overview_records row from a *columns* dict."""
    values = [
        json.dumps(columns[col]) if col in _OVERVIEW_JSON_COLUMNS else columns[col]
        for col in _OVERVIEW_RECORD_COLUMNS
    ]
    con.execute(
        f"INSERT OR REPLACE INTO overview_records ({', '.join(_OVERVIEW_RECORD_COLUMNS)}) "
        f"VALUES ({', '.join(['?'] * len(_OVERVIEW_RECORD_COLUMNS))})",
        values,
    )


def _write_overview_record_row(
    con, columns: dict, on_conflict: str, verbose: bool = True
) -> None:
    """Write one overview_records row (plain insert/replace, no cross-row merge).

    Pupitre-duplicate detection and merging is handled separately, as a
    table-wide sweep, by :func:`merge_duplicate_pupitre_records` (run from
    ``populate overview-records-infer``) — not here.

    Parameters
    ----------
    con:
        Open DuckDB connection.
    columns : dict
        Maps every ``overview_records`` column name to its Python value
        (JSON columns as ``dict``, not yet serialized).
    on_conflict : str
        ``"skip"`` — if ``columns["filename"]`` already exists, print a
        status line and return without writing. ``"replace"`` — always
        write (matches ``INSERT OR REPLACE`` semantics).
    verbose : bool
        Print a status line describing what happened.
    """
    filename = columns["filename"]

    if on_conflict == "skip" and con.execute(
        "SELECT 1 FROM overview_records WHERE filename = ?", [filename]
    ).fetchone():
        if verbose:
            print(f"  ~ overview_record  {filename}  (already exists, skipped)")
        return

    _execute_overview_record_write(con, columns)
    if verbose:
        if on_conflict == "replace":
            print(f"  ~ overview_record  {filename}  [{columns.get('housing')}]  (upserted)")
        else:
            dur = float(columns.get("duration") or 0.0)
            print(f"  + overview_record  {filename}  [{columns.get('housing')}]  duration={dur:.1f}s")

    if columns.get("assembly_name") is not None:
        _postprocess_overview_record(con, filename, verbose=verbose)


def _overview_record_to_columns(record, assembly_name: str | None) -> dict:
    """Build a ``_write_overview_record_row`` columns dict from an OverviewRecord.

    Parameters
    ----------
    record:
        An ``OverviewRecord`` dataclass instance (``data`` attribute is ignored).
    assembly_name : str or None
        Assembly name FK (references ``assemblies.name``).

    Returns
    -------
    dict
        Maps every ``overview_records`` column name to its Python value.
    """
    src = _fileset_lists(record.sources)
    return {
        "filename": record.filename,
        "assembly_name": assembly_name,
        "housing": record.housing,
        "mode": record.mode or None,
        "t0": str(record.t0) if record.t0 is not None else None,
        "duration": float(record.duration),
        "teb": float(record.teb),
        "bp": float(record.BP),
        "sources_overview": src["overview"],
        "sources_archive": src["archive"],
        "sources_pupitre": src["pupitre"],
        "sources_default": src["default"],
        "sources_trigger": src["trigger"],
        "sources_spike": src["spike"],
        "sources_signal_stats": src["signal_stats"],
        "sources_hybrid_kHz": src["hybrid_kHz"],
        "sources_hybrid_rms": src["hybrid_rms"],
        "sources_hybrid_trigger": src["hybrid_trigger"],
        "sources_hybrid_vprocess": src["hybrid_vprocess"],
        "sources_pigbrother_runlog": src["pigbrother_runlog"],
        "sources_pupitre_runlog": src["pupitre_runlog"],
        "signatures": record.signatures,
        "sync_info": record.sync_info,
        "flow_params": record.flow_params,
        "metrics": record.metrics,
        "debitbrut": record.debitbrut,
        "plateaux": {},
    }


def insert_overview_record(
    con, record, assembly_name: str | None = None, verbose: bool = True
) -> None:
    """Insert an OverviewRecord row; skip silently if filename already exists.

    Pupitre-duplicate detection/merging is not done here — see
    :func:`merge_duplicate_pupitre_records`, run separately from
    ``populate overview-records-infer``.

    If *assembly_name* is given, also runs :func:`_postprocess_overview_record`
    (sets ``mode``) right after inserting.

    Parameters
    ----------
    con:
        Open DuckDB connection.
    record:
        An ``OverviewRecord`` dataclass instance (``data`` attribute is ignored).
    assembly_name:
        Assembly name FK (references ``assemblies.name``).  Pass ``None`` to leave unset.
    verbose:
        Print a status line when inserting.
    """
    _write_overview_record_row(
        con, _overview_record_to_columns(record, assembly_name), on_conflict="skip", verbose=verbose
    )


def upsert_overview_record(
    con, record, assembly_name: str | None = None, verbose: bool = True
) -> None:
    """Insert or replace an OverviewRecord row (idempotent re-processing).

    Pupitre-duplicate detection/merging is not done here — see
    :func:`merge_duplicate_pupitre_records`, run separately from
    ``populate overview-records-infer``.

    If *assembly_name* is given, also runs :func:`_postprocess_overview_record`
    (sets ``mode``) right after upserting.

    Parameters
    ----------
    con:
        Open DuckDB connection.
    record:
        An ``OverviewRecord`` dataclass instance (``data`` attribute is ignored).
    assembly_name:
        Assembly name FK (references ``assemblies.name``).  Pass ``None`` to leave unset.
    verbose:
        Print a status line when upserting.
    """
    _write_overview_record_row(
        con, _overview_record_to_columns(record, assembly_name), on_conflict="replace", verbose=verbose
    )


def insert_overview_record_from_dict(
    con, data: dict, assembly_name: str | None = None, verbose: bool = True, upsert: bool = False
) -> None:
    """Insert (or upsert) an overview_record row from a plain dict.

    Accepts the dict format produced by ``find_assembly_overview_records --json``,
    the pandas-records JSON written by ``magnetrun analysis/cli.py``, or any
    dict whose keys match the ``overview_records`` table columns.

    Source lists may be given as Python ``list[str]`` **or** as a
    comma-separated string (as written by ``cli.py``).  Both the canonical
    ``sources_<key>`` column names and the short ``<key>`` aliases used by
    ``cli.py`` are accepted (e.g. ``sources_overview`` or ``overview``).
    ``signal_stats`` is also read from the pre-rename ``stats`` /
    ``sources_stats`` keys.
    Each item is reduced to its basename (``Path(x).name``) before storage.

    Pupitre-duplicate detection/merging is not done here — see
    :func:`merge_duplicate_pupitre_records`, run separately from
    ``populate overview-records-infer``.

    If an assembly name ends up set (from *assembly_name* or ``data["assembly_name"]``),
    also runs :func:`_postprocess_overview_record` (sets ``mode``) right
    after writing the row.

    Parameters
    ----------
    con:
        Open DuckDB connection.
    data:
        Dict representing one overview record.  ``filename`` is required.
    assembly_name:
        Assembly name FK.  If *data* already contains ``assembly_name`` that value
        is used; this argument takes precedence when not ``None``.
    verbose:
        Print a status line.
    upsert:
        If ``True`` use ``INSERT OR REPLACE``; otherwise skip duplicates.
    """
    filename = data.get("filename")
    if not filename:
        raise ValueError("Record dict is missing required key 'filename'")

    def _to_list(v) -> list[str]:
        if v is None:
            items = []
        elif isinstance(v, list):
            items = [str(x) for x in v if x]
        else:
            items = [x.strip() for x in str(v).split(",") if x.strip()]
        return [Path(x).name for x in items]

    _source_keys = [
        "overview", "archive", "pupitre", "default", "trigger", "spike", "signal_stats",
        "hybrid_kHz", "hybrid_rms", "hybrid_trigger", "hybrid_vprocess",
        "pigbrother_runlog", "pupitre_runlog",
    ]
    # key used before the signal_stats rename (older summary.json files)
    _legacy_source_keys = {"signal_stats": "stats"}

    def _get_sources(key: str) -> list[str]:
        value = data.get(f"sources_{key}", data.get(key))
        legacy = _legacy_source_keys.get(key)
        if value is None and legacy is not None:
            value = data.get(f"sources_{legacy}", data.get(legacy))
        return _to_list(value)

    def _json_field_dict(key: str) -> dict:
        v = data.get(key, {})
        if isinstance(v, dict):
            return v
        if isinstance(v, str) and v:
            try:
                parsed = json.loads(v)
            except json.JSONDecodeError:
                return {}
            return parsed if isinstance(parsed, dict) else {}
        return {}

    t0_raw = data.get("t0")
    t0 = str(t0_raw) if t0_raw is not None else None

    effective_assembly = assembly_name if assembly_name is not None else data.get("assembly_name")
    bp = float(data.get("bp", data.get("BP", 0.0)) or 0.0)

    columns = {
        "filename": filename,
        "assembly_name": effective_assembly,
        "housing": data.get("housing") or None,
        "mode": data.get("mode") or None,
        "t0": t0,
        "duration": float(data.get("duration") or 0.0),
        "teb": float(data.get("teb") or 0.0),
        "bp": bp,
        **{f"sources_{key}": _get_sources(key) for key in _source_keys},
        "signatures": _json_field_dict("signatures"),
        "sync_info": _json_field_dict("sync_info"),
        "flow_params": _json_field_dict("flow_params"),
        "metrics": _json_field_dict("metrics"),
        "debitbrut": _json_field_dict("debitbrut"),
        "plateaux": _json_field_dict("plateaux"),
    }

    _write_overview_record_row(
        con, columns, on_conflict="replace" if upsert else "skip", verbose=verbose
    )


def attach_assembly_to_overview_record(
    con, filename: str, assembly_name: str, verbose: bool = True
) -> None:
    """Set or overwrite assembly_name and housing on an existing overview_record row.

    The housing value is taken from assemblies.housing for the given assembly_name.
    Also runs :func:`_postprocess_overview_record` (sets ``mode``) now that
    ``assembly_name`` is known.

    Parameters
    ----------
    con:
        Open DuckDB connection.
    filename:
        Primary key of the overview_records row (basename without extension).
    assembly_name:
        Assembly name to attach (must exist in the assemblies table).
    verbose:
        Print a status line on success.

    Raises
    ------
    ValueError
        If *filename* is not found in overview_records, or *assembly_name* is not
        found in assemblies.
    """
    if con.execute(
        "SELECT 1 FROM overview_records WHERE filename = ?", [filename]
    ).fetchone() is None:
        raise ValueError(f"No overview_record found for filename '{filename}'")

    row = con.execute(
        "SELECT housing FROM assemblies WHERE name = ?", [assembly_name]
    ).fetchone()
    if row is None:
        raise ValueError(f"No assembly found for assembly_name '{assembly_name}'")
    housing = row[0]

    con.execute(
        "UPDATE overview_records SET assembly_name = ?, housing = ? WHERE filename = ?",
        [assembly_name, housing, filename],
    )
    if verbose:
        print(f"  ~ overview_record  {filename}  assembly_name → {assembly_name}  housing → {housing}")
    _postprocess_overview_record(con, filename, verbose=verbose)
