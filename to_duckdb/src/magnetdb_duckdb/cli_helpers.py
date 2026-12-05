"""Helpers shared by the command-line scripts in ``to_duckdb/demos/``.

Opening the database, locating record files on disk and the small lookups
several scripts repeat.
"""

import argparse
import re
import sys
from pathlib import Path

import duckdb
from python_magnetrun.utils.files import (
    DIR_ARCHIVE,
    DIR_DEFAULT,
    DIR_SIGNAL_STATS,
    DIR_SPIKE,
    DIR_TRIGGER,
)

from magnetdb_duckdb.populate import _PBSURV, _SRV_SUBDIR
from magnetdb_duckdb.schema import COIL_TYPES

# to_duckdb/ for the editable install (src/magnetdb_duckdb/cli_helpers.py)
PROJECT_DIR = Path(__file__).resolve().parents[2]
DB_GLOB = "magnetdb-*.duckdb"
# the repository's Data/ folder (EXPERIENCES_LOG.csv, proposals.csv, ...)
DATA_DIR = PROJECT_DIR.parent / "Data"

# TDMS mode (2nd underscore-part of the filename) -> subdirectory under pbsurv/<housing>/
_TDMS_MODE_DIRS = {
    "Overview": "Overview",
    "Archive": DIR_ARCHIVE,
    "Default": DIR_DEFAULT,
    "Spikes": DIR_SPIKE,
    "ManuelTrig": DIR_TRIGGER,
    "Stats": DIR_SIGNAL_STATS,
}


def latest_db(directory: Path = PROJECT_DIR) -> Path | None:
    """Return the most recently modified ``magnetdb-*.duckdb`` in *directory*.

    Parameters
    ----------
    directory : :class:`~pathlib.Path`, optional
        Directory to search (default: ``to_duckdb/``).

    Returns
    -------
    :class:`~pathlib.Path` or None
        Newest matching file by modification time, or None if there is none.
    """
    candidates = [p for p in directory.glob(DB_GLOB) if p.is_file()]
    return max(candidates, key=lambda p: p.stat().st_mtime, default=None)


def add_db_argument(parser: argparse.ArgumentParser) -> None:
    """Add a ``--db`` option defaulting to :func:`latest_db`.

    Parameters
    ----------
    parser : :class:`argparse.ArgumentParser`
        Parser to extend; the option is stored as a :class:`~pathlib.Path`.

    Returns
    -------
    None
    """
    default = latest_db()
    current = default.name if default else "none found"
    parser.add_argument(
        "--db",
        type=Path,
        default=default,
        help=f"DuckDB file (default: newest to_duckdb/{DB_GLOB}, currently {current})",
    )


def require_db_for_write(
    parser: argparse.ArgumentParser, args: argparse.Namespace, action: str
) -> None:
    """Exit with a usage error when a run that writes was not given ``--db``.

    The :func:`add_db_argument` default (the newest DB) is only meant for
    reading, so a script that modifies the database must be told which one.

    Parameters
    ----------
    parser : :class:`argparse.ArgumentParser`
        Parser extended by :func:`add_db_argument`.
    args : :class:`argparse.Namespace`
        Its parsed arguments.
    action : str
        What writes, for the message, e.g. ``"--apply-tech-staff"``.

    Returns
    -------
    None
        Exits with status 2 (argparse usage error) when ``--db`` was omitted.
    """
    if args.db is parser.get_default("db"):
        parser.error(
            f"{action} writes to the database: pass --db explicitly "
            f"(the default, the newest to_duckdb/{DB_GLOB}, is only used for reading)"
        )


def open_db(db_path: Path | None, read_only: bool = True) -> duckdb.DuckDBPyConnection:
    """Connect to an existing DuckDB file, exiting with status 1 if it is missing.

    Parameters
    ----------
    db_path : :class:`~pathlib.Path` or None
        Database file; None when :func:`latest_db` found nothing.
    read_only : bool, optional
        Open the database read-only (default: True).

    Returns
    -------
    duckdb.DuckDBPyConnection
        Open connection.
    """
    if db_path is None:
        print(f"Error: no {DB_GLOB} found in {PROJECT_DIR}; pass --db.")
        sys.exit(1)
    if not Path(db_path).exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    return duckdb.connect(str(db_path), read_only=read_only)


def resolve_record_path(name: str, housing: str, records_base: Path) -> tuple[Path, str] | None:
    """Resolve a stored data filename to its on-disk path and records-relative name.

    Parameters
    ----------
    name : str
        Value stored in the DB: a bare pupitre ``.txt`` or TDMS filename, or
        an absolute path.
    housing : str
        Housing of the record (used for pupitre files).
    records_base : :class:`~pathlib.Path`
        Root of the records tree.

    Returns
    -------
    tuple of (:class:`~pathlib.Path`, str) or None
        ``(path on disk, path relative to records_base)``, or None when the
        filename matches no known layout.
    """
    path = Path(name)
    if path.is_absolute():
        try:
            return path, str(path.relative_to(records_base))
        except ValueError:
            return path, str(path.relative_to(path.anchor))
    if path.suffix.lower() == ".txt":
        rel = Path(_SRV_SUBDIR) / housing / name
    elif path.suffix.lower() == ".tdms":
        parts = path.name.split("_")
        if len(parts) < 2 or parts[1] not in _TDMS_MODE_DIRS:
            return None
        rel = Path(_PBSURV) / parts[0] / _TDMS_MODE_DIRS[parts[1]] / name
    else:
        return None
    return records_base / rel, str(rel)


def get_experiment(con: duckdb.DuckDBPyConnection, name: str) -> dict | None:
    """Return an experiment's id, file, assembly and housing by name.

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Open connection.
    name : str
        Experiment name (``experiments.name``).

    Returns
    -------
    dict or None
        Keys ``id``, ``file``, ``assembly_name`` and ``housing`` (None when
        the assembly is unknown), or None if no experiment has that name.
    """
    row = con.execute(
        """
        SELECT e.id, e.file, e.assembly_name, a.housing
        FROM experiments e
        LEFT JOIN assemblies a ON a.name = e.assembly_name
        WHERE e.name = ?
        """,
        [name],
    ).fetchone()
    if row is None:
        return None
    return {"id": row[0], "file": row[1], "assembly_name": row[2], "housing": row[3]}


def get_magnet_parts(
    con: duckdb.DuckDBPyConnection, magnet: str, coil_only: bool = False
) -> list[str]:
    """Return a magnet's part names, ordered by rank.

    Parameters
    ----------
    con : duckdb.DuckDBPyConnection
        Open connection.
    magnet : str
        Magnet name (``magnets.name``).
    coil_only : bool, optional
        Keep only helix/bitter/supra parts (:data:`~magnetdb_duckdb.schema.COIL_TYPES`).

    Returns
    -------
    list of str
        Part names, by ``magnet_parts.rank`` (NULLs last) then name.
    """
    sql = """
        SELECT p.name
        FROM magnet_parts mp
        JOIN parts p ON p.name = mp.part_name
        WHERE mp.magnet_name = ?
    """
    params: list = [magnet]
    if coil_only:
        sql += " AND LOWER(p.type) IN (SELECT unnest(?))"
        params.append(sorted(COIL_TYPES))
    sql += " ORDER BY mp.rank NULLS LAST, mp.part_name"
    return [r[0] for r in con.execute(sql, params).fetchall()]


def sanitize_filename(name: str) -> str:
    """Replace characters unsafe in a filename by ``_``.

    Parameters
    ----------
    name : str
        Any string, e.g. an experiment name ``"2019.06.19 - 17:00:45"``.

    Returns
    -------
    str
        *name* with each run of characters outside ``[A-Za-z0-9_.-]``
        replaced by a single ``_``.
    """
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", name)


def compress_regimes(regimes: str) -> str:
    """Write repeated regime units of a signature compactly.

    Parameters
    ----------
    regimes : str
        Compacted signature, a string of ``U``/``P``/``D`` regimes.

    Returns
    -------
    str
        Repeated 2-letter units (``UP``, ``DP``, ``PU``, ``PD``) written as
        ``(XY)n``, then repeated 4-letter ones as ``(WXYZ)n``; a unit is
        compressed when it occurs at least 3 times in a row.
    """
    regimes = re.sub(r"(UP|DP|PU|PD)\1{2,}",
                     lambda m: f"({m.group(1)}){len(m.group(0)) // 2}", regimes)
    return re.sub(r"([UDP]{4})\1{2,}",
                  lambda m: f"({m.group(1)}){len(m.group(0)) // 4}", regimes)
