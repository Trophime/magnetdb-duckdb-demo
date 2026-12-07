"""Parts: insert, update, view, and the check of their stored geometry."""

from magnetdb_duckdb.crud.common import (
    _apply_update,
    _log_operation,
    _print_status_history,
    _valid_lifecycle_status,
    exists,
    load_geometry_json,
)
from magnetdb_duckdb.crud.dates import resolve_manufactured_at
from magnetdb_duckdb.enums import LifecycleStatus


def _check_material_exists(con, material_name: str | None) -> None:
    """Raise ValueError if *material_name* is set but not in ``materials`` (no FK enforces it)."""
    if material_name and con.execute(
        "SELECT 1 FROM materials WHERE name = ?", [material_name]
    ).fetchone() is None:
        raise ValueError(
            f"Material '{material_name}' not found — add it with "
            "'material add' first, or fix the JSON."
        )


def insert_part(con, part: dict, verbose: bool = True) -> None:
    """Insert a part row; skip silently if it already exists.

    ``part`` may carry ``material_name`` (seeds format) or a nested
    ``material.name`` dict (JSON-export format). ``manufactured_at`` comes
    from :func:`resolve_manufactured_at`: the JSON value, else the date
    coded in the name (printing a ``[WARN]``); a part with neither raises
    ``ValueError`` and is not inserted.
    """
    name = part["name"]
    try:
        if exists(con, "parts", name):
            if verbose:
                print(f"  ~ part      {name}  (already exists, skipped)")
            _log_operation(con, "insert", "parts", name)
            return
        material_name = part.get("material_name") or (part.get("material") or {}).get("name")
        _check_material_exists(con, material_name)
        manufactured_at, warnings = resolve_manufactured_at(part)
        for warning in warnings:
            print(warning)
        geometry_data = part.get("geometry_data") or load_geometry_json(part.get("geometry") or part.get("geometry_config"))
        status = _valid_lifecycle_status(part.get("status") or LifecycleStatus.IN_STOCK.value)
        con.execute(
            """
            INSERT INTO parts
                (name, type, status, material_name, geometry, geometry_data, cad, design_office_reference, manufactured_at)
            VALUES (?,?,?,?,?,?,?,?,?)
            """,
            [
                name,
                part.get("type"),
                status,
                material_name,
                part.get("geometry") or None,
                geometry_data,
                part.get("cad") or None,
                part.get("design_office_reference") or None,
                manufactured_at,
            ],
        )
        if verbose:
            print(f"  + part      {name}  [{part.get('type', '?')}]  {status}")
        _log_operation(con, "insert", "parts", name)
    except Exception as exc:
        _log_operation(con, "insert", "parts", name, status="error", details={"error": str(exc)})
        raise


def update_part_from_json(con, data: dict, dry_run: bool = False, verbose: bool = True) -> None:
    """Refresh a part's descriptive/geometry fields from a JSON payload.

    Only keys present in *data* are considered; a key absent from *data*
    leaves the corresponding column untouched — this is a partial refresh,
    not a full re-sync. ``name``, ``type``, ``status``, and
    ``status_history`` are never touched here; see
    :func:`update_part_status` for lifecycle changes.

    Only fields whose value actually changes are written. They are logged
    as ``{field: [old, new]}`` in ``operation_log``; a change of
    ``material_name`` or ``geometry_data`` (compared on content, not on the
    ``geometry`` path) marks the hoop-stress results of every assembly
    containing the part stale (see :mod:`impact`). Correcting the material
    of a part already linked to a magnet is supported.

    When ``geometry_data`` is in the update, the geometry of every magnet
    holding the part is rebuilt (see :mod:`magnet_geometry`) and its
    ``magnets.geometry_problem`` refreshed, in the same transaction. The
    update is refused if a magnet that could be rebuilt before no longer
    can (not checked on a dry run).

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Open DuckDB connection.
    data : dict
        Part dict; only ``material_name``/``material.name``, ``geometry``,
        ``geometry_data``, ``cad``, and ``design_office_reference`` are
        consulted. ``geometry_data`` is recomputed via
        :func:`load_geometry_json` when ``geometry``/``geometry_config`` is
        present but ``geometry_data`` itself is not.
    dry_run : bool, optional
        When ``True``, report which fields would change, and what would
        become stale, without writing.
    verbose : bool, optional
        Print status lines.

    Returns
    -------
    None

    Raises
    ------
    ValueError
        If the part is not found, *data* sets ``material_name`` to a name
        not present in ``materials``, or the new ``geometry_data`` breaks a
        magnet's geometry.
    """
    name = data["name"]
    if not exists(con, "parts", name):
        raise ValueError(f"Part '{name}' not found in DB — nothing to update.")

    fields: dict = {}
    if "material_name" in data or "material" in data:
        material_name = data.get("material_name") or (data.get("material") or {}).get("name")
        _check_material_exists(con, material_name)
        fields["material_name"] = material_name
    if "geometry" in data:
        fields["geometry"] = data.get("geometry") or None
    if "geometry_data" in data:
        fields["geometry_data"] = data.get("geometry_data") or None
    elif "geometry" in data or "geometry_config" in data:
        fields["geometry_data"] = load_geometry_json(data.get("geometry") or data.get("geometry_config"))
    if "cad" in data:
        fields["cad"] = data.get("cad") or None
    if "design_office_reference" in data:
        fields["design_office_reference"] = data.get("design_office_reference") or None

    if not fields:
        if verbose:
            print(f"  ~ part      {name}  (no descriptive fields in JSON, nothing to update)")
        return

    after_write = None
    if "geometry_data" in fields and not dry_run:
        from magnetdb_duckdb.magnet_geometry import geometry_problem, refresh_geometry_problem

        holders = [r[0] for r in con.execute(
            "SELECT DISTINCT magnet_name FROM magnet_parts WHERE part_name = ? ORDER BY magnet_name", [name]
        ).fetchall()]
        rebuilt_before = {m for m in holders if geometry_problem(con, m) is None}

        def after_write(con):
            for magnet in holders:
                problem = refresh_geometry_problem(con, magnet)
                if problem and magnet in rebuilt_before:
                    raise ValueError(
                        f"Part '{name}': the new geometry_data breaks magnet '{magnet}' "
                        f"({problem}) — nothing written."
                    )

    _apply_update(
        con, "parts", "name = ?", [name], fields, record_name=name, impact_key=name,
        label=f"part      {name}", dry_run=dry_run, verbose=verbose, after_write=after_write,
    )


def check_geometry_data(con, name: str | None = None) -> list[dict]:
    """Return one status dict per magnet (and its parts) describing geometry_data coverage.

    Each dict has the keys:

    ``magnet``
        Magnet name.
    ``magnet_has_geometry``
        True when ``magnets.geometry_data IS NOT NULL``.
    ``parts``
        List of ``{"name": str, "type": str, "has_geometry": bool}`` for every
        linked part, ordered by rank.
    ``parts_ok``
        Number of parts with ``geometry_data IS NOT NULL``.
    ``parts_total``
        Total number of linked parts.

    Parameters
    ----------
    con  : open DuckDB connection
    name : restrict to one magnet; ``None`` checks all magnets
    """
    if name:
        magnet_rows = con.execute(
            "SELECT name, geometry_data IS NOT NULL FROM magnets WHERE name = ?",
            [name],
        ).fetchall()
    else:
        magnet_rows = con.execute(
            "SELECT name, geometry_data IS NOT NULL FROM magnets ORDER BY name"
        ).fetchall()

    results = []
    for magnet_name, magnet_has_geo in magnet_rows:
        part_rows = con.execute(
            """
            SELECT p.name, p.type, p.geometry_data IS NOT NULL
            FROM magnet_parts mp
            JOIN parts p ON p.name = mp.part_name
            WHERE mp.magnet_name = ?
            ORDER BY mp.rank
            """,
            [magnet_name],
        ).fetchall()
        parts = [{"name": pn, "type": pt, "has_geometry": bool(hg)} for pn, pt, hg in part_rows]
        results.append({
            "magnet":              magnet_name,
            "magnet_has_geometry": bool(magnet_has_geo),
            "parts":               parts,
            "parts_ok":            sum(1 for p in parts if p["has_geometry"]),
            "parts_total":         len(parts),
        })
    return results


def print_geometry_check(results: list[dict]) -> None:
    """Print a human-readable geometry_data coverage report."""
    if not results:
        print("No magnets found.")
        return

    for r in results:
        magnet_ok = "✓" if r["magnet_has_geometry"] else "✗"
        parts_ok  = r["parts_ok"]
        parts_tot = r["parts_total"]
        status    = "OK" if r["magnet_has_geometry"] and parts_ok == parts_tot else "INCOMPLETE"
        print(f"[{status}] {r['magnet']}  assembly={magnet_ok}  parts={parts_ok}/{parts_tot}")
        for p in r["parts"]:
            mark = "✓" if p["has_geometry"] else "✗"
            print(f"        {mark} {p['name']}  ({p['type']})")


def view_parts(
    con,
    type_filter: str | None = None,
    status_filter: str | None = None,
) -> None:
    conditions, params = [], []
    if type_filter:
        conditions.append("type = ?")
        params.append(type_filter)
    if status_filter:
        conditions.append("status = ?")
        params.append(status_filter)
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    rows = con.execute(
        f"SELECT name, type, status FROM parts {where} ORDER BY name", params
    ).fetchall()
    if not rows:
        parts = []
        if type_filter:
            parts.append(f"type '{type_filter}'")
        if status_filter:
            parts.append(f"status '{status_filter}'")
        qualifier = " matching " + ", ".join(parts) if parts else ""
        print(f"No parts{qualifier} in database.")
        return
    print(f"{'Name':<30} {'Type':<10} Status")
    print("-" * 55)
    for name, type_, status in rows:
        print(f"{name:<30} {type_ or '?':<10} {status or ''}")


def view_part(con, name: str) -> None:
    row = con.execute(
        "SELECT name, type, status, material_name, design_office_reference, status_history "
        "FROM parts WHERE name = ?",
        [name],
    ).fetchone()
    if not row:
        print(f"Part '{name}' not found.")
        return
    print(f"Part  : {row[0]}")
    print(f"  type    : {row[1] or '?'}")
    print(f"  status  : {row[2] or ''}")
    print(f"  material: {row[3] or ''}")
    print(f"  ref     : {row[4] or ''}")
    _print_status_history(row[5])
