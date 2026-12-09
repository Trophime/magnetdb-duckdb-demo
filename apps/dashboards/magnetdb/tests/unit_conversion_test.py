import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pint

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import magnetdb_plot as plot


class _FakeMrun:
    """Minimal getUnit()-only stand-in for MagnetRun, for unit-conversion tests."""

    def __init__(self, units):
        self._units = units

    def getUnit(self, key):
        if key not in self._units:
            raise RuntimeError(f"no unit for {key!r}")
        return self._units[key]


def test_convert_values_to_unit_compatible():
    ureg = pint.UnitRegistry()
    from_unit = ureg.Unit("meter ** 3 / hour")
    to_unit = ureg.Unit("liter / second")
    values = np.array([3.6, 7.2])
    result = plot.convert_values_to_unit(values, from_unit, to_unit)
    np.testing.assert_allclose(result, [1.0, 2.0])


def test_convert_values_to_unit_incompatible_returns_unchanged():
    ureg = pint.UnitRegistry()
    from_unit = ureg.Unit("meter")
    to_unit = ureg.Unit("second")
    values = np.array([1.0, 2.0])
    result = plot.convert_values_to_unit(values, from_unit, to_unit)
    np.testing.assert_array_equal(result, values)


def test_convert_values_to_unit_none_is_noop():
    values = np.array([1.0, 2.0])
    assert plot.convert_values_to_unit(values, None, None) is values


def test_group_display_unit_applies_override():
    ureg = pint.UnitRegistry()
    mrun = _FakeMrun({"debitbrut": ("Q", ureg.Unit("meter ** 3 / hour"))})
    symbol, unit = plot.group_display_unit(mrun, "Hydraulics", "debitbrut")
    assert symbol == "Q"
    assert unit == ureg.Unit("liter / second")


def test_group_display_unit_applies_override_magnetic_field():
    ureg = pint.UnitRegistry()
    mrun = _FakeMrun({"Champ_magn": ("B", ureg.Unit("millitesla"))})
    symbol, unit = plot.group_display_unit(mrun, "Magnetic_Field", "Champ_magn")
    assert symbol == "B"
    assert unit == ureg.Unit("tesla")


def test_group_display_unit_uses_native_group_for_cross_format_match():
    """Regression test: a cross-format-matched sensor (e.g. Champ_magn) is
    keyed under its own native tdms group ("Courants_Alimentations/Champ_magn"),
    not the display block's pupitre-named group ("Magnetic_Field/Champ_magn").
    Without native_group, resolution must fail (reproducing the "0 to 30000 T"
    bug); with it, the override must still apply correctly."""
    ureg = pint.UnitRegistry()
    mrun = _FakeMrun({"Courants_Alimentations/Champ_magn": ("B", ureg.Unit("millitesla"))})

    symbol, unit = plot.group_display_unit(mrun, "Magnetic_Field", "Champ_magn")
    assert (symbol, unit) == (None, None)

    symbol, unit = plot.group_display_unit(
        mrun, "Magnetic_Field", "Champ_magn", native_group="Courants_Alimentations"
    )
    assert symbol == "B"
    assert unit == ureg.Unit("tesla")


def test_group_display_unit_no_override_keeps_native_unit():
    ureg = pint.UnitRegistry()
    native_unit = ureg.Unit("bar")
    mrun = _FakeMrun({"Pcoil1": ("P", native_unit)})
    symbol, unit = plot.group_display_unit(mrun, "Pressures_Hydraulics", "Pcoil1")
    assert symbol == "P"
    assert unit == native_unit


def test_format_sensor_label_with_symbol_and_unit():
    ureg = pint.UnitRegistry()
    label = plot.format_sensor_label("debitbrut", "Q", ureg.Unit("liter / second"))
    assert label == "debitbrut (Q [l/s])"


def test_format_sensor_label_symbol_only():
    assert plot.format_sensor_label("debitbrut", "Q", None) == "debitbrut (Q)"


def test_format_sensor_label_no_symbol():
    assert plot.format_sensor_label("debitbrut", None, None) == "debitbrut"


def test_create_annotated_plot_forces_group_unit():
    ureg = pint.UnitRegistry()
    mrun_a = _FakeMrun({"debitbrut": ("Q", ureg.Unit("meter ** 3 / hour"))})
    mrun_b = _FakeMrun({"FlowH": ("Q", ureg.Unit("liter / second"))})

    df_a = pd.DataFrame({"t": [0.0, 1.0], "debitbrut": [3.6, 7.2]})
    df_b = pd.DataFrame({"t": [0.0, 1.0], "FlowH": [1.0, 2.0]})

    files_data = [
        {"file": "a.txt", "df": df_a, "sensors": ["debitbrut"], "mrun": mrun_a},
        {"file": "b.txt", "df": df_b, "sensors": ["FlowH"], "mrun": mrun_b},
    ]

    fig = plot.create_annotated_plot(files_data, "t", "none", group_name="Hydraulics")
    assert fig.layout.yaxis.title.text == "Q [l/s]"

    traces_by_name = {tr.name: tr for tr in fig.data}
    np.testing.assert_allclose(traces_by_name["debitbrut"].y, [1.0, 2.0])
    np.testing.assert_allclose(traces_by_name["FlowH"].y, [1.0, 2.0])


def test_display_values_converts_debitbrut_to_group_unit(monkeypatch):
    """CSV downloads must match the graph: debitbrut is m³/h in pupitre-defs,
    displayed in l/s for the Hydraulics group."""
    import magnetdb_analysis as db

    monkeypatch.chdir(Path(__file__).resolve().parent)
    mrun = db.load_mrun_object("2025.12.02 - 14:30:46.txt", "M9")
    df = db.group_data_pandas(mrun, "Hydraulics")
    _, target_unit = plot.group_display_unit(mrun, "Hydraulics", "debitbrut")

    debitbrut = plot.display_values(df["debitbrut"], mrun, "debitbrut", "Hydraulics", target_unit)
    np.testing.assert_allclose(debitbrut, df["debitbrut"].to_numpy() / 3.6)

    flow_b = plot.display_values(df["FlowB"], mrun, "FlowB", "Hydraulics", target_unit)
    np.testing.assert_allclose(flow_b, df["FlowB"].to_numpy())


def test_display_values_without_mrun_is_noop():
    values = np.array([1.0, 2.0])
    ureg = pint.UnitRegistry()
    assert plot.display_values(values, None, "teb", "Refroidissement", ureg.Unit("kelvin")) is values


def test_value_column_header():
    ureg = pint.UnitRegistry()
    assert plot.value_column_header(ureg.Unit("liter / second")) == "value [l/s]"
    assert plot.value_column_header(None) == "value"


def test_annotated_axis_unit_matches_annotated_plot():
    ureg = pint.UnitRegistry()
    mrun_a = _FakeMrun({"debitbrut": ("Q", ureg.Unit("meter ** 3 / hour"))})
    files_data = [
        {"file": "SUPERVISION", "df": None, "sensors": ["supervision:teb"], "mrun": None},
        {"file": "a.txt", "df": None, "sensors": ["debitbrut"], "mrun": mrun_a},
    ]
    ylabel, target_unit = plot.annotated_axis_unit(files_data, "Hydraulics")
    assert ylabel == "Q [l/s]"
    assert target_unit == ureg.Unit("liter / second")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"{name}: OK")


def test_thd_ratio_is_displayed_in_percent():
    """The THD in the files is a ratio: 0.056 is shown as 5.6 %."""
    from python_magnetrun.magnetdata_base import _make_ureg

    ureg = _make_ureg()
    mrun = _FakeMrun({"THD/THD_UHT1_R": ("THD", ureg.dimensionless)})
    symbol, unit = plot.group_display_unit(mrun, "THD", "THD_UHT1_R")
    assert (symbol, f"{unit:~P}") == ("THD", "%")
    values = plot.display_values(np.array([0.056]), mrun, "THD_UHT1_R", "THD", unit)
    np.testing.assert_allclose(values, [5.6])
    assert plot.value_column_header(unit) == "value [%]"
