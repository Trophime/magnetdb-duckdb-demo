"""Overview records: fields inferred from the file name and the data (assembly, operating mode, ...)."""

import re
from datetime import datetime, timedelta
from pathlib import Path

from magnetdb_duckdb.populate import FILE_TZ, as_aware

# overview_records.filename follows python_magnetrun's
# "<housing>_Overview_<YYMMDD-HHMM>" convention (no extension).
_OVERVIEW_FILENAME_TS_RE = re.compile(r"(\d{6}-\d{4})$")
_OVERVIEW_FILENAME_TS_FMT = "%y%m%d-%H%M"


def _parse_overview_filename(filename: str) -> tuple[str, datetime | None]:
    """Split an overview_records filename into ``(housing, t0)``.

    Parameters
    ----------
    filename : str
        Value of ``overview_records.filename``.

    Returns
    -------
    tuple[str, datetime | None]
        ``housing`` is the ``_``-separated prefix.  ``t0`` is timezone-aware
        (Europe/Paris), or ``None`` if the trailing timestamp segment does
        not match the expected ``YYMMDD-HHMM`` pattern.
    """
    housing = filename.split("_")[0]
    m = _OVERVIEW_FILENAME_TS_RE.search(filename)
    if not m:
        return housing, None
    try:
        return housing, datetime.strptime(
            m.group(1), _OVERVIEW_FILENAME_TS_FMT
        ).replace(tzinfo=FILE_TZ)
    except ValueError:
        return housing, None


def _find_assembly_for_timestamp(con, housing: str, t0: datetime, db_tz) -> str | None:
    """Return the unique assembly whose operational window contains *t0*.

    Parameters
    ----------
    con:
        Open DuckDB connection.
    housing : str
        Housing identifier (e.g. ``"M9"``).
    t0 : datetime
        Timezone-aware timestamp (Europe/Paris) to match.
    db_tz : zoneinfo.ZoneInfo
        Timezone the ``assemblies.commissioned_at`` / ``decommissioned_at``
        columns are stored in.

    Returns
    -------
    str or None
        The matching ``assemblies.name``, or ``None`` if zero or more than one
        assembly matches (ambiguous — left for manual resolution).
    """
    rows = con.execute(
        "SELECT name, commissioned_at, decommissioned_at FROM assemblies WHERE housing = ?",
        [housing],
    ).fetchall()

    matches = []
    for name, commissioned_at, decommissioned_at in rows:
        t_start = as_aware(commissioned_at, db_tz)
        t_end = as_aware(decommissioned_at, db_tz)
        if t_start is not None:
            t_start = t_start.astimezone(FILE_TZ)
        if t_end is not None:
            t_end = t_end.astimezone(FILE_TZ)
        if (t_start is None or t0 >= t_start) and (t_end is None or t0 <= t_end):
            matches.append(name)

    return matches[0] if len(matches) == 1 else None


def resolve_overview_assembly(
    con, filename: str, db_tz
) -> tuple[str | None, datetime | None, str | None]:
    """Resolve ``(housing, t0, assembly_name)`` for an overview_records filename.

    ``housing`` is always the ``_``-separated prefix of *filename* (see
    :func:`_parse_overview_filename`), returned even when ``t0``/``assembly_name``
    cannot be determined.  ``t0`` and ``assembly_name`` are only both set when the
    filename's timestamp parses **and** it falls in exactly one assembly's
    commissioned/decommissioned window (see :func:`_find_assembly_for_timestamp`).

    Parameters
    ----------
    con:
        Open DuckDB connection.
    filename : str
        An ``overview_records.filename`` value (or candidate for one).
    db_tz : zoneinfo.ZoneInfo
        Timezone of the DB's ``commissioned_at``/``decommissioned_at`` columns.

    Returns
    -------
    tuple[str | None, datetime | None, str | None]
        ``(housing, t0, assembly_name)``. ``housing`` is set whenever *filename*
        has a ``_``-separated prefix. ``t0`` (naive, expressed in *db_tz*) is
        set whenever the filename's timestamp parses, independent of whether
        an assembly was matched. ``assembly_name`` is ``None`` unless exactly one assembly's
        window contains ``t0``.
    """
    housing, t0 = _parse_overview_filename(filename)
    if t0 is None:
        return housing, None, None

    assembly_name = _find_assembly_for_timestamp(con, housing, t0, db_tz)
    t0_db = t0.astimezone(db_tz).replace(tzinfo=None)
    return housing, t0_db, assembly_name


def _mean_across_frames(dfs: list, column: str) -> float:
    """Samples-weighted mean of *column* across every frame in *dfs*."""
    total, count = 0.0, 0
    for df in dfs:
        if column not in df.columns:
            continue
        values = df[column].dropna()
        total += float(values.sum())
        count += len(values)
    return total / count if count else 0.0


def _overview_current_channels(housing: str | None, t0: datetime | None) -> tuple[str, str]:
    """``(ih, ib)`` Overview current channels of *housing* at *t0* (data issue #17).

    GR2 is IH when the housing version maps ``Courant_GR1`` to ``IB`` and
    ``Courant_GR2`` to ``IH`` (M8, M10 outside the ``M10-210325`` swap);
    otherwise, and for an unknown housing, GR1 is IH. Without *t0* the base
    wiring is used.
    """
    from python_magnetrun.housing_config import HOUSING_CONFIGS

    default = ("Courant_GR1", "Courant_GR2")
    cfg = HOUSING_CONFIGS.get(housing)
    if cfg is None:
        return default
    if t0 is not None:
        cfg = cfg.at(t0)
    groups = (
        cfg.get_pupitre_current_channel("Courant_GR1"),
        cfg.get_pupitre_current_channel("Courant_GR2"),
    )
    return ("Courant_GR2", "Courant_GR1") if groups == ("IB", "IH") else default


def infer_operating_mode(df, ih: str = "Courant_GR1", ib: str = "Courant_GR2") -> str:
    """Classify the operating mode from the IH(IB) relation near IB = 0.

    Ported from the housing_summary mode-inference heuristic: fits a line
    to the insert current *ih* vs the Bitters current *ib* for IB in a
    low-current window and classifies the slope.

    Parameters
    ----------
    df : :class:`~pandas.DataFrame`
        Overview ``Courants_Alimentations`` group (bare TDMS channel names);
        must contain *ih* and/or *ib*.
    ih : str, optional
        Channel holding the insert current IH [A]. Default ``"Courant_GR1"``
        (M9); see :func:`_overview_current_channels` for the channel of a
        housing version.
    ib : str, optional
        Channel holding the Bitters current IB [A]. Default ``"Courant_GR2"``.

    Returns
    -------
    str
        ``"NORMAL"``, ``"ECO"``, or ``"UNKNOWN"``. Only one of *ih* / *ib*
        present means a single-channel housing, not an inconclusive fit, so
        ``"NORMAL"`` is returned in that case.

    Raises
    ------
    ValueError
        If neither *ih* nor *ib* is present — this indicates a
        malformed/incomplete source file, not a classification outcome.
    """
    import numpy as np

    ib_zero_threshold = 50
    ih_zero_threshold = 50

    has_ih = ih in df
    has_ib = ib in df
    if not has_ih and not has_ib:
        raise ValueError(
            f"infer_operating_mode: neither {ih} nor {ib} present"
        )
    if has_ih != has_ib:
        return "NORMAL"

    try:
        IH = np.asarray(df[ih], dtype=float)
        IB = np.asarray(df[ib], dtype=float)
    except TypeError:
        return "UNKNOWN"

    mask = np.isfinite(IH) & np.isfinite(IB)
    IH, IB = IH[mask], IB[mask]

    if len(IH) == 0:
        return "UNKNOWN"
    if np.nanmax(np.abs(IH)) < ih_zero_threshold:
        return "NORMAL"
    if np.nanmax(np.abs(IB)) < ib_zero_threshold:
        return "NORMAL"

    fit_max_current = 0.25 * np.nanmax(IB)
    fit_mask = (ib_zero_threshold < IB) & (fit_max_current > IB)
    if fit_mask.sum() < 10:
        fit_mask = ib_zero_threshold < IB

    x, y = IB[fit_mask], IH[fit_mask]
    if len(x) < 2:
        return "UNKNOWN"

    slope, _shift = np.polyfit(x, y, 1)
    return "NORMAL" if 0.66 <= slope <= 1.5 else "ECO"


def _resolve_source_path(name: str, housing: str | None) -> str:
    """Resolve a possibly-bare ``sources_*`` filename to a loadable path.

    ``overview_records.sources_*`` columns store basenames only (see
    :func:`insert_overview_record_from_dict`), so a name read back from the
    DB must be re-expanded against ``PIGBROTHER_DATA_DIR``/``PUPITRE_DATA_DIR``
    (env var > ``data_dirs.json`` > hard-coded default; see
    :mod:`python_magnetrun.data_dirs`) before it can be loaded. Already-
    qualified paths, or names that don't resolve to an existing file, are
    returned unchanged.

    Parameters
    ----------
    name : str
        Basename or path of a ``.tdms``/``.txt`` source file.
    housing : str or None
        Housing identifier (e.g. ``"M9"``), needed to locate the ``.txt``
        pupitre subdirectory.

    Returns
    -------
    str
        Resolved path if found, otherwise *name* unchanged.
    """
    from python_magnetrun.data_dirs import PIGBROTHER_DATA_DIR, PUPITRE_DATA_DIR
    from python_magnetrun.utils.files import expand_input_files

    datadir = {".tdms": PIGBROTHER_DATA_DIR, ".txt": PUPITRE_DATA_DIR}
    return expand_input_files([name], datadir, housing=housing)[0]


def _postprocess_overview_record(con, filename: str, verbose: bool = True) -> str:
    """Run mode inference (and future enrichment steps) once assembly_name is known.

    Called from every code path that sets ``overview_records.assembly_name``:
    the insert/upsert/from_dict writers, :func:`attach_assembly_to_overview_record`,
    and :func:`infer_overview_record_fields`.  A no-op until ``assembly_name`` is
    non-NULL and at least one overview source file is on record and readable.
    The mode stored in ``operationaldata.mode`` for the first overview source
    (by ``populate operationaldata-metadata``) is used when set; the file is
    loaded only otherwise.

    Parameters
    ----------
    con:
        Open DuckDB connection.
    filename : str
        Primary key of the ``overview_records`` row.
    verbose : bool
        Print a status line when a field is updated.

    Returns
    -------
    str
        ``"applied"``, ``"skipped_no_assembly"``, ``"skipped_no_sources"``,
        ``"skipped_no_mode_data"``, or ``"not_found"``.
    """
    row = con.execute(
        "SELECT assembly_name, sources_overview FROM overview_records WHERE filename = ?",
        [filename],
    ).fetchone()
    if row is None:
        return "not_found"

    assembly_name, sources_overview = row
    if assembly_name is None:
        return "skipped_no_assembly"
    if not sources_overview:
        return "skipped_no_sources"

    stored = con.execute(
        "SELECT mode FROM operationaldata "
        "WHERE type = 'Overview' AND name = ? AND mode IS NOT NULL LIMIT 1",
        [Path(sources_overview[0]).stem],
    ).fetchone()
    if stored is not None:
        mode = stored[0]
    else:
        housing, t0 = _parse_overview_filename(filename)
        overview_path = _resolve_source_path(sources_overview[0], housing)

        from python_magnetrun.magnetdata import load_magnetdata

        try:
            mdata = load_magnetdata(overview_path)
            df_overview = mdata.Data["Courants_Alimentations"]
        except Exception as exc:
            if verbose:
                print(f"  ! overview_record {filename}: could not read {overview_path}: {exc}")
            return "skipped_no_sources"

        try:
            ih, ib = _overview_current_channels(housing, t0)
            mode = infer_operating_mode(df_overview, ih=ih, ib=ib)
        except ValueError as exc:
            if verbose:
                print(f"  ! overview_record {filename}: {exc}")
            return "skipped_no_mode_data"

    con.execute(
        "UPDATE overview_records SET mode = ? WHERE filename = ?",
        [mode, filename],
    )
    if verbose:
        print(f"  ~ overview_record  {filename}  mode → {mode}")
    return "applied"


def infer_overview_record_fields(
    con, filename: str, db_tz, verbose: bool = True
) -> str:
    """Infer ``housing``/``t0``/``assembly_name``/``duration``/``teb``/``bp`` for one row.

    ``housing`` and ``t0`` are parsed from *filename* (python_magnetrun's
    ``<housing>_Overview_<YYMMDD-HHMM>`` convention); ``assembly_name`` is the
    unique ``assemblies`` row whose commissioned/decommissioned window contains
    ``t0``.  ``duration`` is only re-estimated when the stored value is
    ``0``: read directly from the single ``sources_overview`` file when
    there's exactly one, otherwise as ``(last file's t0 + duration) -
    first file's t0`` across the first and last ``sources_overview``
    entries.  ``teb``/``bp`` are the samples-weighted mean of the ``teb``/``BP``
    columns across every existing ``sources_pupitre`` file.  Requires
    ``python_magnetrun`` to be installed when either source list is
    non-empty.  On success, also runs :func:`_postprocess_overview_record`
    (which sets ``mode`` now that ``assembly_name`` is known).  ``signatures``,
    ``sync_info``, ``flow_params``, ``metrics``, ``debitbrut``, and
    ``plateaux`` are left untouched.

    Parameters
    ----------
    con:
        Open DuckDB connection.
    filename : str
        Primary key of the ``overview_records`` row to update.
    db_tz : zoneinfo.ZoneInfo
        Timezone of the DB's ``commissioned_at``/``decommissioned_at``
        columns.
    verbose : bool
        Print a status line.

    Returns
    -------
    str
        ``"resolved"``, ``"no_assembly_match"``, ``"bad_filename"``, or
        ``"not_found"``.
    """
    row = con.execute(
        "SELECT sources_overview, sources_pupitre, duration FROM overview_records WHERE filename = ?",
        [filename],
    ).fetchone()
    if row is None:
        if verbose:
            print(f"  ! overview_record {filename}: not found")
        return "not_found"
    sources_overview, sources_pupitre, duration_db = row

    housing, t0_db, assembly_name = resolve_overview_assembly(con, filename, db_tz)
    if t0_db is None:
        if verbose:
            print(f"  ! overview_record {filename}: could not parse timestamp from filename")
        return "bad_filename"

    if assembly_name is None:
        if verbose:
            print(
                f"  ! overview_record {filename}: no unique assembly match "
                f"for housing={housing} t0={t0_db}"
            )
        return "no_assembly_match"

    duration = float(duration_db or 0.0)
    if not duration and sources_overview:
        from python_magnetrun.magnetdata import load_magnetdata

        try:
            if len(sources_overview) == 1:
                overview_path = _resolve_source_path(sources_overview[0], housing)
                duration = float(load_magnetdata(overview_path).getDuration())
            else:
                first_path = _resolve_source_path(sources_overview[0], housing)
                last_path = _resolve_source_path(sources_overview[-1], housing)
                first_md = load_magnetdata(first_path)
                last_md = load_magnetdata(last_path)
                last_end = last_md.start_timestamp + timedelta(seconds=last_md.getDuration())
                duration = (last_end - first_md.start_timestamp).total_seconds()
        except Exception as exc:
            print(
                f"  ! overview_record {filename}: could not read duration "
                f"from sources_overview: {exc}"
            )

    pupitre_frames = []
    for pupitre_path in sources_pupitre or []:
        resolved_pupitre_path = _resolve_source_path(pupitre_path, housing)
        from python_magnetrun.magnetdata import load_magnetdata

        try:
            data = load_magnetdata(resolved_pupitre_path).Data
            pupitre_frames.append(data.to_pandas() if hasattr(data, "to_pandas") else data)
        except Exception as exc:
            print(f"  ! overview_record {filename}: could not read {resolved_pupitre_path}: {exc}")

    teb = _mean_across_frames(pupitre_frames, "teb")
    bp = _mean_across_frames(pupitre_frames, "BP")

    con.execute(
        "UPDATE overview_records SET assembly_name = ?, housing = ?, t0 = ?, "
        "duration = ?, teb = ?, bp = ? WHERE filename = ?",
        [assembly_name, housing, t0_db, duration, teb, bp, filename],
    )
    if verbose:
        print(
            f"  ~ overview_record  {filename}  assembly_name → {assembly_name}  t0={t0_db}  "
            f"duration={duration:.1f}s  teb={teb:.2f}  bp={bp:.2f}"
        )
    _postprocess_overview_record(con, filename, verbose=verbose)
    return "resolved"
