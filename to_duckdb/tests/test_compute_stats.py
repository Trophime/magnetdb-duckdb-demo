"""Tests for compute_scalars() in compute_exp_stats.py / compute_op_stats.py, and file_stats.load_file()."""

import errno

import pandas as pd
import polars as pl
import pytest
from pint import DimensionalityError
from python_magnetrun.magnetdata_base import _make_ureg

from magnetdb_duckdb.compute_exp_stats import compute_scalars as compute_exp_scalars
from magnetdb_duckdb.compute_op_stats import compute_scalars as compute_op_scalars
from magnetdb_duckdb.file_stats import load_file

_SCALAR_FNS = [compute_exp_scalars, compute_op_scalars]

_PUPITRE_BODY = (
    "Date\tTime\tField\n"
    "2018.02.21\t10:18:55\t0.0\n"
    "2018.02.21\t10:18:56\t1.5\n"
)


def _make_df() -> pd.DataFrame:
    # 1 MW held constant for 10 s of dt → 1e7 J of true energy.
    return pd.DataFrame(
        {
            "Field": [0.0, 0.0],
            "Ptot": [1.0, 1.0],
            "dt": [10.0, 10.0],
        }
    )


@pytest.mark.parametrize("compute_scalars", _SCALAR_FNS)
def test_energy_j_is_joules_with_unknown_units(compute_scalars):
    scalars = compute_scalars(_make_df())
    assert scalars["energy_j"] == 2.0e7


@pytest.mark.parametrize("compute_scalars", _SCALAR_FNS)
def test_energy_j_uses_declared_field_unit(compute_scalars):
    # Same "1.0" Ptot values, but now declared as kW instead of the assumed
    # MW fallback → energy should come out 1000x smaller.
    ureg = _make_ureg()
    units = {"Ptot": ("Power", ureg.kilowatt)}
    scalars = compute_scalars(_make_df(), units=units)
    assert scalars["energy_j"] == pytest.approx(2.0e7 / 1000)


@pytest.mark.parametrize("compute_scalars", _SCALAR_FNS)
def test_energy_j_rejects_incompatible_declared_unit(compute_scalars):
    ureg = _make_ureg()
    units = {"Ptot": ("I", ureg.ampere)}
    with pytest.raises(DimensionalityError):
        compute_scalars(_make_df(), units=units)


@pytest.mark.parametrize("compute_scalars", _SCALAR_FNS)
def test_field_on_counts_both_polarities(compute_scalars):
    """Field on means |Field| > 0.1 T: a reversed magnet is on, a small negative offset is not."""
    df = pd.DataFrame({"Field": [-2.0, -0.05, 3.0, 0.05], "dt": [1.0, 10.0, 100.0, 1000.0]})
    scalars = compute_scalars(df)
    assert scalars["duration_field_on_s"] == 101.0
    assert scalars["duration_s"] == 1111.0


def test_op_scalars_store_teb_and_bp_sample_means_and_counts():
    """teb/BP plain means over non-NaN samples, with counts to weight several files."""
    df = _make_df().assign(teb=[10.0, float("nan")], BP=[2.0, 4.0])
    scalars = compute_op_scalars(df)
    assert scalars["teb_mean"] == 10.0
    assert scalars["teb_count"] == 1
    assert scalars["bp_mean"] == 3.0
    assert scalars["bp_count"] == 2


def test_op_scalars_skip_teb_and_bp_when_absent():
    scalars = compute_op_scalars(_make_df())
    assert not {"teb_mean", "teb_count", "bp_mean", "bp_count"} & set(scalars)


def test_op_scalar_units_for_teb_and_bp():
    from magnetdb_duckdb.config import SCALAR_CHANNEL_UNITS

    assert SCALAR_CHANNEL_UNITS["teb_mean"] == "degC"
    assert SCALAR_CHANNEL_UNITS["bp_mean"] == "bar"
    assert SCALAR_CHANNEL_UNITS["teb_count"] == "dimensionless"
    assert SCALAR_CHANNEL_UNITS["bp_count"] == "dimensionless"


class _FakePolarsMagnetData:
    """Mimics PolarsMagnetData: ``.Data`` is a polars frame."""

    def __init__(self):
        self.Data = pl.DataFrame(
            {
                "Date": ["2018.02.21", "2018.02.21"],
                "Time": ["10:18:55", "10:18:56"],
                "Field": [0.0, 1.5],
            }
        )
        self.units = {}

    def Units(self):  # noqa: N802
        pass


def _failing_load(_filename):
    raise RuntimeError("reader unavailable")


def test_load_file_converts_polars_data(tmp_path, monkeypatch):
    # Content unreadable by the pandas fallback: only the fake reader yields Field.
    path = tmp_path / "2018.02.21 - 10:18:54.txt"
    path.write_text("not a pupitre file\n")
    monkeypatch.setattr(
        "python_magnetrun.magnetdata.load_magnetdata",
        lambda _filename: _FakePolarsMagnetData(),
    )
    result = load_file(path)
    assert result is not None
    df, _ = result
    assert isinstance(df, pd.DataFrame)
    assert df["Field"].tolist() == [0.0, 1.5]
    assert df["dt"].tolist() == [0.0, 1.0]


def test_load_file_fallback_skips_preamble(tmp_path, monkeypatch):
    path = tmp_path / "2018.02.21 - 10:18:54.txt"
    path.write_text("16\tM15061601\n" + _PUPITRE_BODY)
    monkeypatch.setattr("python_magnetrun.magnetdata.load_magnetdata", _failing_load)
    df, _ = load_file(path)
    assert df["Field"].tolist() == [0.0, 1.5]


def test_load_file_fallback_without_preamble(tmp_path, monkeypatch):
    path = tmp_path / "2018.02.21 - 10:18:54.txt"
    path.write_text(_PUPITRE_BODY)
    monkeypatch.setattr("python_magnetrun.magnetdata.load_magnetdata", _failing_load)
    df, _ = load_file(path)
    assert df["Field"].tolist() == [0.0, 1.5]


def test_load_file_fallback_drops_stale_tail(tmp_path, monkeypatch):
    # Crash tail as in M10 "2024.12.05 - 11:16:02.txt": NUL padding, then older rows.
    path = tmp_path / "2018.02.21 - 10:18:54.txt"
    path.write_bytes(
        (
            "16\tM15061601\n"
            + _PUPITRE_BODY
            + "\x00" * 64
            + ".0\t182.4\n"
            + "2014.07.27\t22:38:31\t22.2"
        ).encode("utf-8")
    )
    monkeypatch.setattr("python_magnetrun.magnetdata.load_magnetdata", _failing_load)
    df, _ = load_file(path)
    assert df["Field"].tolist() == [0.0, 1.5]


def test_load_file_reraises_io_error_while_reading(tmp_path, monkeypatch):
    # rclone drop mid-read: both readers hit EIO; must not pass for a bad file.
    path = tmp_path / "2018.02.21 - 10:18:54.txt"
    path.write_text(_PUPITRE_BODY)

    def _eio(*_args, **_kwargs):
        raise OSError(errno.EIO, "Input/output error")

    monkeypatch.setattr("python_magnetrun.magnetdata.load_magnetdata", _eio)
    monkeypatch.setattr("builtins.open", _eio)
    with pytest.raises(OSError) as exc:
        load_file(path)
    assert exc.value.errno == errno.EIO


def test_get_experiments_skips_unreadable_and_single_row(tmp_path):
    import duckdb

    from magnetdb_duckdb.commands.loading import _add_assembly as add_assembly
    from magnetdb_duckdb.commands.loading import _add_magnet as add_magnet
    from magnetdb_duckdb.compute_exp_stats import get_experiments
    from tests.conftest import ASSEMBLY_JSON, MAGNET_JSON

    db = tmp_path / "test.duckdb"
    add_magnet(MAGNET_JSON, db)
    add_assembly(ASSEMBLY_JSON, db)
    assembly = ASSEMBLY_JSON["name"]
    with duckdb.connect(str(db)) as con:
        con.execute("DELETE FROM experiments WHERE assembly_name = ?", [assembly])
        con.execute(
            "INSERT INTO experiments (id, name, file, assembly_name, file_integrity, file_checks) VALUES "
            "(1, 'a', 'a.txt', ?, 'ok', '{\"rows_read\": 10}'), "
            "(2, 'b', 'b.txt', ?, 'unreadable', '{\"reason\": \"no data rows\"}'), "
            "(3, 'c', 'c.txt', ?, NULL, '{}'), "
            "(4, 'd', 'd.txt', ?, 'truncated', '{\"rows_read\": 3}'), "
            "(5, 'e', 'e.txt', ?, 'ok', '{\"rows_read\": 1}'), "
            "(6, 'f', 'f.txt', ?, 'ok', '{\"rows_read\": 2}')",
            [assembly] * 6,
        )
        files = get_experiments(con, assembly)["file"].tolist()
    # unreadable (b) and single-row (e) files have no statistics to compute
    assert files == ["a.txt", "c.txt", "d.txt", "f.txt"]
