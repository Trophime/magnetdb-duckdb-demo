"""Code shared by the pages with sensor graphs.

File, Overview/Archive and Signal Stats viewers, Overview records, Defaults &
Spikes. Plain functions do the work; the ``register_*`` functions, called once
by each page, create the callbacks that use them.
"""

import dash
import pandas as pd
from dash import ALL, Input, Output, Patch, State, ctx
from dash.exceptions import PreventUpdate
from python_magnetrun.utils.timezone import local_to_utc_naive

import dash_selectors as selectors
import magnetdb_analysis as db
import magnetdb_plot as plot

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
        Input(graphs, "relayoutData"),
        State(graphs, "id"),
        prevent_initial_call=True,
    )
    def _sync_zoom(relayouts, graph_ids):
        return sync_zoom(ctx.triggered_id, relayouts, graph_ids)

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
