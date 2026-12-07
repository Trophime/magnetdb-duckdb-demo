"""Status changes of parts and magnets, and their cascades."""

from magnetdb_duckdb.crud.common import (
    _append_status_history,
    _log_operation,
    _valid_lifecycle_status,
    exists,
)
from magnetdb_duckdb.enums import LifecycleStatus

_DOWN_CASCADE_STATUSES = frozenset(
    {LifecycleStatus.RETIRED.value, LifecycleStatus.DEAD.value}
)


def _cascade_parts_status(
    con,
    magnet_name: str,
    from_statuses: set,
    to_status: str,
    changed_at=None,
    verbose: bool = True,
) -> None:
    """Move every part of *magnet_name* currently in *from_statuses* to *to_status*."""
    rows = con.execute(
        "SELECT p.name, p.status FROM magnet_parts mp JOIN parts p ON p.name = mp.part_name "
        "WHERE mp.magnet_name = ?",
        [magnet_name],
    ).fetchall()
    for part_name, status in rows:
        if status in from_statuses:
            con.execute("UPDATE parts SET status = ? WHERE name = ?", [to_status, part_name])
            _append_status_history(
                con, "parts", part_name, to_status,
                description=f"Cascaded from magnet '{magnet_name}'.",
                changed_at=changed_at,
            )
            if verbose:
                print(f"  ~ part      {part_name}  status → {to_status}  (cascaded from magnet '{magnet_name}')")


def _set_magnet_status(
    con,
    name: str,
    status: str,
    description: str = "",
    changed_at=None,
    attachments: list[dict] | None = None,
    verbose: bool = True,
    cascade: bool = True,
) -> None:
    """Set a magnet's status, log the change, and cascade to its parts.

    Downward (``retired``/``dead``) pulls ``NULL``/``in_operation`` parts to
    ``in_stock``; upward (``in_operation``, the commissioning cascade) pushes
    ``NULL``/``in_stock`` parts to ``in_operation``. Either cascade is a
    no-op once its target parts have already moved, so re-calling with the
    same status is safe (logs an event, cascades nothing).
    """
    con.execute("UPDATE magnets SET status = ? WHERE name = ?", [status, name])
    _append_status_history(con, "magnets", name, status, description, changed_at, attachments)
    if verbose:
        print(f"  ~ magnet    {name}  status → {status}")
    if not cascade:
        return
    if status in _DOWN_CASCADE_STATUSES:
        _cascade_parts_status(
            con, name, {None, LifecycleStatus.IN_OPERATION.value},
            LifecycleStatus.IN_STOCK.value, changed_at, verbose,
        )
    elif status == LifecycleStatus.IN_OPERATION.value:
        _cascade_parts_status(
            con, name, {None, LifecycleStatus.IN_STOCK.value},
            LifecycleStatus.IN_OPERATION.value, changed_at, verbose,
        )


def update_part_status(
    con,
    name: str,
    status: str,
    description: str = "",
    changed_at=None,
    attachments: list[dict] | None = None,
    verbose: bool = True,
) -> None:
    """Set a part's lifecycle status and append a ``status_history`` event.

    Parameters
    ----------
    con:
        Open DuckDB connection.
    name:
        Part name.
    status:
        One of :class:`~enums.LifecycleStatus`'s values.
    description:
        Free-text note appended to ``status_history``.
    changed_at:
        Timestamp; defaults to now.
    attachments:
        Attachment records appended to ``status_history``.
    verbose:
        Print status lines.

    Raises
    ------
    ValueError
        If the part does not exist, or *status* is not a valid
        :class:`~enums.LifecycleStatus`.
    """
    try:
        if not exists(con, "parts", name):
            raise ValueError(f"Part '{name}' not found.")
        _valid_lifecycle_status(status)
        old_status = con.execute("SELECT status FROM parts WHERE name = ?", [name]).fetchone()[0]
        con.execute("UPDATE parts SET status = ? WHERE name = ?", [status, name])
        _append_status_history(con, "parts", name, status, description, changed_at, attachments)
        if verbose:
            print(f"  ~ part      {name}  status → {status}")
        _log_operation(
            con, "update_status", "parts", name,
            details={"old_status": old_status, "new_status": status},
        )
    except Exception as exc:
        _log_operation(con, "update_status", "parts", name, status="error", details={"error": str(exc)})
        raise


def update_magnet_status(
    con,
    name: str,
    status: str,
    description: str = "",
    changed_at=None,
    attachments: list[dict] | None = None,
    dead_parts: list[str] | None = None,
    verbose: bool = True,
    retired_parts: list[str] | None = None,
) -> None:
    """Set a magnet's lifecycle status, enforcing the dead-part invariant and
    cascading to its parts.

    Parameters
    ----------
    con:
        Open DuckDB connection.
    name:
        Magnet name.
    status:
        One of :class:`~enums.LifecycleStatus`'s values.
    description:
        Free-text note appended to ``status_history``.
    changed_at:
        Timestamp; defaults to now.
    attachments:
        Attachment records appended to ``status_history``.
    dead_parts:
        Required (non-empty) when ``status == "dead"``; each name must
        belong to this magnet (via ``magnet_parts``) and is itself set (or
        confirmed, if already dead) to ``"dead"`` before the magnet's own
        status is updated. Rejected when ``status != "dead"``. The special
        value ``"ALL"`` (used alone, not combined with explicit names)
        resolves to every part currently linked to this magnet. A part
        that is already ``"dead"`` is re-confirmed rather than rejected,
        printing a warning.
    verbose:
        Print status lines.
    retired_parts:
        Optional, only with ``status == "retired"``: parts of this magnet
        that are retired with it (set to ``"retired"`` before the magnet's
        own status, so the downward cascade leaves them alone) instead of
        going back to ``in_stock`` for reuse, e.g. one coil of a two-coil
        Bitter set withdrawn while the other goes on in a new set. Each name
        must belong to this magnet.

    Raises
    ------
    ValueError
        If the magnet does not exist, *status* is invalid, ``dead_parts`` is
        missing/empty for a ``"dead"`` call, a name in ``dead_parts`` or
        ``retired_parts`` doesn't belong to this magnet, ``dead_parts`` is
        given for a non-``dead`` status, ``retired_parts`` for a
        non-``retired`` status, ``"ALL"`` is combined with explicit part
        names, or ``"ALL"`` is given but the magnet has no linked parts.
    """
    try:
        old_status = con.execute("SELECT status FROM magnets WHERE name = ?", [name]).fetchone()
        old_status = old_status[0] if old_status else None
        _update_magnet_status(
            con, name, status, description=description, changed_at=changed_at,
            attachments=attachments, dead_parts=dead_parts, verbose=verbose,
            retired_parts=retired_parts,
        )
        _log_operation(
            con, "update_status", "magnets", name,
            details={"old_status": old_status, "new_status": status},
        )
    except Exception as exc:
        _log_operation(con, "update_status", "magnets", name, status="error", details={"error": str(exc)})
        raise


def _update_magnet_status(
    con,
    name: str,
    status: str,
    description: str = "",
    changed_at=None,
    attachments: list[dict] | None = None,
    dead_parts: list[str] | None = None,
    verbose: bool = True,
    retired_parts: list[str] | None = None,
) -> None:
    if not exists(con, "magnets", name):
        raise ValueError(f"Magnet '{name}' not found.")
    _valid_lifecycle_status(status)

    if retired_parts:
        if status != LifecycleStatus.RETIRED.value:
            raise ValueError("retired_parts is only valid with status='retired'.")
        linked = {r[0] for r in con.execute(
            "SELECT part_name FROM magnet_parts WHERE magnet_name = ?", [name]
        ).fetchall()}
        unknown = [p for p in retired_parts if p not in linked]
        if unknown:
            raise ValueError(f"Part(s) {unknown} do not belong to magnet '{name}'.")
        for part_name in retired_parts:
            update_part_status(
                con, part_name, LifecycleStatus.RETIRED.value,
                description=description, changed_at=changed_at, verbose=verbose,
            )

    if status == LifecycleStatus.DEAD.value:
        if not dead_parts:
            raise ValueError("Marking a magnet 'dead' requires at least one dead part.")
        linked_status = {
            r[0]: r[1] for r in con.execute(
                "SELECT p.name, p.status FROM magnet_parts mp "
                "JOIN parts p ON p.name = mp.part_name WHERE mp.magnet_name = ?", [name]
            ).fetchall()
        }
        if "ALL" in dead_parts:
            if len(dead_parts) > 1:
                raise ValueError("'ALL' cannot be combined with explicit part names.")
            if not linked_status:
                raise ValueError(f"Magnet '{name}' has no linked parts to mark dead.")
            dead_parts = sorted(linked_status)
        unknown = [p for p in dead_parts if p not in linked_status]
        if unknown:
            raise ValueError(f"Part(s) {unknown} do not belong to magnet '{name}'.")
        for part_name in dead_parts:
            if linked_status[part_name] == LifecycleStatus.DEAD.value:
                print(f"  *** WARNING: part '{part_name}' is already dead — re-confirming. ***")
            update_part_status(
                con, part_name, LifecycleStatus.DEAD.value,
                description=description, changed_at=changed_at, verbose=verbose,
            )
    elif dead_parts:
        raise ValueError("dead_parts is only valid with status='dead'.")

    _set_magnet_status(
        con, name, status, description=description, changed_at=changed_at,
        attachments=attachments, verbose=verbose,
    )

    if status == LifecycleStatus.DEAD.value and not description and not attachments:
        print(
            "\n"
            "  *** WARNING: magnet marked 'dead' with no description or attachment. ***\n"
            "  *** Consider attaching an incident report, e.g.:                     ***\n"
            "  ***   magnet update-status <name> --status dead --dead-part <part>   ***\n"
            "  ***     --description \"...\" --attachment report=<path>              ***\n"
        )
