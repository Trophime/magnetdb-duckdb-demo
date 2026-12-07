"""
stress_map.py  (tutorial shim)
=======================================
This script is kept for backward compatibility and tutorial use.
The full implementation is magnetdb_duckdb.stress_map and is accessible
through the unified CLI (run from the to_duckdb/ directory):

    python magnetdb.py hoop-stress barchart <assembly> [options]
    python magnetdb.py hoop-stress history  <assembly> [options]
    python magnetdb.py hoop-stress stats    <assembly> [options]
    python magnetdb.py hoop-stress fatigue  <assembly> [options]

Run ``python magnetdb.py hoop-stress --help`` for full usage.

Reference: to_duckdb/docs/hoop-stress.md
"""
import sys
from pathlib import Path


from magnetdb_duckdb.stress_map import main

if __name__ == "__main__":
    main()
