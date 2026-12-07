"""Commands ``tag`` and ``rule``: file-check rules and their tags."""

import duckdb

from magnetdb_duckdb.commands.args import _db_arg, _existing_db
from magnetdb_duckdb.schema import ensure_schema


def cmd_tag_add(args) -> None:
    from magnetdb_duckdb.etl_spec import add_tag

    with duckdb.connect(str(_existing_db(args))) as con:
        ensure_schema(con)
        add_tag(con, args.name, args.color, severity=args.severity, description=args.description)
    print(f"  + tag  {args.name}")


def cmd_tag_update(args) -> None:
    from magnetdb_duckdb.etl_spec import update_tag

    with duckdb.connect(str(_existing_db(args))) as con:
        ensure_schema(con)
        update_tag(
            con, args.name, color=args.color, severity=args.severity, description=args.description
        )
    print(f"  ~ tag  {args.name}")


def cmd_tag_remove(args) -> None:
    from magnetdb_duckdb.etl_spec import remove_tag

    with duckdb.connect(str(_existing_db(args))) as con:
        ensure_schema(con)
        remove_tag(con, args.name)
    print(f"  - tag  {args.name}")


def cmd_tag_list(args) -> None:
    from magnetdb_duckdb.etl_spec import list_tags

    with duckdb.connect(str(_existing_db(args)), read_only=True) as con:
        tags = list_tags(con)
    for tag in tags:
        print(f"  {tag['name']:<32} {tag['color']}  severity {tag['severity']}  {tag['description'] or ''}")


def _rule_scope_kwargs(args) -> dict:
    return {
        "housing": args.housing, "assembly": args.assembly,
        "magnet": args.magnet, "version": args.version,
    }


def cmd_rule_add(args) -> None:
    from magnetdb_duckdb.etl_spec import add_rule

    with duckdb.connect(str(_existing_db(args))) as con:
        ensure_schema(con)
        add_rule(
            con, args.name, args.expr, args.stat, args.tol, **_rule_scope_kwargs(args),
            unit=args.unit, tag=args.tag, description=args.description,
            applies_to=args.applies_to,
        )
    print(f"  + rule  {args.name}")


def cmd_rule_remove(args) -> None:
    from magnetdb_duckdb.etl_spec import remove_rule

    with duckdb.connect(str(_existing_db(args))) as con:
        ensure_schema(con)
        remove_rule(con, args.name, **_rule_scope_kwargs(args), applies_to=args.applies_to)
    print(f"  - rule  {args.name}")


def cmd_rule_show(args) -> None:
    from magnetdb_duckdb.etl_spec import list_rules

    with duckdb.connect(str(_existing_db(args)), read_only=True) as con:
        rules = list_rules(con, housing=args.housing, assembly=args.assembly)
    for rule in rules:
        if rule["housing"] is None and rule["assembly_name"] is None:
            scope = "* (all housings)"
        else:
            scope = rule["housing"] or rule["assembly_name"]
            if rule["magnet_name"]:
                scope += f"/{rule['magnet_name']}"
            scope += f"@{rule['housing_version']}" if rule["housing_version"] else " (all versions)"
        unit = f" {rule['unit']}" if rule["unit"] else ""
        tag = f"  -> {rule['tag']}" if rule["tag"] else ""
        target = "" if rule["applies_to"] == "experiments" else f"  [{rule['applies_to']}]"
        print(f"  {scope:<44} {rule['name']:<20} {rule['stat']}({rule['expr']}) <= {rule['tol']}{unit}{tag}{target}")


def add_parsers(entity) -> None:
    """Add the parsers of ``tag`` and ``rule``.

    Parameters
    ----------
    entity : argparse._SubParsersAction
        Subparsers of the ``magnetdb`` command.

    Returns
    -------
    None
    """
    # ── tag ──────────────────────────────────────────────────────────────────
    tag_p = entity.add_parser(
        "tag", help="Tags attached to files by failed checks (<category>:<name>, own colour).")
    tag_sub = tag_p.add_subparsers(dest="action", required=True,
                                   metavar="{add,update,remove,list}")
    for action, help_text in (
        ("add", "Define a tag."),
        ("update", "Change the colour, severity or description of a tag."),
    ):
        tag_x = tag_sub.add_parser(action, help=help_text)
        tag_x.add_argument("name", help="Tag name <category>:<name>, e.g. check:current_mismatch")
        tag_x.add_argument("--color", required=action == "add", default=None,
                           help="#rrggbb; not #f8d7da (geometry problems), #fff3cd "
                                "(missing dates), #ffe5d0 (truncated files), #f1aeb5 "
                                "(unreadable files) or another tag's colour")
        tag_x.add_argument("--severity", type=int, default=1 if action == "add" else None,
                           help="Higher = more severe; the most severe tag sets a file's colour"
                                + (" (default: 1)" if action == "add" else ""))
        tag_x.add_argument("--description", default=None, help="Shown in dashboard tooltips")
        _db_arg(tag_x)
    tag_rm = tag_sub.add_parser("remove", help="Delete a tag no rule and no file uses.")
    tag_rm.add_argument("name", help="Tag name")
    _db_arg(tag_rm)
    tag_ls = tag_sub.add_parser("list", help="List the tags.")
    _db_arg(tag_ls)

    # ── rule ─────────────────────────────────────────────────────────────────
    rule_p = entity.add_parser(
        "rule", help="Check rules on pupitre files or overview records: global, per housing, "
                     "assembly or magnet.")
    rule_sub = rule_p.add_subparsers(dest="action", required=True,
                                     metavar="{add,remove,show}")
    for action, help_text in (
        ("add", "Insert or replace a rule. EXPR uses the file's columns after rename and "
                "add: raw (Idcct1, Icoil2), added (IH, IB, UH, UB) and renamed (FlowH, "
                "TinH, ...) names; the original name of a renamed column (Flow1) no "
                "longer exists. With --applies-to overview_records, EXPR uses the "
                "Overview channels: pupitre name when they have one (Idcct1, Field), else "
                "their own (Tension_A1). The check passes when STAT(EXPR) <= TOL."),
        ("remove", "Delete the rule with this name, scope and checked records."),
    ):
        rule_x = rule_sub.add_parser(action, help=help_text, description=help_text)
        rule_x.add_argument("name", help="Rule name (letters, digits, _)")
        if action == "add":
            rule_x.add_argument("--expr", required=True, help='Expression, e.g. "IH - Icoil2"')
            rule_x.add_argument("--stat", required=True, choices=["max_abs", "p99_abs", "mean_abs"],
                                help="Statistic of |EXPR| over all rows (NaN ignored)")
            rule_x.add_argument("--tol", required=True, type=float, help="Tolerance, in --unit")
            rule_x.add_argument("--unit", default=None, help="Unit of EXPR and TOL, e.g. A")
            rule_x.add_argument("--tag", default=None,
                                help="Tag attached to the file when the rule fails "
                                     "(default: result stored only)")
            rule_x.add_argument("--description", default=None, help="Free text")
        scope = rule_x.add_mutually_exclusive_group()
        scope.add_argument("--housing", default=None,
                           help="Housing rule (e.g. M9); without --housing and --assembly: "
                                "global rule, for every housing")
        scope.add_argument("--assembly", default=None, help="Assembly rule, or the magnet's assembly")
        rule_x.add_argument("--magnet", default=None, help="Magnet rule (with --assembly)")
        rule_x.add_argument("--version", default=None,
                            help="Restrict to this housing version (default: all versions)")
        rule_x.add_argument("--applies-to", default="experiments",
                            choices=["experiments", "overview_records"],
                            help="Checked records: pupitre files of the experiments (default), or "
                                 "Overview files of the overview records")
        _db_arg(rule_x)
    rule_show = rule_sub.add_parser("show", help="List the rules.")
    show_sel = rule_show.add_mutually_exclusive_group()
    show_sel.add_argument("--housing", default=None,
                          help="Rules of this housing and of its assemblies and magnets")
    show_sel.add_argument("--assembly", default=None,
                          help="Rules of this assembly, its magnets and its housing")
    _db_arg(rule_show)


# (entity, action) -> handler
COMMANDS = {
    ("tag",               "add"):             cmd_tag_add,
    ("tag",               "update"):          cmd_tag_update,
    ("tag",               "remove"):          cmd_tag_remove,
    ("tag",               "list"):            cmd_tag_list,
    ("rule",              "add"):             cmd_rule_add,
    ("rule",              "remove"):          cmd_rule_remove,
    ("rule",              "show"):            cmd_rule_show,
}
