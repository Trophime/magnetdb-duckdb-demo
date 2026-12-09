"""Tests of viewer_common.py: the code shared by the pages with sensor graphs."""

import sys
from pathlib import Path

import dash
import numpy as np
import pandas as pd
import pytest
from dash.exceptions import PreventUpdate

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import magnetdb_analysis as db  # noqa: E402
import magnetdb_plot as plot  # noqa: E402
import viewer_common as vc  # noqa: E402

GRAPH_A = {"type": "fv-dynamic-graph", "index": "A"}
GRAPH_B = {"type": "fv-dynamic-graph", "index": "B"}
GRAPHS = [GRAPH_A, GRAPH_B]


def _assignments(patch):
    """Map each assigned location (as a tuple) to its value in a Patch."""
    return {
        tuple(op["location"]): op["params"]["value"]
        for op in patch.to_plotly_json()["operations"]
        if op["operation"] == "Assign"
    }


def _shapes(patch):
    return _assignments(patch)[("layout", "shapes")]


# ---------------------------------------------------------------------------
# Zoom range
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "relayout, expected",
    [
        ({"xaxis.range[0]": 1, "xaxis.range[1]": 5}, [1, 5]),  # zoom
        ({"xaxis.range": [2, 6]}, [2, 6]),  # pan
        ({"xaxis.autorange": True}, None),
        ({"autosize": True}, None),
        ({}, None),
        (None, None),
    ],
)
def test_zoom_range(relayout, expected):
    assert vc.zoom_range(relayout) == expected


def test_first_zoom_range_takes_the_first_zoomed_graph():
    relayouts = [None, {"autosize": True}, {"xaxis.range": [2, 6]}, {"xaxis.range": [3, 7]}]
    assert vc.first_zoom_range(relayouts) == [2, 6]


@pytest.mark.parametrize("relayouts", [None, [], [None, {"xaxis.autorange": True}]])
def test_first_zoom_range_without_zoom(relayouts):
    assert vc.first_zoom_range(relayouts) is None


def test_to_utc_range_converts_displayed_local_time():
    summer = vc.to_utc_range(["2025-07-01 10:00:00", "2025-07-01 11:30:00"], "timestamp")
    assert summer == [pd.Timestamp("2025-07-01 08:00:00"), pd.Timestamp("2025-07-01 09:30:00")]
    winter = vc.to_utc_range(["2025-12-01 10:00:00", "2025-12-01 11:00:00"], "timestamp")
    assert winter == [pd.Timestamp("2025-12-01 09:00:00"), pd.Timestamp("2025-12-01 10:00:00")]


def test_to_utc_range_keeps_elapsed_time_and_no_zoom():
    assert vc.to_utc_range([10.0, 20.0], "t") == [10.0, 20.0]
    assert vc.to_utc_range(None, "timestamp") is None


# ---------------------------------------------------------------------------
# Zoom sync
# ---------------------------------------------------------------------------


def test_autoscale_propagates_to_other_graphs():
    patches = vc.sync_zoom(GRAPH_A, [{"xaxis.autorange": True}, None], GRAPHS)
    assert patches[0] is dash.no_update
    assert _assignments(patches[1]) == {("layout", "xaxis", "autorange"): True}


@pytest.mark.parametrize("relayout", [{"autosize": True}, {}, None])
def test_unrelated_event_is_ignored(relayout):
    with pytest.raises(PreventUpdate):
        vc.sync_zoom(GRAPH_A, [relayout, None], GRAPHS)


def test_zoom_sync_without_trigger_is_ignored():
    with pytest.raises(PreventUpdate):
        vc.sync_zoom(None, [{"xaxis.range": [1, 5]}, None], GRAPHS)


@pytest.mark.parametrize(
    "relayout", [{"xaxis.range[0]": 1, "xaxis.range[1]": 5}, {"xaxis.range": [1, 5]}]
)
def test_range_zoom_propagates_to_other_graphs(relayout):
    patches = vc.sync_zoom(GRAPH_A, [relayout, None], GRAPHS)
    assert patches[0] is dash.no_update
    assert _assignments(patches[1]) == {
        ("layout", "xaxis", "range"): [1, 5],
        ("layout", "xaxis", "autorange"): False,
    }


@pytest.mark.parametrize(
    "relayout, expected",
    [
        ({"xaxis.range[0]": 1, "xaxis.range[1]": 5, "yaxis.range[0]": 9}, {"xaxis.range": [1, 5]}),
        ({"xaxis.range": [1, 5]}, {"xaxis.range": [1, 5]}),
        ({"xaxis.autorange": True, "yaxis.autorange": True}, {"xaxis.autorange": True}),
    ],
)
def test_shared_relayouts(relayout, expected):
    """The other graphs report the x range they were given, not an older one."""
    old = {"xaxis.range": [100, 200]}
    assert vc.shared_relayouts(GRAPH_A, [relayout, old], GRAPHS) == [dash.no_update, expected]


# ---------------------------------------------------------------------------
# Cursors
# ---------------------------------------------------------------------------

CURSOR = {"type": "line", "x0": 50, "x1": 50}
INCIDENT = {"type": "line", "x0": 50, "x1": 50, "name": plot.INCIDENT_SHAPE_NAME}


def _click(x, shapes, propagate=False, x_mode="t"):
    clicks = [{"points": [{"x": x}]}, None]
    figures = [{"layout": {"shapes": shapes}}, {"layout": {}}]
    return vc.pin_cursor(GRAPH_A, clicks, GRAPHS, figures, propagate, x_mode)


def test_click_adds_a_cursor_to_the_clicked_graph_only():
    patches = _click(80, [CURSOR])
    shapes = _shapes(patches[0])
    assert shapes[0] == CURSOR
    assert (shapes[1]["x0"], shapes[1]["x1"], shapes[1]["yref"]) == (80, 80, "paper")
    assert patches[1] is dash.no_update


def test_click_with_synchronised_cursors_updates_every_graph():
    patches = _click(80, [CURSOR], propagate=True)
    assert _shapes(patches[0]) == _shapes(patches[1])
    assert len(_shapes(patches[1])) == 2


@pytest.mark.parametrize(
    "x_mode, placed, near, far",
    [
        ("t", 50, 50.4, 50.6),
        ("timestamp", "2025-12-02 14:35:00", "2025-12-02 14:35:01.9", "2025-12-02 14:35:02.1"),
    ],
)
def test_click_near_a_cursor_removes_it(x_mode, placed, near, far):
    cursor = {"type": "line", "x0": placed, "x1": placed}
    assert _shapes(_click(near, [cursor], x_mode=x_mode)[0]) == []
    assert len(_shapes(_click(far, [cursor], x_mode=x_mode)[0])) == 2


def test_incident_line_is_not_a_cursor():
    """A click on an incident line adds a cursor, and clearing keeps the line."""
    assert len(_shapes(_click(50, [INCIDENT])[0])) == 2
    patches = vc.clear_cursors([{"layout": {"shapes": [INCIDENT, CURSOR]}}, {"layout": {}}, {}])
    assert [_shapes(p) for p in patches] == [[INCIDENT], [], []]


def test_clear_cursors_of_a_graph_without_figure():
    """A viewer graph has no figure until its first curve is computed."""
    assert [_shapes(p) for p in vc.clear_cursors([None])] == [[]]


@pytest.mark.parametrize("click", [None, {}, {"points": []}])
def test_click_without_point_is_ignored(click):
    with pytest.raises(PreventUpdate):
        vc.pin_cursor(GRAPH_A, [click, None], GRAPHS, [{}, {}], False, "t")


# ---------------------------------------------------------------------------
# Assembly filters
# ---------------------------------------------------------------------------


@pytest.fixture
def assemblies(monkeypatch):
    """Three assemblies: one per housing in 2024, and an older one on M9."""
    active = {2023: {"M9_A230101_00"}, 2024: {"M9_A240101_00", "M10_A240301_00"}}
    monkeypatch.setattr(
        db, "get_all_assemblies", lambda _db: ["M10_A240301_00", "M9_A230101_00", "M9_A240101_00"]
    )
    monkeypatch.setattr(db, "load_assemblies_meta", lambda _db: "meta")
    monkeypatch.setattr(db, "assemblies_active_in_year", lambda _meta, year: active.get(year, set()))
    monkeypatch.setattr(
        db, "get_names_with_status", lambda _table, status, _db: {"M9_A240101_00"} if status == "in_operation" else set()
    )


@pytest.mark.parametrize(
    "housing, year, status, expected",
    [
        ("All", "All", "All", {"M10_A240301_00", "M9_A230101_00", "M9_A240101_00"}),
        (None, None, None, {"M10_A240301_00", "M9_A230101_00", "M9_A240101_00"}),
        ("M9", "All", "All", {"M9_A230101_00", "M9_A240101_00"}),
        ("M1", "All", "All", set()),  # not a prefix of M10
        ("All", "2024", "All", {"M10_A240301_00", "M9_A240101_00"}),
        ("All", 2023, "All", {"M9_A230101_00"}),
        ("All", "All", "in_operation", {"M9_A240101_00"}),
        ("M10", "2024", "in_operation", set()),
    ],
)
def test_filter_assemblies(assemblies, housing, year, status, expected):
    result = vc.filter_assemblies("db", housing, year, status)
    assert set(result) == expected
    assert len(result) == len(expected)


def test_filter_assemblies_lists_the_newest_first(assemblies):
    assert vc.filter_assemblies("db", "M9", "All", "All") == ["M9_A240101_00", "M9_A230101_00"]


# ---------------------------------------------------------------------------
# Record pages
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sources, expected",
    [
        # local time of the file name, as naive UTC; the Overview file comes first
        (
            {
                "sources_overview": ["M9_Overview_250701-1000.tdms"],
                "sources_pupitre": ["2025.07.01 - 09:59:30.txt"],
            },
            pd.Timestamp("2025-07-01 08:00:00"),
        ),
        ({"sources_pupitre": ["2025.12.02 - 14:30:46.txt"]}, pd.Timestamp("2025-12-02 13:30:46")),
        ({"sources_overview": []}, None),
        ({}, None),
    ],
)
def test_resolve_t0_reference(sources, expected):
    assert vc.resolve_t0_reference(sources) == expected


@pytest.mark.parametrize(
    "sources, expected",
    [
        # as the database gives them: NumPy arrays, here of two files or none
        (
            {
                "sources_overview": np.array(["M9_Overview_250701-1000.tdms", "M9_Overview_250701-1200.tdms"]),
                "sources_archive": np.array([], dtype=object),
            },
            pd.Timestamp("2025-07-01 08:00:00"),
        ),
        (
            {
                "sources_overview": np.array([], dtype=object),
                "sources_archive": np.array(["M9_Archive_250701-1005.tdms"]),
                "sources_pupitre": np.array(["2025.07.01 - 09:59:30.txt", "2025.07.01 - 11:00:00.txt"]),
            },
            pd.Timestamp("2025-07-01 08:05:00"),
        ),
        ({"sources_overview": None, "sources_pupitre": np.array([], dtype=object)}, None),
    ],
)
def test_resolve_t0_reference_with_arrays(sources, expected):
    assert vc.resolve_t0_reference(sources) == expected


def test_record_csv(monkeypatch):
    monkeypatch.setattr(plot, "annotated_axis_unit", lambda _files, _group: ("I", "A"))
    monkeypatch.setattr(plot, "display_values", lambda values, *_args, **_kwargs: values)
    monkeypatch.setattr(plot, "value_column_header", lambda unit: f"value [{unit}]")
    t = [0.0, 1.0, 2.0]
    files_data = [
        {"file": "a.txt", "df": pd.DataFrame({"t": t, "I1": [1, 2, 3]}), "sensors": ["I1", "absent"]},
        {"file": "no_x.txt", "df": pd.DataFrame({"I1": [7]}), "sensors": ["I1"]},
        {
            "file": "SUPERVISION",
            "df": pd.DataFrame({"t": t, "supervision:teb": [4, 5, 6]}),
            "sensors": ["supervision:teb"],
        },
    ]
    df = vc.record_csv(files_data, "Group", "t", [1.0, 2.0])
    assert df.columns.tolist() == ["t", "file", "sensor", "value [A]"]
    assert df.to_numpy().tolist() == [
        [1.0, "a.txt", "I1", 2],
        [2.0, "a.txt", "I1", 3],
        [1.0, "SUPERVISION", "teb [SUPERVISION]", 5],
        [2.0, "SUPERVISION", "teb [SUPERVISION]", 6],
    ]
    assert vc.record_csv(files_data[1:2], "Group", "t", None) is None
