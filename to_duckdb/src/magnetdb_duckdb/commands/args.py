"""Options and small helpers shared by several commands."""

import argparse
import sys
from pathlib import Path

import duckdb

from magnetdb_duckdb.config import DEFAULT_DB


def _existing_db(args) -> Path:
    db_path = Path(args.db)
    if not db_path.exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    return db_path


def _resolve_assembly_names(args, db_path: str) -> list[str]:
    if getattr(args, "all", False):
        with duckdb.connect(db_path, read_only=True) as con:
            return [r[0] for r in con.execute("SELECT name FROM assemblies ORDER BY name").fetchall()]
    return list(args.assembly or [])


def _db_arg(p: argparse.ArgumentParser) -> None:
    p.add_argument("--db", default=DEFAULT_DB,
                   help=f"DuckDB file (default: {DEFAULT_DB})")


def _input_dir_arg(p: argparse.ArgumentParser) -> None:
    p.add_argument("--input-dir", dest="input_dir", default=None,
                   help="Directory to look up the JSON file in "
                        "(default: use the path given to json_file as-is)")


def _assemblies_arg(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--assembly", action="append", metavar="ASSEMBLY", dest="assembly",
        help="Assembly name to process (repeat for multiple assemblies). Use --all instead to process every assembly.",
    )
    p.add_argument(
        "--site", action="append", dest="assembly", help=argparse.SUPPRESS
    )  # deprecated alias — keep for one release cycle, then remove
    p.add_argument("--all", action="store_true",
                   help="Process all assemblies in the database.")


def _time_range_args(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--from", dest="date_from", default=None, metavar="DATETIME",
        help="Include only records at or after this date/time "
             "(YYYY-MM-DD or YYYY-MM-DD HH:MM:SS)",
    )
    p.add_argument(
        "--to", dest="date_to", default=None, metavar="DATETIME",
        help="Include only records at or before this date/time "
             "(YYYY-MM-DD or YYYY-MM-DD HH:MM:SS)",
    )


def _attachment_arg(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--attachment", action="append", metavar="KIND=PATH", dest="attachment",
        help="Attachment to log on this status_history event, as KIND=PATH "
             "(e.g. report=/path/to/incident.pdf). Repeatable.",
    )


def _parse_attachments(raw: list[str] | None) -> list[dict] | None:
    """Parse repeated --attachment KIND=PATH values into status_history's shape."""
    if not raw:
        return None
    attachments = []
    for item in raw:
        if "=" not in item:
            print(f"Error: --attachment must be KIND=PATH, got '{item}'.")
            sys.exit(1)
        kind, path = item.split("=", 1)
        attachments.append({"kind": kind, "path": path})
    return attachments
