"""Materials: insert, update, view, delete."""

from magnetdb_duckdb.crud.common import _apply_update, _log_operation, exists


def insert_material(con, mat: dict, verbose: bool = True) -> None:
    """Insert a material row; skip silently if it already exists."""
    name = mat["name"]
    try:
        if exists(con, "materials", name):
            if verbose:
                print(f"  ~ material  {name}  (already exists, skipped)")
            _log_operation(con, "insert", "materials", name)
            return
        con.execute(
            "INSERT INTO materials VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [
                name,
                mat.get("description") or None,
                mat.get("nuance") or None,
                mat.get("t_ref"),
                mat.get("volumic_mass"),
                mat.get("specific_heat"),
                mat.get("alpha"),
                mat.get("electrical_conductivity"),
                mat.get("thermal_conductivity"),
                mat.get("magnet_permeability"),
                mat.get("young"),
                mat.get("poisson"),
                mat.get("expansion_coefficient"),
                mat.get("rpe"),
            ],
        )
        if verbose:
            print(f"  + material  {name}  [{mat.get('nuance', '?')}]")
        _log_operation(con, "insert", "materials", name)
    except Exception as exc:
        _log_operation(con, "insert", "materials", name, status="error", details={"error": str(exc)})
        raise


_MATERIAL_UPDATE_FIELDS = (
    "description", "nuance", "t_ref", "volumic_mass", "specific_heat", "alpha",
    "electrical_conductivity", "thermal_conductivity", "magnet_permeability",
    "young", "poisson", "expansion_coefficient", "rpe",
)


def update_material_from_json(con, data: dict, dry_run: bool = False, verbose: bool = True) -> None:
    """Correct a material's properties from a JSON payload.

    Takes the same JSON as ``material add``. Only keys present in *data* are
    considered, and only fields whose value actually changes are written;
    they are logged as ``{field: [old, new]}`` in ``operation_log``. A change
    of any property (not of the free-text ``description``) marks the
    hoop-stress results of every assembly containing a part made of this
    material stale (see :mod:`impact`).

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Open DuckDB connection.
    data : dict
        Material dict with ``name`` and any of ``description``, ``nuance``,
        ``t_ref`` [K], ``volumic_mass`` [kg/m3], ``specific_heat``
        [J/(kg.K)], ``alpha`` [1/K], ``electrical_conductivity`` [S/m],
        ``thermal_conductivity`` [W/(m.K)], ``magnet_permeability``,
        ``young`` [Pa], ``poisson``, ``expansion_coefficient`` [1/K],
        ``rpe`` [Pa].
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
        If the material is not found.
    """
    name = data["name"]
    if not exists(con, "materials", name):
        raise ValueError(f"Material '{name}' not found in DB — nothing to update.")

    fields = {
        f: (data.get(f) or None) if f in ("description", "nuance") else data.get(f)
        for f in _MATERIAL_UPDATE_FIELDS if f in data
    }
    if not fields:
        if verbose:
            print(f"  ~ material  {name}  (no property in JSON, nothing to update)")
        return

    _apply_update(
        con, "materials", "name = ?", [name], fields, record_name=name, impact_key=name,
        label=f"material  {name}", dry_run=dry_run, verbose=verbose,
    )


def view_materials(con, nuance_filter: str | None = None) -> None:
    conditions, params = [], []
    if nuance_filter:
        conditions.append("nuance = ?")
        params.append(nuance_filter)
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    rows = con.execute(
        f"SELECT name, nuance, t_ref FROM materials {where} ORDER BY name", params
    ).fetchall()
    if not rows:
        qualifier = f" with nuance '{nuance_filter}'" if nuance_filter else ""
        print(f"No materials{qualifier} in database.")
        return
    print(f"{'Name':<30} {'Nuance':<15} t_ref")
    print("-" * 55)
    for name, nuance, t_ref in rows:
        print(f"{name:<30} {nuance or '?':<15} {t_ref or ''}")


def view_material(con, name: str) -> None:
    row = con.execute(
        "SELECT name, description, nuance, t_ref, volumic_mass, specific_heat, alpha, "
        "electrical_conductivity, thermal_conductivity, magnet_permeability, "
        "young, poisson, expansion_coefficient, rpe "
        "FROM materials WHERE name = ?",
        [name],
    ).fetchone()
    if not row:
        print(f"Material '{name}' not found.")
        return
    labels = [
        "description", "nuance", "t_ref", "volumic_mass", "specific_heat", "alpha",
        "electrical_conductivity", "thermal_conductivity", "magnet_permeability",
        "young", "poisson", "expansion_coefficient", "rpe",
    ]
    print(f"Material: {row[0]}")
    for label, value in zip(labels, row[1:]):
        if value is not None and value != "":
            print(f"  {label:<26}: {value}")


def delete_material(con, name: str) -> None:
    try:
        if not exists(con, "materials", name):
            print(f"Material '{name}' not found.")
            _log_operation(con, "delete", "materials", name)
            return
        ref = con.execute(
            "SELECT name FROM parts WHERE material_name = ? LIMIT 1", [name]
        ).fetchone()
        if ref:
            print(f"Error: material '{name}' is referenced by part '{ref[0]}'. Remove the part first.")
            _log_operation(con, "delete", "materials", name)
            return
        con.execute("DELETE FROM materials WHERE name = ?", [name])
        print(f"Deleted material '{name}'.")
        _log_operation(con, "delete", "materials", name)
    except Exception as exc:
        _log_operation(con, "delete", "materials", name, status="error", details={"error": str(exc)})
        raise
