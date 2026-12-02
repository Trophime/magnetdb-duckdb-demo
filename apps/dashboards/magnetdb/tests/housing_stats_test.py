import sys
from pathlib import Path

import dash
import duckdb
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

# dash.register_page() (called at the page module's import) requires a
# pages-enabled app to exist first.
dash.Dash(__name__, use_pages=True, pages_folder="")

from pages import housing_stats as hs  # noqa: E402


@pytest.fixture
def housing_db(tmp_path):
    """One M9 assembly active 2025-2026, with one experiment in each year."""
    db_path = str(tmp_path / "housing.duckdb")
    con = duckdb.connect(db_path)
    con.execute("""
        CREATE TABLE assemblies (
            name VARCHAR, status VARCHAR, housing VARCHAR,
            commissioned_at TIMESTAMP, decommissioned_at TIMESTAMP
        )
    """)
    con.execute("CREATE TABLE experiments (id INTEGER, name VARCHAR, assembly_name VARCHAR)")
    con.execute(
        "CREATE TABLE exp_run_scalars (experiment_id INTEGER, channel VARCHAR, value DOUBLE)"
    )
    con.execute("""
        CREATE TABLE exp_assembly_bin_stats (
            experiment_id INTEGER, field_bin_low DOUBLE, field_bin_high DOUBLE,
            channel VARCHAR, sum_dt DOUBLE
        )
    """)
    con.execute(
        "INSERT INTO assemblies VALUES "
        "('M9_A250101', 'in_operation', 'M9', '2025-01-01', NULL)"
    )
    con.execute(
        "INSERT INTO experiments VALUES "
        "(1, '2025.03.10 - 10:00:00', 'M9_A250101'), "
        "(2, '2026.02.10 - 10:00:00', 'M9_A250101')"
    )
    con.execute(
        "INSERT INTO exp_run_scalars VALUES "
        "(1, 'energy_j', 7.2e6), (1, 'duration_field_on_s', 7200), "
        "(2, 'energy_j', 3.6e6), (2, 'duration_field_on_s', 3600)"
    )
    con.execute(
        "INSERT INTO exp_assembly_bin_stats VALUES "
        "(1, 10, 20, 'Field', 7200), (2, 10, 20, 'Field', 3600)"
    )
    con.close()
    return db_path


def test_housing_summary_year_matches_monthly_sum(housing_db):
    summary = hs.load_housing_summary(
        housing_db, assembly_names={"M9_A250101"}, year=2025
    ).set_index("Housing")
    monthly = hs.load_housing_summary_by_month(2025, housing_db).groupby("Housing").sum()

    assert summary.loc["M9", "Time (h)"] == pytest.approx(monthly.loc["M9", "Time (h)"])
    assert summary.loc["M9", "Energy (kWh)"] == pytest.approx(
        monthly.loc["M9", "Energy (kWh)"]
    )
    assert summary.loc["M9", "Time (h)"] == pytest.approx(2.0)
    assert summary.loc["M9", "Assemblies"] == 1


def test_field_bin_stats_year_matches_monthly_sum(housing_db):
    yearly = hs.load_field_bin_stats_by_housing(
        housing_db, assembly_names={"M9_A250101"}, year=2025
    )
    monthly = hs.load_field_bin_stats_by_housing_month(2025, housing_db)

    assert yearly["Time (h)"].sum() == pytest.approx(monthly["Time (h)"].sum())
    assert yearly["Time (h)"].sum() == pytest.approx(2.0)


def test_housing_summary_without_year_counts_all_years(housing_db):
    summary = hs.load_housing_summary(housing_db).set_index("Housing")

    assert summary.loc["M9", "Time (h)"] == pytest.approx(3.0)
