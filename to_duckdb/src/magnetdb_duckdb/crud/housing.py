"""Housing configurations: derivation from python_magnetrun, sync, export, view."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from magnetdb_duckdb.crud.common import _log_operation, _table_exists, exists

_COIL_TO_SUFFIX: dict[str, str] = {"Insert": "H", "Bitter": "B"}
_SUFFIX_TO_COIL: dict[str, str] = {v: k for k, v in _COIL_TO_SUFFIX.items()}
_H_UCOILS: list[str] = [f"Ucoil{i}" for i in range(1, 15)]
_B_UCOILS: list[str] = ["Ucoil15", "Ucoil16"]

_PIGBROTHER_FORMULA_MAP: dict[str, dict] = {
    "Courants_Alimentations/Référence_GR1": {
        "formula": "Courants_Alimentations/Référence_GR1 = Référence_A1 + Référence_A2",
        "symbol": "I_ref_GR1",
        "unit": "ampere",
        "label": "GR1 Reference Current",
        "description": "Group 1 reference current sum from power supply outputs",
    },
    "Courants_Alimentations/Référence_GR2": {
        "formula": "Courants_Alimentations/Référence_GR2 = Référence_A3 + Référence_A4",
        "symbol": "I_ref_GR2",
        "unit": "ampere",
        "label": "GR2 Reference Current",
        "description": "Group 2 reference current sum from power supply outputs",
    },
}


def view_housing_configs(con) -> None:
    rows = con.execute(
        "SELECT name, formats FROM housing_config ORDER BY name"
    ).fetchall()
    if not rows:
        print("No housing configs in database.")
        return
    print(f"{'Name':<12} Formats")
    print("-" * 50)
    for name, formats in rows:
        fmts = ", ".join(formats) if formats else "—"
        print(f"{name:<12} {fmts}")


def view_housing_config(con, name: str, at: datetime | None = None) -> None:
    """Print a housing config and its versions.

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Open DuckDB connection.
    name : str
        Housing name.
    at : datetime, optional
        Timezone-aware time whose version in force is marked ``*``
        (default: now).
    """
    row = con.execute(
        "SELECT name, coil_assignment, formats, extra_config "
        "FROM housing_config WHERE name = ?",
        [name],
    ).fetchone()
    if not row:
        print(f"Housing config '{name}' not found.")
        return
    print(f"Housing: {row[0]}")
    print(f"  formats        : {', '.join(row[2]) if row[2] else '—'}")
    assignment = row[1] or {}
    if assignment:
        print("  coil_assignment:")
        for coil, gr in assignment.items():
            print(f"    {coil} → {gr}")
    extra = row[3]
    if extra:
        if isinstance(extra, str):
            extra = json.loads(extra)
        if isinstance(extra, dict):
            for k, v in extra.items():
                print(f"  {k}: {v}")
    if not _table_exists(con, "housing_config_versions"):
        print("  versions: table missing in this database — run `magnetdb.py housing sync`")
        return
    versions = con.execute(
        "SELECT name, valid_from, overrides, comment FROM housing_config_versions "
        "WHERE housing = ? ORDER BY valid_from",
        [name],
    ).fetchall()
    if versions:
        paris = ZoneInfo("Europe/Paris")
        when = at or datetime.now(UTC)
        active = None
        for v_name, valid_from, _, _ in versions:
            if valid_from <= when:
                active = v_name
        print(f"  versions (* = in force at {when.astimezone(paris).isoformat(timespec='seconds')}):")
        for v_name, valid_from, overrides, comment in versions:
            mark = "*" if v_name == active else " "
            wiring = json.loads(overrides) or "base wiring"
            print(f"  {mark} {v_name:<12} from {valid_from.astimezone(paris).isoformat()}  {wiring}")
            if comment:
                print(f"      {comment}")


def _derive_housing_config_dict(
    name: str,
    coil_assignment: dict[str, str],
    formats: list[str],
    extra_config: dict | None,
) -> dict[str, Any]:
    """Derive a full housing-config dict from a ``coil_assignment`` mapping.

    Parameters
    ----------
    name:
        Housing identifier, e.g. ``"M9"``.
    coil_assignment:
        ``{"Insert": "GR1", "Bitter": "GR2"}`` or vice-versa.  A single-group
        housing has only a ``GR1`` entry (e.g. ``{"Bitter": "GR1"}`` for M5);
        its GR2 fields are then left empty (``""`` / ``[]``) and only GR1
        formulas are emitted.
    formats:
        List of supported format names (``"pupitre"``, ``"pigbrother"``, …).
    extra_config:
        Optional dict of extra/override fields stored verbatim (hybrid fields
        for M8: ``reference_gr{1,2}_hybrid``, ``hybrid_formula_map``, …;
        ``voltage_channels_gr1`` for single-group housings).

    Returns
    -------
    dict
        Ready to serialise as ``<name>-housing-config.json``.
    """
    gr_to_coil = {gr: coil for coil, gr in coil_assignment.items()}
    gr1_coil = gr_to_coil["GR1"]
    gr2_coil = gr_to_coil.get("GR2")
    s1 = _COIL_TO_SUFFIX[gr1_coil]
    s2 = _COIL_TO_SUFFIX[gr2_coil] if gr2_coil else ""

    def _gr2(base: str) -> str:
        """Return ``base + s2``, or ``""`` for a single-group housing."""
        return f"{base}{s2}" if s2 else ""

    gr1_ucoils = _H_UCOILS if gr1_coil == "Insert" else _B_UCOILS
    if gr2_coil:
        gr2_ucoils = _H_UCOILS if gr2_coil == "Insert" else _B_UCOILS
    else:
        gr2_ucoils = []

    label1 = f"{gr1_coil} Coil Current"
    label2 = f"{gr2_coil} Coil Current"
    desc1 = f"{'Upper' if s1 == 'H' else 'Lower'} coil current sum from DCCT sensors"
    desc2 = f"{'Upper' if s2 == 'H' else 'Lower'} coil current sum from DCCT sensors"

    pupitre_formula_map = {
        f"I{s1}": {
            "formula": f"I{s1} = Idcct1 + Idcct2",
            "symbol": f"I_{s1}",
            "unit": "ampere",
            "label": label1,
            "description": desc1,
        },
    }
    if s2:
        pupitre_formula_map[f"I{s2}"] = {
            "formula": f"I{s2} = Idcct3 + Idcct4",
            "symbol": f"I_{s2}",
            "unit": "ampere",
            "label": label2,
            "description": desc2,
        }

    pigbrother_formula_map = (
        _PIGBROTHER_FORMULA_MAP if "pigbrother" in formats else {}
    )
    if not s2:
        pigbrother_formula_map = {
            k: v for k, v in pigbrother_formula_map.items() if not k.endswith("_GR2")
        }

    cfg: dict[str, Any] = {
        "name": name,
        "formats": formats,
        "reference_gr1_current": f"I{s1}",
        "reference_gr2_current": _gr2("I"),
        "reference_gr1_flow": f"Flow{s1}",
        "reference_gr2_flow": _gr2("Flow"),
        "reference_gr1_rpm": f"Rpm{s1}",
        "reference_gr2_rpm": _gr2("Rpm"),
        "reference_gr1_pin": f"HP{s1}",
        "reference_gr2_pin": _gr2("HP"),
        "voltage_channels_gr1": gr1_ucoils,
        "voltage_channels_gr2": gr2_ucoils,
        "reference_gr1_voltage": f"U{s1}",
        "reference_gr2_voltage": _gr2("U"),
        "pupitre_formula_map": pupitre_formula_map,
        "pigbrother_formula_map": pigbrother_formula_map,
        "hybrid_formula_map": {},
        "hybrid_voltage_mask_map": {},
    }

    if extra_config:
        cfg.update(extra_config)

    return cfg


def _housing_config_data_from_magnetrun(housing_name: str) -> dict:
    """Load and convert a bundled python_magnetrun housing config to DB insert format.

    Uses ``python_magnetrun.housing_config.get_bundled_housing_config_path`` to
    locate the JSON file for *housing_name* (e.g. ``"M8"``, ``"M9"``, ``"M10"``),
    then derives the compact ``coil_assignment`` from the ``reference_gr1_current``
    field (suffix ``"H"`` → Insert, ``"B"`` → Bitter).

    Single-group housings (empty ``reference_gr2_current``, e.g. M5 = Bitter
    only, M7 = Insert only) get a one-entry ``coil_assignment`` and their
    ``voltage_channels_gr1`` is preserved in ``extra_config``.

    Parameters
    ----------
    housing_name : str
        Housing identifier matching a bundled JSON, e.g. ``"M9"``.

    Returns
    -------
    dict
        Dict with ``name``, ``coil_assignment``, ``formats`` and
        ``extra_config`` keys, ready for :func:`insert_housing_config`.

    Raises
    ------
    ImportError
        If ``python_magnetrun`` is not installed.
    ValueError
        If no bundled JSON exists for *housing_name* or the suffix cannot be
        mapped to a coil type.
    """
    try:
        from python_magnetrun.housing_config import get_bundled_housing_config_path
    except ImportError as exc:
        raise ImportError(
            "python_magnetrun is not installed — cannot auto-create housing config."
        ) from exc

    json_path = get_bundled_housing_config_path(housing_name)
    if not json_path.exists():
        raise ValueError(
            f"No bundled housing config for '{housing_name}' in python_magnetrun. "
            f"Expected: {json_path}"
        )

    raw = json.loads(json_path.read_text(encoding="utf-8"))

    gr1_current = raw.get("reference_gr1_current", "")
    suffix = gr1_current[-1] if gr1_current else ""
    gr1_coil = _SUFFIX_TO_COIL.get(suffix)
    if gr1_coil is None:
        raise ValueError(
            f"Cannot infer coil_assignment for '{housing_name}': "
            f"reference_gr1_current={gr1_current!r} has unknown suffix {suffix!r}. "
            f"Expected one of {list(_SUFFIX_TO_COIL)}"
        )
    extra: dict = {}
    if raw.get("reference_gr2_current"):
        gr2_coil = "Bitter" if gr1_coil == "Insert" else "Insert"
        coil_assignment = {gr1_coil: "GR1", gr2_coil: "GR2"}
    else:
        # Single-group housing: keep its actual Ucoil wiring, which differs
        # from the generic per-coil defaults used by the export.
        coil_assignment = {gr1_coil: "GR1"}
        extra["voltage_channels_gr1"] = list(raw.get("voltage_channels_gr1", []))

    for key in (
        "reference_gr1_hybrid",
        "reference_gr2_hybrid",
        "hybrid_formula_map",
        "hybrid_voltage_mask_map",
    ):
        val = raw.get(key)
        if val:
            extra[key] = val

    return {
        "name": housing_name,
        "coil_assignment": coil_assignment,
        "formats": list(raw.get("formats", [])),
        "extra_config": extra or None,
    }


def insert_housing_config_from_magnetrun(
    con, housing_name: str, verbose: bool = True
) -> None:
    """Insert a housing_config row loaded from the python_magnetrun bundled JSON.

    This is the preferred way to populate M8, M9, and M10 configs: the JSON
    files inside the ``python_magnetrun`` package are the authoritative source.
    The function is idempotent — it skips silently if the row already exists.
    The JSON ``versions`` (wiring changes over time) are then inserted into
    ``housing_config_versions``, skipping those already present by name, so
    re-running it on an existing database adds new versions only.

    Parameters
    ----------
    con:
        Open DuckDB connection.
    housing_name:
        Housing identifier matching a bundled JSON, e.g. ``"M9"``.
    verbose:
        Print a status line when inserting.

    Raises
    ------
    ImportError
        If ``python_magnetrun`` is not installed.
    ValueError
        If no bundled JSON is found for *housing_name*.
    """
    try:
        if exists(con, "housing_config", housing_name):
            if verbose:
                print(f"  ~ housing_config  {housing_name}  (already exists, skipped)")
        else:
            data = _housing_config_data_from_magnetrun(housing_name)
            insert_housing_config(con, data, verbose=verbose)
        _insert_housing_config_versions(con, housing_name, verbose=verbose)
        _log_operation(con, "insert", "housing_config", housing_name)
    except Exception as exc:
        _log_operation(con, "insert", "housing_config", housing_name, status="error", details={"error": str(exc)})
        raise


def _insert_housing_config_versions(con, housing_name: str, verbose: bool = True) -> None:
    """Insert the bundled JSON's wiring versions of *housing_name*; existing names are skipped."""
    from python_magnetrun.housing_config import (
        HousingConfig,
        get_bundled_housing_config_path,
    )

    raw = json.loads(
        get_bundled_housing_config_path(housing_name).read_text(encoding="utf-8")
    )
    # from_dict validates the versions (keys, override fields, valid_from offset)
    for v in HousingConfig.from_dict(raw).versions:
        if exists(con, "housing_config_versions", v["name"]):
            continue
        con.execute(
            """
            INSERT INTO housing_config_versions
                (name, housing, valid_from, overrides, comment)
            VALUES (?, ?, CAST(? AS TIMESTAMPTZ), ?, ?)
            """,
            [
                v["name"],
                housing_name,
                v["valid_from"],
                json.dumps(v["overrides"]),
                v.get("comment"),
            ],
        )
        if verbose:
            print(f"  + housing_config_versions  {v['name']}  from {v['valid_from']}")


def sync_housing_config_from_magnetrun(
    con, housing: str | None = None, dry_run: bool = False, verbose: bool = True
) -> dict:
    """Bring ``housing_config`` / ``housing_config_versions`` up to date with the bundled JSON.

    Missing housings and missing versions (by name) are inserted. A version
    present in both whose ``housing``, ``valid_from``, ``overrides`` or
    ``comment`` differs is reported, never overwritten: specs and magnet
    parts may rely on it. Existing ``housing_config`` rows are not compared.

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Open DuckDB connection (read-only is enough with *dry_run*).
    housing : str, optional
        Housing to sync; all bundled housings when ``None``.
    dry_run : bool, optional
        Only report; write nothing (no ``operation_log`` row either).
    verbose : bool, optional
        Print what is added and what differs.

    Returns
    -------
    dict
        ``{"housings_added": [...], "versions_added": [...],
        "versions_differing": [{"name", "field", "db", "json"}, ...]}``.
    """
    from python_magnetrun.housing_config import (
        HOUSING_CONFIGS,
        HousingConfig,
        get_bundled_housing_config_path,
    )

    result: dict = {"housings_added": [], "versions_added": [], "versions_differing": []}
    for name in [housing] if housing else sorted(HOUSING_CONFIGS):
        try:
            raw = json.loads(get_bundled_housing_config_path(name).read_text(encoding="utf-8"))
            versions = HousingConfig.from_dict(raw).versions  # validated
            housing_added = not exists(con, "housing_config", name)
            # a pre-versions database (read-only dry run) has no versions table yet
            has_table = _table_exists(con, "housing_config_versions")
            added = [v["name"] for v in versions
                     if not has_table or not exists(con, "housing_config_versions", v["name"])]
            differing = []
            for v in versions if has_table else ():
                row = con.execute(
                    "SELECT housing, valid_from, overrides, comment "
                    "FROM housing_config_versions WHERE name = ?",
                    [v["name"]],
                ).fetchone()
                if row is None:
                    continue
                in_db = {"housing": row[0], "valid_from": row[1],
                         "overrides": json.loads(row[2]), "comment": row[3]}
                in_json = {"housing": name, "valid_from": datetime.fromisoformat(v["valid_from"]),
                           "overrides": v["overrides"], "comment": v.get("comment")}
                differing += [
                    {"name": v["name"], "field": field, "db": str(in_db[field]), "json": str(in_json[field])}
                    for field in in_db
                    if in_db[field] != in_json[field]
                ]
            if housing_added:
                result["housings_added"].append(name)
            result["versions_added"] += added
            result["versions_differing"] += differing
            if verbose:
                for d in differing:
                    print(f"  ! housing_config_versions  {d['name']}  {d['field']}: "
                          f"DB {d['db']} ≠ JSON {d['json']} (not changed)")
            if dry_run:
                if verbose:
                    print(f"  ~ housing_config  {name}  dry run: "
                          f"{'add housing, ' if housing_added else ''}add versions {added}")
                continue
            if housing_added:
                insert_housing_config(con, _housing_config_data_from_magnetrun(name), verbose=verbose)
            _insert_housing_config_versions(con, name, verbose=verbose)
            _log_operation(
                con, "sync", "housing_config", name,
                details={"housing_added": housing_added, "versions_added": added,
                         "versions_differing": differing},
            )
        except Exception as exc:
            if not dry_run:
                _log_operation(con, "sync", "housing_config", name, status="error",
                               details={"error": str(exc)})
            raise
    return result


def insert_housing_config(con, data: dict, verbose: bool = True) -> None:
    """Insert or replace a housing_config row.

    Parameters
    ----------
    data:
        Dict with keys:

        - ``name`` (str) — housing identifier, e.g. ``"M9"``
        - ``coil_assignment`` (dict) — ``{"Insert": "GR1", "Bitter": "GR2"}``
        - ``formats`` (list[str]) — e.g. ``["pupitre", "pigbrother"]``
        - ``extra_config`` (dict | None) — optional hybrid/override fields
    """
    name = data["name"]
    con.execute(
        """
        INSERT OR REPLACE INTO housing_config
            (name, coil_assignment, formats, extra_config)
        VALUES (?, ?, ?, ?)
        """,
        [
            name,
            data["coil_assignment"],
            data["formats"],
            json.dumps(data["extra_config"]) if data.get("extra_config") else None,
        ],
    )
    if verbose:
        print(f"  + housing_config  {name}  {data['coil_assignment']}")


def export_housing_config_json(
    con, name: str, output_dir: str | Path = "."
) -> Path:
    """Write ``<output_dir>/<name>-housing-config.json`` from the DB rows.

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Open DuckDB connection.
    name : str
        Housing identifier, e.g. ``"M8"``.
    output_dir : str or :class:`~pathlib.Path`, optional
        Destination directory (default: current directory).

    Returns
    -------
    :class:`~pathlib.Path`
        Path of the written file. Its ``versions`` list comes from
        ``housing_config_versions`` (ordered by ``valid_from``, written in
        Europe/Paris time whatever the session time zone); the key is
        omitted when the housing has no version.

    Raises
    ------
    ValueError
        If no ``housing_config`` row exists for *name*.
    """
    cfg_dict = _housing_config_dict(con, name)
    dest = Path(output_dir) / f"{name}-housing-config.json"
    with open(dest, "w") as fh:
        json.dump(cfg_dict, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    print(f"  Wrote {dest}")
    return dest


def _housing_config_dict(con, name: str) -> dict[str, Any]:
    """Return the full housing-config dict of *name* (DB rows + versions), as in the bundled JSON."""
    row = con.execute(
        "SELECT coil_assignment, formats, extra_config FROM housing_config WHERE name = ?",
        [name],
    ).fetchone()
    if row is None:
        raise ValueError(f"No housing_config row found for {name!r}")

    coil_assignment, formats, extra_config_raw = row
    extra_config = json.loads(extra_config_raw) if extra_config_raw else None

    cfg_dict = _derive_housing_config_dict(
        name, dict(coil_assignment), list(formats), extra_config
    )

    versions = []
    for v_name, valid_from, overrides, comment in con.execute(
        "SELECT name, valid_from, overrides, comment FROM housing_config_versions "
        "WHERE housing = ? ORDER BY valid_from",
        [name],
    ).fetchall():
        version = {
            "name": v_name,
            # valid_from = local time of the first file with that wiring
            "valid_from": valid_from.astimezone(ZoneInfo("Europe/Paris")).isoformat(),
        }
        if comment is not None:
            version["comment"] = comment
        version["overrides"] = json.loads(overrides)
        versions.append(version)
    if versions:
        cfg_dict["versions"] = versions
    return cfg_dict
