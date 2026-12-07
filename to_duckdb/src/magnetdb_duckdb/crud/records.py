"""Experiments and operational data: insert and view."""

from magnetdb_duckdb.crud.common import _log_operation


def insert_experiments(
    con, assembly_name: str, records: list[dict], verbose: bool = True
) -> None:
    """Insert experiment/record rows for an assembly; skip duplicates by file name."""
    try:
        row = con.execute("SELECT COALESCE(MAX(id), 0) FROM experiments").fetchone()
        next_id = (row[0] or 0) + 1
        inserted = 0
        skipped = 0

        for i, rec in enumerate(records):
            file_name = rec.get("file") or rec.get("name") or rec.get("record_file")
            if con.execute(
                "SELECT 1 FROM experiments WHERE assembly_name = ? AND file = ?",
                [assembly_name, file_name],
            ).fetchone():
                skipped += 1
                continue

            con.execute(
                "INSERT INTO experiments (id, name, description, file, assembly_name, status) "
                "VALUES (?,?,?,?,?,'pending')",
                [
                    next_id + i,
                    rec.get("name") or file_name,
                    rec.get("description") or None,
                    file_name,
                    assembly_name,
                ],
            )
            inserted += 1

        if verbose:
            print(f"  + records   {inserted} inserted,  {skipped} already present")
        _log_operation(
            con, "insert", "experiments", assembly_name,
            details={"inserted": inserted, "skipped": skipped},
        )
    except Exception as exc:
        _log_operation(
            con, "insert", "experiments", assembly_name,
            status="error", details={"error": str(exc)},
        )
        raise


# SQL fragments for timestamp extraction from file paths (experiments / operationaldata
# have no timestamp column; the timestamp is encoded in the filename).
# Used only when --from / --to filtering is requested.
#
# _EXP_FILE_TS  : pupitre TXT pattern  "YYYY.MM.DD - HH:MM:SS.txt"
# _OD_FILE_TS   : COALESCE of pupitre + TDMS Overview/Archive and legacy
#                 minute-precision Stats (%y%m%d-%H%M) + TDMS Spike/Default/
#                 ManuelTrig/Stats (%y%m%d-%H%M%S)
#
# NOTE: these strings reference the table aliases used in their respective queries
# ("e.file" and "od.file").  They must NOT be used in f-string templates directly;
# instead assign to a local variable first so that the regex quantifiers {N} are
# treated as ordinary characters and not as f-string placeholders.
_EXP_FILE_TS = (
    "TRY_STRPTIME("
    "regexp_extract(e.file, '(\\d{4}\\.\\d{2}\\.\\d{2} - \\d{2}:\\d{2}:\\d{2})', 1),"
    " '%Y.%m.%d - %H:%M:%S')"
)

_OD_FILE_TS = (
    "COALESCE("
    "TRY_STRPTIME(regexp_extract(od.file,"
    " '(\\d{4}\\.\\d{2}\\.\\d{2} - \\d{2}:\\d{2}:\\d{2})', 1), '%Y.%m.%d - %H:%M:%S'),"
    " TRY_STRPTIME(regexp_extract(od.file,"
    " '([0-9]{6}-[0-9]{4})\\.tdms$', 1), '%y%m%d-%H%M'),"
    " TRY_STRPTIME(regexp_extract(od.file,"
    " '(?:Spikes|Default|ManuelTrig|Stats)_+([0-9]{6}-[0-9]{6})', 1), '%y%m%d-%H%M%S')"
    ")"
)


def view_experiments(
    con,
    assembly_name: str | None = None,
    magnet_name: str | None = None,
    part_name: str | None = None,
    from_ts: str | None = None,
    to_ts: str | None = None,
) -> None:
    joins, conditions, params = [], [], []

    if assembly_name:
        conditions.append("e.assembly_name = ?")
        params.append(assembly_name)
    if magnet_name or part_name:
        joins.append("JOIN assembly_magnets sm ON sm.assembly_name = e.assembly_name")
        if magnet_name:
            conditions.append("sm.magnet_name = ?")
            params.append(magnet_name)
    if part_name:
        joins.append("JOIN magnet_parts mp ON mp.magnet_name = sm.magnet_name")
        conditions.append("mp.part_name = ?")
        params.append(part_name)

    join_sql = " ".join(joins)
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    distinct = "DISTINCT " if (magnet_name or part_name) else ""

    if from_ts or to_ts:
        ts_expr = _EXP_FILE_TS
        ts_conds, ts_params = [], list(params)
        if from_ts:
            ts_conds.append("file_ts >= CAST(? AS TIMESTAMP)")
            ts_params.append(from_ts)
        if to_ts:
            ts_conds.append("file_ts <= CAST(? AS TIMESTAMP)")
            ts_params.append(to_ts)
        ts_where = "WHERE " + " AND ".join(ts_conds)
        rows = con.execute(
            f"SELECT id, name, file, assembly_name, status FROM ("
            f"SELECT {distinct}e.id, e.name, e.file, e.assembly_name, e.status,"
            f" {ts_expr} AS file_ts"
            f" FROM experiments e {join_sql} {where}"
            f") t {ts_where} ORDER BY assembly_name, id",
            ts_params,
        ).fetchall()
    else:
        rows = con.execute(
            f"SELECT {distinct}e.id, e.name, e.file, e.assembly_name, e.status "
            f"FROM experiments e {join_sql} {where} ORDER BY e.assembly_name, e.id",
            params,
        ).fetchall()

    labels = []
    if assembly_name:
        labels.append(f"assembly={assembly_name}")
    if magnet_name:
        labels.append(f"magnet={magnet_name}")
    if part_name:
        labels.append(f"part={part_name}")
    if from_ts:
        labels.append(f"from={from_ts}")
    if to_ts:
        labels.append(f"to={to_ts}")
    qualifier = "  " + "  ".join(labels) if labels else ""

    if not rows:
        print(f"No experiments{qualifier.replace('  ', ' for ', 1).replace('  ', ', ')}.")
        return

    print(f"experiments{qualifier}  ({len(rows)} row(s))\n")
    col_s = max((len(r[3] or "") for r in rows), default=20)
    col_f = min(max((len(r[2] or "") for r in rows), default=40), 60)
    print(f"{'ID':<6} {'Assembly':<{col_s}} {'File':<{col_f}} Status")
    print("-" * (col_s + col_f + 14))
    for id_, name, file_, assembly_, status in rows:
        print(f"{id_:<6} {(assembly_ or ''):<{col_s}} {(file_ or '')[:col_f]:<{col_f}} {status or ''}")


def view_operationaldata(
    con,
    assembly_name: str | None = None,
    type_filter: str | None = None,
    magnet_name: str | None = None,
    part_name: str | None = None,
    from_ts: str | None = None,
    to_ts: str | None = None,
) -> None:
    joins, conditions, params = [], [], []

    if assembly_name:
        conditions.append("od.assembly_name = ?")
        params.append(assembly_name)
    if type_filter:
        conditions.append("od.type = ?")
        params.append(type_filter)
    if magnet_name or part_name:
        joins.append("JOIN assembly_magnets sm ON sm.assembly_name = od.assembly_name")
        if magnet_name:
            conditions.append("sm.magnet_name = ?")
            params.append(magnet_name)
    if part_name:
        joins.append("JOIN magnet_parts mp ON mp.magnet_name = sm.magnet_name")
        conditions.append("mp.part_name = ?")
        params.append(part_name)

    join_sql = " ".join(joins)
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    distinct = "DISTINCT " if (magnet_name or part_name) else ""

    if from_ts or to_ts:
        ts_expr = _OD_FILE_TS
        ts_conds, ts_params = [], list(params)
        if from_ts:
            ts_conds.append("file_ts >= CAST(? AS TIMESTAMP)")
            ts_params.append(from_ts)
        if to_ts:
            ts_conds.append("file_ts <= CAST(? AS TIMESTAMP)")
            ts_params.append(to_ts)
        ts_where = "WHERE " + " AND ".join(ts_conds)
        rows = con.execute(
            f"SELECT id, name, file, type, assembly_name, status FROM ("
            f"SELECT {distinct}od.id, od.name, od.file, od.type, od.assembly_name, od.status,"
            f" {ts_expr} AS file_ts"
            f" FROM operationaldata od {join_sql} {where}"
            f") t {ts_where} ORDER BY assembly_name, type, id",
            ts_params,
        ).fetchall()
    else:
        rows = con.execute(
            f"SELECT {distinct}od.id, od.name, od.file, od.type, od.assembly_name, od.status "
            f"FROM operationaldata od {join_sql} {where} ORDER BY od.assembly_name, od.type, od.id",
            params,
        ).fetchall()

    labels = []
    if assembly_name:
        labels.append(f"assembly={assembly_name}")
    if type_filter:
        labels.append(f"type={type_filter}")
    if magnet_name:
        labels.append(f"magnet={magnet_name}")
    if part_name:
        labels.append(f"part={part_name}")
    if from_ts:
        labels.append(f"from={from_ts}")
    if to_ts:
        labels.append(f"to={to_ts}")
    qualifier = "  " + "  ".join(labels) if labels else ""

    if not rows:
        print(f"No operationaldata{qualifier.replace('  ', ' for ', 1).replace('  ', ', ')}.")
        return

    print(f"operationaldata{qualifier}  ({len(rows)} row(s))\n")
    col_s = max((len(r[4] or "") for r in rows), default=20)
    col_t = max((len(r[3] or "") for r in rows), default=10)
    col_f = min(max((len(r[2] or "") for r in rows), default=40), 60)
    print(f"{'ID':<6} {'Assembly':<{col_s}} {'Type':<{col_t}} {'File':<{col_f}} Status")
    print("-" * (col_s + col_t + col_f + 16))
    for id_, name, file_, type_, assembly_, status in rows:
        print(f"{id_:<6} {(assembly_ or ''):<{col_s}} {(type_ or ''):<{col_t}} {(file_ or '')[:col_f]:<{col_f}} {status or ''}")
