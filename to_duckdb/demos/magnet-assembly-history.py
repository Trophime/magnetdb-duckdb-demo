#!/usr/bin/env python
"""Print the assemblies a magnet has been part of, in time order.

The magnet's history is read from ``assembly_magnets``. For each assembly,
the magnet's window is::

    start = COALESCE(assembly_magnets.commissioned_at,   assemblies.commissioned_at)
    end   = COALESCE(assembly_magnets.decommissioned_at, assemblies.decommissioned_at)

A NULL link date means "same as the assembly". ``n_exp`` is the number of
``experiments`` recorded for the whole assembly.

Run from the repository root, e.g.::

    python to_duckdb/demos/magnet-assembly-history.py --magnet M10Bitters
"""

import argparse
import sys

from magnetdb_duckdb.cli_helpers import add_db_argument, open_db

_HISTORY_SQL = """
    SELECT am.assembly_name, a.housing, a.status,
           COALESCE(am.commissioned_at,   a.commissioned_at)   AS commissioned_at,
           COALESCE(am.decommissioned_at, a.decommissioned_at) AS decommissioned_at,
           (SELECT COUNT(*) FROM experiments e WHERE e.assembly_name = am.assembly_name) AS n_exp
    FROM assembly_magnets am JOIN assemblies a ON a.name = am.assembly_name
    WHERE am.magnet_name = ?
    ORDER BY COALESCE(am.commissioned_at, a.commissioned_at) NULLS LAST, am.assembly_name
"""


def main() -> None:
    """Parse the command line and print the magnet's assembly history.

    Returns
    -------
    None
        Exits with status 1 if the database or the magnet does not exist.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--magnet", required=True, help="Magnet name, e.g. M10Bitters")
    add_db_argument(parser)
    args = parser.parse_args()

    with open_db(args.db) as con:
        if not con.execute("SELECT 1 FROM magnets WHERE name = ?", [args.magnet]).fetchone():
            print(f"Magnet '{args.magnet}' not found.")
            sys.exit(1)
        con.sql(_HISTORY_SQL, params=[args.magnet]).show(max_rows=1000)


if __name__ == "__main__":
    main()
