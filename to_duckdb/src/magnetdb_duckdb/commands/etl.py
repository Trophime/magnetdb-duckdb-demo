"""Command ``etl``: Pupitre ETL spec per assembly and housing version."""

import json
from datetime import datetime
from pathlib import Path

import duckdb

from magnetdb_duckdb.commands.args import _db_arg, _existing_db
from magnetdb_duckdb.schema import ensure_schema


def _etl_time(con, args):
    """Return the time selecting the spec: --at (no offset = Europe/Paris), --version, or default."""
    from magnetdb_duckdb.etl_spec import spec_time
    from magnetdb_duckdb.file_context import PUPITRE_TZ

    if args.at:
        when = datetime.fromisoformat(args.at)
        return when if when.utcoffset() is not None else when.replace(tzinfo=PUPITRE_TZ)
    return spec_time(con, args.assembly, args.version)


def cmd_etl_set_magnet(args) -> None:
    from magnetdb_duckdb.etl_spec import set_magnet_wiring

    wiring = json.loads(Path(args.wiring_json).read_text(encoding="utf-8"))
    with duckdb.connect(str(_existing_db(args))) as con:
        set_magnet_wiring(con, args.assembly, args.magnet, args.housing_version, wiring)
    print(f"  + pupitre_etl_magnet  {args.assembly} / {args.magnet} / {args.housing_version}")


def cmd_etl_show(args) -> None:
    from magnetdb_duckdb.etl_spec import build_pupitre_etl_spec

    with duckdb.connect(str(_existing_db(args)), read_only=True) as con:
        spec = build_pupitre_etl_spec(con, args.assembly, _etl_time(con, args))
    print(json.dumps(spec, indent=2, ensure_ascii=False))


def cmd_etl_export(args) -> None:
    from magnetdb_duckdb.etl_spec import export_pupitre_etl_spec

    with duckdb.connect(str(_existing_db(args)), read_only=True) as con:
        at = _etl_time(con, args) if args.at else None
        paths = export_pupitre_etl_spec(
            con, args.assembly, args.output_dir, version=args.version, at=at
        )
    for path in paths:
        print(f"  Wrote {path}")


def _checks_counts(counts: dict) -> str:
    return f"{counts['tags']} tags, {counts['rules']} rules, {counts['wirings']} wirings"


def cmd_etl_import(args) -> None:
    from magnetdb_duckdb.etl_spec import import_pupitre_checks

    checks = json.loads(Path(args.file).read_text(encoding="utf-8"))
    with duckdb.connect(str(_existing_db(args))) as con:
        ensure_schema(con)
        counts = import_pupitre_checks(con, checks, source=str(args.file), dry_run=args.dry_run)
    verb = "Would import" if args.dry_run else "Imported"
    print(f"  {verb} {_checks_counts(counts)} from {args.file}")


def cmd_etl_dump(args) -> None:
    from magnetdb_duckdb.etl_spec import dump_pupitre_checks

    with duckdb.connect(str(_existing_db(args)), read_only=True) as con:
        checks = dump_pupitre_checks(con)
    path = Path(args.file)
    path.write_text(json.dumps(checks, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    counts = {section: len(checks[section]) for section in ("tags", "rules", "wirings")}
    print(f"  Wrote {path} ({_checks_counts(counts)})")


def add_parsers(entity) -> None:
    """Add the parser of ``etl``.

    Parameters
    ----------
    entity : argparse._SubParsersAction
        Subparsers of the ``magnetdb`` command.

    Returns
    -------
    None
    """
    etl_p = entity.add_parser(
        "etl", help="Pupitre ETL spec per assembly and housing version.")
    etl_sub = etl_p.add_subparsers(dest="action", required=True,
                                   metavar="{set-magnet,show,export,import,dump}")

    etl_set = etl_sub.add_parser(
        "set-magnet", help="Insert or replace the wiring of a magnet for one housing version.")
    etl_set.add_argument("assembly", help="Assembly name")
    etl_set.add_argument("magnet", help="Magnet of the assembly")
    etl_set.add_argument("housing_version", help="Housing version, e.g. M8-260305")
    etl_set.add_argument(
        "wiring_json",
        help='JSON file: {"channels", "remove", "add"}; checks are rules (rule add)')
    _db_arg(etl_set)

    for action, help_text in (
        ("show", "Print the spec of an assembly (default: version in force now or at its end)."),
        ("export", "Write <assembly>.<version>.pupitre-etl.json (default: one file per version)."),
    ):
        etl_x = etl_sub.add_parser(action, help=help_text)
        etl_x.add_argument("assembly", help="Assembly name")
        sel = etl_x.add_mutually_exclusive_group()
        sel.add_argument("--version", default=None, help="Housing version")
        sel.add_argument("--at", default=None,
                         help="ISO 8601 time (no offset = Europe/Paris time)")
        if action == "export":
            etl_x.add_argument("-o", "--output-dir", dest="output_dir", default=".",
                               help="Destination directory (default: .)")
        _db_arg(etl_x)

    etl_imp = etl_sub.add_parser(
        "import",
        help="Add or replace tags, rules and magnet wirings from a pupitre checks file "
             "(all or nothing; rows absent from the file are kept).")
    etl_imp.add_argument("file", help="pupitre_checks.json, as written by etl dump")
    etl_imp.add_argument("--dry-run", action="store_true",
                         help="Validate the file, write nothing")
    _db_arg(etl_imp)

    etl_dump = etl_sub.add_parser(
        "dump", help="Write the tags, rules and magnet wirings to a pupitre checks file.")
    etl_dump.add_argument("file", help="Output JSON file (overwritten)")
    _db_arg(etl_dump)


# (entity, action) -> handler
COMMANDS = {
    ("etl",               "set-magnet"):      cmd_etl_set_magnet,
    ("etl",               "show"):            cmd_etl_show,
    ("etl",               "export"):          cmd_etl_export,
    ("etl",               "import"):          cmd_etl_import,
    ("etl",               "dump"):            cmd_etl_dump,
}
