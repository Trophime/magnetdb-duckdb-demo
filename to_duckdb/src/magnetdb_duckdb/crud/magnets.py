"""Magnets and their parts: insert, update, view, delete."""

from datetime import date

from magnetdb_duckdb.crud.assemblies import decommission_assembly
from magnetdb_duckdb.crud.common import (
    _apply_update,
    _log_operation,
    _print_status_history,
    _valid_lifecycle_status,
    exists,
    load_geometry_json,
)
from magnetdb_duckdb.crud.dates import (
    _fallback_decommission_at,
    _magnet_assembled_at,
    parse_timestamp,
    resolve_assembled_at,
)
from magnetdb_duckdb.crud.lifecycle import update_magnet_status, update_part_status
from magnetdb_duckdb.enums import COIL_PART_TO_MAGNET_TYPE, LifecycleStatus
from magnetdb_duckdb.schema import COIL_TYPES


def infer_magnet_type(parts: list[dict]) -> str:
    """Infer magnet assembly type from the types of its constituent parts.

    Exactly one coil part type (helix, bitter, or supra) must be present —
    mixed (hybrid) or coil-less assemblies are not supported by the schema.

    Raises
    ------
    ValueError
        If zero or more than one distinct coil part type is found.
    """
    coil_types = {p.get("type") for p in parts if p.get("type") in COIL_TYPES}
    if len(coil_types) != 1:
        raise ValueError(
            "Parts must contain exactly one coil type (helix, bitter, or "
            f"supra); found {sorted(coil_types) or 'none'}. Mixed/hybrid or "
            "coil-less assemblies are not supported."
        )
    return COIL_PART_TO_MAGNET_TYPE[coil_types.pop()].value


def insert_magnet(con, data: dict, magnet_type: str, verbose: bool = True) -> None:
    """Insert a magnet row; skip silently if it already exists.

    ``assembled_at`` comes from :func:`resolve_assembled_at`: the JSON
    value, else the date coded in the name (printing a ``[WARN]``); a magnet
    with neither raises ``ValueError`` and is not inserted.
    """
    name = data["name"]
    try:
        if exists(con, "magnets", name):
            if verbose:
                print(f"  ~ magnet    {name}  (already exists, skipped)")
            _log_operation(con, "insert", "magnets", name)
            return
        assembled_at, warnings = resolve_assembled_at(data)
        for warning in warnings:
            print(warning)
        geometry_data = data.get("geometry_data") or load_geometry_json(data.get("geometry") or data.get("geometry_config"))
        status = _valid_lifecycle_status(data.get("status") or LifecycleStatus.IN_STOCK.value)
        con.execute(
            """
            INSERT INTO magnets
                (name, type, status, description, geometry, geometry_data, design_office_reference, assembled_at)
            VALUES (?,?,?,?,?,?,?,?)
            """,
            [
                name,
                magnet_type,
                status,
                data.get("description") or None,
                data.get("geometry") or None,
                geometry_data,
                data.get("design_office_reference") or None,
                assembled_at,
            ],
        )
        if verbose:
            print(f"  + magnet    {name}  [{magnet_type}]  {status}")
        _log_operation(con, "insert", "magnets", name)
    except Exception as exc:
        _log_operation(con, "insert", "magnets", name, status="error", details={"error": str(exc)})
        raise


def update_magnet_from_json(con, data: dict, dry_run: bool = False, verbose: bool = True) -> None:
    """Refresh a magnet's descriptive/geometry fields from a JSON payload.

    Only keys present in *data* are considered; a key absent from *data*
    leaves the corresponding column untouched — this is a partial refresh,
    not a full re-sync. ``name``, ``type``, ``status``, ``status_history``,
    and linked ``parts`` are never touched here; see
    :func:`update_magnet_status` for lifecycle changes.

    Only fields whose value actually changes are written. They are logged
    as ``{field: [old, new]}`` in ``operation_log``; a change of
    ``geometry_data`` (compared on content) marks the hoop-stress results of
    every assembly containing the magnet stale (see :mod:`impact`).

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Open DuckDB connection.
    data : dict
        Magnet dict; only ``description``, ``geometry``, ``geometry_data``,
        and ``design_office_reference`` are consulted. ``geometry_data`` is
        recomputed via :func:`load_geometry_json` when
        ``geometry``/``geometry_config`` is present but ``geometry_data``
        itself is not.
    dry_run : bool, optional
        When ``True``, report which fields would change, and what would
        become stale, without writing.
    verbose : bool, optional
        Print status lines.

    Returns
    -------
    None

    Raises
    ------
    ValueError
        If the magnet is not found.
    """
    name = data["name"]
    if not exists(con, "magnets", name):
        raise ValueError(f"Magnet '{name}' not found in DB — nothing to update.")

    fields: dict = {}
    if "description" in data:
        fields["description"] = data.get("description") or None
    if "geometry" in data:
        fields["geometry"] = data.get("geometry") or None
    if "geometry_data" in data:
        fields["geometry_data"] = data.get("geometry_data") or None
    elif "geometry" in data or "geometry_config" in data:
        fields["geometry_data"] = load_geometry_json(data.get("geometry") or data.get("geometry_config"))
    if "design_office_reference" in data:
        fields["design_office_reference"] = data.get("design_office_reference") or None

    if not fields:
        if verbose:
            print(f"  ~ magnet    {name}  (no descriptive fields in JSON, nothing to update)")
        return

    _apply_update(
        con, "magnets", "name = ?", [name], fields, record_name=name, impact_key=name,
        label=f"magnet    {name}", dry_run=dry_run, verbose=verbose,
    )


def _reclaim_reused_parts(
    con, new_magnet_name: str, part_names: list[str], verbose: bool = True, known_statuses: dict | None = None
) -> None:
    """Retire whichever still-active magnet(s) currently hold *part_names*
    and close their open assembly link(s), freeing the parts for reuse by
    *new_magnet_name*.

    "Currently hold" is determined from ``magnet_parts`` history joined to
    ``magnets.status`` (not a part's own ``status`` field), since a part can
    accumulate rows across every magnet it's ever belonged to. A part with
    no such active holder is left untouched — the caller's own in-stock
    check then raises for that case, same as before this function existed.
    An old magnet's already-closed assembly link (explicit
    ``decommissioned_at``) is never reopened or overridden.

    When *known_statuses* (magnet name → ``magnet_status.json`` entry) has a
    ``retired``/``dead`` entry for the old magnet dated on or before
    *new_magnet_name*'s assembly, that known status is applied (with its own
    date, description, ``dead_parts`` and ``retired_parts``) instead of
    "Superseded", and the open links close at that date. A dead holder's
    dead parts, or a retired holder's retired parts, then fail the caller's
    in-stock check: they cannot be reused.
    """
    retire_at = _fallback_decommission_at(_magnet_assembled_at(con, new_magnet_name))

    old_magnets: dict[str, None] = {}
    for part_name in part_names:
        rows = con.execute(
            "SELECT DISTINCT mp.magnet_name FROM magnet_parts mp "
            "JOIN magnets m ON m.name = mp.magnet_name "
            "WHERE mp.part_name = ? AND mp.magnet_name != ? "
            "AND m.status NOT IN (?, ?)",
            [part_name, new_magnet_name, LifecycleStatus.RETIRED.value, LifecycleStatus.DEAD.value],
        ).fetchall()
        for (old_magnet,) in rows:
            old_magnets.setdefault(old_magnet, None)

    for old_magnet in old_magnets:
        known = (known_statuses or {}).get(old_magnet)
        known_at = parse_timestamp(known.get("changed_at")) if known else None
        if (
            known_at and retire_at
            and known["status"] in (LifecycleStatus.RETIRED.value, LifecycleStatus.DEAD.value)
            and known_at[:10] <= str(retire_at)[:10]
        ):
            dead_parts = known.get("dead_parts")
            update_magnet_status(
                con, old_magnet, known["status"],
                description=known.get("description", ""),
                changed_at=known_at, attachments=known.get("attachments"),
                dead_parts=["ALL"] if dead_parts == "ALL" else dead_parts,
                verbose=verbose,
                retired_parts=known.get("retired_parts"),
            )
            status, close_at = known["status"], known_at
        else:
            update_magnet_status(
                con, old_magnet, LifecycleStatus.RETIRED.value,
                description=f"Superseded by magnet '{new_magnet_name}'.",
                changed_at=retire_at, verbose=verbose,
            )
            status, close_at = LifecycleStatus.RETIRED.value, retire_at
        open_links = con.execute(
            "SELECT assembly_name FROM assembly_magnets "
            "WHERE magnet_name = ? AND decommissioned_at IS NULL",
            [old_magnet],
        ).fetchall()
        for (open_assembly,) in open_links:
            decommission_assembly(
                con, open_assembly, decommissioned_at=close_at,
                description=f"Auto-closed: magnet '{old_magnet}' {status}.",
                verbose=verbose,
            )


def insert_magnet_parts(
    con, magnet_name: str, parts: list[dict], verbose: bool = True, known_statuses: dict | None = None
) -> None:
    """Link parts to a magnet, computing coil_index for helix/bitter parts.

    ``parts`` must be a list of part dicts, each with at least ``name`` and
    ``type`` keys (i.e. the raw parts list from the magnet JSON export).

    Every part must end up ``in_stock`` before linking — validated up front,
    before any row is inserted, so a rejected call leaves zero
    ``magnet_parts`` rows rather than a partial set. A part already linked
    to *magnet_name* itself is exempt (an idempotent re-call skips it,
    regardless of its current status). A part that already exists with a
    non-``in_stock`` status is otherwise first offered to
    :func:`_reclaim_reused_parts`: if some other still-active magnet
    currently holds it, that magnet is retired (and its open assembly link
    closed) to free the part. A non-``in_stock`` part with no such holder
    (e.g. one set directly via ``part update-status``) still raises.

    Each newly-linked part (not one already present, skipped as a
    duplicate) is then promoted to ``in_operation`` via
    :func:`update_part_status` — attaching a part to a magnet commits it,
    independent of whether that magnet is ever linked to an assembly. The
    event is dated with the magnet's stored ``assembled_at``, and a
    ``[WARN]`` is printed when the part's ``manufactured_at`` falls on a
    later day (the part is linked anyway).

    One ``insert`` / ``magnet_parts`` row is appended to ``operation_log``
    (record = *magnet_name*, ``details`` = the parts and the inserted /
    already-present counts), or an ``error`` row before re-raising.

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Open connection.
    magnet_name : str
        Magnet the parts are linked to.
    parts : list of dict
        Part dicts with at least ``name`` and ``type``, in rank order.
    verbose : bool, optional
        Print status lines.
    known_statuses : dict, optional
        Magnet name → ``magnet_status.json`` entry. A holder with a known
        retirement or death dated on or before this magnet's assembly gets
        that status instead of "Superseded" (see
        :func:`_reclaim_reused_parts`); parts that died with it are refused.

    Returns
    -------
    None

    Raises
    ------
    ValueError
        If a part is not found, or its status is not ``"in_stock"`` and no
        active holder can be reclaimed for it (including a part that died
        with its known-dead holder).
    """
    part_names = [p["name"] for p in parts]
    try:
        inserted, skipped = _link_magnet_parts(con, magnet_name, parts, part_names, verbose, known_statuses)
        _log_operation(
            con, "insert", "magnet_parts", magnet_name,
            details={"parts": part_names, "inserted": inserted, "already_present": skipped},
        )
    except Exception as exc:
        _log_operation(
            con, "insert", "magnet_parts", magnet_name,
            status="error", details={"error": str(exc)},
        )
        raise


def _link_magnet_parts(con, magnet_name, parts, part_names, verbose, known_statuses) -> tuple[int, int]:
    """Validate and insert the ``magnet_parts`` rows; return (inserted, already present)."""
    if part_names:
        placeholders = ", ".join("?" * len(part_names))
        status_by_name = dict(
            con.execute(
                f"SELECT name, status FROM parts WHERE name IN ({placeholders})",
                part_names,
            ).fetchall()
        )
        for part_name in part_names:
            if part_name not in status_by_name:
                raise ValueError(f"Part '{part_name}' not found in database.")

        already_linked = {
            r[0] for r in con.execute(
                f"SELECT part_name FROM magnet_parts WHERE magnet_name = ? "
                f"AND part_name IN ({placeholders})",
                [magnet_name] + part_names,
            ).fetchall()
        }

        non_in_stock = [
            p for p in part_names
            if status_by_name[p] != LifecycleStatus.IN_STOCK.value and p not in already_linked
        ]
        if non_in_stock:
            _reclaim_reused_parts(con, magnet_name, non_in_stock, verbose=verbose, known_statuses=known_statuses)
            status_by_name = dict(
                con.execute(
                    f"SELECT name, status FROM parts WHERE name IN ({placeholders})",
                    part_names,
                ).fetchall()
            )

        for part_name in part_names:
            if part_name in already_linked:
                continue
            status = status_by_name[part_name]
            if status != LifecycleStatus.IN_STOCK.value:
                raise ValueError(
                    f"Part '{part_name}' has status '{status}', not 'in_stock' — "
                    "cannot link it to a magnet. Use 'part update-status' to reset "
                    "it first."
                )

    magnet_assembled_at = _magnet_assembled_at(con, magnet_name)
    coil_counter = 0
    inserted = 0
    skipped = 0
    for rank, part in enumerate(parts):
        part_name = part["name"]
        part_type = part.get("type", "")

        coil_index = None
        if part_type in COIL_TYPES:
            coil_counter += 1
            coil_index = coil_counter

        if con.execute(
            "SELECT 1 FROM magnet_parts WHERE magnet_name = ? AND part_name = ?",
            [magnet_name, part_name],
        ).fetchone():
            skipped += 1
            continue

        con.execute(
            "INSERT INTO magnet_parts VALUES (?,?,?,?)",
            [magnet_name, part_name, rank, coil_index],
        )
        inserted += 1
        _warn_part_made_after_magnet(con, part_name, magnet_name, magnet_assembled_at)

        update_part_status(
            con, part_name, LifecycleStatus.IN_OPERATION.value,
            description=f"Attached to magnet '{magnet_name}'.",
            changed_at=magnet_assembled_at, verbose=verbose,
        )

    if verbose:
        print(
            f"  + magnet_parts  {inserted} inserted,  {skipped} already present"
            f"  ({coil_counter} coil channel(s))"
        )
    return inserted, skipped


def _warn_part_made_after_magnet(
    con, part_name: str, magnet_name: str, magnet_assembled_at: str | None
) -> None:
    """Print a ``[WARN]`` if *part_name* was manufactured on a later day than *magnet_name* was assembled."""
    row = con.execute("SELECT type, manufactured_at FROM parts WHERE name = ?", [part_name]).fetchone()
    if row is None or row[1] is None or magnet_assembled_at is None:
        return
    part_type, manufactured_at = row
    made, assembled = manufactured_at.date(), date.fromisoformat(magnet_assembled_at[:10])
    if made > assembled:
        print(
            f"  [WARN] {part_type} '{part_name}' made {made.isoformat()}, after magnet "
            f"'{magnet_name}' assembled {assembled.isoformat()}."
        )


def insert_magnet_part_row(
    con, magnet_name: str, part_name: str, rank: int, coil_index: int | None
) -> None:
    """Insert a single pre-computed magnet_parts row.

    Low-level and unvalidated — skips the in-stock-parts check
    ``insert_magnet_parts`` enforces. Has no live production caller today
    (``deprecated/seeds_to_duckdb.py`` is dead code); used by tests to seed
    exact DB state directly.
    """
    if con.execute(
        "SELECT 1 FROM magnet_parts WHERE magnet_name = ? AND part_name = ?",
        [magnet_name, part_name],
    ).fetchone():
        return
    con.execute(
        "INSERT INTO magnet_parts VALUES (?,?,?,?)",
        [magnet_name, part_name, rank, coil_index],
    )


def view_magnets(
    con,
    type_filter: str | None = None,
    status_filter: str | None = None,
) -> None:
    conditions, params = [], []
    if type_filter:
        conditions.append("type = ?")
        params.append(type_filter)
    if status_filter:
        conditions.append("status = ?")
        params.append(status_filter)
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    rows = con.execute(
        f"SELECT name, type, status FROM magnets {where} ORDER BY name", params
    ).fetchall()
    if not rows:
        parts = []
        if type_filter:
            parts.append(f"type '{type_filter}'")
        if status_filter:
            parts.append(f"status '{status_filter}'")
        qualifier = " matching " + ", ".join(parts) if parts else ""
        print(f"No magnets{qualifier} in database.")
        return
    print(f"{'Name':<30} {'Type':<10} Status")
    print("-" * 55)
    for name, type_, status in rows:
        print(f"{name:<30} {type_ or '?':<10} {status or ''}")


def view_magnet(con, name: str) -> None:
    row = con.execute(
        "SELECT name, type, status, design_office_reference, status_history FROM magnets WHERE name = ?",
        [name],
    ).fetchone()
    if not row:
        print(f"Magnet '{name}' not found.")
        return
    print(f"Magnet : {row[0]}")
    print(f"  type  : {row[1] or '?'}")
    print(f"  status: {row[2] or ''}")
    print(f"  ref   : {row[3] or ''}")
    parts = con.execute(
        "SELECT p.name, p.type, mp.rank, mp.coil_index "
        "FROM magnet_parts mp JOIN parts p ON mp.part_name = p.name "
        "WHERE mp.magnet_name = ? ORDER BY mp.rank",
        [name],
    ).fetchall()
    if parts:
        print(f"  parts ({len(parts)}):")
        for pname, ptype, rank, coil_index in parts:
            ci = f"  coil#{coil_index}" if coil_index else ""
            print(f"    [{rank}] {pname}  ({ptype or '?'}){ci}")
    _print_status_history(row[4])


def delete_magnet(con, name: str) -> None:
    try:
        if not exists(con, "magnets", name):
            print(f"Magnet '{name}' not found.")
            _log_operation(con, "delete", "magnets", name)
            return
        con.execute("DELETE FROM magnet_parts WHERE magnet_name = ?", [name])
        con.execute("DELETE FROM magnets WHERE name = ?", [name])
        print(f"Deleted magnet '{name}' and its part links.")
        _log_operation(con, "delete", "magnets", name)
    except Exception as exc:
        _log_operation(con, "delete", "magnets", name, status="error", details={"error": str(exc)})
        raise
