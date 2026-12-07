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
import difflib
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
except ImportError:
    from backports.zoneinfo import ZoneInfo  # type: ignore[no-redef]

import duckdb

from magnetdb_duckdb.checks import print_check_report, run_checks
from magnetdb_duckdb.config import DEFAULT_DB
from magnetdb_duckdb.crud import (
    _log_operation,
    _resolve_source_path,
    build_overview_records_from_operationaldata,
    check_geometry_data,
    decommission_assembly,
    delete_assembly,
    delete_magnet,
    delete_material,
    infer_magnet_type,
    infer_overview_record_fields,
    insert_assembly,
    insert_assembly_magnets,
    insert_experiments,
    insert_magnet,
    insert_magnet_parts,
    insert_material,
    insert_overview_record,
    insert_overview_record_from_dict,
    insert_part,
    list_objects,
    load_json,
    merge_duplicate_pupitre_records,
    parse_timestamp,
    print_geometry_check,
    resolve_assembled_at,
    resolve_manufactured_at,
    resolve_overview_assembly,
    retired_magnet_errors,
    update_assembly_from_json,
    update_assembly_magnet,
    update_magnet_from_json,
    update_magnet_status,
    update_material_from_json,
    update_part_from_json,
    update_part_status,
    upsert_overview_record,
    view_assemblies,
    view_assembly,
    view_experiments,
    view_housing_config,
    view_housing_configs,
    view_magnet,
    view_magnets,
    view_material,
    view_materials,
    view_operation_log,
    view_operationaldata,
    view_overview_records,
    view_part,
    view_parts,
)
from magnetdb_duckdb.magnet_geometry import refresh_geometry_problem
from magnetdb_duckdb.populate import (
    _PBSURV as _DEFAULT_PBSURV,
)
from magnetdb_duckdb.populate import (
    _RECORDS_BASE as _DEFAULT_RECORDS_BASE,
)
from magnetdb_duckdb.populate import (
    _SRV_SUBDIR as _DEFAULT_SRV_SUBDIR,
)
from magnetdb_duckdb.populate import (
    ALL_POPULATE_TYPES,
    fill_operationaldata_metadata,
    load_pupitre_skip_list,
    split_skipped,
)
from magnetdb_duckdb.populate import (
    find_and_register_pupitre as _pupitre_find_and_register,
)
from magnetdb_duckdb.populate import (
    find_and_register_tdms as _tdms_find_and_register,
)
from magnetdb_duckdb.populate import (
    load_assembly as _load_assembly,
)
from magnetdb_duckdb.schema import COIL_TYPES, ensure_schema

# ---------------------------------------------------------------------------
# list handler
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# check handler
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# db handlers
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# material handlers
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# add_magnet / add_site  (migrated from deprecated/add_magnet.py and add_site.py)
# ---------------------------------------------------------------------------


def _resolve_parts(parts: list, part_dir: Path) -> list[dict]:
    """Return fully-resolved part dicts; string entries are loaded from <part_dir>/<name>.json."""
    resolved = []
    for entry in parts:
        if isinstance(entry, dict):
            resolved.append(entry)
            continue
        name = entry
        json_path = part_dir / f"{name}.json"
        if not json_path.exists():
            print(
                f"Error: part '{name}' is a name reference but '{json_path}' not found.\n"
                f"Place the part definition there or use --part-dir."
            )
            sys.exit(1)
        print(f"  ~ part '{name}' not inline — loading from {json_path.name} …")
        resolved.append(load_json(json_path))
    return resolved


def _validate_magnet(data: dict) -> list[str]:
    errors = []
    if not data.get("name"):
        errors.append("Missing top-level 'name'")
    else:
        try:
            resolve_assembled_at(data)
        except ValueError as exc:
            errors.append(str(exc))
    if not data.get("parts"):
        errors.append("'parts' list is empty or missing")
    for i, part in enumerate(data.get("parts", [])):
        if isinstance(part, str):
            errors.append(f"Part[{i}] '{part}' is an unresolved name reference")
            continue
        if not part.get("name"):
            errors.append(f"Part[{i}] is missing 'name'")
        else:
            try:
                resolve_manufactured_at(part)
            except ValueError as exc:
                errors.append(str(exc))
        if not part.get("type"):
            errors.append(f"Part '{part.get('name', i)}' is missing 'type'")
        if not part.get("material") or not part["material"].get("name"):
            errors.append(f"Part '{part.get('name', i)}' is missing 'material.name'")
        part_status = part.get("status")
        if part_status and part_status != "in_stock":
            errors.append(
                f"Part '{part.get('name', i)}' has status '{part_status}', not "
                "'in_stock' — cannot be linked to a new magnet via JSON import."
            )
    return errors


def _add_magnet(
    data: dict,
    db_path,
    dry_run: bool = False,
    part_dir=None,
    geometry_path=None,
    known_statuses=None,
    con=None,
) -> None:
    """Validate a magnet JSON and load it with its parts, all or nothing.

    *known_statuses* goes to :func:`~crud.insert_magnet_parts`. With *con*
    (an open connection inside the caller's transaction) the writes use it
    and the caller commits or rolls back; otherwise a failed load writes
    nothing, logs the error and exits 1.
    """
    # db_path is created by DuckDB if absent — intentional: `magnet add` bootstraps the DB.
    # `_add_assembly` requires the file to exist because an assembly depends on prior magnet records.
    db_path = Path(db_path)
    part_dir = Path(part_dir) if part_dir else Path(".")

    if geometry_path:
        data = {**data, "geometry": str(geometry_path)}

    if data.get("name", "").endswith(".json"):
        data = {**data, "name": data["name"][:-5]}

    raw_parts = data.get("parts") or []
    if any(isinstance(p, str) for p in raw_parts):
        data = {**data, "parts": _resolve_parts(raw_parts, part_dir)}

    errors = _validate_magnet(data)
    if errors:
        print("Validation errors:")
        for e in errors:
            print(f"  • {e}")
        sys.exit(1)

    parts = data["parts"]
    try:
        magnet_type = infer_magnet_type(parts)
    except ValueError as exc:
        print(f"Validation errors:\n  • {exc}")
        sys.exit(1)

    if con is not None or db_path.exists():
        if con is not None:
            conflicts = _magnet_conflicts(con, data)
        else:
            with duckdb.connect(str(db_path), read_only=True) as chk:
                conflicts = _magnet_conflicts(chk, data)
        if conflicts:
            print(f"Magnet '{data['name']}' already exists with different content:")
            for c in conflicts:
                print(f"  • {c}")
            print("Nothing written. Re-adding only accepts identical content.")
            sys.exit(1)
        if con is not None:
            part_conflicts = _part_conflicts(con, parts)
        else:
            with duckdb.connect(str(db_path), read_only=True) as chk:
                part_conflicts = _part_conflicts(chk, parts)
        if part_conflicts:
            print(f"Magnet '{data['name']}' reuses part IDs that exist with another design office reference:")
            for c in part_conflicts:
                print(f"  • {c}")
            print("Nothing written.")
            sys.exit(1)

    if dry_run:
        coil_parts = [p for p in parts if p.get("type") in COIL_TYPES]
        mats = {p["material"]["name"] for p in parts if p.get("material")}
        print("[dry-run] Validation passed. Would insert:")
        print(f"  magnet   : {data['name']}  [{magnet_type}]  {data.get('status', '')}")
        print(f"  parts    : {len(parts)}  ({len(coil_parts)} coil channel(s))")
        print(f"  materials: {len(mats)}")
        return

    if con is not None:
        _write_magnet(con, data, parts, magnet_type, known_statuses, db_path.name)
        return

    with duckdb.connect(str(db_path)) as con:
        ensure_schema(con)
        _all_or_nothing(con, "magnets", data["name"],
                        lambda: _write_magnet(con, data, parts, magnet_type, known_statuses, db_path.name))

    print("\nDone.")


def _write_magnet(con, data: dict, parts: list, magnet_type: str, known_statuses, db_name: str) -> None:
    """Insert a validated magnet's materials, parts, row and part links on *con*."""
    print(f"\nAdding magnet '{data['name']}' to {db_name} …\n")

    seen_materials: set[str] = set()
    for part in parts:
        mat = part.get("material", {})
        mat_name = mat.get("name")
        if mat_name and mat_name not in seen_materials:
            insert_material(con, mat)
            seen_materials.add(mat_name)

    print()
    for part in parts:
        insert_part(con, part)

    print()
    insert_magnet(con, data, magnet_type)

    print()
    insert_magnet_parts(con, data["name"], parts, known_statuses=known_statuses)

    problem = refresh_geometry_problem(con, data["name"])
    if problem:
        print(f"  [WARN] magnet    {data['name']}: geometry cannot be rebuilt from parts: {problem}")


def _all_or_nothing(con, table: str, record_name: str, write) -> None:
    """Run *write* in one transaction; on an error roll back, log it, print it and exit 1."""
    con.begin()
    try:
        write()
    except Exception as exc:
        con.rollback()
        _log_operation(con, "insert", table, record_name, status="error", details={"error": str(exc)})
        print(f"Error: {exc}\nNothing written for '{record_name}'.")
        sys.exit(1)
    except BaseException:  # sys.exit from a validation step inside *write*
        con.rollback()
        raise
    con.commit()


def _magnet_name(entry) -> str:
    return entry if isinstance(entry, str) else entry["name"]


def _validate_assembly(data: dict) -> list[str]:
    errors = []
    if not data.get("name"):
        errors.append("Missing 'name'")
    if not data.get("magnets"):
        errors.append("'magnets' list is empty or missing")
    return errors


def _magnet_conflicts(con, data: dict) -> list[str]:
    """Differences between *data*'s part list and the existing DB magnet ([] if none or absent).

    Parts are compared by name and order (``magnet_parts.rank``): re-adding a
    magnet must not silently link new parts, which would shift the coil →
    part mappings of the stored results.
    """
    name = data["name"]
    if con.execute("SELECT 1 FROM magnets WHERE name = ?", [name]).fetchone() is None:
        return []
    db_parts = [
        r[0] for r in con.execute(
            "SELECT part_name FROM magnet_parts WHERE magnet_name = ? ORDER BY rank", [name]
        ).fetchall()
    ]
    json_parts = [p["name"] if isinstance(p, dict) else p for p in data.get("parts", [])]
    if json_parts == db_parts:
        return []
    conflicts = []
    if set(json_parts) - set(db_parts):
        conflicts.append(f"parts in JSON but not linked in DB: {sorted(set(json_parts) - set(db_parts))}")
    if set(db_parts) - set(json_parts):
        conflicts.append(f"parts linked in DB but not in JSON: {sorted(set(db_parts) - set(json_parts))}")
    if not conflicts:
        conflicts.append(f"part order: JSON={json_parts} DB={db_parts}")
    return conflicts


def _part_conflicts(con, parts: list) -> list[str]:
    """Parts of *parts* that exist in the DB under a different, non-empty ``design_office_reference``."""
    conflicts = []
    for part in parts:
        json_ref = part.get("design_office_reference")
        if not json_ref:
            continue
        row = con.execute(
            "SELECT design_office_reference FROM parts WHERE name = ?", [part["name"]]
        ).fetchone()
        if row and row[0] and row[0] != json_ref:
            conflicts.append(f"part '{part['name']}': JSON={json_ref!r} DB={row[0]!r}")
    return conflicts


def _assembly_conflicts(con, data: dict) -> list[str]:
    """Differences between *data* and the existing DB assembly of the same name ([] if none or absent)."""
    name = data["name"]
    row = con.execute(
        "SELECT housing, commissioned_at, decommissioned_at FROM assemblies WHERE name = ?",
        [name],
    ).fetchone()
    if row is None:
        return []
    db_housing, db_commissioned, db_decommissioned = row
    conflicts = []

    json_magnets = {_magnet_name(e) for e in data.get("magnets", [])}
    db_magnets = {
        r[0]
        for r in con.execute(
            "SELECT magnet_name FROM assembly_magnets WHERE assembly_name = ?", [name]
        ).fetchall()
    }
    if json_magnets - db_magnets:
        conflicts.append(f"magnets in JSON but not linked in DB: {sorted(json_magnets - db_magnets)}")
    if db_magnets - json_magnets:
        conflicts.append(f"magnets linked in DB but not in JSON: {sorted(db_magnets - json_magnets)}")

    json_housing = data.get("housing") or None
    if json_housing != db_housing:
        conflicts.append(f"housing: JSON={json_housing!r} DB={db_housing!r}")

    # Dates are compared only when the JSON gives one: an open JSON assembly may
    # legitimately have been auto-closed in the DB by a later assembly.
    for field, db_value in (("commissioned_at", db_commissioned), ("decommissioned_at", db_decommissioned)):
        json_value = parse_timestamp(data.get(field))
        if json_value is None:
            continue
        json_ts = con.execute("SELECT CAST(? AS TIMESTAMP)", [json_value]).fetchone()[0]
        if json_ts != db_value:
            conflicts.append(f"{field}: JSON={json_ts} DB={db_value}")
    return conflicts


def _ensure_magnets(
    magnet_entries: list, db_path: Path, magnet_dir: Path, dry_run: bool = False, known_statuses=None, con=None
) -> list[str]:
    """Auto-load magnets absent from the DB (with *known_statuses*, on *con* if given); returns error strings."""
    names = [_magnet_name(e) for e in magnet_entries]
    if not names:
        return []

    placeholders = ", ".join("?" * len(names))
    query = f"SELECT name FROM magnets WHERE name IN ({placeholders})"
    if con is not None:
        rows = con.execute(query, names).fetchall()
    else:
        with duckdb.connect(str(db_path)) as chk:
            rows = chk.execute(query, names).fetchall()
    present = {r[0] for r in rows}

    errors = []
    for name in names:
        if name in present:
            continue
        json_path = magnet_dir / f"{name}.json"
        if not json_path.exists():
            errors.append(
                f"Magnet '{name}' not in DB and '{json_path}' not found. "
                f"Load it manually with:  python magnetdb.py magnet add {name}.json"
            )
            continue
        print(f"  ~ magnet '{name}' not in DB — loading from {json_path.name} …")
        _add_magnet(load_json(json_path), db_path, dry_run=dry_run,
                    part_dir=json_path.parent, known_statuses=known_statuses, con=con)
    return errors


def _add_assembly(data: dict, db_path, dry_run: bool = False, magnet_dir=None, known_statuses=None) -> None:
    """Load an assembly, loading its missing magnets first with *known_statuses*.

    Everything (missing magnets, assembly, magnet links, records) is written
    in one transaction: a failure writes nothing, logs the error and exits 1.
    """
    db_path = Path(db_path)
    magnet_dir = Path(magnet_dir) if magnet_dir else Path(".")

    if not db_path.exists():
        print(f"Error: '{db_path}' does not exist.")
        print("Create it first with:  python magnetdb.py db create")
        print("Then add magnets with: python magnetdb.py magnet add <json_file>")
        sys.exit(1)

    if data.get("name", "").endswith(".json"):
        data["name"] = data["name"][:-5]

    errors = _validate_assembly(data)
    if errors:
        print("Validation errors:")
        for e in errors:
            print(f"  • {e}")
        sys.exit(1)

    if dry_run:
        with duckdb.connect(str(db_path), read_only=True) as chk:
            _exit_on_assembly_conflicts(chk, data)
        _exit_on_missing_magnets(_ensure_magnets(
            data.get("magnets", []), db_path, magnet_dir, dry_run=True, known_statuses=known_statuses
        ))
        with duckdb.connect(str(db_path), read_only=True) as chk:
            _exit_on_retired_magnets(chk, data)
        magnet_names = [_magnet_name(e) for e in data.get("magnets", [])]
        print("[dry-run] Validation passed. Would insert:")
        print(f"  assembly     : {data['name']}  [{data.get('housing', '?')}]")
        print(f"  magnets  : {magnet_names}")
        return

    with duckdb.connect(str(db_path)) as con:
        ensure_schema(con)
        _exit_on_assembly_conflicts(con, data)
        _all_or_nothing(con, "assemblies", data["name"],
                        lambda: _write_assembly(con, data, db_path, magnet_dir, known_statuses))

    print("\nDone.")


def _exit_on_assembly_conflicts(con, data: dict) -> None:
    """Exit 1 if *data*'s assembly already exists with different content."""
    conflicts = _assembly_conflicts(con, data)
    if conflicts:
        print(f"Assembly '{data['name']}' already exists with different content:")
        for c in conflicts:
            print(f"  • {c}")
        print("Nothing written. Re-adding only accepts identical content.")
        sys.exit(1)


def _exit_on_retired_magnets(con, data: dict) -> None:
    """Exit 1 if *data*'s assembly would newly link a retired or dead magnet."""
    errors = retired_magnet_errors(con, data["name"], data.get("magnets", []))
    if errors:
        print(f"Assembly '{data['name']}' cannot be loaded:")
        for e in errors:
            print(f"  • {e}")
        print("Nothing written.")
        sys.exit(1)


def _exit_on_missing_magnets(missing_errors: list[str]) -> None:
    """Exit 1 if some magnets could not be resolved."""
    if missing_errors:
        print("Errors resolving magnets:")
        for e in missing_errors:
            print(f"  • {e}")
        sys.exit(1)


def _write_assembly(con, data: dict, db_path: Path, magnet_dir: Path, known_statuses) -> None:
    """Load the missing magnets, then the assembly, its magnet links and records, on *con*."""
    _exit_on_missing_magnets(_ensure_magnets(
        data.get("magnets", []), db_path, magnet_dir, known_statuses=known_statuses, con=con
    ))
    _exit_on_retired_magnets(con, data)
    assembly_name = data["name"]
    print(f"\nAdding assembly '{assembly_name}' to {db_path.name} …\n")

    insert_assembly(con, data)
    insert_assembly_magnets(con, assembly_name, data.get("magnets", []))

    records = data.get("records") or []
    if records:
        insert_experiments(con, assembly_name, records)


# ---------------------------------------------------------------------------
# part handlers
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# magnet handlers
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# assembly handlers
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# housing handlers
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# etl handlers (Pupitre ETL spec per assembly and housing version)
# ---------------------------------------------------------------------------


def _etl_time(con, args):
    """Return the time selecting the spec: --at (no offset = Europe/Paris), --version, or default."""
    from magnetdb_duckdb.etl_spec import spec_time
    from magnetdb_duckdb.file_context import PUPITRE_TZ

    if args.at:
        when = datetime.fromisoformat(args.at)
        return when if when.utcoffset() is not None else when.replace(tzinfo=PUPITRE_TZ)
    return spec_time(con, args.assembly, args.version)


def _existing_db(args) -> Path:
    db_path = Path(args.db)
    if not db_path.exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    return db_path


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


# ---------------------------------------------------------------------------
# tag / rule handlers (file-check rules, PLAN_file_check_rules.md)
# ---------------------------------------------------------------------------


def cmd_tag_add(args) -> None:
    from magnetdb_duckdb.etl_spec import add_tag

    with duckdb.connect(str(_existing_db(args))) as con:
        ensure_schema(con)
        add_tag(con, args.name, args.color, severity=args.severity, description=args.description)
    print(f"  + tag  {args.name}")


def cmd_tag_update(args) -> None:
    from magnetdb_duckdb.etl_spec import update_tag

    with duckdb.connect(str(_existing_db(args))) as con:
        ensure_schema(con)
        update_tag(
            con, args.name, color=args.color, severity=args.severity, description=args.description
        )
    print(f"  ~ tag  {args.name}")


def cmd_tag_remove(args) -> None:
    from magnetdb_duckdb.etl_spec import remove_tag

    with duckdb.connect(str(_existing_db(args))) as con:
        ensure_schema(con)
        remove_tag(con, args.name)
    print(f"  - tag  {args.name}")


def cmd_tag_list(args) -> None:
    from magnetdb_duckdb.etl_spec import list_tags

    with duckdb.connect(str(_existing_db(args)), read_only=True) as con:
        tags = list_tags(con)
    for tag in tags:
        print(f"  {tag['name']:<32} {tag['color']}  severity {tag['severity']}  {tag['description'] or ''}")


def _rule_scope_kwargs(args) -> dict:
    return {
        "housing": args.housing, "assembly": args.assembly,
        "magnet": args.magnet, "version": args.version,
    }


def cmd_rule_add(args) -> None:
    from magnetdb_duckdb.etl_spec import add_rule

    with duckdb.connect(str(_existing_db(args))) as con:
        ensure_schema(con)
        add_rule(
            con, args.name, args.expr, args.stat, args.tol, **_rule_scope_kwargs(args),
            unit=args.unit, tag=args.tag, description=args.description,
            applies_to=args.applies_to,
        )
    print(f"  + rule  {args.name}")


def cmd_rule_remove(args) -> None:
    from magnetdb_duckdb.etl_spec import remove_rule

    with duckdb.connect(str(_existing_db(args))) as con:
        ensure_schema(con)
        remove_rule(con, args.name, **_rule_scope_kwargs(args), applies_to=args.applies_to)
    print(f"  - rule  {args.name}")


def cmd_rule_show(args) -> None:
    from magnetdb_duckdb.etl_spec import list_rules

    with duckdb.connect(str(_existing_db(args)), read_only=True) as con:
        rules = list_rules(con, housing=args.housing, assembly=args.assembly)
    for rule in rules:
        if rule["housing"] is None and rule["assembly_name"] is None:
            scope = "* (all housings)"
        else:
            scope = rule["housing"] or rule["assembly_name"]
            if rule["magnet_name"]:
                scope += f"/{rule['magnet_name']}"
            scope += f"@{rule['housing_version']}" if rule["housing_version"] else " (all versions)"
        unit = f" {rule['unit']}" if rule["unit"] else ""
        tag = f"  -> {rule['tag']}" if rule["tag"] else ""
        target = "" if rule["applies_to"] == "experiments" else f"  [{rule['applies_to']}]"
        print(f"  {scope:<44} {rule['name']:<20} {rule['stat']}({rule['expr']}) <= {rule['tol']}{unit}{tag}{target}")


# ---------------------------------------------------------------------------
# experiments handlers
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# operationaldata handlers
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# log handlers
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# overview-records handlers
# ---------------------------------------------------------------------------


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


def _resolve_assembly_names(args, db_path: str) -> list[str]:
    if getattr(args, "all", False):
        with duckdb.connect(db_path, read_only=True) as con:
            return [r[0] for r in con.execute("SELECT name FROM assemblies ORDER BY name").fetchall()]
    return list(args.assembly or [])


# ---------------------------------------------------------------------------
# populate handlers
# ---------------------------------------------------------------------------


def cmd_populate_operationaldata(args) -> None:
    db_path = args.db
    if not Path(db_path).exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    try:
        db_tz = ZoneInfo(args.db_tz)
    except (ValueError, KeyError):
        print(f"Error: Unknown timezone '{args.db_tz}'")
        sys.exit(1)

    assembly_names = _resolve_assembly_names(args, db_path)
    if not assembly_names:
        print("No assemblies specified. Use --assembly ASSEMBLY or --all.")
        sys.exit(1)

    records_base = Path(args.records_base)
    active_types = args.types if args.types else ALL_POPULATE_TYPES
    tdms_types = [t for t in active_types if t != "Pupitre"]
    do_pupitre = "Pupitre" in active_types
    skip = (
        load_pupitre_skip_list(Path(args.skip_file), records_base, args.srv_subdir)
        if args.skip_file and do_pupitre else frozenset()
    )

    for assembly_name in assembly_names:
        assembly = _load_assembly(assembly_name, db_path)
        if assembly is None:
            print(f"[SKIP] '{assembly_name}' not found in DB.")
            continue
        print(f"\nAssembly: {assembly_name}  housing={assembly['housing']}")
        if do_pupitre:
            _pupitre_find_and_register(
                assembly, db_path, db_tz, dry_run=args.dry_run,
                records_base=records_base, srv_subdir=args.srv_subdir, skip=skip,
            )
        if tdms_types:
            _tdms_find_and_register(
                assembly, db_path, db_tz, dry_run=args.dry_run,
                type_filter=tdms_types, records_base=records_base, pbsurv=args.pbsurv,
            )


def cmd_populate_operationaldata_metadata(args) -> None:
    db_path = args.db
    if not Path(db_path).exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    try:
        db_tz = ZoneInfo(args.db_tz)
    except (ValueError, KeyError):
        print(f"Error: Unknown timezone '{args.db_tz}'")
        sys.exit(1)

    assembly_names = _resolve_assembly_names(args, db_path)
    if not assembly_names:
        print("No assemblies specified. Use --assembly ASSEMBLY or --all.")
        sys.exit(1)

    records_base = Path(args.records_base)
    with duckdb.connect(db_path, read_only=args.dry_run) as con:
        if not args.dry_run:
            ensure_schema(con)
        for assembly_name in assembly_names:
            print(f"\nAssembly: {assembly_name}")
            counts = fill_operationaldata_metadata(
                con, assembly_name, types=args.types, reprocess=args.reprocess,
                records_base=records_base, db_tz=db_tz, dry_run=args.dry_run,
            )
            print(
                f"  {counts['filled']} filled, {counts['no_time_range']} without time range, "
                f"{counts['incident_ends']} incident end(s) read, {len(counts['errors'])} errors"
            )
            if not args.dry_run:
                _log_operation(
                    con, "metadata", "operationaldata", assembly_name,
                    status="error" if counts["errors"] else "ok",
                    details={
                        "filled": counts["filled"],
                        "no_time_range": counts["no_time_range"],
                        "incident_ends": counts["incident_ends"],
                        "errors": counts["errors"][:20],
                    },
                )


def cmd_populate_experiments(args) -> None:
    db_path = args.db
    if not Path(db_path).exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    try:
        db_tz = ZoneInfo(args.db_tz)
    except (ValueError, KeyError):
        print(f"Error: Unknown timezone '{args.db_tz}'")
        sys.exit(1)

    assembly_names = _resolve_assembly_names(args, db_path)
    if not assembly_names:
        print("No assemblies specified. Use --assembly ASSEMBLY or --all.")
        sys.exit(1)

    records_base = Path(args.records_base)
    skip = (
        load_pupitre_skip_list(Path(args.skip_file), records_base, args.srv_subdir)
        if args.skip_file else frozenset()
    )

    for assembly_name in assembly_names:
        assembly = _load_assembly(assembly_name, db_path)
        if assembly is None:
            print(f"[SKIP] '{assembly_name}' not found in DB.")
            continue
        print(f"\nAssembly: {assembly_name}  housing={assembly['housing']}")

        # Scan filesystem for matching pupitre TXT files (dry_run=True so
        # find_and_register returns matches without writing to operationaldata).
        matches = _pupitre_find_and_register(
            assembly, db_path, db_tz, dry_run=True,
            records_base=records_base, srv_subdir=args.srv_subdir,
        )
        # files of the skip list (data issue #18): not inserted, logged
        matches, excluded = split_skipped(matches, assembly["housing"], skip)
        for fpath, _ in excluded:
            print(f"[SKIP] {assembly['housing']}/{fpath.name}  (listed in the skip file)")
        if excluded and not args.dry_run:
            with duckdb.connect(db_path) as con:
                ensure_schema(con)
                _log_operation(
                    con, "skip", "experiments", assembly_name,
                    details={"excluded": [fpath.name for fpath, _ in excluded]},
                )

        if not matches:
            continue

        records = [
            {"name": fpath.stem, "description": "", "file": fpath.name}
            for fpath, _ in matches
        ]

        if args.dry_run:
            print(f"  [DRY RUN] {len(records)} pupitre file(s) would be added to experiments")
            continue

        with duckdb.connect(db_path) as con:
            ensure_schema(con)
            insert_experiments(con, assembly_name, records, verbose=True)


def cmd_populate_overview_records_from_json(args) -> None:
    json_path = Path(args.json_file)
    if not json_path.exists():
        print(f"Error: '{json_path}' not found.")
        sys.exit(1)

    try:
        with open(json_path, encoding="utf-8") as fh:
            records = json.load(fh)
    except json.JSONDecodeError as exc:
        print(f"Error: '{json_path}' is not valid JSON: {exc}")
        sys.exit(1)

    if not isinstance(records, list):
        print("Error: JSON file must contain a top-level array of records.")
        sys.exit(1)

    db_path = Path(args.db)
    if not db_path.exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    try:
        db_tz = ZoneInfo(args.db_tz)
    except (ValueError, KeyError):
        print(f"Error: Unknown timezone '{args.db_tz}'")
        sys.exit(1)

    assembly_override = args.assembly or None
    assembly_row = _load_assembly(assembly_override, str(db_path)) if assembly_override else None
    if assembly_override is not None and assembly_row is None:
        print(f"Error: assembly '{assembly_override}' not found in DB.")
        sys.exit(1)

    print(f"\nLoading {len(records)} overview record(s) from {json_path.name} …\n")

    with duckdb.connect(str(db_path), read_only=args.dry_run) as con:
        if not args.dry_run:
            ensure_schema(con)

        for rec in records:
            filename = rec.get("filename", "<missing>")
            housing = rec.get("housing")
            t0 = rec.get("t0")
            assembly_name = assembly_override

            if assembly_override is not None:
                housing = housing or assembly_row["housing"]
            else:
                resolved_housing, resolved_t0, resolved_assembly = resolve_overview_assembly(
                    con, filename, db_tz
                )
                housing = housing or resolved_housing
                if not rec.get("assembly_name") and resolved_assembly is not None:
                    assembly_name = resolved_assembly
                    t0 = resolved_t0

            duration = rec.get("duration")
            if not duration:
                try:
                    from python_magnetrun.magnetdata import load_magnetdata

                    overview_path = _resolve_source_path(f"{filename}.tdms", housing)
                    duration = float(
                        load_magnetdata(overview_path).Groups["Infos"]["Duration"][:][0]
                    )
                except Exception as exc:
                    print(
                        f"  [WARN] {filename}: could not read duration from "
                        f"Infos/Duration ({filename}.tdms): {exc}"
                    )
                    duration = 0.0

            if args.dry_run:
                dur = float(duration or 0.0)
                print(
                    f"  [dry-run] would insert: {filename}  [{housing or '?'}]  "
                    f"assembly={assembly_name or '?'}  duration={dur:.1f}s"
                )
                continue

            rec_to_insert = {**rec, "housing": housing, "t0": t0, "duration": duration}
            try:
                insert_overview_record_from_dict(
                    con, rec_to_insert, assembly_name=assembly_name, verbose=True, upsert=args.reprocess
                )
                _log_operation(con, "populate", "overview_records", filename)
            except (ValueError, KeyError) as exc:
                print(f"  [ERROR] {filename}: {exc}")
                _log_operation(
                    con, "populate", "overview_records", filename,
                    status="error", details={"error": str(exc)},
                )

    print("\nDone.")


def cmd_populate_overview_records_infer(args) -> None:
    db_path = Path(args.db)
    if not db_path.exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    try:
        db_tz = ZoneInfo(args.db_tz)
    except (ValueError, KeyError):
        print(f"Error: Unknown timezone '{args.db_tz}'")
        sys.exit(1)

    try:
        import python_magnetrun  # noqa: F401
    except ImportError:
        print("Error: python_magnetrun is not installed.")
        print("Install it with:  pip install python_magnetrun")
        sys.exit(1)

    with duckdb.connect(str(db_path), read_only=True) as con:
        if args.reprocess:
            filenames = [
                r[0] for r in con.execute("SELECT filename FROM overview_records").fetchall()
            ]
        else:
            filenames = [
                r[0] for r in con.execute(
                    "SELECT filename FROM overview_records WHERE assembly_name IS NULL"
                ).fetchall()
            ]

    results: dict[str, str] = {}
    if not filenames:
        print("No overview_records rows to infer (all already have a assembly_name).")
    elif args.dry_run:
        for fname in filenames:
            print(f"  [dry-run] would infer: {fname}")
    else:
        print(f"\nInferring {len(filenames)} overview_record(s) …\n")
        with duckdb.connect(str(db_path)) as con:
            for fname in filenames:
                results[fname] = infer_overview_record_fields(con, fname, db_tz, verbose=True)

    if args.dry_run:
        return

    print("\nChecking for pupitre-duplicate overview_records …")
    with duckdb.connect(str(db_path)) as con:
        merges = merge_duplicate_pupitre_records(con, verbose=True, max_gap_seconds=args.max_gap_seconds)
        _log_operation(
            con, "infer", "overview_records", "overview-records-infer",
            details={
                "results": dict(Counter(results.values())),
                "resolved": [f for f, result in results.items() if result == "resolved"],
                "merges": merges["merges"],
            },
        )

    print("\nDone.")


def cmd_populate_overview_records_from_operationaldata(args) -> None:
    db_path = args.db
    if not Path(db_path).exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    try:
        db_tz = ZoneInfo(args.db_tz)
    except (ValueError, KeyError):
        print(f"Error: Unknown timezone '{args.db_tz}'")
        sys.exit(1)

    assembly_names = _resolve_assembly_names(args, db_path)
    if not assembly_names:
        print("No assemblies specified. Use --assembly ASSEMBLY or --all.")
        sys.exit(1)

    with duckdb.connect(db_path, read_only=args.dry_run) as con:
        if not args.dry_run:
            ensure_schema(con)
        all_counts: dict[str, dict] = {}
        for assembly_name in assembly_names:
            print(f"\nAssembly: {assembly_name}")
            counts = build_overview_records_from_operationaldata(
                con, assembly_name, reprocess=args.reprocess, dry_run=args.dry_run, db_tz=db_tz,
            )
            print(
                f"  {counts['written']} written, {counts['skipped_existing']} already present, "
                f"{counts['skipped_no_times']} without t_start/t_end"
            )
            all_counts[assembly_name] = counts
        if args.dry_run:
            return

        print("\nChecking for pupitre-duplicate overview_records …")
        merges = merge_duplicate_pupitre_records(
            con, verbose=True, max_gap_seconds=args.max_gap_seconds
        )
        for assembly_name, counts in all_counts.items():
            _log_operation(
                con, "build", "overview_records", assembly_name,
                details={**counts, "merges": merges["merges"]},
            )


def cmd_populate_overview_records(args) -> None:
    try:
        from python_magnetrun.analysis.processing import (
            ProcessingConfig,
            process_overview_file,
        )
    except ImportError:
        print("Error: python_magnetrun is not installed.")
        print("Install it with:  pip install python_magnetrun")
        sys.exit(1)

    db_path = args.db
    if not Path(db_path).exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    try:
        db_tz = ZoneInfo(args.db_tz)
    except (ValueError, KeyError):
        print(f"Error: Unknown timezone '{args.db_tz}'")
        sys.exit(1)

    assembly_names = _resolve_assembly_names(args, db_path)
    if not assembly_names:
        print("No assemblies specified. Use --assembly ASSEMBLY or --all.")
        sys.exit(1)

    records_base = Path(args.records_base)
    insert_fn = upsert_overview_record if args.reprocess else insert_overview_record
    config = ProcessingConfig(dry_run=args.dry_run)

    for assembly_name in assembly_names:
        assembly = _load_assembly(assembly_name, db_path)
        if assembly is None:
            print(f"[SKIP] '{assembly_name}' not found in DB.")
            continue
        print(f"\nAssembly: {assembly_name}  housing={assembly['housing']}")

        matches = _tdms_find_and_register(
            assembly, db_path, db_tz, dry_run=True,
            type_filter=["Overview"], records_base=records_base, pbsurv=args.pbsurv,
        )
        if not matches:
            continue

        print(f"  {len(matches)} Overview file(s) matched")
        for fpath, _ts, _file_type in matches:
            if args.dry_run:
                print(f"  [DRY RUN] would process {fpath.name}")
                continue
            try:
                record = process_overview_file(str(fpath), config)
                with duckdb.connect(db_path) as con:
                    ensure_schema(con)
                    insert_fn(con, record, assembly_name=assembly_name, verbose=True)
                    _log_operation(con, "populate", "overview_records", fpath.name)
            except Exception as exc:
                print(f"  [ERROR] {fpath.name}: {exc}")
                with duckdb.connect(db_path) as log_con:
                    ensure_schema(log_con)
                    _log_operation(
                        log_con, "populate", "overview_records", fpath.name,
                        status="error", details={"error": str(exc)},
                    )


def cmd_populate_overview_records_from_archive(args) -> None:
    try:
        from python_magnetrun.analysis.processing import (
            ProcessingConfig,
            process_archive_file,
        )
    except ImportError:
        print("Error: python_magnetrun is not installed.")
        print("Install it with:  pip install python_magnetrun")
        sys.exit(1)

    db_path = args.db
    if not Path(db_path).exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    try:
        db_tz = ZoneInfo(args.db_tz)
    except (ValueError, KeyError):
        print(f"Error: Unknown timezone '{args.db_tz}'")
        sys.exit(1)

    assembly_names = _resolve_assembly_names(args, db_path)
    if not assembly_names:
        print("No assemblies specified. Use --assembly ASSEMBLY or --all.")
        sys.exit(1)

    records_base = Path(args.records_base)
    insert_fn = upsert_overview_record if args.reprocess else insert_overview_record
    config = ProcessingConfig(dry_run=args.dry_run)

    with duckdb.connect(db_path) as con:
        ensure_schema(con)
        archive_rows = con.execute(
            "SELECT sources_archive FROM overview_records WHERE sources_archive IS NOT NULL"
        ).fetchall()
    already_covered = {Path(f).name for (lst,) in archive_rows for f in (lst or [])}

    for assembly_name in assembly_names:
        assembly = _load_assembly(assembly_name, db_path)
        if assembly is None:
            print(f"[SKIP] '{assembly_name}' not found in DB.")
            continue
        print(f"\nAssembly: {assembly_name}  housing={assembly['housing']}")

        matches = _tdms_find_and_register(
            assembly, db_path, db_tz, dry_run=True,
            type_filter=["Archive"], records_base=records_base, pbsurv=args.pbsurv,
        )
        if not matches:
            continue

        print(f"  {len(matches)} Archive file(s) matched")
        for fpath, _ts, _file_type in matches:
            if fpath.name in already_covered:
                print(f"  ~ {fpath.name}  (already covered by an existing overview_records row, skipped)")
                continue
            if args.dry_run:
                print(f"  [DRY RUN] would process {fpath.name}")
                continue
            try:
                record = process_archive_file(str(fpath), config)
                with duckdb.connect(db_path) as con:
                    ensure_schema(con)
                    insert_fn(con, record, assembly_name=assembly_name, verbose=True)
                    _log_operation(con, "populate", "overview_records", fpath.name)
                already_covered.add(fpath.name)
            except Exception as exc:
                print(f"  [ERROR] {fpath.name}: {exc}")
                with duckdb.connect(db_path) as log_con:
                    ensure_schema(log_con)
                    _log_operation(
                        log_con, "populate", "overview_records", fpath.name,
                        status="error", details={"error": str(exc)},
                    )


# ---------------------------------------------------------------------------
# hoop-stress handlers
# ---------------------------------------------------------------------------


def cmd_hoop_stress_compute(args) -> None:
    from magnetdb_duckdb.compute_hoop_stats import (
        DEFAULT_STRESS_BINS,
        _parse_bins,
        compute_hoop_stress_history,
    )

    db_path = args.db
    if not Path(db_path).exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)

    assembly_names = _resolve_assembly_names(args, db_path)
    if not assembly_names:
        print("No assemblies specified. Use --assembly ASSEMBLY or --all.")
        sys.exit(1)

    bins = _parse_bins(args.bins) if args.bins else DEFAULT_STRESS_BINS
    pupitre_datadir = (
        str(Path(args.records_base) / args.srv_subdir) if args.records_base else ""
    )

    for assembly_name in assembly_names:
        print(f"\nAssembly: {assembly_name}")
        compute_hoop_stress_history(
            assembly_name=assembly_name,
            db_path=db_path,
            magnet_type=args.magnet_type,
            bins=bins,
            parquet_dir=args.parquet_dir,
            geometries_dir=args.geometries,
            reprocess=args.reprocess,
            dry_run=args.dry_run,
            use_mrun=args.use_mrun,
            pupitre_datadir=pupitre_datadir,
            verbose=not args.quiet,
        )


def cmd_hoop_stress_barchart(args) -> None:
    from magnetdb_duckdb.stress_map import cmd_barchart
    cmd_barchart(args)


def _inject_pupitre_datadir(args) -> None:
    """Compute args.pupitre_datadir from --records-base / --srv-subdir."""
    args.pupitre_datadir = (
        str(Path(args.records_base) / args.srv_subdir) if args.records_base else ""
    )


def cmd_hoop_stress_history(args) -> None:
    from magnetdb_duckdb.stress_map import cmd_history
    _inject_pupitre_datadir(args)
    cmd_history(args)


def cmd_hoop_stress_stats(args) -> None:
    from magnetdb_duckdb.stress_map import cmd_stats
    _inject_pupitre_datadir(args)
    cmd_stats(args)


def cmd_hoop_stress_fatigue(args) -> None:
    from magnetdb_duckdb.stress_map import cmd_fatigue
    _inject_pupitre_datadir(args)
    cmd_fatigue(args)


def cmd_hoop_stress_part_history(args) -> None:
    from magnetdb_duckdb.compute_hoop_stats import build_part_history_series, part_history_stats

    db_path = args.db
    if not Path(db_path).exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)

    stats = part_history_stats(args.part_name, db_path)
    experiments = stats["experiments"]
    if not experiments:
        print(f"[INFO] No hoop-stress data found for part '{args.part_name}'.")
        return

    print(f"\nPart: {args.part_name}")
    print(f"Experiments ({len(experiments)}):")
    for e in experiments:
        print(f"  [{e['experiment_id']}] {e['assembly_name']} — {e['experiment_name']}")

    print("\nAggregated bin stats:")
    for b in stats["bin_stats"]:
        mean = b["sum_x_dt"] / b["sum_dt"] if b["sum_dt"] else float("nan")
        print(
            f"  [{b['stress_bin_low']:.0f}, {b['stress_bin_high']:.0f}) MPa: "
            f"n={b['n_samples']}, time={b['sum_dt'] / 3600:.2f} h, "
            f"mean={mean:.1f} MPa, max={b['max_x']:.1f} MPa"
        )

    fatigue = stats["fatigue"]
    print(
        f"\nFatigue: n_cycles={fatigue['n_cycles']:.0f}, "
        f"sum_range3={fatigue['sum_range3']:.3e} MPa^3"
    )

    parquet_dir = args.parquet_dir or str(Path(db_path).parent / "hoop_parquet")
    out_path = build_part_history_series(args.part_name, db_path, parquet_dir)
    if out_path:
        print(f"\nWrote {out_path}")
    else:
        print("\nNo time-series file written (no experiments contributed data).")


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------

_DISPATCH = {
    ("list",              None):              cmd_list,
    ("check",             None):              cmd_check,
    ("db",                "create"):          cmd_db_create,
    ("db",                "delete"):          cmd_db_delete,
    ("db",                "drop-table"):      cmd_db_drop_table,
    ("material",          "add"):             cmd_material_add,
    ("material",          "view"):            cmd_material_view,
    ("material",          "delete"):          cmd_material_delete,
    ("material",          "update"):          cmd_material_update,
    ("part",              "view"):             cmd_part_view,
    ("part",              "update"):           cmd_part_update,
    ("part",              "update-status"):    cmd_part_update_status,
    ("magnet",            "add"):              cmd_magnet_add,
    ("magnet",            "view"):             cmd_magnet_view,
    ("magnet",            "check-geometry"):   cmd_magnet_check_geometry,
    ("magnet",            "update"):           cmd_magnet_update,
    ("magnet",            "delete"):           cmd_magnet_delete,
    ("magnet",            "update-status"):    cmd_magnet_update_status,
    ("magnet",            "update-status-from-file"): cmd_magnet_update_status_from_file,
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
    ("housing",           "view"):            cmd_housing_view,
    ("housing",           "sync"):            cmd_housing_sync,
    ("etl",               "set-magnet"):      cmd_etl_set_magnet,
    ("etl",               "show"):            cmd_etl_show,
    ("etl",               "export"):          cmd_etl_export,
    ("etl",               "import"):          cmd_etl_import,
    ("etl",               "dump"):            cmd_etl_dump,
    ("tag",               "add"):             cmd_tag_add,
    ("tag",               "update"):          cmd_tag_update,
    ("tag",               "remove"):          cmd_tag_remove,
    ("tag",               "list"):            cmd_tag_list,
    ("rule",              "add"):             cmd_rule_add,
    ("rule",              "remove"):          cmd_rule_remove,
    ("rule",              "show"):            cmd_rule_show,
    ("experiments",       "view"):            cmd_experiments_view,
    ("operationaldata",   "view"):            cmd_operationaldata_view,
    ("log",                "view"):           cmd_log_view,
    ("overview-records",  "view"):            cmd_overview_records_view,
    ("populate",          "operationaldata"): cmd_populate_operationaldata,
    ("populate",          "operationaldata-metadata"): cmd_populate_operationaldata_metadata,
    ("populate",          "experiments"):     cmd_populate_experiments,
    ("populate",          "overview-records"):             cmd_populate_overview_records,
    ("populate",          "overview-records-from-archive"): cmd_populate_overview_records_from_archive,
    ("populate",          "overview-records-from-json"):   cmd_populate_overview_records_from_json,
    ("populate",          "overview-records-infer"):     cmd_populate_overview_records_infer,
    ("populate",          "overview-records-from-operationaldata"):
        cmd_populate_overview_records_from_operationaldata,
    ("hoop-stress",       "compute"):                    cmd_hoop_stress_compute,
    ("hoop-stress",       "barchart"):                  cmd_hoop_stress_barchart,
    ("hoop-stress",       "history"):                   cmd_hoop_stress_history,
    ("hoop-stress",       "stats"):                     cmd_hoop_stress_stats,
    ("hoop-stress",       "fatigue"):                   cmd_hoop_stress_fatigue,
    ("hoop-stress",       "part-history"):              cmd_hoop_stress_part_history,
}


def _db_arg(p: argparse.ArgumentParser) -> None:
    p.add_argument("--db", default=DEFAULT_DB,
                   help=f"DuckDB file (default: {DEFAULT_DB})")


def _input_dir_arg(p: argparse.ArgumentParser) -> None:
    p.add_argument("--input-dir", dest="input_dir", default=None,
                   help="Directory to look up the JSON file in "
                        "(default: use the path given to json_file as-is)")


def _skip_file_arg(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--skip-file", dest="skip_file", default=None, metavar="FILE",
        help="JSON list of pupitre files not to load, as '<housing>/<file name>' "
             "(hifimagnet-projects/magnetdb.json/pupitre_skip.json; data issue #18)",
    )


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


def _hs_shared_args(p: argparse.ArgumentParser) -> None:
    """Arguments shared by all hoop-stress visualisation subcommands."""
    p.add_argument("assembly_name", help="Assembly name as registered in DuckDB (e.g. M9)")
    _db_arg(p)
    p.add_argument(
        "--geometries", default="geometries",
        help="Directory of YAML geometry files (default: geometries/)",
    )
    p.add_argument("--debug", action="store_true",
                   help="Enable debug output from magnet_setup()")


def _hs_pupitre_args(p: argparse.ArgumentParser) -> None:
    """Arguments for subcommands that read a pupitre time-series file."""
    p.add_argument(
        "--pupitre", nargs="*", default=None, metavar="FILE",
        help="Pupitre file(s) (.txt, .tdms, .csv). "
             "Omit to use all experiment files registered for the assembly.",
    )
    p.add_argument(
        "--records-base", default=str(_DEFAULT_RECORDS_BASE), dest="records_base",
        metavar="DIR",
        help=f"Root of the records tree (default: {_DEFAULT_RECORDS_BASE})",
    )
    p.add_argument(
        "--srv-subdir", default=_DEFAULT_SRV_SUBDIR, dest="srv_subdir",
        help=f"Subdirectory of records-base for pupitre TXT files "
             f"(default: {_DEFAULT_SRV_SUBDIR})",
    )
    p.add_argument(
        "--use-mrun", action="store_true", dest="use_mrun",
        help="Load via python_magnetrun.MagnetRun.load_mrun() "
             "(supports .tdms and path auto-resolution)",
    )
    p.add_argument(
        "--check", action="store_true",
        help="Validate fast results against bmap.getHoop row by row",
    )
    p.add_argument(
        "--magnet-type", default="all", dest="magnet_type",
        choices=["H", "B", "S", "all"],
        help="Coil type(s) to compute hoop stress for (default: all)",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="magnetdb",
        description="Manage a student MagnetDB DuckDB.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    entity = parser.add_subparsers(
        dest="entity", required=True,
        metavar="{list,check,db,material,part,magnet,assembly,housing,etl,tag,rule,experiments,operationaldata,overview-records,populate,hoop-stress}",
    )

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

    # ── material ─────────────────────────────────────────────────────────────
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

    # ── part ────────────────────────────────────────────────────────────────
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

    # ── magnet ──────────────────────────────────────────────────────────────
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

    # ── assembly ─────────────────────────────────────────────────────────────────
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

    # ── housing ──────────────────────────────────────────────────────────────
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

    # ── etl ──────────────────────────────────────────────────────────────────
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

    # ── tag ──────────────────────────────────────────────────────────────────
    tag_p = entity.add_parser(
        "tag", help="Tags attached to files by failed checks (<category>:<name>, own colour).")
    tag_sub = tag_p.add_subparsers(dest="action", required=True,
                                   metavar="{add,update,remove,list}")
    for action, help_text in (
        ("add", "Define a tag."),
        ("update", "Change the colour, severity or description of a tag."),
    ):
        tag_x = tag_sub.add_parser(action, help=help_text)
        tag_x.add_argument("name", help="Tag name <category>:<name>, e.g. check:current_mismatch")
        tag_x.add_argument("--color", required=action == "add", default=None,
                           help="#rrggbb; not #f8d7da (geometry problems), #fff3cd "
                                "(missing dates), #ffe5d0 (truncated files), #f1aeb5 "
                                "(unreadable files) or another tag's colour")
        tag_x.add_argument("--severity", type=int, default=1 if action == "add" else None,
                           help="Higher = more severe; the most severe tag sets a file's colour"
                                + (" (default: 1)" if action == "add" else ""))
        tag_x.add_argument("--description", default=None, help="Shown in dashboard tooltips")
        _db_arg(tag_x)
    tag_rm = tag_sub.add_parser("remove", help="Delete a tag no rule and no file uses.")
    tag_rm.add_argument("name", help="Tag name")
    _db_arg(tag_rm)
    tag_ls = tag_sub.add_parser("list", help="List the tags.")
    _db_arg(tag_ls)

    # ── rule ─────────────────────────────────────────────────────────────────
    rule_p = entity.add_parser(
        "rule", help="Check rules on pupitre files or overview records: global, per housing, "
                     "assembly or magnet.")
    rule_sub = rule_p.add_subparsers(dest="action", required=True,
                                     metavar="{add,remove,show}")
    for action, help_text in (
        ("add", "Insert or replace a rule. EXPR uses the file's columns after rename and "
                "add: raw (Idcct1, Icoil2), added (IH, IB, UH, UB) and renamed (FlowH, "
                "TinH, ...) names; the original name of a renamed column (Flow1) no "
                "longer exists. With --applies-to overview_records, EXPR uses the "
                "Overview channels: pupitre name when they have one (Idcct1, Field), else "
                "their own (Tension_A1). The check passes when STAT(EXPR) <= TOL."),
        ("remove", "Delete the rule with this name, scope and checked records."),
    ):
        rule_x = rule_sub.add_parser(action, help=help_text, description=help_text)
        rule_x.add_argument("name", help="Rule name (letters, digits, _)")
        if action == "add":
            rule_x.add_argument("--expr", required=True, help='Expression, e.g. "IH - Icoil2"')
            rule_x.add_argument("--stat", required=True, choices=["max_abs", "p99_abs", "mean_abs"],
                                help="Statistic of |EXPR| over all rows (NaN ignored)")
            rule_x.add_argument("--tol", required=True, type=float, help="Tolerance, in --unit")
            rule_x.add_argument("--unit", default=None, help="Unit of EXPR and TOL, e.g. A")
            rule_x.add_argument("--tag", default=None,
                                help="Tag attached to the file when the rule fails "
                                     "(default: result stored only)")
            rule_x.add_argument("--description", default=None, help="Free text")
        scope = rule_x.add_mutually_exclusive_group()
        scope.add_argument("--housing", default=None,
                           help="Housing rule (e.g. M9); without --housing and --assembly: "
                                "global rule, for every housing")
        scope.add_argument("--assembly", default=None, help="Assembly rule, or the magnet's assembly")
        rule_x.add_argument("--magnet", default=None, help="Magnet rule (with --assembly)")
        rule_x.add_argument("--version", default=None,
                            help="Restrict to this housing version (default: all versions)")
        rule_x.add_argument("--applies-to", default="experiments",
                            choices=["experiments", "overview_records"],
                            help="Checked records: pupitre files of the experiments (default), or "
                                 "Overview files of the overview records")
        _db_arg(rule_x)
    rule_show = rule_sub.add_parser("show", help="List the rules.")
    show_sel = rule_show.add_mutually_exclusive_group()
    show_sel.add_argument("--housing", default=None,
                          help="Rules of this housing and of its assemblies and magnets")
    show_sel.add_argument("--assembly", default=None,
                          help="Rules of this assembly, its magnets and its housing")
    _db_arg(rule_show)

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

    # ── populate ─────────────────────────────────────────────────────────────
    pop_p = entity.add_parser("populate", help="Populate data tables from files.")
    pop_sub = pop_p.add_subparsers(dest="action", required=True,
                                   metavar="{operationaldata,operationaldata-metadata,experiments,overview-records,overview-records-from-archive,overview-records-from-json,overview-records-from-operationaldata}")

    # populate operationaldata
    p_opdata = pop_sub.add_parser(
        "operationaldata",
        help="Scan filesystem and register TDMS/pupitre files in operationaldata.",
    )
    _db_arg(p_opdata)
    _assemblies_arg(p_opdata)
    p_opdata.add_argument(
        "--type", nargs="+", choices=ALL_POPULATE_TYPES, dest="types", metavar="TYPE",
        help=f"File type(s) to scan ({', '.join(ALL_POPULATE_TYPES)}). Default: all.",
    )
    p_opdata.add_argument(
        "--records-base", default=str(_DEFAULT_RECORDS_BASE), dest="records_base",
        help=f"Root of the records tree (default: {_DEFAULT_RECORDS_BASE})",
    )
    p_opdata.add_argument(
        "--srv-subdir", default=_DEFAULT_SRV_SUBDIR, dest="srv_subdir",
        help=f"Subdirectory of records-base for pupitre TXT files (default: {_DEFAULT_SRV_SUBDIR})",
    )
    p_opdata.add_argument(
        "--pbsurv", default=_DEFAULT_PBSURV,
        help=f"Subdirectory of records-base for TDMS files (default: {_DEFAULT_PBSURV})",
    )
    p_opdata.add_argument(
        "--db-tz", default="UTC", dest="db_tz",
        help="Timezone of commissioned_at / decommissioned_at in the DB (default: UTC)",
    )
    p_opdata.add_argument("--dry-run", action="store_true",
                          help="Match files but do not write to the DB.")
    _skip_file_arg(p_opdata)

    # populate operationaldata-metadata
    p_opmeta = pop_sub.add_parser(
        "operationaldata-metadata",
        help="Store each operationaldata file's start/end time (and Overview mode) once.",
        description=(
            "Fill operationaldata.t_start / t_end from file metadata (TDMS properties, "
            "Archive mtime, last pupitre line; no data loaded) and, for Overview files, "
            "the operating mode. Only rows without t_end are processed unless --reprocess."
        ),
    )
    _db_arg(p_opmeta)
    _assemblies_arg(p_opmeta)
    p_opmeta.add_argument(
        "--type", nargs="+", choices=ALL_POPULATE_TYPES, dest="types", metavar="TYPE",
        help=f"File type(s) to process ({', '.join(ALL_POPULATE_TYPES)}). Default: all.",
    )
    p_opmeta.add_argument(
        "--records-base", default=str(_DEFAULT_RECORDS_BASE), dest="records_base",
        help=f"Root of the records tree (default: {_DEFAULT_RECORDS_BASE})",
    )
    p_opmeta.add_argument(
        "--db-tz", default="UTC", dest="db_tz",
        help="Timezone of the stored t_start / t_end (default: UTC, as overview_records.t0)",
    )
    p_opmeta.add_argument("--reprocess", action="store_true",
                          help="Recompute rows that already have t_end.")
    p_opmeta.add_argument("--dry-run", action="store_true",
                          help="Compute but do not write to the DB.")

    # populate experiments
    p_exp = pop_sub.add_parser(
        "experiments",
        help="Scan filesystem for pupitre TXT files and register them in experiments.",
    )
    _db_arg(p_exp)
    _assemblies_arg(p_exp)
    p_exp.add_argument(
        "--records-base", default=str(_DEFAULT_RECORDS_BASE), dest="records_base",
        help=f"Root of the records tree (default: {_DEFAULT_RECORDS_BASE})",
    )
    p_exp.add_argument(
        "--srv-subdir", default=_DEFAULT_SRV_SUBDIR, dest="srv_subdir",
        help=f"Subdirectory of records-base for pupitre TXT files (default: {_DEFAULT_SRV_SUBDIR})",
    )
    p_exp.add_argument(
        "--db-tz", default="UTC", dest="db_tz",
        help="Timezone of commissioned_at / decommissioned_at in the DB (default: UTC)",
    )
    p_exp.add_argument("--dry-run", action="store_true",
                       help="Match files but do not write to the DB.")
    _skip_file_arg(p_exp)

    # populate overview-records
    p_ov = pop_sub.add_parser(
        "overview-records",
        help="Scan the filesystem for Overview TDMS files and process them via python_magnetrun.",
    )
    _db_arg(p_ov)
    _assemblies_arg(p_ov)
    p_ov.add_argument(
        "--records-base", default=str(_DEFAULT_RECORDS_BASE), dest="records_base",
        help=f"Root of the records tree (default: {_DEFAULT_RECORDS_BASE})",
    )
    p_ov.add_argument(
        "--pbsurv", default=_DEFAULT_PBSURV,
        help=f"Subdirectory of records-base for TDMS files (default: {_DEFAULT_PBSURV})",
    )
    p_ov.add_argument(
        "--db-tz", default="UTC", dest="db_tz",
        help="Timezone of commissioned_at / decommissioned_at in the DB (default: UTC)",
    )
    p_ov.add_argument(
        "--reprocess", action="store_true",
        help="Overwrite existing overview_records rows (upsert instead of skip).",
    )
    p_ov.add_argument("--dry-run", action="store_true",
                      help="Discover files but do not write to the DB.")

    # populate overview-records-from-archive
    p_ov_arch = pop_sub.add_parser(
        "overview-records-from-archive",
        help=(
            "Scan the filesystem for Archive TDMS files and process them via "
            "python_magnetrun, for sessions with no Overview TDMS capture "
            "(e.g. M9 before 2019). Resulting rows have sources_overview empty."
        ),
    )
    _db_arg(p_ov_arch)
    _assemblies_arg(p_ov_arch)
    p_ov_arch.add_argument(
        "--records-base", default=str(_DEFAULT_RECORDS_BASE), dest="records_base",
        help=f"Root of the records tree (default: {_DEFAULT_RECORDS_BASE})",
    )
    p_ov_arch.add_argument(
        "--pbsurv", default=_DEFAULT_PBSURV,
        help=f"Subdirectory of records-base for TDMS files (default: {_DEFAULT_PBSURV})",
    )
    p_ov_arch.add_argument(
        "--db-tz", default="UTC", dest="db_tz",
        help="Timezone of commissioned_at / decommissioned_at in the DB (default: UTC)",
    )
    p_ov_arch.add_argument(
        "--reprocess", action="store_true",
        help="Overwrite existing overview_records rows (upsert instead of skip).",
    )
    p_ov_arch.add_argument("--dry-run", action="store_true",
                           help="Discover files but do not write to the DB.")

    # populate overview-records-from-json
    p_ov_json = pop_sub.add_parser(
        "overview-records-from-json",
        help="Load overview_records directly from a pre-computed summary JSON file.",
    )
    _db_arg(p_ov_json)
    p_ov_json.add_argument(
        "json_file",
        help=(
            "Path to a JSON file containing an array of overview record dicts "
            "(e.g. summary-2026.json produced by python_magnetrun analysis/cli.py). "
            "Source lists may be plain Python lists or comma-separated strings. "
            "Both 'sources_<key>' and '<key>' column-name aliases are accepted."
        ),
    )
    p_ov_json.add_argument(
        "--assembly", default=None, metavar="ASSEMBLY",
        help="Assembly name to assign to all loaded records (overrides any assembly_name in the JSON).",
    )
    p_ov_json.add_argument(
        "--site", dest="assembly", help=argparse.SUPPRESS
    )  # deprecated alias — keep for one release cycle, then remove
    p_ov_json.add_argument(
        "--db-tz", default="UTC", dest="db_tz",
        help="Timezone of commissioned_at / decommissioned_at in the DB (default: UTC)",
    )
    p_ov_json.add_argument(
        "--reprocess", action="store_true",
        help="Overwrite existing overview_records rows (upsert instead of skip).",
    )
    p_ov_json.add_argument("--dry-run", action="store_true",
                           help="Preview records without writing to the DB.")

    # populate overview-records-infer
    p_ov_infer = pop_sub.add_parser(
        "overview-records-infer",
        help=(
            "Infer housing/t0/assembly_name/duration/teb/bp for overview_records rows "
            "missing a assembly_name, via python_magnetrun."
        ),
    )
    _db_arg(p_ov_infer)
    p_ov_infer.add_argument(
        "--db-tz", default="UTC", dest="db_tz",
        help="Timezone of commissioned_at / decommissioned_at in the DB (default: UTC)",
    )
    p_ov_infer.add_argument(
        "--reprocess", action="store_true",
        help="Re-infer rows that already have a assembly_name (default: only NULL ones).",
    )
    p_ov_infer.add_argument(
        "--max-gap-seconds", type=float, default=60.0, dest="max_gap_seconds",
        help="Max real-time gap (seconds) between two pupitre-sharing overview_records "
             "for them to be merged as duplicates (default: 60.0).",
    )
    p_ov_infer.add_argument("--dry-run", action="store_true",
                            help="List rows that would be processed without writing to the DB.")

    # populate overview-records-from-operationaldata
    p_ov_ops = pop_sub.add_parser(
        "overview-records-from-operationaldata",
        help="Build overview_records rows with SQL over operationaldata (no file read).",
        description=(
            "One overview_records row per Overview file with stored t_start / t_end "
            "(populate operationaldata-metadata): sources by time overlap, teb/bp from "
            "op_run_scalars, mode from operationaldata. Replaced rows keep their hybrid "
            "(M8) source lists. "
            "Then merges pupitre duplicates, as overview-records-infer."
        ),
    )
    _db_arg(p_ov_ops)
    _assemblies_arg(p_ov_ops)
    p_ov_ops.add_argument(
        "--db-tz", default="UTC", dest="db_tz",
        help="Timezone of the stored timestamps (default: UTC, as overview_records.t0)",
    )
    p_ov_ops.add_argument("--reprocess", action="store_true",
                          help="Replace existing rows (default: skip them).")
    p_ov_ops.add_argument(
        "--max-gap-seconds", type=float, default=60.0, dest="max_gap_seconds",
        help="Max real-time gap (seconds) between two pupitre-sharing overview_records "
             "for them to be merged as duplicates (default: 60.0).",
    )
    p_ov_ops.add_argument("--dry-run", action="store_true",
                          help="Compute the rows without writing to the DB.")

    # ── hoop-stress ───────────────────────────────────────────────────────────
    hs_p = entity.add_parser("hoop-stress",
                             help="Compute and visualise per-part hoop-stress statistics.")
    hs_sub = hs_p.add_subparsers(dest="action", required=True,
                                  metavar="{compute,barchart,history,stats,fatigue,part-history}")

    hs_compute = hs_sub.add_parser(
        "compute",
        help="Compute hoop-stress time series, bin stats, and fatigue for experiments.",
    )
    _db_arg(hs_compute)
    _assemblies_arg(hs_compute)
    hs_compute.add_argument(
        "--magnet-type", default="all", choices=["H", "B", "S", "all"],
        dest="magnet_type",
        help="Coil type(s) to compute (default: all)",
    )
    hs_compute.add_argument(
        "--bins", default=None,
        help="Bin edges in MPa as a comma-separated list, e.g. '0,100,200,300,400,500,600' "
             "(default: 0–600 MPa in 100 MPa steps). "
             "Legacy pair format 'l1:h1,l2:h2,...' also accepted.",
    )
    hs_compute.add_argument(
        "--parquet-dir", default=None, dest="parquet_dir",
        help="Output directory for Parquet files (default: <db dir>/hoop_parquet)",
    )
    hs_compute.add_argument(
        "--geometries", default=None,
        help="Override geometry YAML directory",
    )
    hs_compute.add_argument(
        "--reprocess", action="store_true",
        help="Re-compute already-processed experiments, replacing all their "
             "hoop rows (stale experiments are always recomputed)",
    )
    hs_compute.add_argument(
        "--dry-run", action="store_true", dest="dry_run",
        help="Discover files but do not write to DB or disk",
    )
    hs_compute.add_argument(
        "--use-mrun", action="store_true", dest="use_mrun",
        help="Load files via python_magnetrun.MagnetRun.load_mrun()",
    )
    hs_compute.add_argument(
        "--records-base", default=str(_DEFAULT_RECORDS_BASE), dest="records_base",
        help=f"Root of the records tree (parent of --srv-subdir) "
             f"(default: {_DEFAULT_RECORDS_BASE})",
    )
    hs_compute.add_argument(
        "--srv-subdir", default=_DEFAULT_SRV_SUBDIR, dest="srv_subdir",
        help=f"Subdirectory of records-base for pupitre TXT files "
             f"(default: {_DEFAULT_SRV_SUBDIR})",
    )
    hs_compute.add_argument(
        "--quiet", action="store_true",
        help="Suppress per-file output",
    )

    hs_bar = hs_sub.add_parser(
        "barchart",
        help="Bar chart of hoop stress at given currents vs Rpe.",
    )
    _hs_shared_args(hs_bar)
    hs_bar.add_argument(
        "--i-h", type=float, default=20000.0, dest="i_h",
        help="Helix current [A] (default: 20000)",
    )
    hs_bar.add_argument(
        "--i-b", type=float, default=0.0, dest="i_b",
        help="Bitter current [A] (default: 0)",
    )
    hs_bar.add_argument(
        "--i-s", type=float, default=0.0, dest="i_s",
        help="Supra current [A] (default: 0)",
    )

    hs_hist = hs_sub.add_parser(
        "history",
        help="Hoop stress vs time from a pupitre file (normalised plot).",
    )
    _hs_shared_args(hs_hist)
    _hs_pupitre_args(hs_hist)

    hs_stats = hs_sub.add_parser(
        "stats",
        help="Descriptive statistics of hoop stress time series.",
    )
    _hs_shared_args(hs_stats)
    _hs_pupitre_args(hs_stats)
    hs_stats.add_argument(
        "--output", default=None,
        help="Save stats table to CSV (default: print only)",
    )

    hs_fat = hs_sub.add_parser(
        "fatigue",
        help="Rainflow cycle counting on hoop stress time series.",
    )
    _hs_shared_args(hs_fat)
    _hs_pupitre_args(hs_fat)
    hs_fat.add_argument(
        "--bins", type=int, default=15,
        help="Number of histogram bins (default: 15)",
    )

    hs_parthist = hs_sub.add_parser(
        "part-history",
        help="Aggregate a part's hoop-stress bin-stats/fatigue and persist its "
             "concatenated raw time series across every experiment it served in.",
    )
    _db_arg(hs_parthist)
    hs_parthist.add_argument("part_name", help="DB part name (parts.name)")
    hs_parthist.add_argument(
        "--parquet-dir", default=None, dest="parquet_dir",
        help="Directory hoop-stress Parquet files live in, and where "
             "parts/<part_name>.parquet is written (default: <db dir>/hoop_parquet)",
    )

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
