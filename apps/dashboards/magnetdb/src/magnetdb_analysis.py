import functools
import glob
import json
import os
import re
import time
from datetime import datetime, timedelta
from functools import wraps
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import pint
import scipy.signal as sg
from natsort import natsorted
from python_magnetrun.data_dirs import HYBRID_DATA_DIR
from python_magnetrun.field_defs import (
    load_defs,
    match_channels_across_formats,
    resolve_defs_file,
)
from python_magnetrun.housing_config import get_housing_config
from python_magnetrun.hybrid.hybrid_run import HybridRun
from python_magnetrun.magnetdata_base import DataType
from python_magnetrun.MagnetRun import load_mrun
from python_magnetrun.utils.timestamps import parse_txt_filename

import magnetdb_plot as plot

try:
    from zoneinfo import ZoneInfo
except ImportError:
    from backports.zoneinfo import ZoneInfo  # type: ignore[no-redef]

# Chemin absolu vers la base DuckDB (surchargable via variable d'environnement)
DB_PATH = os.environ.get(
    "MAGNETDB_DB_PATH", "/workspaces/magnetdb-duckdb-demo/to_duckdb/test-magnetdb.duckdb"
)
# Répertoire scanné pour lister les bases sélectionnables dans le dropdown
DB_DIR = os.environ.get("MAGNETDB_DB_DIR", os.path.dirname(DB_PATH))

# SUPERVISION 'bdd' table CSV export (site-level cooling/utility channels,
# not tied to a single magnet/housing) — surchargable via variable d'environnement.
_HERE = Path(__file__).resolve()
SUPERVISION_BDD_CSV = os.environ.get(
    "MAGNETDB_SUPERVISION_BDD_CSV",
    str(
        _HERE.parents[4] / "Data" / "bdd.csv"
        if len(_HERE.parents) > 4
        else Path("Data") / "bdd.csv"
    ),
)

# Timestamps are stored in the database as naive UTC (see to_duckdb/populate.py's
# --db-tz, defaulting to UTC). DISPLAY_TZ is the timezone they are converted to
# for display in the dashboard; override via MAGNETDB_DISPLAY_TZ for deployments
# outside France.
UTC_TZ = ZoneInfo("UTC")
DISPLAY_TZ = ZoneInfo(os.environ.get("MAGNETDB_DISPLAY_TZ", "Europe/Paris"))

print(f"Using DuckDB database: {DB_PATH}")


def to_display_tz(value):
    """Convert a naive UTC timestamp (as stored in the database) to naive `DISPLAY_TZ` local time.

    Parameters
    ----------
    value : datetime, :class:`~pandas.Timestamp`, or :class:`~pandas.Series`
        Naive UTC timestamp(s). ``None``/``NaT`` values pass through
        unchanged.

    Returns
    -------
    same type as *value*
        Naive `DISPLAY_TZ` local time (tzinfo stripped after conversion, so
        it renders the same way as other timestamps in the dashboard).
    """
    if isinstance(value, pd.Series):
        return value.dt.tz_localize(UTC_TZ).dt.tz_convert(DISPLAY_TZ).dt.tz_localize(None)
    if value is None or pd.isna(value):
        return value
    return pd.Timestamp(value).tz_localize(UTC_TZ).tz_convert(DISPLAY_TZ).tz_localize(None)


_DB_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def get_available_databases(db_dir=None):
    """List the DuckDB database files selectable in the database dropdown.

    Parameters
    ----------
    db_dir : str or :class:`~pathlib.Path`, optional
        Directory to scan for ``*.duckdb`` files. Defaults to `DB_DIR`.

    Returns
    -------
    list of dict
        Each item has ``label`` (filename) and ``value`` (absolute path),
        suitable for a Dash ``dcc.Dropdown`` ``options`` argument. Files whose
        name holds a ``YYYY-MM-DD`` date come first, newest first (same date:
        by name, so ``magnetdb-2026-11-10.duckdb`` before
        ``magnetdb-2026-11-10.mode17.duckdb``); undated files follow by name.
    """
    directory = db_dir or DB_DIR
    if not os.path.isdir(directory):
        return []
    paths = sorted(glob.glob(os.path.join(directory, "*.duckdb")))
    dated = [p for p in paths if _DB_DATE_RE.search(os.path.basename(p))]
    dated.sort(key=lambda p: _DB_DATE_RE.search(os.path.basename(p)).group(0), reverse=True)
    undated = [p for p in paths if p not in dated]
    return [{"label": os.path.basename(p), "value": p} for p in dated + undated]


def get_all_tables(db_path=None):
    """Lists all the tables of the database."""
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        return (
            conn.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main'"
            )
            .df()["table_name"]
            .tolist()
        )


_ASSEMBLY_DATE_RE = re.compile(r"_A(\d{6})_\d{2}$")


def _assembly_sort_key(assembly_name):
    """Sort key extracting the YYMMDD date from a ``housing_AYYMMDD_NN`` assembly name."""
    match = _ASSEMBLY_DATE_RE.search(assembly_name)
    return match.group(1) if match else assembly_name


def get_all_assemblies(db_path=None):
    """Select the list of all assemblies, sorted by ascending commissioning date.

    Parameters
    ----------
    db_path : str or :class:`~pathlib.Path`, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    list of str
        Assembly names (``assemblies.name``).
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        query = """
            SELECT name
            FROM assemblies
            ORDER BY commissioned_at ASC
        """
        return conn.execute(query).df()["name"].tolist()


def get_all_parts(db_path=None, types=None):
    """Select the list of all parts, sorted by ascending manufacturing date.

    Parameters
    ----------
    db_path : str or :class:`~pathlib.Path`, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.
    types : sequence of str, optional
        Restrict to parts whose ``type`` is in this collection. Defaults to
        no restriction (all part types).

    Returns
    -------
    list of str
        Part names (``parts.name``).
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        query = "SELECT name FROM parts"
        params = []
        if types is not None:
            query += " WHERE type = ANY(?)"
            params.append(list(types))
        query += " ORDER BY manufactured_at ASC"
        return conn.execute(query, params).df()["name"].tolist()


def get_all_magnets(db_path=None):
    """Select the list of all magnets, sorted by ascending assembly date.

    Parameters
    ----------
    db_path : str or :class:`~pathlib.Path`, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    list of str
        Magnet names (``magnets.name``).
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        query = """
            SELECT name
            FROM magnets
            ORDER BY assembled_at ASC
        """
        return conn.execute(query).df()["name"].tolist()


def get_all_experiments(db_path=None):
    """Select the list of all experiments, sorted by the timestamp in their attached filename.

    ``experiments`` has no timestamp column of its own; the ordering is
    derived from the datetime embedded in each row's ``file`` name via
    :func:`parse_magnet_filename`.

    Parameters
    ----------
    db_path : str or :class:`~pathlib.Path`, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    list of str
        Experiment names (``experiments.name``).
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        rows = conn.execute("SELECT name, file FROM experiments").df().to_dict("records")
    rows.sort(key=lambda r: parse_magnet_filename(r["file"]) or datetime.min)
    return [r["name"] for r in rows]


def get_magnet_types_for_assembly(assembly_name, db_path=None):
    """Return the distinct magnet types (e.g. 'insert', 'bitters') defined for an assembly."""
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        query = """
            SELECT DISTINCT m.type
            FROM assembly_magnets sm
            JOIN magnets m ON m.name = sm.magnet_name
            WHERE sm.assembly_name = ? AND m.type IS NOT NULL
        """
        return conn.execute(query, [assembly_name]).df()["type"].tolist()


def get_magnets_for_assembly(assembly_name, db_path=None):
    """Return the magnets composing an assembly.

    Parameters
    ----------
    assembly_name : str
        ``assemblies.name`` to look up.
    db_path : str, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    list of dict
        One entry per magnet, with ``name``, ``type``, ``status``,
        ``description``, ``assembled_at`` and ``geometry_problem`` (see
        :func:`get_geometry_problem`), ordered by name.
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        query = f"""
            SELECT m.name, m.type, m.status, m.description, m.assembled_at,
                   {_geometry_problem_column(conn)} AS geometry_problem
            FROM assembly_magnets AS sm
            JOIN magnets AS m ON m.name = sm.magnet_name
            WHERE sm.assembly_name = ?
            ORDER BY m.name
        """
        df = conn.execute(query, [assembly_name]).df()
    df["assembled_at"] = to_display_tz(df["assembled_at"])
    df["geometry_problem"] = df["geometry_problem"].astype(object).where(df["geometry_problem"].notna(), None)
    return df.to_dict("records")


def _geometry_problem_column(conn):
    """SQL for ``magnets.geometry_problem``, or ``NULL`` for a DB from before the column."""
    has_column = conn.execute(
        "SELECT COUNT(*) FROM information_schema.columns "
        "WHERE table_name = 'magnets' AND column_name = 'geometry_problem'"
    ).fetchone()[0]
    return "m.geometry_problem" if has_column else "NULL"


def get_geometry_problem(magnet_name, db_path=None):
    """Return why a magnet's geometry cannot be rebuilt from its parts.

    The value is computed and stored by ``to_duckdb`` (``magnet add``,
    ``part update``, ``check --fix``); the dashboard only reads it.

    Parameters
    ----------
    magnet_name : str
        ``magnets.name`` to look up.
    db_path : str, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    str or None
        The stored rebuild error, or ``None`` if the geometry rebuilds (or
        the DB predates ``magnets.geometry_problem``).
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        row = conn.execute(
            f"SELECT {_geometry_problem_column(conn)} FROM magnets AS m WHERE m.name = ?",
            [magnet_name],
        ).fetchone()
    return row[0] if row else None


_COIL_PART_TYPES = ("helix", "bitter", "supra")


def get_magnet_part_composition(magnet_names, db_path=None):
    """Count each magnet's helix/bitter/supra parts.

    Parameters
    ----------
    magnet_names : list of str
        ``magnets.name`` values to look up.
    db_path : str, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    dict
        ``{magnet_name: "N type[, N type...]"}`` (e.g. ``"4 helix"``),
        counting only parts whose ``type`` is ``helix``, ``bitter``, or
        ``supra``. Magnets with no such part, or not in *magnet_names*,
        are absent from the result.
    """
    if not magnet_names:
        return {}

    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        query = """
            SELECT mp.magnet_name, p.type, COUNT(*) AS n
            FROM magnet_parts AS mp
            JOIN parts AS p ON p.name = mp.part_name
            WHERE mp.magnet_name = ANY(?) AND p.type = ANY(?)
            GROUP BY mp.magnet_name, p.type
            ORDER BY mp.magnet_name, p.type
        """
        df = conn.execute(query, [list(magnet_names), list(_COIL_PART_TYPES)]).df()

    composition = {}
    for magnet_name, group in df.groupby("magnet_name"):
        composition[magnet_name] = ", ".join(
            f"{row.n} {row.type}" for row in group.itertuples()
        )
    return composition


def get_parts_for_magnet(magnet_name, db_path=None):
    """Return the parts composing a magnet, in physical stacking order.

    Parameters
    ----------
    magnet_name : str
        ``magnets.name`` to look up.
    db_path : str, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    list of dict
        One entry per part, with ``name``, ``type``, ``status``,
        ``material_name``, and ``manufactured_at``, ordered by
        ``magnet_parts.rank`` (the part's stacking position in the magnet).
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        query = """
            SELECT p.name, p.type, p.status, p.material_name, p.manufactured_at
            FROM magnet_parts AS mp
            JOIN parts AS p ON p.name = mp.part_name
            WHERE mp.magnet_name = ?
            ORDER BY mp.rank NULLS LAST, mp.part_name
        """
        df = conn.execute(query, [magnet_name]).df()
    df["manufactured_at"] = to_display_tz(df["manufactured_at"])
    return df.to_dict("records")


def get_files_for_assembly(assembly_name, table_name, db_path=None):
    """Return every distinct file of an assembly, in ascending timestamp order.

    Parameters
    ----------
    assembly_name : str
        ``assemblies.name`` to look up.
    table_name : str
        Table holding ``file``/``assembly_name`` columns, e.g. ``"experiments"``.
    db_path : str, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    list of str
        Filenames sorted by the timestamp parsed via
        :func:`parse_magnet_filename` (unparsable names first), then by name.
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        query = f"SELECT DISTINCT file FROM {table_name} WHERE assembly_name = ? AND file IS NOT NULL"
        df = conn.execute(query, [assembly_name]).df()
    return sorted(
        df["file"].tolist(),
        key=lambda f: (parse_magnet_filename(f) or datetime.min, f),
    )


def get_operational_files_for_assembly(assembly_name, types, db_path=None):
    """Return an assembly's ``operationaldata`` filenames of the given types.

    Parameters
    ----------
    assembly_name : str
        ``assemblies.name`` to look up.
    types : list of str
        ``operationaldata.type`` values to keep, e.g. ``["Overview", "Archive"]``.
    db_path : str, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    list of str
        Distinct basenames (``file`` holds records-relative paths), in
        ascending timestamp order as in :func:`get_files_for_assembly`.
    """
    if not types:
        return []
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        query = f"""
            SELECT DISTINCT file FROM operationaldata
            WHERE assembly_name = ? AND file IS NOT NULL
              AND type IN ({", ".join("?" for _ in types)})
        """
        df = conn.execute(query, [assembly_name, *types]).df()
    return sorted(
        {os.path.basename(f) for f in df["file"]},
        key=lambda f: (parse_magnet_filename(f) or datetime.min, f),
    )


# Status vocabularies mirroring to_duckdb/enums.py's AssemblyStatus and
# LifecycleStatus. Duplicated here (rather than imported) because this
# dashboard is a separate deployable that doesn't depend on to_duckdb.
ASSEMBLY_STATUSES = ["in_operation", "disassembled", "in_study"]
LIFECYCLE_STATUSES = ["in_operation", "in_stock", "retired", "dead", "in_study"]


def get_distinct_statuses(table_name):
    """Return the defined status vocabulary for *table_name*.

    Parameters
    ----------
    table_name : str
        ``"assemblies"`` (:data:`ASSEMBLY_STATUSES`) or ``"magnets"``/
        ``"parts"`` (:data:`LIFECYCLE_STATUSES`).

    Returns
    -------
    list of str
        The full defined status values for *table_name*, in display order
        -- independent of which statuses currently appear in the data, so
        e.g. ``"retired"``/``"dead"`` are always offered for magnets/parts.
    """
    return ASSEMBLY_STATUSES if table_name == "assemblies" else LIFECYCLE_STATUSES


def get_names_with_status(table_name, status, db_path=None):
    """Return the names of *table_name* rows matching *status*.

    Parameters
    ----------
    table_name : str
        Either ``"magnets"`` or ``"parts"``.
    status : str
        Lifecycle status to match.
    db_path : str, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    list of str
        ``name`` values whose ``status`` equals *status*.
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        query = f"SELECT name FROM {table_name} WHERE status = ?"
        return conn.execute(query, [status]).df()["name"].tolist()


def get_status_counts(table_name, db_path=None, names=None):
    """Count rows in *table_name* grouped by lifecycle status.

    Parameters
    ----------
    table_name : str
        Any table with a ``status`` column -- ``"assemblies"``,
        ``"magnets"``, or ``"parts"``.
    db_path : str, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.
    names : collection of str, optional
        Restrict to these ``name`` values only. Defaults to all rows.

    Returns
    -------
    dict of str -> int
        ``status`` -> row count, for statuses present in the (optionally
        restricted) rows.
    """
    query = f"SELECT status, COUNT(*) AS n FROM {table_name}"
    params = []
    if names is not None:
        query += " WHERE name = ANY(?)"
        params = [list(names)]
    query += " GROUP BY status"

    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        df = conn.execute(query, params).df()
    return dict(zip(df["status"], df["n"].astype(int)))


def get_assembly_names_for_magnets(magnet_names, db_path=None):
    """Return the assembly names linked to any of *magnet_names*.

    Parameters
    ----------
    magnet_names : list of str
        ``magnets.name`` values to look up.
    db_path : str, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    list of str
        Distinct ``assembly_magnets.assembly_name`` values.
    """
    if not magnet_names:
        return []
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        query = "SELECT DISTINCT assembly_name FROM assembly_magnets WHERE magnet_name = ANY(?)"
        return conn.execute(query, [list(magnet_names)]).df()["assembly_name"].tolist()


def get_assembly_names_for_parts(part_names, db_path=None):
    """Return the assembly names linked to any of *part_names* via their magnets.

    Parameters
    ----------
    part_names : list of str
        ``parts.name`` values to look up.
    db_path : str, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    list of str
        Distinct ``assembly_magnets.assembly_name`` values.
    """
    if not part_names:
        return []
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        query = """
            SELECT DISTINCT sm.assembly_name
            FROM assembly_magnets AS sm
            JOIN magnet_parts AS mp ON mp.magnet_name = sm.magnet_name
            WHERE mp.part_name = ANY(?)
        """
        return conn.execute(query, [list(part_names)]).df()["assembly_name"].tolist()


def get_overview_records_for_assembly(assembly_name, db_path=None):
    """Return overview_records rows for an assembly, ordered chronologically.

    Unlike operationaldata, overview_records keys its files under
    ``filename`` (not ``file``) and each row is already a fully processed
    summary, so there is no pupitre/pigbrother pairing to do here.
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        query = """
            SELECT filename, housing, mode, t0
            FROM overview_records
            WHERE assembly_name = ? AND merged_into IS NULL
            ORDER BY t0 NULLS LAST, filename
        """
        df = conn.execute(query, [assembly_name]).df()
    df["t0"] = to_display_tz(df["t0"])
    return df.to_dict("records")


def get_stats_files_for_assembly(assembly_name, db_path=None):
    """Return the Pigbrother Stats (SignalStats) TDMS filenames attached to an assembly's overview records.

    Flattens ``overview_records.sources_signal_stats`` (one array per row) across
    every live (``merged_into IS NULL``) record for *assembly_name*.

    Parameters
    ----------
    assembly_name : str
        ``assemblies.name`` to look up.
    db_path : str, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    list of str
        Distinct Stats filenames, sorted.
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        query = """
            SELECT DISTINCT stats
            FROM overview_records, UNNEST(sources_signal_stats) AS t(stats)
            WHERE assembly_name = ? AND merged_into IS NULL
            ORDER BY stats
        """
        return conn.execute(query, [assembly_name]).df()["stats"].tolist()


def get_overview_records_for_signal_stats(assembly_name, stats_filename, db_path=None):
    """List the overview records of an assembly that list a pigbrother Stats file.

    Parameters
    ----------
    assembly_name : str
        ``assemblies.name`` the records belong to.
    stats_filename : str
        Stats filename to look up in ``overview_records.sources_signal_stats``.
    db_path : str or :class:`~pathlib.Path`, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    list of str
        ``overview_records.filename`` of the matching records not merged into
        another one (same filter as :func:`get_stats_files_for_assembly`),
        oldest ``t0`` first; empty if none.
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        query = """
            SELECT filename
            FROM overview_records
            WHERE assembly_name = ? AND merged_into IS NULL
              AND list_contains(sources_signal_stats, ?)
            ORDER BY t0, filename
        """
        rows = conn.execute(query, [assembly_name, stats_filename]).fetchall()
    return [r[0] for r in rows]


def get_assembly_history_for_magnet(magnet_name, db_path=None):
    """Return every assembly a magnet has been linked to, ordered by commissioning date.

    Parameters
    ----------
    magnet_name : str
        ``magnets.name`` to look up.
    db_path : str, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    list of dict
        One entry per linked assembly, ascending by ``commissioned_at``
        (NULLs last), with ``assembly_name``, ``housing``, ``status``,
        ``commissioned_at``, ``decommissioned_at``.
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        query = """
            SELECT a.name AS assembly_name, a.housing, a.status,
                   a.commissioned_at, a.decommissioned_at
            FROM assembly_magnets AS sm
            JOIN assemblies AS a ON a.name = sm.assembly_name
            WHERE sm.magnet_name = ?
            ORDER BY a.commissioned_at NULLS LAST
        """
        df = conn.execute(query, [magnet_name]).df()
    df["commissioned_at"] = to_display_tz(df["commissioned_at"])
    df["decommissioned_at"] = to_display_tz(df["decommissioned_at"])
    return df.to_dict("records")


def get_magnet_history_for_part(part_name, db_path=None):
    """Return every magnet a part has been linked to, ordered by assembly date.

    Parameters
    ----------
    part_name : str
        ``parts.name`` to look up.
    db_path : str, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    list of dict
        One entry per linked magnet, ascending by ``magnets.assembled_at``
        (NULLs last), with ``magnet_name``, ``type``, ``status``,
        ``assembled_at``, ``rank``, ``coil_index``.
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        query = """
            SELECT m.name AS magnet_name, m.type, m.status, m.assembled_at,
                   mp.rank, mp.coil_index
            FROM magnet_parts AS mp
            JOIN magnets AS m ON m.name = mp.magnet_name
            WHERE mp.part_name = ?
            ORDER BY m.assembled_at NULLS LAST
        """
        df = conn.execute(query, [part_name]).df()
    df["assembled_at"] = to_display_tz(df["assembled_at"])
    return df.to_dict("records")


def get_assembly_history_for_part(part_name, db_path=None):
    """Return every assembly a part's magnet has been linked to, ordered by commissioning date.

    Traverses part -> magnet (via ``magnet_parts``) -> assembly (via
    ``assembly_magnets``), same shape as :func:`get_assembly_history_for_magnet`.

    Parameters
    ----------
    part_name : str
        ``parts.name`` to look up.
    db_path : str, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    list of dict
        One entry per linked assembly, ascending by ``commissioned_at``
        (NULLs last), with ``assembly_name``, ``housing``, ``status``,
        ``commissioned_at``, ``decommissioned_at``.
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        query = """
            SELECT a.name AS assembly_name, a.housing, a.status,
                   a.commissioned_at, a.decommissioned_at
            FROM magnet_parts AS mp
            JOIN assembly_magnets AS sm ON sm.magnet_name = mp.magnet_name
            JOIN assemblies AS a ON a.name = sm.assembly_name
            WHERE mp.part_name = ?
            ORDER BY a.commissioned_at NULLS LAST
        """
        df = conn.execute(query, [part_name]).df()
    df["commissioned_at"] = to_display_tz(df["commissioned_at"])
    df["decommissioned_at"] = to_display_tz(df["decommissioned_at"])
    return df.to_dict("records")


def get_hoop_stress_summary_for_part(part_name, db_path=None):
    """Aggregate a part's hoop-stress bin-stats and fatigue proxy across every experiment.

    Parameters
    ----------
    part_name : str
        ``parts.name`` to look up.
    db_path : str, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    dict
        ``n_experiments``, ``n_samples``, ``mean_MPa`` (time-weighted),
        ``stddev_MPa`` (time-weighted), ``peak_MPa``, ``n_cycles``,
        ``sum_range3`` [MPa^3]. Zeroed/``None`` if the part has no recorded
        hoop-stress data.
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        n_experiments, n_samples, sum_dt, sum_x_dt, sum_x2_dt, peak_MPa = conn.execute(
            """
            SELECT COUNT(DISTINCT experiment_id) AS n_experiments,
                   SUM(n_samples)  AS n_samples,
                   SUM(sum_dt)     AS sum_dt,
                   SUM(sum_x_dt)   AS sum_x_dt,
                   SUM(sum_x2_dt)  AS sum_x2_dt,
                   MAX(max_x)      AS peak_MPa
            FROM hoop_stress_bin_stats
            WHERE part_name = ?
            """,
            [part_name],
        ).fetchone()
        fatigue_row = conn.execute(
            "SELECT SUM(n_cycles), SUM(sum_range3) FROM hoop_stress_fatigue WHERE part_name = ?",
            [part_name],
        ).fetchone()

    mean_MPa = sum_x_dt / sum_dt if sum_dt else None
    stddev_MPa = None
    if sum_dt and mean_MPa is not None:
        variance = sum_x2_dt / sum_dt - mean_MPa**2
        stddev_MPa = variance**0.5 if variance > 0 else 0.0

    return {
        "n_experiments": n_experiments or 0,
        "n_samples": int(n_samples) if n_samples is not None else 0,
        "mean_MPa": mean_MPa,
        "stddev_MPa": stddev_MPa,
        "peak_MPa": peak_MPa,
        "n_cycles": fatigue_row[0] if fatigue_row and fatigue_row[0] is not None else 0.0,
        "sum_range3": fatigue_row[1] if fatigue_row and fatigue_row[1] is not None else 0.0,
    }


def get_hoop_stress_bin_stats_for_part(part_name, db_path=None):
    """Per-bin hoop-stress sample counts for a part, summed across every experiment.

    Parameters
    ----------
    part_name : str
        ``parts.name`` to look up.
    db_path : str, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    :class:`~pandas.DataFrame`
        One row per stress bin, with ``stress_bin_low``, ``stress_bin_high``
        [MPa], ``n_samples``, and ``sum_dt`` [s] (time spent at that stress
        level; divide by 3600 for hours), ascending by ``stress_bin_low``.
        Empty if the part has no recorded hoop-stress data.
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        return conn.execute(
            """
            SELECT stress_bin_low, stress_bin_high,
                   SUM(n_samples) AS n_samples, SUM(sum_dt) AS sum_dt
            FROM hoop_stress_bin_stats
            WHERE part_name = ?
            GROUP BY stress_bin_low, stress_bin_high
            ORDER BY stress_bin_low
            """,
            [part_name],
        ).df()


def get_hoop_stress_fatigue_for_part(part_name, db_path=None):
    """Per-experiment rainflow fatigue results for a part.

    Parameters
    ----------
    part_name : str
        ``parts.name`` to look up.
    db_path : str, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    :class:`~pandas.DataFrame`
        One row per contributing experiment, with ``ID``, ``Experiment``
        (:class:`~pandas.Timestamp`), ``Assembly``, ``File``, ``Cycles``
        (``n_cycles``), and ``Fatigue proxy (MPa^3)`` (``sum_range3``),
        ascending by the timestamp parsed from ``File``. Column names match
        the page's main experiments table so
        :func:`experiment_links.experiment_link` can be reused as-is. Empty
        if the part has no recorded fatigue data.
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        df = conn.execute(
            """
            SELECT f.experiment_id AS ID, e.name AS Experiment,
                   e.assembly_name AS Assembly, e.file AS File,
                   f.n_cycles AS Cycles, f.sum_range3 AS "Fatigue proxy (MPa^3)"
            FROM hoop_stress_fatigue AS f
            JOIN experiments AS e ON e.id = f.experiment_id
            WHERE f.part_name = ?
            ORDER BY e.name
            """,
            [part_name],
        ).df()
    df["Experiment"] = pd.to_datetime(df["Experiment"])
    return sort_by_file_timestamp(df, file_column="File")


def load_hoop_stress_history_for_part(part_name, db_path=None):
    """Load a part's chronologically-concatenated raw hoop-stress series.

    Reads the Parquet file written by ``magnetdb.py hoop-stress
    part-history`` (``<db_path's directory>/hoop_parquet/parts/<part_name>.parquet``);
    does not compute it if missing.

    Parameters
    ----------
    part_name : str
        ``parts.name`` to look up.
    db_path : str, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    :class:`~pandas.DataFrame` or None
        Columns ``timestamp``, ``hoop_stress_MPa``, ``experiment_id``,
        ``assembly_name``, or ``None`` if the file doesn't exist yet.
    """
    path = Path(db_path or DB_PATH).parent / "hoop_parquet" / "parts" / f"{part_name}.parquet"
    return pd.read_parquet(path) if path.exists() else None


@functools.lru_cache(maxsize=128)
def get_overview_record_sources(filename, db_path=None):
    """Fetch one overview_records row's housing, assembly, and source-file lists.

    Parameters
    ----------
    filename : str
        ``overview_records.filename`` primary key.
    db_path : str, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    dict or None
        Keys ``housing``, ``assembly_name``, ``sources_overview``,
        ``sources_archive``, ``sources_pupitre``, ``sources_default``,
        ``sources_spike``, ``sources_hybrid_kHz``, ``sources_hybrid_rms``,
        ``sources_hybrid_trigger``, ``sources_hybrid_vprocess``, ``t0``,
        ``duration``. ``None`` if *filename* has no matching row.
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        query = """
            SELECT housing, assembly_name, sources_overview, sources_archive,
                   sources_pupitre, sources_default, sources_spike,
                   sources_hybrid_kHz, sources_hybrid_rms,
                   sources_hybrid_trigger, sources_hybrid_vprocess, t0, duration
            FROM overview_records
            WHERE filename = ?
        """
        result = conn.execute(query, [filename]).df().to_dict("records")
    return result[0] if result else None


def get_db_counts(db_path=None):
    """Return row counts for the main DB-wide entity tables.

    Parameters
    ----------
    db_path : str, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    dict
        Keys ``housings``, ``assemblies``, ``magnets``, ``parts``,
        ``experiments``, ``overview_records`` (live rows only, i.e.
        ``merged_into IS NULL``), values are row counts.
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        query = """
            SELECT
                (SELECT COUNT(*) FROM housing_config) AS housings,
                (SELECT COUNT(*) FROM assemblies) AS assemblies,
                (SELECT COUNT(*) FROM magnets) AS magnets,
                (SELECT COUNT(*) FROM parts) AS parts,
                (SELECT COUNT(*) FROM experiments) AS experiments,
                (SELECT COUNT(*) FROM overview_records WHERE merged_into IS NULL) AS overview_records
        """
        row = conn.execute(query).fetchone()
        columns = [d[0] for d in conn.description]
    return dict(zip(columns, row))


@functools.lru_cache(maxsize=64)
def load_mrun_object(filename, housing):
    """Charge et retourne l'objet MagnetRun complet."""
    return load_mrun(filename=os.path.basename(filename), housing=housing)


def _to_pandas(df):
    """Return *df* as a pandas DataFrame (polars/narwhals ones are converted)."""
    if isinstance(df, pd.DataFrame):
        return df
    return df.to_pandas()


def group_data_pandas(mrun, group):
    """Return a MagnetRun's group data as a pandas DataFrame.

    python_magnetrun's ``get_group_data()`` returns a polars DataFrame for
    both pupitre and TDMS runs; the dashboard's plotting and stats code
    expects pandas.

    Parameters
    ----------
    mrun : :class:`~python_magnetrun.MagnetRun.MagnetRun`
        Loaded run.
    group : str
        Sensor group name, e.g. ``"Magnetic_Field"``.

    Returns
    -------
    :class:`~pandas.DataFrame`
        The ``"t"``/``"timestamp"`` columns plus every channel of *group*.

    Raises
    ------
    KeyError
        If *group* is not one of the run's groups.
    """
    return _to_pandas(mrun.MagnetData.get_group_data(group))


@functools.lru_cache(maxsize=64)
def get_group_dataframe(filename, housing, group_name):
    """Return get_group_data(group_name) for filename, cached per (filename, housing, group_name).

    get_group_data() re-slices/rebuilds a DataFrame on every call (for TDMS,
    via getTdmsData) — it isn't free even when load_mrun_object is a cache
    hit. Comparison-page callers all request the same group for the same
    files repeatedly (once per pair-graph), so this is cached separately.
    """
    mrun = load_mrun_object(filename, housing)
    return group_data_pandas(mrun, group_name)


@functools.lru_cache(maxsize=1)
def supervision_field_groups() -> dict[str, list[str]]:
    """Group SUPERVISION ``bdd`` fields by their defs-file ``"group"`` key.

    Mirrors :meth:`~python_magnetrun.magnetdata_pandas.PandasMagnetData._build_groups`,
    applied to ``supervision-bdd-defs.json`` — every field defined there is
    included regardless of whether it's present in the current
    ``Data/bdd.csv`` export; callers filter that separately.

    Returns
    -------
    dict
        ``{group_name: [field_key, ...]}``.
    """
    groups: dict[str, list[str]] = {}
    for key, entry in load_defs("supervision-bdd-defs.json").items():
        if key.startswith("_"):
            continue
        group = entry.get("group")
        if group:
            groups.setdefault(group, []).append(key)
    return groups


@functools.lru_cache(maxsize=64)
def load_supervision_bdd(start, end) -> pd.DataFrame:
    """Load SUPERVISION ``bdd`` site-level channels for one time window.

    Reads ``Data/bdd.csv`` (or ``SUPERVISION_BDD_CSV``), filtered to rows
    within ``[start, end]``, via DuckDB so the multi-million-row CSV is
    filtered on read rather than loaded fully into memory.

    Parameters
    ----------
    start : :class:`~datetime.datetime` or :class:`~pandas.Timestamp`
        Naive-UTC window start (matches ``bdd.csv``'s own ``timestamp``
        column and :class:`~python_magnetrun.MagnetRun.MagnetRun`'s
        ``start_timestamp``/``end_timestamp`` convention).
    end : :class:`~datetime.datetime` or :class:`~pandas.Timestamp`
        Naive-UTC window end.

    Returns
    -------
    :class:`~pandas.DataFrame`
        Columns ``timestamp``, ``t`` [s] (elapsed from *start*), plus
        whichever ``supervision-bdd-defs.json`` fields are present in the
        CSV. Empty (just ``timestamp``/``t``) if the CSV is missing or has
        no rows in range.
    """
    try:
        with duckdb.connect() as conn:
            df = conn.execute(
                "SELECT * FROM read_csv_auto(?) WHERE timestamp BETWEEN ? AND ? "
                "ORDER BY timestamp",
                [SUPERVISION_BDD_CSV, start, end],
            ).df()
    except duckdb.Error:
        return pd.DataFrame(
            {"timestamp": pd.Series(dtype="datetime64[ns]"), "t": pd.Series(dtype="float64")}
        )

    fields = [k for k in load_defs("supervision-bdd-defs.json") if not k.startswith("_")]
    df = df[["timestamp"] + [f for f in fields if f in df.columns]]
    df["t"] = (df["timestamp"] - pd.Timestamp(start)).dt.total_seconds()
    return df


def supervision_field_options(group_name: str) -> list[dict]:
    """Build Dash checklist options for one SUPERVISION ``bdd`` group.

    Each option's ``"value"`` is prefixed ``"supervision:"`` so it can't
    collide with a same-named native sensor value in a merged checklist
    (see ``pages/file_viewer.py``'s ``update_sensors_menus``).

    Parameters
    ----------
    group_name : str
        A key of :func:`supervision_field_groups`.

    Returns
    -------
    list of dict
        ``[{"label": str, "value": str}, ...]``.
    """
    defs = load_defs("supervision-bdd-defs.json")
    options = []
    for field in supervision_field_groups().get(group_name, []):
        entry = defs[field]
        symbol = entry.get("symbol")
        unit = entry.get("unit")
        if symbol and unit:
            suffix = f" ({symbol} [{unit}])"
        elif symbol:
            suffix = f" ({symbol})"
        else:
            suffix = ""
        options.append(
            {"label": f"{field} [SUPERVISION]{suffix}", "value": f"supervision:{field}"}
        )
    return options


def merge_supervision_group_entries(group_entries: dict) -> dict:
    """Add SUPERVISION ``bdd`` fields to an ``overview_records``/``defaults_spikes``-style group-entries map.

    Merges into a same-named native group's entry list when one already
    exists (e.g. ``"Refroidissement"``), or adds a fresh group otherwise
    (``"Water_Resistivity"``/``"Loop_Pressurisation"`` never have a native
    counterpart in either format).

    Parameters
    ----------
    group_entries : dict
        Result of :func:`get_overview_group_entries`.

    Returns
    -------
    dict
        A new dict — *group_entries* plus one entry per SUPERVISION field,
        shaped like a native entry (``{"label", "value", "channels"}``) but
        under the pseudo-format ``"supervision"`` in ``"channels"``, so
        :func:`collect_supervision_files_data` can resolve it later.
    """
    merged = dict(group_entries)
    for group_name, fields in supervision_field_groups().items():
        new_entries = [
            {**option, "channels": {"supervision": {"group": group_name, "channel": field}}}
            for field, option in zip(fields, supervision_field_options(group_name))
        ]
        merged[group_name] = list(merged.get(group_name, [])) + new_entries
    return merged


def collect_supervision_files_data(
    group_name: str, selected_values: list, group_entries: dict, start, end
) -> list[dict]:
    """Resolve a SUPERVISION-sourced ``files_data`` entry for a display block's checked channels.

    Mirrors :func:`collect_group_files_data`'s per-file entry shape for the
    ``"supervision"`` pseudo-format, so the result can be appended to its
    output and passed straight into :func:`magnetdb_plot.create_annotated_plot`.

    Parameters
    ----------
    group_name : str
        The display block's key (as used in *group_entries*).
    selected_values : list of str
        Checklist ``"value"`` strings currently checked for this block.
    group_entries : dict
        Full ``{group_name: [...]}`` mapping, as returned by
        :func:`merge_supervision_group_entries`.
    start : :class:`~datetime.datetime` or :class:`~pandas.Timestamp`
        Naive-UTC window start.
    end : :class:`~datetime.datetime` or :class:`~pandas.Timestamp`
        Naive-UTC window end.

    Returns
    -------
    list of dict
        ``[{"file": "SUPERVISION", "df": DataFrame, "sensors":
        ["supervision:field", ...], "mrun": None, "native_group":
        group_name}]`` if any *selected_values* has a ``"supervision"``
        channel, else ``[]``. ``"sensors"`` stays ``"supervision:"``-prefixed
        (the ``df``'s data columns are renamed to match) rather than the bare
        field name, so :func:`~magnetdb_plot.create_annotated_plot`'s
        ``_resolve_field_override(group_name, sensor)`` lookup is
        collision-free even when a field shares its bare name with a native
        sensor in this same group (e.g. pupitre's own ``"teb"`` vs.
        SUPERVISION's ``"teb"``) — mirrors ``pages/file_viewer.py``'s
        ``update_outputs``.
    """
    channels_by_value = {e["value"]: e["channels"] for e in group_entries.get(group_name, [])}
    fields = [
        channels_by_value[v]["supervision"]["channel"]
        for v in selected_values
        if "supervision" in channels_by_value.get(v, {})
    ]
    if not fields:
        return []
    prefixed = [f"supervision:{f}" for f in fields]
    df = load_supervision_bdd(start, end).rename(columns=dict(zip(fields, prefixed)))
    return [
        {"file": "SUPERVISION", "df": df, "sensors": prefixed, "mrun": None, "native_group": group_name}
    ]


_FIELD_COLUMN_CANDIDATES = ("Field", "Champ_magn")

# Total-power channel to time-integrate for Energy, keyed by data format:
# pupitre exposes "Ptot" [MW] directly; TDMS/pigbrother exposes
# "Puissance_Alims" [W] under the "Puissances" group.
_POWER_KEY_BY_TYPE = {
    DataType.PUPITRE: "Ptot",
    DataType.TDMS: "Puissances/Puissance_Alims",
}

# Magnet power of pupitre runs only (an energy cross-check against the
# Overview "Puissance_Alims"): pass as get_energy_stats(power_keys=...).
PMAGNET_POWER_KEYS = {DataType.PUPITRE: "Pmagnet"}

_J_TO_MWH = 3.6e9  # J -> MWh


def _get_column_with_time(mrun, key):
    """Return a DataFrame with *key*'s column plus its ``"t"``/``"timestamp"`` columns.

    ``getData(key)`` alone drops the time columns for TDMS data (a
    ``"Group/Channel"`` request returns only that channel), so TDMS runs are
    read a full group at a time instead; pupitre/ensight runs are one flat
    table and can request the columns directly.

    Parameters
    ----------
    mrun : :class:`~python_magnetrun.MagnetRun.MagnetRun`
        Loaded run to read from.
    key : str
        Bare column name (pupitre/ensight) or ``"Group/Channel"`` (tdms).

    Returns
    -------
    :class:`~pandas.DataFrame`
        *key*'s column (short name) plus whichever of ``"t"``/``"timestamp"``
        are present.
    """
    column = key.split("/")[-1]
    if mrun.MagnetData.Type == DataType.TDMS:
        group = key.split("/")[0]
        df = group_data_pandas(mrun, group)
        return df[[c for c in (column, "t", "timestamp") if c in df.columns]]
    keys = mrun.MagnetData.getKeys()
    cols = [column] + [c for c in ("t", "timestamp") if c in keys]
    return _to_pandas(mrun.MagnetData.getData(cols))


def filter_by_x_range(df, x_col, x_range):
    """Restrict *df* to rows within *x_range* (inclusive) along *x_col*.

    Parameters
    ----------
    df : :class:`~pandas.DataFrame`
    x_col : str
        ``"timestamp"`` or ``"t"``.
    x_range : list or None
        ``[start, end]`` in *x_col* units, or ``None`` to return *df* unchanged.

    Returns
    -------
    :class:`~pandas.DataFrame`
        *df* unchanged if *x_range* is ``None``; filtered rows if *x_col* is
        present; an empty slice if *x_col* is missing from *df* (the run has
        no usable time axis to filter by).
    """
    if x_range is None:
        return df
    if x_col not in df.columns:
        return df.iloc[0:0]
    lo, hi = x_range
    if x_col == "timestamp":
        lo, hi = pd.Timestamp(lo), pd.Timestamp(hi)
    else:
        lo, hi = float(lo), float(hi)
    return df[(df[x_col] >= lo) & (df[x_col] <= hi)]


def get_field_column_stats(mruns, x_range=None, x_col="timestamp", candidates=_FIELD_COLUMN_CANDIDATES):
    """Aggregate min/mean/max/std of the magnetic-field column across MagnetRun objects.

    Looks for whichever of ``"Field"`` (pupitre) or ``"Champ_magn"``
    (pigbrother/tdms) is present in each :class:`~python_magnetrun.MagnetRun.MagnetRun`'s
    columns — matched either bare (pupitre) or as the suffix of a
    ``"Group/Channel"`` key (tdms, e.g. ``"Courants_Alimentations/Champ_magn"``).
    Values are converted to tesla before being combined across *mruns*,
    since ``"Field"`` is natively tesla and ``"Champ_magn"`` is natively
    millitesla — used to summarize a single file (one-element list) or a
    whole overview record's source files.

    Parameters
    ----------
    mruns : list of :class:`~python_magnetrun.MagnetRun.MagnetRun`
        Loaded MagnetRun objects to search.
    x_range : list, optional
        ``[start, end]`` in *x_col* units to restrict the aggregation to
        (e.g. a graph's current zoom); ``None`` uses each run's full data.
    x_col : str, optional
        ``"timestamp"`` or ``"t"`` — which column *x_range* is expressed in.
    candidates : tuple of str, optional
        Column names to look for, bare or as a ``"Group/Channel"`` suffix
        (default ``("Field", "Champ_magn")``; e.g. ``("SupraField",)``).

    Returns
    -------
    dict or None
        Keys ``column`` (the first of *candidates* found, e.g. ``"Field"`` or
        ``"Champ_magn"``), ``unit`` (str, ``"tesla"`` when resolvable, else
        ``None``), ``min``, ``mean``, ``max``, ``std`` [tesla], ``values``
        (:class:`~numpy.ndarray`, the combined tesla values feeding the
        stats — for building a histogram). ``None`` if none of *mruns* has
        either column, or no non-null values were found in range.
    """
    values = []
    column_found = None
    target_unit = None
    for mrun in mruns:
        keys = mrun.MagnetData.getKeys()
        key = next(
            (
                k for k in keys
                if k in candidates or k.split("/")[-1] in candidates
            ),
            None,
        )
        if key is None:
            continue
        column = key.split("/")[-1]
        df = filter_by_x_range(_get_column_with_time(mrun, key), x_col, x_range)
        column_data = df[column].dropna() if column in df.columns else pd.Series(dtype=float)
        if column_data.empty:
            continue
        try:
            _, column_unit = mrun.MagnetData.getUnitKey(key)
        except (KeyError, RuntimeError):
            column_unit = None
        if target_unit is None and column_unit is not None:
            try:
                target_unit = (1 * column_unit).to("tesla").units
            except pint.errors.DimensionalityError:
                target_unit = column_unit
        if column_found is None:
            column_found = column
        values.append(pd.Series(plot.convert_values_to_unit(column_data, column_unit, target_unit)))

    if column_found is None or not values:
        return None

    combined = pd.concat(values)
    return {
        "column": column_found,
        "unit": str(target_unit) if target_unit is not None else None,
        "min": float(combined.min()),
        "mean": float(combined.mean()),
        "max": float(combined.max()),
        "std": float(combined.std()),
        "values": combined.to_numpy(),
    }


def get_pupitre_field_stats(
    mruns, x_range=None, x_col="timestamp", columns=("SupraField", "TotalField")
):
    """Min/mean/max/std of extra field columns, read from the pupitre runs only.

    Parameters
    ----------
    mruns : list of :class:`~python_magnetrun.MagnetRun.MagnetRun`
        Loaded MagnetRun objects; only those of pupitre format are used.
    x_range : list, optional
        ``[start, end]`` in *x_col* units to restrict the aggregation to;
        ``None`` uses each run's full data.
    x_col : str, optional
        ``"timestamp"`` or ``"t"`` — which column *x_range* is expressed in.
    columns : tuple of str, optional
        Pupitre columns to summarize, in order (e.g. ``"SupraField"`` [T],
        ``"TotalField"`` [T] of the M8 Hybrid).

    Returns
    -------
    list of dict
        One :func:`get_field_column_stats` result per column of *columns*
        found in the pupitre runs, in *columns* order; empty if none.
    """
    pupitre = [m for m in mruns if m.MagnetData.Type == DataType.PUPITRE]
    stats = (
        get_field_column_stats(pupitre, x_range=x_range, x_col=x_col, candidates=(column,))
        for column in columns
    )
    return [s for s in stats if s is not None]


def get_energy_stats(mruns, x_range=None, x_col="timestamp", power_keys=None):
    """Time-integrate each MagnetRun's total-power channel and sum the result.

    Uses ``"Ptot"`` [MW] for pupitre-format runs and
    ``"Puissances/Puissance_Alims"`` [W] for TDMS/pigbrother-format runs
    (see :data:`_POWER_KEY_BY_TYPE`) — whichever applies to each run in
    *mruns*. Runs of another format, or missing the relevant channel, are
    skipped. Integration always uses each run's ``"t"`` (elapsed seconds)
    column, regardless of *x_col*, so the result reflects real elapsed time
    even when *x_col* is ``"timestamp"``.

    Parameters
    ----------
    mruns : list of :class:`~python_magnetrun.MagnetRun.MagnetRun`
        Loaded MagnetRun objects to sum energy across.
    x_range : list, optional
        ``[start, end]`` in *x_col* units to restrict the integration to
        (e.g. a graph's current zoom); ``None`` integrates each run's full data.
    x_col : str, optional
        ``"timestamp"`` or ``"t"`` — which column *x_range* is expressed in.
    power_keys : dict, optional
        Power channel to integrate by :class:`~python_magnetrun.magnetdata_base.DataType`
        (default :data:`_POWER_KEY_BY_TYPE`; e.g. :data:`PMAGNET_POWER_KEYS`
        for the pupitre ``"Pmagnet"`` [MW]). Runs of a type without an entry
        are skipped.

    Returns
    -------
    dict or None
        Keys ``energy_mwh`` (float) and ``n_included`` (int, number of
        *mruns* that contributed). ``None`` if no run had a usable power
        channel in range.
    """
    total_j = 0.0
    n_included = 0
    for mrun in mruns:
        key = (power_keys or _POWER_KEY_BY_TYPE).get(mrun.MagnetData.Type)
        if key is None or key not in mrun.MagnetData.getKeys():
            continue
        column = key.split("/")[-1]
        df = filter_by_x_range(_get_column_with_time(mrun, key), x_col, x_range)
        if column not in df.columns or "t" not in df.columns:
            continue
        df = df[[column, "t"]].dropna().sort_values("t")
        if len(df) < 2:
            continue
        try:
            _, unit = mrun.MagnetData.getUnitKey(key)
            power_w = (df[column].to_numpy() * unit).to("watt").magnitude
        except (KeyError, RuntimeError, pint.errors.DimensionalityError):
            continue
        total_j += float(np.trapezoid(power_w, df["t"].to_numpy()))
        n_included += 1

    if n_included == 0:
        return None
    return {"energy_mwh": total_j / _J_TO_MWH, "n_included": n_included}


def parse_magnet_filename(filename):
    """
    Extracts the datetime from a Pupitre or PigBrother filename.
    Returns datetime object ou None si aucun format ne correspond.
    """
    # 1. Format Pupitre : "2025.01.24 - 10:30:29.txt"
    if filename.endswith(".txt"):
        # On cherche un pattern AAAA.MM.JJ - HH:MM:SS
        match = re.search(r"(\d{4})\.(\d{2})\.(\d{2})\s*-\s*(\d{2}):(\d{2})", filename)
        if match:
            year, month, day, hour, minute = match.groups()
            return datetime(int(year), int(month), int(day), int(hour), int(minute))

    # 2. Format PigBrother : "M9_Archive_251202-1430.tdms"
    elif filename.endswith(".tdms"):
        match = re.search(r"(\d{2})(\d{2})(\d{2})-(\d{2})(\d{2})", filename)
        if match:
            year_short, month, day, hour, minute = match.groups()
            # On reconstruit l'année complète (ex: 25 -> 2025)
            year = 2000 + int(year_short)
            return datetime(year, int(month), int(day), int(hour), int(minute))

    return None


def sort_by_file_timestamp(df, group_columns=None, file_column="file"):
    """Sort *df* by *group_columns* then by the timestamp parsed from *file_column*.

    Row order by ``name``/``file`` string alone is unreliable in general:
    Pupitre filenames happen to sort correctly as strings, but PigBrother
    filenames don't share that format, so mixing sources requires parsing
    the embedded timestamp via :func:`parse_magnet_filename`.

    Parameters
    ----------
    df : :class:`~pandas.DataFrame`
        Rows to sort; must have *file_column*.
    group_columns : list of str, optional
        Outer sort keys applied before the parsed timestamp (e.g.
        ``["Magnet"]``). Defaults to none.
    file_column : str, optional
        Column holding the Pupitre/PigBrother filename. Defaults to
        ``"file"``.

    Returns
    -------
    :class:`~pandas.DataFrame`
        *df* sorted ascending; rows whose filename doesn't parse sort first
        (matching :func:`get_all_experiments`'s existing convention).
    """
    sort_key = df[file_column].apply(lambda f: parse_magnet_filename(f) or datetime.min)
    return (
        df.assign(_file_dt=sort_key)
        .sort_values(list(group_columns or []) + ["_file_dt"])
        .drop(columns="_file_dt")
    )


def check_same_date(file_pupitre, file_pigbrother, tol=5):
    """
    Check if the Pupitre and PigBrother files are within a certain tolerance in minutes.
    """
    dt_pupitre = parse_magnet_filename(file_pupitre)
    dt_pigbrother = parse_magnet_filename(file_pigbrother)

    if dt_pupitre is None or dt_pigbrother is None:
        return False

    time_lag = abs(dt_pupitre - dt_pigbrother)

    tol_limit = timedelta(minutes=tol)
    
    # Comparaison directe des objets datetime (Année, Mois, Jour, Heure, Minute)
    return time_lag <= tol_limit


def load_json_config(filepath):
    """Load a JSON configuration file and return its content as a dictionary."""
    if os.path.exists(filepath):
        try:
            with open(filepath, encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"Error loading JSON config {filepath}: {e}")
    return {}


_USER_GROUP_ORDER_PATH = Path.home() / ".config" / "magnetdb" / "group_order.json"
_BUNDLED_GROUP_ORDER_PATH = Path(__file__).parent / "group_order.json"


def _load_group_order() -> list[str]:
    """Load the configured sensor-group display order.

    Resolved in order: ``~/.config/magnetdb/group_order.json`` if present, else
    the bundled default shipped next to this module. Returns an empty list
    (no reordering) if neither is readable.

    Returns
    -------
    list of str
        Group names in the desired display order.
    """
    for candidate in (_USER_GROUP_ORDER_PATH, _BUNDLED_GROUP_ORDER_PATH):
        if candidate.exists():
            try:
                with open(candidate, encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                print(f"Error loading group order {candidate}: {e}")
    return []


_GROUP_ORDER = _load_group_order()


def order_groups(group_names: list[str]) -> list[str]:
    """Reorder group names per the configured sensor-group display order.

    Groups listed in ``group_order.json`` appear first, in that order; any
    group not listed keeps its original relative position and is appended
    after the listed ones.

    Parameters
    ----------
    group_names : list of str
        Group names in their original (unordered) sequence.

    Returns
    -------
    list of str
        *group_names* reordered per the configured group order.
    """
    priority = {name: i for i, name in enumerate(_GROUP_ORDER)}
    listed = sorted(
        (g for g in group_names if g in priority), key=lambda g: priority[g]
    )
    unlisted = [g for g in group_names if g not in priority]
    return listed + unlisted


_PUPITRE_DEFS = load_defs(resolve_defs_file("pupitre-defs.json"))

_DEFS_FORMAT_BY_DATATYPE = {
    DataType.PUPITRE: "pupitre",
    DataType.ENSIGHT: "pupitre",
    DataType.TDMS: "pigbrother",
}

# Channels with a defs.json alias to a tdms channel that isn't actually wired
# for this housing/magnet type — kept in the schema for other magnets, but
# not meaningful to display here.
_GROUP_CHANNEL_EXCLUSIONS = {
    "Tensions_Aimant": {"Ucoil2", "Ucoil3", "Ucoil4"},
}


def get_overview_group_entries(regular_files, housing):
    """Build per-group checklist entries for the overview-records page.

    Groups are keyed on pupitre's group vocabulary first. A pupitre channel
    with a ``pigbrother`` alias whose target ``Group/Channel`` is actually
    present among the tdms (overview/archive) files is folded into one
    matched entry spanning both files' channel names — this is what pulls a
    channel like ``Champ_magn`` into the ``Magnetic_Field`` block instead of
    its native ``Courants_Alimentations`` tdms group, since the alias
    target's own group is resolved explicitly rather than assumed equal to
    the pupitre group. Channels with no match (no alias, or the aliased tdms
    channel isn't present in this record) stay standalone. Leftover tdms
    channels not consumed by any match are appended as their own entries,
    under a block keyed by their tdms group name (merged into a same-named
    pupitre block when one already exists).

    Parameters
    ----------
    regular_files : list of str
        Overview + archive + pupitre source filenames for one overview record.
    housing : str
        Housing identifier, forwarded to :func:`load_mrun_object`.

    Returns
    -------
    dict
        ``{group_name: [{"label": str, "value": str, "channels": {fmt:
        {"group": str, "channel": str}}}]}``. Each format's entry carries its
        own native group name — the pigbrother side of a matched entry keeps
        its own tdms group (e.g. ``Courants_Alimentations``) rather than the
        pupitre block's group (e.g. ``Magnetic_Field``), since callers must
        query each file under its own format's group, not the block's key.
        Groups left empty by exclusions are dropped; the remaining keys are
        ordered per :func:`order_groups` (configured order first, then any
        unlisted groups keeping their pupitre-first, alphabetical-within-format
        position). GR-role currents (e.g. ``IH``/``IB``) have no fixed
        ``defs.json`` alias — which GR1/GR2 role they play is housing-dependent
        (see :mod:`python_magnetrun.housing_config`) — so they are matched to
        ``Courant_GR1``/``Courant_GR2`` via :func:`~python_magnetrun.housing_config.get_housing_config`
        instead.
    """
    pupitre_columns = {}
    tdms_columns = {}
    pupitre_mrun_by_channel = {}
    tdms_mrun_by_channel = {}
    pupitre_start = None

    for filename in regular_files or []:
        mrun = load_mrun_object(filename, housing)
        if mrun is None:
            continue
        fmt = _DEFS_FORMAT_BY_DATATYPE.get(mrun.MagnetData.Type)
        if fmt is None:
            continue
        if fmt == "pupitre" and pupitre_start is None:
            pupitre_start = parse_txt_filename(filename)
        target = pupitre_columns if fmt == "pupitre" else tdms_columns
        for group_name in mrun.MagnetData.list_groups():
            if group_name == "Infos":
                continue
            columns = [
                c for c in get_group_dataframe(filename, housing, group_name).columns
                if c not in ("t", "timestamp")
            ]
            target.setdefault(group_name, set()).update(columns)
            if fmt == "pupitre":
                for c in columns:
                    pupitre_mrun_by_channel.setdefault(c, mrun)
            else:
                for c in columns:
                    tdms_mrun_by_channel.setdefault((group_name, c), mrun)

    entries = {}
    consumed_tdms = set()

    gr_current_alias = {}
    if pupitre_columns:
        # wiring in force at the first pupitre file (file names are Paris local time)
        cfg = get_housing_config(
            housing,
            at=pupitre_start.replace(tzinfo=ZoneInfo("Europe/Paris")) if pupitre_start else None,
        )
        for role_channel, tchan in (
            (cfg.reference_gr1_current, "Courant_GR1"),
            (cfg.reference_gr2_current, "Courant_GR2"),
        ):
            if role_channel:
                gr_current_alias[role_channel] = ("Courants_Alimentations", tchan)

    for group_name in sorted(pupitre_columns):
        excluded = _GROUP_CHANNEL_EXCLUSIONS.get(group_name, set())
        group_entries = []
        for channel in sorted(pupitre_columns[group_name]):
            if channel in excluded:
                continue
            symbol, unit = plot.group_display_unit(
                pupitre_mrun_by_channel[channel], group_name, channel
            )
            alias = _PUPITRE_DEFS.get(channel, {}).get("aliases", {}).get("pigbrother")
            matched = None
            if alias and "/" in alias:
                tgroup, tchan = alias.split("/", 1)
                if tchan in tdms_columns.get(tgroup, set()):
                    matched = (tgroup, tchan)
            elif channel in gr_current_alias:
                tgroup, tchan = gr_current_alias[channel]
                if tchan in tdms_columns.get(tgroup, set()):
                    matched = (tgroup, tchan)
            if matched:
                tgroup, tchan = matched
                consumed_tdms.add(matched)
                group_entries.append({
                    "label": plot.format_sensor_label(f"{channel} / {tchan}", symbol, unit),
                    "value": f"{group_name}::{channel}::pigbrother::{tchan}",
                    "channels": {
                        "pupitre": {"group": group_name, "channel": channel},
                        "pigbrother": {"group": tgroup, "channel": tchan},
                    },
                })
            else:
                group_entries.append({
                    "label": plot.format_sensor_label(channel, symbol, unit),
                    "value": f"{group_name}::{channel}",
                    "channels": {"pupitre": {"group": group_name, "channel": channel}},
                })
        entries[group_name] = group_entries

    for tgroup in sorted(tdms_columns):
        leftover = sorted(
            c for c in tdms_columns[tgroup] if (tgroup, c) not in consumed_tdms
        )
        if not leftover:
            continue
        group_entries = entries.setdefault(tgroup, [])
        for channel in leftover:
            symbol, unit = plot.group_display_unit(
                tdms_mrun_by_channel[(tgroup, channel)], tgroup, channel
            )
            group_entries.append({
                "label": plot.format_sensor_label(channel, symbol, unit),
                "value": f"{tgroup}::pigbrother::{channel}",
                "channels": {"pigbrother": {"group": tgroup, "channel": channel}},
            })

    entries = {g: e for g, e in entries.items() if e}
    return {g: entries[g] for g in order_groups(list(entries.keys()))}


def collect_group_files_data(mruns, housing, group_name, selected_values, group_entries):
    """Resolve per-file (dataframe, sensors) for a display block's checked channels.

    A display block is keyed by its pupitre-side group name, but a
    cross-format-matched channel's pigbrother data lives under its own,
    differently-named tdms group (see :func:`get_overview_group_entries`).
    Each file is therefore queried under whichever native group its own
    format's ``channels`` entry names, not under *group_name* itself. The
    match is done per-format (not just per-group-name) because a pupitre
    group and a pigbrother group can coincidentally share the same name
    (e.g. ``Courants_Alimentations`` is both a native pupitre group and the
    tdms group backing ``Magnetic_Field``'s ``Champ_magn``) while holding
    unrelated columns.

    Parameters
    ----------
    mruns : dict
        ``{filename: MagnetRun or None}`` for every regular file of the record.
    housing : str
        Housing identifier, forwarded to :func:`get_group_dataframe`.
    group_name : str
        The display block's key (as used in *group_entries*).
    selected_values : list of str
        Checklist ``"value"`` strings currently checked for this block.
    group_entries : dict
        Full ``{group_name: [...]}`` mapping from :func:`get_overview_group_entries`.

    Returns
    -------
    list of dict
        ``[{"file": str, "df": DataFrame, "sensors": list of str, "mrun":
        MagnetRun, "native_group": str}, ...]``, ready for
        :func:`magnetdb_plot.create_annotated_plot`. ``native_group`` is the
        sensors' own format-native group (e.g. ``Courants_Alimentations`` for
        Champ_magn), which can differ from *group_name* — callers must
        resolve units against it, not *group_name*, or a cross-format match's
        unit lookup silently fails (see :func:`magnetdb_plot.group_display_unit`).
    """
    channels_by_value = {e["value"]: e["channels"] for e in group_entries.get(group_name, [])}
    selected_channels = [
        (fmt, info)
        for value in selected_values
        for fmt, info in channels_by_value.get(value, {}).items()
    ]

    files_data = []
    for filename, mrun in mruns.items():
        if mrun is None:
            continue
        fmt = _DEFS_FORMAT_BY_DATATYPE.get(mrun.MagnetData.Type)
        mrun_groups = set(mrun.MagnetData.list_groups())
        sensors_by_native_group = {}
        for info_fmt, info in selected_channels:
            if info_fmt == fmt and info["group"] in mrun_groups:
                sensors_by_native_group.setdefault(info["group"], []).append(info["channel"])

        for native_group, sensor_names in sensors_by_native_group.items():
            try:
                df = get_group_dataframe(filename, housing, native_group)
            except KeyError:
                continue
            file_sensors = [s for s in sensor_names if s in df.columns]
            if not file_sensors:
                continue
            files_data.append({
                "file": filename, "df": df, "sensors": file_sensors, "mrun": mrun,
                "native_group": native_group,
            })
    return files_data


def collect_group_field_rows(regular_files, housing, group_name, group_entries):
    """Resolve every raw sensor name + source-type key in a display block, across formats.

    Used by the style-editor modal to list all styleable sensors for a block,
    regardless of current checklist selection. Only the exact channels named
    by this block's own entries are considered (not every column of whatever
    native group happens to back one of them): a pigbrother group backing one
    matched channel here can hold other channels that belong to a different
    display block entirely (e.g. ``Champ_magn`` and ``Courant_A1`` are both
    native to the pigbrother ``Courants_Alimentations`` group, but only
    ``Champ_magn`` belongs to the ``Magnetic_Field`` block — ``Courant_A1``
    belongs to the ``Courants_Alimentations`` block instead).

    Parameters
    ----------
    regular_files : list of str
        Overview + archive + pupitre source filenames for one overview record.
    housing : str
        Housing identifier, forwarded to :func:`load_mrun_object`.
    group_name : str
        The display block's key (as used in *group_entries*).
    group_entries : dict
        Full ``{group_name: [...]}`` mapping from :func:`get_overview_group_entries`.

    Returns
    -------
    tuple
        ``(field_rows, source_keys)`` — *field_rows* is a list of
        ``(sensor, source_key)`` tuples (one per distinct sensor, first source
        seen wins); *source_keys* is the list of distinct source-type keys
        encountered, in first-seen order.
    """
    channels_by_fmt = {}
    for entry in group_entries.get(group_name, []):
        for fmt, info in entry["channels"].items():
            channels_by_fmt.setdefault(fmt, {}).setdefault(info["group"], set()).add(info["channel"])

    field_rows = []
    seen_sensors = set()
    source_keys = []
    seen_sources = set()
    for filename in regular_files:
        mrun = load_mrun_object(filename, housing)
        if mrun is None:
            continue
        fmt = _DEFS_FORMAT_BY_DATATYPE.get(mrun.MagnetData.Type)
        groups_for_fmt = channels_by_fmt.get(fmt, {})
        mrun_groups = set(mrun.MagnetData.list_groups())

        source_key = plot.resolve_file_type_key(filename)
        matched_any = False
        for native_group, channel_names in groups_for_fmt.items():
            if native_group not in mrun_groups:
                continue
            try:
                df = get_group_dataframe(filename, housing, native_group)
            except KeyError:
                continue
            matched_any = True
            for sensor in channel_names:
                if sensor not in df.columns or sensor in seen_sensors:
                    continue
                seen_sensors.add(sensor)
                field_rows.append((sensor, source_key))
        if matched_any and source_key and source_key not in seen_sources:
            seen_sources.add(source_key)
            source_keys.append(source_key)

    return field_rows, source_keys


def get_comparable_pairs_for_group(group_name, selected_files, housing):
    """Build one entry per comparable channel in *group_name* for the selected files.

    Delegates the cross-format alias matching to
    ``python_magnetrun.field_defs.match_channels_across_formats``.
    """
    channels_by_type = {}
    for filename in selected_files or []:
        mrun = load_mrun_object(filename, housing)
        if mrun is None or group_name not in mrun.MagnetData.list_groups():
            continue
        columns = get_group_dataframe(filename, housing, group_name).columns
        channels_by_type.setdefault(mrun.MagnetData.Type, set()).update(
            c for c in columns if c not in ("t", "timestamp")
        )
    return match_channels_across_formats(channels_by_type, group_name)



def get_lag(df_pupitre, df_pb, column_current_pupitre='Idcct1', column_current_pigbrother='Courant_A1'):
    """
    Calculate the time lag with high precision using FFT on normalized derivatives.
    """

    # 1.Convert timestamps to seconds and extract current values
    t_pupitre = df_pupitre['timestamp'].astype('int64') / 10**9
    t_pb = df_pb['timestamp'].astype('int64') / 10**9

    y_pupitre = df_pupitre[column_current_pupitre].values
    y_pb = df_pb[column_current_pigbrother].values

    # 2. Identify the TRUE overlap zone (INTERSECTION, not union)
    t_min = max(t_pupitre.min(), t_pb.min())
    t_max = min(t_pupitre.max(), t_pb.max())

    if t_max - t_min < 10.0:
        return 0.0

    # 3. Create a common time vector with a fixed step (dt) for interpolation
    dt = 0.05
    t_commun = np.arange(t_min, t_max, dt)

    # 4. Linear interpolation of both signals onto the common time vector
    y_pupitre_interp = np.interp(t_commun, t_pupitre, y_pupitre)
    y_pb_interp = np.interp(t_commun, t_pb, y_pb)

    # 5. Normalization of both signals
    y_pup_norm = (y_pupitre_interp - np.mean(y_pupitre_interp)) / (np.std(y_pupitre_interp) + 1e-9)
    y_pb_norm = (y_pb_interp - np.mean(y_pb_interp)) / (np.std(y_pb_interp) + 1e-9)

    # 6. Compute the derivatives of the normalized signals
    dy_pupitre = np.gradient(y_pup_norm)
    dy_pb = np.gradient(y_pb_norm)

    # 7. Correlation using FFT
    correlation = sg.correlate(dy_pupitre, dy_pb, mode='full', method='fft')
    lags = sg.correlation_lags(len(dy_pupitre), len(dy_pb), mode='full')

    # 8. Extract best shift (lag) in seconds
    index_max = np.argmax(correlation)
    best_lag_indices = lags[index_max]

    # Convert in seconds
    lag_seconds = float(best_lag_indices * dt)

    return lag_seconds


def get_housings(db_path=None):
    """Return the list of distinct housings defined in ``housing_config``, naturally sorted.

    Parameters
    ----------
    db_path : str or :class:`~pathlib.Path`, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    list of str
        Housing names (e.g. ``"M9"``, ``"M10"``), ordered with
        :func:`natsort.natsorted` so ``"M10"`` follows ``"M9"`` instead of
        preceding it lexicographically.
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        query = "SELECT DISTINCT name FROM housing_config WHERE name IS NOT NULL"
        names = conn.execute(query).df()["name"].tolist()
    return natsorted(names)


def get_housing_file_summary(db_path=None, assembly_names=None):
    """Return per-housing experiment/overview-record counts and time ranges.

    Parameters
    ----------
    db_path : str or :class:`~pathlib.Path`, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.
    assembly_names : collection of str, optional
        Restrict to these assemblies only. Defaults to all assemblies.

    Returns
    -------
    :class:`~pandas.DataFrame`
        One row per housing (naturally sorted, from :func:`get_housings`),
        with columns ``housing``, ``n_experiments``, ``experiments_start``,
        ``experiments_end`` (parsed from ``experiments.name``, ``NaT`` if
        unparseable or none) and ``n_overview_records``,
        ``overview_records_start``, ``overview_records_end`` (from live
        ``overview_records.t0``, i.e. ``merged_into IS NULL``).
    """
    exp_query = """
        SELECT a.housing AS housing, e.name AS experiment
        FROM experiments AS e
        JOIN assemblies AS a ON a.name = e.assembly_name
    """
    ov_query = "SELECT housing, t0 FROM overview_records WHERE merged_into IS NULL"
    params = []
    if assembly_names is not None:
        exp_query += " WHERE a.name = ANY(?)"
        ov_query += " AND assembly_name = ANY(?)"
        params = [list(assembly_names)]

    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        experiments_df = conn.execute(exp_query, params).df()
        overview_df = conn.execute(ov_query, params).df()

    experiments_df["experiment"] = pd.to_datetime(experiments_df["experiment"], errors="coerce")
    exp_summary = experiments_df.groupby("housing").agg(
        n_experiments=("housing", "size"),
        experiments_start=("experiment", "min"),
        experiments_end=("experiment", "max"),
    ).reset_index()

    overview_df["t0"] = pd.to_datetime(overview_df["t0"], errors="coerce")
    ov_summary = overview_df.groupby("housing").agg(
        n_overview_records=("housing", "size"),
        overview_records_start=("t0", "min"),
        overview_records_end=("t0", "max"),
    ).reset_index()

    summary = pd.DataFrame({"housing": get_housings(db_path)})
    summary = summary.merge(exp_summary, on="housing", how="left")
    summary = summary.merge(ov_summary, on="housing", how="left")
    summary["n_experiments"] = summary["n_experiments"].fillna(0).astype(int)
    summary["n_overview_records"] = summary["n_overview_records"].fillna(0).astype(int)
    return summary


def get_database_summary(db_path=None, assembly_names=None):
    """Aggregate DB-wide (or assembly-scoped) counts across every entity table.

    Parameters
    ----------
    db_path : str or :class:`~pathlib.Path`, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.
    assembly_names : collection of str, optional
        Restrict every category to rows reachable from this set of
        ``assemblies.name`` values. Defaults to no restriction (DB-wide).

    Returns
    -------
    dict
        ``housings`` : dict with ``total``, ``names`` (natsorted).
        ``assemblies`` : dict with ``total``, ``by_status``.
        ``magnets`` : dict with ``total``, ``by_status``.
        ``parts`` : dict with ``total`` (all part types), ``coil_total``,
        ``by_status`` (the latter two restricted to :data:`_COIL_PART_TYPES`).
        ``experiments`` : dict with ``total``, ``by_year_housing`` (a
        :class:`~pandas.DataFrame` indexed by year, one column per housing,
        parsed from ``experiments.file`` via :func:`parse_magnet_filename`).
        ``overview_records`` : same shape as ``experiments``, live rows
        only (``merged_into IS NULL``).
        ``manips`` : dict with ``total`` (unique ``users.acronym`` reachable
        via an in-scope linked experiment or overview record), ``from_date``,
        ``to_date`` (``None`` if nothing matches), ``by_year_housing`` (a
        :class:`~pandas.DataFrame` with one row per ``users`` row's
        ``hstart`` year and housing — every housing, including those with no
        assemblies in the DB — and columns ``year``, ``housing``, ``n``,
        ``with_exp``/``without_exp`` (non-empty / empty ``experiments_ids``),
        ``with_ov``/``without_ov`` (same for ``overview_records_ids``),
        ``no_hstop`` (sessions with no ``hstop``, never linked and excluded
        from the ``without_*`` counts); ``None`` when *assembly_names* is
        given).
    """
    scoped = assembly_names is not None

    if not scoped:
        housing_names = get_housings(db_path)
    else:
        with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
            housing_names = natsorted(
                conn.execute(
                    "SELECT DISTINCT housing FROM assemblies "
                    "WHERE name = ANY(?) AND housing IS NOT NULL",
                    [list(assembly_names)],
                ).df()["housing"].tolist()
            )
    housings = {"total": len(housing_names), "names": housing_names}

    if not scoped:
        assemblies = {
            "total": get_db_counts(db_path)["assemblies"],
            "by_status": get_status_counts("assemblies", db_path),
        }
    else:
        assemblies = {
            "total": len(assembly_names),
            "by_status": get_status_counts("assemblies", db_path, names=assembly_names),
        }

    if not scoped:
        magnets = {
            "total": get_db_counts(db_path)["magnets"],
            "by_status": get_status_counts("magnets", db_path),
        }
    else:
        with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
            magnet_names = conn.execute(
                "SELECT DISTINCT magnet_name FROM assembly_magnets WHERE assembly_name = ANY(?)",
                [list(assembly_names)],
            ).df()["magnet_name"].tolist()
        magnets = {
            "total": len(magnet_names),
            "by_status": get_status_counts("magnets", db_path, names=magnet_names),
        }

    if not scoped:
        coil_names = get_all_parts(db_path, types=_COIL_PART_TYPES)
        parts = {
            "total": get_db_counts(db_path)["parts"],
            "coil_total": len(coil_names),
            "by_status": get_status_counts("parts", db_path, names=coil_names),
        }
    else:
        with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
            part_rows = conn.execute(
                """
                SELECT DISTINCT p.name, p.type
                FROM assembly_magnets AS sm
                JOIN magnet_parts AS mp ON mp.magnet_name = sm.magnet_name
                JOIN parts AS p ON p.name = mp.part_name
                WHERE sm.assembly_name = ANY(?)
                """,
                [list(assembly_names)],
            ).df()
        coil_names = part_rows.loc[part_rows["type"].isin(_COIL_PART_TYPES), "name"].tolist()
        parts = {
            "total": len(part_rows),
            "coil_total": len(coil_names),
            "by_status": get_status_counts("parts", db_path, names=coil_names),
        }

    exp_query = """
        SELECT a.housing AS housing, e.file AS file
        FROM experiments AS e
        JOIN assemblies AS a ON a.name = e.assembly_name
    """
    exp_params = []
    if scoped:
        exp_query += " WHERE a.name = ANY(?)"
        exp_params = [list(assembly_names)]
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        exp_df = conn.execute(exp_query, exp_params).df()
    exp_total = len(exp_df)
    exp_dates = exp_df["file"].apply(parse_magnet_filename)
    exp_df["year"] = exp_dates.apply(lambda d: d.year if d is not None else None)
    exp_pivot_df = exp_df.dropna(subset=["year"])
    if exp_pivot_df.empty:
        exp_by_year_housing = pd.DataFrame()
    else:
        exp_pivot_df = exp_pivot_df.assign(year=exp_pivot_df["year"].astype(int))
        exp_by_year_housing = exp_pivot_df.groupby(["year", "housing"]).size().unstack(fill_value=0)
    experiments = {"total": exp_total, "by_year_housing": exp_by_year_housing}

    ov_query = "SELECT housing, EXTRACT(YEAR FROM t0) AS year FROM overview_records WHERE merged_into IS NULL"
    ov_params = []
    if scoped:
        ov_query += " AND assembly_name = ANY(?)"
        ov_params = [list(assembly_names)]
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        ov_df = conn.execute(ov_query, ov_params).df()
    ov_total = len(ov_df)
    ov_pivot_df = ov_df.dropna(subset=["year", "housing"])
    if ov_pivot_df.empty:
        ov_by_year_housing = pd.DataFrame()
    else:
        ov_pivot_df = ov_pivot_df.assign(year=ov_pivot_df["year"].astype(int))
        ov_by_year_housing = ov_pivot_df.groupby(["year", "housing"]).size().unstack(fill_value=0)
    overview_records = {"total": ov_total, "by_year_housing": ov_by_year_housing}

    exp_link_query = """
        SELECT u.acronym, e.file
        FROM users AS u, UNNEST(u.experiments_ids) AS t(eid)
        JOIN experiments AS e ON e.id = t.eid
    """
    exp_link_params = []
    if scoped:
        exp_link_query += " WHERE e.assembly_name = ANY(?)"
        exp_link_params = [list(assembly_names)]

    ov_link_query = """
        SELECT u.acronym, o.t0
        FROM users AS u, UNNEST(u.overview_records_ids) AS t(ovid)
        JOIN overview_records AS o ON o.filename = t.ovid AND o.merged_into IS NULL
    """
    ov_link_params = []
    if scoped:
        ov_link_query += " AND o.assembly_name = ANY(?)"
        ov_link_params = [list(assembly_names)]

    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        exp_link_df = conn.execute(exp_link_query, exp_link_params).df()
        ov_link_df = conn.execute(ov_link_query, ov_link_params).df()

    exp_link_dates = pd.to_datetime(exp_link_df["file"].apply(parse_magnet_filename)).dropna()
    ov_link_dates = ov_link_df["t0"].dropna()
    manip_date_parts = [s for s in (exp_link_dates, ov_link_dates) if not s.empty]
    manip_dates = pd.concat(manip_date_parts) if manip_date_parts else pd.Series(dtype="datetime64[ns]")
    manip_acronyms = set(exp_link_df["acronym"]) | set(ov_link_df["acronym"])
    # One manip per users row (overlapping M9i/M9e sessions are already merged
    # into one row). DB-wide only: unlinked rows cannot be tied to an assembly.
    manips_by_year_housing = None
    if not scoped:
        with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
            manips_by_year_housing = conn.execute(
                """
                SELECT
                    CAST(EXTRACT(YEAR FROM hstart) AS INTEGER) AS year,
                    housing,
                    COUNT(*) AS n,
                    COUNT(*) FILTER (WHERE len(experiments_ids) > 0) AS with_exp,
                    COUNT(*) FILTER (
                        WHERE hstop IS NOT NULL AND coalesce(len(experiments_ids), 0) = 0
                    ) AS without_exp,
                    COUNT(*) FILTER (WHERE len(overview_records_ids) > 0) AS with_ov,
                    COUNT(*) FILTER (
                        WHERE hstop IS NOT NULL AND coalesce(len(overview_records_ids), 0) = 0
                    ) AS without_ov,
                    COUNT(*) FILTER (WHERE hstop IS NULL) AS no_hstop
                FROM users
                WHERE hstart IS NOT NULL AND housing IS NOT NULL
                GROUP BY ALL
                ORDER BY year, housing
                """
            ).df()

    manips = {
        "total": len(manip_acronyms),
        "from_date": manip_dates.min() if not manip_dates.empty else None,
        "to_date": manip_dates.max() if not manip_dates.empty else None,
        "by_year_housing": manips_by_year_housing,
    }

    return {
        "housings": housings,
        "assemblies": assemblies,
        "magnets": magnets,
        "parts": parts,
        "experiments": experiments,
        "overview_records": overview_records,
        "manips": manips,
    }


def get_operation_log(db_path=None, table_name=None, operation=None, status=None):
    """Load ``operation_log`` audit rows, most recent first.

    Parameters
    ----------
    db_path : str, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.
    table_name : str, optional
        Restrict to this ``operation_log.table_name`` value. Defaults to no
        restriction.
    operation : str, optional
        Restrict to this ``operation_log.operation`` value. Defaults to no
        restriction.
    status : str, optional
        Restrict to this ``operation_log.status`` value. Defaults to no
        restriction.

    Returns
    -------
    :class:`~pandas.DataFrame`
        Columns ``ID``, ``Timestamp``, ``Operation``, ``Table``, ``Record``,
        ``User``, ``Status``, ``Details`` (``Details`` as raw JSON text),
        ordered by ``id`` descending.
    """
    conditions, params = [], []
    if table_name:
        conditions.append("table_name = ?")
        params.append(table_name)
    if operation:
        conditions.append("operation = ?")
        params.append(operation)
    if status:
        conditions.append("status = ?")
        params.append(status)
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        return conn.execute(
            f"""
            SELECT
                id AS "ID", ts AS "Timestamp", operation AS "Operation",
                table_name AS "Table", record_name AS "Record",
                username AS "User", status AS "Status", details AS "Details"
            FROM operation_log
            {where}
            ORDER BY id DESC
            """,
            params,
        ).df()


def get_operation_log_values(column, db_path=None):
    """Return distinct, sorted ``operation_log.<column>`` values.

    Parameters
    ----------
    column : str
        ``"table_name"``, ``"operation"``, or ``"status"``.
    db_path : str, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    list of str
        Non-null distinct values, ascending.
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        query = (
            f"SELECT DISTINCT {column} FROM operation_log "
            f"WHERE {column} IS NOT NULL ORDER BY {column}"
        )
        return conn.execute(query).df()[column].tolist()


def load_overview_records(db_path=None):
    """Load all overview_records rows, joined with their assembly and housing.

    Parameters
    ----------
    db_path : str, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    :class:`~pandas.DataFrame`
        One row per overview record, with ``Overview Record``, ``Assembly``,
        ``Housing``, ``Mode``, ``t0``, and ``Signal stats`` columns, most
        recent ``t0`` first (NULLs last).
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        return conn.execute("""
            SELECT
                filename AS "Overview Record",
                assembly_name AS Assembly,
                housing AS Housing,
                mode AS Mode,
                t0,
                array_to_string(COALESCE(sources_signal_stats, []), ', ') AS "Signal stats"
            FROM overview_records
            WHERE merged_into IS NULL
            ORDER BY t0 DESC NULLS LAST, filename
        """).df()


def load_assemblies_meta(db_path=None):
    """Load every assembly's name, housing, and commissioning window.

    Parameters
    ----------
    db_path : str, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    :class:`~pandas.DataFrame`
        One row per assembly (DB-wide, regardless of whether it has any
        experiments), with ``Assembly``, ``Housing``, ``Commissioned``, and
        ``Decommissioned`` columns. ``Decommissioned`` is ``NaT`` for
        assemblies still in operation.
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        return conn.execute("""
            SELECT
                name AS Assembly,
                housing AS Housing,
                commissioned_at AS Commissioned,
                decommissioned_at AS Decommissioned
            FROM assemblies
        """).df()


def assemblies_active_in_year(assemblies_meta, year):
    """Return assembly names whose commissioning window overlaps *year*.

    Parameters
    ----------
    assemblies_meta : :class:`~pandas.DataFrame`
        Must have ``Assembly``, ``Commissioned``, ``Decommissioned``
        columns, as returned by :func:`load_assemblies_meta`.
    year : int
        Calendar year to test for overlap.

    Returns
    -------
    set of str
        Assembly names commissioned on or before *year*, and either still
        in operation (``Decommissioned`` is ``NaT``) or decommissioned on
        or after *year*.
    """
    overlap = (assemblies_meta["Commissioned"].dt.year <= year) & (
        assemblies_meta["Decommissioned"].isna() | (assemblies_meta["Decommissioned"].dt.year >= year)
    )
    return set(assemblies_meta.loc[overlap, "Assembly"])


def assemblies_year_range(assemblies_meta):
    """Return the inclusive calendar-year span covered by *assemblies_meta*.

    Parameters
    ----------
    assemblies_meta : :class:`~pandas.DataFrame`
        Must have ``Commissioned``, ``Decommissioned`` columns, as returned
        by :func:`load_assemblies_meta`.

    Returns
    -------
    tuple of int, optional
        ``(min_year, max_year)`` spanning every assembly's commissioned
        year through its decommissioned year (or the current year, for
        assemblies still in operation). ``None`` if there are no assemblies
        with a commissioning date.
    """
    span = pd.concat(
        [assemblies_meta["Commissioned"], assemblies_meta["Decommissioned"].fillna(pd.Timestamp.now())]
    ).dropna()
    if span.empty:
        return None
    return int(span.dt.year.min()), int(span.dt.year.max())


def get_pupitres_for_housing(housing, db_path=None):
    """Return the list of Pupitre files recorded for a given housing.

    Merges two independent sources: ``overview_records.sources_pupitre`` and
    ``experiments.file`` (joined through ``assemblies`` for the housing
    filter, since ``experiments`` has no ``housing`` column). Filenames
    present in ``experiments`` but missing from ``overview_records`` are
    printed as a diagnostic.

    Parameters
    ----------
    housing : str
        Housing name (e.g. ``"M9"``).
    db_path : str or :class:`~pathlib.Path`, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    list of str
        Deduplicated Pupitre filenames for *housing*.
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        overview_pupitres = set(
            conn.execute(
                """
                    SELECT DISTINCT pupitre
                    FROM overview_records, UNNEST(sources_pupitre) AS t(pupitre)
                    WHERE housing = ?
                """,
                [housing],
            ).df()["pupitre"]
        )
        experiment_pupitres = set(
            conn.execute(
                """
                    SELECT DISTINCT e.file AS pupitre
                    FROM experiments AS e
                    JOIN assemblies AS a ON a.name = e.assembly_name
                    WHERE a.housing = ?
                """,
                [housing],
            ).df()["pupitre"]
        )

    missing_from_overview = sorted(experiment_pupitres - overview_pupitres)
    if missing_from_overview:
        print(
            f"[get_pupitres_for_housing] {len(missing_from_overview)} file(s) found in "
            f"experiments but not in overview_records for housing {housing!r}: "
            f"{missing_from_overview}"
        )

    return sorted(overview_pupitres | experiment_pupitres)


def get_linked_files(housing, pupitre_filename, db_path=None):
    """Return the Overview, Archive and Default files linked to a Pupitre file.

    Parameters
    ----------
    housing : str
        Housing name (e.g. ``"M9"``).
    pupitre_filename : str
        Pupitre filename to look up in ``overview_records.sources_pupitre``.
    db_path : str or :class:`~pathlib.Path`, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    dict or None
        Dict with ``pigbrother_file`` (str), ``archive_file`` (list of str)
        and ``default_file`` (list of str) keys, or ``None`` if
        *pupitre_filename* has no matching row.
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        query = """
            SELECT
                sources_overview[1] AS pigbrother_file,
                sources_archive AS archive_file,
                sources_default AS default_file
            FROM overview_records
            WHERE housing = ? AND list_contains(sources_pupitre, ?)
        """
        result = conn.execute(query, [housing, pupitre_filename]).df().to_dict("records")
    return result[0] if result else None


def assembly_has_supra(assembly_name, db_path=None):
    """Return whether an assembly includes at least one supraconductor magnet.

    Parameters
    ----------
    assembly_name : str
        ``assemblies.name`` to look up.
    db_path : str or :class:`~pathlib.Path`, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    bool
        ``True`` if any part of any magnet in the assembly has
        ``parts.type == "supra"``.
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        query = """
            SELECT EXISTS (
                SELECT 1
                FROM assembly_magnets AS sm
                JOIN magnet_parts AS mp ON mp.magnet_name = sm.magnet_name
                JOIN parts AS p ON p.name = mp.part_name
                WHERE sm.assembly_name = ? AND p.type = 'supra'
            )
        """
        return bool(conn.execute(query, [assembly_name]).fetchone()[0])


def get_hybrid_khz_source(housing, pupitre_filename, db_path=None):
    """Return the Hybrid kHz source linked to a Pupitre file, if any.

    Parameters
    ----------
    housing : str
        Housing name (e.g. ``"M8"``).
    pupitre_filename : str
        Pupitre filename to look up in ``overview_records.sources_pupitre``.
    db_path : str or :class:`~pathlib.Path`, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    str or None
        First entry of ``overview_records.sources_hybrid_kHz`` for the
        matching row, or ``None`` if there is no matching row or it has no
        linked Hybrid kHz data.
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        query = """
            SELECT sources_hybrid_kHz[1] AS hybrid_source
            FROM overview_records
            WHERE housing = ? AND list_contains(sources_pupitre, ?)
        """
        result = conn.execute(query, [housing, pupitre_filename]).fetchone()
    return result[0] if result else None


# Labels of the Hybrid source lists returned by get_hybrid_sources_for_pupitre
_HYBRID_SOURCE_LABELS = ("kHz", "RMS", "trigger", "vprocess")


def get_hybrid_sources_for_pupitre(housing, pupitre_filename, db_path=None):
    """Return the Hybrid source lists of the overview record holding a Pupitre file.

    Parameters
    ----------
    housing : str
        Housing name (e.g. ``"M8"``).
    pupitre_filename : str
        Pupitre filename to look up in ``overview_records.sources_pupitre``.
    db_path : str or :class:`~pathlib.Path`, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    dict of str to list of str or None
        Filenames by kind label (``"kHz"``, ``"RMS"``, ``"trigger"``,
        ``"vprocess"``, in that order; a NULL list gives ``[]``), as expected
        by :func:`dash_selectors.file_stats_banner`; these are the record's
        lists, which may span several Pupitre files. ``None`` if no overview
        record lists *pupitre_filename*.
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        query = """
            SELECT sources_hybrid_kHz, sources_hybrid_rms,
                   sources_hybrid_trigger, sources_hybrid_vprocess
            FROM overview_records
            WHERE housing = ? AND list_contains(sources_pupitre, ?)
        """
        result = conn.execute(query, [housing, pupitre_filename]).fetchone()
    if result is None:
        return None
    return {
        label: list(value) if value is not None else []
        for label, value in zip(_HYBRID_SOURCE_LABELS, result, strict=True)
    }


@functools.lru_cache(maxsize=32)
def load_hybrid_supra_current(hybrid_source, housing, assembly_name, start, end):
    """Load the Hybrid supra current (I_BOB), downsampled to 1 Hz.

    Parameters
    ----------
    hybrid_source : str
        One entry of ``overview_records.sources_hybrid_kHz``, as returned by
        :func:`get_hybrid_khz_source` (a basename: the kHz day folder is
        taken from *start*).
    housing : str
        Housing name (e.g. ``"M8"``).
    assembly_name : str
        ``assemblies.name`` the current experiment is attached to.
    start, end : :class:`~datetime.datetime`
        Naive-UTC start/end of the Pupitre experiment (e.g. from
        ``MagnetData.get_time_range()``) — select the kHz day folder (named
        by UTC date) and the hourly files read, and anchor the elapsed-seconds
        time array they return.

    Returns
    -------
    :class:`~pandas.DataFrame`
        Columns ``timestamp`` (naive UTC) and ``I_BOB`` [A], one row per
        second.
    """
    date_str = start.strftime("%Y-%m-%d")

    hrun = HybridRun.fromdir(
        base_dir=HYBRID_DATA_DIR,
        date_str=date_str,
        fepc_system="FEPC-LNCMI",
        housing=housing,
        assembly=assembly_name,
    )
    # HybridRun.getData()'s elapsed-seconds "time" array is anchored to the
    # start of the earliest hour it reads. Restricting `hours` to exactly the
    # UTC hours the Pupitre file spans — already the criterion
    # overview_records used to link this Hybrid source in the first place, so
    # every one of these hours is guaranteed to have a file — makes that
    # earliest hour exactly `start`'s own hour, so we anchor from it directly
    # instead of relying on undocumented internal t0 handling.
    hours = range(start.hour, end.hour + 1)
    data, elapsed = hrun.getData("kHz/FEPC-LNCMI/I_BOB", hours=hours)

    anchor = start.replace(minute=0, second=0, microsecond=0)
    timestamps = anchor + pd.to_timedelta(elapsed, unit="s")

    series = pd.Series(data, index=pd.DatetimeIndex(timestamps)).sort_index()
    downsampled = series.resample("1s").mean().rename("I_BOB").reset_index()
    return downsampled.rename(columns={downsampled.columns[0]: "timestamp"})


def align_hybrid_to_pupitre(pupitre_df, hybrid_df):
    """Match Hybrid I_BOB samples onto a Pupitre file's own timestamps.

    Parameters
    ----------
    pupitre_df : :class:`~pandas.DataFrame`
        Pupitre data with columns ``t`` and ``timestamp`` (naive UTC).
    hybrid_df : :class:`~pandas.DataFrame`
        Output of :func:`load_hybrid_supra_current`: columns ``timestamp``
        (naive UTC) and ``I_BOB`` [A].

    Returns
    -------
    :class:`~pandas.DataFrame`
        One row per Pupitre row, with columns ``t``, ``timestamp`` and
        ``hybrid:I_BOB`` [A] (nearest Hybrid sample within 0.5 s, NaN otherwise).
    """
    # merge_asof refuses keys of different resolutions (e.g. Pupitre [us] vs Hybrid [ns]).
    hybrid = hybrid_df.rename(columns={"I_BOB": "hybrid:I_BOB"}).astype(
        {"timestamp": pupitre_df["timestamp"].dtype}
    )
    return pd.merge_asof(
        pupitre_df[["t", "timestamp"]],
        hybrid,
        on="timestamp",
        direction="nearest",
        tolerance=pd.Timedelta("0.5s"),
    )


def get_research_areas(db_path=None):
    """Return the list of distinct research areas defined in ``users``, sorted.

    Rows with a ``NULL`` research area are reported as ``"Undefined"``.

    Parameters
    ----------
    db_path : str or :class:`~pathlib.Path`, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    list of str
        Research area names.
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        query = "SELECT DISTINCT COALESCE(research_area, 'Undefined') AS research_area FROM users"
        names = conn.execute(query).df()["research_area"].tolist()
    return sorted(names)


def get_users(db_path=None):
    """Return the distinct user acronyms defined in ``users``, oldest activity first.

    An acronym spans several sessions (rows); it is ranked by its latest
    session start (``MAX(hstart)``), ties broken by acronym.

    Parameters
    ----------
    db_path : str or :class:`~pathlib.Path`, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    list of str
        Distinct user acronyms, sorted by ascending latest session start.
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        query = """
            SELECT acronym
            FROM users
            WHERE acronym IS NOT NULL
            GROUP BY acronym
            ORDER BY MAX(hstart), acronym
        """
        return conn.execute(query).df()["acronym"].tolist()


def get_session_years(db_path=None):
    """Return the distinct calendar years of user sessions defined in ``users``, ascending.

    Parameters
    ----------
    db_path : str or :class:`~pathlib.Path`, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    list of str
        Years of ``users.hstart`` (sessions without a start are skipped),
        matching the ``year`` filter of :func:`get_research_area_stats`.
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        query = """
            SELECT DISTINCT CAST(EXTRACT(YEAR FROM hstart) AS INTEGER) AS year
            FROM users
            WHERE hstart IS NOT NULL
            ORDER BY year
        """
        return [str(y) for y in conn.execute(query).df()["year"]]


def get_research_area_stats(housing=None, year=None, research_area=None, user=None, db_path=None):
    """Return per-research-area usage statistics from the ``users`` table.

    Parameters
    ----------
    housing : str, optional
        Restrict to sessions on this housing (e.g. ``"M9"``). ``None``
        includes all housings.
    year : str or int, optional
        Restrict to sessions whose ``hstart`` falls in this year. ``None``
        includes all years.
    research_area : str, optional
        Restrict to sessions with this research area (``"Undefined"`` for sessions
        with no research area recorded). ``None`` includes all research
        areas.
    user : str, optional
        Restrict to sessions with this user acronym. ``None`` includes all
        users.
    db_path : str or :class:`~pathlib.Path`, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    :class:`~pandas.DataFrame`
        One row per research area, with columns ``research_area`` (``"Undefined"``
        for sessions with no research area recorded), ``n_experiments``
        (distinct experiments), ``n_users`` (distinct acronyms) and
        ``total_field_time_s`` (summed ``exp_run_scalars.value`` where
        ``channel = 'duration_field_on_s'`` [s]).
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        query = """
            WITH filtered_users AS (
                SELECT * EXCLUDE (research_area), COALESCE(research_area, 'Undefined') AS research_area
                FROM users
                WHERE (? IS NULL OR housing = ?)
                    AND (? IS NULL OR EXTRACT(YEAR FROM hstart) = ?)
                    AND (? IS NULL OR COALESCE(research_area, 'Undefined') = ?)
                    AND (? IS NULL OR acronym = ?)
            ),
            exp_counts AS (
                SELECT research_area, COUNT(DISTINCT eid) AS n_experiments
                FROM filtered_users, UNNEST(experiments_ids) AS t(eid)
                GROUP BY research_area
            ),
            user_counts AS (
                SELECT research_area, COUNT(DISTINCT acronym) AS n_users
                FROM filtered_users
                GROUP BY research_area
            ),
            field_time AS (
                SELECT fu.research_area, SUM(s.value) AS total_field_time_s
                FROM filtered_users AS fu, UNNEST(fu.experiments_ids) AS t(eid)
                JOIN exp_run_scalars AS s ON s.experiment_id = t.eid AND s.channel = 'duration_field_on_s'
                GROUP BY fu.research_area
            )
            SELECT
                u.research_area,
                COALESCE(e.n_experiments, 0) AS n_experiments,
                u.n_users,
                COALESCE(f.total_field_time_s, 0.0) AS total_field_time_s
            FROM user_counts AS u
            LEFT JOIN exp_counts AS e ON e.research_area = u.research_area
            LEFT JOIN field_time AS f ON f.research_area = u.research_area
            ORDER BY u.research_area
        """
        year = None if year is None else int(year)
        params = [housing, housing, year, year, research_area, research_area, user, user]
        return conn.execute(query, params).df()


def get_research_area_stats_by_year(housing=None, year=None, research_area=None, user=None, db_path=None):
    """Return per-(research-area, year) usage statistics from the ``users`` table.

    Same semantics as :func:`get_research_area_stats`, but broken out by
    the ``users.hstart`` session year instead of aggregated across all
    years.

    Parameters
    ----------
    housing : str, optional
        Restrict to sessions on this housing (e.g. ``"M9"``). ``None``
        includes all housings.
    year : str or int, optional
        Restrict to sessions whose ``hstart`` falls in this year. ``None``
        includes all years.
    research_area : str, optional
        Restrict to sessions with this research area (``"Undefined"`` for sessions
        with no research area recorded). ``None`` includes all research
        areas.
    user : str, optional
        Restrict to sessions with this user acronym. ``None`` includes all
        users.
    db_path : str or :class:`~pathlib.Path`, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    :class:`~pandas.DataFrame`
        One row per ``(research_area, year)`` combination present in the
        matching sessions, with columns ``research_area`` (``"Undefined"`` for
        sessions with no research area recorded), ``year`` (extracted from
        ``users.hstart``), ``n_experiments`` (distinct experiments),
        ``n_users`` (distinct acronyms) and ``total_field_time_s`` (summed
        ``exp_run_scalars.value`` where ``channel = 'duration_field_on_s'``
        [s]).
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        query = """
            WITH filtered_users AS (
                SELECT * EXCLUDE (research_area), COALESCE(research_area, 'Undefined') AS research_area,
                    EXTRACT(YEAR FROM hstart) AS session_year
                FROM users
                WHERE (? IS NULL OR housing = ?)
                    AND (? IS NULL OR EXTRACT(YEAR FROM hstart) = ?)
                    AND (? IS NULL OR COALESCE(research_area, 'Undefined') = ?)
                    AND (? IS NULL OR acronym = ?)
            ),
            exp_counts AS (
                SELECT research_area, session_year, COUNT(DISTINCT eid) AS n_experiments
                FROM filtered_users, UNNEST(experiments_ids) AS t(eid)
                GROUP BY research_area, session_year
            ),
            user_counts AS (
                SELECT research_area, session_year, COUNT(DISTINCT acronym) AS n_users
                FROM filtered_users
                GROUP BY research_area, session_year
            ),
            field_time AS (
                SELECT fu.research_area, fu.session_year, SUM(s.value) AS total_field_time_s
                FROM filtered_users AS fu, UNNEST(fu.experiments_ids) AS t(eid)
                JOIN exp_run_scalars AS s ON s.experiment_id = t.eid AND s.channel = 'duration_field_on_s'
                GROUP BY fu.research_area, fu.session_year
            )
            SELECT
                u.research_area,
                u.session_year AS year,
                COALESCE(e.n_experiments, 0) AS n_experiments,
                u.n_users,
                COALESCE(f.total_field_time_s, 0.0) AS total_field_time_s
            FROM user_counts AS u
            LEFT JOIN exp_counts AS e ON e.research_area = u.research_area AND e.session_year = u.session_year
            LEFT JOIN field_time AS f ON f.research_area = u.research_area AND f.session_year = u.session_year
            ORDER BY u.research_area, u.session_year
        """
        year = None if year is None else int(year)
        params = [housing, housing, year, year, research_area, research_area, user, user]
        return conn.execute(query, params).df()


def get_research_area_field_bin_stats_by_year(housing=None, year=None, research_area=None, user=None, db_path=None):
    """Return per-(research-area, year, field-bin) magnet-time distribution.

    Parameters
    ----------
    housing : str, optional
        Restrict to sessions on this housing (e.g. ``"M9"``). ``None``
        includes all housings.
    year : str or int, optional
        Restrict to sessions whose ``hstart`` falls in this year. ``None``
        includes all years.
    research_area : str, optional
        Restrict to sessions with this research area (``"Undefined"`` for sessions
        with no research area recorded). ``None`` includes all research
        areas.
    user : str, optional
        Restrict to sessions with this user acronym. ``None`` includes all
        users.
    db_path : str or :class:`~pathlib.Path`, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    :class:`~pandas.DataFrame`
        One row per ``(research_area, year, field_bin_low, field_bin_high)``
        combination present in matching sessions' experiments, with
        ``total_time_h`` (summed ``exp_assembly_bin_stats.sum_dt`` / 3600
        [h], ``channel = 'Field'``). The ``[0, 0.1)`` "field off" bin is
        excluded. Empty (with these columns) if ``exp_assembly_bin_stats``
        doesn't exist.
    """
    db_path = db_path or DB_PATH
    empty = pd.DataFrame(
        columns=["research_area", "year", "field_bin_low", "field_bin_high", "total_time_h"]
    )
    if "exp_assembly_bin_stats" not in get_all_tables(db_path):
        return empty

    with duckdb.connect(db_path, read_only=True) as conn:
        query = """
            WITH filtered_users AS (
                SELECT * EXCLUDE (research_area), COALESCE(research_area, 'Undefined') AS research_area,
                    EXTRACT(YEAR FROM hstart) AS session_year
                FROM users
                WHERE (? IS NULL OR housing = ?)
                    AND (? IS NULL OR EXTRACT(YEAR FROM hstart) = ?)
                    AND (? IS NULL OR COALESCE(research_area, 'Undefined') = ?)
                    AND (? IS NULL OR acronym = ?)
            )
            SELECT
                fu.research_area,
                fu.session_year AS year,
                s.field_bin_low,
                s.field_bin_high,
                SUM(s.sum_dt) / 3600 AS total_time_h
            FROM filtered_users AS fu, UNNEST(fu.experiments_ids) AS t(eid)
            JOIN exp_assembly_bin_stats AS s ON s.experiment_id = t.eid
            WHERE s.channel = 'Field' AND s.field_bin_low > 0
            GROUP BY fu.research_area, fu.session_year, s.field_bin_low, s.field_bin_high
            ORDER BY fu.research_area, fu.session_year, s.field_bin_low
        """
        year = None if year is None else int(year)
        params = [housing, housing, year, year, research_area, research_area, user, user]
        return conn.execute(query, params).df()


_EXPERIMENT_CHECK_COLUMNS = ("file_integrity", "file_checks", "etl_checks")


def experiment_check_columns_sql(conn, alias="e", aggregate=False):
    """SQL select list for the file-check columns of ``experiments``.

    Parameters
    ----------
    conn : duckdb.DuckDBPyConnection
        Open connection, used to see which columns exist.
    alias : str, optional
        Alias of ``experiments`` in the query.
    aggregate : bool, optional
        Wrap each column in ``ANY_VALUE`` for a query grouped by experiment.

    Returns
    -------
    str
        ``file_integrity``, ``file_checks`` and ``etl_checks`` (JSON as
        text), each ``NULL`` when the column is missing (a DB built before
        the file checks).
    """
    present = {
        name
        for (name,) in conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'experiments'"
        ).fetchall()
    }
    parts = []
    for col in _EXPERIMENT_CHECK_COLUMNS:
        if col not in present:
            parts.append(f"NULL AS {col}")
        elif aggregate:
            parts.append(f"ANY_VALUE({alias}.{col}) AS {col}")
        else:
            parts.append(f"{alias}.{col} AS {col}")
    return ", ".join(parts)


def get_file_tags(db_path=None):
    """Return the tags of each experiment file, most severe first.

    Parameters
    ----------
    db_path : str or :class:`~pathlib.Path`, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    dict[int, list[dict]]
        ``experiments.id`` → one dict per ``record_tags`` row (``tag``,
        ``rule``, ``value``, ``tolerance``, and the tag's ``color``,
        ``severity`` and ``description``), ordered by severity (highest
        first), then tag and rule. Empty on a DB without ``tags`` /
        ``record_tags``.
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        tables = {
            name
            for (name,) in conn.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main'"
            ).fetchall()
        }
        if not {"tags", "record_tags"} <= tables:
            return {}
        rows = conn.execute(
            """
            SELECT t.record_key, t.tag, t.rule, t.value, t.tolerance, g.color, g.severity, g.description
            FROM record_tags AS t JOIN tags AS g ON g.name = t.tag
            WHERE t.record_table = 'experiments'
            ORDER BY g.severity DESC, t.tag, t.rule
            """
        ).fetchall()
    tags = {}
    for key, tag, rule, value, tolerance, color, severity, description in rows:
        tags.setdefault(int(key), []).append({
            "tag": tag, "rule": rule, "value": value, "tolerance": tolerance,
            "color": color, "severity": severity, "description": description,
        })
    return tags


def get_file_checks_for_assembly(assembly_name, db_path=None):
    """Return the file checks and tags of each experiment file of an assembly.

    Parameters
    ----------
    assembly_name : str
        ``assemblies.name``.
    db_path : str or :class:`~pathlib.Path`, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    dict[str, dict]
        ``experiments.file`` → ``file_integrity``, ``file_checks``,
        ``etl_checks`` (see :func:`experiment_check_columns_sql`) and
        ``tags`` (see :func:`get_file_tags`).
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        rows = conn.execute(
            f"SELECT e.id, e.file, {experiment_check_columns_sql(conn)} "
            "FROM experiments AS e WHERE e.assembly_name = ?",
            [assembly_name],
        ).fetchall()
    tags = get_file_tags(db_path)
    return {
        file: {
            "file_integrity": integrity,
            "file_checks": file_checks,
            "etl_checks": etl_checks,
            "tags": tags.get(exp_id, []),
        }
        for exp_id, file, integrity, file_checks, etl_checks in rows
    }


def get_experiments_for_filters(housing=None, year=None, research_area=None, user=None, db_path=None):
    """Return experiments linked to users matching the given filters.

    Parameters
    ----------
    housing : str, optional
        Restrict to sessions on this housing (e.g. ``"M9"``). ``None``
        includes all housings.
    year : str or int, optional
        Restrict to sessions whose ``hstart`` falls in this year. ``None``
        includes all years.
    research_area : str, optional
        Restrict to sessions with this research area (``"Undefined"`` for sessions
        with no research area recorded). ``None`` includes all research
        areas.
    user : str, optional
        Restrict to sessions with this user acronym. ``None`` includes all
        users.
    db_path : str or :class:`~pathlib.Path`, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    :class:`~pandas.DataFrame`
        One row per distinct experiment linked to a matching ``users``
        session, with columns ``id``, ``name``, ``description``, ``file``,
        ``assembly_name``, ``status`` and the file-check columns of
        :func:`experiment_check_columns_sql`, ascending by the timestamp
        parsed from ``file``.
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        query = f"""
            WITH filtered_users AS (
                SELECT *
                FROM users
                WHERE (? IS NULL OR housing = ?)
                    AND (? IS NULL OR EXTRACT(YEAR FROM hstart) = ?)
                    AND (? IS NULL OR COALESCE(research_area, 'Undefined') = ?)
                    AND (? IS NULL OR acronym = ?)
            )
            SELECT DISTINCT e.id, e.name, e.description, e.file, e.assembly_name, e.status,
                {experiment_check_columns_sql(conn)}
            FROM filtered_users AS u, UNNEST(u.experiments_ids) AS t(eid)
            JOIN experiments AS e ON e.id = t.eid
            ORDER BY e.name
        """
        year = None if year is None else int(year)
        params = [housing, housing, year, year, research_area, research_area, user, user]
        df = conn.execute(query, params).df()
    return sort_by_file_timestamp(df, file_column="file")


def get_overview_records_for_filters(housing=None, year=None, research_area=None, user=None, db_path=None):
    """Return overview records linked to users matching the given filters.

    Parameters
    ----------
    housing : str, optional
        Restrict to sessions on this housing (e.g. ``"M9"``). ``None``
        includes all housings.
    year : str or int, optional
        Restrict to sessions whose ``hstart`` falls in this year. ``None``
        includes all years.
    research_area : str, optional
        Restrict to sessions with this research area (``"Undefined"`` for sessions
        with no research area recorded). ``None`` includes all research
        areas.
    user : str, optional
        Restrict to sessions with this user acronym. ``None`` includes all
        users.
    db_path : str or :class:`~pathlib.Path`, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.

    Returns
    -------
    :class:`~pandas.DataFrame`
        One row per distinct live (``merged_into IS NULL``) overview record
        linked to a matching ``users`` session, with columns ``filename``,
        ``assembly_name``, ``housing``, ``mode``, ``t0``, ``duration``
        [s] and ``signal_stats`` (comma-joined ``sources_signal_stats``
        filenames).
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        query = """
            WITH filtered_users AS (
                SELECT *
                FROM users
                WHERE (? IS NULL OR housing = ?)
                    AND (? IS NULL OR EXTRACT(YEAR FROM hstart) = ?)
                    AND (? IS NULL OR COALESCE(research_area, 'Undefined') = ?)
                    AND (? IS NULL OR acronym = ?)
            )
            SELECT DISTINCT o.filename, o.assembly_name, o.housing, o.mode, o.t0, o.duration,
                array_to_string(COALESCE(o.sources_signal_stats, []), ', ') AS signal_stats
            FROM filtered_users AS u, UNNEST(u.overview_records_ids) AS t(ovid)
            JOIN overview_records AS o ON o.filename = t.ovid AND o.merged_into IS NULL
            ORDER BY o.t0
        """
        year = None if year is None else int(year)
        params = [housing, housing, year, year, research_area, research_area, user, user]
        return conn.execute(query, params).df()


def get_field_bin_history(housing, db_path=None, assembly_names=None, year=None):
    """Return per-period activity for a housing, for a commissioning-timeline strip.

    Granularity is monthly by default, spanning the housing's earliest
    assembly commissioning date through today. When *year* is given,
    granularity switches to weekly, spanning that full calendar year
    (``year-01-01`` to ``year-12-31``). A period has activity if any
    experiment (:pyattr:`experiments.name`, parsed in pandas since the
    stored format like ``"2018.02.21 - 10:18:54"`` isn't directly castable
    by DuckDB's ``TIMESTAMP`` cast) or any live ``overview_records`` row
    (``t0``, ``merged_into IS NULL``) falls in it. ``t0`` and
    ``commissioned_at`` are stored in UTC and converted to `DISPLAY_TZ`
    before binning, so periods align with local calendar boundaries;
    ``experiments.name`` is already local and is binned as-is.

    Parameters
    ----------
    housing : str
        Housing name (e.g. ``"M9"``).
    db_path : str, optional
        Path to the DuckDB database. Defaults to `DB_PATH`.
    assembly_names : collection of str, optional
        Restrict to these assemblies only. Defaults to all assemblies in
        *housing*.
    year : int, optional
        If given, switch to weekly granularity bounded to that calendar
        year. Defaults to ``None`` (monthly, from earliest commissioning
        through today).

    Returns
    -------
    list of dict
        One entry per period, ordered chronologically, with ``period_start``
        and ``period_end`` (:class:`~datetime.date`), ``has_activity``
        (bool) and ``commissioned`` (list of str — assembly names
        commissioned during that period).
    """
    with duckdb.connect(db_path or DB_PATH, read_only=True) as conn:
        params = [housing]
        assembly_filter = ""
        if assembly_names is not None:
            assembly_filter = " AND name = ANY(?)"
            params.append(list(assembly_names))
        commissioned_df = conn.execute(
            f"""
            SELECT name AS assembly_name, commissioned_at
            FROM assemblies
            WHERE housing = ? AND commissioned_at IS NOT NULL{assembly_filter}
            """,
            params,
        ).df()

        exp_params = [housing] + ([list(assembly_names)] if assembly_names is not None else [])
        exp_filter = " AND a.name = ANY(?)" if assembly_names is not None else ""
        experiments_df = conn.execute(
            f"""
            SELECT e.name AS experiment
            FROM experiments AS e
            JOIN assemblies AS a ON a.name = e.assembly_name
            WHERE a.housing = ?{exp_filter}
            """,
            exp_params,
        ).df()

        ov_params = [housing] + ([list(assembly_names)] if assembly_names is not None else [])
        ov_filter = " AND assembly_name = ANY(?)" if assembly_names is not None else ""
        overview_df = conn.execute(
            f"""
            SELECT t0
            FROM overview_records
            WHERE housing = ? AND merged_into IS NULL{ov_filter}
            """,
            ov_params,
        ).df()

    freq = "W" if year is not None else "M"

    activity_periods = set(pd.to_datetime(experiments_df["experiment"], errors="coerce").dropna().dt.to_period(freq))
    overview_t0_local = to_display_tz(pd.to_datetime(overview_df["t0"], errors="coerce"))
    activity_periods |= set(overview_t0_local.dropna().dt.to_period(freq))

    commissioned_df["commissioned_at"] = to_display_tz(pd.to_datetime(commissioned_df["commissioned_at"]))
    commissioned_by_period = commissioned_df.groupby(commissioned_df["commissioned_at"].dt.to_period(freq))[
        "assembly_name"
    ].apply(list)

    if year is not None:
        periods = pd.period_range(start=f"{year}-01-01", end=f"{year}-12-31", freq=freq)
    else:
        if commissioned_df.empty:
            return []
        periods = pd.period_range(start=commissioned_df["commissioned_at"].min(), end=pd.Timestamp.now(), freq=freq)

    return [
        {
            "period_start": p.start_time.date(),
            "period_end": p.end_time.date(),
            "has_activity": p in activity_periods,
            "commissioned": commissioned_by_period.get(p, []),
        }
        for p in periods
    ]


def chrono_callback(func):
    """Decorator to measure the execution time of a function."""

    @wraps(func)
    def wrapper(*args, **kwargs):
        start_time = time.time()
        result = func(*args, **kwargs)
        end_time = time.time()
        temps_ms = (end_time - start_time) * 1000
        print(f"Callback '{func.__name__}' executed in {temps_ms:.2f} ms")
        return result

    return wrapper
