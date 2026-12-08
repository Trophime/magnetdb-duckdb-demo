"""Behaviour of the five pages with sensor graphs, on the sample files of this folder.

The callbacks are looked up in Dash's registry by component id, not by function
name, so the tests don't depend on the module that defines them.
"""

import io
import json
import sys
from contextvars import copy_context
from pathlib import Path

import dash
import duckdb
import numpy as np
import pandas as pd
import pytest
from dash._callback import GLOBAL_CALLBACK_MAP
from dash._callback_context import context_value
from dash._utils import AttributeDict
from dash.exceptions import PreventUpdate

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

# dash.register_page() (called at the page modules' import) requires a
# pages-enabled app to exist first.
dash.Dash(__name__, use_pages=True, pages_folder="")

import magnetdb_analysis as db  # noqa: E402
from pages import (  # noqa: E402, F401
    defaults_spikes,
    file_viewer,
    operational_viewer,
    overview_records,
    stats_viewer,
)

# Copied at import: a test that starts an app empties Dash's global registry.
CALLBACKS = {key: entry["callback"].__wrapped__ for key, entry in GLOBAL_CALLBACK_MAP.items()}

PUPITRE = "2025.12.02 - 14:30:46.txt"
OVERVIEW = "M9_Overview_251202-1430.tdms"
ARCHIVE = "M9_Archive_251202-1430.tdms"
ASSEMBLY = "M9_A250401_00"
VIEWERS = ["fv", "opv", "sv"]
RECORD_PAGES = {"ov": "overview-records", "ds": "ds"}

# Displayed (Europe/Paris) zoom range, inside the sample files, and the same in naive UTC.
ZOOM = ["2025-12-02 14:32:00", "2025-12-02 14:34:00"]
ZOOM_UTC = [pd.Timestamp("2025-12-02 13:32:00"), pd.Timestamp("2025-12-02 13:34:00")]


DATABASE = "selected.duckdb"


def _selected_db(prefix):
    """Last argument of the callbacks that need the database: the File viewer's, for Hybrid data."""
    return [DATABASE] if prefix == "fv" else []


def _id(prefix, name):
    """Component id (or pattern-matching type) *name* of the viewer page *prefix*."""
    return f"{prefix}-{name}"


def _call(output, args, triggered=None):
    """Run the callback writing *output* as if the component *triggered* had fired."""
    if isinstance(triggered, dict):
        triggered = json.dumps(triggered, separators=(",", ":"), sort_keys=True)

    def run():
        context_value.set(
            AttributeDict(triggered_inputs=[{"prop_id": f"{triggered}.value", "value": 1}])
        )
        return CALLBACKS[output](*args)

    return copy_context().run(run)


def _checklists(blocks):
    """Map each group to its checklist component, from a list of group blocks."""
    return {
        component.id["index"]: component
        for block in blocks
        for component in block._traverse()
        if isinstance(getattr(component, "id", None), dict)
        and component.id["type"].endswith("group-sensors-checklist")
    }


def _csv(payload):
    """Parse a dcc.Download payload into a DataFrame."""
    return pd.read_csv(io.StringIO(payload["content"]))


@pytest.fixture(autouse=True)
def sample_data(monkeypatch):
    """Find the sample files by name, and serve a SUPERVISION sample every 10 s."""
    monkeypatch.chdir(Path(__file__).resolve().parent)

    def fake_supervision(start, end):
        df = pd.DataFrame({"timestamp": pd.date_range(start, end, freq="10s")})
        df["teb"] = 20.0
        df["t"] = (df["timestamp"] - pd.Timestamp(start)).dt.total_seconds()
        return df

    monkeypatch.setattr(db, "load_supervision_bdd", fake_supervision)
    monkeypatch.setattr(db, "assembly_has_supra", lambda *args, **kwargs: False)


@pytest.fixture
def hybrid(monkeypatch):
    """Link a constant 1 Hz Hybrid I_BOB current to every Pupitre file."""

    def fake_current(source, housing, assembly, start, end):
        timestamps = pd.date_range(pd.Timestamp(start).floor("s"), end, freq="1s")
        return pd.DataFrame({"timestamp": timestamps, "I_BOB": np.full(len(timestamps), 7000.0)})

    monkeypatch.setattr(db, "assembly_has_supra", lambda *args, **kwargs: True)
    monkeypatch.setattr(db, "get_hybrid_khz_source", lambda *args, **kwargs: "kHz/2025-12-02")
    monkeypatch.setattr(db, "load_hybrid_supra_current", fake_current)


def _menus(prefix, file, saved=None, pending=None):
    """Run the sensor-menu callback; *saved* maps a group to its checked sensors."""
    saved = saved or {}
    output = (
        f"..{_id(prefix, 'sensors-selectors-container')}.children..."
        f"{_id(prefix, 'pending-auto-plot')}.data.."
    )
    checklist = _id(prefix, "group-sensors-checklist")
    ids = [{"type": checklist, "index": group} for group in saved]
    blocks, left_pending = _call(
        output, [file, ASSEMBLY, list(saved.values()), ids, pending, *_selected_db(prefix)]
    )
    assert left_pending == []
    return blocks


def _figures(prefix, file, checked, triggered, relayout=None, x="timestamp"):
    """Run the figure callback; *checked* maps a group to its checked sensors."""
    output = json.dumps(
        {"index": ["ALL"], "type": _id(prefix, "dynamic-graph")}, separators=(",", ":")
    )
    checklist = _id(prefix, "group-sensors-checklist")
    ids = [{"type": checklist, "index": group} for group in checked]
    args = [
        file, ASSEMBLY, x, list(checked.values()), ids, "raw data", 0, [relayout], None,
        *_selected_db(prefix),
    ]
    return _call(f"{output}.figure", args, triggered)


def _download(prefix, file, group, sensors, relayout=None, x="timestamp"):
    """Run the CSV download callback for one group."""
    checklist = {"type": _id(prefix, "group-sensors-checklist"), "index": group}
    graph = {"type": _id(prefix, "dynamic-graph"), "index": group}
    args = [
        [1], file, ASSEMBLY, x, [sensors], [checklist], [relayout], [graph], *_selected_db(prefix)
    ]
    return _call(
        f"{prefix}-download-data.data", args, {"type": f"{prefix}-download-btn", "index": group}
    )


# --- File, Overview/Archive and Signal Stats viewers ---


@pytest.mark.parametrize("prefix", VIEWERS)
def test_menus_check_the_field_on_first_load(prefix):
    checklists = _checklists(_menus(prefix, PUPITRE, pending=["Field", "Champ_magn"]))
    assert checklists["Magnetic_Field"].value == ["Field"]
    assert checklists["Courants_Alimentations"].value == []


@pytest.mark.parametrize("prefix", VIEWERS)
def test_menus_keep_checked_sensors(prefix):
    checklists = _checklists(_menus(prefix, PUPITRE, saved={"Hydraulics": ["FlowH"]}))
    assert checklists["Hydraulics"].value == ["FlowH"]
    assert checklists["Magnetic_Field"].value == []


@pytest.mark.parametrize("prefix, expected", [("fv", True), ("opv", True), ("sv", False)])
def test_menus_supervision_groups(prefix, expected):
    checklists = _checklists(_menus(prefix, PUPITRE))
    assert ("Water_Resistivity" in checklists) is expected
    values = [option["value"] for option in checklists["Refroidissement"].options]
    assert ("supervision:teb" in values) is expected


@pytest.mark.parametrize("prefix, expected", [("fv", True), ("opv", False), ("sv", False)])
def test_menus_hybrid_option(prefix, expected, hybrid):
    checklists = _checklists(_menus(prefix, PUPITRE))
    values = [option["value"] for option in checklists["Courants_Alimentations"].options]
    assert ("hybrid:I_BOB" in values) is expected


@pytest.mark.parametrize("prefix", VIEWERS)
def test_figures_one_per_group(prefix):
    checked = {"Magnetic_Field": ["Field"], "Hydraulics": []}
    field, empty = _figures(prefix, PUPITRE, checked, _id(prefix, "file"))
    assert len(field.data) == 1
    assert len(field.data[0].x) == 357
    assert len(empty.data) == 0
    assert empty.layout.annotations[0].text == "Check a sensor to display its curve"


@pytest.mark.parametrize("prefix", VIEWERS)
def test_figures_keep_zoom_except_on_new_file(prefix):
    relayout = {"xaxis.range[0]": ZOOM[0], "xaxis.range[1]": ZOOM[1]}
    checked = {"Magnetic_Field": ["Field"]}
    checklist = {"type": _id(prefix, "group-sensors-checklist"), "index": "Magnetic_Field"}
    for triggered in (checklist, _id(prefix, "downsampling"), f"{prefix}-style-version"):
        (fig,) = _figures(prefix, PUPITRE, checked, triggered, relayout)
        assert list(fig.layout.xaxis.range) == ZOOM
    (fig,) = _figures(prefix, PUPITRE, checked, _id(prefix, "file"), relayout)
    assert fig.layout.xaxis.range is None


@pytest.mark.parametrize("prefix", ["fv", "opv"])
def test_figures_supervision_trace(prefix):
    checked = {"Refroidissement": ["teb", "supervision:teb"]}
    (fig,) = _figures(prefix, PUPITRE, checked, _id(prefix, "file"))
    assert len(fig.data) == 2
    assert fig.data[1].name == "teb [SUPERVISION]"


@pytest.mark.parametrize("sensors", [["Idcct1", "hybrid:I_BOB"], ["hybrid:I_BOB"]])
def test_csv_includes_the_hybrid_current(hybrid, sensors):
    df = _csv(_download("fv", PUPITRE, "Courants_Alimentations", sensors))
    assert df.columns.tolist() == ["timestamp", "file", "sensor", "value [A]"]
    i_bob = df[df["sensor"] == "I_BOB [Hybrid]"]
    assert set(i_bob["file"]) == {"Hybrid"}
    assert set(i_bob["value [A]"].dropna()) == {7000.0}
    if len(sensors) > 1:  # one value per row of the pupitre file
        assert i_bob["timestamp"].tolist() == df.loc[df["sensor"] == "Idcct1", "timestamp"].tolist()


def test_csv_hybrid_current_follows_the_zoom(hybrid):
    zoom = {"xaxis.range": ["2025-12-02 14:35:00", "2025-12-02 14:36:00"]}
    df = _csv(_download("fv", PUPITRE, "Courants_Alimentations", ["hybrid:I_BOB"], relayout=zoom))
    assert (df["timestamp"].min(), df["timestamp"].max()) == ("2025-12-02 13:35:00", "2025-12-02 13:36:00")


def test_hybrid_data_come_from_the_selected_database(hybrid, monkeypatch):
    """Not from the default one: another database may have other records."""
    used = []
    monkeypatch.setattr(db, "assembly_has_supra", lambda _assembly, db_path=None: used.append(db_path) or True)
    monkeypatch.setattr(
        db, "get_hybrid_khz_source", lambda _housing, _file, db_path=None: used.append(db_path) or "kHz/2025-12-02"
    )
    _menus("fv", PUPITRE)
    assert used == [DATABASE, DATABASE]
    _figures("fv", PUPITRE, {"Courants_Alimentations": ["hybrid:I_BOB"]}, _id("fv", "file"))
    assert used == [DATABASE] * 3


def test_figures_hybrid_trace(hybrid):
    checked = {"Courants_Alimentations": ["Idcct1", "hybrid:I_BOB"]}
    (fig,) = _figures("fv", PUPITRE, checked, _id("fv", "file"))
    assert len(fig.data) == 2
    assert fig.data[1].name == "I_BOB [Hybrid]"


@pytest.mark.parametrize("prefix", VIEWERS)
def test_csv_tidy_columns_and_zoom(prefix):
    full = _download(prefix, PUPITRE, "Magnetic_Field", ["Field"])
    assert full["filename"] == f"{PUPITRE}_Magnetic_Field.csv"
    full_df = _csv(full)
    assert list(full_df.columns) == ["timestamp", "file", "sensor", "value [T]"]
    assert set(full_df["sensor"]) == {"Field"}

    zoomed = _csv(
        _download(prefix, PUPITRE, "Magnetic_Field", ["Field"], relayout={"xaxis.range": ZOOM})
    )
    timestamps = pd.to_datetime(zoomed["timestamp"])
    assert 0 < len(zoomed) < len(full_df)
    assert timestamps.min() >= ZOOM_UTC[0]
    assert timestamps.max() <= ZOOM_UTC[1]


@pytest.mark.parametrize("prefix", ["fv", "opv"])
def test_csv_supervision_rows(prefix):
    df = _csv(_download(prefix, PUPITRE, "Refroidissement", ["teb", "supervision:teb"]))
    assert set(zip(df["file"], df["sensor"], strict=True)) == {
        (PUPITRE, "teb"),
        ("SUPERVISION", "teb [SUPERVISION]"),
    }


@pytest.mark.parametrize("prefix", VIEWERS)
def test_csv_nothing_checked(prefix):
    with pytest.raises(PreventUpdate):
        _download(prefix, PUPITRE, "Magnetic_Field", [])


# --- Overview records, Defaults & Spikes ---


@pytest.fixture
def record_db(tmp_path):
    """A DuckDB file with one overview record made of the sample files."""
    path = str(tmp_path / "records.duckdb")
    sources = [
        "sources_overview", "sources_archive", "sources_pupitre", "sources_default",
        "sources_spike", "sources_hybrid_kHz", "sources_hybrid_rms",
        "sources_hybrid_trigger", "sources_hybrid_vprocess",
    ]
    with duckdb.connect(path) as con:
        con.execute(
            "CREATE TABLE overview_records (filename VARCHAR, housing VARCHAR, "
            "assembly_name VARCHAR, t0 TIMESTAMP, duration DOUBLE, "
            + ", ".join(f"{name} VARCHAR[]" for name in sources)
            + ")"
        )
        con.execute(
            "INSERT INTO overview_records VALUES "
            "('rec', 'M9', ?, '2025-12-02 13:30:46', 1200, ?, ?, ?, [], [], [], [], [], [])",
            [ASSEMBLY, [OVERVIEW], [ARCHIVE], [PUPITRE]],
        )
    return path


def _record_groups(prefix, record, db_path):
    """Run the group callback of a record page, without archive or incident files."""
    base = RECORD_PAGES[prefix]
    output = (
        f"..{base}-groups-container.children...{base}-missing-banner.children..."
        f"{base}-group-entries.data.."
    )
    args = [record, db_path, [], []] if prefix == "ov" else [record, None, db_path, []]
    return _call(output, args)


@pytest.mark.parametrize("prefix", RECORD_PAGES)
def test_record_groups_check_the_field(prefix, record_db):
    blocks, banner, entries = _record_groups(prefix, "rec", record_db)
    checklists = _checklists(blocks)
    assert banner == ""
    assert list(checklists) == list(entries)
    assert len(checklists["Magnetic_Field"].value) == 1
    assert [block.open for block in blocks if block.open] == [True]


@pytest.mark.parametrize("prefix", RECORD_PAGES)
def test_record_groups_unknown_record(prefix, record_db):
    blocks, banner, entries = _record_groups(prefix, "nope", record_db)
    assert (blocks, entries) == ([], {})
    assert banner == "This overview record was not found."


@pytest.mark.parametrize("prefix", RECORD_PAGES)
def test_record_csv_has_both_sources_in_the_zoom(prefix, record_db):
    blocks, _, entries = _record_groups(prefix, "rec", record_db)
    group = "Magnetic_Field"
    checked = _checklists(blocks)[group].value
    common = [
        [checked], [{"type": f"{prefix}-group-sensors-checklist", "index": group}],
        [{"xaxis.range": ZOOM}], [{"type": f"{prefix}-dynamic-graph", "index": group}],
    ]
    if prefix == "ov":
        args = [[1], "rec", "timestamp", record_db, [], [], entries, *common]
    else:
        args = [[1], "rec", None, "timestamp", record_db, [], entries, *common]
    payload = _call(
        f"{prefix}-download-data.data", args, {"type": f"{prefix}-download-btn", "index": group}
    )
    assert payload["filename"] == "Magnetic_Field.csv"
    df = _csv(payload)
    assert list(df.columns) == ["timestamp", "file", "sensor", "value [T]"]
    assert set(df["sensor"]) == {"Field", "Champ_magn"}
    timestamps = pd.to_datetime(df["timestamp"], format="ISO8601")
    assert timestamps.min() >= ZOOM_UTC[0]
    assert timestamps.max() <= ZOOM_UTC[1]
