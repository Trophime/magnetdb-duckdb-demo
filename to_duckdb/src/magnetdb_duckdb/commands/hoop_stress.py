"""Command ``hoop-stress``."""

import argparse
import sys
from pathlib import Path

from magnetdb_duckdb.commands.args import _assemblies_arg, _db_arg, _resolve_assembly_names
from magnetdb_duckdb.populate import (
    _RECORDS_BASE as _DEFAULT_RECORDS_BASE,
)
from magnetdb_duckdb.populate import (
    _SRV_SUBDIR as _DEFAULT_SRV_SUBDIR,
)


def cmd_hoop_stress_compute(args) -> None:
    from magnetdb_duckdb.compute_hoop_stats import (
        DEFAULT_STRESS_BINS,
        _parse_bins,
        compute_hoop_stress_history,
    )

    db_path = args.db
    if not Path(db_path).exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)

    assembly_names = _resolve_assembly_names(args, db_path)
    if not assembly_names:
        print("No assemblies specified. Use --assembly ASSEMBLY or --all.")
        sys.exit(1)

    bins = _parse_bins(args.bins) if args.bins else DEFAULT_STRESS_BINS
    pupitre_datadir = (
        str(Path(args.records_base) / args.srv_subdir) if args.records_base else ""
    )

    for assembly_name in assembly_names:
        print(f"\nAssembly: {assembly_name}")
        compute_hoop_stress_history(
            assembly_name=assembly_name,
            db_path=db_path,
            magnet_type=args.magnet_type,
            bins=bins,
            parquet_dir=args.parquet_dir,
            geometries_dir=args.geometries,
            reprocess=args.reprocess,
            dry_run=args.dry_run,
            use_mrun=args.use_mrun,
            pupitre_datadir=pupitre_datadir,
            verbose=not args.quiet,
        )


def cmd_hoop_stress_barchart(args) -> None:
    from magnetdb_duckdb.stress_map import cmd_barchart
    cmd_barchart(args)


def _inject_pupitre_datadir(args) -> None:
    """Compute args.pupitre_datadir from --records-base / --srv-subdir."""
    args.pupitre_datadir = (
        str(Path(args.records_base) / args.srv_subdir) if args.records_base else ""
    )


def cmd_hoop_stress_history(args) -> None:
    from magnetdb_duckdb.stress_map import cmd_history
    _inject_pupitre_datadir(args)
    cmd_history(args)


def cmd_hoop_stress_stats(args) -> None:
    from magnetdb_duckdb.stress_map import cmd_stats
    _inject_pupitre_datadir(args)
    cmd_stats(args)


def cmd_hoop_stress_fatigue(args) -> None:
    from magnetdb_duckdb.stress_map import cmd_fatigue
    _inject_pupitre_datadir(args)
    cmd_fatigue(args)


def cmd_hoop_stress_part_history(args) -> None:
    from magnetdb_duckdb.compute_hoop_stats import build_part_history_series, part_history_stats

    db_path = args.db
    if not Path(db_path).exists():
        print(f"Error: '{db_path}' does not exist.")
        sys.exit(1)

    stats = part_history_stats(args.part_name, db_path)
    experiments = stats["experiments"]
    if not experiments:
        print(f"[INFO] No hoop-stress data found for part '{args.part_name}'.")
        return

    print(f"\nPart: {args.part_name}")
    print(f"Experiments ({len(experiments)}):")
    for e in experiments:
        print(f"  [{e['experiment_id']}] {e['assembly_name']} — {e['experiment_name']}")

    print("\nAggregated bin stats:")
    for b in stats["bin_stats"]:
        mean = b["sum_x_dt"] / b["sum_dt"] if b["sum_dt"] else float("nan")
        print(
            f"  [{b['stress_bin_low']:.0f}, {b['stress_bin_high']:.0f}) MPa: "
            f"n={b['n_samples']}, time={b['sum_dt'] / 3600:.2f} h, "
            f"mean={mean:.1f} MPa, max={b['max_x']:.1f} MPa"
        )

    fatigue = stats["fatigue"]
    print(
        f"\nFatigue: n_cycles={fatigue['n_cycles']:.0f}, "
        f"sum_range3={fatigue['sum_range3']:.3e} MPa^3"
    )

    parquet_dir = args.parquet_dir or str(Path(db_path).parent / "hoop_parquet")
    out_path = build_part_history_series(args.part_name, db_path, parquet_dir)
    if out_path:
        print(f"\nWrote {out_path}")
    else:
        print("\nNo time-series file written (no experiments contributed data).")


def _hs_shared_args(p: argparse.ArgumentParser) -> None:
    """Arguments shared by all hoop-stress visualisation subcommands."""
    p.add_argument("assembly_name", help="Assembly name as registered in DuckDB (e.g. M9)")
    _db_arg(p)
    p.add_argument(
        "--geometries", default="geometries",
        help="Directory of YAML geometry files (default: geometries/)",
    )
    p.add_argument("--debug", action="store_true",
                   help="Enable debug output from magnet_setup()")


def _hs_pupitre_args(p: argparse.ArgumentParser) -> None:
    """Arguments for subcommands that read a pupitre time-series file."""
    p.add_argument(
        "--pupitre", nargs="*", default=None, metavar="FILE",
        help="Pupitre file(s) (.txt, .tdms, .csv). "
             "Omit to use all experiment files registered for the assembly.",
    )
    p.add_argument(
        "--records-base", default=str(_DEFAULT_RECORDS_BASE), dest="records_base",
        metavar="DIR",
        help=f"Root of the records tree (default: {_DEFAULT_RECORDS_BASE})",
    )
    p.add_argument(
        "--srv-subdir", default=_DEFAULT_SRV_SUBDIR, dest="srv_subdir",
        help=f"Subdirectory of records-base for pupitre TXT files "
             f"(default: {_DEFAULT_SRV_SUBDIR})",
    )
    p.add_argument(
        "--use-mrun", action="store_true", dest="use_mrun",
        help="Load via python_magnetrun.MagnetRun.load_mrun() "
             "(supports .tdms and path auto-resolution)",
    )
    p.add_argument(
        "--check", action="store_true",
        help="Validate fast results against bmap.getHoop row by row",
    )
    p.add_argument(
        "--magnet-type", default="all", dest="magnet_type",
        choices=["H", "B", "S", "all"],
        help="Coil type(s) to compute hoop stress for (default: all)",
    )


def add_parsers(entity) -> None:
    """Add the parser of ``hoop-stress``.

    Parameters
    ----------
    entity : argparse._SubParsersAction
        Subparsers of the ``magnetdb`` command.

    Returns
    -------
    None
    """
    hs_p = entity.add_parser("hoop-stress",
                             help="Compute and visualise per-part hoop-stress statistics.")
    hs_sub = hs_p.add_subparsers(dest="action", required=True,
                                  metavar="{compute,barchart,history,stats,fatigue,part-history}")

    hs_compute = hs_sub.add_parser(
        "compute",
        help="Compute hoop-stress time series, bin stats, and fatigue for experiments.",
    )
    _db_arg(hs_compute)
    _assemblies_arg(hs_compute)
    hs_compute.add_argument(
        "--magnet-type", default="all", choices=["H", "B", "S", "all"],
        dest="magnet_type",
        help="Coil type(s) to compute (default: all)",
    )
    hs_compute.add_argument(
        "--bins", default=None,
        help="Bin edges in MPa as a comma-separated list, e.g. '0,100,200,300,400,500,600' "
             "(default: 0–600 MPa in 100 MPa steps). "
             "Legacy pair format 'l1:h1,l2:h2,...' also accepted.",
    )
    hs_compute.add_argument(
        "--parquet-dir", default=None, dest="parquet_dir",
        help="Output directory for Parquet files (default: <db dir>/hoop_parquet)",
    )
    hs_compute.add_argument(
        "--geometries", default=None,
        help="Override geometry YAML directory",
    )
    hs_compute.add_argument(
        "--reprocess", action="store_true",
        help="Re-compute already-processed experiments, replacing all their "
             "hoop rows (stale experiments are always recomputed)",
    )
    hs_compute.add_argument(
        "--dry-run", action="store_true", dest="dry_run",
        help="Discover files but do not write to DB or disk",
    )
    hs_compute.add_argument(
        "--use-mrun", action="store_true", dest="use_mrun",
        help="Load files via python_magnetrun.MagnetRun.load_mrun()",
    )
    hs_compute.add_argument(
        "--records-base", default=str(_DEFAULT_RECORDS_BASE), dest="records_base",
        help=f"Root of the records tree (parent of --srv-subdir) "
             f"(default: {_DEFAULT_RECORDS_BASE})",
    )
    hs_compute.add_argument(
        "--srv-subdir", default=_DEFAULT_SRV_SUBDIR, dest="srv_subdir",
        help=f"Subdirectory of records-base for pupitre TXT files "
             f"(default: {_DEFAULT_SRV_SUBDIR})",
    )
    hs_compute.add_argument(
        "--quiet", action="store_true",
        help="Suppress per-file output",
    )

    hs_bar = hs_sub.add_parser(
        "barchart",
        help="Bar chart of hoop stress at given currents vs Rpe.",
    )
    _hs_shared_args(hs_bar)
    hs_bar.add_argument(
        "--i-h", type=float, default=20000.0, dest="i_h",
        help="Helix current [A] (default: 20000)",
    )
    hs_bar.add_argument(
        "--i-b", type=float, default=0.0, dest="i_b",
        help="Bitter current [A] (default: 0)",
    )
    hs_bar.add_argument(
        "--i-s", type=float, default=0.0, dest="i_s",
        help="Supra current [A] (default: 0)",
    )

    hs_hist = hs_sub.add_parser(
        "history",
        help="Hoop stress vs time from a pupitre file (normalised plot).",
    )
    _hs_shared_args(hs_hist)
    _hs_pupitre_args(hs_hist)

    hs_stats = hs_sub.add_parser(
        "stats",
        help="Descriptive statistics of hoop stress time series.",
    )
    _hs_shared_args(hs_stats)
    _hs_pupitre_args(hs_stats)
    hs_stats.add_argument(
        "--output", default=None,
        help="Save stats table to CSV (default: print only)",
    )

    hs_fat = hs_sub.add_parser(
        "fatigue",
        help="Rainflow cycle counting on hoop stress time series.",
    )
    _hs_shared_args(hs_fat)
    _hs_pupitre_args(hs_fat)
    hs_fat.add_argument(
        "--bins", type=int, default=15,
        help="Number of histogram bins (default: 15)",
    )

    hs_parthist = hs_sub.add_parser(
        "part-history",
        help="Aggregate a part's hoop-stress bin-stats/fatigue and persist its "
             "concatenated raw time series across every experiment it served in.",
    )
    _db_arg(hs_parthist)
    hs_parthist.add_argument("part_name", help="DB part name (parts.name)")
    hs_parthist.add_argument(
        "--parquet-dir", default=None, dest="parquet_dir",
        help="Directory hoop-stress Parquet files live in, and where "
             "parts/<part_name>.parquet is written (default: <db dir>/hoop_parquet)",
    )


# (entity, action) -> handler
COMMANDS = {
    ("hoop-stress",       "compute"):                    cmd_hoop_stress_compute,
    ("hoop-stress",       "barchart"):                  cmd_hoop_stress_barchart,
    ("hoop-stress",       "history"):                   cmd_hoop_stress_history,
    ("hoop-stress",       "stats"):                     cmd_hoop_stress_stats,
    ("hoop-stress",       "fatigue"):                   cmd_hoop_stress_fatigue,
    ("hoop-stress",       "part-history"):              cmd_hoop_stress_part_history,
}
