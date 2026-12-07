"""Command ``magnet``."""

import difflib
import json
import sys
from pathlib import Path

import duckdb

from magnetdb_duckdb.commands.args import (
    _attachment_arg,
    _db_arg,
    _input_dir_arg,
    _parse_attachments,
)
from magnetdb_duckdb.commands.loading import _add_magnet
from magnetdb_duckdb.crud import (
    check_geometry_data,
    delete_magnet,
    load_json,
    parse_timestamp,
    print_geometry_check,
    update_magnet_from_json,
    update_magnet_status,
    view_magnet,
    view_magnets,
)


def cmd_magnet_add(args) -> None:
    json_path = Path(args.json_file)
    if args.input_dir:
        json_path = Path(args.input_dir) / json_path
    if not json_path.exists():
        print(f"Error: '{json_path}' not found.")
        sys.exit(1)
    part_dir = Path(args.part_dir) if args.part_dir else json_path.parent
    geometry_path = Path(args.geometry) if args.geometry else None
    if geometry_path and not geometry_path.exists():
        print(f"Error: geometry file '{geometry_path}' not found.")
        sys.exit(1)
    _add_magnet(load_json(json_path), args.db, dry_run=args.dry_run,
                part_dir=part_dir, geometry_path=geometry_path)


def cmd_magnet_view(args) -> None:
    db_path = Path(args.db)
    if not db_path.exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    with duckdb.connect(str(db_path)) as con:
        if args.name:
            view_magnet(con, args.name)
        else:
            view_magnets(con, type_filter=args.type, status_filter=args.status)


def cmd_magnet_update(args) -> None:
    json_path = Path(args.json_file)
    if not json_path.exists():
        print(f"Error: '{json_path}' not found.")
        sys.exit(1)
    db_path = Path(args.db)
    if not db_path.exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    with duckdb.connect(str(db_path), read_only=args.dry_run) as con:
        try:
            update_magnet_from_json(con, load_json(json_path), dry_run=args.dry_run)
        except ValueError as exc:
            print(f"Error: {exc}")
            sys.exit(1)


def cmd_magnet_check_geometry(args) -> None:
    db_path = Path(args.db)
    if not db_path.exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    with duckdb.connect(str(db_path), read_only=True) as con:
        results = check_geometry_data(con, args.name or None)
    print_geometry_check(results)


def cmd_magnet_delete(args) -> None:
    db_path = Path(args.db)
    if not db_path.exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    with duckdb.connect(str(db_path)) as con:
        delete_magnet(con, args.name)


def cmd_magnet_update_status(args) -> None:
    db_path = Path(args.db)
    if not db_path.exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    attachments = _parse_attachments(args.attachment)
    with duckdb.connect(str(db_path)) as con:
        try:
            update_magnet_status(
                con, args.name, args.status,
                description=args.description or "",
                changed_at=args.changed_at,
                attachments=attachments,
                dead_parts=args.dead_part,
                retired_parts=args.retired_part,
            )
        except ValueError as exc:
            print(f"Error: {exc}")
            sys.exit(1)


_STATUS_CHANGE_KEYS = ("magnet", "status", "dead_parts", "retired_parts", "description", "changed_at", "attachments")


def _load_status_changes(json_path: Path) -> list[dict]:
    """Read a magnet status-change file and check its structure; exit 1 if malformed."""
    try:
        with open(json_path, encoding="utf-8") as fh:
            changes = json.load(fh)
    except json.JSONDecodeError as exc:
        print(f"Error: '{json_path}' is not valid JSON: {exc}")
        sys.exit(1)

    if not isinstance(changes, list):
        print("Error: status file must contain a top-level array of status changes.")
        sys.exit(1)
    for i, change in enumerate(changes, start=1):
        if not isinstance(change, dict) or not change.get("magnet") or not change.get("status"):
            print(f"Error: entry {i} must be an object with 'magnet' and 'status'.")
            sys.exit(1)
        for key in change:
            if key not in _STATUS_CHANGE_KEYS:
                close = difflib.get_close_matches(key, _STATUS_CHANGE_KEYS, n=1)
                hint = f" (did you mean '{close[0]}'?)" if close else ""
                print(f"Error: entry {i} ({change['magnet']}): unknown key '{key}'{hint}.")
                sys.exit(1)
        dead_parts = change.get("dead_parts")
        if dead_parts is not None and dead_parts != "ALL" and not (
            isinstance(dead_parts, list) and all(isinstance(p, str) for p in dead_parts)
        ):
            print(f"Error: entry {i} ({change['magnet']}): 'dead_parts' must be \"ALL\" "
                  "or a list of part names.")
            sys.exit(1)
        retired_parts = change.get("retired_parts")
        if retired_parts is not None and not (
            isinstance(retired_parts, list) and all(isinstance(p, str) for p in retired_parts)
        ):
            print(f"Error: entry {i} ({change['magnet']}): 'retired_parts' must be a list of part names.")
            sys.exit(1)
    return changes


def cmd_magnet_update_status_from_file(args) -> None:
    """Apply the magnet status changes listed in a JSON file, in file order.

    The whole file is checked before any change is made. Changes are then
    applied one by one with :func:`~crud.update_magnet_status`; the first
    rejected change stops the run, leaving the changes before it applied.
    An entry already applied (the magnet has that status and a history
    event with that status and ``changed_at``, e.g. set by ``assembly add
    --status-file``) is skipped, so no duplicate event is logged.

    Parameters
    ----------
    args : argparse.Namespace
        Parsed arguments: ``json_file``, a JSON array of objects with keys
        ``magnet`` and ``status`` (required), ``dead_parts`` (``"ALL"`` or a
        list of part names), ``retired_parts`` (list of part names retired
        with the magnet, ``status`` ``"retired"`` only), ``description``,
        ``changed_at`` and
        ``attachments`` (list of ``{"kind": ..., "path": ...}``); and ``db``,
        the DuckDB file.

    Returns
    -------
    None
        Exits with status 1 if the file or the database is missing, the file
        is malformed, or a change is rejected.
    """
    json_path = Path(args.json_file)
    if not json_path.exists():
        print(f"Error: '{json_path}' not found.")
        sys.exit(1)
    db_path = Path(args.db)
    if not db_path.exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)

    changes = _load_status_changes(json_path)
    skipped = 0
    with duckdb.connect(str(db_path)) as con:
        for i, change in enumerate(changes, start=1):
            if _status_change_applied(con, change):
                print(f"  ~ magnet    {change['magnet']}  {change['status']} at {change['changed_at']} (already applied)")
                skipped += 1
                continue
            dead_parts = change.get("dead_parts")
            if dead_parts == "ALL":
                dead_parts = ["ALL"]
            try:
                update_magnet_status(
                    con, change["magnet"], change["status"],
                    description=change.get("description", ""),
                    changed_at=change.get("changed_at"),
                    attachments=change.get("attachments"),
                    dead_parts=dead_parts,
                    retired_parts=change.get("retired_parts"),
                )
            except ValueError as exc:
                print(f"Error: entry {i} ({change['magnet']}): {exc}")
                print(f"Stopped: {i - 1} of {len(changes)} status change(s) applied.")
                sys.exit(1)
    print(f"{len(changes) - skipped} status change(s) applied."
          + (f" {skipped} already applied." if skipped else ""))


def _status_change_applied(con, change: dict) -> bool:
    """True if the magnet already has *change*'s status, logged at *change*'s ``changed_at``."""
    changed_at = parse_timestamp(change.get("changed_at"))
    row = con.execute("SELECT status, status_history FROM magnets WHERE name = ?", [change["magnet"]]).fetchone()
    if not changed_at or not row or row[0] != change["status"]:
        return False
    return any(
        e.get("status") == change["status"] and e.get("date") == changed_at
        for e in json.loads(row[1] or "[]")
    )


def add_parsers(entity) -> None:
    """Add the parser of ``magnet``.

    Parameters
    ----------
    entity : argparse._SubParsersAction
        Subparsers of the ``magnetdb`` command.

    Returns
    -------
    None
    """
    magnet_p = entity.add_parser("magnet", help="Manage magnets.")
    magnet_sub = magnet_p.add_subparsers(dest="action", required=True,
                                         metavar="{add,view,check-geometry,update,delete,update-status,update-status-from-file}")

    m_add = magnet_sub.add_parser("add", help="Add a magnet from a JSON export.")
    m_add.add_argument("json_file", help="Path to the magnet JSON file (or bare name with --input-dir)")
    _db_arg(m_add)
    _input_dir_arg(m_add)
    m_add.add_argument("--part-dir", dest="part_dir",
                       help="Directory for <part_name>.json files "
                            "(default: same dir as the JSON file)")
    m_add.add_argument("--geometry",
                       help="Path to the assembly-level YAML geometry file "
                            "(Insert, Bitters, …) to store in magnets.geometry_data. "
                            "Not required for hoop-stress computation, which always "
                            "rebuilds magnet/assembly geometry on the fly from parts' "
                            "geometry_data; this stores an optional cached copy.")
    m_add.add_argument("--dry-run", action="store_true",
                       help="Validate and preview without writing")

    m_view = magnet_sub.add_parser("view", help="List all magnets or show one.")
    m_view.add_argument("name", nargs="?", default=None,
                        help="Magnet name (omit to list all)")
    m_view.add_argument("--type", default=None,
                        choices=["insert", "bitters", "supras"],
                        help="Filter list by magnet type (ignored when <name> is given)")
    m_view.add_argument("--status", default=None,
                        help="Filter list by status (ignored when <name> is given)")
    _db_arg(m_view)

    m_chk = magnet_sub.add_parser(
        "check-geometry",
        help="Report geometry_data coverage for magnet assembly and parts.",
    )
    m_chk.add_argument("name", nargs="?", default=None,
                       help="Magnet name (omit to check all magnets)")
    _db_arg(m_chk)

    m_reload = magnet_sub.add_parser(
        "update",
        help="Refresh a magnet's descriptive/geometry fields from a JSON file "
             "(geometry, geometry_data, design_office_reference). A field "
             "absent from the JSON is left untouched; status and linked "
             "parts are never touched here.",
    )
    m_reload.add_argument("json_file", help="Path to the magnet's JSON file")
    _db_arg(m_reload)
    m_reload.add_argument("--dry-run", action="store_true",
                          help="Report which fields would change without writing")

    m_del = magnet_sub.add_parser("delete", help="Delete a magnet and its part links.")
    m_del.add_argument("name", help="Magnet name")
    _db_arg(m_del)

    m_upd_status = magnet_sub.add_parser(
        "update-status",
        help="Set a magnet's lifecycle status. 'dead' requires --dead-part "
             "(repeatable) naming at least one part to mark dead in the same call, "
             "or --dead-part ALL to mark every linked part dead.",
    )
    m_upd_status.add_argument("name", help="Magnet name")
    _db_arg(m_upd_status)
    m_upd_status.add_argument("--status", required=True,
                              help="New status (in_operation, in_stock, in_study, retired, dead)")
    m_upd_status.add_argument("--dead-part", action="append", dest="dead_part", metavar="PART",
                              help="Part name to mark dead (repeatable); required with --status dead. "
                                   "Use 'ALL' alone to mark every part linked to the magnet dead.")
    m_upd_status.add_argument("--retired-part", action="append", dest="retired_part", metavar="PART",
                              help="Part name retired with the magnet (repeatable; --status retired only) "
                                   "instead of going back to in_stock.")
    m_upd_status.add_argument("--description", default=None,
                              help="Free-text note appended to status_history")
    m_upd_status.add_argument("--changed-at", dest="changed_at", default=None,
                              help="Timestamp for this change (default: now)")
    _attachment_arg(m_upd_status)

    m_upd_status_file = magnet_sub.add_parser(
        "update-status-from-file",
        help="Apply the magnet status changes listed in a JSON file, in file order "
             "(keep it sorted by changed_at). The file is checked first; the first "
             "rejected change stops the run.",
    )
    m_upd_status_file.add_argument(
        "json_file",
        help="JSON array of {magnet, status, dead_parts (\"ALL\" or list), retired_parts (list), "
             "description, changed_at, attachments} objects",
    )
    _db_arg(m_upd_status_file)


# (entity, action) -> handler
COMMANDS = {
    ("magnet",            "add"):              cmd_magnet_add,
    ("magnet",            "view"):             cmd_magnet_view,
    ("magnet",            "check-geometry"):   cmd_magnet_check_geometry,
    ("magnet",            "update"):           cmd_magnet_update,
    ("magnet",            "delete"):           cmd_magnet_delete,
    ("magnet",            "update-status"):    cmd_magnet_update_status,
    ("magnet",            "update-status-from-file"): cmd_magnet_update_status_from_file,
}
