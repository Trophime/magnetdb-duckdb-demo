import dash
import pandas as pd
from dash import (
    ALL,
    Input,
    Output,
    ctx,
    dcc,
    html,
)

import dash_selectors as selectors
import i18n
import magnetdb_analysis as db
import style_editor
import viewer_common as viewer

dash.register_page(
    __name__,
    path="/stats_viewer",
    name="Signal Stats viewer",
    order=9,
    title=lambda: i18n._("Signal Stats viewer"),
)


# See file_viewer.py for the rationale behind seeding `fv-file`-style dropdowns
# with their query-string value (assembly/file here) instead of waiting for
# the options-loading callbacks.
def layout(assembly=None, file=None, **kwargs):
    return html.Div(
        [
            dcc.Store(id="sv-pending-auto-plot", data=["Field", "Champ_magn"]),
            html.Div(
                [
                    html.H2(
                        i18n._("Signal Stats Viewer"),
                        style={"marginTop": "0px", "marginBottom": "20px"},
                    ),
                    html.Hr(),
                    html.Div(
                        [
                            selectors.aggregate_filter(
                                "sv-housing-filter",
                                i18n._("Housing"),
                                style={"width": "200px"},
                            ),
                            selectors.aggregate_filter(
                                "sv-year-filter", i18n._("Year"), style={"width": "150px"}
                            ),
                            selectors.aggregate_filter(
                                "sv-status-filter",
                                i18n._("Status"),
                                style={"width": "200px"},
                            ),
                        ],
                        style={
                            "display": "flex",
                            "gap": "30px",
                            "marginBottom": "15px",
                        },
                    ),
                    selectors.cascading_selector(
                        "sv-assembly", i18n._("Assembly"), 1, value=assembly
                    ),
                    html.Br(),
                    html.Div(id="sv-magnets-table", style={"marginBottom": "10px"}),
                    html.Br(),
                    html.Label(
                        i18n._("2. Choose a Signal Stats File:"),
                        style={"fontWeight": "bold"},
                    ),
                    dcc.Dropdown(
                        id="sv-file",
                        options=[file] if file else [],
                        value=file,
                        placeholder=i18n._("Choose a Signal Stats file..."),
                    ),
                    html.Br(),
                    html.Div(id="sv-file-stats", style={"marginBottom": "10px"}),
                    html.Br(),
                    html.Label(
                        i18n._("3. Choose X-axis :"),
                        style={"fontWeight": "bold", "color": "#007bff"},
                    ),
                    dcc.Dropdown(
                        id="sv-x-axis",
                        options=[
                            {"label": i18n._("Real Time (timestamp)"), "value": "timestamp"},
                            {"label": i18n._("Elapsed Time (t)"), "value": "t"},
                        ],
                        value="timestamp",
                        clearable=False,
                    ),
                    html.Br(),
                    html.Label(i18n._("4. Choose Sensors :"), style={"fontWeight": "bold"}),
                    selectors.loading_region(
                        html.Div(
                            id="sv-sensors-selectors-container",
                            children=[],
                            style={"marginTop": "10px"},
                        ),
                        target_components={"sv-sensors-selectors-container": "children"},
                    ),
                    style_editor.modal_component("sv"),
                    style_editor.download_store("sv"),
                    html.Br(),
                    html.Label(i18n._("5. Cursor sync:"), style={"fontWeight": "bold"}),
                    html.Div(
                        [
                            dcc.Checklist(
                                id="sv-sync-cursor-toggle",
                                options=[
                                    {
                                        "label": i18n._(" Sync cursor across graphs"),
                                        "value": "sync",
                                    }
                                ],
                                value=["sync"],
                                style={
                                    "display": "inline-block",
                                    "marginRight": "15px",
                                },
                            ),
                            html.Button(
                                i18n._("Clear cursors"), id="sv-clear-cursors-btn", n_clicks=0
                            ),
                        ],
                        style={"marginTop": "4px"},
                    ),
                    html.Br(),
                    html.Label(
                        i18n._("6. Downsampling Method:"), style={"fontWeight": "bold"}
                    ),
                    dcc.Dropdown(
                        id="sv-downsampling",
                        options=["raw data", "LTTB", "minmax", "M4", "naive"],
                        value="LTTB",
                        clearable=False,
                    ),
                ],
                style={
                    "padding": "20px",
                    "backgroundColor": "#f8f9fa",
                    "minHeight": "100vh",
                },
            ),
        ]
    )


viewer.register_assembly_filters(
    housing_id="sv-housing-filter",
    year_id="sv-year-filter",
    status_id="sv-status-filter",
    assembly_id="sv-assembly",
    magnets_table_id="sv-magnets-table",
)


@dash.callback(
    Output("sv-file", "options"),
    Input("sv-assembly", "value"),
    Input("dd-database", "value"),
)
def update_file_dropdown(selected_assembly, selected_db):
    if not selected_assembly:
        return []

    files = selectors.newest_first(db.get_stats_files_for_assembly(selected_assembly, selected_db))
    return [{"label": f, "value": f} for f in files]


@dash.callback(
    Output("sv-file-stats", "children"),
    Input("sv-file", "value"),
    Input("sv-assembly", "value"),
    Input("sv-x-axis", "value"),
    Input({"type": "sv-dynamic-graph", "index": ALL}, "relayoutData"),
    Input("dd-database", "value"),
)
def update_file_stats(selected_file, selected_assembly, x_mode, all_relayout_data, selected_db):
    # Stats files have no Field/Champ_magn or power channel: the banner shows
    # the duration and links to the overview record(s) listing the file,
    # whose own banner has the field, energy and source statistics.
    empty = selectors.file_stats_banner(None, None)
    if not selected_file or not selected_assembly:
        return empty

    housing = selected_assembly.split("_")[0]
    mrun = db.load_mrun_object(selected_file, housing)
    if mrun is None:
        return empty

    # Same zoom-range extraction as update_outputs: any currently zoomed/panned
    # graph narrows the summary to that time window; switching file/assembly/
    # x-axis always resets to the full file.
    triggered_id = ctx.triggered_id
    x_range = None
    if triggered_id not in ("sv-file", "sv-assembly", "sv-x-axis"):
        x_range = viewer.first_zoom_range(all_relayout_data)

    if x_range is not None:
        if x_mode == "timestamp":
            duration = (pd.Timestamp(x_range[1]) - pd.Timestamp(x_range[0])).total_seconds()
        else:
            duration = float(x_range[1]) - float(x_range[0])
    else:
        duration = mrun.MagnetData.getDuration()

    records = db.get_overview_records_for_signal_stats(
        selected_assembly, selected_file, selected_db
    )
    return selectors.file_stats_banner(
        duration,
        None,
        assembly_name=selected_assembly,
        zoomed=x_range is not None,
        overview_records=records,
    )


viewer.register_zoom_cursor(
    graph_type="sv-dynamic-graph",
    toggle_id="sv-sync-cursor-toggle",
    clear_id="sv-clear-cursors-btn",
    x_axis_id="sv-x-axis",
)
viewer.register_sensor_callbacks("sv", supervision=False)
