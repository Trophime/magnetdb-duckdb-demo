"""check_overview_records.py — checks, lags and tags of overview records."""

import json

import duckdb
import pytest

from magnetdb_duckdb import check_overview_records
from magnetdb_duckdb.etl_spec import FIELD_SCALE_TAG, add_rule
from tests.test_file_context import build_db

ASSEMBLY = "M9_A260602_00"
RECORD = "M9_Overview_260610-1000"
OVERVIEW = f"{RECORD}.tdms"
PUPITRE = ["2026.06.10 - 10:00:00.txt", "2026.06.10 - 10:05:00.txt"]


def _setup(tmp_path, missing=False):
    db = tmp_path / "test.duckdb"
    records = tmp_path / "records"
    con = build_db(str(db))
    files = {f"pbsurv/M9/Overview/{OVERVIEW}": "Overview"}
    files.update({f"srv-data-install/M9/{name}": "Pupitre" for name in PUPITRE})
    for rel, kind in files.items():
        con.execute(
            "INSERT INTO operationaldata (name, file, assembly_name, type) VALUES (?, ?, ?, ?)",
            [rel.rsplit("/", 1)[-1], rel, ASSEMBLY, kind],
        )
        if missing and kind == "Pupitre":
            continue
        (records / rel).parent.mkdir(parents=True, exist_ok=True)
        (records / rel).write_text("x")
    rows = [
        # in scope
        (RECORD, [OVERVIEW], PUPITRE, None, '{"timeshift_seconds": 1.0}'),
        # no pupitre file, merged: out of scope
        ("M9_Overview_260610-1200", ["M9_Overview_260610-1200.tdms"], [], None, "{}"),
        ("M9_Overview_260610-1300", [OVERVIEW], PUPITRE, RECORD, "{}"),
    ]
    for filename, overview, pupitre, merged, sync in rows:
        con.execute(
            "INSERT INTO overview_records (filename, assembly_name, housing, t0, sources_overview, "
            "sources_pupitre, merged_into, sync_info) VALUES (?, ?, 'M9', '2026-06-10 08:00:00', "
            "?, ?, ?, ?)",
            [filename, ASSEMBLY, overview, pupitre, merged, sync],
        )
    add_rule(con, "U_A1_vs_A2", "Tension_A1 - Tension_A2", "max_abs", 1.0, housing="M9",
             applies_to="overview_records")
    add_rule(con, "A1_vs_A2", "Idcct1 - Idcct2", "p99_abs", 280.0, housing="M9")
    con.close()
    return db, records


@pytest.fixture()
def fake_check(monkeypatch):
    calls = []

    def fake(record, rules, **kwargs):
        calls.append((record, rules, kwargs))
        checks = [
            {"kind": "cross", "name": "Field_scale", "value": 0.02, "tol": 0.005, "ok": False},
            {"kind": "cross", "name": "Field_time", "value": 0.01, "tol": 0.05, "ok": True},
        ]
        lags = {name: {"lag_s": 33.0, "method": "least_squares", "reference": "Idcct1/Courant_A1"}
                for name in PUPITRE}
        return checks, lags

    monkeypatch.setattr(check_overview_records, "check_overview_record", fake)
    return calls


def _row(db, filename=RECORD):
    with duckdb.connect(str(db), read_only=True) as con:
        checks, checked_at, sync = con.execute(
            "SELECT checks, checked_at, sync_info FROM overview_records WHERE filename = ?",
            [filename],
        ).fetchone()
        tags = con.execute(
            "SELECT tag, rule FROM record_tags WHERE record_table = 'overview_records' "
            "AND record_key = ?",
            [filename],
        ).fetchall()
    return json.loads(checks), checked_at, json.loads(sync), tags


def test_checks_lags_and_tags_recorded(tmp_path, fake_check):
    db, records = _setup(tmp_path)
    results = check_overview_records.check_records(
        str(db), records_base=str(records), verbose=False
    )
    assert results == {"checked": 1, "skipped": 0, "missing": 0}

    checks, checked_at, sync, tags = _row(db)
    assert [c["name"] for c in checks] == ["Field_scale", "Field_time"]
    assert checked_at is not None
    assert sync["timeshift_seconds"] == 1.0  # other keys kept
    assert sync["pupitre_lags"][PUPITRE[0]]["lag_s"] == 33.0
    assert tags == [(FIELD_SCALE_TAG, "Field_scale")]

    ((record, rules, _),) = fake_check
    assert record.filename == RECORD and record.housing == "M9"
    assert record.sources.overview == [str(records / "pbsurv/M9/Overview" / OVERVIEW)]
    assert record.sources.pupitre == [str(records / "srv-data-install/M9" / n) for n in PUPITRE]
    assert [r["name"] for r in rules] == ["U_A1_vs_A2"]  # overview rules only


def test_tolerances_passed_through(tmp_path, fake_check):
    db, records = _setup(tmp_path)
    check_overview_records.check_records(
        str(db), records_base=str(records), verbose=False,
        min_field=2.0, scale_tol=0.01, time_tol=0.1,
    )
    ((_, _, kwargs),) = fake_check
    assert kwargs == {"min_field": 2.0, "scale_tol": 0.01, "time_tol": 0.1}


def test_checked_records_skipped_unless_recheck(tmp_path, fake_check):
    db, records = _setup(tmp_path)
    check_overview_records.check_records(str(db), records_base=str(records), verbose=False)
    again = check_overview_records.check_records(str(db), records_base=str(records), verbose=False)
    assert again == {"checked": 0, "skipped": 1, "missing": 0}
    forced = check_overview_records.check_records(
        str(db), records_base=str(records), recheck=True, verbose=False
    )
    assert forced["checked"] == 1


def test_assembly_filter(tmp_path, fake_check):
    db, records = _setup(tmp_path)
    results = check_overview_records.check_records(
        str(db), assembly="M9_B", records_base=str(records), verbose=False
    )
    assert results == {"checked": 0, "skipped": 0, "missing": 0}


def test_missing_file_left_unchecked(tmp_path, fake_check):
    db, records = _setup(tmp_path, missing=True)
    results = check_overview_records.check_records(
        str(db), records_base=str(records), verbose=False
    )
    assert results == {"checked": 0, "skipped": 0, "missing": 1}
    checks, checked_at, _, _ = _row(db)
    assert (checks, checked_at) == ([], None)


def test_load_error_recorded_without_tags(tmp_path, monkeypatch):
    def boom(record, rules, **kwargs):
        raise OSError("cannot read")

    monkeypatch.setattr(check_overview_records, "check_overview_record", boom)
    db, records = _setup(tmp_path)
    check_overview_records.check_records(str(db), records_base=str(records), verbose=False)
    checks, checked_at, sync, tags = _row(db)
    assert checks == [{"kind": "load", "reason": "OSError: cannot read", "ok": None}]
    assert checked_at is not None
    assert sync == {"timeshift_seconds": 1.0}
    assert tags == []
