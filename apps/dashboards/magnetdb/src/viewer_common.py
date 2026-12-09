"""Code shared by the pages with sensor graphs.

File, Overview/Archive and Signal Stats viewers, Overview records, Defaults &
Spikes. Plain functions do the work; the ``register_*`` functions, called once
by each page, create the callbacks that use them.
"""

import dash
import pandas as pd
import pint
from dash import ALL, Input, Output, Patch, State, ctx, dcc, html
from dash.exceptions import PreventUpdate
from plotly import graph_objects as go
from python_magnetrun.utils.timestamps import parse_filename_timestamp
from python_magnetrun.utils.timezone import local_to_utc_naive

import dash_selectors as selectors
import i18n
import magnetdb_analysis as db
import magnetdb_plot as plot
import style_editor

# ---------------------------------------------------------------------------
# Zoom range
# ---------------------------------------------------------------------------


def zoom_range(relayout: dict | None) -> list | None:
    """X range of a graph after a zoom or a pan.

    Parameters
    ----------
    relayout : dict or None
        ``relayoutData`` of the graph.

    Returns
    -------
    list or None
        ``[x_min, x_max]`` as displayed; ``None`` when the last event is not a
        zoom or a pan.
    """
    if not relayout:
        return None
    if "xaxis.range[0]" in relayout:  # zoom with the selection rectangle
        return [relayout["xaxis.range[0]"], relayout["xaxis.range[1]"]]
    if "xaxis.range" in relayout:  # pan
        return [relayout["xaxis.range"][0], relayout["xaxis.range"][1]]
    return None


def first_zoom_range(relayouts: list | None) -> list | None:
    """X range of the first zoomed graph of a page.

    Parameters
    ----------
    relayouts : list or None
        ``relayoutData`` of each graph.

    Returns
    -------
    list or None
        See :func:`zoom_range`; ``None`` when no graph is zoomed.
    """
    return next((r for r in map(zoom_range, relayouts or []) if r is not None), None)


def to_utc_range(x_range: list | None, x_mode: str) -> list | None:
    """Convert a displayed x range to the values stored in the data.

    The graphs show local time (``magnetdb_plot._display_x_series``), while the
    ``timestamp`` column is naive UTC.

    Parameters
    ----------
    x_range : list or None
        Displayed range, from :func:`zoom_range`.
    x_mode : str
        X column: ``"timestamp"``, or ``"t"`` (elapsed time [s], unchanged).

    Returns
    -------
    list or None
        Range to filter the data with; ``None`` without zoom.
    """
    if x_range is None or x_mode != "timestamp":
        return x_range
    return [local_to_utc_naive(pd.Timestamp(x), "Europe/Paris") for x in x_range]


# ---------------------------------------------------------------------------
# Zoom sync and cursors
# ---------------------------------------------------------------------------

_CURSOR_LINE_STYLE = {"color": "#888888", "width": 1, "dash": "dot"}
_CURSOR_MATCH_THRESHOLD = {"timestamp": 2.0, "t": 0.5}  # seconds


def sync_zoom(triggered_id: dict | None, relayouts: list, graph_ids: list[dict]) -> list:
    """Apply the zoom, pan or autoscale of one graph to the others.

    Parameters
    ----------
    triggered_id : dict or None
        Id of the graph the user acted on.
    relayouts : list
        ``relayoutData`` of each graph.
    graph_ids : list of dict
        Id of each graph, in the same order.

    Returns
    -------
    list
        One :class:`dash.Patch` per graph, ``no_update`` for the first one.

    Raises
    ------
    PreventUpdate
        If the event does not change the x range.
    """
    if not triggered_id:
        raise PreventUpdate
    relayout = relayouts[graph_ids.index(triggered_id)]
    x_range = zoom_range(relayout)
    if x_range is None and "xaxis.autorange" not in (relayout or {}):
        raise PreventUpdate

    patches = []
    for graph_id in graph_ids:
        if graph_id == triggered_id:
            patches.append(dash.no_update)
            continue
        patch = Patch()
        if x_range is None:
            patch["layout"]["xaxis"]["autorange"] = True
        else:
            patch["layout"]["xaxis"]["range"] = x_range
            patch["layout"]["xaxis"]["autorange"] = False
        patches.append(patch)
    return patches


def shared_relayouts(triggered_id: dict, relayouts: list, graph_ids: list[dict]) -> list:
    """``relayoutData`` of every graph after :func:`sync_zoom`.

    The browser reports a zoom for the graph the user acted on only. The others
    must report it too: the CSV download reads the zoom of its own graph.

    Parameters
    ----------
    triggered_id : dict
        Id of the graph the user acted on.
    relayouts : list
        ``relayoutData`` of each graph.
    graph_ids : list of dict
        Id of each graph, in the same order.

    Returns
    -------
    list
        One dict per graph, ``no_update`` for the first one.
    """
    x_range = zoom_range(relayouts[graph_ids.index(triggered_id)])
    shared = {"xaxis.autorange": True} if x_range is None else {"xaxis.range": x_range}
    return [dash.no_update if graph_id == triggered_id else shared for graph_id in graph_ids]


def _shapes_of(figure: dict | None) -> list[dict]:
    """Shapes drawn on a figure: cursors, and incident lines on the record pages."""
    return ((figure or {}).get("layout") or {}).get("shapes") or []


def _shapes_patch(shapes: list[dict]) -> Patch:
    """Patch that replaces the shapes of a figure."""
    patch = Patch()
    patch["layout"]["shapes"] = shapes
    return patch


def _cursor_line_shape(x) -> dict:
    """Vertical line over the whole height of a graph."""
    return {
        "type": "line",
        "x0": x,
        "x1": x,
        "y0": 0,
        "y1": 1,
        "xref": "x",
        "yref": "paper",
        "line": _CURSOR_LINE_STYLE,
    }


def _cursor_x_distance(a, b, x_mode: str) -> float:
    """Distance between two x values [s]."""
    if x_mode == "timestamp":
        return abs((pd.Timestamp(a) - pd.Timestamp(b)).total_seconds())
    return abs(float(a) - float(b))


def pin_cursor(
    triggered_id: dict | None,
    clicks: list,
    graph_ids: list[dict],
    figures: list[dict],
    propagate: bool,
    x_mode: str,
) -> list:
    """Add a cursor where the user clicked, or remove the one already there.

    Incident lines are not cursors: they are never removed.

    Parameters
    ----------
    triggered_id : dict or None
        Id of the clicked graph.
    clicks : list
        ``clickData`` of each graph.
    graph_ids, figures : list of dict
        Id and figure of each graph, in the same order.
    propagate : bool
        Give every graph the shapes of the clicked one.
    x_mode : str
        X column: ``"timestamp"`` or ``"t"``.

    Returns
    -------
    list
        One :class:`dash.Patch` or ``no_update`` per graph.

    Raises
    ------
    PreventUpdate
        If no point was clicked.
    """
    if not triggered_id:
        raise PreventUpdate
    trigger_index = graph_ids.index(triggered_id)
    click = clicks[trigger_index]
    if not click or not click.get("points"):
        raise PreventUpdate
    clicked_x = click["points"][0]["x"]

    threshold = _CURSOR_MATCH_THRESHOLD.get(x_mode, _CURSOR_MATCH_THRESHOLD["t"])
    shapes = _shapes_of(figures[trigger_index])
    match = next(
        (
            i
            for i, shape in enumerate(shapes)
            if shape.get("name") != plot.INCIDENT_SHAPE_NAME
            and _cursor_x_distance(shape["x0"], clicked_x, x_mode) <= threshold
        ),
        None,
    )
    if match is None:
        shapes = shapes + [_cursor_line_shape(clicked_x)]
    else:
        shapes = shapes[:match] + shapes[match + 1 :]
    return [
        _shapes_patch(shapes) if propagate or graph_id == triggered_id else dash.no_update
        for graph_id in graph_ids
    ]


def clear_cursors(figures: list[dict]) -> list[Patch]:
    """Remove the cursors of every graph, and keep the incident lines.

    Parameters
    ----------
    figures : list of dict
        Figure of each graph.

    Returns
    -------
    list of dash.Patch
        One per graph.
    """
    return [
        _shapes_patch([s for s in _shapes_of(f) if s.get("name") == plot.INCIDENT_SHAPE_NAME])
        for f in figures
    ]


def register_zoom_cursor(graph_type: str, toggle_id: str, clear_id: str, x_axis_id: str) -> None:
    """Create the zoom sync and cursor callbacks of a page.

    Parameters
    ----------
    graph_type : str
        ``type`` of the pattern-matching ids of the graphs.
    toggle_id : str
        Id of the "synchronise cursors" checkbox.
    clear_id : str
        Id of the "clear cursors" button.
    x_axis_id : str
        Id of the x-axis selector.

    Returns
    -------
    None
    """
    graphs = {"type": graph_type, "index": ALL}

    @dash.callback(
        Output(graphs, "figure", allow_duplicate=True),
        Output(graphs, "relayoutData"),
        Input(graphs, "relayoutData"),
        State(graphs, "id"),
        prevent_initial_call=True,
    )
    def _sync_zoom(relayouts, graph_ids):
        patches = sync_zoom(ctx.triggered_id, relayouts, graph_ids)
        return patches, shared_relayouts(ctx.triggered_id, relayouts, graph_ids)

    @dash.callback(
        Output(graphs, "figure", allow_duplicate=True),
        Input(graphs, "clickData"),
        State(graphs, "id"),
        State(graphs, "figure"),
        State(toggle_id, "value"),
        State(x_axis_id, "value"),
        prevent_initial_call=True,
    )
    def _pin_cursor(clicks, graph_ids, figures, sync_toggle, x_mode):
        return pin_cursor(
            ctx.triggered_id, clicks, graph_ids, figures, bool(sync_toggle), x_mode
        )

    @dash.callback(
        Output(graphs, "figure", allow_duplicate=True),
        Input(clear_id, "n_clicks"),
        State(graphs, "figure"),
        prevent_initial_call=True,
    )
    def _clear_cursors(_n_clicks, figures):
        return clear_cursors(figures)


# ---------------------------------------------------------------------------
# Assembly filters
# ---------------------------------------------------------------------------


def filter_assemblies(
    db_path: str, housing: str | None, year: str | int | None, status: str | None
) -> list[str]:
    """Assemblies that match the filters of a page, newest first.

    Parameters
    ----------
    db_path : str
        Selected database.
    housing, year, status : str or None
        Filter values; ``None`` and ``dash_selectors.ALL`` mean no filter.

    Returns
    -------
    list of str
        Assembly names.
    """
    in_year = with_status = None
    if year and year != selectors.ALL:
        in_year = db.assemblies_active_in_year(db.load_assemblies_meta(db_path), int(year))
    if status and status != selectors.ALL:
        with_status = db.get_names_with_status("assemblies", status, db_path)
    any_housing = not housing or housing == selectors.ALL
    return [
        a
        for a in selectors.newest_first(db.get_all_assemblies(db_path))
        if (any_housing or a.startswith(f"{housing}_"))
        and (in_year is None or a in in_year)
        and (with_status is None or a in with_status)
    ]


def register_assembly_filters(
    housing_id: str, year_id: str, status_id: str, assembly_id: str, magnets_table_id: str
) -> None:
    """Create the callbacks of the assembly filters and of the magnets table.

    Parameters
    ----------
    housing_id, year_id, status_id : str
        Ids of the filters.
    assembly_id : str
        Id of the assembly selector.
    magnets_table_id : str
        Id of the container of the magnets table.

    Returns
    -------
    None
    """

    @dash.callback(
        Output(housing_id, "options"),
        Output(year_id, "options"),
        Output(status_id, "options"),
        Input("dd-database", "value"),
    )
    def _update_filter_options(selected_db):
        if not selected_db:
            return [selectors.ALL], [selectors.ALL], [selectors.ALL]
        assemblies_meta = db.load_assemblies_meta(selected_db)
        return (
            [selectors.ALL] + db.get_housings(selected_db),
            selectors.year_options(db.assemblies_year_range(assemblies_meta)),
            [selectors.ALL] + db.get_distinct_statuses("assemblies"),
        )

    @dash.callback(
        Output(assembly_id, "options"),
        Output(assembly_id, "value"),
        Input("dd-database", "value"),
        Input(housing_id, "value"),
        Input(year_id, "value"),
        Input(status_id, "value"),
        State(assembly_id, "value"),
    )
    def _update_assemblies(selected_db, housing, year, status, current_assembly):
        if not selected_db:
            return [], None
        assemblies = filter_assemblies(selected_db, housing, year, status)
        if current_assembly in assemblies:
            return assemblies, dash.no_update
        return assemblies, (assemblies[0] if assemblies else None)

    @dash.callback(
        Output(magnets_table_id, "children"),
        Input(assembly_id, "value"),
        Input("dd-database", "value"),
    )
    def _update_magnets_table(selected_assembly, selected_db):
        return selectors.magnets_table_section(selected_assembly, selected_db)


# ---------------------------------------------------------------------------
# Sensor groups: one checklist and one graph each
# ---------------------------------------------------------------------------


def empty_figure() -> go.Figure:
    """Figure of a group without checked sensor.

    Built on every call, so that its text is in the language of the request.

    Returns
    -------
    plotly.graph_objects.Figure
        Figure with a text and no axes.
    """
    fig = go.Figure()
    fig.update_layout(
        annotations=[
            {
                "text": i18n._("Check a sensor to display its curve"),
                "xref": "paper",
                "yref": "paper",
                "showarrow": False,
                "font": {"color": "#888888"},
            }
        ],
        xaxis={"visible": False},
        yaxis={"visible": False},
        template="plotly_white",
        margin={"l": 20, "r": 20, "t": 30, "b": 20},
    )
    return fig


def sensor_group_block(
    prefix: str,
    group_name: str,
    options: list[dict],
    checked: list[str],
    open_by_default: bool = False,
    figure: go.Figure | None = None,
) -> html.Details:
    """Collapsible block of a sensor group: checklist on the left, graph on the right.

    Parameters
    ----------
    prefix : str
        Id prefix of the page (``"fv"``, ``"ov"``, ...).
    group_name : str
        Sensor group, ``index`` of the pattern-matching ids.
    options : list of dict
        Options of the checklist.
    checked : list of str
        Checked values.
    open_by_default : bool, optional
        Show the block unfolded.
    figure : plotly.graph_objects.Figure, optional
        Initial figure, for the record pages.

    Returns
    -------
    dash.html.Details
        The block.
    """
    checklist = dcc.Checklist(
        id={"type": f"{prefix}-group-sensors-checklist", "index": group_name},
        options=options,
        value=checked,
        labelStyle={"display": "block", "marginLeft": "25px", "marginBottom": "4px"},
    )
    graph = selectors.loading_region(
        selectors.graph(
            id={"type": f"{prefix}-dynamic-graph", "index": group_name},
            style={"height": "350px"},
            figure=figure,
        )
    )
    return html.Details(
        [
            html.Summary(
                f"📂 {i18n._(group_name)}",
                style={
                    "fontWeight": "bold",
                    "cursor": "pointer",
                    "padding": "10px 15px",
                    "backgroundColor": "#e9ecef",
                    "borderBottom": "1px solid #ddd",
                    "outline": "none",
                    "fontSize": "16px",
                },
            ),
            style_editor.gear_button(prefix, group_name),
            style_editor.download_button(prefix, group_name),
            html.Div(
                [
                    html.Div(
                        [checklist] if figure is None else checklist,
                        style={
                            "width": "250px",
                            "flexShrink": 0,
                            "padding": "10px",
                            "borderRight": "1px solid #ddd",
                            "backgroundColor": "#ffffff",
                        },
                    ),
                    html.Div(
                        [graph] if figure is None else graph,
                        style={"flexGrow": 1, "minWidth": "0", "padding": "10px"},
                    ),
                ],
                style={"display": "flex", "flexDirection": "row", "backgroundColor": "#f8f9fa"},
            ),
        ],
        open=open_by_default,
        style={
            "border": "1px solid #007bff",
            "borderRadius": "8px",
            "marginBottom": "20px",
            "boxShadow": "0 2px 4px rgba(0,0,0,0.05)",
            "overflow": "hidden",
            "backgroundColor": "#ffffff",
            "position": "relative",
        },
    )


# ---------------------------------------------------------------------------
# Sensors of one file: menus, figures, CSV (the three viewers)
# ---------------------------------------------------------------------------

# Checklist values are the file's own column names, or a field of another
# source with one of these prefixes. SUPERVISION columns keep theirs through
# create_plot(), so that a field with the same name as a sensor of the file in
# the same group (e.g. "teb") has its own data, style and trace.
_SUPERVISION = "supervision:"
_HYBRID = "hybrid:"
_I_BOB = f"{_HYBRID}I_BOB"
_HYBRID_GROUP = "Courants_Alimentations"


def _load_mrun(selected_file: str, selected_assembly: str):
    """Load a file of the selected assembly; ``None`` when it cannot be read."""
    return db.load_mrun_object(selected_file, selected_assembly.split("_")[0])


def _group_sensors(mrun, group_name: str) -> list[str]:
    """Columns of a group, without the two x columns."""
    columns = mrun.MagnetData.get_group_data(group_name).columns
    return [c for c in columns if c not in ("t", "timestamp")]


def _group_frame(mrun, group_name: str) -> pd.DataFrame | None:
    """Data of a group of the file, ``None`` when it has none."""
    if group_name not in mrun.MagnetData.list_groups():
        return None
    try:
        df = db.group_data_pandas(mrun, group_name)
    except KeyError:
        return None
    return df if isinstance(df, pd.DataFrame) else None


def _supervision_frame(mrun, values: list[str]) -> pd.DataFrame:
    """SUPERVISION data over the time range of the file, columns named as in *values*."""
    start, end = mrun.MagnetData.get_time_range()
    return db.load_supervision_bdd(start, end).rename(
        columns={value.removeprefix(_SUPERVISION): value for value in values}
    )


def _split_sources(values: list[str]) -> tuple[list[str], list[str], list[str]]:
    """Split checklist values into the file's own sensors, SUPERVISION and Hybrid."""
    return (
        [v for v in values if not v.startswith((_SUPERVISION, _HYBRID))],
        [v for v in values if v.startswith(_SUPERVISION)],
        [v for v in values if v.startswith(_HYBRID)],
    )


def _checked_by_group(checklist_ids: list[dict], checklist_values: list) -> dict[str, list[str]]:
    """Checked values by group."""
    return {
        checklist_id["index"]: values
        for checklist_id, values in zip(checklist_ids, checklist_values, strict=False)
        if values is not None
    }


def sensor_menus(
    prefix: str,
    mrun,
    selected_file: str,
    selected_assembly: str,
    checked: dict[str, list[str]],
    auto_checked: list[str],
    supervision: bool,
    hybrid: bool,
    db_path: str | None = None,
) -> list[html.Details]:
    """Blocks of every sensor group of a file.

    Parameters
    ----------
    prefix : str
        Id prefix of the page.
    mrun : python_magnetrun.MagnetRun.MagnetRun
        The loaded file.
    selected_file, selected_assembly : str
        File name and assembly.
    checked : dict
        Values already checked, by group.
    auto_checked : list of str
        Sensors to check as well, where the file has them.
    supervision : bool
        Offer the SUPERVISION fields.
    hybrid : bool
        Offer ``I_BOB`` when the assembly has a superconducting magnet and
        Hybrid data go with the file (M8).
    db_path : str, optional
        Selected database, for *hybrid*.

    Returns
    -------
    list of dash.html.Details
        The groups of the file, then the SUPERVISION groups it does not have.
    """
    supervision_groups = db.supervision_field_groups() if supervision else {}
    housing = selected_assembly.split("_")[0]
    file_groups = [g for g in db.order_groups(mrun.MagnetData.list_groups()) if g != "Infos"]

    blocks = []
    for group_name in file_groups:
        sensors = _group_sensors(mrun, group_name)
        options = []
        for sensor in sensors:
            symbol, unit = plot.group_display_unit(mrun, group_name, sensor)
            options.append(
                {"label": plot.format_sensor_label(sensor, symbol, unit), "value": sensor}
            )
        # "Refroidissement" holds sensors of the pupitre file and SUPERVISION fields
        if group_name in supervision_groups:
            options += db.supervision_field_options(group_name)
        if (
            hybrid
            and group_name == _HYBRID_GROUP
            and db.assembly_has_supra(selected_assembly, db_path)
            and db.get_hybrid_khz_source(housing, selected_file, db_path)
        ):
            options.append({"label": "I_BOB [Hybrid] (I [A])", "value": _I_BOB})

        values = checked.get(group_name, [])
        values = values + [s for s in auto_checked if s in sensors and s not in values]
        blocks.append(
            sensor_group_block(
                prefix, group_name, options, values, open_by_default=group_name == "Magnetic_Field"
            )
        )

    blocks += [
        sensor_group_block(
            prefix, group_name, db.supervision_field_options(group_name), checked.get(group_name, [])
        )
        for group_name in supervision_groups
        if group_name not in file_groups
    ]
    return blocks


def _hybrid_frame(mrun, selected_file, selected_assembly, group_name, db_path) -> pd.DataFrame | None:
    """``I_BOB`` [A] on the timestamps of the file, ``None`` without Hybrid data."""
    housing = selected_assembly.split("_")[0]
    source = db.get_hybrid_khz_source(housing, selected_file, db_path)
    if not source:
        return None
    start, end = mrun.MagnetData.get_time_range()
    hourly = db.load_hybrid_supra_current(source, housing, selected_assembly, start, end)
    # the pupitre file is nominally at 1 Hz too, but not on a perfectly regular grid
    return db.align_hybrid_to_pupitre(db.group_data_pandas(mrun, group_name), hourly)


def _group_figure(
    mrun, selected_file, selected_assembly, group_name, values, supervision, hybrid, plot_args, db_path
) -> go.Figure | None:
    """Curves of the checked sensors of a group, all sources together."""
    sensors, supervision_values, hybrid_values = _split_sources(values)
    figures = []

    df = _group_frame(mrun, group_name) if sensors else None
    if df is not None:
        figures.append(
            plot.create_plot(
                df, y_cols=sensors, filename=selected_file, mrun=mrun, group_name=group_name, **plot_args
            )
        )
    if supervision and supervision_values and group_name in db.supervision_field_groups():
        fig = plot.create_plot(
            _supervision_frame(mrun, supervision_values),
            y_cols=supervision_values,
            filename="SUPERVISION",
            mrun=None,
            group_name=group_name,
            **plot_args,
        )
        for trace in fig.data:
            trace.name = f"{trace.name.removeprefix(_SUPERVISION)} [SUPERVISION]"
        figures.append(fig)
    if hybrid and hybrid_values and group_name == _HYBRID_GROUP:
        df = _hybrid_frame(mrun, selected_file, selected_assembly, group_name, db_path)
        if df is not None:
            fig = plot.create_plot(
                df, y_cols=[_I_BOB], filename="Hybrid", mrun=None, group_name=group_name, **plot_args
            )
            for trace in fig.data:
                trace.name = "I_BOB [Hybrid]"
            figures.append(fig)

    if not figures:
        return None
    for other in figures[1:]:
        figures[0].add_traces(other.data)
    return figures[0]


def sensor_csv(
    mrun,
    selected_file: str,
    selected_assembly: str,
    group_name: str,
    values: list[str],
    x_col: str,
    x_range: list | None,
    supervision: bool,
    hybrid: bool,
    db_path: str | None = None,
) -> pd.DataFrame | None:
    """Data of the checked sensors of a group, one row per sample and sensor.

    Parameters
    ----------
    mrun : python_magnetrun.MagnetRun.MagnetRun
        The loaded file.
    selected_file, selected_assembly : str
        File name and assembly.
    group_name : str
        Sensor group.
    values : list of str
        Checked values.
    x_col : str
        X column: ``"timestamp"`` or ``"t"``.
    x_range : list or None
        Range to keep, from :func:`to_utc_range`.
    supervision : bool
        Include the checked SUPERVISION fields.
    hybrid : bool
        Include ``I_BOB`` if checked.
    db_path : str, optional
        Selected database, for *hybrid*.

    Returns
    -------
    :class:`~pandas.DataFrame` or None
        Columns *x_col*, ``file``, ``sensor`` and the value with its unit, the
        one of the graph; ``None`` when there is nothing to export.
    """
    sensors, supervision_values, hybrid_values = _split_sources(values)
    frames = []
    target_unit = None

    df = _group_frame(mrun, group_name) if sensors else None
    if df is not None and x_col in df.columns:
        df = db.filter_by_x_range(df, x_col, x_range)
        # same y-axis unit as create_plot(): the one of the first sensor
        _, target_unit = plot.group_display_unit(mrun, group_name, sensors[0])
        frames += [
            pd.DataFrame(
                {
                    x_col: df[x_col],
                    "file": selected_file,
                    "sensor": sensor,
                    "value": plot.display_values(df[sensor], mrun, sensor, group_name, target_unit),
                }
            )
            for sensor in sensors
            if sensor in df.columns
        ]

    if supervision and supervision_values and group_name in db.supervision_field_groups():
        df = _supervision_frame(mrun, supervision_values)
        if x_col in df.columns:
            df = db.filter_by_x_range(df, x_col, x_range)
            frames += [
                pd.DataFrame(
                    {
                        x_col: df[x_col],
                        "file": "SUPERVISION",
                        "sensor": f"{value.removeprefix(_SUPERVISION)} [SUPERVISION]",
                        "value": df[value],
                    }
                )
                for value in supervision_values
                if value in df.columns
            ]

    if hybrid and hybrid_values and group_name == _HYBRID_GROUP:
        df = _hybrid_frame(mrun, selected_file, selected_assembly, group_name, db_path)
        if df is not None:
            if not frames:
                target_unit = pint.Unit("ampere")
            df = db.filter_by_x_range(df, x_col, x_range)
            frames.append(
                pd.DataFrame(
                    {x_col: df[x_col], "file": "Hybrid", "sensor": "I_BOB [Hybrid]", "value": df[_I_BOB]}
                )
            )

    if not frames:
        return None
    return pd.concat(frames, ignore_index=True).rename(
        columns={"value": plot.value_column_header(target_unit)}
    )


def sensor_style_context(
    group_name: str, selected_file: str | None, selected_assembly: str | None, supervision: bool
) -> tuple[list[tuple], list[str]]:
    """Sensors and sources of a group, for the style editor.

    Parameters
    ----------
    group_name : str
        Sensor group.
    selected_file, selected_assembly : str or None
        File name and assembly.
    supervision : bool
        Include the SUPERVISION fields of the group.

    Returns
    -------
    tuple
        ``(field_rows, source_keys)``, see :func:`style_editor.register_callbacks`.
    """
    if not selected_file or not selected_assembly:
        return [], []

    field_rows, source_keys = [], []
    mrun = _load_mrun(selected_file, selected_assembly)
    if mrun is not None and group_name in mrun.MagnetData.list_groups():
        source_key = plot.resolve_file_type_key(selected_file)
        field_rows = [(s, source_key) for s in _group_sensors(mrun, group_name)]
        source_keys = [source_key] if source_key else []

    fields = db.supervision_field_groups().get(group_name, []) if supervision else []
    if fields:
        field_rows += [(f"{_SUPERVISION}{f}", "supervision") for f in fields]
        source_keys += ["supervision"]
    return field_rows, source_keys


def register_sensor_callbacks(prefix: str, supervision: bool = True, hybrid: bool = False) -> None:
    """Create the callbacks of the sensor groups of a viewer.

    Menus, figures, CSV download, reset of the checklists and style editor.

    Parameters
    ----------
    prefix : str
        Id prefix of the page (``"fv"``, ``"opv"``, ``"sv"``).
    supervision : bool, optional
        Offer the SUPERVISION fields.
    hybrid : bool, optional
        Offer ``I_BOB``, the superconducting magnet current of the Hybrid data.

    Returns
    -------
    None
    """
    graphs = {"type": f"{prefix}-dynamic-graph", "index": ALL}
    checklists = {"type": f"{prefix}-group-sensors-checklist", "index": ALL}
    # The selected database, last argument of the callbacks; only needed to find
    # the Hybrid data of a file.
    database = [State("dd-database", "value")] if hybrid else []

    @dash.callback(
        Output(f"{prefix}-sensors-selectors-container", "children"),
        Output(f"{prefix}-pending-auto-plot", "data"),
        Input(f"{prefix}-file", "value"),
        Input(f"{prefix}-assembly", "value"),
        State(checklists, "value"),
        State(checklists, "id"),
        State(f"{prefix}-pending-auto-plot", "data"),
        *database,
    )
    def _update_menus(
        selected_file, selected_assembly, checklist_values, checklist_ids, pending_auto_plot, *selected_db
    ):
        if not selected_file or not selected_assembly:
            return [], dash.no_update
        print(f"[{prefix}] menus: loading {selected_file} (assembly={selected_assembly})")
        mrun = _load_mrun(selected_file, selected_assembly)
        if mrun is None:
            return [], dash.no_update
        blocks = sensor_menus(
            prefix,
            mrun,
            selected_file,
            selected_assembly,
            _checked_by_group(checklist_ids or [], checklist_values or []),
            pending_auto_plot or [],
            supervision,
            hybrid,
            *selected_db,
        )
        # the sensors to check by themselves are for the first file of the page
        # only: after that, the user's own choices are kept
        return blocks, []

    @dash.callback(
        Output(graphs, "figure"),
        Input(f"{prefix}-file", "value"),
        Input(f"{prefix}-assembly", "value"),
        Input(f"{prefix}-x-axis", "value"),
        Input(checklists, "value"),
        Input(checklists, "id"),
        Input(f"{prefix}-downsampling", "value"),
        Input(f"{prefix}-style-version", "data"),
        State(graphs, "relayoutData"),
        State("user-style", "data"),
        *database,
    )
    def _update_figures(
        selected_file,
        selected_assembly,
        selected_x,
        checklist_values,
        checklist_ids,
        selected_algo,
        _style_version,
        relayouts,
        user_style,
        *selected_db,
    ):
        empty_fig = empty_figure()
        if not selected_file or not selected_assembly:
            return [empty_fig for _ in checklist_ids]

        # Keep the zoom after a checked sensor, another downsampling or a new
        # style; a new file or x-axis shows the whole range again.
        triggered_id = ctx.triggered_id
        x_range = None
        if triggered_id in (f"{prefix}-downsampling", f"{prefix}-style-version") or (
            isinstance(triggered_id, dict) and triggered_id.get("type") == checklists["type"]
        ):
            x_range = first_zoom_range(relayouts)

        print(f"[{prefix}] figures: loading {selected_file} (assembly={selected_assembly})")
        mrun = _load_mrun(selected_file, selected_assembly)
        if mrun is None:
            return [empty_fig for _ in checklist_ids]

        plot_args = {
            "x_col": selected_x,
            "method": selected_algo,
            "style_config": plot.merge_style_config(plot._STYLE_CONFIG, user_style),
        }
        checked = _checked_by_group(checklist_ids, checklist_values)
        figures = []
        for checklist_id in checklist_ids:
            group_name = checklist_id["index"]
            values = checked.get(group_name, [])
            if group_name == "Infos" or not values:
                figures.append(empty_fig)
                continue
            fig = _group_figure(
                mrun,
                selected_file,
                selected_assembly,
                group_name,
                values,
                supervision,
                hybrid,
                plot_args,
                selected_db[0] if selected_db else None,
            )
            if fig is None:
                fig = empty_fig
            if x_range is not None:
                fig.update_layout(xaxis={"range": x_range, "autorange": False})
            figures.append(fig)
        return figures

    @dash.callback(
        Output(f"{prefix}-download-data", "data"),
        Input({"type": f"{prefix}-download-btn", "index": ALL}, "n_clicks"),
        State(f"{prefix}-file", "value"),
        State(f"{prefix}-assembly", "value"),
        State(f"{prefix}-x-axis", "value"),
        State(checklists, "value"),
        State(checklists, "id"),
        State(graphs, "relayoutData"),
        State(graphs, "id"),
        *database,
        prevent_initial_call=True,
    )
    def _download_csv(
        _clicks,
        selected_file,
        selected_assembly,
        selected_x,
        checklist_values,
        checklist_ids,
        relayouts,
        graph_ids,
        *selected_db,
    ):
        triggered_id = ctx.triggered_id
        if not isinstance(triggered_id, dict) or not ctx.triggered or not ctx.triggered[0]["value"]:
            raise PreventUpdate
        group_name = triggered_id["index"]
        values = _checked_by_group(checklist_ids, checklist_values).get(group_name, [])
        if not selected_file or not selected_assembly or not values:
            raise PreventUpdate
        mrun = _load_mrun(selected_file, selected_assembly)
        if mrun is None:
            raise PreventUpdate

        # the zoom of this group's own graph; they are all synchronised anyway
        relayout_by_group = {g["index"]: r for g, r in zip(graph_ids, relayouts, strict=False)}
        x_range = to_utc_range(zoom_range(relayout_by_group.get(group_name)), selected_x)
        df = sensor_csv(
            mrun,
            selected_file,
            selected_assembly,
            group_name,
            values,
            selected_x,
            x_range,
            supervision,
            hybrid,
            *selected_db,
        )
        if df is None:
            raise PreventUpdate
        return dcc.send_data_frame(df.to_csv, f"{selected_file}_{group_name}.csv", index=False)

    @dash.callback(
        Output(checklists, "value"),
        Input(f"{prefix}-file", "value"),
        State(checklists, "id"),
        prevent_initial_call=True,
    )
    def _reset_checklists(_selected_file, checklist_ids):
        return [[] for _ in checklist_ids] if checklist_ids else dash.no_update

    style_editor.register_callbacks(
        prefix,
        context_fn=lambda group_name, selected_file, selected_assembly: sensor_style_context(
            group_name, selected_file, selected_assembly, supervision
        ),
        extra_states=[State(f"{prefix}-file", "value"), State(f"{prefix}-assembly", "value")],
    )


# ---------------------------------------------------------------------------
# Record pages: Overview records, Defaults & Spikes
# ---------------------------------------------------------------------------


def resolve_t0_reference(info: dict) -> pd.Timestamp | None:
    """Origin of the elapsed time (``t``) of an overview record.

    Taken from the name of its first Overview file, else of its first Archive
    file, else of its first pupitre file; no data is loaded.

    Parameters
    ----------
    info : dict
        Result of :func:`magnetdb_analysis.get_overview_record_sources`.

    Returns
    -------
    :class:`~pandas.Timestamp` or None
        Naive UTC time; ``None`` when no file name gives one.
    """
    for key in ("sources_overview", "sources_archive", "sources_pupitre"):
        files = info.get(key)  # a NumPy array, which has no truth value
        if files is None or len(files) == 0:
            continue
        dt_local = parse_filename_timestamp(files[0])
        if dt_local is not None:
            return pd.Timestamp(local_to_utc_naive(dt_local, "Europe/Paris"))
    return None


def record_csv(
    files_data: list[dict], group_name: str, x_col: str, x_range: list | None
) -> pd.DataFrame | None:
    """Data of the checked sensors of a group, one row per sample, file and sensor.

    Parameters
    ----------
    files_data : list of dict
        Data of each file, from :func:`magnetdb_analysis.collect_group_files_data`.
    group_name : str
        Sensor group.
    x_col : str
        X column: ``"timestamp"`` or ``"t"``.
    x_range : list or None
        Range to keep, from :func:`to_utc_range`.

    Returns
    -------
    :class:`~pandas.DataFrame` or None
        Columns *x_col*, ``file``, ``sensor`` and the value with its unit, the
        one of the graph; ``None`` when there is nothing to export.
    """
    _, target_unit = plot.annotated_axis_unit(files_data, group_name)
    frames = []
    for entry in files_data:
        df = entry["df"]
        if x_col not in df.columns:
            continue
        df = db.filter_by_x_range(df, x_col, x_range)
        for sensor in entry["sensors"]:
            if sensor not in df.columns:
                continue
            label = sensor.removeprefix(_SUPERVISION)
            frames.append(
                pd.DataFrame(
                    {
                        x_col: df[x_col],
                        "file": entry["file"],
                        "sensor": label if label == sensor else f"{label} [SUPERVISION]",
                        "value": plot.display_values(
                            df[sensor],
                            entry.get("mrun"),
                            sensor,
                            group_name,
                            target_unit,
                            native_group=entry.get("native_group"),
                        ),
                    }
                )
            )
    if not frames:
        return None
    return pd.concat(frames, ignore_index=True).rename(
        columns={"value": plot.value_column_header(target_unit)}
    )
