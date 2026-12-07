"""Commands ``experiments``, ``operationaldata``, ``log`` and ``overview-records``."""

import argparse
import sys
from pathlib import Path

import duckdb

from magnetdb_duckdb.commands.args import _db_arg, _time_range_args
from magnetdb_duckdb.crud import (
    view_experiments,
    view_operation_log,
    view_operationaldata,
    view_overview_records,
)
from magnetdb_duckdb.populate import ALL_POPULATE_TYPES


def cmd_experiments_view(args) -> None:
    db_path = Path(args.db)
    if not db_path.exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    with duckdb.connect(str(db_path), read_only=True) as con:
        view_experiments(
            con,
            assembly_name=args.assembly,
            magnet_name=args.magnet,
            part_name=args.part,
            from_ts=args.date_from,
            to_ts=args.date_to,
        )


def cmd_operationaldata_view(args) -> None:
    db_path = Path(args.db)
    if not db_path.exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    with duckdb.connect(str(db_path), read_only=True) as con:
        view_operationaldata(
            con,
            assembly_name=args.assembly,
            type_filter=args.type,
            magnet_name=args.magnet,
            part_name=args.part,
            from_ts=args.date_from,
            to_ts=args.date_to,
        )


def cmd_log_view(args) -> None:
    db_path = Path(args.db)
    if not db_path.exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    with duckdb.connect(str(db_path), read_only=True) as con:
        view_operation_log(
            con,
            table_filter=args.table,
            operation_filter=args.operation,
            record_name_filter=args.record,
            status_filter=args.status,
            from_ts=args.date_from,
            to_ts=args.date_to,
            limit=args.limit,
        )


def cmd_overview_records_view(args) -> None:
    db_path = Path(args.db)
    if not db_path.exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    with duckdb.connect(str(db_path), read_only=True) as con:
        view_overview_records(
            con,
            assembly_name=args.assembly,
            show_signatures=args.signatures,
            magnet_name=args.magnet,
            part_name=args.part,
            from_ts=args.date_from,
            to_ts=args.date_to,
        )


def add_parsers(entity) -> None:
    """Add the parsers of ``experiments``, ``operationaldata``, ``log`` and ``overview-records``.

    Parameters
    ----------
    entity : argparse._SubParsersAction
        Subparsers of the ``magnetdb`` command.

    Returns
    -------
    None
    """
    # ── experiments ───────────────────────────────────────────────────────────
    exp_p = entity.add_parser("experiments", help="View experiment records.")
    exp_sub = exp_p.add_subparsers(dest="action", required=True,
                                   metavar="{view}")

    e_view = exp_sub.add_parser("view", help="List experiments, optionally filtered.")
    e_view.add_argument("--assembly", default=None, metavar="ASSEMBLY",
                        help="Filter by assembly name")
    e_view.add_argument(
        "--site", dest="assembly", help=argparse.SUPPRESS
    )  # deprecated alias — keep for one release cycle, then remove
    e_view.add_argument("--magnet", default=None, metavar="MAGNET",
                        help="Filter by magnet name (shows all assemblies that used this magnet)")
    e_view.add_argument("--part", default=None, metavar="PART",
                        help="Filter by part name (shows all assemblies that used this part)")
    _time_range_args(e_view)
    _db_arg(e_view)

    # ── operationaldata ───────────────────────────────────────────────────────
    opdata_p = entity.add_parser("operationaldata", help="View operationaldata records.")
    opdata_sub = opdata_p.add_subparsers(dest="action", required=True,
                                         metavar="{view}")

    o_view = opdata_sub.add_parser(
        "view", help="List operationaldata records, optionally filtered."
    )
    o_view.add_argument("--assembly", default=None, metavar="ASSEMBLY",
                        help="Filter by assembly name")
    o_view.add_argument(
        "--site", dest="assembly", help=argparse.SUPPRESS
    )  # deprecated alias — keep for one release cycle, then remove
    o_view.add_argument(
        "--type", default=None, choices=ALL_POPULATE_TYPES, metavar="TYPE",
        help=f"Filter by file type ({', '.join(ALL_POPULATE_TYPES)})",
    )
    o_view.add_argument("--magnet", default=None, metavar="MAGNET",
                        help="Filter by magnet name (shows all assemblies that used this magnet)")
    o_view.add_argument("--part", default=None, metavar="PART",
                        help="Filter by part name (shows all assemblies that used this part)")
    _time_range_args(o_view)
    _db_arg(o_view)

    # ── log ──────────────────────────────────────────────────────────────────
    log_p = entity.add_parser("log", help="View the operation audit log.")
    log_sub = log_p.add_subparsers(dest="action", required=True,
                                   metavar="{view}")

    l_view = log_sub.add_parser(
        "view", help="List operation_log rows, optionally filtered."
    )
    l_view.add_argument("--table", default=None, metavar="TABLE",
                        help="Filter by table name")
    l_view.add_argument("--operation", default=None, metavar="OP",
                        help="Filter by operation (e.g. insert, delete, update_status)")
    l_view.add_argument("--record", default=None, metavar="NAME",
                        help="Filter by record name")
    l_view.add_argument("--status", default=None, choices=["ok", "error"],
                        help="Filter by status")
    _time_range_args(l_view)
    l_view.add_argument("--limit", type=int, default=None, metavar="N",
                        help="Limit to the N most recent rows")
    _db_arg(l_view)

    # ── overview-records ──────────────────────────────────────────────────────
    ovr_p = entity.add_parser("overview-records", help="View overview_records.")
    ovr_sub = ovr_p.add_subparsers(dest="action", required=True,
                                   metavar="{view}")

    ov_view = ovr_sub.add_parser(
        "view", help="List overview_records, optionally filtered."
    )
    ov_view.add_argument("--assembly", default=None, metavar="ASSEMBLY",
                         help="Filter by assembly name")
    ov_view.add_argument(
        "--site", dest="assembly", help=argparse.SUPPRESS
    )  # deprecated alias — keep for one release cycle, then remove
    ov_view.add_argument("--magnet", default=None, metavar="MAGNET",
                         help="Filter by magnet name (shows all assemblies that used this magnet)")
    ov_view.add_argument("--part", default=None, metavar="PART",
                         help="Filter by part name (shows all assemblies that used this part)")
    _time_range_args(ov_view)
    ov_view.add_argument("--signatures", action="store_true",
                         help="Include per-record signature and sync details")
    _db_arg(ov_view)


# (entity, action) -> handler
COMMANDS = {
    ("experiments",       "view"):            cmd_experiments_view,
    ("operationaldata",   "view"):            cmd_operationaldata_view,
    ("log",                "view"):           cmd_log_view,
    ("overview-records",  "view"):            cmd_overview_records_view,
}
