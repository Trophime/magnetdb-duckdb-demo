"""Commands ``list``, ``check`` and ``db``."""

import sys
from pathlib import Path

import duckdb

from magnetdb_duckdb.checks import print_check_report, run_checks
from magnetdb_duckdb.commands.args import _db_arg
from magnetdb_duckdb.crud import _log_operation, list_objects
from magnetdb_duckdb.schema import ensure_schema


def cmd_list(args) -> None:
    db_path = Path(args.db)
    if not db_path.exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    with duckdb.connect(str(db_path), read_only=True) as con:
        objects = list_objects(con)
    for entity, names in objects.items():
        print(f"{entity} ({len(names)}):")
        if names:
            for name in names:
                print(f"  {name}")
        else:
            print("  (none)")


def cmd_check(args) -> None:
    db_path = Path(args.db)
    if not db_path.exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    with duckdb.connect(str(db_path), read_only=not args.fix) as con:
        if args.fix:
            ensure_schema(con)
        try:
            results = run_checks(con, entity=args.check_entity, name=args.name, fix=args.fix)
        except ValueError as exc:
            print(f"Error: {exc}")
            sys.exit(1)
    ok = print_check_report(results)
    if not ok:
        sys.exit(1)


def cmd_db_create(args) -> None:
    db_path = Path(args.db)
    if db_path.exists():
        print(f"Database '{db_path}' already exists.")
        sys.exit(1)
    with duckdb.connect(str(db_path)) as con:
        ensure_schema(con)
        _log_operation(con, "create", "database", db_path.name)
    print(f"Created database '{db_path}'.")


def cmd_db_delete(args) -> None:
    db_path = Path(args.db)
    if not db_path.exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    if not args.yes:
        answer = input(f"Delete '{db_path}'? [y/N] ").strip().lower()
        if answer not in ("y", "yes"):
            print("Aborted.")
            return
    db_path.unlink()
    wal = db_path.with_suffix(".duckdb.wal")
    if wal.exists():
        wal.unlink()
    print(f"Deleted '{db_path}'.")


def cmd_db_drop_table(args) -> None:
    db_path = Path(args.db)
    if not db_path.exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)

    with duckdb.connect(str(db_path), read_only=args.dry_run) as con:
        existing = {r[0] for r in con.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main'"
        ).fetchall()}

        to_drop = []
        for table in args.table:
            if table not in existing:
                print(f"[SKIP] '{table}' does not exist.")
                continue
            count = con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            to_drop.append((table, count))

        if not to_drop:
            print("Nothing to drop.")
            return

        if not args.force and any(table == "operation_log" for table, _ in to_drop):
            print("Error: dropping 'operation_log' deletes the audit trail; "
                  "pass --force to drop it anyway.")
            sys.exit(1)

        if args.dry_run:
            for table, count in to_drop:
                print(f"[DRY RUN] would drop '{table}' ({count} row(s))")
            return

        if not args.yes:
            names = ", ".join(t for t, _ in to_drop)
            answer = input(f"Drop table(s) {names} from '{db_path}'? [y/N] ").strip().lower()
            if answer not in ("y", "yes"):
                print("Aborted.")
                return

        for table, count in to_drop:
            con.begin()
            con.execute(f"DROP TABLE {table}")
            if table == "operation_log":
                print("[WARN] 'operation_log' dropped: the audit trail is gone and "
                      "this drop is not logged.")
            else:
                _log_operation(con, "drop_table", table, table, details={"rows": count})
            con.commit()
            print(f"Dropped '{table}' ({count} row(s)).")


def add_parsers(entity) -> None:
    """Add the parsers of ``list``, ``check`` and ``db``.

    Parameters
    ----------
    entity : argparse._SubParsersAction
        Subparsers of the ``magnetdb`` command.

    Returns
    -------
    None
    """
    # ── list ─────────────────────────────────────────────────────────────────
    list_p = entity.add_parser("list", help="List all objects (materials, magnets, assemblies, housings).")
    _db_arg(list_p)

    # ── check ────────────────────────────────────────────────────────────────
    check_p = entity.add_parser(
        "check",
        help="Validate database contents (parts' geometry_data, magnet geometry "
             "rebuilt from parts, magnet type consistency, "
             "experiment/operationaldata file existence).",
    )
    _db_arg(check_p)
    check_p.add_argument(
        "--entity", dest="check_entity", default="all",
        choices=["all", "part", "magnet", "assembly", "experiment", "operationaldata", "dates"],
        help="Restrict the check to one entity type (default: all). "
             "'dates' lists rows with a missing or unparseable date, with "
             "a hint on how to set it; it is not part of 'all'.",
    )
    check_p.add_argument(
        "--name", default=None,
        help="Restrict the check to one object (requires --entity other than 'all')",
    )
    check_p.add_argument(
        "--fix", action="store_true",
        help="For parts: load missing geometry_data from the part's geometry "
             "file. For magnets: refresh the stored geometry_problem (the "
             "outcome of rebuilding the geometry from the parts); "
             "magnets.geometry_data is never written. "
             "No effect on 'dates' (report-only).",
    )

    # ── db ───────────────────────────────────────────────────────────────────
    db_p = entity.add_parser("db", help="Manage the DuckDB database file.")
    db_sub = db_p.add_subparsers(dest="action", required=True,
                                 metavar="{create,delete,drop-table}")

    db_create = db_sub.add_parser("create", help="Create a new database and initialise the schema.")
    _db_arg(db_create)

    db_del = db_sub.add_parser("delete", help="Delete the database file.")
    _db_arg(db_del)
    db_del.add_argument("--yes", "-y", action="store_true",
                        help="Skip confirmation prompt")

    db_drop = db_sub.add_parser("drop-table", help="Drop one or more tables from the database.")
    _db_arg(db_drop)
    db_drop.add_argument("--table", nargs="+", required=True, metavar="TABLE",
                         help="Table name(s) to drop.")
    db_drop.add_argument("--yes", "-y", action="store_true",
                         help="Skip confirmation prompt")
    db_drop.add_argument("--dry-run", action="store_true",
                         help="Show what would be dropped without writing anything.")
    db_drop.add_argument("--force", action="store_true",
                         help="Allow dropping 'operation_log' (the audit trail; its drop "
                              "cannot be logged).")


# (entity, action) -> handler
COMMANDS = {
    ("list",              None):              cmd_list,
    ("check",             None):              cmd_check,
    ("db",                "create"):          cmd_db_create,
    ("db",                "delete"):          cmd_db_delete,
    ("db",                "drop-table"):      cmd_db_drop_table,
}
