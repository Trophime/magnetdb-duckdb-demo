"""Manufacture, assembly and decommissioning dates: parsing, and resolution from the JSON or the name."""

import re
from datetime import date, datetime


def parse_timestamp(value) -> str | None:
    if not value or str(value).lower() in ("none", "null", ""):
        return None
    return str(value)


def _date_from_coded_name(name: str, prefix_pattern: str) -> str | None:
    """Parse a ``YYMMDD`` date out of an LNCMI coded name, or None.

    Matches ``^{prefix_pattern}(\\d{6})\\d{2}$`` (date + 2-digit serial) and
    parses the captured group as ``%y%m%d``. Returns ``None`` for
    non-conforming names (e.g. hand-built Bitter magnets/parts) or invalid
    dates (e.g. month 13).
    """
    match = re.match(rf"^{prefix_pattern}(\d{{6}})\d{{2}}$", name)
    if not match:
        return None
    yy, mm, dd = (int(match.group(1)[i : i + 2]) for i in (0, 2, 4))
    year = 1900 + yy if yy >= 69 else 2000 + yy
    try:
        return date(year, mm, dd).isoformat()
    except ValueError:
        return None


def assembled_at_from_name(name: str) -> str | None:
    """Derive a magnet's assembly date from its coded ``name`` (``MYYMMDDXX``)."""
    return _date_from_coded_name(name, "M")


def manufactured_at_from_name(name: str) -> str | None:
    """Derive a part's manufacture date from its coded ``name`` (``[HR]YYMMDDXX``)."""
    return _date_from_coded_name(name, "[HR]")


# Plausible range for manufacture/assembly dates; the earliest real one is
# 1993-08-23 (M5Bi).
EARLIEST_PLAUSIBLE_DATE = date(1980, 1, 1)
_JSON_DATE_FORMATS = ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S")


def _parse_json_date(value: str) -> datetime | None:
    """Parse a ``YYYY-MM-DD[ HH:MM:SS]`` string, or return None if it doesn't match."""
    for fmt in _JSON_DATE_FORMATS:
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


def _check_plausible(entity: str, name: str, field: str, value: str, day: date) -> None:
    """Raise ValueError if *day* is before :data:`EARLIEST_PLAUSIBLE_DATE` or after today."""
    if not EARLIEST_PLAUSIBLE_DATE <= day <= date.today():
        raise ValueError(
            f"{entity.capitalize()} '{name}': {field} {value} is outside the plausible "
            f"range {EARLIEST_PLAUSIBLE_DATE.isoformat()} – today."
        )


def _resolve_date(
    entity: str, name: str, field: str, json_value, name_value: str | None
) -> tuple[str, list[str]]:
    """Pick the JSON date or the name-derived fallback, with warnings; raise if neither."""
    warnings: list[str] = []
    raw = parse_timestamp(json_value)
    if raw is None:
        if name_value is None:
            raise ValueError(
                f"{entity.capitalize()} '{name}': no {field} in JSON and none can be "
                f"derived from its name — add \"{field}\" to its JSON."
            )
        _check_plausible(entity, name, field, name_value, date.fromisoformat(name_value))
        warnings.append(
            f"  [WARN] {entity} '{name}': no {field} in JSON — using {name_value} from its name."
        )
        return name_value, warnings

    raw = raw.strip()
    parsed = _parse_json_date(raw)
    if parsed is None:
        raise ValueError(
            f"{entity.capitalize()} '{name}': {field} {raw!r} is not a date "
            "(expected YYYY-MM-DD or YYYY-MM-DD HH:MM:SS)."
        )
    _check_plausible(entity, name, field, raw, parsed.date())
    if name_value is not None and parsed.date().isoformat() != name_value:
        warnings.append(
            f"  [WARN] {entity} '{name}': {field} {raw} in JSON differs from {name_value} "
            "in its name — using the JSON value."
        )
    return raw, warnings


def resolve_manufactured_at(part: dict) -> tuple[str, list[str]]:
    """Resolve a part's ``manufactured_at`` from its JSON, falling back to its coded name.

    Parameters
    ----------
    part : dict
        Part JSON payload; ``name`` and the optional ``manufactured_at``
        (``YYYY-MM-DD`` or ``YYYY-MM-DD HH:MM:SS``; ``null``, ``""`` and
        ``"None"`` count as missing) are consulted.

    Returns
    -------
    tuple of (str, list of str)
        The date to store, and the ``[WARN]`` lines to print: one when the
        name-derived fallback (:func:`manufactured_at_from_name`) is used,
        or when the JSON date differs from the name-derived one (the JSON
        date wins).

    Raises
    ------
    ValueError
        If there is no JSON date and the name is not coded, if the JSON
        date does not parse, or if the date is before
        :data:`EARLIEST_PLAUSIBLE_DATE` or after today.
    """
    name = part.get("name", "")
    return _resolve_date(
        "part", name, "manufactured_at", part.get("manufactured_at"), manufactured_at_from_name(name)
    )


def resolve_assembled_at(magnet: dict) -> tuple[str, list[str]]:
    """Resolve a magnet's ``assembled_at`` from its JSON, falling back to its coded name.

    Parameters
    ----------
    magnet : dict
        Magnet JSON payload; ``name`` and the optional ``assembled_at``
        (``YYYY-MM-DD`` or ``YYYY-MM-DD HH:MM:SS``; ``null``, ``""`` and
        ``"None"`` count as missing) are consulted.

    Returns
    -------
    tuple of (str, list of str)
        The date to store, and the ``[WARN]`` lines to print: one when the
        name-derived fallback (:func:`assembled_at_from_name`) is used, or
        when the JSON date differs from the name-derived one (the JSON date
        wins).

    Raises
    ------
    ValueError
        If there is no JSON date and the name is not coded, if the JSON
        date does not parse, or if the date is before
        :data:`EARLIEST_PLAUSIBLE_DATE` or after today.
    """
    name = magnet.get("name", "")
    return _resolve_date(
        "magnet", name, "assembled_at", magnet.get("assembled_at"), assembled_at_from_name(name)
    )


def _magnet_assembled_at(con, name: str) -> str | None:
    """Stored ``assembled_at`` of *name*, as a bare date when its time is midnight (or None).

    The bare form keeps :func:`_fallback_decommission_at`'s ``07:00`` anchor
    for date-only values, exactly as for a name-derived date.
    """
    row = con.execute("SELECT assembled_at FROM magnets WHERE name = ?", [name]).fetchone()
    if row is None or row[0] is None:
        return None
    value = row[0]
    if value.time() == datetime.min.time():
        return value.date().isoformat()
    return value.isoformat(sep=" ")


def _fallback_decommission_at(reference) -> str | None:
    """Return a safe auto-close fallback timestamp anchored to *reference*
    (an incoming ``commissioned_at``/``assembled_at`` value), or ``None``.

    Same calendar day at ``07:00``, matching the incoming side's ``08:00``
    — the same-day handoff pairing already used throughout the source data.
    A bare date (no time-of-day, e.g. from :func:`assembled_at_from_name`)
    is treated as defaulting to that convention's ``08:00`` anchor. An
    explicit timestamp is respected as-is and the result clamped to never
    land after it, so an auto-closed predecessor can never appear to still
    be open past the successor's actual, explicitly-given start.
    """
    if not reference:
        return None
    reference = str(reference)
    if len(reference) <= 10:  # bare date, no explicit time-of-day
        reference = f"{reference} 08:00:00"
    same_day_07 = f"{reference[:10]} 07:00:00"
    return min(reference, same_day_07)
