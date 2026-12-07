"""Command ``part``."""

import sys
from pathlib import Path

import duckdb

from magnetdb_duckdb.commands.args import _attachment_arg, _db_arg, _parse_attachments
from magnetdb_duckdb.crud import (
    load_json,
    update_part_from_json,
    update_part_status,
    view_part,
    view_parts,
)
from magnetdb_duckdb.schema import ensure_schema


def cmd_part_view(args) -> None:
    db_path = Path(args.db)
    if not db_path.exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    with duckdb.connect(str(db_path)) as con:
        if args.name:
            view_part(con, args.name)
        else:
            view_parts(con, type_filter=args.type, status_filter=args.status)


def cmd_part_update(args) -> None:
    json_path = Path(args.json_file)
    if not json_path.exists():
        print(f"Error: '{json_path}' not found.")
        sys.exit(1)
    db_path = Path(args.db)
    if not db_path.exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    with duckdb.connect(str(db_path), read_only=args.dry_run) as con:
        if not args.dry_run:
            ensure_schema(con)
        try:
            update_part_from_json(con, load_json(json_path), dry_run=args.dry_run)
        except ValueError as exc:
            print(f"Error: {exc}")
            sys.exit(1)


def cmd_part_update_status(args) -> None:
    db_path = Path(args.db)
    if not db_path.exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    attachments = _parse_attachments(args.attachment)
    with duckdb.connect(str(db_path)) as con:
        try:
            update_part_status(
                con, args.name, args.status,
                description=args.description or "",
                changed_at=args.changed_at,
                attachments=attachments,
            )
        except ValueError as exc:
            print(f"Error: {exc}")
            sys.exit(1)


def add_parsers(entity) -> None:
    """Add the parser of ``part``.

    Parameters
    ----------
    entity : argparse._SubParsersAction
        Subparsers of the ``magnetdb`` command.

    Returns
    -------
    None
    """
    part_p = entity.add_parser("part", help="View and manage part lifecycle status.")
    part_sub = part_p.add_subparsers(dest="action", required=True,
                                     metavar="{view,update,update-status}")

    pt_view = part_sub.add_parser("view", help="List all parts or show one.")
    pt_view.add_argument("name", nargs="?", default=None,
                         help="Part name (omit to list all)")
    pt_view.add_argument("--type", default=None,
                         help="Filter list by part type (ignored when <name> is given)")
    pt_view.add_argument("--status", default=None,
                         help="Filter list by status (ignored when <name> is given)")
    _db_arg(pt_view)

    pt_reload = part_sub.add_parser(
        "update",
        help="Refresh a part's descriptive/geometry fields from a JSON file "
             "(material, geometry, geometry_data, cad, design_office_reference). "
             "A field absent from the JSON is left untouched; status is never "
             "touched here.",
    )
    pt_reload.add_argument("json_file", help="Path to the part's JSON file")
    _db_arg(pt_reload)
    pt_reload.add_argument("--dry-run", action="store_true",
                           help="Report which fields would change without writing")

    pt_upd = part_sub.add_parser("update-status", help="Set a part's lifecycle status.")
    pt_upd.add_argument("name", help="Part name")
    _db_arg(pt_upd)
    pt_upd.add_argument("--status", required=True,
                        help="New status (in_operation, in_stock, in_study, retired, dead)")
    pt_upd.add_argument("--description", default=None,
                        help="Free-text note appended to status_history")
    pt_upd.add_argument("--changed-at", dest="changed_at", default=None,
                        help="Timestamp for this change (default: now)")
    _attachment_arg(pt_upd)


# (entity, action) -> handler
COMMANDS = {
    ("part",              "view"):             cmd_part_view,
    ("part",              "update"):           cmd_part_update,
    ("part",              "update-status"):    cmd_part_update_status,
}
