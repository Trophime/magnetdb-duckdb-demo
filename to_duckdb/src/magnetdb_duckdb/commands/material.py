"""Command ``material``."""

import sys
from pathlib import Path

import duckdb

from magnetdb_duckdb.commands.args import _db_arg, _input_dir_arg
from magnetdb_duckdb.crud import (
    delete_material,
    insert_material,
    load_json,
    update_material_from_json,
    view_material,
    view_materials,
)
from magnetdb_duckdb.schema import ensure_schema


def cmd_material_add(args) -> None:
    json_path = Path(args.json_file)
    if args.input_dir:
        json_path = Path(args.input_dir) / json_path
    if not json_path.exists():
        print(f"Error: '{json_path}' not found.")
        sys.exit(1)
    data = load_json(json_path)
    if args.dry_run:
        print(f"[DRY RUN] would insert material '{data.get('name', '?')}'  nuance={data.get('nuance', '?')}")
        return
    db_path = Path(args.db)
    if not db_path.exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    with duckdb.connect(str(db_path)) as con:
        ensure_schema(con)
        insert_material(con, data)


def cmd_material_view(args) -> None:
    db_path = Path(args.db)
    if not db_path.exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    with duckdb.connect(str(db_path), read_only=True) as con:
        if args.name:
            view_material(con, args.name)
        else:
            view_materials(con, nuance_filter=args.nuance)


def cmd_material_delete(args) -> None:
    db_path = Path(args.db)
    if not db_path.exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    with duckdb.connect(str(db_path)) as con:
        delete_material(con, args.name)


def cmd_material_update(args) -> None:
    json_path = Path(args.json_file)
    if args.input_dir:
        json_path = Path(args.input_dir) / json_path
    if not json_path.exists():
        print(f"Error: '{json_path}' not found.")
        sys.exit(1)
    db_path = Path(args.db)
    if not db_path.exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    with duckdb.connect(str(db_path), read_only=args.dry_run) as con:
        try:
            update_material_from_json(con, load_json(json_path), dry_run=args.dry_run)
        except ValueError as exc:
            print(f"Error: {exc}")
            sys.exit(1)


def add_parsers(entity) -> None:
    """Add the parser of ``material``.

    Parameters
    ----------
    entity : argparse._SubParsersAction
        Subparsers of the ``magnetdb`` command.

    Returns
    -------
    None
    """
    mat_p = entity.add_parser("material", help="Manage materials.")
    mat_sub = mat_p.add_subparsers(dest="action", required=True,
                                   metavar="{add,view,delete,update}")

    ma_add = mat_sub.add_parser("add", help="Add a material from a JSON file.")
    ma_add.add_argument("json_file", help="Path to the material JSON file (or bare name with --input-dir)")
    _db_arg(ma_add)
    _input_dir_arg(ma_add)
    ma_add.add_argument("--dry-run", action="store_true",
                        help="Validate and preview without writing")

    ma_view = mat_sub.add_parser("view", help="List all materials or show one.")
    ma_view.add_argument("name", nargs="?", default=None,
                         help="Material name (omit to list all)")
    ma_view.add_argument("--nuance", default=None,
                         help="Filter list by nuance (ignored when <name> is given)")
    _db_arg(ma_view)

    ma_del = mat_sub.add_parser("delete", help="Delete a material (fails if referenced by a part).")
    ma_del.add_argument("name", help="Material name")
    _db_arg(ma_del)

    ma_upd = mat_sub.add_parser(
        "update",
        help="Correct a material's properties from a JSON file (same format as 'add'). "
             "Only keys present in the JSON are considered; a changed property marks "
             "the hoop-stress results of every assembly using the material stale.",
    )
    ma_upd.add_argument("json_file", help="Path to the material JSON file (or bare name with --input-dir)")
    _db_arg(ma_upd)
    _input_dir_arg(ma_upd)
    ma_upd.add_argument("--dry-run", action="store_true",
                        help="Report what would change, and what would become stale, without writing")


# (entity, action) -> handler
COMMANDS = {
    ("material",          "add"):             cmd_material_add,
    ("material",          "view"):            cmd_material_view,
    ("material",          "delete"):          cmd_material_delete,
    ("material",          "update"):          cmd_material_update,
}
