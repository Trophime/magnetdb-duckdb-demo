import sys
from pathlib import Path

import dash
import duckdb
import pandas as pd
import pytest
from dash.dash_table import DataTable

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

# dash.register_page() (called at the page module's import) requires a
# pages-enabled app to exist first.
dash.Dash(__name__, use_pages=True, pages_folder="")

import dash_selectors as selectors  # noqa: E402
import magnetdb_analysis as db  # noqa: E402
from pages import assembly_stats as asm  # noqa: E402
from pages import housing_stats as hs  # noqa: E402

_DB_DIR = Path(__file__).resolve().parents[4] / "to_duckdb"
_LATEST_DB = max(
    _DB_DIR.glob("magnetdb-*.duckdb"), key=lambda p: p.stat().st_mtime, default=None
)


def _find_datatable(component):
    """Return the first DataTable in a Dash component tree, or None."""
    if isinstance(component, DataTable):
        return component
    children = getattr(component, "children", None)
    if not isinstance(children, (list, tuple)):
        children = [children]
    for child in children:
        if child is not None and not isinstance(child, str):
            found = _find_datatable(child)
            if found is not None:
                return found
    return None


@pytest.mark.skipif(_LATEST_DB is None, reason="no magnetdb-*.duckdb in to_duckdb/")
def test_year_filter_limits_page_to_selected_year():
    db_path = str(_LATEST_DB)
    out = asm.update_assembly_stats(
        db_path, selectors.ALL, "2025", selectors.ALL, selectors.ALL,
        None, None, None, None,
    )
    fig_per_exp, fig_field_on, table, summary, overview = (
        out[0], out[3], out[6], out[7], out[13]
    )

    # Magnet time per housing matches the housing page's 2025 monthly totals.
    field_on = {}
    for trace in fig_field_on.data:
        field_on[trace.name] = sum(trace.y)
    monthly = hs.load_housing_summary_by_month(2025, db_path).groupby("Housing")["Time (h)"].sum()
    for housing, hours in monthly.items():
        assert field_on.get(housing, 0) == pytest.approx(hours, abs=0.05), housing

    # Every experiment shown is from 2025.
    assert all(
        pd.Timestamp(x).year == 2025 for trace in fig_per_exp.data for x in trace.x
    )

    con = duckdb.connect(db_path, read_only=True)
    n_experiments = con.execute(
        "SELECT count(*) FROM experiments WHERE regexp_extract(name, '^(\\d{4})', 1) = '2025'"
    ).fetchone()[0]
    n_processed = con.execute(
        "SELECT count(*) FROM experiments "
        "WHERE regexp_extract(name, '^(\\d{4})', 1) = '2025' AND status = 'STATS DONE'"
    ).fetchone()[0]
    t0 = con.execute(
        "SELECT t0 FROM overview_records WHERE merged_into IS NULL"
    ).fetchdf()["t0"]
    con.close()
    n_records = int((db.to_display_tz(t0).dt.year == 2025).sum())

    assert len(_find_datatable(table).data) == n_experiments
    assert summary == [f"Processed: {n_processed}"]
    assert len(_find_datatable(overview).data) == n_records


def test_date_pickers_limited_to_selected_year():
    (
        t_min, t_max, t_month, t_start, t_end,
        o_min, o_max, o_month, o_start, o_end,
    ) = asm.limit_date_pickers_to_year(
        "2025", "2024-11-01", "2025-03-01", "2025-02-01", "2026-01-15"
    )

    assert (t_min, t_max, t_month) == ("2025-01-01", "2025-12-31", "2025-01-01")
    assert (o_min, o_max, o_month) == ("2025-01-01", "2025-12-31", "2025-01-01")
    # Out-of-year bounds are cleared, in-year bounds kept.
    assert (t_start, t_end) == (None, dash.no_update)
    assert (o_start, o_end) == (dash.no_update, None)


def test_date_pickers_unlimited_for_all_years():
    result = asm.limit_date_pickers_to_year(
        selectors.ALL, "2024-11-01", None, None, None
    )

    assert result == (
        None, None, None, dash.no_update, dash.no_update,
        None, None, None, dash.no_update, dash.no_update,
    )
