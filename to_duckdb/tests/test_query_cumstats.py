"""
Tests for apps/tutorials/query_cumstats.py.
"""

import importlib.util
from pathlib import Path

import pytest

from magnetdb_duckdb.crud import insert_assembly
from tests.conftest import ASSEMBLY_DATA

SCRIPT = Path(__file__).resolve().parents[2] / "apps" / "tutorials" / "query_cumstats.py"
ASSEMBLY = "M10_A250101_00"


@pytest.fixture(scope="module")
def cumstats():
    """The tutorial script, loaded from its path (apps/ is not a package)."""
    spec = importlib.util.spec_from_file_location("query_cumstats", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def con_scalars(con):
    """Two runs, as experiments and as operationaldata, with additive and other scalars."""
    insert_assembly(con, {**ASSEMBLY_DATA, "name": ASSEMBLY}, verbose=False)
    for i in (1, 2):
        con.execute(
            "INSERT INTO experiments (id, name, file, assembly_name) VALUES (?, ?, ?, ?)",
            [i, f"run{i}", f"run{i}.txt", ASSEMBLY],
        )
        con.execute(
            "INSERT INTO operationaldata (id, name, file, assembly_name) VALUES (?, ?, ?, ?)",
            [i, f"run{i}", f"run{i}.txt", ASSEMBLY],
        )
        for channel, value in (("energy_j", 10.0), ("duration_s", 5.0), ("field_max", 20.0)):
            con.execute("INSERT INTO exp_run_scalars VALUES (?, ?, ?, NULL)", [i, channel, value])
        for channel, value in (("energy_j", 10.0), ("duration_s", 5.0), ("teb_mean", 12.0)):
            con.execute("INSERT INTO op_run_scalars VALUES (?, ?, ?, NULL)", [i, channel, value])
    return con


@pytest.mark.parametrize("query", ["query_scalars", "query_exp_scalars"])
def test_scalars_total_only_additive_channels(cumstats, con_scalars, query):
    """Means and maxima are not summed over the runs."""
    df = getattr(cumstats, query)(con_scalars, assembly_name=ASSEMBLY)
    assert dict(zip(df["channel"], df["total"], strict=True)) == {
        "duration_s": 10.0, "energy_j": 20.0,
    }
