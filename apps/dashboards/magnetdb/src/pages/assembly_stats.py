import dash
import duckdb
import pandas as pd
import plotly.express as px
from dash import Input, Output, State, html
from dash.dash_table import DataTable
from plotly import graph_objects as go

import dash_selectors as selectors
import i18n
import magnetdb_analysis as db
from experiment_links import (
    assembly_link,
    experiment_link,
    overview_record_link,
    signal_stats_links,
)

# --- 1. ENREGISTREMENT ET LAYOUT DASH ---
dash.register_page(
    __name__,
    path="/assembly_stats",
    name="Assemblies",
    order=3,
    title=lambda: i18n._("Assemblies"),
)


J_TO_KWH = 3.6e6
S_TO_H = 3600

EXP_RUN_SCALARS_COLUMNS = [
    "ID",
    "Experiment",
    "Assembly",
    "File",
    "Energy (kWh)",
    "Extracted heat (kWh)",
    "Duration (s)",
    "Magnet Time (s)",
    "Status",
    "Housing",
]


def _warn_exp_run_scalars(reason: str, db_path: str) -> None:
    print(
        f"[assembly_stats] Table 'exp_run_scalars' {reason}.\n"
        "  Populate it by running, for each assembly:\n"
        "    to_duckdb/venv-systempackages/bin/python3 to_duckdb/compute_exp_stats.py "
        f"--db {db_path} --assembly <ASSEMBLY_NAME>"
    )


def _housing_sort_key(df):
    """Extract the numeric housing suffix (e.g. 'M10' -> 10) for natural M1..M10 sorting."""
    return df["Housing"].str.extract(r"(\d+)", expand=False).astype(int)


def _adaptive_time_ticks(span_days):
    """Pick a bar-chart x-axis (dtick, tickformat) pair sized to a date span in days."""
    if span_days <= 21:
        return "D1", "%d %b %Y"
    if span_days <= 120:
        return "D7", "%d %b %Y"
    if span_days <= 730:
        return "M1", "%b %Y"
    return "M3", "%b %Y"


def load_data(db_path=None):
    """Load per-experiment energy stats joined with assembly commissioning dates.

    Parameters
    ----------
    db_path : str, optional
        Path to the DuckDB database. Defaults to :data:`db.DB_PATH`.

    Returns
    -------
    :class:`~pandas.DataFrame`
        One row per experiment, with columns matching
        ``EXP_RUN_SCALARS_COLUMNS`` plus ``Housing``, ``Commissioned`` and
        the file-check columns (:func:`magnetdb_analysis.experiment_check_columns_sql`).
    """
    db_path = db_path or db.DB_PATH
    con = duckdb.connect(db_path, read_only=True)

    tables = (
        con.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main'"
        )
        .df()["table_name"]
        .tolist()
    )

    if "exp_run_scalars" not in tables:
        con.close()
        _warn_exp_run_scalars("does not exist", db_path)
        return pd.DataFrame(columns=EXP_RUN_SCALARS_COLUMNS)

    n_scalars = con.execute("SELECT COUNT(*) FROM exp_run_scalars").fetchone()[0]
    if n_scalars == 0:
        _warn_exp_run_scalars("is empty", db_path)

    df = con.execute(f"""
            SELECT
                e.id AS ID, e.name AS Experiment, e.assembly_name AS Assembly, e.file AS File,
                ROUND(MAX(CASE WHEN s.channel = 'energy_j' THEN s.value END) / {J_TO_KWH}, 7) AS "Energy (kWh)",
                ROUND(MAX(CASE WHEN s.channel = 'heat_extracted_j' THEN s.value END) / {J_TO_KWH}, 2) AS "Extracted heat (kWh)",
                ROUND(MAX(CASE WHEN s.channel = 'duration_s' THEN s.value END), 2) AS "Duration (s)",
                ROUND(MAX(CASE WHEN s.channel = 'duration_field_on_s' THEN s.value END), 2) AS "Magnet Time (s)",
            e.status AS Status,
            st.commissioned_at AS Commissioned,
            {db.experiment_check_columns_sql(con, aggregate=True)}
            FROM experiments AS e
            LEFT JOIN exp_run_scalars AS s ON e.id = s.experiment_id
            LEFT JOIN assemblies AS st ON e.assembly_name = st.name
            GROUP BY e.id, e.name, e.assembly_name, e.file, e.status, st.commissioned_at
            ORDER BY e.assembly_name, e.name
        """).fetchdf()

    df["Experiment"] = pd.to_datetime(df["Experiment"])
    df["Housing"] = df["Assembly"].str.extract(r"^(M\d+)")
    df = (
        df.assign(_housing_n=_housing_sort_key(df))
        .pipe(db.sort_by_file_timestamp, group_columns=["_housing_n", "Assembly"], file_column="File")
        .drop(columns="_housing_n")
    )

    con.close()

    return df


def load_overview_records(db_path=None):
    """Load all overview_records rows, joined with their assembly and housing.

    Parameters
    ----------
    db_path : str, optional
        Path to the DuckDB database. Defaults to :data:`db.DB_PATH`.

    Returns
    -------
    :class:`~pandas.DataFrame`
        One row per overview record, with ``Overview Record``, ``Assembly``,
        ``Housing``, ``Mode``, ``t0``, and ``Stats`` columns, most recent
        ``t0`` first (NULLs last).
    """
    db_path = db_path or db.DB_PATH
    con = duckdb.connect(db_path, read_only=True)

    df = con.execute("""
            SELECT
                filename AS "Overview Record",
                assembly_name AS Assembly,
                housing AS Housing,
                mode AS Mode,
                t0,
                array_to_string(COALESCE(sources_signal_stats, []), ', ') AS "Signal stats"
            FROM overview_records
            WHERE merged_into IS NULL
            ORDER BY t0 DESC NULLS LAST, filename
        """).fetchdf()

    con.close()

    return df


def load_field_bin_stats(experiment_ids, db_path=None):
    """Load per-assembly magnetic-field-bin time distribution for a set of experiments.

    Parameters
    ----------
    experiment_ids : sequence of int
        ``experiments.id`` values to include (already filtered by the
        page's Housing/Year/Assembly selection).
    db_path : str, optional
        Path to the DuckDB database. Defaults to :data:`db.DB_PATH`.

    Returns
    -------
    :class:`~pandas.DataFrame`
        One row per ``(Assembly, field_bin_low, field_bin_high)``, with
        ``Assembly``, ``field_bin_low``, ``field_bin_high`` [T], and
        ``Time (h)`` (summed ``sum_dt`` / 3600). The ``[0, 0.1)`` "field
        off" bin is excluded, so summing ``Time (h)`` per assembly matches
        its "Magnet Time (h)" (``duration_field_on_s``, threshold 0.1 T).
        Empty if *experiment_ids* is empty or the table doesn't exist.
    """
    empty = pd.DataFrame(
        columns=["Assembly", "field_bin_low", "field_bin_high", "Time (h)"]
    )
    if not experiment_ids:
        return empty

    db_path = db_path or db.DB_PATH
    con = duckdb.connect(db_path, read_only=True)

    tables = (
        con.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main'"
        )
        .df()["table_name"]
        .tolist()
    )
    if "exp_assembly_bin_stats" not in tables:
        con.close()
        return empty

    df = con.execute(
        """
            SELECT
                e.assembly_name AS Assembly,
                s.field_bin_low,
                s.field_bin_high,
                SUM(s.sum_dt) / 3600 AS "Time (h)"
            FROM exp_assembly_bin_stats AS s
            JOIN experiments AS e ON e.id = s.experiment_id
            WHERE s.channel = 'Field' AND s.field_bin_low > 0 AND s.experiment_id = ANY(?)
            GROUP BY e.assembly_name, s.field_bin_low, s.field_bin_high
            ORDER BY e.assembly_name, s.field_bin_low
        """,
        [list(experiment_ids)],
    ).fetchdf()

    con.close()

    return df


_TABLE_MARKDOWN_COLUMNS = {"Experiment", "Assembly"}
_TABLE_NUMERIC_COLUMNS = {
    "Energy (kWh)",
    "Extracted heat (kWh)",
    "Duration (s)",
    "Magnet Time (s)",
}


def table_columns():
    return [
        (
            {"name": c, "id": c, "presentation": "markdown"}
            if c in _TABLE_MARKDOWN_COLUMNS
            else (
                {"name": c, "id": c, "type": "numeric", "format": i18n.localized_number_format()}
                if c in _TABLE_NUMERIC_COLUMNS
                else {"name": c, "id": c}
            )
        )
        for c in EXP_RUN_SCALARS_COLUMNS
        if c not in ("File", "ID")
    ]


def overview_record_columns():
    return [
        (
            {"name": c, "id": c, "presentation": "markdown"}
            if c in ("Overview Record", "Assembly", "Signal stats")
            else {"name": c, "id": c}
        )
        for c in ("Overview Record", "Assembly", "Housing", "Mode", "t0", "Signal stats")
    ]


def _overview_records_section(overview_df, start_date=None, end_date=None):
    """Build the "Overview records" accordion content for a pre-filtered dataframe.

    Parameters
    ----------
    overview_df : :class:`~pandas.DataFrame`
        Rows from :func:`load_overview_records`, already filtered to the
        page's current Housing/Year/Assembly selection.
    start_date, end_date : str, optional
        Inclusive ``t0`` date bounds (``"YYYY-MM-DD"``) from the section's
        date-range picker. No date filtering when both are ``None``.

    Returns
    -------
    :class:`~dash.html.Div` or :class:`dash.dash_table.DataTable`
        A "no records" message if *overview_df* is empty, otherwise a
        `DataTable` of its rows (linked into ``/overview-records``).
    """
    overview_df = selectors.filter_by_date_range(
        overview_df, "t0", start_date, end_date
    )

    if overview_df.empty:
        return html.Div(
            i18n._("No overview records found for the current filters."),
            style={"color": "#888", "fontStyle": "italic"},
        )

    table_df = overview_df.copy()
    table_df["Overview Record"] = table_df.apply(overview_record_link, axis=1)
    table_df["Signal stats"] = table_df.apply(signal_stats_links, axis=1)
    table_df["Assembly"] = table_df.apply(assembly_link, axis=1)
    table_df["t0"] = table_df["t0"].apply(i18n.format_date)

    return DataTable(
        columns=overview_record_columns(),
        data=table_df.to_dict("records"),
        page_size=10,
        sort_action="native",
        style_table={"overflowX": "auto"},
        style_cell={"textAlign": "center", "padding": "6px"},
        style_header={"fontWeight": "bold"},
        style_data_conditional=selectors.missing_date_style("t0"),
    )


def _magnets_section(selected_assembly, db_path):
    """Build the "Magnets" accordion content for the selected assembly.

    Parameters
    ----------
    selected_assembly : str or None
        Assembly name from the page's filter dropdown.
    db_path : str, optional
        Path to the DuckDB database.

    Returns
    -------
    :class:`~dash.html.Div` or :class:`dash.dash_table.DataTable`
        See :func:`dash_selectors.magnets_table_section`.
    """
    return selectors.magnets_table_section(selected_assembly, db_path)


def _build_page_content(
    df,
    scope_assembly_names,
    selected_assembly=None,
    selected_year=None,
    assemblies_meta=None,
    db_path=None,
    table_start_date=None,
    table_end_date=None,
):
    """Build the figures, experiments table, and summary text for a loaded experiments dataframe.

    Parameters
    ----------
    scope_assembly_names : list of str or None
        Assembly names matching the page's current Housing/Year/Status/
        Assembly filters, for :func:`magnetdb_analysis.get_database_summary`.
        ``None`` when unfiltered.
    table_start_date, table_end_date : str, optional
        Inclusive ``Experiment`` date bounds (``"YYYY-MM-DD"``) from the
        Experiments table's date-range picker. Only the returned table rows
        are restricted to this range; figures and summary use the full *df*.
        Table rows are ordered most recent ``Experiment`` first.
    """
    housing_order = sorted(df["Housing"].dropna().unique(), key=lambda h: int(h[1:]))

    fig_per_exp = px.bar(
        df.sort_values("Experiment"),
        x="Experiment",
        y="Energy (kWh)",
        color="Housing",
        color_discrete_map={"M9": "red", "M10": "blue"},
        category_orders={"Housing": housing_order},
        hover_data=["Assembly"],
        title=i18n._("Energy per Experiment"),
    )

    x_range = None
    dtick, tickformat = "M1", "%b %Y"
    bar_width_ms = 1000 * 60 * 60 * 24
    if selected_assembly and selected_assembly != selectors.ALL:
        bar_width_ms *= 0.3
    if (
        selected_assembly
        and selected_assembly != selectors.ALL
        and assemblies_meta is not None
    ):
        match = assemblies_meta.loc[assemblies_meta["Assembly"] == selected_assembly]
        if not match.empty:
            range_start = db.to_display_tz(match["Commissioned"].iloc[0])
            range_end = db.to_display_tz(match["Decommissioned"].iloc[0])
            if pd.isna(range_end):
                range_end = pd.Timestamp.now()
            if selected_year and selected_year != selectors.ALL:
                year = int(selected_year)
                range_start = max(range_start, pd.Timestamp(f"{year}-01-01"))
                range_end = min(range_end, pd.Timestamp(f"{year}-12-31"))
            x_range = [range_start, range_end]
            dtick, tickformat = _adaptive_time_ticks((range_end - range_start).days)

    fig_per_exp.update_xaxes(
        tickformat=tickformat, dtick=dtick, title=i18n._("Experiment Date"), range=x_range
    )

    fig_per_exp.update_traces(width=bar_width_ms)

    energy_by_assembly = df.groupby(["Assembly", "Housing"], as_index=False).agg(
        {"Energy (kWh)": "sum", "Commissioned": "min"}
    )
    energy_by_assembly = energy_by_assembly.sort_values("Commissioned")

    fig_per_assembly = px.bar(
        energy_by_assembly,
        x="Assembly",
        y="Energy (kWh)",
        color="Housing",
        color_discrete_map={"M9": "red", "M10": "blue"},
        category_orders={
            "Assembly": energy_by_assembly["Assembly"].tolist(),
            "Housing": housing_order,
        },
        title=i18n._("Energy per Assembly"),
    )

    field_on_by_assembly = df.groupby(["Assembly", "Housing"], as_index=False).agg(
        {"Magnet Time (s)": "sum", "Commissioned": "min"}
    )
    field_on_by_assembly = field_on_by_assembly.sort_values("Commissioned")
    field_on_by_assembly["Time (h)"] = field_on_by_assembly["Magnet Time (s)"] / S_TO_H

    fig_field_on = px.bar(
        field_on_by_assembly,
        x="Assembly",
        y="Time (h)",
        color="Housing",
        color_discrete_map={"M9": "red", "M10": "blue"},
        category_orders={
            "Assembly": field_on_by_assembly["Assembly"].tolist(),
            "Housing": housing_order,
        },
        title=i18n._("Magnet Time per Assembly (h)"),
    )

    field_bin_df = load_field_bin_stats(df["ID"].tolist(), db_path)
    if field_bin_df.empty:
        fig_field_bins = go.Figure()
    else:
        field_bin_df["Field bin"] = [
            f"{low:g}-{high:g} T"
            for low, high in zip(
                field_bin_df["field_bin_low"], field_bin_df["field_bin_high"]
            )
        ]
        bin_order = (
            field_bin_df[["field_bin_low", "Field bin"]]
            .drop_duplicates()
            .sort_values("field_bin_low")["Field bin"]
            .tolist()
        )
        bin_colors = px.colors.sample_colorscale(
            "Viridis", [i / max(len(bin_order) - 1, 1) for i in range(len(bin_order))]
        )
        field_bin_df["Percent"] = (
            field_bin_df["Time (h)"]
            / field_bin_df.groupby("Assembly")["Time (h)"].transform("sum")
            * 100
        )

        fig_field_bins = px.bar(
            field_bin_df,
            x="Assembly",
            y="Time (h)",
            color="Field bin",
            category_orders={
                "Assembly": field_on_by_assembly["Assembly"].tolist(),
                "Field bin": bin_order,
            },
            color_discrete_sequence=bin_colors,
            custom_data=["Percent"],
            title=i18n._("Magnet Time per Assembly by Field Bin (h)"),
        )
        fig_field_bins.update_traces(
            hovertemplate=(
                "%{fullData.name}<br>%{x}<br>"
                f"%{{y:.1f}} {i18n._('h')} "
                f"(%{{customdata[0]:.1f}}% {i18n._('of assembly total')})<extra></extra>"
            )
        )

    table_source_df = selectors.filter_by_date_range(
        df, "Experiment", table_start_date, table_end_date
    ).sort_values("Experiment", ascending=False, kind="stable")
    table_df = table_source_df.drop(columns=["File"])
    table_df["Experiment"] = table_source_df.apply(experiment_link, axis=1)
    table_df["Assembly"] = table_source_df.apply(assembly_link, axis=1)
    table = selectors.experiment_table(
        table_df,
        table_columns(),
        db.get_file_tags(db_path),
        page_size=20,
        extra_style=selectors.missing_date_style("Experiment"),
    )

    summary = [i18n._("Processed: {n}").format(n=(df["Status"] == "STATS DONE").sum())]

    return (
        fig_per_exp,
        fig_per_assembly,
        fig_field_on,
        fig_field_bins,
        table,
        summary,
    )


def layout(assembly=None, **kwargs):
    return html.Div(
        [
            html.H1(i18n._("Assembly Dashboard")),
            html.Div(
                [
                    selectors.aggregate_filter(
                        "assembly-stats-housing-filter",
                        i18n._("Housing"),
                        options=db.get_housings(),
                        style={"width": "250px"},
                    ),
                    selectors.aggregate_filter(
                        "assembly-stats-year-filter",
                        i18n._("Year"),
                        style={"width": "150px"},
                    ),
                    selectors.aggregate_filter(
                        "assembly-stats-status-filter",
                        i18n._("Status"),
                        style={"width": "250px"},
                    ),
                    selectors.aggregate_filter(
                        "assembly-stats-assembly-filter",
                        i18n._("Assembly"),
                        style={"width": "400px"},
                        value=assembly,
                    ),
                ],
                style={"display": "flex", "gap": "30px", "marginBottom": "15px"},
            ),
            html.Div(
                id="assembly-stats-missing-banner",
                style={"color": "#a94442", "fontWeight": "bold"},
            ),
            html.Div(id="assembly-stats-summary"),
            html.Br(),
            selectors.graph(id="fig-per-exp"),
            html.Br(),
            selectors.graph(id="fig-per-assembly"),
            html.Br(),
            selectors.graph(id="fig-field-on"),
            html.Br(),
            selectors.graph(id="fig-field-bins"),
            html.Br(),
            html.Details(
                [
                    html.Summary(
                        f"🧲 {i18n._('Magnets')}",
                        style={"fontWeight": "bold", "cursor": "pointer"},
                    ),
                    html.Div(id="assembly-stats-magnets", style={"padding": "10px"}),
                ],
                open=False,
                style={
                    "border": "1px solid #ddd",
                    "borderRadius": "8px",
                    "marginBottom": "20px",
                },
            ),
            html.Br(),
            html.Details(
                [
                    html.Summary(
                        f"📁 {i18n._('Overview records')}",
                        style={"fontWeight": "bold", "cursor": "pointer"},
                    ),
                    html.Div(
                        [
                            selectors.date_range_filter(
                                "assembly-stats-overview-date-filter",
                                i18n._("Filter by record date (t0)"),
                                style={"marginBottom": "10px"},
                            ),
                            html.Div(id="assembly-stats-overview-records"),
                        ],
                        style={"padding": "10px"},
                    ),
                ],
                open=False,
                style={
                    "border": "1px solid #ddd",
                    "borderRadius": "8px",
                    "marginBottom": "20px",
                },
            ),
            html.Br(),
            html.Details(
                [
                    html.Summary(
                        f"📊 {i18n._('Experiments table')}",
                        style={"fontWeight": "bold", "cursor": "pointer"},
                    ),
                    html.Div(
                        [
                            selectors.date_range_filter(
                                "assembly-stats-table-date-filter",
                                i18n._("Filter by experiment date"),
                                style={"marginBottom": "10px"},
                            ),
                            # legend + table (selectors.experiment_table), filled by the callback
                            html.Div(id="assembly-stats-table"),
                        ],
                        style={"padding": "10px"},
                    ),
                ],
                open=True,
                style={
                    "border": "1px solid #ddd",
                    "borderRadius": "8px",
                    "marginBottom": "20px",
                },
            ),
        ],
        style={"padding": "20px"},
    )


@dash.callback(
    Output("fig-per-exp", "figure"),
    Output("fig-per-assembly", "figure"),
    Output("fig-per-assembly", "style"),
    Output("fig-field-on", "figure"),
    Output("fig-field-on", "style"),
    Output("fig-field-bins", "figure"),
    Output("assembly-stats-table", "children"),
    Output("assembly-stats-summary", "children"),
    Output("assembly-stats-assembly-filter", "options"),
    Output("assembly-stats-housing-filter", "options"),
    Output("assembly-stats-year-filter", "options"),
    Output("assembly-stats-status-filter", "options"),
    Output("assembly-stats-missing-banner", "children"),
    Output("assembly-stats-overview-records", "children"),
    Output("assembly-stats-magnets", "children"),
    Input("dd-database", "value"),
    Input("assembly-stats-housing-filter", "value"),
    Input("assembly-stats-year-filter", "value"),
    Input("assembly-stats-assembly-filter", "value"),
    Input("assembly-stats-status-filter", "value"),
    Input("assembly-stats-table-date-filter", "start_date"),
    Input("assembly-stats-table-date-filter", "end_date"),
    Input("assembly-stats-overview-date-filter", "start_date"),
    Input("assembly-stats-overview-date-filter", "end_date"),
)
def update_assembly_stats(
    selected_db,
    selected_housing,
    selected_year,
    selected_assembly,
    selected_status,
    table_start_date,
    table_end_date,
    overview_start_date,
    overview_end_date,
):
    if not selected_db:
        return (
            go.Figure(),
            go.Figure(),
            {},
            go.Figure(),
            {},
            go.Figure(),
            [],
            [],
            [],
            [],
            [],
            [],
            "",
            "",
            "",
        )

    df = load_data(selected_db)
    all_assemblies = selectors.newest_first(db.get_all_assemblies(selected_db))
    assemblies_meta = db.load_assemblies_meta(selected_db)

    assemblies_in_year = None
    if selected_year and selected_year != selectors.ALL:
        assemblies_in_year = db.assemblies_active_in_year(
            assemblies_meta, int(selected_year)
        )

    year_options = selectors.year_options(db.assemblies_year_range(assemblies_meta))

    status_options = [selectors.ALL] + db.get_distinct_statuses("assemblies")
    assemblies_with_status = (
        db.get_names_with_status("assemblies", selected_status, selected_db)
        if selected_status and selected_status != selectors.ALL
        else None
    )

    assembly_options = [selectors.ALL] + [
        a
        for a in all_assemblies
        if (
            not selected_housing
            or selected_housing == selectors.ALL
            or a.startswith(f"{selected_housing}_")
        )
        and (assemblies_in_year is None or a in assemblies_in_year)
        and (assemblies_with_status is None or a in assemblies_with_status)
    ]
    housing_options = [selectors.ALL] + db.get_housings(selected_db)
    assembly_selected = bool(selected_assembly) and selected_assembly != selectors.ALL
    in_scope_assemblies = (
        [selected_assembly] if assembly_selected else assembly_options[1:]
    )
    missing_banner = (
        "" if not df.empty else i18n._("No experiment data found for this database.")
    )

    plot_df = df
    if selected_housing and selected_housing != selectors.ALL:
        plot_df = plot_df[plot_df["Housing"] == selected_housing]
    if assemblies_in_year is not None:
        plot_df = plot_df[plot_df["Assembly"].isin(assemblies_in_year)]
        plot_df = plot_df[plot_df["Experiment"].dt.year == int(selected_year)]
    if assemblies_with_status is not None:
        plot_df = plot_df[plot_df["Assembly"].isin(assemblies_with_status)]
    if selected_assembly != selectors.ALL:
        plot_df = plot_df[plot_df["Assembly"] == selected_assembly]
    fig_per_assembly_style = (
        {"display": "none"} if selected_assembly != selectors.ALL else {}
    )
    fig_field_on_style = {}

    overview_plot_df = load_overview_records(selected_db)
    if selected_housing and selected_housing != selectors.ALL:
        overview_plot_df = overview_plot_df[
            overview_plot_df["Housing"] == selected_housing
        ]
    if assemblies_in_year is not None:
        overview_plot_df = overview_plot_df[
            overview_plot_df["Assembly"].isin(assemblies_in_year)
        ]
        overview_plot_df = overview_plot_df[
            db.to_display_tz(overview_plot_df["t0"]).dt.year == int(selected_year)
        ]
    if assemblies_with_status is not None:
        overview_plot_df = overview_plot_df[
            overview_plot_df["Assembly"].isin(assemblies_with_status)
        ]
    if selected_assembly != selectors.ALL:
        overview_plot_df = overview_plot_df[
            overview_plot_df["Assembly"] == selected_assembly
        ]

    filters_active = (
        (selected_housing and selected_housing != selectors.ALL)
        or (selected_year and selected_year != selectors.ALL)
        or assembly_selected
        or (selected_status and selected_status != selectors.ALL)
    )
    scope_assembly_names = in_scope_assemblies if filters_active else None

    (
        fig_per_exp,
        fig_per_assembly,
        fig_field_on,
        fig_field_bins,
        experiments_table,
        summary,
    ) = _build_page_content(
        plot_df,
        scope_assembly_names,
        selected_assembly,
        selected_year,
        assemblies_meta,
        selected_db,
        table_start_date,
        table_end_date,
    )
    overview_records_section = _overview_records_section(
        overview_plot_df, overview_start_date, overview_end_date
    )
    magnets_section = _magnets_section(selected_assembly, selected_db)
    return (
        fig_per_exp,
        fig_per_assembly,
        fig_per_assembly_style,
        fig_field_on,
        fig_field_on_style,
        fig_field_bins,
        experiments_table,
        summary,
        assembly_options,
        housing_options,
        year_options,
        status_options,
        missing_banner,
        overview_records_section,
        magnets_section,
    )


@dash.callback(
    Output("assembly-stats-table-date-filter", "min_date_allowed"),
    Output("assembly-stats-table-date-filter", "max_date_allowed"),
    Output("assembly-stats-table-date-filter", "initial_visible_month"),
    Output("assembly-stats-table-date-filter", "start_date"),
    Output("assembly-stats-table-date-filter", "end_date"),
    Output("assembly-stats-overview-date-filter", "min_date_allowed"),
    Output("assembly-stats-overview-date-filter", "max_date_allowed"),
    Output("assembly-stats-overview-date-filter", "initial_visible_month"),
    Output("assembly-stats-overview-date-filter", "start_date"),
    Output("assembly-stats-overview-date-filter", "end_date"),
    Input("assembly-stats-year-filter", "value"),
    State("assembly-stats-table-date-filter", "start_date"),
    State("assembly-stats-table-date-filter", "end_date"),
    State("assembly-stats-overview-date-filter", "start_date"),
    State("assembly-stats-overview-date-filter", "end_date"),
)
def limit_date_pickers_to_year(
    selected_year, table_start, table_end, overview_start, overview_end
):
    """Limit both table date pickers to the selected year.

    Parameters
    ----------
    selected_year : str or None
        Value of the Year filter; :data:`dash_selectors.ALL` or ``None``
        means no limit.
    table_start, table_end : str or None
        Current Experiments-table picker bounds (``"YYYY-MM-DD"``).
    overview_start, overview_end : str or None
        Current Overview-records picker bounds (``"YYYY-MM-DD"``).

    Returns
    -------
    tuple
        For the Experiments-table picker then the Overview-records picker:
        ``min_date_allowed``, ``max_date_allowed``, ``initial_visible_month``,
        ``start_date``, ``end_date``. With a year selected, selectable dates
        are that year's 1 January to 31 December, the calendar opens on
        January, and a picked date outside that year is cleared (in-year
        dates are left unchanged). With no year, all limits are removed.
    """
    if not selected_year or selected_year == selectors.ALL:
        no_limit = (None, None, None, dash.no_update, dash.no_update)
        return no_limit * 2

    first, last = f"{selected_year}-01-01", f"{selected_year}-12-31"

    def _keep_if_in_year(date):
        return dash.no_update if not date or first <= date[:10] <= last else None

    return (
        first,
        last,
        first,
        _keep_if_in_year(table_start),
        _keep_if_in_year(table_end),
        first,
        last,
        first,
        _keep_if_in_year(overview_start),
        _keep_if_in_year(overview_end),
    )


@dash.callback(
    Output("assembly-stats-housing-filter", "value"),
    Input("assembly-stats-assembly-filter", "value"),
)
def sync_housing_from_assembly(selected_assembly):
    if not selected_assembly or selected_assembly == selectors.ALL:
        return dash.no_update
    return selected_assembly.split("_")[0]
