"""
etl_spec.py
===========
Pupitre ETL spec of an assembly at a housing-config version, built from
DuckDB (PLAN_pupitre_etl_spec.md, step 5).

- The housing part comes from ``housing_config`` + ``housing_config_versions``
  resolved at the file start (``HousingConfig.at``), then the missing-type
  rule drops the electrical fields of a magnet type absent from the assembly.
- An insert's wiring is derived from its helix count (pair layout, taps
  ending on ``Ucoil7``); rows of ``pupitre_etl_magnet``, keyed by housing
  version (decision D1), override it (PLAN_pupitre_checks_file.md, rev. 2).
- Check rules come from ``check_rules`` (global, housing, assembly and
  magnet levels), merged into the spec; failed checks attach ``tags`` to
  the file in ``record_tags`` (PLAN_file_check_rules.md). Rules with
  ``applies_to = 'overview_records'`` are kept apart (:func:`overview_rules`,
  PLAN_overview_record_checks.md).
"""

import json
import re
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from python_magnetrun.housing_config import HousingConfig
from python_magnetrun.runetl import PupitreEtlSpec, check_rule, save_pupitre_etl_spec

from magnetdb_duckdb.crud import _housing_config_dict, _log_operation
from magnetdb_duckdb.file_context import PUPITRE_TZ

_IDCCT = re.compile(r"Idcct\d+")
_TAG_NAME = re.compile(r"[a-z]+:[a-z0-9_]+")
_TAG_COLOR = re.compile(r"#[0-9a-f]{6}")
CHANNEL_TAG = "check:channel_not_empty"
FIELD_SCALE_TAG = "check:field_scale_mismatch"
FIELD_TIME_TAG = "check:field_time_mismatch"
#: Tags of the built-in checks, seeded by ``ensure_schema``.
SEEDED_TAGS = (CHANNEL_TAG, FIELD_SCALE_TAG, FIELD_TIME_TAG)
_CROSS_CHECK_TAGS = {"Field_scale": FIELD_SCALE_TAG, "Field_time": FIELD_TIME_TAG}
RESERVED_COLORS = {
    "#f8d7da": "geometry problems",
    "#fff3cd": "missing dates",
    # fixed file-integrity colours of the dashboards' experiment tables
    "#ffe5d0": "truncated files",
    "#f1aeb5": "unreadable files",
}
RULE_APPLIES_TO = "experiments"
OVERVIEW_APPLIES_TO = "overview_records"
#: Data sources of a rule, by the records it applies to.
RULE_SOURCES = {RULE_APPLIES_TO: ["pupitre"], OVERVIEW_APPLIES_TO: ["overview"]}


def _housing_of(con, assembly: str) -> str:
    """Return the housing of *assembly*; ``ValueError`` if the assembly is unknown."""
    row = con.execute("SELECT housing FROM assemblies WHERE name = ?", [assembly]).fetchone()
    if row is None:
        raise ValueError(f"Unknown assembly {assembly!r}")
    return row[0]


def _assembly_window(con, assembly: str) -> tuple[datetime, datetime | None]:
    """Return the assembly's ``[commissioned_at, decommissioned_at)`` as Europe/Paris times."""
    start, end = con.execute(
        "SELECT commissioned_at, decommissioned_at FROM assemblies WHERE name = ?", [assembly]
    ).fetchone()
    return start.replace(tzinfo=PUPITRE_TZ), end.replace(tzinfo=PUPITRE_TZ) if end else None


def _version_windows(con, housing: str) -> list[tuple[str, datetime, datetime | None]]:
    """Return ``(name, valid_from, next valid_from)`` for each version of *housing*."""
    rows = con.execute(
        "SELECT name, valid_from FROM housing_config_versions WHERE housing = ? ORDER BY valid_from",
        [housing],
    ).fetchall()
    return [
        (name, start, rows[i + 1][1] if i + 1 < len(rows) else None)
        for i, (name, start) in enumerate(rows)
    ]


def _overlaps(v_start, v_end, a_start, a_end) -> bool:
    """True when ``[v_start, v_end)`` and ``[a_start, a_end)`` overlap (``None`` = open end)."""
    return (a_end is None or v_start < a_end) and (v_end is None or v_end > a_start)


def _apply_missing_types(housing: dict, cfg: HousingConfig, types: set[str]) -> None:
    """Drop the electrical fields of the group of a magnet type absent from the assembly.

    The group of ``insert`` is the one whose reference current is ``IH``,
    that of ``bitters`` the one with ``IB``; its current and voltage are not
    added, and the current, voltage, ``Ucoil`` channels and ``Idcct`` sources
    are removed. Hydraulics are kept.
    """
    groups = [
        (cfg.reference_gr1_current, cfg.reference_gr1_voltage, cfg.voltage_channels_gr1),
        (cfg.reference_gr2_current, cfg.reference_gr2_voltage, cfg.voltage_channels_gr2),
    ]
    for current, magnet_type in (("IH", "insert"), ("IB", "bitters")):
        if magnet_type in types:
            continue
        for ref_current, ref_voltage, channels in groups:
            if ref_current != current:
                continue
            formula = cfg.pupitre_formula_map.get(current, {}).get("formula", "")
            housing["add"].pop(current, None)
            housing["defaults"].pop(ref_voltage, None)
            housing["remove"] += [current, ref_voltage, *channels, *_IDCCT.findall(formula)]


def _derived_insert_wirings(con, assembly: str, cfg: HousingConfig, housing: dict) -> dict[str, dict]:
    """Pair-layout wiring of each insert of *assembly*, from its helix count.

    N helices (even, 2 to 14) give the taps ``Ucoil(8 - N/2)`` … ``Ucoil7``
    (``Ucoil7`` = outermost pair); ``remove`` holds the other voltage
    channels of the insert group (reference current ``IH``) in *cfg*, so a
    channel the housing version gives to another group (M8 ``M8-260305``:
    ``Ucoil14`` = ``UB``) is never removed. The voltage sum keeps the field
    definition of the housing default. Inserts with another helix count, or
    taps outside the group, get nothing (the housing defaults apply).
    """
    groups = [
        (cfg.reference_gr1_current, cfg.reference_gr1_voltage, cfg.voltage_channels_gr1),
        (cfg.reference_gr2_current, cfg.reference_gr2_voltage, cfg.voltage_channels_gr2),
    ]
    group = next(((volt, list(chans)) for cur, volt, chans in groups if cur == "IH"), None)
    if group is None or group[0] not in housing["defaults"]:
        return {}
    voltage, channels = group
    rows = con.execute(
        """
        SELECT am.magnet_name, count(p.name) FILTER (WHERE p.type = 'helix')
        FROM assembly_magnets am
        JOIN magnets m ON m.name = am.magnet_name
        LEFT JOIN magnet_parts mp ON mp.magnet_name = m.name
        LEFT JOIN parts p ON p.name = mp.part_name
        WHERE am.assembly_name = ? AND m.type = 'insert'
        GROUP BY am.magnet_name ORDER BY am.magnet_name
        """,
        [assembly],
    ).fetchall()
    wirings = {}
    for magnet, helices in rows:
        if helices % 2 or not 2 <= helices <= 14:
            continue
        taps = [f"Ucoil{n}" for n in range(8 - helices // 2, 8)]
        if not set(taps) <= set(channels):
            continue
        field = dict(housing["defaults"][voltage], formula=f"{voltage} = " + " + ".join(taps))
        wirings[magnet] = {
            "channels": taps,
            "remove": [c for c in channels if c not in taps],
            "add": {voltage: field},
        }
    return wirings


def build_pupitre_etl_spec(con, assembly_name: str, at: datetime) -> dict:
    """Build the ETL spec of an assembly at a given time.

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Open DuckDB connection.
    assembly_name : str
        Assembly name.
    at : datetime
        Timezone-aware time (e.g. the file start) selecting the housing version.

    Returns
    -------
    dict
        Validated spec in its JSON form (:meth:`PupitreEtlSpec.to_dict`):
        housing part of that version with the missing-type rule applied, the
        magnet wirings stored for that version (overrides), the pair-layout
        wiring derived from the helix count for an insert without one, and
        the global check rules and those of the housing, the assembly and its
        magnets that apply to that version.

    Raises
    ------
    ValueError
        If the assembly is unknown or the spec is invalid (merge conflicts).
    """
    housing = _housing_of(con, assembly_name)
    cfg = HousingConfig.from_dict(_housing_config_dict(con, housing)).at(at)
    spec = PupitreEtlSpec.from_housing(cfg, assembly=assembly_name).to_dict()
    types = {
        row[0]
        for row in con.execute(
            "SELECT m.type FROM assembly_magnets am JOIN magnets m ON m.name = am.magnet_name "
            "WHERE am.assembly_name = ?",
            [assembly_name],
        ).fetchall()
    }
    _apply_missing_types(spec["housing"], cfg, types)
    rows = con.execute(
        "SELECT magnet_name, spec FROM pupitre_etl_magnet "
        "WHERE assembly_name = ? AND housing_version = ? ORDER BY magnet_name",
        [assembly_name, cfg.version],
    ).fetchall()
    spec["magnets"] = {magnet: json.loads(wiring) for magnet, wiring in rows}
    for magnet, wiring in _derived_insert_wirings(con, assembly_name, cfg, spec["housing"]).items():
        spec["magnets"].setdefault(magnet, wiring)
    spec["rules"] = _merged_rules(con, housing, assembly_name, cfg.version)
    return PupitreEtlSpec.from_dict(spec).to_dict()


def set_magnet_wiring(
    con, assembly: str, magnet: str, housing_version: str, wiring: dict
) -> None:
    """Insert or replace the wiring of a magnet for one housing version.

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Open DuckDB connection (read-write).
    assembly : str
        Assembly name.
    magnet : str
        Magnet of the assembly (checked by the foreign key).
    housing_version : str
        Version of the assembly's housing (``housing_config_versions.name``).
    wiring : dict
        ``{"channels", "remove", "add"}`` (never ``rename``); checks are
        rules (:func:`add_rule`).

    Raises
    ------
    ValueError
        If the wiring is invalid, the version is unknown, belongs to another
        housing, or does not overlap the assembly's lifetime.
    duckdb.ConstraintException
        If the magnet is not part of the assembly.

    Notes
    -----
    Every call writes an ``operation_log`` row (``upsert``, status ``ok`` or
    ``error``), as the other mutating commands do.
    """
    record = f"{assembly}/{magnet}/{housing_version}"
    try:
        PupitreEtlSpec(assembly=assembly, housing={"name": "-"}, magnets={magnet: wiring})
        housing = _housing_of(con, assembly)
        windows = {name: (start, end) for name, start, end in _version_windows(con, housing)}
        if housing_version not in windows:
            other = con.execute(
                "SELECT housing FROM housing_config_versions WHERE name = ?", [housing_version]
            ).fetchone()
            if other:
                raise ValueError(
                    f"Housing version {housing_version!r} belongs to {other[0]!r}, "
                    f"not to {housing!r} (assembly {assembly!r})"
                )
            raise ValueError(f"Unknown housing version {housing_version!r} for {housing!r}")
        if not _overlaps(*windows[housing_version], *_assembly_window(con, assembly)):
            raise ValueError(
                f"Housing version {housing_version!r} does not overlap the lifetime of {assembly!r}"
            )
        con.execute(
            """
            INSERT INTO pupitre_etl_magnet (assembly_name, magnet_name, housing_version, spec)
            VALUES (?, ?, ?, ?)
            ON CONFLICT DO UPDATE SET spec = excluded.spec, updated_at = now()
            """,
            [assembly, magnet, housing_version, json.dumps(wiring)],
        )
        _log_operation(con, "upsert", "pupitre_etl_magnet", record)
    except Exception as exc:
        _log_operation(
            con, "upsert", "pupitre_etl_magnet", record, status="error",
            details={"error": str(exc)},
        )
        raise


def spec_time(con, assembly: str, version: str | None = None) -> datetime:
    """Return a time inside the assembly's lifetime for *version* (default: now or the assembly end).

    Raises ``ValueError`` if *version* does not overlap the assembly.
    """
    a_start, a_end = _assembly_window(con, assembly)
    if version is None:
        now = datetime.now(UTC)
        return now if a_end is None or now < a_end else a_end - timedelta(seconds=1)
    for name, start, end in _version_windows(con, _housing_of(con, assembly)):
        if name == version and _overlaps(start, end, a_start, a_end):
            return max(start, a_start)
    raise ValueError(f"Housing version {version!r} does not overlap {assembly!r}")


def export_pupitre_etl_spec(
    con,
    assembly: str,
    output_dir: str | Path,
    version: str | None = None,
    at: datetime | None = None,
) -> list[Path]:
    """Write ``<assembly>.<housing version>.pupitre-etl.json`` file(s).

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Open DuckDB connection.
    assembly : str
        Assembly name.
    output_dir : str or :class:`~pathlib.Path`
        Destination directory (created if needed).
    version : str, optional
        Export only the spec of this housing version.
    at : datetime, optional
        Export only the spec in force at this timezone-aware time.

    Returns
    -------
    list[:class:`~pathlib.Path`]
        Written files: one per housing version overlapping the assembly when
        neither *version* nor *at* is given.

    Raises
    ------
    ValueError
        If no housing version overlaps the assembly (versions not loaded:
        run ``insert_housing_config_from_magnetrun``).
    """
    if at is not None:
        times = [at]
    elif version is not None:
        times = [spec_time(con, assembly, version)]
    else:
        a_start, a_end = _assembly_window(con, assembly)
        times = [
            max(start, a_start)
            for _, start, end in _version_windows(con, _housing_of(con, assembly))
            if _overlaps(start, end, a_start, a_end)
        ]
        if not times:
            raise ValueError(
                f"No housing version overlaps {assembly!r}: load them with "
                "insert_housing_config_from_magnetrun"
            )
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for when in times:
        spec = PupitreEtlSpec.from_dict(build_pupitre_etl_spec(con, assembly, when))
        path = output_dir / f"{assembly}.{spec.housing['version']}.pupitre-etl.json"
        save_pupitre_etl_spec(path, spec)
        paths.append(path)
    return paths


# ---------------------------------------------------------------------------
# Tags, check rules and record tags (PLAN_file_check_rules.md)
# ---------------------------------------------------------------------------

_SAME_RULE = (
    "name = ? AND housing IS NOT DISTINCT FROM ? AND assembly_name IS NOT DISTINCT FROM ? "
    "AND magnet_name IS NOT DISTINCT FROM ? AND housing_version IS NOT DISTINCT FROM ? "
    "AND applies_to = ?"
)


@contextmanager
def _logged(con, operation: str, table: str, record: str):
    """Write an ``operation_log`` row: ``ok`` after the block, ``error`` (re-raised) on failure."""
    try:
        yield
    except Exception as exc:
        _log_operation(con, operation, table, record, status="error", details={"error": str(exc)})
        raise
    _log_operation(con, operation, table, record)


def _rows(cursor) -> list[dict]:
    """Return the rows of an executed DuckDB cursor as dicts."""
    columns = [d[0] for d in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def _has_table(con, table: str) -> bool:
    """True when *table* exists (DBs built before PLAN_file_check_rules.md lack the new tables)."""
    return con.execute(
        "SELECT 1 FROM information_schema.tables WHERE table_name = ?", [table]
    ).fetchone() is not None


def _check_color(con, name: str, color: str) -> str:
    """Return *color* in lowercase; ``ValueError`` if malformed, reserved or used by another tag."""
    color = color.lower()
    if not _TAG_COLOR.fullmatch(color):
        raise ValueError(f"Tag colour {color!r}: expected #rrggbb")
    if color in RESERVED_COLORS:
        raise ValueError(f"Tag colour {color} is reserved for {RESERVED_COLORS[color]}")
    other = con.execute("SELECT name FROM tags WHERE color = ? AND name <> ?", [color, name]).fetchone()
    if other:
        raise ValueError(f"Tag colour {color} is already used by {other[0]!r}")
    return color


def _tag_exists(con, name: str) -> bool:
    """True when *name* is in ``tags``."""
    return con.execute("SELECT 1 FROM tags WHERE name = ?", [name]).fetchone() is not None


def add_tag(con, name: str, color: str, severity: int = 1, description: str | None = None) -> None:
    """Define a new tag.

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Open DuckDB connection (read-write).
    name : str
        ``<category>:<name>``, lowercase letters, digits and ``_``
        (e.g. ``"check:current_mismatch"``).
    color : str
        ``#rrggbb``; not one of :data:`RESERVED_COLORS` (geometry problems,
        missing dates, truncated and unreadable files) or a colour another tag
        uses.
    severity : int, optional
        Higher is more severe; the most severe tag of a file sets its colour.
    description : str, optional
        Shown in the dashboard tooltips.

    Raises
    ------
    ValueError
        If the name is malformed or already defined, or the colour is refused.
    """
    with _logged(con, "add", "tags", name):
        if not _TAG_NAME.fullmatch(name):
            raise ValueError(
                f"Tag name {name!r}: expected <category>:<name> (lowercase letters, digits, '_')"
            )
        if _tag_exists(con, name):
            raise ValueError(f"Tag {name!r} already exists (use tag update)")
        color = _check_color(con, name, color)
        con.execute(
            "INSERT INTO tags (name, color, severity, description) VALUES (?, ?, ?, ?)",
            [name, color, int(severity), description],
        )


def update_tag(
    con,
    name: str,
    color: str | None = None,
    severity: int | None = None,
    description: str | None = None,
) -> None:
    """Change the colour, severity or description of a tag.

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Open DuckDB connection (read-write).
    name : str
        Existing tag.
    color : str, optional
        New ``#rrggbb`` colour, checked as in :func:`add_tag`.
    severity : int, optional
        New severity.
    description : str, optional
        New description.

    Raises
    ------
    ValueError
        If the tag is unknown or the colour is refused.
    """
    with _logged(con, "update", "tags", name):
        if not _tag_exists(con, name):
            raise ValueError(f"Unknown tag {name!r}")
        changes = {}
        if color is not None:
            changes["color"] = _check_color(con, name, color)
        if severity is not None:
            changes["severity"] = int(severity)
        if description is not None:
            changes["description"] = description
        if changes:
            assignments = ", ".join(f"{column} = ?" for column in changes)
            con.execute(f"UPDATE tags SET {assignments} WHERE name = ?", [*changes.values(), name])


def remove_tag(con, name: str) -> None:
    """Delete a tag that no rule and no record uses.

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Open DuckDB connection (read-write).
    name : str
        Tag to delete; never one of :data:`SEEDED_TAGS`.

    Raises
    ------
    ValueError
        If the tag is unknown, is one of :data:`SEEDED_TAGS`, or is still used.
    """
    with _logged(con, "delete", "tags", name):
        if name in SEEDED_TAGS:
            raise ValueError(f"Tag {name!r} is used by a built-in check")
        if not _tag_exists(con, name):
            raise ValueError(f"Unknown tag {name!r}")
        rules = con.execute("SELECT count(*) FROM check_rules WHERE tag = ?", [name]).fetchone()[0]
        if rules:
            raise ValueError(f"Tag {name!r} is used by {rules} rule(s)")
        records = con.execute("SELECT count(*) FROM record_tags WHERE tag = ?", [name]).fetchone()[0]
        if records:
            raise ValueError(f"Tag {name!r} is attached to {records} record(s): re-check them first")
        con.execute("DELETE FROM tags WHERE name = ?", [name])


def list_tags(con) -> list[dict]:
    """Return all tags, by name.

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Open DuckDB connection.

    Returns
    -------
    list[dict]
        ``{"name", "color", "severity", "description"}`` per tag.
    """
    if not _has_table(con, "tags"):
        return []
    return _rows(con.execute("SELECT name, color, severity, description FROM tags ORDER BY name"))


def _rule_record(name, housing, assembly, magnet, version, applies_to) -> str:
    """``operation_log`` record name of a rule.

    ``<housing|assembly|*>[/magnet][@version]:<name>``, then ``[overview_records]``
    for an overview rule.
    """
    where = housing or assembly or "*"
    if magnet:
        where += f"/{magnet}"
    if version:
        where += f"@{version}"
    target = "" if applies_to == RULE_APPLIES_TO else f"[{applies_to}]"
    return f"{where}:{name}{target}"


def add_rule(
    con,
    name: str,
    expr: str,
    stat: str,
    tol: float,
    *,
    housing: str | None = None,
    assembly: str | None = None,
    magnet: str | None = None,
    version: str | None = None,
    unit: str | None = None,
    tag: str | None = None,
    sources: list[str] | None = None,
    applies_to: str = RULE_APPLIES_TO,
    description: str | None = None,
) -> None:
    """Insert or replace a check rule at global, housing, assembly or magnet level.

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Open DuckDB connection (read-write).
    name : str
        Rule name (letters, digits, ``_``); a rule of the same name at a
        narrower level overrides it (global < housing < assembly < magnet).
    expr : str
        Expression on the file's columns after rename and add, e.g.
        ``"IH - Icoil2"`` (see :func:`~python_magnetrun.runetl.check_rule`).
        For an overview rule: Overview channels under their pupitre alias
        (``Idcct1``, ``Field``), else their bare name (``Tension_A1``).
    stat : str
        ``max_abs``, ``p99_abs`` or ``mean_abs`` of the expression's values.
    tol : float
        The check passes when the statistic is ≤ *tol*, in *unit*.
    housing : str, optional
        Housing of a housing rule.
    assembly : str, optional
        Assembly of an assembly or magnet rule (exclusive with *housing*).
        Without *housing* and *assembly*, the rule is global: it applies to
        every housing.
    magnet : str, optional
        Magnet of *assembly*, for a magnet rule.
    version : str, optional
        Restrict the rule to this housing version; default: all versions.
        Not allowed for a global rule.
    unit : str, optional
        Unit of the expression and *tol*, e.g. ``"A"``.
    tag : str, optional
        Existing tag attached to the file when the rule fails; without it
        the result is only stored in ``etl_checks`` (``checks`` for an
        overview record).
    sources : list[str], optional
        Data sources; only the default of *applies_to* (:data:`RULE_SOURCES`).
    applies_to : str, optional
        Checked records: ``"experiments"`` (default) or ``"overview_records"``.
        It is part of the rule's identity: two rules of the same name and
        scope can exist, one for each.
    description : str, optional
        Free text.

    Raises
    ------
    ValueError
        On an invalid rule or scope, an unknown housing, assembly, magnet,
        version or tag, or a rule name already used by another magnet of the
        assembly.
    """
    record = _rule_record(name, housing, assembly, magnet, version, applies_to)
    with _logged(con, "upsert", "check_rules", record):
        if magnet is not None and assembly is None:
            raise ValueError("A magnet rule needs its assembly")
        if housing is not None and assembly is not None:
            raise ValueError("Give a housing or an assembly, not both")
        if housing is None and assembly is None and version is not None:
            raise ValueError(
                "A global rule applies to every housing: it cannot be restricted to a "
                "housing version"
            )
        if applies_to not in RULE_SOURCES:
            raise ValueError(f"Rule applies_to {applies_to!r}: expected one of {list(RULE_SOURCES)}")
        sources = list(sources or RULE_SOURCES[applies_to])
        if sources != RULE_SOURCES[applies_to]:
            raise ValueError(
                f"Rule sources {sources}: only {RULE_SOURCES[applies_to]} is supported for "
                f"{applies_to}"
            )
        rule = {"name": name, "expr": expr, "stat": stat, "tol": tol}
        rule.update({k: v for k, v in (("unit", unit), ("tag", tag)) if v is not None})
        check_rule(rule)
        if housing is not None:
            if not con.execute("SELECT 1 FROM housing_config WHERE name = ?", [housing]).fetchone():
                raise ValueError(f"Unknown housing {housing!r}")
            rule_housing = housing
        elif assembly is not None:
            rule_housing = _housing_of(con, assembly)
        else:
            rule_housing = None  # global
        if magnet is not None and not con.execute(
            "SELECT 1 FROM assembly_magnets WHERE assembly_name = ? AND magnet_name = ?",
            [assembly, magnet],
        ).fetchone():
            raise ValueError(f"Magnet {magnet!r} is not part of {assembly!r}")
        if version is not None:
            row = con.execute(
                "SELECT housing FROM housing_config_versions WHERE name = ?", [version]
            ).fetchone()
            if row is None:
                raise ValueError(f"Unknown housing version {version!r}")
            if row[0] != rule_housing:
                raise ValueError(
                    f"Housing version {version!r} belongs to {row[0]!r}, not to {rule_housing!r}"
                )
        if tag is not None and not _tag_exists(con, tag):
            raise ValueError(f"Unknown tag {tag!r} (define it with tag add)")
        if magnet is not None:
            other = con.execute(
                "SELECT magnet_name FROM check_rules WHERE assembly_name = ? AND name = ? "
                "AND magnet_name IS NOT NULL AND magnet_name <> ? AND applies_to = ?",
                [assembly, name, magnet, applies_to],
            ).fetchone()
            if other:
                raise ValueError(
                    f"Rule {name!r} already exists for magnet {other[0]!r} of {assembly!r}; "
                    "two magnets of one assembly cannot share a rule name"
                )
        con.execute(
            f"DELETE FROM check_rules WHERE {_SAME_RULE}",
            [name, housing, assembly, magnet, version, applies_to],
        )
        con.execute(
            """
            INSERT INTO check_rules (name, housing, assembly_name, magnet_name, housing_version,
                                     expr, stat, tol, unit, tag, sources, applies_to, description)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [name, housing, assembly, magnet, version, expr, stat, float(tol), unit, tag,
             sources, applies_to, description],
        )


def remove_rule(
    con,
    name: str,
    *,
    housing: str | None = None,
    assembly: str | None = None,
    magnet: str | None = None,
    version: str | None = None,
    applies_to: str = RULE_APPLIES_TO,
) -> None:
    """Delete one check rule, identified by its name, exact scope and checked records.

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Open DuckDB connection (read-write).
    name : str
        Rule name.
    housing, assembly, magnet, version : str, optional
        Scope, as given to :func:`add_rule`.
    applies_to : str, optional
        Checked records, as given to :func:`add_rule`.

    Raises
    ------
    ValueError
        If no rule has that name and scope.
    """
    record = _rule_record(name, housing, assembly, magnet, version, applies_to)
    with _logged(con, "delete", "check_rules", record):
        params = [name, housing, assembly, magnet, version, applies_to]
        if not con.execute(f"SELECT 1 FROM check_rules WHERE {_SAME_RULE}", params).fetchone():
            raise ValueError(f"There is no rule {record!r}")
        con.execute(f"DELETE FROM check_rules WHERE {_SAME_RULE}", params)


def list_rules(con, housing: str | None = None, assembly: str | None = None) -> list[dict]:
    """Return the check rules, optionally those that can apply to a housing or an assembly.

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Open DuckDB connection.
    housing : str, optional
        Global rules and the rules of this housing and of its assemblies and
        magnets.
    assembly : str, optional
        Global rules and the rules of this assembly, of its magnets and of
        its housing.

    Returns
    -------
    list[dict]
        One dict per ``check_rules`` row (without ``id``), plus
        ``rule_housing`` (``None`` for a global rule); sorted by housing
        (global first), assembly, magnet, name, checked records, version.
    """
    if not _has_table(con, "check_rules"):
        return []
    return _rows(con.execute(
        """
        SELECT r.name, r.housing, r.assembly_name, r.magnet_name, r.housing_version, r.expr,
               r.stat, r.tol, r.unit, r.tag, r.sources, r.applies_to, r.description,
               COALESCE(r.housing, a.housing) AS rule_housing
        FROM check_rules r LEFT JOIN assemblies a ON a.name = r.assembly_name
        WHERE (? IS NULL OR COALESCE(r.housing, a.housing) = ?
               OR (r.housing IS NULL AND r.assembly_name IS NULL))
          AND (? IS NULL OR r.assembly_name = ?
               OR r.housing = (SELECT housing FROM assemblies WHERE name = ?)
               OR (r.housing IS NULL AND r.assembly_name IS NULL))
        ORDER BY rule_housing NULLS FIRST, r.assembly_name NULLS FIRST, r.magnet_name NULLS FIRST,
                 r.name, r.applies_to, r.housing_version NULLS FIRST
        """,
        [housing, housing, assembly, assembly, assembly],
    ))


def _merged_rules(
    con, housing: str, assembly: str, version: str, applies_to: str = RULE_APPLIES_TO
) -> list[dict]:
    """Global rules and those of *housing*, *assembly* and its magnets at *version*.

    Precedence: magnet > assembly > housing > global; at one level, version-specific > all.
    """
    if not _has_table(con, "check_rules"):
        return []
    rows = con.execute(
        """
        SELECT name, expr, stat, tol, unit, tag, housing, assembly_name, magnet_name, housing_version
        FROM check_rules
        WHERE applies_to = ? AND (housing_version IS NULL OR housing_version = ?)
          AND (housing = ? OR assembly_name = ? OR (housing IS NULL AND assembly_name IS NULL))
        """,
        [applies_to, version, housing, assembly],
    ).fetchall()
    ranked = []
    for name, expr, stat, tol, unit, tag, rule_housing, rule_assembly, magnet, rule_version in rows:
        rule = {"name": name, "expr": expr, "stat": stat, "tol": tol}
        rule.update({k: v for k, v in (("unit", unit), ("tag", tag)) if v is not None})
        if magnet:
            rule["scope"], level = f"magnet:{magnet}", 3
        elif rule_assembly:
            rule["scope"], level = "assembly", 2
        elif rule_housing:
            rule["scope"], level = "housing", 1
        else:
            rule["scope"], level = "global", 0
        ranked.append(((level, rule_version is not None), rule))
    merged = {}
    for _, rule in sorted(ranked, key=lambda item: item[0]):
        merged[rule["name"]] = rule
    return [merged[name] for name in sorted(merged)]


def overview_rules(con, housing: str, assembly: str, at: datetime) -> list[dict]:
    """Return the rules that apply to an overview record, merged like the pupitre ones.

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Open DuckDB connection.
    housing, assembly : str
        Housing and assembly of the record.
    at : datetime
        Timezone-aware start of the record, selecting the housing version.

    Returns
    -------
    list[dict]
        Rules for :func:`python_magnetrun.analysis.record_checks.overview_rule_checks`,
        by name: ``name``, ``expr``, ``stat``, ``tol``, ``scope`` and, when
        set, ``unit`` and ``tag``.
    """
    cfg = HousingConfig.from_dict(_housing_config_dict(con, housing)).at(at)
    return _merged_rules(con, housing, assembly, cfg.version, OVERVIEW_APPLIES_TO)


def replace_record_tags(con, record_table: str, record_key: str, checks: list[dict]) -> None:
    """Replace the tags of one record by those of its failed checks.

    A failed rule with a ``tag`` gives one row (``rule`` = rule name,
    ``value``, ``tolerance`` = ``tol``); a failed channel check gives one
    :data:`CHANNEL_TAG` row (``rule`` = ``ch<n>``, ``value`` = its largest
    non-zero field, ``tolerance`` = 0); a failed field cross-check gives one
    :data:`FIELD_SCALE_TAG` or :data:`FIELD_TIME_TAG` row (``rule`` = check
    name). Other results attach no tag.

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Open DuckDB connection (read-write).
    record_table : str
        ``"experiments"`` or ``"overview_records"``.
    record_key : str
        Record key as text (``experiments.id``, ``overview_records.filename``).
    checks : list[dict]
        Results of :func:`~python_magnetrun.runetl.prepare_pupitre`, or of
        :func:`~python_magnetrun.analysis.record_checks.check_overview_record`.
    """
    con.execute(
        "DELETE FROM record_tags WHERE record_table = ? AND record_key = ?", [record_table, record_key]
    )
    for check in checks:
        if check.get("ok") is not False:
            continue
        if check["kind"] == "rule" and check.get("tag"):
            row = (check["tag"], check["name"], check["value"], check["tol"])
        elif check["kind"] == "channel":
            row = (CHANNEL_TAG, f"ch{check['channel']}", max(check["fields"].values()), 0.0)
        elif check["kind"] == "cross":
            row = (_CROSS_CHECK_TAGS[check["name"]], check["name"], check["value"], check["tol"])
        else:
            continue
        con.execute(
            "INSERT INTO record_tags (record_table, record_key, tag, rule, value, tolerance) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            [record_table, record_key, *row],
        )


# ---------------------------------------------------------------------------
# Pupitre checks file: tags, rules and wirings kept across rebuilds
# (PLAN_pupitre_checks_file.md)
# ---------------------------------------------------------------------------

CHECKS_KIND = "pupitre-checks"
CHECKS_FORMAT_VERSION = 1
_CHECKS_KEYS = {
    "tags": ({"name", "color"}, {"severity", "description"}),
    "rules": ({"name", "expr", "stat", "tol"},
              {"housing", "assembly", "magnet", "version", "unit", "tag", "applies_to",
               "description"}),
    "wirings": ({"assembly", "magnet", "housing_version", "wiring"}, set()),
}
# list_rules column -> file key
_RULE_FILE_KEYS = {
    "name": "name", "housing": "housing", "assembly_name": "assembly", "magnet_name": "magnet",
    "housing_version": "version", "expr": "expr", "stat": "stat", "tol": "tol", "unit": "unit",
    "tag": "tag", "description": "description",
}


def _without_none(d: dict) -> dict:
    """Return *d* without its ``None`` values."""
    return {k: v for k, v in d.items() if v is not None}


def dump_pupitre_checks(con) -> dict:
    """Return the tags, check rules and magnet wirings of the database as a checks file.

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Open DuckDB connection (read-only is enough).

    Returns
    -------
    dict
        ``{"kind": "pupitre-checks", "version": 1, "tags", "rules", "wirings"}``,
        JSON-ready and sorted, without ``None`` values. The
        :data:`SEEDED_TAGS` are left out, and ``applies_to`` is given only
        for overview rules. Tables missing from an older
        database give empty lists. :func:`import_pupitre_checks` on an empty
        database gives the same tables back.
    """
    tags = [_without_none(t) for t in list_tags(con) if t["name"] not in SEEDED_TAGS]
    rules = [
        _without_none({key: rule[column] for column, key in _RULE_FILE_KEYS.items()})
        | ({} if rule["applies_to"] == RULE_APPLIES_TO else {"applies_to": rule["applies_to"]})
        for rule in list_rules(con)
    ]
    wirings = []
    if _has_table(con, "pupitre_etl_magnet"):
        rows = con.execute(
            "SELECT assembly_name, magnet_name, housing_version, spec FROM pupitre_etl_magnet "
            "ORDER BY assembly_name, magnet_name, housing_version"
        ).fetchall()
        wirings = [
            {"assembly": a, "magnet": m, "housing_version": v, "wiring": json.loads(spec)}
            for a, m, v, spec in rows
        ]
    return {
        "kind": CHECKS_KIND, "version": CHECKS_FORMAT_VERSION,
        "tags": tags, "rules": rules, "wirings": wirings,
    }


def _check_entries(checks: dict) -> None:
    """``ValueError`` on a wrong kind or version, or an entry with missing or unknown keys."""
    if checks.get("kind") != CHECKS_KIND:
        raise ValueError(f"Pupitre checks file: kind {checks.get('kind')!r} is not {CHECKS_KIND!r}")
    if checks.get("version") != CHECKS_FORMAT_VERSION:
        raise ValueError(
            f"Pupitre checks file: format version {checks.get('version')!r} is not "
            f"{CHECKS_FORMAT_VERSION}"
        )
    unknown = set(checks) - {"kind", "version", *_CHECKS_KEYS}
    if unknown:
        raise ValueError(f"Pupitre checks file: unknown keys {sorted(unknown)}")
    for section, (required, optional) in _CHECKS_KEYS.items():
        for entry in checks.get(section, []):
            missing, extra = required - set(entry), set(entry) - required - optional
            if missing or extra:
                raise ValueError(
                    f"Pupitre checks file, {section} entry {entry}: "
                    f"missing {sorted(missing)}, unknown {sorted(extra)}"
                )


def import_pupitre_checks(
    con, checks: dict, source: str = "-", dry_run: bool = False
) -> dict[str, int]:
    """Add or replace the tags, check rules and magnet wirings of a checks file, all or nothing.

    Entries go through :func:`add_tag` / :func:`update_tag`, :func:`add_rule`
    and :func:`set_magnet_wiring`, so the CLI checks apply. Rows absent from
    the file are kept.

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Open DuckDB connection (read-write) with the current schema.
    checks : dict
        Content of the file, as written by :func:`dump_pupitre_checks`.
    source : str, optional
        File name recorded in ``operation_log``.
    dry_run : bool, optional
        Validate everything, then roll back; nothing is written or logged.

    Returns
    -------
    dict[str, int]
        Number of ``tags``, ``rules`` and ``wirings`` imported.

    Raises
    ------
    ValueError
        On a wrong kind or format version, a malformed entry, or an entry
        refused by the CLI checks. Nothing is written; one ``error`` row
        (``import``, ``pupitre_checks``, *source*) goes to ``operation_log``.

    Notes
    -----
    On success the item functions write their usual ``operation_log`` rows,
    followed by one summary row (``import``, ``pupitre_checks``) with the
    counts.
    """
    con.begin()
    try:
        _check_entries(checks)
        for tag in checks.get("tags", []):
            extra = {"severity": tag.get("severity"), "description": tag.get("description")}
            if _tag_exists(con, tag["name"]):
                update_tag(con, tag["name"], color=tag["color"], **extra)
            else:
                add_tag(con, tag["name"], tag["color"], severity=extra["severity"] or 1,
                        description=extra["description"])
        for rule in checks.get("rules", []):
            add_rule(
                con, rule["name"], rule["expr"], rule["stat"], rule["tol"],
                housing=rule.get("housing"), assembly=rule.get("assembly"),
                magnet=rule.get("magnet"), version=rule.get("version"), unit=rule.get("unit"),
                tag=rule.get("tag"), description=rule.get("description"),
                applies_to=rule.get("applies_to", RULE_APPLIES_TO),
            )
        for w in checks.get("wirings", []):
            # checked here: a foreign-key failure would abort the transaction
            if not con.execute(
                "SELECT 1 FROM assembly_magnets WHERE assembly_name = ? AND magnet_name = ?",
                [w["assembly"], w["magnet"]],
            ).fetchone():
                raise ValueError(f"Magnet {w['magnet']!r} is not part of {w['assembly']!r}")
            set_magnet_wiring(con, w["assembly"], w["magnet"], w["housing_version"], w["wiring"])
        counts = {section: len(checks.get(section, [])) for section in _CHECKS_KEYS}
    except Exception as exc:
        con.rollback()
        if not dry_run:
            _log_operation(
                con, "import", "pupitre_checks", source, status="error",
                details={"error": str(exc)},
            )
        raise
    if dry_run:
        con.rollback()
    else:
        _log_operation(con, "import", "pupitre_checks", source, details=counts)
        con.commit()
    return counts
