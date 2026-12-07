"""Command ``populate``."""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from zoneinfo import ZoneInfo

import duckdb

from magnetdb_duckdb.commands.args import _assemblies_arg, _db_arg, _resolve_assembly_names
from magnetdb_duckdb.crud import (
    _log_operation,
    _resolve_source_path,
    build_overview_records_from_operationaldata,
    infer_overview_record_fields,
    insert_experiments,
    insert_overview_record,
    insert_overview_record_from_dict,
    merge_duplicate_pupitre_records,
    resolve_overview_assembly,
    upsert_overview_record,
)
from magnetdb_duckdb.populate import (
    _PBSURV as _DEFAULT_PBSURV,
)
from magnetdb_duckdb.populate import (
    _RECORDS_BASE as _DEFAULT_RECORDS_BASE,
)
from magnetdb_duckdb.populate import (
    _SRV_SUBDIR as _DEFAULT_SRV_SUBDIR,
)
from magnetdb_duckdb.populate import (
    ALL_POPULATE_TYPES,
    fill_operationaldata_metadata,
    load_pupitre_skip_list,
    split_skipped,
)
from magnetdb_duckdb.populate import (
    find_and_register_pupitre as _pupitre_find_and_register,
)
from magnetdb_duckdb.populate import (
    find_and_register_tdms as _tdms_find_and_register,
)
from magnetdb_duckdb.populate import (
    load_assembly as _load_assembly,
)
from magnetdb_duckdb.schema import ensure_schema


def cmd_populate_operationaldata(args) -> None:
    db_path = args.db
    if not Path(db_path).exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    try:
        db_tz = ZoneInfo(args.db_tz)
    except (ValueError, KeyError):
        print(f"Error: Unknown timezone '{args.db_tz}'")
        sys.exit(1)

    assembly_names = _resolve_assembly_names(args, db_path)
    if not assembly_names:
        print("No assemblies specified. Use --assembly ASSEMBLY or --all.")
        sys.exit(1)

    records_base = Path(args.records_base)
    active_types = args.types if args.types else ALL_POPULATE_TYPES
    tdms_types = [t for t in active_types if t != "Pupitre"]
    do_pupitre = "Pupitre" in active_types
    skip = (
        load_pupitre_skip_list(Path(args.skip_file), records_base, args.srv_subdir)
        if args.skip_file and do_pupitre else frozenset()
    )

    for assembly_name in assembly_names:
        assembly = _load_assembly(assembly_name, db_path)
        if assembly is None:
            print(f"[SKIP] '{assembly_name}' not found in DB.")
            continue
        print(f"\nAssembly: {assembly_name}  housing={assembly['housing']}")
        if do_pupitre:
            _pupitre_find_and_register(
                assembly, db_path, db_tz, dry_run=args.dry_run,
                records_base=records_base, srv_subdir=args.srv_subdir, skip=skip,
            )
        if tdms_types:
            _tdms_find_and_register(
                assembly, db_path, db_tz, dry_run=args.dry_run,
                type_filter=tdms_types, records_base=records_base, pbsurv=args.pbsurv,
            )


def cmd_populate_operationaldata_metadata(args) -> None:
    db_path = args.db
    if not Path(db_path).exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    try:
        db_tz = ZoneInfo(args.db_tz)
    except (ValueError, KeyError):
        print(f"Error: Unknown timezone '{args.db_tz}'")
        sys.exit(1)

    assembly_names = _resolve_assembly_names(args, db_path)
    if not assembly_names:
        print("No assemblies specified. Use --assembly ASSEMBLY or --all.")
        sys.exit(1)

    records_base = Path(args.records_base)
    with duckdb.connect(db_path, read_only=args.dry_run) as con:
        if not args.dry_run:
            ensure_schema(con)
        for assembly_name in assembly_names:
            print(f"\nAssembly: {assembly_name}")
            counts = fill_operationaldata_metadata(
                con, assembly_name, types=args.types, reprocess=args.reprocess,
                records_base=records_base, db_tz=db_tz, dry_run=args.dry_run,
            )
            print(
                f"  {counts['filled']} filled, {counts['no_time_range']} without time range, "
                f"{counts['incident_ends']} incident end(s) read, {len(counts['errors'])} errors"
            )
            if not args.dry_run:
                _log_operation(
                    con, "metadata", "operationaldata", assembly_name,
                    status="error" if counts["errors"] else "ok",
                    details={
                        "filled": counts["filled"],
                        "no_time_range": counts["no_time_range"],
                        "incident_ends": counts["incident_ends"],
                        "errors": counts["errors"][:20],
                    },
                )


def cmd_populate_experiments(args) -> None:
    db_path = args.db
    if not Path(db_path).exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    try:
        db_tz = ZoneInfo(args.db_tz)
    except (ValueError, KeyError):
        print(f"Error: Unknown timezone '{args.db_tz}'")
        sys.exit(1)

    assembly_names = _resolve_assembly_names(args, db_path)
    if not assembly_names:
        print("No assemblies specified. Use --assembly ASSEMBLY or --all.")
        sys.exit(1)

    records_base = Path(args.records_base)
    skip = (
        load_pupitre_skip_list(Path(args.skip_file), records_base, args.srv_subdir)
        if args.skip_file else frozenset()
    )

    for assembly_name in assembly_names:
        assembly = _load_assembly(assembly_name, db_path)
        if assembly is None:
            print(f"[SKIP] '{assembly_name}' not found in DB.")
            continue
        print(f"\nAssembly: {assembly_name}  housing={assembly['housing']}")

        # Scan filesystem for matching pupitre TXT files (dry_run=True so
        # find_and_register returns matches without writing to operationaldata).
        matches = _pupitre_find_and_register(
            assembly, db_path, db_tz, dry_run=True,
            records_base=records_base, srv_subdir=args.srv_subdir,
        )
        # files of the skip list (data issue #18): not inserted, logged
        matches, excluded = split_skipped(matches, assembly["housing"], skip)
        for fpath, _ in excluded:
            print(f"[SKIP] {assembly['housing']}/{fpath.name}  (listed in the skip file)")
        if excluded and not args.dry_run:
            with duckdb.connect(db_path) as con:
                ensure_schema(con)
                _log_operation(
                    con, "skip", "experiments", assembly_name,
                    details={"excluded": [fpath.name for fpath, _ in excluded]},
                )

        if not matches:
            continue

        records = [
            {"name": fpath.stem, "description": "", "file": fpath.name}
            for fpath, _ in matches
        ]

        if args.dry_run:
            print(f"  [DRY RUN] {len(records)} pupitre file(s) would be added to experiments")
            continue

        with duckdb.connect(db_path) as con:
            ensure_schema(con)
            insert_experiments(con, assembly_name, records, verbose=True)


def cmd_populate_overview_records_from_json(args) -> None:
    json_path = Path(args.json_file)
    if not json_path.exists():
        print(f"Error: '{json_path}' not found.")
        sys.exit(1)

    try:
        with open(json_path, encoding="utf-8") as fh:
            records = json.load(fh)
    except json.JSONDecodeError as exc:
        print(f"Error: '{json_path}' is not valid JSON: {exc}")
        sys.exit(1)

    if not isinstance(records, list):
        print("Error: JSON file must contain a top-level array of records.")
        sys.exit(1)

    db_path = Path(args.db)
    if not db_path.exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    try:
        db_tz = ZoneInfo(args.db_tz)
    except (ValueError, KeyError):
        print(f"Error: Unknown timezone '{args.db_tz}'")
        sys.exit(1)

    assembly_override = args.assembly or None
    assembly_row = _load_assembly(assembly_override, str(db_path)) if assembly_override else None
    if assembly_override is not None and assembly_row is None:
        print(f"Error: assembly '{assembly_override}' not found in DB.")
        sys.exit(1)

    print(f"\nLoading {len(records)} overview record(s) from {json_path.name} …\n")

    with duckdb.connect(str(db_path), read_only=args.dry_run) as con:
        if not args.dry_run:
            ensure_schema(con)

        for rec in records:
            filename = rec.get("filename", "<missing>")
            housing = rec.get("housing")
            t0 = rec.get("t0")
            assembly_name = assembly_override

            if assembly_override is not None:
                housing = housing or assembly_row["housing"]
            else:
                resolved_housing, resolved_t0, resolved_assembly = resolve_overview_assembly(
                    con, filename, db_tz
                )
                housing = housing or resolved_housing
                if not rec.get("assembly_name") and resolved_assembly is not None:
                    assembly_name = resolved_assembly
                    t0 = resolved_t0

            duration = rec.get("duration")
            if not duration:
                try:
                    from python_magnetrun.magnetdata import load_magnetdata

                    overview_path = _resolve_source_path(f"{filename}.tdms", housing)
                    duration = float(
                        load_magnetdata(overview_path).Groups["Infos"]["Duration"][:][0]
                    )
                except Exception as exc:
                    print(
                        f"  [WARN] {filename}: could not read duration from "
                        f"Infos/Duration ({filename}.tdms): {exc}"
                    )
                    duration = 0.0

            if args.dry_run:
                dur = float(duration or 0.0)
                print(
                    f"  [dry-run] would insert: {filename}  [{housing or '?'}]  "
                    f"assembly={assembly_name or '?'}  duration={dur:.1f}s"
                )
                continue

            rec_to_insert = {**rec, "housing": housing, "t0": t0, "duration": duration}
            try:
                insert_overview_record_from_dict(
                    con, rec_to_insert, assembly_name=assembly_name, verbose=True, upsert=args.reprocess
                )
                _log_operation(con, "populate", "overview_records", filename)
            except (ValueError, KeyError) as exc:
                print(f"  [ERROR] {filename}: {exc}")
                _log_operation(
                    con, "populate", "overview_records", filename,
                    status="error", details={"error": str(exc)},
                )

    print("\nDone.")


def cmd_populate_overview_records_infer(args) -> None:
    db_path = Path(args.db)
    if not db_path.exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    try:
        db_tz = ZoneInfo(args.db_tz)
    except (ValueError, KeyError):
        print(f"Error: Unknown timezone '{args.db_tz}'")
        sys.exit(1)

    try:
        import python_magnetrun  # noqa: F401
    except ImportError:
        print("Error: python_magnetrun is not installed.")
        print("Install it with:  pip install python_magnetrun")
        sys.exit(1)

    with duckdb.connect(str(db_path), read_only=True) as con:
        if args.reprocess:
            filenames = [
                r[0] for r in con.execute("SELECT filename FROM overview_records").fetchall()
            ]
        else:
            filenames = [
                r[0] for r in con.execute(
                    "SELECT filename FROM overview_records WHERE assembly_name IS NULL"
                ).fetchall()
            ]

    results: dict[str, str] = {}
    if not filenames:
        print("No overview_records rows to infer (all already have a assembly_name).")
    elif args.dry_run:
        for fname in filenames:
            print(f"  [dry-run] would infer: {fname}")
    else:
        print(f"\nInferring {len(filenames)} overview_record(s) …\n")
        with duckdb.connect(str(db_path)) as con:
            for fname in filenames:
                results[fname] = infer_overview_record_fields(con, fname, db_tz, verbose=True)

    if args.dry_run:
        return

    print("\nChecking for pupitre-duplicate overview_records …")
    with duckdb.connect(str(db_path)) as con:
        merges = merge_duplicate_pupitre_records(con, verbose=True, max_gap_seconds=args.max_gap_seconds)
        _log_operation(
            con, "infer", "overview_records", "overview-records-infer",
            details={
                "results": dict(Counter(results.values())),
                "resolved": [f for f, result in results.items() if result == "resolved"],
                "merges": merges["merges"],
            },
        )

    print("\nDone.")


def cmd_populate_overview_records_from_operationaldata(args) -> None:
    db_path = args.db
    if not Path(db_path).exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    try:
        db_tz = ZoneInfo(args.db_tz)
    except (ValueError, KeyError):
        print(f"Error: Unknown timezone '{args.db_tz}'")
        sys.exit(1)

    assembly_names = _resolve_assembly_names(args, db_path)
    if not assembly_names:
        print("No assemblies specified. Use --assembly ASSEMBLY or --all.")
        sys.exit(1)

    with duckdb.connect(db_path, read_only=args.dry_run) as con:
        if not args.dry_run:
            ensure_schema(con)
        all_counts: dict[str, dict] = {}
        for assembly_name in assembly_names:
            print(f"\nAssembly: {assembly_name}")
            counts = build_overview_records_from_operationaldata(
                con, assembly_name, reprocess=args.reprocess, dry_run=args.dry_run, db_tz=db_tz,
            )
            print(
                f"  {counts['written']} written, {counts['skipped_existing']} already present, "
                f"{counts['skipped_no_times']} without t_start/t_end"
            )
            all_counts[assembly_name] = counts
        if args.dry_run:
            return

        print("\nChecking for pupitre-duplicate overview_records …")
        merges = merge_duplicate_pupitre_records(
            con, verbose=True, max_gap_seconds=args.max_gap_seconds
        )
        for assembly_name, counts in all_counts.items():
            _log_operation(
                con, "build", "overview_records", assembly_name,
                details={**counts, "merges": merges["merges"]},
            )


def cmd_populate_overview_records(args) -> None:
    try:
        from python_magnetrun.analysis.processing import (
            ProcessingConfig,
            process_overview_file,
        )
    except ImportError:
        print("Error: python_magnetrun is not installed.")
        print("Install it with:  pip install python_magnetrun")
        sys.exit(1)

    db_path = args.db
    if not Path(db_path).exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    try:
        db_tz = ZoneInfo(args.db_tz)
    except (ValueError, KeyError):
        print(f"Error: Unknown timezone '{args.db_tz}'")
        sys.exit(1)

    assembly_names = _resolve_assembly_names(args, db_path)
    if not assembly_names:
        print("No assemblies specified. Use --assembly ASSEMBLY or --all.")
        sys.exit(1)

    records_base = Path(args.records_base)
    insert_fn = upsert_overview_record if args.reprocess else insert_overview_record
    config = ProcessingConfig(dry_run=args.dry_run)

    for assembly_name in assembly_names:
        assembly = _load_assembly(assembly_name, db_path)
        if assembly is None:
            print(f"[SKIP] '{assembly_name}' not found in DB.")
            continue
        print(f"\nAssembly: {assembly_name}  housing={assembly['housing']}")

        matches = _tdms_find_and_register(
            assembly, db_path, db_tz, dry_run=True,
            type_filter=["Overview"], records_base=records_base, pbsurv=args.pbsurv,
        )
        if not matches:
            continue

        print(f"  {len(matches)} Overview file(s) matched")
        for fpath, _ts, _file_type in matches:
            if args.dry_run:
                print(f"  [DRY RUN] would process {fpath.name}")
                continue
            try:
                record = process_overview_file(str(fpath), config)
                with duckdb.connect(db_path) as con:
                    ensure_schema(con)
                    insert_fn(con, record, assembly_name=assembly_name, verbose=True)
                    _log_operation(con, "populate", "overview_records", fpath.name)
            except Exception as exc:
                print(f"  [ERROR] {fpath.name}: {exc}")
                with duckdb.connect(db_path) as log_con:
                    ensure_schema(log_con)
                    _log_operation(
                        log_con, "populate", "overview_records", fpath.name,
                        status="error", details={"error": str(exc)},
                    )


def cmd_populate_overview_records_from_archive(args) -> None:
    try:
        from python_magnetrun.analysis.processing import (
            ProcessingConfig,
            process_archive_file,
        )
    except ImportError:
        print("Error: python_magnetrun is not installed.")
        print("Install it with:  pip install python_magnetrun")
        sys.exit(1)

    db_path = args.db
    if not Path(db_path).exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)
    try:
        db_tz = ZoneInfo(args.db_tz)
    except (ValueError, KeyError):
        print(f"Error: Unknown timezone '{args.db_tz}'")
        sys.exit(1)

    assembly_names = _resolve_assembly_names(args, db_path)
    if not assembly_names:
        print("No assemblies specified. Use --assembly ASSEMBLY or --all.")
        sys.exit(1)

    records_base = Path(args.records_base)
    insert_fn = upsert_overview_record if args.reprocess else insert_overview_record
    config = ProcessingConfig(dry_run=args.dry_run)

    with duckdb.connect(db_path) as con:
        ensure_schema(con)
        archive_rows = con.execute(
            "SELECT sources_archive FROM overview_records WHERE sources_archive IS NOT NULL"
        ).fetchall()
    already_covered = {Path(f).name for (lst,) in archive_rows for f in (lst or [])}

    for assembly_name in assembly_names:
        assembly = _load_assembly(assembly_name, db_path)
        if assembly is None:
            print(f"[SKIP] '{assembly_name}' not found in DB.")
            continue
        print(f"\nAssembly: {assembly_name}  housing={assembly['housing']}")

        matches = _tdms_find_and_register(
            assembly, db_path, db_tz, dry_run=True,
            type_filter=["Archive"], records_base=records_base, pbsurv=args.pbsurv,
        )
        if not matches:
            continue

        print(f"  {len(matches)} Archive file(s) matched")
        for fpath, _ts, _file_type in matches:
            if fpath.name in already_covered:
                print(f"  ~ {fpath.name}  (already covered by an existing overview_records row, skipped)")
                continue
            if args.dry_run:
                print(f"  [DRY RUN] would process {fpath.name}")
                continue
            try:
                record = process_archive_file(str(fpath), config)
                with duckdb.connect(db_path) as con:
                    ensure_schema(con)
                    insert_fn(con, record, assembly_name=assembly_name, verbose=True)
                    _log_operation(con, "populate", "overview_records", fpath.name)
                already_covered.add(fpath.name)
            except Exception as exc:
                print(f"  [ERROR] {fpath.name}: {exc}")
                with duckdb.connect(db_path) as log_con:
                    ensure_schema(log_con)
                    _log_operation(
                        log_con, "populate", "overview_records", fpath.name,
                        status="error", details={"error": str(exc)},
                    )


def _skip_file_arg(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--skip-file", dest="skip_file", default=None, metavar="FILE",
        help="JSON list of pupitre files not to load, as '<housing>/<file name>' "
             "(hifimagnet-projects/magnetdb.json/pupitre_skip.json; data issue #18)",
    )


def add_parsers(entity) -> None:
    """Add the parser of ``populate``.

    Parameters
    ----------
    entity : argparse._SubParsersAction
        Subparsers of the ``magnetdb`` command.

    Returns
    -------
    None
    """
    pop_p = entity.add_parser("populate", help="Populate data tables from files.")
    pop_sub = pop_p.add_subparsers(dest="action", required=True,
                                   metavar="{operationaldata,operationaldata-metadata,experiments,overview-records,overview-records-from-archive,overview-records-from-json,overview-records-from-operationaldata}")

    # populate operationaldata
    p_opdata = pop_sub.add_parser(
        "operationaldata",
        help="Scan filesystem and register TDMS/pupitre files in operationaldata.",
    )
    _db_arg(p_opdata)
    _assemblies_arg(p_opdata)
    p_opdata.add_argument(
        "--type", nargs="+", choices=ALL_POPULATE_TYPES, dest="types", metavar="TYPE",
        help=f"File type(s) to scan ({', '.join(ALL_POPULATE_TYPES)}). Default: all.",
    )
    p_opdata.add_argument(
        "--records-base", default=str(_DEFAULT_RECORDS_BASE), dest="records_base",
        help=f"Root of the records tree (default: {_DEFAULT_RECORDS_BASE})",
    )
    p_opdata.add_argument(
        "--srv-subdir", default=_DEFAULT_SRV_SUBDIR, dest="srv_subdir",
        help=f"Subdirectory of records-base for pupitre TXT files (default: {_DEFAULT_SRV_SUBDIR})",
    )
    p_opdata.add_argument(
        "--pbsurv", default=_DEFAULT_PBSURV,
        help=f"Subdirectory of records-base for TDMS files (default: {_DEFAULT_PBSURV})",
    )
    p_opdata.add_argument(
        "--db-tz", default="UTC", dest="db_tz",
        help="Timezone of commissioned_at / decommissioned_at in the DB (default: UTC)",
    )
    p_opdata.add_argument("--dry-run", action="store_true",
                          help="Match files but do not write to the DB.")
    _skip_file_arg(p_opdata)

    # populate operationaldata-metadata
    p_opmeta = pop_sub.add_parser(
        "operationaldata-metadata",
        help="Store each operationaldata file's start/end time (and Overview mode) once.",
        description=(
            "Fill operationaldata.t_start / t_end from file metadata (TDMS properties, "
            "Archive mtime, last pupitre line; no data loaded) and, for Overview files, "
            "the operating mode. Only rows without t_end are processed unless --reprocess."
        ),
    )
    _db_arg(p_opmeta)
    _assemblies_arg(p_opmeta)
    p_opmeta.add_argument(
        "--type", nargs="+", choices=ALL_POPULATE_TYPES, dest="types", metavar="TYPE",
        help=f"File type(s) to process ({', '.join(ALL_POPULATE_TYPES)}). Default: all.",
    )
    p_opmeta.add_argument(
        "--records-base", default=str(_DEFAULT_RECORDS_BASE), dest="records_base",
        help=f"Root of the records tree (default: {_DEFAULT_RECORDS_BASE})",
    )
    p_opmeta.add_argument(
        "--db-tz", default="UTC", dest="db_tz",
        help="Timezone of the stored t_start / t_end (default: UTC, as overview_records.t0)",
    )
    p_opmeta.add_argument("--reprocess", action="store_true",
                          help="Recompute rows that already have t_end.")
    p_opmeta.add_argument("--dry-run", action="store_true",
                          help="Compute but do not write to the DB.")

    # populate experiments
    p_exp = pop_sub.add_parser(
        "experiments",
        help="Scan filesystem for pupitre TXT files and register them in experiments.",
    )
    _db_arg(p_exp)
    _assemblies_arg(p_exp)
    p_exp.add_argument(
        "--records-base", default=str(_DEFAULT_RECORDS_BASE), dest="records_base",
        help=f"Root of the records tree (default: {_DEFAULT_RECORDS_BASE})",
    )
    p_exp.add_argument(
        "--srv-subdir", default=_DEFAULT_SRV_SUBDIR, dest="srv_subdir",
        help=f"Subdirectory of records-base for pupitre TXT files (default: {_DEFAULT_SRV_SUBDIR})",
    )
    p_exp.add_argument(
        "--db-tz", default="UTC", dest="db_tz",
        help="Timezone of commissioned_at / decommissioned_at in the DB (default: UTC)",
    )
    p_exp.add_argument("--dry-run", action="store_true",
                       help="Match files but do not write to the DB.")
    _skip_file_arg(p_exp)

    # populate overview-records
    p_ov = pop_sub.add_parser(
        "overview-records",
        help="Scan the filesystem for Overview TDMS files and process them via python_magnetrun.",
    )
    _db_arg(p_ov)
    _assemblies_arg(p_ov)
    p_ov.add_argument(
        "--records-base", default=str(_DEFAULT_RECORDS_BASE), dest="records_base",
        help=f"Root of the records tree (default: {_DEFAULT_RECORDS_BASE})",
    )
    p_ov.add_argument(
        "--pbsurv", default=_DEFAULT_PBSURV,
        help=f"Subdirectory of records-base for TDMS files (default: {_DEFAULT_PBSURV})",
    )
    p_ov.add_argument(
        "--db-tz", default="UTC", dest="db_tz",
        help="Timezone of commissioned_at / decommissioned_at in the DB (default: UTC)",
    )
    p_ov.add_argument(
        "--reprocess", action="store_true",
        help="Overwrite existing overview_records rows (upsert instead of skip).",
    )
    p_ov.add_argument("--dry-run", action="store_true",
                      help="Discover files but do not write to the DB.")

    # populate overview-records-from-archive
    p_ov_arch = pop_sub.add_parser(
        "overview-records-from-archive",
        help=(
            "Scan the filesystem for Archive TDMS files and process them via "
            "python_magnetrun, for sessions with no Overview TDMS capture "
            "(e.g. M9 before 2019). Resulting rows have sources_overview empty."
        ),
    )
    _db_arg(p_ov_arch)
    _assemblies_arg(p_ov_arch)
    p_ov_arch.add_argument(
        "--records-base", default=str(_DEFAULT_RECORDS_BASE), dest="records_base",
        help=f"Root of the records tree (default: {_DEFAULT_RECORDS_BASE})",
    )
    p_ov_arch.add_argument(
        "--pbsurv", default=_DEFAULT_PBSURV,
        help=f"Subdirectory of records-base for TDMS files (default: {_DEFAULT_PBSURV})",
    )
    p_ov_arch.add_argument(
        "--db-tz", default="UTC", dest="db_tz",
        help="Timezone of commissioned_at / decommissioned_at in the DB (default: UTC)",
    )
    p_ov_arch.add_argument(
        "--reprocess", action="store_true",
        help="Overwrite existing overview_records rows (upsert instead of skip).",
    )
    p_ov_arch.add_argument("--dry-run", action="store_true",
                           help="Discover files but do not write to the DB.")

    # populate overview-records-from-json
    p_ov_json = pop_sub.add_parser(
        "overview-records-from-json",
        help="Load overview_records directly from a pre-computed summary JSON file.",
    )
    _db_arg(p_ov_json)
    p_ov_json.add_argument(
        "json_file",
        help=(
            "Path to a JSON file containing an array of overview record dicts "
            "(e.g. summary-2026.json produced by python_magnetrun analysis/cli.py). "
            "Source lists may be plain Python lists or comma-separated strings. "
            "Both 'sources_<key>' and '<key>' column-name aliases are accepted."
        ),
    )
    p_ov_json.add_argument(
        "--assembly", default=None, metavar="ASSEMBLY",
        help="Assembly name to assign to all loaded records (overrides any assembly_name in the JSON).",
    )
    p_ov_json.add_argument(
        "--site", dest="assembly", help=argparse.SUPPRESS
    )  # deprecated alias — keep for one release cycle, then remove
    p_ov_json.add_argument(
        "--db-tz", default="UTC", dest="db_tz",
        help="Timezone of commissioned_at / decommissioned_at in the DB (default: UTC)",
    )
    p_ov_json.add_argument(
        "--reprocess", action="store_true",
        help="Overwrite existing overview_records rows (upsert instead of skip).",
    )
    p_ov_json.add_argument("--dry-run", action="store_true",
                           help="Preview records without writing to the DB.")

    # populate overview-records-infer
    p_ov_infer = pop_sub.add_parser(
        "overview-records-infer",
        help=(
            "Infer housing/t0/assembly_name/duration/teb/bp for overview_records rows "
            "missing a assembly_name, via python_magnetrun."
        ),
    )
    _db_arg(p_ov_infer)
    p_ov_infer.add_argument(
        "--db-tz", default="UTC", dest="db_tz",
        help="Timezone of commissioned_at / decommissioned_at in the DB (default: UTC)",
    )
    p_ov_infer.add_argument(
        "--reprocess", action="store_true",
        help="Re-infer rows that already have a assembly_name (default: only NULL ones).",
    )
    p_ov_infer.add_argument(
        "--max-gap-seconds", type=float, default=60.0, dest="max_gap_seconds",
        help="Max real-time gap (seconds) between two pupitre-sharing overview_records "
             "for them to be merged as duplicates (default: 60.0).",
    )
    p_ov_infer.add_argument("--dry-run", action="store_true",
                            help="List rows that would be processed without writing to the DB.")

    # populate overview-records-from-operationaldata
    p_ov_ops = pop_sub.add_parser(
        "overview-records-from-operationaldata",
        help="Build overview_records rows with SQL over operationaldata (no file read).",
        description=(
            "One overview_records row per Overview file with stored t_start / t_end "
            "(populate operationaldata-metadata): sources by time overlap, teb/bp from "
            "op_run_scalars, mode from operationaldata. Replaced rows keep their hybrid "
            "(M8) source lists. "
            "Then merges pupitre duplicates, as overview-records-infer."
        ),
    )
    _db_arg(p_ov_ops)
    _assemblies_arg(p_ov_ops)
    p_ov_ops.add_argument(
        "--db-tz", default="UTC", dest="db_tz",
        help="Timezone of the stored timestamps (default: UTC, as overview_records.t0)",
    )
    p_ov_ops.add_argument("--reprocess", action="store_true",
                          help="Replace existing rows (default: skip them).")
    p_ov_ops.add_argument(
        "--max-gap-seconds", type=float, default=60.0, dest="max_gap_seconds",
        help="Max real-time gap (seconds) between two pupitre-sharing overview_records "
             "for them to be merged as duplicates (default: 60.0).",
    )
    p_ov_ops.add_argument("--dry-run", action="store_true",
                          help="Compute the rows without writing to the DB.")


# (entity, action) -> handler
COMMANDS = {
    ("populate",          "operationaldata"): cmd_populate_operationaldata,
    ("populate",          "operationaldata-metadata"): cmd_populate_operationaldata_metadata,
    ("populate",          "experiments"):     cmd_populate_experiments,
    ("populate",          "overview-records"):             cmd_populate_overview_records,
    ("populate",          "overview-records-from-archive"): cmd_populate_overview_records_from_archive,
    ("populate",          "overview-records-from-json"):   cmd_populate_overview_records_from_json,
    ("populate",          "overview-records-infer"):     cmd_populate_overview_records_infer,
    ("populate",          "overview-records-from-operationaldata"):
        cmd_populate_overview_records_from_operationaldata,
}
