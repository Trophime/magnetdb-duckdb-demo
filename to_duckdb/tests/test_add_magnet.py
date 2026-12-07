"""Integration tests for add_magnet.py."""

import copy
import json

import duckdb
import pytest

from magnetdb_duckdb import magnetdb
from magnetdb_duckdb.commands.loading import _add_magnet as add_magnet
from magnetdb_duckdb.commands.loading import _validate_magnet
from tests.conftest import MAGNET_JSON

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _count(db_path, table):
    with duckdb.connect(str(db_path), read_only=True) as con:
        return con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def _fetch_one(db_path, sql, params=None):
    with duckdb.connect(str(db_path), read_only=True) as con:
        return con.execute(sql, params or []).fetchone()


# ---------------------------------------------------------------------------
# Happy path
# ---------------------------------------------------------------------------


def test_add_magnet_creates_magnet_row(tmp_path):
    db = tmp_path / "test.duckdb"
    add_magnet(MAGNET_JSON, db)
    row = _fetch_one(db, "SELECT name, type, status FROM magnets WHERE name = 'MAG_JSON'")
    assert row == ("MAG_JSON", "insert", "in_operation")


def test_add_magnet_creates_all_parts(tmp_path):
    db = tmp_path / "test.duckdb"
    add_magnet(MAGNET_JSON, db)
    count = _count(db, "parts")
    assert count == len(MAGNET_JSON["parts"])


def test_add_magnet_creates_all_materials(tmp_path):
    db = tmp_path / "test.duckdb"
    add_magnet(MAGNET_JSON, db)
    assert _count(db, "materials") == 2  # one per part (CU + SS)


def test_add_magnet_links_parts_to_magnet(tmp_path):
    db = tmp_path / "test.duckdb"
    add_magnet(MAGNET_JSON, db)
    count = _fetch_one(
        db,
        "SELECT COUNT(*) FROM magnet_parts WHERE magnet_name = 'MAG_JSON'",
    )[0]
    assert count == 2


def test_add_magnet_assigns_coil_index_to_helix_only(tmp_path):
    db = tmp_path / "test.duckdb"
    add_magnet(MAGNET_JSON, db)
    rows = duckdb.connect(str(db), read_only=True).execute(
        "SELECT p.type, mp.coil_index FROM magnet_parts mp "
        "JOIN parts p ON p.name = mp.part_name "
        "WHERE mp.magnet_name = 'MAG_JSON' ORDER BY mp.rank"
    ).fetchall()
    assert rows[0] == ("helix", 1)   # first part is a helix → coil_index 1
    assert rows[1] == ("ring", None)  # second part is a ring → NULL


# ---------------------------------------------------------------------------
# Idempotency
# ---------------------------------------------------------------------------


def test_add_magnet_is_idempotent(tmp_path):
    db = tmp_path / "test.duckdb"
    add_magnet(MAGNET_JSON, db)
    add_magnet(MAGNET_JSON, db)  # second call must not raise or duplicate rows
    assert _count(db, "magnets") == 1
    assert _count(db, "parts") == 2
    assert _count(db, "materials") == 2


def test_add_magnet_refuses_existing_magnet_with_extra_part(tmp_path, capsys):
    """Re-adding an existing magnet must not silently link new parts."""
    db = tmp_path / "test.duckdb"
    add_magnet(MAGNET_JSON, db)
    data = copy.deepcopy(MAGNET_JSON)
    data["parts"].append({**copy.deepcopy(data["parts"][1]), "name": "R_JSON_02"})

    with pytest.raises(SystemExit):
        add_magnet(data, db)

    assert "already exists with different content" in capsys.readouterr().out
    assert _count(db, "magnet_parts") == 2
    assert _count(db, "parts") == 2  # nothing written


def test_add_magnet_refuses_existing_magnet_with_other_part_order(tmp_path):
    db = tmp_path / "test.duckdb"
    add_magnet(MAGNET_JSON, db)
    data = copy.deepcopy(MAGNET_JSON)
    data["parts"].reverse()

    with pytest.raises(SystemExit):
        add_magnet(data, db)


def test_add_magnet_shared_material_inserted_once(tmp_path):
    """Two parts referencing the same material must not cause a duplicate key error."""
    data = copy.deepcopy(MAGNET_JSON)
    # Make both parts share the same material
    data["parts"][1]["material"] = copy.deepcopy(data["parts"][0]["material"])
    data["parts"][1]["material"]["name"] = "MAT_JSON_CU"  # same as part 0

    db = tmp_path / "test.duckdb"
    add_magnet(data, db)
    assert _count(db, "materials") == 1


# ---------------------------------------------------------------------------
# Dry run
# ---------------------------------------------------------------------------


def test_add_magnet_dry_run_writes_nothing(tmp_path):
    db = tmp_path / "test.duckdb"
    add_magnet(MAGNET_JSON, db, dry_run=True)
    assert not db.exists()


def test_add_magnet_dry_run_prints_summary(tmp_path, capsys):
    db = tmp_path / "test.duckdb"
    add_magnet(MAGNET_JSON, db, dry_run=True)
    out = capsys.readouterr().out
    assert "[dry-run]" in out
    assert "MAG_JSON" in out


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def test_add_magnet_validate_missing_name(tmp_path):
    data = {**MAGNET_JSON, "name": ""}
    with pytest.raises(SystemExit):
        add_magnet(data, tmp_path / "test.duckdb")


def test_add_magnet_validate_missing_parts(tmp_path):
    data = {**MAGNET_JSON, "parts": []}
    with pytest.raises(SystemExit):
        add_magnet(data, tmp_path / "test.duckdb")


def test_add_magnet_validate_part_missing_type(tmp_path):
    data = copy.deepcopy(MAGNET_JSON)
    del data["parts"][0]["type"]
    errors = _validate_magnet(data)
    assert any("type" in e for e in errors)


def test_add_magnet_validate_part_missing_material(tmp_path):
    data = copy.deepcopy(MAGNET_JSON)
    data["parts"][0]["material"] = {}
    errors = _validate_magnet(data)
    assert any("material" in e for e in errors)


def test_add_magnet_rejects_undated_part_and_writes_nothing(tmp_path, capsys):
    """H_JSON_01 has no coded name: without a JSON date the fallback fails."""
    data = copy.deepcopy(MAGNET_JSON)
    del data["parts"][0]["manufactured_at"]
    db = tmp_path / "test.duckdb"
    with pytest.raises(SystemExit):
        add_magnet(data, db)
    assert "Part 'H_JSON_01': no manufactured_at in JSON" in capsys.readouterr().out
    assert not db.exists()


def test_add_magnet_dry_run_rejects_undated_magnet(tmp_path, capsys):
    data = copy.deepcopy(MAGNET_JSON)
    del data["assembled_at"]
    with pytest.raises(SystemExit):
        add_magnet(data, tmp_path / "test.duckdb", dry_run=True)
    assert "Magnet 'MAG_JSON': no assembled_at in JSON" in capsys.readouterr().out


def test_add_magnet_validate_reports_unparsable_date():
    data = copy.deepcopy(MAGNET_JSON)
    data["parts"][1]["manufactured_at"] = "01/01/2020"
    errors = _validate_magnet(data)
    assert any("R_JSON_01" in e and "is not a date" in e for e in errors)


# ---------------------------------------------------------------------------
# Type inference
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("part_types,expected_magnet_type", [
    (["helix", "ring"], "insert"),
    (["bitter", "bitter"], "bitters"),
])
def test_add_magnet_infers_type(tmp_path, part_types, expected_magnet_type):
    data = copy.deepcopy(MAGNET_JSON)
    # Rebuild parts list with the desired types, reusing the first material
    template_part = data["parts"][0]
    data["parts"] = [
        {**template_part, "name": f"P_{i:02d}", "type": t}
        for i, t in enumerate(part_types)
    ]
    db = tmp_path / "test.duckdb"
    add_magnet(data, db)
    row = _fetch_one(db, "SELECT type FROM magnets WHERE name = 'MAG_JSON'")
    assert row[0] == expected_magnet_type


def test_add_magnet_rejects_mixed_coil_types(tmp_path):
    """Mixed helix+bitter parts (hybrid) are not a supported MagnetType."""
    data = copy.deepcopy(MAGNET_JSON)
    template_part = data["parts"][0]
    data["parts"] = [
        {**template_part, "name": "P_00", "type": "helix"},
        {**template_part, "name": "P_01", "type": "bitter"},
    ]
    db = tmp_path / "test.duckdb"
    with pytest.raises(SystemExit):
        add_magnet(data, db)


# ---------------------------------------------------------------------------
# CLI entry point smoke test
# ---------------------------------------------------------------------------


def test_add_magnet_with_unbuildable_geometry_loads_and_warns(tmp_path, capsys):
    """MAGNET_JSON's parts have no geometry: the magnet loads, with a warning."""
    db = tmp_path / "test.duckdb"
    add_magnet(MAGNET_JSON, db)
    out = capsys.readouterr().out
    assert _count(db, "magnets") == 1
    problem = _fetch_one(db, "SELECT geometry_problem FROM magnets WHERE name = 'MAG_JSON'")[0]
    assert problem and "H_JSON_01" in problem
    assert "[WARN]" in out and "MAG_JSON" in out


def test_add_magnet_cli(tmp_path, monkeypatch, capsys):
    json_path = tmp_path / "MAG_JSON.json"
    json_path.write_text(json.dumps(MAGNET_JSON))
    db_path = tmp_path / "cli.duckdb"

    monkeypatch.setattr("sys.argv", ["magnetdb.py", "magnet", "add", str(json_path), "--db", str(db_path)])
    magnetdb.main()

    assert _count(db_path, "magnets") == 1


# ---------------------------------------------------------------------------
# All-or-nothing (PLAN_atomic_load.md)
# ---------------------------------------------------------------------------


def _magnet_reusing_ring(name="MAG_B", assembled_at="2021-01-01"):
    """A magnet with a new helix and MAG_JSON's ring R_JSON_01."""
    helix, ring = MAGNET_JSON["parts"]
    return {"name": name, "status": "in_stock", "design_office_reference": "", "assembled_at": assembled_at,
            "parts": [{**copy.deepcopy(helix), "name": f"H_{name}"}, copy.deepcopy(ring)]}


def test_add_magnet_failure_writes_nothing_and_logs_error(tmp_path, capsys):
    db = tmp_path / "test.duckdb"
    add_magnet(MAGNET_JSON, db)
    with duckdb.connect(str(db)) as con:
        con.execute("UPDATE parts SET status = 'dead' WHERE name = 'R_JSON_01'")
    capsys.readouterr()

    with pytest.raises(SystemExit) as exc:
        add_magnet(_magnet_reusing_ring(), db)

    assert exc.value.code == 1
    assert "Error:" in capsys.readouterr().out
    assert _fetch_one(db, "SELECT COUNT(*) FROM magnets WHERE name = 'MAG_B'")[0] == 0
    assert _fetch_one(db, "SELECT COUNT(*) FROM parts WHERE name = 'H_MAG_B'")[0] == 0
    assert _fetch_one(db, "SELECT COUNT(*) FROM magnet_parts WHERE magnet_name = 'MAG_B'")[0] == 0
    assert _fetch_one(
        db, "SELECT COUNT(*) FROM operation_log WHERE record_name = 'MAG_B' AND status = 'error'"
    )[0] >= 1


def test_add_magnet_failure_rolls_back_reclaim_of_old_holder(tmp_path):
    db = tmp_path / "test.duckdb"
    add_magnet(MAGNET_JSON, db)  # MAG_JSON in operation, holds R_JSON_01
    known = {"MAG_JSON": {"magnet": "MAG_JSON", "status": "dead", "dead_parts": "ALL",
                          "changed_at": "2020-06-01 07:00:00"}}

    with pytest.raises(SystemExit):
        add_magnet(_magnet_reusing_ring(), db, known_statuses=known)

    assert _fetch_one(db, "SELECT status FROM magnets WHERE name = 'MAG_JSON'")[0] == "in_operation"
    assert _fetch_one(db, "SELECT status FROM parts WHERE name = 'R_JSON_01'")[0] == "in_operation"
    assert _fetch_one(db, "SELECT COUNT(*) FROM magnets WHERE name = 'MAG_B'")[0] == 0


# ---------------------------------------------------------------------------
# Part-ID collisions (PLAN_retired_magnet_guard.md, part B)
# ---------------------------------------------------------------------------


def test_add_magnet_refuses_part_with_other_design_office_reference(tmp_path, capsys):
    db = tmp_path / "test.duckdb"
    first = copy.deepcopy(MAGNET_JSON)
    first["parts"][1]["design_office_reference"] = "HL-27-033-C"
    add_magnet(first, db)
    second = _magnet_reusing_ring()
    second["parts"][1]["design_office_reference"] = "HL-27-033-D"
    capsys.readouterr()

    with pytest.raises(SystemExit) as exc:
        add_magnet(second, db)

    assert exc.value.code == 1
    out = capsys.readouterr().out
    assert "R_JSON_01" in out
    assert "HL-27-033-C" in out
    assert "HL-27-033-D" in out
    assert "Nothing written." in out
    assert _fetch_one(db, "SELECT COUNT(*) FROM magnets WHERE name = 'MAG_B'")[0] == 0
    assert _fetch_one(db, "SELECT COUNT(*) FROM parts WHERE name = 'H_MAG_B'")[0] == 0
    assert _fetch_one(db, "SELECT status FROM magnets WHERE name = 'MAG_JSON'")[0] == "in_operation"
