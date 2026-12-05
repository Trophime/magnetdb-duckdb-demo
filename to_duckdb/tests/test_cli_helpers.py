"""
Tests for magnetdb_duckdb.cli_helpers.
"""

import os
from pathlib import Path

import pytest

from magnetdb_duckdb.cli_helpers import (
    compress_regimes,
    get_experiment,
    get_magnet_parts,
    latest_db,
    open_db,
    resolve_record_path,
    sanitize_filename,
)


def _touch(path: Path, mtime: float) -> None:
    path.write_bytes(b"")
    os.utime(path, (mtime, mtime))


def test_latest_db_picks_newest_magnetdb_file(tmp_path):
    _touch(tmp_path / "magnetdb-2026-11-10.duckdb", 1000)
    _touch(tmp_path / "magnetdb-2026-11-16-m8hybrid.duckdb", 2000)
    _touch(tmp_path / "magnetdb-2026-11-05.duckdb", 1500)
    _touch(tmp_path / "test-magnetdb.duckdb", 9000)
    _touch(tmp_path / "magnetdb-2026-11-16.duckdb.bak-20261204", 9000)
    assert latest_db(tmp_path) == tmp_path / "magnetdb-2026-11-16-m8hybrid.duckdb"


def test_latest_db_none_when_no_match(tmp_path):
    _touch(tmp_path / "test-magnetdb.duckdb", 1000)
    assert latest_db(tmp_path) is None


def test_open_db_exits_on_missing_file(tmp_path, capsys):
    with pytest.raises(SystemExit) as exc:
        open_db(tmp_path / "missing.duckdb")
    assert exc.value.code == 1
    assert "does not exist" in capsys.readouterr().out


def test_open_db_exits_when_no_db_found(capsys):
    with pytest.raises(SystemExit):
        open_db(None)
    assert "pass --db" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("2019.02.15 - 14:48:30.txt", "srv-data-install/M10/2019.02.15 - 14:48:30.txt"),
        ("M10_Overview_200206-1428.tdms", "pbsurv/M10/Overview/M10_Overview_200206-1428.tdms"),
        ("M9_Archive_200206-1428.tdms", "pbsurv/M9/Fichiers_Archive/M9_Archive_200206-1428.tdms"),
    ],
)
def test_resolve_record_path_known_layouts(tmp_path, name, expected):
    assert resolve_record_path(name, "M10", tmp_path) == (tmp_path / expected, expected)


@pytest.mark.parametrize("name", ["M10_Unknown_200206-1428.tdms", "notes.csv"])
def test_resolve_record_path_unknown_layout(tmp_path, name):
    assert resolve_record_path(name, "M10", tmp_path) is None


def test_resolve_record_path_absolute_under_base(tmp_path):
    path = tmp_path / "pbsurv" / "M10" / "x.tdms"
    assert resolve_record_path(str(path), "M10", tmp_path) == (path, "pbsurv/M10/x.tdms")


def test_get_experiment(con_populated):
    con_populated.execute(
        "INSERT INTO experiments (id, name, file, assembly_name) "
        "VALUES (7, 'exp', 'exp.txt', 'ASSEMBLY_01')"
    )
    assert get_experiment(con_populated, "exp") == {
        "id": 7, "file": "exp.txt", "assembly_name": "ASSEMBLY_01", "housing": "M10",
    }
    assert get_experiment(con_populated, "missing") is None


def test_get_magnet_parts(con_populated):
    assert get_magnet_parts(con_populated, "MAG_01") == ["HELIX_01", "RING_01"]
    assert get_magnet_parts(con_populated, "MAG_01", coil_only=True) == ["HELIX_01"]


def test_sanitize_filename():
    assert sanitize_filename("2019.06.19 - 17:00:45") == "2019.06.19_-_17_00_45"


@pytest.mark.parametrize(
    ("regimes", "expected"),
    [
        ("PUPUPUPD", "(PU)3PD"),
        ("PUPU", "PUPU"),
        ("PUPDPUPDPUPD", "(PUPD)3"),
        ("P", "P"),
    ],
)
def test_compress_regimes(regimes, expected):
    assert compress_regimes(regimes) == expected
