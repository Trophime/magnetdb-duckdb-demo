"""Command ``housing``."""

import sys
from datetime import datetime
from pathlib import Path

import duckdb

from magnetdb_duckdb.commands.args import _db_arg, _existing_db
from magnetdb_duckdb.crud import view_housing_config, view_housing_configs
from magnetdb_duckdb.schema import ensure_schema


def cmd_housing_view(args) -> None:
    db_path = Path(args.db)
    if not db_path.exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    at = None
    if args.at:
        from magnetdb_duckdb.file_context import PUPITRE_TZ

        at = datetime.fromisoformat(args.at)
        if at.utcoffset() is None:
            at = at.replace(tzinfo=PUPITRE_TZ)
    with duckdb.connect(str(db_path), read_only=True) as con:
        if args.name:
            view_housing_config(con, args.name, at=at)
        else:
            view_housing_configs(con)


def cmd_housing_sync(args) -> None:
    from magnetdb_duckdb.crud import sync_housing_config_from_magnetrun

    with duckdb.connect(str(_existing_db(args)), read_only=args.dry_run) as con:
        if not args.dry_run:
            ensure_schema(con)  # creates housing_config_versions on older databases
        result = sync_housing_config_from_magnetrun(con, args.name, dry_run=args.dry_run)
    prefix = "Dry run — would add" if args.dry_run else "Added"
    print(
        f"\n{prefix} {len(result['housings_added'])} housing(s), "
        f"{len(result['versions_added'])} version(s); "
        f"{len(result['versions_differing'])} difference(s) reported"
    )


def add_parsers(entity) -> None:
    """Add the parser of ``housing``.

    Parameters
    ----------
    entity : argparse._SubParsersAction
        Subparsers of the ``magnetdb`` command.

    Returns
    -------
    None
    """
    housing_p = entity.add_parser("housing", help="View housing configurations.")
    housing_sub = housing_p.add_subparsers(dest="action", required=True,
                                           metavar="{view,sync}")

    h_view = housing_sub.add_parser("view", help="List all housings or show one (with its versions).")
    h_view.add_argument("name", nargs="?", default=None,
                        help="Housing name (omit to list all)")
    h_view.add_argument("--at", default=None,
                        help="Mark the version in force at this ISO 8601 time "
                             "(no offset = Europe/Paris time; default: now)")
    _db_arg(h_view)

    h_sync = housing_sub.add_parser(
        "sync",
        help="Add missing housings and versions from the bundled python_magnetrun JSON; "
             "report differing versions without changing them.")
    h_sync.add_argument("name", nargs="?", default=None,
                        help="Housing name (omit for all bundled housings)")
    h_sync.add_argument("--dry-run", dest="dry_run", action="store_true",
                        help="Only report what would change")
    _db_arg(h_sync)


# (entity, action) -> handler
COMMANDS = {
    ("housing",           "view"):            cmd_housing_view,
    ("housing",           "sync"):            cmd_housing_sync,
}
