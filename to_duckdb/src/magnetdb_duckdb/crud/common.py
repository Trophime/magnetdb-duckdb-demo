"""Helpers shared by the entity modules: JSON loading, updates, status history, operation log."""

import getpass
import json
import re
from datetime import datetime
from pathlib import Path

from magnetdb_duckdb.crud.dates import parse_timestamp
from magnetdb_duckdb.enums import LifecycleStatus
from magnetdb_duckdb.impact import (
    find_hoop_stale_impact,
    format_hoop_stale_report,
    mark_hoop_stale,
    stale_summary,
)

_TRAILING_COMMA_RE = re.compile(r",\s*([}\]])")


def load_json(path) -> dict:
    """Read a JSON file, stripping trailing commas before parsing.

    Many hand-edited or tool-generated JSON files contain trailing commas
    (e.g. ``{"a": 1,}``), which the standard ``json`` module rejects.
    This function removes them so such files load cleanly.
    """
    text = Path(path).read_text()
    text = _TRAILING_COMMA_RE.sub(r"\1", text)
    return json.loads(text)


def exists(con, table: str, name: str) -> bool:
    return con.execute(f"SELECT 1 FROM {table} WHERE name = ?", [name]).fetchone() is not None


def _table_exists(con, table: str) -> bool:
    """True when *table* exists (a database created before a migration may lack it)."""
    return con.execute(
        "SELECT 1 FROM information_schema.tables WHERE table_name = ?", [table]
    ).fetchone() is not None


def _valid_lifecycle_status(status: str) -> str:
    """Validate *status* against :class:`~enums.LifecycleStatus`; returns it unchanged."""
    valid = {s.value for s in LifecycleStatus}
    if status not in valid:
        raise ValueError(f"Invalid status '{status}'; must be one of {sorted(valid)}.")
    return status


def _append_status_history(
    con,
    table: str,
    name: str,
    status: str,
    description: str = "",
    changed_at=None,
    attachments: list[dict] | None = None,
) -> None:
    """Append one event to *table*.status_history for the row named *name*.

    *table* must be one of ``"parts"``, ``"magnets"``, ``"assemblies"`` (all
    three carry a ``status_history JSON`` column with the same shape).
    """
    event = {
        "status": status,
        "date": parse_timestamp(changed_at) or datetime.now().isoformat(),
        "description": description or "",
        "attachments": attachments or [],
    }
    row = con.execute(f"SELECT status_history FROM {table} WHERE name = ?", [name]).fetchone()
    history = json.loads(row[0]) if row and row[0] else []
    history.append(event)
    con.execute(f"UPDATE {table} SET status_history = ? WHERE name = ?", [json.dumps(history), name])


def _log_operation(
    con,
    operation: str,
    table: str,
    record_name: str,
    status: str = "ok",
    details: dict | None = None,
) -> int:
    """Append one audit row to ``operation_log`` and return its ``id``."""
    return con.execute(
        "INSERT INTO operation_log (operation, table_name, record_name, username, status, details) "
        "VALUES (?,?,?,?,?,?) RETURNING id",
        [operation, table, record_name, getpass.getuser(), status, json.dumps(details) if details else None],
    ).fetchone()[0]


# Columns compared as parsed JSON / as timestamps when diffing an update.
_UPDATE_JSON_COLUMNS = frozenset({"geometry_data", "metadata"})
_UPDATE_TIMESTAMP_COLUMNS = frozenset({"commissioned_at", "decommissioned_at"})
# Columns logged as "changed" instead of [old, new] (too large for the log).
_UPDATE_LOG_AS_CHANGED = frozenset({"geometry_data"})


def _normalized(field: str, value):
    """Return *value* in a form comparable with the DB value of *field*."""
    if value is None or value == "":
        return None
    if field in _UPDATE_JSON_COLUMNS:
        return json.loads(value) if isinstance(value, str) else value
    if field in _UPDATE_TIMESTAMP_COLUMNS:
        return datetime.fromisoformat(str(value))
    return value


def _changed_fields(current: dict, fields: dict) -> dict:
    """Return ``{field: (old, new)}`` for the entries of *fields* that differ from *current*."""
    return {
        f: (current.get(f), v) for f, v in fields.items()
        if _normalized(f, current.get(f)) != _normalized(f, v)
    }


def _log_value(field: str, value):
    """Return a JSON-serialisable form of *value* for ``operation_log.details``."""
    normalized = _normalized(field, value)
    return str(normalized) if isinstance(normalized, datetime) else normalized


def _record_update(
    con, table: str, record_name: str, impact_key, changes: dict, dry_run: bool = False
) -> str:
    """Log *changes* and mark the hoop-stress results they make stale; return the report text."""
    impact = find_hoop_stale_impact(con, table, impact_key, changes)
    report = format_hoop_stale_report(impact, dry_run=dry_run)
    if dry_run:
        return report
    details: dict = {"changes": {
        f: "changed" if f in _UPDATE_LOG_AS_CHANGED else [_log_value(f, old), _log_value(f, new)]
        for f, (old, new) in changes.items()
    }}
    if impact and impact["experiment_ids"]:
        details["stale"] = stale_summary(impact)
    op_id = _log_operation(con, "update", table, record_name, details=details)
    if impact:
        mark_hoop_stale(con, impact["experiment_ids"], op_id)
    return report


def _apply_update(
    con,
    table: str,
    where: str,
    where_params: list,
    fields: dict,
    record_name: str,
    impact_key,
    label: str,
    dry_run: bool = False,
    verbose: bool = True,
    after_write=None,
) -> dict:
    """Write the entries of *fields* that changed, log them and mark stale results.

    The write, the ``operation_log`` row and the stale marks happen in one
    transaction. Unchanged fields are neither rewritten nor logged.

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Open connection, not inside a transaction.
    table : str
        Table to update.
    where : str
        SQL condition selecting the single row, e.g. ``"name = ?"``.
    where_params : list
        Parameters of *where*.
    fields : dict
        Column → new value.
    record_name : str
        Name stored in ``operation_log.record_name``.
    impact_key : str or tuple of str
        Row key passed to :func:`impact.find_hoop_stale_impact`.
    label : str
        Prefix of the printed status lines, e.g. ``"part      H1"``.
    dry_run : bool, optional
        Report the changes and their impact without writing.
    verbose : bool, optional
        Print status lines and the impact report.
    after_write : callable, optional
        ``after_write(con)`` run inside the transaction right after the
        write, not on a dry run. An exception it raises rolls everything
        back and is re-raised.

    Returns
    -------
    dict
        ``{field: (old, new)}`` of the changed fields.
    """
    row = con.execute(f"SELECT {', '.join(fields)} FROM {table} WHERE {where}", where_params).fetchone()
    changes = _changed_fields(dict(zip(fields, row)), fields)
    if not changes:
        if verbose:
            print(f"  ~ {label}  (no change)")
        return changes

    if dry_run:
        report = _record_update(con, table, record_name, impact_key, changes, dry_run=True)
        if verbose:
            print(f"[dry-run] {label}: would update {', '.join(changes)}")
            if report:
                print(report)
        return changes

    con.begin()
    try:
        set_clause = ", ".join(f"{col} = ?" for col in changes)
        con.execute(
            f"UPDATE {table} SET {set_clause} WHERE {where}",
            [new for _old, new in changes.values()] + list(where_params),
        )
        if after_write is not None:
            after_write(con)
        report = _record_update(con, table, record_name, impact_key, changes)
        con.commit()
    except Exception:
        con.rollback()
        raise
    if verbose:
        print(f"  ~ {label}  updated: {', '.join(changes)}")
        if report:
            print(report)
    return changes


def view_operation_log(
    con,
    table_filter: str | None = None,
    operation_filter: str | None = None,
    record_name_filter: str | None = None,
    status_filter: str | None = None,
    from_ts: str | None = None,
    to_ts: str | None = None,
    limit: int | None = None,
) -> None:
    conditions, params = [], []
    if table_filter:
        conditions.append("table_name = ?")
        params.append(table_filter)
    if operation_filter:
        conditions.append("operation = ?")
        params.append(operation_filter)
    if record_name_filter:
        conditions.append("record_name = ?")
        params.append(record_name_filter)
    if status_filter:
        conditions.append("status = ?")
        params.append(status_filter)
    if from_ts:
        conditions.append("ts >= CAST(? AS TIMESTAMP)")
        params.append(from_ts)
    if to_ts:
        conditions.append("ts <= CAST(? AS TIMESTAMP)")
        params.append(to_ts)

    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    limit_sql = ""
    if limit:
        limit_sql = " LIMIT ?"
        params.append(limit)

    rows = con.execute(
        f"SELECT id, ts, operation, table_name, record_name, username, status, details "
        f"FROM operation_log {where} ORDER BY id DESC{limit_sql}",
        params,
    ).fetchall()

    labels = []
    if table_filter:
        labels.append(f"table={table_filter}")
    if operation_filter:
        labels.append(f"operation={operation_filter}")
    if record_name_filter:
        labels.append(f"record={record_name_filter}")
    if status_filter:
        labels.append(f"status={status_filter}")
    if from_ts:
        labels.append(f"from={from_ts}")
    if to_ts:
        labels.append(f"to={to_ts}")
    qualifier = "  " + "  ".join(labels) if labels else ""

    if not rows:
        print(f"No operation_log rows{qualifier}.")
        return

    print(f"operation_log{qualifier}  ({len(rows)} row(s))\n")
    col_o = max((len(r[2] or "") for r in rows), default=10)
    col_t = max((len(r[3] or "") for r in rows), default=10)
    col_r = min(max((len(r[4] or "") for r in rows), default=20), 40)
    col_u = max((len(r[5] or "") for r in rows), default=10)
    print(
        f"{'ID':<6} {'Timestamp':<20} {'Operation':<{col_o}} {'Table':<{col_t}} "
        f"{'Record':<{col_r}} {'User':<{col_u}} {'Status':<7} Details"
    )
    print("-" * (6 + 20 + col_o + col_t + col_r + col_u + 30))
    for id_, ts, op, table_, record, user, status, details in rows:
        print(
            f"{id_:<6} {str(ts):<20} {(op or ''):<{col_o}} {(table_ or ''):<{col_t}} "
            f"{(record or '')[:col_r]:<{col_r}} {(user or ''):<{col_u}} {(status or ''):<7} {details or ''}"
        )


def load_geometry_json(geometry_path) -> str | None:
    """Serialise a geometry YAML via python_magnetgeo; returns None on failure.

    Resolves the path to absolute and chdir to its parent before loading so
    that relative paths embedded in the YAML (e.g. sub-component files) are
    resolved correctly.
    """
    if not geometry_path:
        return None
    path = Path(geometry_path).resolve()
    if not path.exists():
        return None
    try:
        import os

        import yaml as _yaml
        from python_magnetgeo.deserialize import serialize_instance
        orig_dir = os.getcwd()
        try:
            os.chdir(path.parent)
            with open(path.name) as f:
                obj = _yaml.load(f, Loader=_yaml.FullLoader)
        finally:
            os.chdir(orig_dir)
        return json.dumps(obj, default=serialize_instance)
    except Exception as exc:
        print(f"  [WARN] Could not serialize geometry '{geometry_path}': {exc}")
        return None


def _print_status_history(raw) -> None:
    """Print a ``status_history`` JSON column's entries, if any."""
    if not raw:
        return
    history = json.loads(raw) if isinstance(raw, str) else raw
    if not history:
        return
    print(f"  status_history ({len(history)}):")
    for event in history:
        attachments = event.get("attachments") or []
        att = f"  attachments={attachments}" if attachments else ""
        print(
            f"    [{event.get('date', '?')}] {event.get('status', '?')}"
            f"  {event.get('description', '')}{att}"
        )


def list_objects(con) -> dict[str, list[str]]:
    """Return a dict mapping each entity type to its sorted list of names."""
    return {
        "materials": [r[0] for r in con.execute("SELECT name FROM materials ORDER BY name").fetchall()],
        "magnets":   [r[0] for r in con.execute("SELECT name FROM magnets ORDER BY name").fetchall()],
        "assemblies":     [r[0] for r in con.execute("SELECT name FROM assemblies ORDER BY name").fetchall()],
        "housings":  [r[0] for r in con.execute("SELECT name FROM housing_config ORDER BY name").fetchall()],
    }
