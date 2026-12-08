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
import magnetdb_plot as plot
import style_editor
import viewer_common as viewer

dash.register_page(
    __name__,
    path="/operational_viewer",
    name="Overview/Archive viewer",
    order=10,
    title=lambda: i18n._("Overview/Archive viewer"),
)

# operationaldata.type values this page lists.
OPERATIONAL_TYPES = ["Overview", "Archive"]


# See file_viewer.py for the rationale behind seeding `fv-file`-style dropdowns
# with their query-string value (assembly/file here) instead of waiting for
# the options-loading callbacks.
def layout(assembly=None, file=None, **kwargs):
    return html.Div(
        [
            dcc.Store(id="opv-pending-auto-plot", data=["Field", "Champ_magn"]),
            html.Div(
                [
                    html.H2(
                        i18n._("Overview/Archive Viewer"),
                        style={"marginTop": "0px", "marginBottom": "20px"},
                    ),
                    html.Hr(),
                    html.Div(
                        [
                            selectors.aggregate_filter(
                                "opv-housing-filter",
                                i18n._("Housing"),
                                style={"width": "200px"},
                            ),
                            selectors.aggregate_filter(
                                "opv-year-filter", i18n._("Year"), style={"width": "150px"}
                            ),
                            selectors.aggregate_filter(
                                "opv-status-filter",
                                i18n._("Status"),
                                style={"width": "200px"},
                            ),
                            html.Div(
                                [
                                    html.Label(i18n._("Type")),
                                    dcc.Checklist(
                                        id="opv-type-filter",
                                        options=OPERATIONAL_TYPES,
                                        value=OPERATIONAL_TYPES,
                                        inline=True,
                                        inputStyle={"marginRight": "4px"},
                                        labelStyle={"marginRight": "15px"},
                                    ),
                                ]
                            ),
                        ],
                        style={
                            "display": "flex",
                            "gap": "30px",
                            "marginBottom": "15px",
                        },
                    ),
                    selectors.cascading_selector(
                        "opv-assembly", i18n._("Assembly"), 1, value=assembly
                    ),
                    html.Br(),
                    html.Div(id="opv-magnets-table", style={"marginBottom": "10px"}),
                    html.Br(),
                    html.Label(
                        i18n._("2. Choose an Overview/Archive File:"),
                        style={"fontWeight": "bold"},
                    ),
                    dcc.Dropdown(
                        id="opv-file",
                        options=[file] if file else [],
                        value=file,
                        placeholder=i18n._("Choose an Overview/Archive file..."),
                    ),
                    html.Br(),
                    html.Div(id="opv-file-stats", style={"marginBottom": "10px"}),
                    selectors.graph(
                        id="opv-field-histogram",
                        figure=plot.field_histogram_figure(None),
                        style={"height": "250px"},
                    ),
                    html.Br(),
                    html.Label(
                        i18n._("3. Choose X-axis :"),
                        style={"fontWeight": "bold", "color": "#007bff"},
                    ),
                    dcc.Dropdown(
                        id="opv-x-axis",
                        options=[
                            {"label": i18n._("Real Time (timestamp)"), "value": "timestamp"},
                            {"label": i18n._("Elapsed Time (t)"), "value": "t"},
                        ],
                        value="timestamp",
                        clearable=False,
                    ),
                    html.Br(),
                    html.Label(i18n._("4. Choose Sensors :"), style={"fontWeight": "bold"}),
                    # C'est ce conteneur unique qui contiendra tout (Groupes + Checklist + Graphiques associés)
                    selectors.loading_region(
                        html.Div(
                            id="opv-sensors-selectors-container",
                            children=[],
                            style={"marginTop": "10px"},
                        ),
                        target_components={"opv-sensors-selectors-container": "children"},
                    ),
                    style_editor.modal_component("opv"),
                    style_editor.download_store("opv"),
                    html.Br(),
                    html.Label(i18n._("5. Cursor sync:"), style={"fontWeight": "bold"}),
                    html.Div(
                        [
                            dcc.Checklist(
                                id="opv-sync-cursor-toggle",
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
                                i18n._("Clear cursors"), id="opv-clear-cursors-btn", n_clicks=0
                            ),
                        ],
                        style={"marginTop": "4px"},
                    ),
                    html.Br(),
                    html.Label(
                        i18n._("6. Downsampling Method:"), style={"fontWeight": "bold"}
                    ),
                    dcc.Dropdown(
                        id="opv-downsampling",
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
    housing_id="opv-housing-filter",
    year_id="opv-year-filter",
    status_id="opv-status-filter",
    assembly_id="opv-assembly",
    magnets_table_id="opv-magnets-table",
)


@dash.callback(
    Output("opv-file", "options"),
    Input("opv-assembly", "value"),
    Input("opv-type-filter", "value"),
    Input("dd-database", "value"),
)
def update_file_dropdown(selected_assembly, selected_types, selected_db):
    if not selected_assembly:
        return []

    files = selectors.newest_first(
        db.get_operational_files_for_assembly(
            selected_assembly, selected_types, selected_db
        )
    )
    return [{"label": f, "value": f} for f in files]


@dash.callback(
    Output("opv-file-stats", "children"),
    Output("opv-field-histogram", "figure"),
    Input("opv-file", "value"),
    Input("opv-assembly", "value"),
    Input("opv-x-axis", "value"),
    Input({"type": "opv-dynamic-graph", "index": ALL}, "relayoutData"),
)
def update_file_stats(selected_file, selected_assembly, x_mode, all_relayout_data):
    empty = selectors.file_stats_banner(None, None), plot.field_histogram_figure(None)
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
    if triggered_id not in ("opv-file", "opv-assembly", "opv-x-axis"):
        x_range = viewer.first_zoom_range(all_relayout_data)

    analysis_range = viewer.to_utc_range(x_range, x_mode)

    if x_range is not None:
        if x_mode == "timestamp":
            duration = (pd.Timestamp(x_range[1]) - pd.Timestamp(x_range[0])).total_seconds()
        else:
            duration = float(x_range[1]) - float(x_range[0])
    else:
        duration = mrun.MagnetData.getDuration()

    field_stats = db.get_field_column_stats([mrun], x_range=analysis_range, x_col=x_mode)
    energy_stats = db.get_energy_stats([mrun], x_range=analysis_range, x_col=x_mode)

    banner = selectors.file_stats_banner(
        duration, field_stats, energy_stats=energy_stats, zoomed=x_range is not None
    )
    return banner, plot.field_histogram_figure(field_stats)


viewer.register_zoom_cursor(
    graph_type="opv-dynamic-graph",
    toggle_id="opv-sync-cursor-toggle",
    clear_id="opv-clear-cursors-btn",
    x_axis_id="opv-x-axis",
)
viewer.register_sensor_callbacks("opv")
