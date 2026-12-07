"""Assemblies and their magnets: insert, update, decommission, view, delete."""

import json
from collections.abc import Callable
from datetime import date, datetime

from magnetdb_duckdb.crud.common import (
    _append_status_history,
    _apply_update,
    _log_operation,
    exists,
)
from magnetdb_duckdb.crud.dates import (
    _fallback_decommission_at,
    _magnet_assembled_at,
    parse_timestamp,
)
from magnetdb_duckdb.crud.housing import insert_housing_config_from_magnetrun
from magnetdb_duckdb.crud.lifecycle import _set_magnet_status
from magnetdb_duckdb.enums import AssemblyStatus, LifecycleStatus
from magnetdb_duckdb.impact import decommission_report


def _assembly_is_active(con, name: str) -> bool:
    """True if *name* is a non-``in_study`` assembly with no ``decommissioned_at``."""
    row = con.execute(
        "SELECT status, decommissioned_at FROM assemblies WHERE name = ?", [name]
    ).fetchone()
    if row is None:
        return False
    status, decommissioned_at = row
    return decommissioned_at is None and status != AssemblyStatus.IN_STUDY.value


def _resolve_housing_overlap(
    con, housing: str, name: str, commissioned_at, decommissioned_at, verbose: bool = True
) -> None:
    """Enforce the per-housing no-overlap invariant for a new non-``in_study``
    assembly, auto-closing a still-open predecessor when it started first.

    Raises
    ------
    ValueError
        If *name*'s window would overlap another non-``in_study`` assembly on
        *housing* in a way auto-close cannot resolve.
    """
    if commissioned_at is None:
        return

    still_open_but_later = con.execute(
        "SELECT name FROM assemblies WHERE housing = ? AND status != ? "
        "AND decommissioned_at IS NULL AND name != ? AND commissioned_at > CAST(? AS TIMESTAMP)",
        [housing, AssemblyStatus.IN_STUDY.value, name, commissioned_at],
    ).fetchone()
    if still_open_but_later is not None:
        raise ValueError(
            f"Assembly '{name}' starts ({commissioned_at}) before still-open "
            f"assembly '{still_open_but_later[0]}' on housing '{housing}'."
        )

    open_predecessor = con.execute(
        "SELECT name FROM assemblies WHERE housing = ? AND status != ? "
        "AND decommissioned_at IS NULL AND name != ?",
        [housing, AssemblyStatus.IN_STUDY.value, name],
    ).fetchone()
    if open_predecessor is not None:
        decommission_assembly(
            con, open_predecessor[0], decommissioned_at=_fallback_decommission_at(commissioned_at),
            description=f"Auto-closed: superseded by assembly '{name}'.",
            verbose=verbose,
        )

    overlap = con.execute(
        """
        SELECT name, commissioned_at, decommissioned_at FROM assemblies
        WHERE housing = ? AND status != ? AND name != ?
          AND commissioned_at < COALESCE(CAST(? AS TIMESTAMP), TIMESTAMP '9999-12-31')
          AND COALESCE(decommissioned_at, TIMESTAMP '9999-12-31') > CAST(? AS TIMESTAMP)
        LIMIT 1
        """,
        [housing, AssemblyStatus.IN_STUDY.value, name, decommissioned_at, commissioned_at],
    ).fetchone()
    if overlap is not None:
        other_name, other_start, other_end = overlap
        raise ValueError(
            f"Assembly '{name}' [{commissioned_at}, {decommissioned_at or '...'}) overlaps "
            f"assembly '{other_name}' [{other_start}, {other_end or '...'}) on housing '{housing}'."
        )


def insert_assembly(
    con, data: dict, verbose: bool = True, create_housing: bool = True
) -> None:
    """Insert an assembly row; skip silently if it already exists.

    The ``housing`` field in *data* is treated as a ``housing_config.name``
    foreign key. Unless ``status == "in_study"`` (an explicit opt-out),
    ``status`` is derived from ``decommissioned_at`` (``in_operation`` if
    unset, else ``disassembled``) — a caller-supplied contradicting value is
    overridden — and the per-housing no-overlap invariant is enforced,
    auto-closing (via :func:`decommission_assembly`) a still-open assembly
    already on this housing.

    Parameters
    ----------
    con:
        Open DuckDB connection.
    data:
        Assembly dict with at least a ``name`` key.  ``housing`` must match a
        ``housing_config.name`` value.
    verbose:
        Print status lines.
    create_housing:
        When ``True`` (default) and the housing config is not yet in the DB,
        auto-create it from the ``python_magnetrun`` bundled JSON files.  Set
        to ``False`` to raise :exc:`ValueError` instead when the config is
        missing.

    Raises
    ------
    ValueError
        If *housing* is missing and ``create_housing`` is ``False``, or the
        new assembly's window overlaps another non-``in_study`` assembly on
        the same housing.
    """
    name = data["name"]
    try:
        if exists(con, "assemblies", name):
            if verbose:
                print(f"  ~ assembly      {name}  (already exists, skipped)")
            _log_operation(con, "insert", "assemblies", name)
            return

        housing = data.get("housing") or None
        if housing is not None and con.execute(
            "SELECT 1 FROM housing_config WHERE name = ?", [housing]
        ).fetchone() is None:
            if create_housing:
                insert_housing_config_from_magnetrun(con, housing, verbose=verbose)
            else:
                raise ValueError(
                    f"Housing config '{housing}' not found in housing_config table. "
                    "Call insert_housing_config() first, or pass create_housing=True."
                )

        commissioned_at = parse_timestamp(data.get("commissioned_at"))
        decommissioned_at = parse_timestamp(data.get("decommissioned_at"))
        status = data.get("status")

        if status == AssemblyStatus.IN_STUDY.value:
            pass  # explicit opt-out: skip derivation/overlap/auto-close entirely
        else:
            status = (
                AssemblyStatus.IN_OPERATION.value
                if decommissioned_at is None
                else AssemblyStatus.DISASSEMBLED.value
            )
            if housing is not None:
                _resolve_housing_overlap(
                    con, housing, name, commissioned_at, decommissioned_at, verbose=verbose
                )

        con.execute(
            """
            INSERT INTO assemblies
                (name, description, status, housing, commissioned_at, decommissioned_at)
            VALUES (?,?,?,?,?,?)
            """,
            [name, data.get("description") or None, status, housing, commissioned_at, decommissioned_at],
        )
        if verbose:
            print(f"  + assembly      {name}  [{housing or '?'}]  {status or ''}")
        _log_operation(con, "insert", "assemblies", name)
    except Exception as exc:
        _log_operation(con, "insert", "assemblies", name, status="error", details={"error": str(exc)})
        raise


def update_assembly_from_json(con, data: dict, dry_run: bool = False, verbose: bool = True) -> None:
    """Refresh an assembly's ``description`` from a JSON payload.

    Only writes ``description``, and only when that key is present in
    *data* — this is a partial refresh, not a full re-sync. ``name``,
    ``status``, ``status_history``, ``housing``,
    ``commissioned_at``/``decommissioned_at``, and linked ``magnets``/
    ``records`` are never touched here. A change is logged as
    ``{"description": [old, new]}`` in ``operation_log``; no stored result
    depends on it.

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Open DuckDB connection.
    data : dict
        Assembly dict; only ``description`` is consulted.
    dry_run : bool, optional
        When ``True``, report whether ``description`` would change without
        writing.
    verbose : bool, optional
        Print status lines.

    Returns
    -------
    None

    Raises
    ------
    ValueError
        If the assembly is not found.
    """
    name = data["name"]
    if not exists(con, "assemblies", name):
        raise ValueError(f"Assembly '{name}' not found in DB — nothing to update.")

    if "description" not in data:
        if verbose:
            print(f"  ~ assembly      {name}  (no descriptive fields in JSON, nothing to update)")
        return

    _apply_update(
        con, "assemblies", "name = ?", [name], {"description": data.get("description") or None},
        record_name=name, impact_key=name, label=f"assembly      {name}",
        dry_run=dry_run, verbose=verbose,
    )


def _cascade_assembly_disassembly(con, assembly_name: str, decommissioned_at, verbose: bool = True) -> None:
    """Close open ``assembly_magnets`` rows for *assembly_name* and cascade
    its ``NULL``/``in_operation`` magnets to ``in_stock`` (their parts are
    left untouched — parts only cascade when a magnet is explicitly
    ``retired`` or marked ``dead``). Naturally idempotent: a link already
    closed by a prior call is skipped."""
    magnet_rows = con.execute(
        "SELECT magnet_name FROM assembly_magnets "
        "WHERE assembly_name = ? AND decommissioned_at IS NULL",
        [assembly_name],
    ).fetchall()
    con.execute(
        "UPDATE assembly_magnets SET decommissioned_at = ? "
        "WHERE assembly_name = ? AND decommissioned_at IS NULL",
        [decommissioned_at, assembly_name],
    )
    for (magnet_name,) in magnet_rows:
        row = con.execute("SELECT status FROM magnets WHERE name = ?", [magnet_name]).fetchone()
        if row is None:
            continue
        status = row[0]
        if status is None or status == LifecycleStatus.IN_OPERATION.value:
            _set_magnet_status(
                con, magnet_name, LifecycleStatus.IN_STOCK.value,
                description=f"Assembly '{assembly_name}' disassembled.",
                changed_at=decommissioned_at, verbose=verbose,
            )


def decommission_assembly(
    con,
    name: str,
    decommissioned_at=None,
    description: str = "",
    attachments: list[dict] | None = None,
    verbose: bool = True,
) -> None:
    """Disassemble an assembly: close it and cascade its magnets to ``in_stock``.

    Parameters
    ----------
    con:
        Open DuckDB connection.
    name:
        Assembly name.
    decommissioned_at:
        Timestamp used only if the assembly doesn't already have one; an
        already-set value on the assembly row always wins (so a re-call —
        e.g. from an auto-close path with no date of its own — backfills any
        still-open ``assembly_magnets`` link and logs status_history with
        the assembly's true original date, not a fresh fallback). Defaults
        to now if the assembly has none and none is passed in.
    description:
        Free-text note appended to ``status_history``.
    attachments:
        Attachment records (e.g. ``[{"kind": ..., "path": ...}]``) appended
        to ``status_history``.
    verbose:
        Print status lines.

    Raises
    ------
    ValueError
        If the assembly does not exist.
    """
    try:
        if not exists(con, "assemblies", name):
            raise ValueError(f"Assembly '{name}' not found.")

        existing = con.execute(
            "SELECT decommissioned_at FROM assemblies WHERE name = ?", [name]
        ).fetchone()[0]
        decommissioned_at = (
            parse_timestamp(existing) or parse_timestamp(decommissioned_at) or datetime.now().isoformat()
        )
        con.execute(
            "UPDATE assemblies SET status = ?, decommissioned_at = COALESCE(decommissioned_at, CAST(? AS TIMESTAMP)) "
            "WHERE name = ?",
            [AssemblyStatus.DISASSEMBLED.value, decommissioned_at, name],
        )
        _append_status_history(
            con, "assemblies", name, AssemblyStatus.DISASSEMBLED.value,
            description=description, changed_at=decommissioned_at, attachments=attachments,
        )
        if verbose:
            print(f"  ~ assembly  {name}  status → disassembled")

        _cascade_assembly_disassembly(con, name, decommissioned_at, verbose=verbose)
        _log_operation(con, "decommission", "assemblies", name)
        if verbose:
            _print_decommission_report(con, name, decommissioned_at)
    except Exception as exc:
        _log_operation(con, "decommission", "assemblies", name, status="error", details={"error": str(exc)})
        raise


def _print_decommission_report(con, name: str, decommissioned_at) -> None:
    """Print the records still assigned to *name* but dated after *decommissioned_at* (if any)."""
    end = con.execute("SELECT decommissioned_at FROM assemblies WHERE name = ?", [name]).fetchone()[0]
    late = decommission_report(con, name, end or decommissioned_at)
    if not any(late.values()):
        return
    print(f"  ! records dated after {end} still assigned to '{name}' (populate never reassigns):")
    for table, names in late.items():
        if names:
            print(f"      {table} ({len(names)}): {', '.join(names)}")


def _magnet_entry_name(entry) -> str:
    return entry if isinstance(entry, str) else entry["name"]


def retired_magnet_errors(con, assembly_name: str, magnet_entries: list) -> list[str]:
    """List the retired or dead magnets that would be newly linked to an assembly.

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Open DuckDB connection.
    assembly_name : str
        Assembly the magnets are about to be linked to.
    magnet_entries : list
        Plain magnet names or dicts with a ``name`` key, as accepted by
        :func:`insert_assembly_magnets`.

    Returns
    -------
    list of str
        One message per ``retired`` or ``dead`` magnet, naming the magnet,
        its status and the description of its last ``status_history``
        entry. Magnets already linked to *assembly_name* are skipped. Empty
        when every magnet can be linked.
    """
    errors = []
    for entry in magnet_entries:
        magnet_name = _magnet_entry_name(entry)
        if con.execute(
            "SELECT 1 FROM assembly_magnets WHERE assembly_name = ? AND magnet_name = ?",
            [assembly_name, magnet_name],
        ).fetchone():
            continue
        row = con.execute(
            "SELECT status, status_history FROM magnets WHERE name = ?", [magnet_name]
        ).fetchone()
        if row is None or row[0] not in (LifecycleStatus.RETIRED.value, LifecycleStatus.DEAD.value):
            continue
        history = json.loads(row[1] or "[]")
        reason = history[-1].get("description") if history else ""
        errors.append(
            f"magnet '{magnet_name}' is {row[0]}" + (f" ({reason})" if reason else "")
            + f" and cannot be linked to assembly '{assembly_name}'."
        )
    return errors


def insert_assembly_magnets(
    con, assembly_name: str, magnet_entries: list, verbose: bool = True
) -> None:
    """Link magnets to an assembly.

    Each entry in *magnet_entries* is either a plain magnet name string or a
    dict with optional positional/temporal fields (z_offset, r_offset,
    parallax, commissioned_at, decommissioned_at, metadata).

    For an entry with no ``decommissioned_at`` (i.e. an open link): if the
    magnet already has an open link to a *different* assembly (moved to a
    new housing), that other assembly is auto-closed via
    :func:`decommission_assembly` — fallback ``07:00`` same day as this
    entry's own ``commissioned_at``, or *assembly_name*'s own
    ``commissioned_at`` if the entry doesn't carry one, when no explicit
    ``decommissioned_at`` is already recorded for it — mirroring the
    same-housing auto-close in :func:`_resolve_housing_overlap`. Then, if
    *assembly_name* is currently active (see :func:`_assembly_is_active`),
    the magnet (and its parts) cascade from ``in_stock`` to ``in_operation``
    (the commissioning cascade).

    A ``[WARN]`` is printed when a newly linked magnet's ``assembled_at``
    falls on a later day than the link's ``commissioned_at`` (the entry's
    own, else *assembly_name*'s); the magnet is linked anyway.

    Raises
    ------
    ValueError
        If an entry not yet linked to *assembly_name* names a ``retired`` or
        ``dead`` magnet (see :func:`retired_magnet_errors`); nothing is
        inserted.
    """
    try:
        _insert_assembly_magnets(con, assembly_name, magnet_entries, verbose=verbose)
        _log_operation(
            con, "insert", "assembly_magnets", assembly_name,
            details={"count": len(magnet_entries)},
        )
    except Exception as exc:
        _log_operation(
            con, "insert", "assembly_magnets", assembly_name,
            status="error", details={"error": str(exc)},
        )
        raise


def _warn_magnet_assembled_after_commissioning(
    con, magnet_name: str, assembly_name: str, commissioned_at
) -> None:
    """Print a ``[WARN]`` if *magnet_name* was assembled on a later day than *commissioned_at*."""
    assembled_at = _magnet_assembled_at(con, magnet_name)
    if assembled_at is None or not commissioned_at:
        return
    assembled = date.fromisoformat(assembled_at[:10])
    commissioned = date.fromisoformat(str(commissioned_at)[:10])
    if assembled > commissioned:
        print(
            f"  [WARN] magnet '{magnet_name}' assembled {assembled.isoformat()}, after assembly "
            f"'{assembly_name}' commissioned {commissioned.isoformat()}."
        )


def _insert_assembly_magnets(
    con, assembly_name: str, magnet_entries: list, verbose: bool = True
) -> None:
    errors = retired_magnet_errors(con, assembly_name, magnet_entries)
    if errors:
        raise ValueError(" ".join(errors))

    assembly_active = _assembly_is_active(con, assembly_name)
    assembly_row = con.execute(
        "SELECT commissioned_at FROM assemblies WHERE name = ?", [assembly_name]
    ).fetchone()
    assembly_commissioned_at = assembly_row[0] if assembly_row else None

    for entry in magnet_entries:
        magnet_name = _magnet_entry_name(entry)
        extra = entry if isinstance(entry, dict) else {}

        if con.execute(
            "SELECT 1 FROM assembly_magnets WHERE assembly_name = ? AND magnet_name = ?",
            [assembly_name, magnet_name],
        ).fetchone():
            if verbose:
                print(f"  ~ magnet    {magnet_name}  (already linked, skipped)")
            continue

        link_commissioned_at = (
            parse_timestamp(extra.get("commissioned_at")) or parse_timestamp(assembly_commissioned_at)
        )
        _warn_magnet_assembled_after_commissioning(
            con, magnet_name, assembly_name, link_commissioned_at,
        )
        link_decommissioned_at = parse_timestamp(extra.get("decommissioned_at"))

        if link_decommissioned_at is None:
            other = con.execute(
                "SELECT assembly_name FROM assembly_magnets "
                "WHERE magnet_name = ? AND decommissioned_at IS NULL AND assembly_name != ?",
                [magnet_name, assembly_name],
            ).fetchone()
            if other is not None:
                reference = parse_timestamp(extra.get("commissioned_at")) or assembly_commissioned_at
                decommission_assembly(
                    con, other[0],
                    decommissioned_at=_fallback_decommission_at(reference),
                    description=f"Auto-closed: magnet '{magnet_name}' moved to assembly '{assembly_name}'.",
                    verbose=verbose,
                )

        con.execute(
            """
            INSERT INTO assembly_magnets
                (assembly_name, magnet_name, z_offset, r_offset, parallax,
                 commissioned_at, decommissioned_at, metadata)
            VALUES (?,?,?,?,?,?,?,?)
            """,
            [
                assembly_name,
                magnet_name,
                extra.get("z_offset", 0.0),
                extra.get("r_offset", 0.0),
                extra.get("parallax", 0.0),
                parse_timestamp(extra.get("commissioned_at")),
                link_decommissioned_at,
                json.dumps(extra.get("metadata", {})),
            ],
        )
        if verbose:
            row = con.execute("SELECT type FROM magnets WHERE name = ?", [magnet_name]).fetchone()
            print(f"  + magnet    {magnet_name}  ({row[0] if row else '?'})")

        if assembly_active and link_decommissioned_at is None:
            status_row = con.execute(
                "SELECT status FROM magnets WHERE name = ?", [magnet_name]
            ).fetchone()
            status = status_row[0] if status_row else None
            if status is None or status == LifecycleStatus.IN_STOCK.value:
                _set_magnet_status(
                    con, magnet_name, LifecycleStatus.IN_OPERATION.value,
                    description=f"Commissioned into assembly '{assembly_name}'.",
                    changed_at=link_commissioned_at,
                    verbose=verbose,
                )


_FLOAT_FIELDS = frozenset({"z_offset", "r_offset", "parallax"})
_TIMESTAMP_FIELDS = frozenset({"commissioned_at", "decommissioned_at"})
_JSON_FIELDS = frozenset({"metadata"})
_ASSEMBLY_MAGNET_FIELDS = _FLOAT_FIELDS | _TIMESTAMP_FIELDS | _JSON_FIELDS


def view_assemblies(
    con,
    housing_filter: str | None = None,
    status_filter: str | None = None,
) -> None:
    conditions, params = [], []
    if housing_filter:
        conditions.append("housing = ?")
        params.append(housing_filter)
    if status_filter:
        conditions.append("status = ?")
        params.append(status_filter)
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    rows = con.execute(
        f"SELECT name, housing, status FROM assemblies {where} ORDER BY name", params
    ).fetchall()
    if not rows:
        parts = []
        if housing_filter:
            parts.append(f"housing '{housing_filter}'")
        if status_filter:
            parts.append(f"status '{status_filter}'")
        qualifier = " matching " + ", ".join(parts) if parts else ""
        print(f"No assemblies{qualifier} in database.")
        return
    print(f"{'Name':<40} {'Housing':<15} Status")
    print("-" * 65)
    for name, housing, status in rows:
        print(f"{name:<40} {housing or '?':<15} {status or ''}")


def view_assembly(con, name: str) -> None:
    row = con.execute(
        "SELECT name, housing, status, commissioned_at, decommissioned_at "
        "FROM assemblies WHERE name = ?",
        [name],
    ).fetchone()
    if not row:
        print(f"Assembly '{name}' not found.")
        return
    print(f"Assembly : {row[0]}")
    print(f"  housing          : {row[1] or '?'}")
    print(f"  status           : {row[2] or ''}")
    print(f"  commissioned_at  : {row[3] or ''}")
    print(f"  decommissioned_at: {row[4] or ''}")
    magnets = con.execute(
        "SELECT magnet_name, z_offset, r_offset "
        "FROM assembly_magnets WHERE assembly_name = ? ORDER BY magnet_name",
        [name],
    ).fetchall()
    if magnets:
        print(f"  magnets ({len(magnets)}):")
        for mname, z, r in magnets:
            print(f"    {mname}  (z={z}, r={r})")
    count = con.execute(
        "SELECT COUNT(*) FROM experiments WHERE assembly_name = ?", [name]
    ).fetchone()[0]
    print(f"  experiments: {count}")


def delete_assembly(
    con, name: str, confirm: Callable[[dict[str, int]], bool] | None = None
) -> None:
    """Delete an assembly and everything attached to it.

    Removes its experiments, operational data and overview records, with their
    statistics and tags, its ETL settings and its magnet links. The deleted
    records are also taken out of the sessions in ``users``. Magnets, parts and
    files on disk are kept.

    Not atomic: DuckDB rejects the deletion of a row in the transaction that
    deletes the rows referring to it. The assembly goes last, so an
    interrupted deletion is completed by running it again.

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Open connection, outside a transaction.
    name : str
        Assembly name.
    confirm : callable, optional
        Called with the number of rows to delete per table; nothing is
        deleted unless it returns true.

    Returns
    -------
    None
    """
    of_experiments = "experiment_id IN (SELECT id FROM experiments WHERE assembly_name = $1)"
    of_operationaldata = "operationaldata_id IN (SELECT id FROM operationaldata WHERE assembly_name = $1)"
    # (table, condition), referring tables before the ones they refer to
    targets = [
        ("exp_stats_processed", of_experiments),
        ("exp_run_scalars", of_experiments),
        ("exp_assembly_bin_stats", of_experiments),
        ("exp_part_bin_stats", of_experiments),
        ("hoop_stress_processed", of_experiments),
        ("hoop_stress_bin_stats", of_experiments),
        ("hoop_stress_fatigue", of_experiments),
        ("hoop_stress_fatigue_bins", of_experiments),
        ("op_stats_processed", of_operationaldata),
        ("op_run_scalars", of_operationaldata),
        ("op_assembly_bin_stats", of_operationaldata),
        ("op_part_bin_stats", of_operationaldata),
        (
            "record_tags",
            "(record_table = 'experiments' AND record_key IN "
            "(SELECT id::VARCHAR FROM experiments WHERE assembly_name = $1)) OR "
            "(record_table = 'overview_records' AND record_key IN "
            "(SELECT filename FROM overview_records WHERE assembly_name = $1))",
        ),
        ("experiments", "assembly_name = $1"),
        ("operationaldata", "assembly_name = $1"),
        ("overview_records", "assembly_name = $1"),
        ("pupitre_etl_magnet", "assembly_name = $1"),
        ("assembly_magnets", "assembly_name = $1"),
        ("assemblies", "name = $1"),
    ]
    try:
        if not exists(con, "assemblies", name):
            print(f"Assembly '{name}' not found.")
            _log_operation(con, "delete", "assemblies", name)
            return
        counts = {
            table: con.execute(f"SELECT COUNT(*) FROM {table} WHERE {condition}", [name]).fetchone()[0]
            for table, condition in targets
        }
        counts = {table: n for table, n in counts.items() if n}
        if confirm is not None and not confirm(counts):
            print("Aborted.")
            return
        for column, table, key in (
            ("experiments_ids", "experiments", "id"),
            ("overview_records_ids", "overview_records", "filename"),
        ):
            ids = [
                row[0]
                for row in con.execute(f"SELECT {key} FROM {table} WHERE assembly_name = ?", [name]).fetchall()
            ]
            if ids:
                # NULL, not an empty list, when a session has no record left
                con.execute(
                    f"UPDATE users SET {column} = "
                    f"nullif([x for x in {column} if NOT list_contains($1, x)], []) "
                    f"WHERE list_has_any({column}, $1)",
                    [ids],
                )
        for table, condition in targets:
            con.execute(f"DELETE FROM {table} WHERE {condition}", [name])
        print(f"Deleted assembly '{name}' and its data ({sum(counts.values())} rows).")
        _log_operation(con, "delete", "assemblies", name, details={"deleted": counts})
    except Exception as exc:
        _log_operation(con, "delete", "assemblies", name, status="error", details={"error": str(exc)})
        raise


def update_assembly_magnet(con, assembly_name: str, magnet_name: str, **kwargs) -> None:
    """Update positional/temporal fields on an existing assembly_magnets row.

    Only fields whose value actually changes are written; they are logged
    as ``{field: [old, new]}`` in ``operation_log``. A change of
    ``z_offset`` or ``commissioned_at`` (which orders the magnets, hence the
    hoop-stress column → part mapping) marks the hoop-stress results of the
    assembly stale (see :mod:`impact`).

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Open DuckDB connection.
    assembly_name : str
        Assembly of the link.
    magnet_name : str
        Magnet of the link.
    **kwargs
        Any of ``z_offset``, ``r_offset``, ``parallax`` [mm],
        ``commissioned_at``, ``decommissioned_at``, ``metadata``. Only
        non-None values are considered.

    Returns
    -------
    None

    Raises
    ------
    ValueError
        If the (assembly_name, magnet_name) row does not exist.
    """
    record_name = f"{assembly_name}/{magnet_name}"
    try:
        updates = {k: v for k, v in kwargs.items() if k in _ASSEMBLY_MAGNET_FIELDS and v is not None}
        if not updates:
            print("Nothing to update.")
            _log_operation(con, "update", "assembly_magnets", record_name)
            return

        if not con.execute(
            "SELECT 1 FROM assembly_magnets WHERE assembly_name = ? AND magnet_name = ?",
            [assembly_name, magnet_name],
        ).fetchone():
            raise ValueError(f"No link between assembly '{assembly_name}' and magnet '{magnet_name}'.")

        fields = {}
        for field, value in updates.items():
            if field in _TIMESTAMP_FIELDS:
                fields[field] = parse_timestamp(value)
            elif field in _JSON_FIELDS:
                fields[field] = json.dumps(value) if not isinstance(value, str) else value
            else:
                fields[field] = float(value)

        _apply_update(
            con, "assembly_magnets", "assembly_name = ? AND magnet_name = ?",
            [assembly_name, magnet_name], fields, record_name=record_name,
            impact_key=(assembly_name, magnet_name),
            label=f"assembly_magnets ({assembly_name}, {magnet_name})",
        )
    except Exception as exc:
        _log_operation(con, "update", "assembly_magnets", record_name, status="error", details={"error": str(exc)})
        raise
