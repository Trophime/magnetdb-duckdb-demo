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
    path="/file_viewer",
    name="File viewer",
    order=6,
    title=lambda: i18n._("File viewer"),
)


# `assembly`/`file` are populated by Dash Pages from the URL's query string (e.g. the
# links generated on the "Assembly stats" page: /file_viewer?assembly=...&file=...), so the
# dropdowns get their initial value at first render instead of via a callback
# racing against the (async) options-loading callbacks below. Seeding `options`
# with the value itself guarantees the label is shown immediately, rather than
# a blank/placeholder box until the real option list (loaded from DuckDB by the
# callbacks further down) happens to include a matching entry.
def layout(assembly=None, file=None, **kwargs):
    return html.Div(
        [
            dcc.Store(id="fv-pending-auto-plot", data=["Field", "Champ_magn"]),
            html.Div(
                [
                    html.H2(
                        i18n._("Pupitre Dashboard"),
                        style={"marginTop": "0px", "marginBottom": "20px"},
                    ),
                    html.Hr(),
                    html.Div(
                        [
                            selectors.aggregate_filter(
                                "fv-housing-filter",
                                i18n._("Housing"),
                                style={"width": "200px"},
                            ),
                            selectors.aggregate_filter(
                                "fv-year-filter", i18n._("Year"), style={"width": "150px"}
                            ),
                            selectors.aggregate_filter(
                                "fv-status-filter",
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
                        "fv-assembly", i18n._("Assembly"), 1, value=assembly
                    ),
                    html.Br(),
                    html.Div(id="fv-magnets-table", style={"marginBottom": "10px"}),
                    html.Br(),
                    html.Label(i18n._("2. Choose File :"), style={"fontWeight": "bold"}),
                    dcc.Dropdown(
                        id="fv-file",
                        options=[file] if file else [],
                        value=file,
                        placeholder=i18n._("Choose a file..."),
                    ),
                    html.Div(id="fv-file-checks"),
                    html.Br(),
                    html.Div(id="fv-file-stats", style={"marginBottom": "10px"}),
                    selectors.graph(
                        id="fv-field-histogram",
                        figure=plot.field_histogram_figure(None),
                        style={"height": "250px"},
                    ),
                    html.Br(),
                    html.Label(
                        i18n._("3. Choose X-axis :"),
                        style={"fontWeight": "bold", "color": "#007bff"},
                    ),
                    dcc.Dropdown(
                        id="fv-x-axis",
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
                            id="fv-sensors-selectors-container",
                            children=[],
                            style={"marginTop": "10px"},
                        ),
                        target_components={"fv-sensors-selectors-container": "children"},
                    ),
                    style_editor.modal_component("fv"),
                    style_editor.download_store("fv"),
                    html.Br(),
                    html.Label(i18n._("5. Cursor sync:"), style={"fontWeight": "bold"}),
                    html.Div(
                        [
                            dcc.Checklist(
                                id="fv-sync-cursor-toggle",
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
                                i18n._("Clear cursors"), id="fv-clear-cursors-btn", n_clicks=0
                            ),
                        ],
                        style={"marginTop": "4px"},
                    ),
                    html.Br(),
                    html.Label(
                        i18n._("6. Downsampling Method:"), style={"fontWeight": "bold"}
                    ),
                    dcc.Dropdown(
                        id="fv-downsampling",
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
    housing_id="fv-housing-filter",
    year_id="fv-year-filter",
    status_id="fv-status-filter",
    assembly_id="fv-assembly",
    magnets_table_id="fv-magnets-table",
)


# CALLBACK 1 : Met à jour la liste des fichiers en fonction du Assembly
@dash.callback(
    Output("fv-file", "options"),
    Input("fv-assembly", "value"),
    Input("dd-database", "value"),
)
def update_file_dropdown(selected_assembly, selected_db):
    if not selected_assembly:
        return []

    magnet_types = db.get_magnet_types_for_assembly(selected_assembly, selected_db)
    print(
        f"[file_viewer.py] selected_assembly={selected_assembly!r} magnet_types={magnet_types}"
    )

    files = selectors.newest_first(
        db.get_files_for_assembly(selected_assembly, "experiments", selected_db)
    )
    # coloured like the file's row in the experiment tables (file quality, tags)
    checks = db.get_file_checks_for_assembly(selected_assembly, selected_db)
    return [selectors.file_option(f, checks.get(f)) for f in files]


@dash.callback(
    Output("fv-file-checks", "children"),
    Input("fv-file", "value"),
    Input("fv-assembly", "value"),
    Input("dd-database", "value"),
)
def update_file_checks_note(selected_file, selected_assembly, selected_db):
    """Show the selected file's integrity, tags and failed checks (see :func:`dash_selectors.file_check_note`)."""
    if not selected_file or not selected_assembly:
        return ""
    checks = db.get_file_checks_for_assembly(selected_assembly, selected_db)
    return selectors.file_check_note(checks.get(selected_file))


@dash.callback(
    Output("fv-file-stats", "children"),
    Output("fv-field-histogram", "figure"),
    Input("fv-file", "value"),
    Input("fv-assembly", "value"),
    Input("fv-x-axis", "value"),
    Input({"type": "fv-dynamic-graph", "index": ALL}, "relayoutData"),
    Input("dd-database", "value"),
)
def update_file_stats(selected_file, selected_assembly, x_mode, all_relayout_data, selected_db):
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
    if triggered_id not in ("fv-file", "fv-assembly", "fv-x-axis"):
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
    # SupraField / TotalField of this pupitre file (M8 Hybrid)
    pupitre_field_stats = db.get_pupitre_field_stats([mrun], x_range=analysis_range, x_col=x_mode)

    # Hybrid sources of the overview record holding this file: shown when
    # there are any, or as "none" for an assembly with a supra magnet.
    hybrid_files = db.get_hybrid_sources_for_pupitre(housing, selected_file, selected_db)
    if not (hybrid_files and any(hybrid_files.values())) and db.assembly_has_supra(
        selected_assembly, selected_db
    ):
        hybrid_files = {}
    elif hybrid_files is not None and not any(hybrid_files.values()):
        hybrid_files = None

    banner = selectors.file_stats_banner(
        duration,
        field_stats,
        energy_stats=energy_stats,
        zoomed=x_range is not None,
        hybrid_files=hybrid_files,
        extra_field_stats=pupitre_field_stats,
    )
    return banner, plot.field_histogram_figure(field_stats)


viewer.register_zoom_cursor(
    graph_type="fv-dynamic-graph",
    toggle_id="fv-sync-cursor-toggle",
    clear_id="fv-clear-cursors-btn",
    x_axis_id="fv-x-axis",
)
viewer.register_sensor_callbacks("fv", hybrid=True)
