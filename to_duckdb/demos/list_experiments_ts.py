#!/usr/bin/env python
"""List ``experiments`` rows with their file-embedded timestamp.

Prints each row's ``file`` column alongside the timestamp DuckDB parses out
of it via ``_EXP_FILE_TS`` (the pupitre "YYYY.MM.DD - HH:MM:SS" pattern).
Rows whose filename doesn't match that pattern print ``None`` for the
timestamp.

Run from the repository root, e.g.::

    python to_duckdb/demos/list_experiments_ts.py
    python to_duckdb/demos/list_experiments_ts.py --db to_duckdb/test-magnetdb.duckdb
"""

import argparse

from magnetdb_duckdb.cli_helpers import add_db_argument, open_db
from magnetdb_duckdb.crud import _EXP_FILE_TS


def main() -> None:
    """Print each experiment's file and the timestamp parsed from its name.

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
            f"SELECT e.file, {_EXP_FILE_TS} AS file_ts FROM experiments e ORDER BY e.id"
        ).fetchall()

    for file, file_ts in rows:
        print(f"{file:<60} {file_ts}")


if __name__ == "__main__":
    main()
