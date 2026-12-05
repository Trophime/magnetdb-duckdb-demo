#!/usr/bin/env python
"""List ``users`` rows with no linked experiments or overview records.

Prints every ``users`` row whose ``experiments_ids`` and
``overview_records_ids`` are both ``NULL``.

Run from the repository root, e.g.::

    python to_duckdb/demos/list_users_unlinked.py
    python to_duckdb/demos/list_users_unlinked.py --db to_duckdb/test-magnetdb.duckdb
"""

import argparse

from magnetdb_duckdb.cli_helpers import add_db_argument, open_db


def main() -> None:
    """Print the ``users`` rows linked to no experiment and no overview record.

    Returns
    -------
    None
        Exits with status 1 if the database does not exist.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    add_db_argument(parser)
    args = parser.parse_args()

    with open_db(args.db) as con:
        rows = con.execute(
            "SELECT * FROM users "
            "WHERE experiments_ids IS NULL AND overview_records_ids IS NULL "
            "ORDER BY acronym, housing, hstart"
        ).df()

    print(f"Rows with no experiments_ids and no overview_records_ids ({len(rows)}):")
    print(rows.to_string(index=False))


if __name__ == "__main__":
    main()
