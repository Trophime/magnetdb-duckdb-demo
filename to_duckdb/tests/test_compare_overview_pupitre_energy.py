"""
Tests for demos/compare_overview_pupitre_energy.py.
"""

import pytest

from demos.compare_overview_pupitre_energy import compare_records
from magnetdb_duckdb.config import J_TO_MWH
from magnetdb_duckdb.crud import insert_assembly
from tests.conftest import ASSEMBLY_DATA

ASSEMBLY = "M10_A250101_00"
OVERVIEW = "M10_Overview_250101-1000.tdms"
PUPITRE = "2025.01.01 - 10:02:00.txt"


class _FakeTdms:
    """Stand-in for a loaded TDMS file whose ``Infos/Energy`` is 2 MWh."""

    Groups = {"Infos": {"Energy": [2.0]}}


@pytest.fixture
def con_energy(con):
    """One live overview record with one overview and one pupitre file (1 MWh),
    plus a merged tombstone and a record of another assembly."""
    for name in (ASSEMBLY, "M10_A250202_00"):
        insert_assembly(con, {**ASSEMBLY_DATA, "name": name}, verbose=False)
    con.execute(
        "INSERT INTO experiments (id, name, file, assembly_name) VALUES (1, ?, ?, ?)",
        [PUPITRE, PUPITRE, ASSEMBLY],
    )
    con.execute(
        "INSERT INTO exp_run_scalars (experiment_id, channel, value) VALUES (1, 'energy_j', ?)",
        [J_TO_MWH],
    )
    con.execute(
        "INSERT INTO overview_records "
        "(filename, assembly_name, housing, sources_overview, sources_pupitre, merged_into) "
        "VALUES (?, ?, 'M10', [?], [?], NULL), "
        "('M10_Overview_250101-0900', ?, 'M10', [], [], 'M10_Overview_250101-1000'), "
        "('M10_Overview_250202-1000', 'M10_A250202_00', 'M10', [], [], NULL)",
        ["M10_Overview_250101-1000", ASSEMBLY, OVERVIEW, PUPITRE, ASSEMBLY],
    )
    return con


@pytest.fixture
def loaded(monkeypatch):
    """Record the paths handed to load_magnetdata, which returns a 2 MWh file."""
    paths = []

    def fake_load(path):
        paths.append(str(path))
        return _FakeTdms()

    monkeypatch.setattr("python_magnetrun.magnetdata.load_magnetdata", fake_load)
    return paths


def test_compare_records_by_assembly(con_energy, loaded, tmp_path):
    df = compare_records(con_energy, assembly=ASSEMBLY, records_base=tmp_path)
    assert list(df["filename"]) == ["M10_Overview_250101-1000"]
    row = df.iloc[0]
    assert row["assembly_name"] == ASSEMBLY
    assert row["overview_energy_mwh"] == 2.0
    assert row["overview_files_ok"] == 1
    assert row["pupitre_energy_mwh"] == 1.0
    assert row["pupitre_files_matched"] == 1
    assert row["diff_mwh"] == 1.0


def test_compare_records_resolves_bare_overview_names(con_energy, loaded, tmp_path):
    compare_records(con_energy, assembly=ASSEMBLY, records_base=tmp_path)
    assert loaded == [str(tmp_path / "pbsurv" / "M10" / "Overview" / OVERVIEW)]


def test_compare_records_all_live_records(con_energy, loaded, tmp_path):
    df = compare_records(con_energy, records_base=tmp_path)
    assert sorted(df["filename"]) == ["M10_Overview_250101-1000", "M10_Overview_250202-1000"]
