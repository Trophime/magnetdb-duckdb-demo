"""Integration tests for magnetdb.py — the unified CLI entry point."""

import json
from datetime import datetime

import duckdb
import pytest

from magnetdb_duckdb.commands.loading import _add_assembly as add_assembly
from magnetdb_duckdb.commands.loading import _add_magnet as add_magnet
from magnetdb_duckdb.magnetdb import main
from tests.conftest import ASSEMBLY_JSON, MAGNET_JSON

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _count(db_path, table):
    with duckdb.connect(str(db_path), read_only=True) as con:
        return con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def _fetch_one(db_path, sql, params=None):
    with duckdb.connect(str(db_path), read_only=True) as con:
        return con.execute(sql, params or []).fetchone()


def _db_with_magnet(tmp_path):
    db = tmp_path / "test.duckdb"
    add_magnet(MAGNET_JSON, db)
    return db


def _db_with_assembly(tmp_path):
    db = _db_with_magnet(tmp_path)
    add_assembly(ASSEMBLY_JSON, db)
    return db


def _run(monkeypatch, *argv):
    monkeypatch.setattr("sys.argv", ["magnetdb", *argv])
    main()


# ---------------------------------------------------------------------------
# magnet add
# ---------------------------------------------------------------------------


def test_cli_magnet_add_creates_magnet(tmp_path, monkeypatch):
    json_path = tmp_path / "MAG_JSON.json"
    json_path.write_text(json.dumps(MAGNET_JSON))
    db_path = tmp_path / "test.duckdb"

    _run(monkeypatch, "magnet", "add", str(json_path), "--db", str(db_path))

    assert _count(db_path, "magnets") == 1
    assert _count(db_path, "parts") == 2
    assert _count(db_path, "materials") == 2


def test_cli_magnet_add_dry_run_writes_nothing(tmp_path, monkeypatch):
    json_path = tmp_path / "MAG_JSON.json"
    json_path.write_text(json.dumps(MAGNET_JSON))
    db_path = tmp_path / "test.duckdb"

    _run(monkeypatch, "magnet", "add", str(json_path), "--db", str(db_path), "--dry-run")

    assert not db_path.exists()


def test_cli_magnet_add_missing_json_exits(tmp_path, monkeypatch):
    with pytest.raises(SystemExit):
        _run(monkeypatch, "magnet", "add", str(tmp_path / "NOPE.json"),
             "--db", str(tmp_path / "test.duckdb"))


def test_cli_magnet_add_rejects_non_in_stock_part(tmp_path, monkeypatch, capsys):
    bad_json = {**MAGNET_JSON, "parts": [
        {**MAGNET_JSON["parts"][0], "status": "in_operation"},
        MAGNET_JSON["parts"][1],
    ]}
    json_path = tmp_path / "MAG_JSON.json"
    json_path.write_text(json.dumps(bad_json))
    db_path = tmp_path / "test.duckdb"

    with pytest.raises(SystemExit):
        _run(monkeypatch, "magnet", "add", str(json_path), "--db", str(db_path))

    assert "not 'in_stock'" in capsys.readouterr().out
    assert not db_path.exists()


# ---------------------------------------------------------------------------
# magnet view
# ---------------------------------------------------------------------------


def test_cli_magnet_view_list_all(tmp_path, monkeypatch, capsys):
    db = _db_with_magnet(tmp_path)
    _run(monkeypatch, "magnet", "view", "--db", str(db))
    assert "MAG_JSON" in capsys.readouterr().out


def test_cli_magnet_view_one(tmp_path, monkeypatch, capsys):
    db = _db_with_magnet(tmp_path)
    _run(monkeypatch, "magnet", "view", "MAG_JSON", "--db", str(db))
    out = capsys.readouterr().out
    assert "MAG_JSON" in out
    assert "H_JSON_01" in out


def test_cli_magnet_view_missing_db_exits(tmp_path, monkeypatch):
    with pytest.raises(SystemExit):
        _run(monkeypatch, "magnet", "view", "--db", str(tmp_path / "nope.duckdb"))


# ---------------------------------------------------------------------------
# magnet delete
# ---------------------------------------------------------------------------


def test_cli_magnet_delete_removes_magnet(tmp_path, monkeypatch):
    db = _db_with_magnet(tmp_path)
    _run(monkeypatch, "magnet", "delete", "MAG_JSON", "--db", str(db))
    assert _count(db, "magnets") == 0
    assert _count(db, "magnet_parts") == 0


def test_cli_magnet_delete_missing_db_exits(tmp_path, monkeypatch):
    with pytest.raises(SystemExit):
        _run(monkeypatch, "magnet", "delete", "MAG_JSON",
             "--db", str(tmp_path / "nope.duckdb"))


# ---------------------------------------------------------------------------
# magnet update
# ---------------------------------------------------------------------------


def test_cli_magnet_update_writes_descriptive_fields(tmp_path, monkeypatch):
    db = _db_with_magnet(tmp_path)
    json_path = tmp_path / "MAG_JSON_update.json"
    json_path.write_text(json.dumps({"name": "MAG_JSON", "design_office_reference": "NEW-REF"}))

    _run(monkeypatch, "magnet", "update", str(json_path), "--db", str(db))

    row = _fetch_one(db, "SELECT design_office_reference FROM magnets WHERE name = 'MAG_JSON'")
    assert row[0] == "NEW-REF"


def test_cli_magnet_update_dry_run_writes_nothing(tmp_path, monkeypatch):
    db = _db_with_magnet(tmp_path)
    json_path = tmp_path / "MAG_JSON_update.json"
    json_path.write_text(json.dumps({"name": "MAG_JSON", "design_office_reference": "NEW-REF"}))

    _run(monkeypatch, "magnet", "update", str(json_path), "--db", str(db), "--dry-run")

    row = _fetch_one(db, "SELECT design_office_reference FROM magnets WHERE name = 'MAG_JSON'")
    assert row[0] is None


def test_cli_magnet_update_missing_magnet_exits(tmp_path, monkeypatch):
    db = _db_with_magnet(tmp_path)
    json_path = tmp_path / "nope_update.json"
    json_path.write_text(json.dumps({"name": "NOPE", "design_office_reference": "X"}))

    with pytest.raises(SystemExit):
        _run(monkeypatch, "magnet", "update", str(json_path), "--db", str(db))


def test_cli_magnet_update_missing_json_exits(tmp_path, monkeypatch):
    db = _db_with_magnet(tmp_path)
    with pytest.raises(SystemExit):
        _run(monkeypatch, "magnet", "update", str(tmp_path / "NOPE.json"), "--db", str(db))


# ---------------------------------------------------------------------------
# assembly add
# ---------------------------------------------------------------------------


def test_cli_assembly_add_creates_assembly(tmp_path, monkeypatch):
    db = _db_with_magnet(tmp_path)
    json_path = tmp_path / "ASSEMBLY_JSON_01.json"
    json_path.write_text(json.dumps(ASSEMBLY_JSON))

    _run(monkeypatch, "assembly", "add", str(json_path), "--db", str(db))

    assert _count(db, "assemblies") == 1
    assert _count(db, "assembly_magnets") == 1
    assert _count(db, "experiments") == len(ASSEMBLY_JSON["records"])


def test_cli_assembly_add_dry_run_writes_nothing(tmp_path, monkeypatch):
    db = _db_with_magnet(tmp_path)
    json_path = tmp_path / "ASSEMBLY_JSON_01.json"
    json_path.write_text(json.dumps(ASSEMBLY_JSON))

    _run(monkeypatch, "assembly", "add", str(json_path), "--db", str(db), "--dry-run")

    assert _count(db, "assemblies") == 0


def test_cli_assembly_add_missing_json_exits(tmp_path, monkeypatch):
    db = _db_with_magnet(tmp_path)
    with pytest.raises(SystemExit):
        _run(monkeypatch, "assembly", "add", str(tmp_path / "NOPE.json"), "--db", str(db))


# ---------------------------------------------------------------------------
# assembly view
# ---------------------------------------------------------------------------


def test_cli_assembly_view_list_all(tmp_path, monkeypatch, capsys):
    db = _db_with_assembly(tmp_path)
    _run(monkeypatch, "assembly", "view", "--db", str(db))
    assert "ASSEMBLY_JSON_01" in capsys.readouterr().out


def test_cli_assembly_view_one(tmp_path, monkeypatch, capsys):
    db = _db_with_assembly(tmp_path)
    _run(monkeypatch, "assembly", "view", "ASSEMBLY_JSON_01", "--db", str(db))
    out = capsys.readouterr().out
    assert "ASSEMBLY_JSON_01" in out
    assert "M10" in out


def test_cli_assembly_view_missing_db_exits(tmp_path, monkeypatch):
    with pytest.raises(SystemExit):
        _run(monkeypatch, "assembly", "view", "--db", str(tmp_path / "nope.duckdb"))


# ---------------------------------------------------------------------------
# assembly delete
# ---------------------------------------------------------------------------


def test_cli_assembly_delete_removes_assembly_and_related(tmp_path, monkeypatch):
    db = _db_with_assembly(tmp_path)
    _run(monkeypatch, "assembly", "delete", "ASSEMBLY_JSON_01", "--db", str(db), "--yes")
    assert _count(db, "assemblies") == 0
    assert _count(db, "assembly_magnets") == 0
    assert _count(db, "experiments") == 0


@pytest.mark.parametrize("answer, left", [("n", 1), ("", 1), ("y", 0)])
def test_cli_assembly_delete_asks_for_confirmation(tmp_path, monkeypatch, capsys, answer, left):
    db = _db_with_assembly(tmp_path)
    monkeypatch.setattr("builtins.input", lambda prompt: answer)
    _run(monkeypatch, "assembly", "delete", "ASSEMBLY_JSON_01", "--db", str(db))
    assert _count(db, "assemblies") == left
    assert "assembly_magnets" in capsys.readouterr().out


def test_cli_assembly_delete_missing_db_exits(tmp_path, monkeypatch):
    with pytest.raises(SystemExit):
        _run(monkeypatch, "assembly", "delete", "ASSEMBLY_JSON_01",
             "--db", str(tmp_path / "nope.duckdb"))


# ---------------------------------------------------------------------------
# assembly update
# ---------------------------------------------------------------------------


def test_cli_assembly_update_writes_description(tmp_path, monkeypatch):
    db = _db_with_assembly(tmp_path)
    json_path = tmp_path / "ASSEMBLY_JSON_01_update.json"
    json_path.write_text(json.dumps({"name": "ASSEMBLY_JSON_01", "description": "new note"}))

    _run(monkeypatch, "assembly", "update", str(json_path), "--db", str(db))

    row = _fetch_one(db, "SELECT description FROM assemblies WHERE name = 'ASSEMBLY_JSON_01'")
    assert row[0] == "new note"


def test_cli_assembly_update_dry_run_writes_nothing(tmp_path, monkeypatch):
    db = _db_with_assembly(tmp_path)
    json_path = tmp_path / "ASSEMBLY_JSON_01_update.json"
    json_path.write_text(json.dumps({"name": "ASSEMBLY_JSON_01", "description": "new note"}))

    _run(monkeypatch, "assembly", "update", str(json_path), "--db", str(db), "--dry-run")

    row = _fetch_one(db, "SELECT description FROM assemblies WHERE name = 'ASSEMBLY_JSON_01'")
    assert row[0] is None


def test_cli_assembly_update_missing_assembly_exits(tmp_path, monkeypatch):
    db = _db_with_assembly(tmp_path)
    json_path = tmp_path / "nope_update.json"
    json_path.write_text(json.dumps({"name": "NOPE", "description": "x"}))

    with pytest.raises(SystemExit):
        _run(monkeypatch, "assembly", "update", str(json_path), "--db", str(db))


# ---------------------------------------------------------------------------
# assembly update-magnet
# ---------------------------------------------------------------------------


def test_cli_assembly_update_magnet_changes_offset(tmp_path, monkeypatch):
    db = _db_with_assembly(tmp_path)

    _run(monkeypatch, "assembly", "update-magnet",
         "ASSEMBLY_JSON_01", "MAG_JSON",
         "--db", str(db),
         "--z-offset", "9.5")

    row = _fetch_one(db, "SELECT z_offset FROM assembly_magnets WHERE magnet_name = 'MAG_JSON'")
    assert row[0] == 9.5


def test_cli_assembly_update_magnet_invalid_metadata_exits(tmp_path, monkeypatch):
    db = _db_with_assembly(tmp_path)
    with pytest.raises(SystemExit):
        _run(monkeypatch, "assembly", "update-magnet",
             "ASSEMBLY_JSON_01", "MAG_JSON",
             "--db", str(db),
             "--metadata", "NOT_JSON")


def test_cli_assembly_update_magnet_missing_row_exits(tmp_path, monkeypatch):
    db = _db_with_magnet(tmp_path)  # assembly not added → no assembly_magnets row
    with pytest.raises(SystemExit):
        _run(monkeypatch, "assembly", "update-magnet",
             "NONEXISTENT_ASSEMBLY", "MAG_JSON",
             "--db", str(db),
             "--z-offset", "1.0")


def test_cli_assembly_update_magnet_missing_db_exits(tmp_path, monkeypatch):
    with pytest.raises(SystemExit):
        _run(monkeypatch, "assembly", "update-magnet",
             "ASSEMBLY_JSON_01", "MAG_JSON",
             "--db", str(tmp_path / "nope.duckdb"),
             "--z-offset", "1.0")


# ---------------------------------------------------------------------------
# assembly decommission
# ---------------------------------------------------------------------------


def test_cli_assembly_decommission_disassembles_and_cascades_magnet(tmp_path, monkeypatch):
    db = _db_with_assembly(tmp_path)  # ASSEMBLY_JSON_01 → MAG_JSON, commissioning cascades MAG_JSON in_operation

    _run(monkeypatch, "assembly", "decommission", "ASSEMBLY_JSON_01", "--db", str(db),
         "--decommissioned-at", "2025-06-01 00:00:00", "--description", "end of campaign")

    row = _fetch_one(db, "SELECT status, decommissioned_at FROM assemblies WHERE name = 'ASSEMBLY_JSON_01'")
    assert row[0] == "disassembled"
    assert row[1] is not None
    magnet_status = _fetch_one(db, "SELECT status FROM magnets WHERE name = 'MAG_JSON'")
    assert magnet_status[0] == "in_stock"


def test_cli_assembly_decommission_unknown_name_exits(tmp_path, monkeypatch):
    db = _db_with_assembly(tmp_path)
    with pytest.raises(SystemExit):
        _run(monkeypatch, "assembly", "decommission", "NOPE", "--db", str(db))


def test_cli_assembly_decommission_missing_db_exits(tmp_path, monkeypatch):
    with pytest.raises(SystemExit):
        _run(monkeypatch, "assembly", "decommission", "ASSEMBLY_JSON_01",
             "--db", str(tmp_path / "nope.duckdb"))


# ---------------------------------------------------------------------------
# part view / update-status
# ---------------------------------------------------------------------------


def test_cli_part_view_list_all(tmp_path, monkeypatch, capsys):
    db = _db_with_magnet(tmp_path)
    _run(monkeypatch, "part", "view", "--db", str(db))
    assert "H_JSON_01" in capsys.readouterr().out


def test_cli_part_view_one(tmp_path, monkeypatch, capsys):
    db = _db_with_magnet(tmp_path)
    _run(monkeypatch, "part", "view", "H_JSON_01", "--db", str(db))
    out = capsys.readouterr().out
    assert "H_JSON_01" in out
    assert "in_stock" in out


def test_cli_part_update_status_changes_status(tmp_path, monkeypatch):
    db = _db_with_magnet(tmp_path)
    _run(monkeypatch, "part", "update-status", "H_JSON_01", "--status", "retired",
         "--db", str(db), "--description", "worn out")
    row = _fetch_one(db, "SELECT status FROM parts WHERE name = 'H_JSON_01'")
    assert row[0] == "retired"


def test_cli_part_update_status_invalid_status_exits(tmp_path, monkeypatch):
    db = _db_with_magnet(tmp_path)
    with pytest.raises(SystemExit):
        _run(monkeypatch, "part", "update-status", "H_JSON_01", "--status", "bogus", "--db", str(db))


def test_cli_part_update_status_missing_db_exits(tmp_path, monkeypatch):
    with pytest.raises(SystemExit):
        _run(monkeypatch, "part", "update-status", "H_JSON_01", "--status", "retired",
             "--db", str(tmp_path / "nope.duckdb"))


# ---------------------------------------------------------------------------
# part update
# ---------------------------------------------------------------------------


def test_cli_part_update_writes_descriptive_fields(tmp_path, monkeypatch):
    db = _db_with_magnet(tmp_path)
    json_path = tmp_path / "H_JSON_01_update.json"
    json_path.write_text(json.dumps({"name": "H_JSON_01", "design_office_reference": "HL-NEW"}))

    _run(monkeypatch, "part", "update", str(json_path), "--db", str(db))

    row = _fetch_one(db, "SELECT design_office_reference FROM parts WHERE name = 'H_JSON_01'")
    assert row[0] == "HL-NEW"


def test_cli_part_update_dry_run_writes_nothing(tmp_path, monkeypatch):
    db = _db_with_magnet(tmp_path)
    json_path = tmp_path / "H_JSON_01_update.json"
    json_path.write_text(json.dumps({"name": "H_JSON_01", "design_office_reference": "HL-NEW"}))

    _run(monkeypatch, "part", "update", str(json_path), "--db", str(db), "--dry-run")

    row = _fetch_one(db, "SELECT design_office_reference FROM parts WHERE name = 'H_JSON_01'")
    assert row[0] is None


def test_cli_part_update_unknown_material_exits(tmp_path, monkeypatch):
    db = _db_with_magnet(tmp_path)
    json_path = tmp_path / "H_JSON_01_update.json"
    json_path.write_text(json.dumps({"name": "H_JSON_01", "material_name": "NOPE"}))

    with pytest.raises(SystemExit):
        _run(monkeypatch, "part", "update", str(json_path), "--db", str(db))


def test_cli_part_update_missing_part_exits(tmp_path, monkeypatch):
    db = _db_with_magnet(tmp_path)
    json_path = tmp_path / "nope_update.json"
    json_path.write_text(json.dumps({"name": "NOPE", "design_office_reference": "X"}))

    with pytest.raises(SystemExit):
        _run(monkeypatch, "part", "update", str(json_path), "--db", str(db))


# ---------------------------------------------------------------------------
# magnet update-status
# ---------------------------------------------------------------------------


def test_cli_magnet_update_status_changes_status(tmp_path, monkeypatch):
    db = _db_with_magnet(tmp_path)
    _run(monkeypatch, "magnet", "update-status", "MAG_JSON", "--status", "in_stock", "--db", str(db))
    row = _fetch_one(db, "SELECT status FROM magnets WHERE name = 'MAG_JSON'")
    assert row[0] == "in_stock"


def test_cli_magnet_update_status_dead_requires_dead_part(tmp_path, monkeypatch):
    db = _db_with_magnet(tmp_path)
    with pytest.raises(SystemExit):
        _run(monkeypatch, "magnet", "update-status", "MAG_JSON", "--status", "dead", "--db", str(db))


def test_cli_magnet_update_status_dead_with_dead_part(tmp_path, monkeypatch, capsys):
    db = _db_with_magnet(tmp_path)
    _run(monkeypatch, "magnet", "update-status", "MAG_JSON", "--status", "dead",
         "--dead-part", "H_JSON_01", "--db", str(db))
    row = _fetch_one(db, "SELECT status FROM magnets WHERE name = 'MAG_JSON'")
    assert row[0] == "dead"
    part_row = _fetch_one(db, "SELECT status FROM parts WHERE name = 'H_JSON_01'")
    assert part_row[0] == "dead"
    assert "WARNING" in capsys.readouterr().out


def test_cli_magnet_update_status_dead_all_marks_every_part(tmp_path, monkeypatch):
    db = _db_with_magnet(tmp_path)
    _run(monkeypatch, "magnet", "update-status", "MAG_JSON", "--status", "dead",
         "--dead-part", "ALL", "--db", str(db))
    row = _fetch_one(db, "SELECT status FROM magnets WHERE name = 'MAG_JSON'")
    assert row[0] == "dead"
    for part_name in ("H_JSON_01", "R_JSON_01"):
        part_row = _fetch_one(db, "SELECT status FROM parts WHERE name = ?", [part_name])
        assert part_row[0] == "dead"


def test_cli_magnet_update_status_dead_all_combined_with_part_fails(tmp_path, monkeypatch):
    db = _db_with_magnet(tmp_path)
    with pytest.raises(SystemExit):
        _run(monkeypatch, "magnet", "update-status", "MAG_JSON", "--status", "dead",
             "--dead-part", "ALL", "--dead-part", "H_JSON_01", "--db", str(db))


def test_cli_magnet_update_status_dead_repeat_dead_part_warns(tmp_path, monkeypatch, capsys):
    db = _db_with_magnet(tmp_path)
    _run(monkeypatch, "magnet", "update-status", "MAG_JSON", "--status", "dead",
         "--dead-part", "H_JSON_01", "--db", str(db))
    capsys.readouterr()
    _run(monkeypatch, "magnet", "update-status", "MAG_JSON", "--status", "dead",
         "--dead-part", "H_JSON_01", "--db", str(db))
    out = capsys.readouterr().out
    assert "already dead" in out


def test_cli_magnet_update_status_missing_db_exits(tmp_path, monkeypatch):
    with pytest.raises(SystemExit):
        _run(monkeypatch, "magnet", "update-status", "MAG_JSON", "--status", "in_stock",
             "--db", str(tmp_path / "nope.duckdb"))


# ---------------------------------------------------------------------------
# magnet update-status-from-file
# ---------------------------------------------------------------------------


def _status_file(tmp_path, changes):
    path = tmp_path / "magnet_status.json"
    path.write_text(json.dumps(changes))
    return path


def _magnet_status(db):
    return _fetch_one(db, "SELECT status FROM magnets WHERE name = 'MAG_JSON'")[0]


def test_cli_magnet_update_status_from_file_applies_in_file_order(tmp_path, monkeypatch):
    db = _db_with_magnet(tmp_path)
    path = _status_file(tmp_path, [
        {"magnet": "MAG_JSON", "status": "in_stock", "changed_at": "2024-01-01 07:00:00"},
        {"magnet": "MAG_JSON", "status": "retired", "description": "Superseded.",
         "changed_at": "2024-06-01 07:00:00"},
    ])

    _run(monkeypatch, "magnet", "update-status-from-file", str(path), "--db", str(db))

    assert _magnet_status(db) == "retired"
    history = json.loads(_fetch_one(db, "SELECT status_history FROM magnets WHERE name = 'MAG_JSON'")[0])
    assert [event["description"] for event in history][-1] == "Superseded."


def test_cli_magnet_update_status_from_file_skips_already_applied_entry(tmp_path, monkeypatch, capsys):
    db = _db_with_magnet(tmp_path)
    path = _status_file(tmp_path, [
        {"magnet": "MAG_JSON", "status": "retired", "description": "Known.", "changed_at": "2024-06-01 07:00:00"},
    ])
    _run(monkeypatch, "magnet", "update-status-from-file", str(path), "--db", str(db))
    capsys.readouterr()

    _run(monkeypatch, "magnet", "update-status-from-file", str(path), "--db", str(db))

    assert "already applied" in capsys.readouterr().out
    history = json.loads(_fetch_one(db, "SELECT status_history FROM magnets WHERE name = 'MAG_JSON'")[0])
    assert [e["description"] for e in history].count("Known.") == 1


def test_cli_assembly_add_status_file_applies_known_retirement_on_reuse(tmp_path, monkeypatch):
    db = _db_with_magnet(tmp_path)  # MAG_JSON (in operation, assembled 2020-01-01) holds R_JSON_01
    helix, ring = MAGNET_JSON["parts"]
    new_magnet = {"name": "MAG_NEW", "status": "in_stock", "design_office_reference": "",
                  "assembled_at": "2021-01-01", "parts": [{**helix, "name": "H_NEW_01"}, ring]}
    (tmp_path / "MAG_NEW.json").write_text(json.dumps(new_magnet))
    assembly = {**ASSEMBLY_JSON, "name": "A_NEW", "commissioned_at": "2021-01-02 08:00:00",
                "magnets": ["MAG_NEW"], "records": []}
    (tmp_path / "A_NEW.json").write_text(json.dumps(assembly))
    path = _status_file(tmp_path, [
        {"magnet": "MAG_JSON", "status": "retired", "description": "Known.", "changed_at": "2020-06-01 07:00:00"},
    ])

    _run(monkeypatch, "assembly", "add", str(tmp_path / "A_NEW.json"), "--status-file", str(path),
         "--db", str(db))

    history = json.loads(_fetch_one(db, "SELECT status_history FROM magnets WHERE name = 'MAG_JSON'")[0])
    assert [(e["status"], e["date"], e["description"]) for e in history][-1] == (
        "retired", "2020-06-01 07:00:00", "Known.")
    assert not any("Superseded" in e["description"] for e in history)
    assert _fetch_one(db, "SELECT 1 FROM magnet_parts WHERE magnet_name = 'MAG_NEW' AND part_name = 'R_JSON_01'")


def test_cli_magnet_update_status_from_file_dead_parts_all(tmp_path, monkeypatch):
    db = _db_with_magnet(tmp_path)
    path = _status_file(tmp_path, [{"magnet": "MAG_JSON", "status": "dead", "dead_parts": "ALL"}])

    _run(monkeypatch, "magnet", "update-status-from-file", str(path), "--db", str(db))

    assert _magnet_status(db) == "dead"
    for part_name in ("H_JSON_01", "R_JSON_01"):
        assert _fetch_one(db, "SELECT status FROM parts WHERE name = ?", [part_name])[0] == "dead"


def test_cli_magnet_update_status_from_file_dead_parts_list(tmp_path, monkeypatch):
    db = _db_with_magnet(tmp_path)
    path = _status_file(tmp_path, [{"magnet": "MAG_JSON", "status": "dead", "dead_parts": ["H_JSON_01"]}])

    _run(monkeypatch, "magnet", "update-status-from-file", str(path), "--db", str(db))

    assert _magnet_status(db) == "dead"
    assert _fetch_one(db, "SELECT status FROM parts WHERE name = 'H_JSON_01'")[0] == "dead"


def test_cli_magnet_update_status_from_file_retired_parts(tmp_path, monkeypatch):
    db = _db_with_magnet(tmp_path)
    path = _status_file(tmp_path, [{"magnet": "MAG_JSON", "status": "retired", "retired_parts": ["H_JSON_01"]}])

    _run(monkeypatch, "magnet", "update-status-from-file", str(path), "--db", str(db))

    assert _magnet_status(db) == "retired"
    assert _fetch_one(db, "SELECT status FROM parts WHERE name = 'H_JSON_01'")[0] == "retired"
    assert _fetch_one(db, "SELECT status FROM parts WHERE name = 'R_JSON_01'")[0] != "retired"


@pytest.mark.parametrize("content", [
    {"magnet": "MAG_JSON", "status": "in_stock"},                     # not a list
    [{"magnet": "MAG_JSON", "status": "retired", "retired_parts": "H_JSON_01"}],  # not a list of names
    [{"magnet": "MAG_JSON", "status": "in_stock"}, {"status": "retired"}],   # no magnet
    [{"magnet": "MAG_JSON", "status": "in_stock"}, {"magnet": "MAG_JSON"}],  # no status
    [{"magnet": "MAG_JSON", "status": "dead", "dead_parts": "H_JSON_01"}],   # neither ALL nor a list
])
def test_cli_magnet_update_status_from_file_malformed_file_changes_nothing(tmp_path, monkeypatch, content):
    db = _db_with_magnet(tmp_path)
    path = _status_file(tmp_path, content)

    with pytest.raises(SystemExit) as exc:
        _run(monkeypatch, "magnet", "update-status-from-file", str(path), "--db", str(db))
    assert exc.value.code == 1

    assert _magnet_status(db) == "in_operation"


def test_cli_magnet_update_status_from_file_unknown_key_exits_with_hint(tmp_path, monkeypatch, capsys):
    db = _db_with_magnet(tmp_path)
    path = _status_file(tmp_path, [{"magnet": "MAG_JSON", "status": "retired", "descripton": "typo"}])

    with pytest.raises(SystemExit) as exc:
        _run(monkeypatch, "magnet", "update-status-from-file", str(path), "--db", str(db))
    assert exc.value.code == 1

    assert _magnet_status(db) == "in_operation"
    out = capsys.readouterr().out
    assert "'descripton'" in out
    assert "did you mean 'description'" in out


def test_cli_magnet_update_status_from_file_invalid_json_exits(tmp_path, monkeypatch):
    db = _db_with_magnet(tmp_path)
    path = tmp_path / "magnet_status.json"
    path.write_text("[{")

    with pytest.raises(SystemExit) as exc:
        _run(monkeypatch, "magnet", "update-status-from-file", str(path), "--db", str(db))
    assert exc.value.code == 1


def test_cli_magnet_update_status_from_file_stops_at_rejected_entry(tmp_path, monkeypatch, capsys):
    db = _db_with_magnet(tmp_path)
    path = _status_file(tmp_path, [
        {"magnet": "MAG_JSON", "status": "in_stock"},
        {"magnet": "MAG_JSON", "status": "dead", "dead_parts": ["NOPE"]},
        {"magnet": "MAG_JSON", "status": "retired"},
    ])

    with pytest.raises(SystemExit) as exc:
        _run(monkeypatch, "magnet", "update-status-from-file", str(path), "--db", str(db))
    assert exc.value.code == 1

    assert _magnet_status(db) == "in_stock"
    assert "entry 2" in capsys.readouterr().out


def test_cli_magnet_update_status_from_file_missing_db_exits(tmp_path, monkeypatch):
    path = _status_file(tmp_path, [{"magnet": "MAG_JSON", "status": "in_stock"}])
    with pytest.raises(SystemExit) as exc:
        _run(monkeypatch, "magnet", "update-status-from-file", str(path),
             "--db", str(tmp_path / "nope.duckdb"))
    assert exc.value.code == 1


# ---------------------------------------------------------------------------
# log view
# ---------------------------------------------------------------------------


def test_cli_log_view_shows_ok_row_after_magnet_add(tmp_path, monkeypatch, capsys):
    db = _db_with_magnet(tmp_path)
    capsys.readouterr()
    _run(monkeypatch, "log", "view", "--table", "magnets", "--db", str(db))
    out = capsys.readouterr().out
    assert "MAG_JSON" in out
    assert "ok" in out


def test_cli_log_view_status_error_after_failed_update_status(tmp_path, monkeypatch, capsys):
    db = _db_with_magnet(tmp_path)
    with pytest.raises(SystemExit):
        _run(monkeypatch, "magnet", "update-status", "MAG_JSON", "--status", "dead", "--db", str(db))
    capsys.readouterr()
    _run(monkeypatch, "log", "view", "--status", "error", "--db", str(db))
    out = capsys.readouterr().out
    assert "MAG_JSON" in out
    assert "error" in out


# ---------------------------------------------------------------------------
# populate overview-records
# ---------------------------------------------------------------------------


def test_cli_populate_overview_records_logs_operation_log_row(tmp_path, monkeypatch):
    """populate overview-records writes one operation_log row per processed file."""
    db = _db_with_assembly(tmp_path)  # ASSEMBLY_JSON_01, housing M10, commissioned 2025-01-01

    from python_magnetrun.analysis.loaders import FileSet
    from python_magnetrun.analysis.processing import OverviewRecord

    overview_path = tmp_path / "M10_Overview_250115-1200.tdms"

    def fake_find_and_register(assembly, db_path, db_tz, dry_run, type_filter, records_base, pbsurv):
        assert type_filter == ["Overview"]
        return [(overview_path, datetime(2025, 1, 15, 12, 0, 0), "Overview")]

    def fake_process_overview_file(path, config):
        return OverviewRecord(
            filename="M10_Overview_250115-1200",
            housing="M10",
            mode="Overview",
            t0=datetime(2025, 1, 15, 12, 0, 0),
            duration=1800.0,
            sources=FileSet(overview=[str(path)]),
        )

    monkeypatch.setattr("magnetdb_duckdb.commands.populate._tdms_find_and_register", fake_find_and_register)
    monkeypatch.setattr(
        "python_magnetrun.analysis.processing.process_overview_file", fake_process_overview_file
    )

    _run(monkeypatch, "populate", "overview-records",
         "--assembly", "ASSEMBLY_JSON_01", "--db", str(db))

    row = _fetch_one(
        db, "SELECT operation, status FROM operation_log "
        "WHERE table_name = 'overview_records' AND record_name = ?",
        [overview_path.name],
    )
    assert row == ("populate", "ok")


# ---------------------------------------------------------------------------
# populate overview-records-from-archive
# ---------------------------------------------------------------------------


def test_cli_populate_overview_records_from_archive_writes_thin_row(tmp_path, monkeypatch):
    """CLI plumbing test: python_magnetrun's own file discovery/processing is
    mocked out (it's covered by python_magnetrun's own test suite); this checks
    that the new subcommand wires assembly resolution, type_filter=["Archive"],
    and the record into a row with sources_overview empty."""
    db = _db_with_assembly(tmp_path)  # ASSEMBLY_JSON_01, housing M10, commissioned 2025-01-01

    from python_magnetrun.analysis.loaders import FileSet
    from python_magnetrun.analysis.processing import OverviewRecord

    archive_path = tmp_path / "M10_Archive_250115-1200.tdms"

    def fake_find_and_register(assembly, db_path, db_tz, dry_run, type_filter, records_base, pbsurv):
        assert type_filter == ["Archive"]
        return [(archive_path, datetime(2025, 1, 15, 12, 0, 0), "Archive")]

    def fake_process_archive_file(path, config):
        return OverviewRecord(
            filename="M10_Archive_250115-1200",
            housing="M10",
            mode="Archive",
            t0=datetime(2025, 1, 15, 12, 0, 0),
            duration=1800.0,
            sources=FileSet(
                archive=[str(path)],
                pupitre=["2025.01.15 - 12:00:00.txt"],
                signal_stats=["M10_Stats_250115-1200.tdms"],
            ),
        )

    monkeypatch.setattr("magnetdb_duckdb.commands.populate._tdms_find_and_register", fake_find_and_register)
    monkeypatch.setattr(
        "python_magnetrun.analysis.processing.process_archive_file", fake_process_archive_file
    )

    _run(monkeypatch, "populate", "overview-records-from-archive",
         "--assembly", "ASSEMBLY_JSON_01", "--db", str(db))

    row = _fetch_one(
        db, "SELECT housing, assembly_name, sources_overview, sources_archive, sources_pupitre, "
        "sources_signal_stats, duration FROM overview_records "
        "WHERE filename = 'M10_Archive_250115-1200'"
    )
    assert row[0] == "M10"
    assert row[1] == "ASSEMBLY_JSON_01"
    assert row[2] == []
    assert row[3] == [str(archive_path)]
    assert row[4] == ["2025.01.15 - 12:00:00.txt"]
    assert row[5] == ["M10_Stats_250115-1200.tdms"]
    assert row[6] == 1800.0


def test_cli_populate_overview_records_from_archive_skips_already_covered(tmp_path, monkeypatch):
    """An archive file already referenced in some existing row's sources_archive
    (e.g. a genuine Overview-anchored session) should be skipped, not duplicated."""
    db = _db_with_assembly(tmp_path)  # ASSEMBLY_JSON_01, housing M10, commissioned 2025-01-01

    from magnetdb_duckdb.schema import ensure_schema

    with duckdb.connect(str(db)) as con:
        ensure_schema(con)
        con.execute(
            "INSERT INTO overview_records (filename, sources_archive) VALUES (?, ?)",
            [
                "M10_Overview_250115-1200",
                ["/data/M10/Fichiers_Archive/M10_Archive_250115-1200.tdms"],
            ],
        )

    # Same basename as the row seeded above, but discovered under a different path.
    archive_path = tmp_path / "M10_Archive_250115-1200.tdms"

    def fake_find_and_register(assembly, db_path, db_tz, dry_run, type_filter, records_base, pbsurv):
        return [(archive_path, datetime(2025, 1, 15, 12, 0, 0), "Archive")]

    def fake_process_archive_file(path, config):
        raise AssertionError(
            "process_archive_file should not be called for an already-covered archive file"
        )

    monkeypatch.setattr("magnetdb_duckdb.commands.populate._tdms_find_and_register", fake_find_and_register)
    monkeypatch.setattr(
        "python_magnetrun.analysis.processing.process_archive_file", fake_process_archive_file
    )

    _run(monkeypatch, "populate", "overview-records-from-archive",
         "--assembly", "ASSEMBLY_JSON_01", "--db", str(db))

    assert _count(db, "overview_records") == 1


# ---------------------------------------------------------------------------
# populate overview-records-from-json
# ---------------------------------------------------------------------------


def _summary_json_record(filename, **extra):
    return {
        "filename": filename,
        "overview": f"/mnt/LNCMIG-Data/records/pbsurv/M10/Overview/{filename}.tdms",
        "archive": "",
        "pupitre": "",
        "default": "",
        "trigger": "",
        "spike": "",
        "signal_stats": "",
        "hybrid_kHz": "",
        "hybrid_rms": "",
        "hybrid_trigger": "",
        "hybrid_vprocess": "",
        "pigbrother_runlog": "",
        "pupitre_runlog": "",
        **extra,
    }


def test_cli_populate_overview_records_from_json_auto_resolves_assembly(tmp_path, monkeypatch):
    db = _db_with_assembly(tmp_path)  # ASSEMBLY_JSON_01, housing M10, commissioned 2025-01-01
    json_path = tmp_path / "M10_summary-2025.json"
    json_path.write_text(json.dumps([_summary_json_record("M10_Overview_250115-1200")]))

    _run(monkeypatch, "populate", "overview-records-from-json", str(json_path), "--db", str(db))

    row = _fetch_one(
        db, "SELECT housing, assembly_name, t0, sources_overview FROM overview_records "
        "WHERE filename = 'M10_Overview_250115-1200'"
    )
    assert row[0] == "M10"
    assert row[1] == "ASSEMBLY_JSON_01"
    assert row[2] is not None
    assert row[3] == ["M10_Overview_250115-1200.tdms"]


def test_cli_populate_overview_records_from_json_unresolved_assembly_stays_null(tmp_path, monkeypatch):
    db = _db_with_assembly(tmp_path)  # only a M10 assembly exists
    json_path = tmp_path / "M9_summary-2025.json"
    json_path.write_text(json.dumps([_summary_json_record("M9_Overview_250115-1200")]))

    _run(monkeypatch, "populate", "overview-records-from-json", str(json_path), "--db", str(db))

    row = _fetch_one(
        db, "SELECT housing, assembly_name FROM overview_records "
        "WHERE filename = 'M9_Overview_250115-1200'"
    )
    assert row == ("M9", None)


def test_cli_populate_overview_records_from_json_unknown_assembly_exits(tmp_path, monkeypatch):
    db = _db_with_assembly(tmp_path)
    json_path = tmp_path / "M10_summary-2025.json"
    json_path.write_text(json.dumps([_summary_json_record("M10_Overview_250115-1200")]))

    with pytest.raises(SystemExit):
        _run(monkeypatch, "populate", "overview-records-from-json", str(json_path),
             "--db", str(db), "--assembly", "NoSuchAssembly")

    assert _count(db, "overview_records") == 0


def test_cli_populate_overview_records_from_json_assembly_override(tmp_path, monkeypatch):
    db = _db_with_assembly(tmp_path)
    json_path = tmp_path / "M10_summary-2025.json"
    json_path.write_text(json.dumps([_summary_json_record("M10_Overview_250115-1200")]))

    _run(monkeypatch, "populate", "overview-records-from-json", str(json_path),
         "--db", str(db), "--assembly", "ASSEMBLY_JSON_01")

    row = _fetch_one(
        db, "SELECT housing, assembly_name FROM overview_records "
        "WHERE filename = 'M10_Overview_250115-1200'"
    )
    assert row == ("M10", "ASSEMBLY_JSON_01")


# ---------------------------------------------------------------------------
# db drop-table
# ---------------------------------------------------------------------------


def _tables(db_path):
    with duckdb.connect(str(db_path), read_only=True) as con:
        return {r[0] for r in con.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main'"
        ).fetchall()}


def _add_junk_tables(db_path, *names):
    """Create standalone tables (no FK relationships) for drop-table tests."""
    with duckdb.connect(str(db_path)) as con:
        for name in names:
            con.execute(f"CREATE TABLE {name} (x INTEGER)")
            con.execute(f"INSERT INTO {name} VALUES (1), (2)")


def test_cli_db_drop_table_drops_existing_table(tmp_path, monkeypatch):
    db = _db_with_magnet(tmp_path)
    _add_junk_tables(db, "JUNK1")

    _run(monkeypatch, "db", "drop-table", "--db", str(db), "--table", "JUNK1", "--yes")

    assert "JUNK1" not in _tables(db)


def test_cli_db_drop_table_multiple_tables(tmp_path, monkeypatch):
    db = _db_with_magnet(tmp_path)
    _add_junk_tables(db, "JUNK1", "JUNK2")

    _run(monkeypatch, "db", "drop-table", "--db", str(db),
         "--table", "JUNK1", "JUNK2", "--yes")

    assert not ({"JUNK1", "JUNK2"} & _tables(db))


def test_cli_db_drop_table_skips_nonexistent_table(tmp_path, monkeypatch, capsys):
    db = _db_with_magnet(tmp_path)

    _run(monkeypatch, "db", "drop-table", "--db", str(db), "--table", "NOPE", "--yes")

    assert "does not exist" in capsys.readouterr().out


def test_cli_db_drop_table_dry_run_writes_nothing(tmp_path, monkeypatch):
    db = _db_with_magnet(tmp_path)
    _add_junk_tables(db, "JUNK1")

    _run(monkeypatch, "db", "drop-table", "--db", str(db), "--table", "JUNK1", "--dry-run")

    assert "JUNK1" in _tables(db)


def test_cli_db_drop_table_missing_db_exits(tmp_path, monkeypatch):
    with pytest.raises(SystemExit):
        _run(monkeypatch, "db", "drop-table",
             "--db", str(tmp_path / "nope.duckdb"), "--table", "materials", "--yes")


# ---------------------------------------------------------------------------
# operation_log coverage (PLAN_operation_log_coverage.md)
# ---------------------------------------------------------------------------


def _log_rows(db_path, table_name):
    with duckdb.connect(str(db_path), read_only=True) as con:
        return con.execute(
            "SELECT operation, record_name, status, details FROM operation_log "
            "WHERE table_name = ? ORDER BY id",
            [table_name],
        ).fetchall()


def test_cli_db_create_logs_operation_log_row(tmp_path, monkeypatch):
    db = tmp_path / "new.duckdb"
    _run(monkeypatch, "db", "create", "--db", str(db))
    assert _log_rows(db, "database") == [("create", "new.duckdb", "ok", None)]


def test_cli_db_drop_table_logs_operation_log_row(tmp_path, monkeypatch):
    db = _db_with_magnet(tmp_path)
    _add_junk_tables(db, "JUNK1")

    _run(monkeypatch, "db", "drop-table", "--db", str(db), "--table", "JUNK1", "--yes")

    rows = _log_rows(db, "JUNK1")
    assert [(op, rec, status) for op, rec, status, _ in rows] == [("drop_table", "JUNK1", "ok")]
    assert json.loads(rows[0][3]) == {"rows": 2}


def test_cli_db_drop_table_refuses_operation_log_without_force(tmp_path, monkeypatch, capsys):
    db = _db_with_magnet(tmp_path)

    with pytest.raises(SystemExit) as exc:
        _run(monkeypatch, "db", "drop-table", "--db", str(db), "--table", "operation_log", "--yes")

    assert exc.value.code == 1
    assert "--force" in capsys.readouterr().out
    assert "operation_log" in _tables(db)


def test_cli_db_drop_table_operation_log_with_force(tmp_path, monkeypatch):
    db = _db_with_magnet(tmp_path)

    _run(monkeypatch, "db", "drop-table", "--db", str(db), "--table", "operation_log", "--yes", "--force")

    assert "operation_log" not in _tables(db)


def test_cli_populate_overview_records_from_archive_logs_operation_log_row(tmp_path, monkeypatch):
    db = _db_with_assembly(tmp_path)

    from python_magnetrun.analysis.loaders import FileSet
    from python_magnetrun.analysis.processing import OverviewRecord

    ok_path = tmp_path / "M10_Archive_250115-1200.tdms"
    bad_path = tmp_path / "M10_Archive_250116-1200.tdms"

    def fake_find_and_register(assembly, db_path, db_tz, dry_run, type_filter, records_base, pbsurv):
        return [(ok_path, datetime(2025, 1, 15, 12, 0, 0), "Archive"),
                (bad_path, datetime(2025, 1, 16, 12, 0, 0), "Archive")]

    def fake_process_archive_file(path, config):
        if path == str(bad_path):
            raise RuntimeError("unreadable archive")
        return OverviewRecord(
            filename="M10_Archive_250115-1200", housing="M10", mode="Archive",
            t0=datetime(2025, 1, 15, 12, 0, 0), duration=1800.0,
            sources=FileSet(archive=[path]),
        )

    monkeypatch.setattr("magnetdb_duckdb.commands.populate._tdms_find_and_register", fake_find_and_register)
    monkeypatch.setattr(
        "python_magnetrun.analysis.processing.process_archive_file", fake_process_archive_file
    )

    _run(monkeypatch, "populate", "overview-records-from-archive",
         "--assembly", "ASSEMBLY_JSON_01", "--db", str(db))

    rows = [(op, rec, status) for op, rec, status, _ in _log_rows(db, "overview_records")]
    assert rows == [("populate", ok_path.name, "ok"), ("populate", bad_path.name, "error")]


def test_cli_populate_overview_records_from_json_logs_operation_log_row(tmp_path, monkeypatch):
    db = _db_with_assembly(tmp_path)
    json_path = tmp_path / "M10_summary-2025.json"
    json_path.write_text(json.dumps([_summary_json_record("M10_Overview_250115-1200", duration=60.0)]))

    _run(monkeypatch, "populate", "overview-records-from-json", str(json_path), "--db", str(db))

    rows = [(op, rec, status) for op, rec, status, _ in _log_rows(db, "overview_records")]
    assert rows == [("populate", "M10_Overview_250115-1200", "ok")]


def test_cli_populate_overview_records_infer_logs_one_summary_row(tmp_path, monkeypatch):
    db = _db_with_assembly(tmp_path)  # ASSEMBLY_JSON_01, housing M10, commissioned 2025-01-01
    with duckdb.connect(str(db)) as con:
        for filename in ("M10_Overview_250115-1200", "not-an-overview-name"):
            con.execute(
                "INSERT INTO overview_records (filename, duration, sources_overview, sources_pupitre) "
                "VALUES (?, 60.0, [], [])",
                [filename],
            )

    _run(monkeypatch, "populate", "overview-records-infer", "--db", str(db))

    rows = _log_rows(db, "overview_records")
    assert [(op, status) for op, _rec, status, _ in rows] == [("infer", "ok")]
    details = json.loads(rows[0][3])
    assert details["results"] == {"resolved": 1, "bad_filename": 1}
    assert details["resolved"] == ["M10_Overview_250115-1200"]
    assert "merges" in details


def test_cli_populate_operationaldata_metadata_fills_and_logs(tmp_path, monkeypatch):
    db = _db_with_assembly(tmp_path)  # ASSEMBLY_JSON_01, housing M10
    with duckdb.connect(str(db)) as con:
        con.execute(
            "INSERT INTO operationaldata (name, description, file, assembly_name, type, status) "
            "VALUES ('p', '', 'srv-data-install/M10/2025.07.15 - 12:00:05.txt', "
            "'ASSEMBLY_JSON_01', 'Pupitre', 'pending')"
        )
    monkeypatch.setattr(
        "python_magnetrun.utils.files.extract_data",
        lambda file, housing, assembly="", key=None, dry_run=False: (
            "2025-07-15 12:00:05", "2025-07-15 13:00:00", False
        ),
    )

    _run(monkeypatch, "populate", "operationaldata-metadata", "--assembly", "ASSEMBLY_JSON_01",
         "--records-base", str(tmp_path), "--db", str(db))

    # July: Europe/Paris = UTC+2
    assert _fetch_one(db, "SELECT t_start, t_end FROM operationaldata") == (
        datetime(2025, 7, 15, 10, 0, 5), datetime(2025, 7, 15, 11, 0),
    )
    rows = [(op, rec, status) for op, rec, status, _ in _log_rows(db, "operationaldata")]
    assert rows == [("metadata", "ASSEMBLY_JSON_01", "ok")]


def _pupitre_tree_with_skip_file(tmp_path):
    """Two M10 pupitre files and a skip list naming one of them (and an M9 namesake)."""
    srv = tmp_path / "srv-data-install" / "M10"
    srv.mkdir(parents=True)
    for name in ("2025.07.15 - 12:00:05.txt", "2025.07.16 - 09:00:00.txt"):
        (srv / name).write_text("")
    skip = tmp_path / "pupitre_skip.json"
    skip.write_text(json.dumps({"files": [
        {"file": "M10/2025.07.16 - 09:00:00.txt", "reason": "copy of an M9 file"},
        {"file": "M9/2025.07.15 - 12:00:05.txt", "reason": "same name, other housing"},
    ]}))
    return skip


def test_cli_populate_experiments_skip_file(tmp_path, monkeypatch):
    db = _db_with_assembly(tmp_path)  # ASSEMBLY_JSON_01, housing M10, commissioned 2025-01-01
    skip = _pupitre_tree_with_skip_file(tmp_path)

    def files():
        with duckdb.connect(str(db), read_only=True) as con:
            return {f for (f,) in con.execute("SELECT file FROM experiments").fetchall()}

    before = files()  # the assembly JSON already holds experiments
    _run(monkeypatch, "populate", "experiments", "--assembly", "ASSEMBLY_JSON_01",
         "--records-base", str(tmp_path), "--skip-file", str(skip), "--db", str(db))

    assert files() - before == {"2025.07.15 - 12:00:05.txt"}
    skips = [(rec, json.loads(d)) for op, rec, _s, d in _log_rows(db, "experiments") if op == "skip"]
    assert skips == [("ASSEMBLY_JSON_01", {"excluded": ["2025.07.16 - 09:00:00.txt"]})]


def test_cli_populate_operationaldata_pupitre_skip_file(tmp_path, monkeypatch):
    db = _db_with_assembly(tmp_path)
    skip = _pupitre_tree_with_skip_file(tmp_path)

    _run(monkeypatch, "populate", "operationaldata", "--assembly", "ASSEMBLY_JSON_01",
         "--type", "Pupitre", "--records-base", str(tmp_path), "--skip-file", str(skip),
         "--db", str(db))

    with duckdb.connect(str(db), read_only=True) as con:
        files = [f for (f,) in con.execute("SELECT file FROM operationaldata").fetchall()]
    assert files == ["srv-data-install/M10/2025.07.15 - 12:00:05.txt"]
    details = [json.loads(d) for op, _r, _s, d in _log_rows(db, "operationaldata") if op == "populate"]
    assert details == [{"inserted": 1, "skipped": 0, "excluded": 1}]


def _db_with_overview_operationaldata(tmp_path):
    """ASSEMBLY_JSON_01 (M10) with one Overview file whose times and mode are stored."""
    db = _db_with_assembly(tmp_path)
    with duckdb.connect(str(db)) as con:
        con.execute(
            "INSERT INTO operationaldata (name, file, assembly_name, type, t_start, t_end, mode) "
            "VALUES ('M10_Overview_250715-1200', 'pbsurv/M10/Overview/M10_Overview_250715-1200.tdms', "
            "'ASSEMBLY_JSON_01', 'Overview', '2025-07-15 10:00:05', '2025-07-15 11:00:05', 'ECO')"
        )
    return db


def test_cli_populate_overview_records_from_operationaldata_builds_and_logs(tmp_path, monkeypatch):
    db = _db_with_overview_operationaldata(tmp_path)

    _run(monkeypatch, "populate", "overview-records-from-operationaldata",
         "--assembly", "ASSEMBLY_JSON_01", "--db", str(db))

    # July: Europe/Paris = UTC+2
    assert _fetch_one(db, "SELECT filename, t0, duration, mode FROM overview_records") == (
        "M10_Overview_250715-1200", datetime(2025, 7, 15, 10, 0), 3600.0, "ECO",
    )
    rows = _log_rows(db, "overview_records")
    assert [(op, rec, status) for op, rec, status, _ in rows] == [
        ("build", "ASSEMBLY_JSON_01", "ok"),
    ]
    details = json.loads(rows[0][3])
    assert details["written"] == 1
    assert "merges" in details


def test_cli_populate_overview_records_from_operationaldata_dry_run(tmp_path, monkeypatch):
    db = _db_with_overview_operationaldata(tmp_path)

    _run(monkeypatch, "populate", "overview-records-from-operationaldata",
         "--assembly", "ASSEMBLY_JSON_01", "--dry-run", "--db", str(db))

    assert _fetch_one(db, "SELECT count(*) FROM overview_records") == (0,)
    assert _log_rows(db, "overview_records") == []


# Every subcommand needs a logging decision: a new one missing from both sets
# fails here.
_LOGGED_SUBCOMMANDS = {
    ("check", None),  # with --fix
    ("db", "create"), ("db", "drop-table"),
    ("material", "add"), ("material", "delete"), ("material", "update"),
    ("part", "update"), ("part", "update-status"),
    ("magnet", "add"), ("magnet", "update"), ("magnet", "delete"),
    ("magnet", "update-status"), ("magnet", "update-status-from-file"),
    ("assembly", "add"), ("assembly", "update"), ("assembly", "delete"),
    ("assembly", "update-magnet"), ("assembly", "decommission"),
    ("site", "add"), ("site", "delete"), ("site", "update-magnet"),
    ("populate", "operationaldata"), ("populate", "operationaldata-metadata"),
    ("populate", "experiments"),
    ("populate", "overview-records"), ("populate", "overview-records-from-archive"),
    ("populate", "overview-records-from-json"), ("populate", "overview-records-infer"),
    ("populate", "overview-records-from-operationaldata"),
    ("hoop-stress", "compute"),
    ("etl", "set-magnet"), ("etl", "import"),
    ("tag", "add"), ("tag", "update"), ("tag", "remove"),
    ("rule", "add"), ("rule", "remove"),
    ("housing", "sync"),
}
_READ_ONLY_SUBCOMMANDS = {
    ("list", None),
    ("material", "view"), ("part", "view"), ("magnet", "view"), ("magnet", "check-geometry"),
    ("assembly", "view"), ("site", "view"), ("housing", "view"),
    ("experiments", "view"), ("operationaldata", "view"), ("log", "view"),
    ("overview-records", "view"),
    ("hoop-stress", "barchart"), ("hoop-stress", "history"), ("hoop-stress", "stats"),
    ("hoop-stress", "fatigue"), ("hoop-stress", "part-history"),
    ("etl", "show"), ("etl", "export"), ("etl", "dump"),
    ("tag", "list"), ("rule", "show"),
}
_NOT_APPLICABLE_SUBCOMMANDS = {("db", "delete")}  # removes the DB, log included


def test_every_subcommand_has_a_logging_decision():
    from magnetdb_duckdb import magnetdb

    decided = _LOGGED_SUBCOMMANDS | _READ_ONLY_SUBCOMMANDS | _NOT_APPLICABLE_SUBCOMMANDS
    assert set(magnetdb._DISPATCH) == decided


def test_housing_sync_and_view_cli(tmp_path, monkeypatch, capsys):
    db = tmp_path / "test.duckdb"
    _run(monkeypatch, "db", "create", "--db", str(db))
    _run(monkeypatch, "housing", "sync", "M8", "--dry-run", "--db", str(db))
    assert _log_rows(db, "housing_config") == []  # dry run: nothing written
    _run(monkeypatch, "housing", "sync", "M8", "--db", str(db))
    assert [(op, rec, st) for op, rec, st, _ in _log_rows(db, "housing_config")] == [
        ("sync", "M8", "ok")
    ]
    capsys.readouterr()
    _run(monkeypatch, "housing", "view", "M8", "--at", "2026-03-06T00:00", "--db", str(db))
    assert "* M8-260305" in capsys.readouterr().out


def test_housing_sync_creates_versions_table(tmp_path, monkeypatch):
    """`housing sync` migrates a database created before housing_config_versions."""
    db = tmp_path / "test.duckdb"
    _run(monkeypatch, "db", "create", "--db", str(db))
    with duckdb.connect(str(db)) as con:
        con.execute("DROP TABLE pupitre_etl_magnet")
        con.execute("DROP TABLE housing_config_versions")
    _run(monkeypatch, "housing", "sync", "M8", "--db", str(db))
    with duckdb.connect(str(db), read_only=True) as con:
        assert con.execute("SELECT count(*) FROM housing_config_versions").fetchone()[0] == 3
