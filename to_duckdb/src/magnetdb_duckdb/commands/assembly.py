"""Command ``assembly`` (alias ``site``)."""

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
from magnetdb_duckdb.commands.loading import _add_assembly
from magnetdb_duckdb.commands.magnet import _load_status_changes
from magnetdb_duckdb.crud import (
    decommission_assembly,
    delete_assembly,
    load_json,
    update_assembly_from_json,
    update_assembly_magnet,
    view_assemblies,
    view_assembly,
)
from magnetdb_duckdb.schema import ensure_schema


def cmd_assembly_add(args) -> None:
    json_path = Path(args.json_file)
    if args.input_dir:
        json_path = Path(args.input_dir) / json_path
    if not json_path.exists():
        print(f"Error: '{json_path}' not found.")
        sys.exit(1)
    magnet_dir = Path(args.magnet_dir) if args.magnet_dir else json_path.parent
    data = load_json(json_path)
    name = data.get("name", "")
    if name.endswith(".json"):
        name = name[:-5]
    if name != json_path.stem:
        print(
            f"Error: '{json_path.name}' declares assembly name '{name}'; "
            f"the file name and the 'name' field must match. Nothing written."
        )
        sys.exit(1)
    known_statuses = None
    if args.status_file:
        status_path = Path(args.status_file)
        if not status_path.exists():
            print(f"Error: '{status_path}' not found.")
            sys.exit(1)
        known_statuses = {}
        for change in _load_status_changes(status_path):
            known_statuses.setdefault(change["magnet"], change)
    _add_assembly(data, args.db, dry_run=args.dry_run, magnet_dir=magnet_dir, known_statuses=known_statuses)


def cmd_assembly_view(args) -> None:
    db_path = Path(args.db)
    if not db_path.exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    with duckdb.connect(str(db_path)) as con:
        if args.name:
            view_assembly(con, args.name)
        else:
            view_assemblies(con, housing_filter=args.housing, status_filter=args.status)


def cmd_assembly_update(args) -> None:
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
            update_assembly_from_json(con, load_json(json_path), dry_run=args.dry_run)
        except ValueError as exc:
            print(f"Error: {exc}")
            sys.exit(1)


def cmd_assembly_delete(args) -> None:
    db_path = Path(args.db)
    if not db_path.exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)

    def confirm(counts: dict[str, int]) -> bool:
        print(f"Rows to delete from '{db_path}':")
        for table, n in counts.items():
            print(f"  {table:<26} {n:>8}")
        return input(f"Delete assembly '{args.name}'? [y/N] ").strip().lower() in ("y", "yes")

    with duckdb.connect(str(db_path)) as con:
        ensure_schema(con)
        delete_assembly(con, args.name, confirm=None if args.yes else confirm)


def cmd_assembly_update_magnet(args) -> None:
    metadata = None
    if args.metadata:
        try:
            metadata = json.loads(args.metadata)
        except json.JSONDecodeError as exc:
            print(f"Error: --metadata is not valid JSON: {exc}")
            sys.exit(1)
    db_path = Path(args.db)
    if not db_path.exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    with duckdb.connect(str(db_path)) as con:
        ensure_schema(con)
        try:
            update_assembly_magnet(
                con,
                args.assembly_name,
                args.magnet_name,
                z_offset=args.z_offset,
                r_offset=args.r_offset,
                parallax=args.parallax,
                commissioned_at=args.commissioned_at,
                decommissioned_at=args.decommissioned_at,
                metadata=metadata,
            )
        except ValueError as exc:
            print(f"Error: {exc}")
            sys.exit(1)


def cmd_assembly_decommission(args) -> None:
    db_path = Path(args.db)
    if not db_path.exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    attachments = _parse_attachments(args.attachment)
    with duckdb.connect(str(db_path)) as con:
        try:
            decommission_assembly(
                con, args.name,
                decommissioned_at=args.decommissioned_at,
                description=args.description or "",
                attachments=attachments,
            )
        except ValueError as exc:
            print(f"Error: {exc}")
            sys.exit(1)


def add_parsers(entity) -> None:
    """Add the parser of ``assembly``.

    Parameters
    ----------
    entity : argparse._SubParsersAction
        Subparsers of the ``magnetdb`` command.

    Returns
    -------
    None
    """
    assembly_p = entity.add_parser("assembly", aliases=["site"], help="Manage assemblies.")
    assembly_sub = assembly_p.add_subparsers(dest="action", required=True,
                                     metavar="{add,view,update,delete,update-magnet,decommission}")

    s_add = assembly_sub.add_parser("add", help="Add an assembly from a JSON export.")
    s_add.add_argument("json_file", help="Path to the assembly JSON file (or bare name with --input-dir)")
    _db_arg(s_add)
    _input_dir_arg(s_add)
    s_add.add_argument("--magnet-dir",
                       help="Directory for <magnet_name>.json files "
                            "(default: same dir as the JSON file)")
    s_add.add_argument("--status-file",
                       help="magnet_status.json: a magnet whose parts are reused gets its known "
                            "retirement/death (if dated before the new magnet) instead of 'Superseded'")
    s_add.add_argument("--dry-run", action="store_true",
                       help="Validate and preview without writing")

    s_view = assembly_sub.add_parser("view", help="List all assemblies or show one.")
    s_view.add_argument("name", nargs="?", default=None,
                        help="Assembly name (omit to list all)")
    s_view.add_argument("--housing", default=None,
                        help="Filter list by housing name (ignored when <name> is given)")
    s_view.add_argument("--status", default=None,
                        help="Filter list by status (ignored when <name> is given)")
    _db_arg(s_view)

    s_reload = assembly_sub.add_parser(
        "update",
        help="Refresh an assembly's description from a JSON file. Only "
             "written when the JSON has a 'description' key; status, "
             "housing, timestamps, and linked magnets/records are never "
             "touched here.",
    )
    s_reload.add_argument("json_file", help="Path to the assembly's JSON file")
    _db_arg(s_reload)
    s_reload.add_argument("--dry-run", action="store_true",
                          help="Report whether description would change without writing")

    s_del = assembly_sub.add_parser("delete",
                                 help="Delete an assembly, its records and their statistics.")
    s_del.add_argument("name", help="Assembly name")
    _db_arg(s_del)
    s_del.add_argument("--yes", "-y", action="store_true",
                       help="Skip confirmation prompt")

    s_upd = assembly_sub.add_parser("update-magnet",
                                 help="Update AssemblyMagnet fields for an assembly/magnet pair.")
    s_upd.add_argument("assembly_name", help="Assembly name")
    s_upd.add_argument("magnet_name", help="Magnet name")
    _db_arg(s_upd)
    s_upd.add_argument("--z-offset", type=float, dest="z_offset", help="z offset (m)")
    s_upd.add_argument("--r-offset", type=float, dest="r_offset", help="r offset (m)")
    s_upd.add_argument("--parallax", type=float, help="Parallax angle")
    s_upd.add_argument("--commissioned-at", dest="commissioned_at",
                       help="Commissioning timestamp (YYYY-MM-DD or datetime)")
    s_upd.add_argument("--decommissioned-at", dest="decommissioned_at",
                       help="Decommissioning timestamp (YYYY-MM-DD or datetime)")
    s_upd.add_argument("--metadata", help="JSON string for metadata field")

    s_decom = assembly_sub.add_parser(
        "decommission",
        help="Disassemble an assembly: close it and cascade its magnets (and "
             "their parts) to in_stock.",
    )
    s_decom.add_argument("name", help="Assembly name")
    _db_arg(s_decom)
    s_decom.add_argument("--decommissioned-at", dest="decommissioned_at", default=None,
                         help="Decommissioning timestamp (default: now)")
    s_decom.add_argument("--description", default=None,
                         help="Free-text note appended to status_history")
    _attachment_arg(s_decom)


# (entity, action) -> handler
COMMANDS = {
    ("assembly",          "add"):             cmd_assembly_add,
    ("assembly",          "view"):            cmd_assembly_view,
    ("assembly",          "update"):          cmd_assembly_update,
    ("assembly",          "delete"):          cmd_assembly_delete,
    ("assembly",          "update-magnet"):   cmd_assembly_update_magnet,
    ("assembly",          "decommission"):    cmd_assembly_decommission,
    # deprecated alias — keep for one release cycle, then remove
    ("site",              "add"):             cmd_assembly_add,
    ("site",              "view"):            cmd_assembly_view,
    ("site",              "delete"):          cmd_assembly_delete,
    ("site",              "update-magnet"):   cmd_assembly_update_magnet,
}
