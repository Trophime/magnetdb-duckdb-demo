"""
magnetdb.py
===========
Unified CLI entry point for the student MagnetDB DuckDB.

    python magnetdb.py list                  [--db ...]

    python magnetdb.py check [--db ...] [--entity part|magnet|assembly|experiment|operationaldata|dates|all]
                             [--name NAME] [--fix]

    python magnetdb.py db create            [--db ...]
    python magnetdb.py db delete            [--db ...] [--yes]
    python magnetdb.py db drop-table        --table TABLE [TABLE ...] [--db ...] [--yes] [--dry-run]

    python magnetdb.py material add <json_file> [--db ...] [--input-dir ...] [--dry-run]
    python magnetdb.py material view [<name>]   [--db ...] [--nuance NUANCE]
    python magnetdb.py material delete <name>   [--db ...]
    python magnetdb.py material update <json_file> [--db ...] [--input-dir ...] [--dry-run]

    python magnetdb.py part view [<name>]               [--db ...] [--type TYPE] [--status STATUS]
    python magnetdb.py part update <json_file>          [--db ...] [--dry-run]
    python magnetdb.py part update-status <name> --status STATUS
                                            [--db ...] [--description ...] [--changed-at ...] [--attachment KIND=PATH ...]

    python magnetdb.py magnet add <json_file> [--db ...] [--input-dir ...] [--part-dir ...] [--geometry ...] [--dry-run]
    python magnetdb.py magnet view [<name>]             [--db ...] [--type insert|bitters|supras] [--status STATUS]
    python magnetdb.py magnet check-geometry [<name>]   [--db ...]
    python magnetdb.py magnet update <json_file>        [--db ...] [--dry-run]
    python magnetdb.py magnet delete <name>             [--db ...]
    python magnetdb.py magnet update-status <name> --status STATUS [--dead-part PART ... | --dead-part ALL]
                                            [--retired-part PART ...]
                                            [--db ...] [--description ...] [--changed-at ...] [--attachment KIND=PATH ...]

    python magnetdb.py assembly add <json_file> [--db ...] [--input-dir ...] [--magnet-dir ...] [--dry-run]
    python magnetdb.py assembly view [<name>]   [--db ...] [--housing HOUSING] [--status STATUS]
    python magnetdb.py assembly update <json_file> [--db ...] [--dry-run]
    python magnetdb.py assembly delete <name>   [--db ...] [--yes]
    python magnetdb.py assembly update-magnet <assembly> <magnet> [--db ...] [--z-offset ...]
    python magnetdb.py assembly decommission <name> [--db ...] [--decommissioned-at ...]
                                            [--description ...] [--attachment KIND=PATH ...]

    python magnetdb.py housing view [<name>] [--at TIME]           [--db ...]
    python magnetdb.py housing sync [<name>] [--dry-run]           [--db ...]
    python magnetdb.py etl set-magnet <assembly> <magnet> <housing_version> <wiring.json> [--db ...]
    python magnetdb.py etl show <assembly> [--version V | --at TIME] [--db ...]
    python magnetdb.py etl export <assembly> [--version V | --at TIME] [-o DIR] [--db ...]
    python magnetdb.py etl import <pupitre_checks.json> [--dry-run] [--db ...]
    python magnetdb.py etl dump <pupitre_checks.json> [--db ...]
    python magnetdb.py tag add <category:name> --color '#rrggbb' [--severity N] [--description ...] [--db ...]
    python magnetdb.py tag update <category:name> [--color ...] [--severity N] [--description ...] [--db ...]
    python magnetdb.py tag remove <category:name> [--db ...]
    python magnetdb.py tag list [--db ...]
    python magnetdb.py rule add <name> --expr EXPR --stat max_abs|p99_abs|mean_abs --tol TOL
                                [--housing H | --assembly A [--magnet M]] [--version V]
                                [--unit U] [--tag TAG] [--description ...] [--db ...]
                                (no --housing / --assembly: global rule)
    python magnetdb.py rule remove <name> [--housing H | --assembly A [--magnet M]] [--version V] [--db ...]
    python magnetdb.py rule show [--housing H | --assembly A] [--db ...]
    python magnetdb.py experiments view [--assembly <assembly>] [--magnet <magnet>] [--part <part>]
                                        [--from DATETIME] [--to DATETIME] [--db ...]
    python magnetdb.py operationaldata view [--assembly <assembly>] [--type TYPE]
                                            [--magnet <magnet>] [--part <part>]
                                            [--from DATETIME] [--to DATETIME] [--db ...]
    python magnetdb.py log view [--table TABLE] [--operation OP] [--record NAME]
                                [--status ok|error] [--from DATETIME] [--to DATETIME]
                                [--limit N] [--db ...]
    python magnetdb.py overview-records view [--assembly <assembly>] [--magnet <magnet>] [--part <part>]
                                             [--from DATETIME] [--to DATETIME] [--signatures] [--db ...]

    python magnetdb.py populate operationaldata [--assembly ASSEMBLY ...] [--all] [--type ...] [--records-base ...] [--dry-run]
    python magnetdb.py populate operationaldata-metadata [--assembly ASSEMBLY ...] [--all] [--type ...] [--reprocess] [--dry-run]
    python magnetdb.py populate experiments     [--assembly ASSEMBLY ...] [--all] [--dry-run]
    python magnetdb.py populate overview-records [--assembly ASSEMBLY ...] [--all] [--reprocess] [--dry-run]
    python magnetdb.py populate overview-records-from-archive [--assembly ASSEMBLY ...] [--all] [--reprocess] [--dry-run]
    python magnetdb.py populate overview-records-from-json <json_file> [--assembly ASSEMBLY] [--db-tz ...] [--reprocess] [--dry-run] [--db ...]
    python magnetdb.py populate overview-records-from-operationaldata [--assembly ASSEMBLY ...] [--all] [--db-tz ...] [--reprocess] [--max-gap-seconds S] [--dry-run]

    python magnetdb.py hoop-stress compute  [--assembly ASSEMBLY ...] [--all] [--db ...] [--magnet-type H|B|S|all]
                                            [--bins 0,100,200,...] [--parquet-dir ...] [--geometries ...]
                                            [--reprocess] [--dry-run] [--use-mrun]
                                            [--records-base ...] [--srv-subdir ...]

    python magnetdb.py hoop-stress barchart <assembly> [--db ...] [--geometries ...] [--debug]
                                            [--i-h A] [--i-b A] [--i-s A]
    python magnetdb.py hoop-stress history  <assembly> [--db ...] [--geometries ...] [--debug]
                                            [--pupitre FILE ...] [--records-base DIR] [--srv-subdir DIR]
                                            [--use-mrun] [--check] [--magnet-type H|B|S|all]
    python magnetdb.py hoop-stress stats    <assembly> [--db ...] [--geometries ...] [--debug]
                                            [--pupitre FILE ...] [--records-base DIR] [--srv-subdir DIR]
                                            [--use-mrun] [--check] [--magnet-type H|B|S|all]
                                            [--output CSV]
    python magnetdb.py hoop-stress fatigue  <assembly> [--db ...] [--geometries ...] [--debug]
                                            [--pupitre FILE ...] [--records-base DIR] [--srv-subdir DIR]
                                            [--use-mrun] [--check] [--magnet-type H|B|S|all]
                                            [--bins N]
    python magnetdb.py hoop-stress part-history <part_name> [--db ...] [--parquet-dir ...]
"""

import argparse
import sys

from magnetdb_duckdb.commands import (
    assembly,
    database,
    etl,
    hoop_stress,
    housing,
    magnet,
    material,
    part,
    populate,
    records,
    rules,
)

# In the order of the help text
_MODULES = (
    database,
    material,
    part,
    magnet,
    assembly,
    housing,
    etl,
    rules,
    records,
    populate,
    hoop_stress,
)

_DISPATCH = {key: handler for module in _MODULES for key, handler in module.COMMANDS.items()}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="magnetdb",
        description="Manage a student MagnetDB DuckDB.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    entity = parser.add_subparsers(
        dest="entity", required=True,
        metavar="{list,check,db,material,part,magnet,assembly,housing,etl,tag,rule,experiments,operationaldata,log,overview-records,populate,hoop-stress}",
    )
    for module in _MODULES:
        module.add_parsers(entity)
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    action = getattr(args, "action", None)
    handler = _DISPATCH.get((args.entity, action))
    if handler is None:
        parser.print_help()
        sys.exit(1)
    handler(args)


if __name__ == "__main__":
    main()
