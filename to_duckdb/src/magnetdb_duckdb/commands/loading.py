"""Validation and loading of magnet and assembly JSON files (``magnet add``, ``assembly add``)."""

import sys
from pathlib import Path

import duckdb

from magnetdb_duckdb.crud import (
    _log_operation,
    infer_magnet_type,
    insert_assembly,
    insert_assembly_magnets,
    insert_experiments,
    insert_magnet,
    insert_magnet_parts,
    insert_material,
    insert_part,
    load_json,
    parse_timestamp,
    resolve_assembled_at,
    resolve_manufactured_at,
    retired_magnet_errors,
)
from magnetdb_duckdb.magnet_geometry import refresh_geometry_problem
from magnetdb_duckdb.schema import COIL_TYPES, ensure_schema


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
