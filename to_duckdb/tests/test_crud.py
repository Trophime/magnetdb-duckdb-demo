"""Unit tests for crud.py — one function per concern."""

import json
from datetime import datetime, timedelta

import pytest

from magnetdb_duckdb.crud import (
    _find_assembly_for_timestamp,
    _log_operation,
    _parse_overview_filename,
    _postprocess_overview_record,
    assembled_at_from_name,
    build_overview_records_from_operationaldata,
    decommission_assembly,
    delete_assembly,
    delete_magnet,
    exists,
    infer_magnet_type,
    infer_operating_mode,
    infer_overview_record_fields,
    insert_assembly,
    insert_assembly_magnets,
    insert_experiments,
    insert_magnet,
    insert_magnet_part_row,
    insert_magnet_parts,
    insert_material,
    insert_overview_record_from_dict,
    insert_part,
    manufactured_at_from_name,
    merge_duplicate_pupitre_records,
    parse_timestamp,
    resolve_assembled_at,
    resolve_manufactured_at,
    resolve_overview_assembly,
    update_assembly_from_json,
    update_assembly_magnet,
    update_magnet_from_json,
    update_magnet_status,
    update_material_from_json,
    update_part_from_json,
    update_part_status,
    view_assemblies,
    view_assembly,
    view_magnet,
    view_magnets,
    view_operationaldata,
    view_overview_records,
)
from magnetdb_duckdb.populate import FILE_TZ
from tests.conftest import (
    ASSEMBLY_DATA,
    MAGNET_DATA,
    MATERIAL_COPPER,
    MATERIAL_STEEL,
    PART_HELIX,
    PART_RING,
)
from tests.test_magnet_geometry import SUPRA_GEOMETRY, add_supras_magnet


def _undated(data: dict, field: str) -> dict:
    """Copy of a fixture dict without its JSON date *field*, so the name-derived date applies."""
    return {k: v for k, v in data.items() if k != field}


# ---------------------------------------------------------------------------
# exists()
# ---------------------------------------------------------------------------


def test_exists_returns_false_before_insert(con):
    assert exists(con, "materials", "NONEXISTENT") is False


def test_exists_returns_true_after_insert(con):
    insert_material(con, MATERIAL_COPPER, verbose=False)
    assert exists(con, "materials", "MAT_COPPER") is True


# ---------------------------------------------------------------------------
# _log_operation()
# ---------------------------------------------------------------------------


def test_log_operation_returns_new_row_id(con):
    first = _log_operation(con, "update", "parts", "P1")
    second = _log_operation(con, "update", "parts", "P2", details={"a": 1})
    assert second > first
    row = con.execute("SELECT record_name FROM operation_log WHERE id = ?", [second]).fetchone()
    assert row[0] == "P2"


# ---------------------------------------------------------------------------
# insert_material()
# ---------------------------------------------------------------------------


def test_insert_material_creates_row(con):
    insert_material(con, MATERIAL_COPPER, verbose=False)
    row = con.execute("SELECT nuance FROM materials WHERE name = 'MAT_COPPER'").fetchone()
    assert row is not None
    assert row[0] == "CuAg2.75"


def test_insert_material_skips_duplicate(con):
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_material(con, MATERIAL_COPPER, verbose=False)
    count = con.execute("SELECT COUNT(*) FROM materials WHERE name = 'MAT_COPPER'").fetchone()[0]
    assert count == 1


def test_insert_material_stores_null_for_missing_optional_fields(con):
    minimal = {"name": "MAT_MINIMAL", "nuance": "Cu", "rpe": None}
    insert_material(con, minimal, verbose=False)
    row = con.execute("SELECT description FROM materials WHERE name = 'MAT_MINIMAL'").fetchone()
    assert row[0] is None


def test_insert_material_logs_ok_row(con):
    insert_material(con, MATERIAL_COPPER, verbose=False)
    row = con.execute(
        "SELECT operation, table_name, record_name, status FROM operation_log "
        "WHERE table_name = 'materials' AND record_name = 'MAT_COPPER'"
    ).fetchone()
    assert row == ("insert", "materials", "MAT_COPPER", "ok")


# ---------------------------------------------------------------------------
# insert_part()
# ---------------------------------------------------------------------------


def test_insert_part_creates_row(con):
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_part(con, PART_HELIX, verbose=False)
    row = con.execute("SELECT type, material_name FROM parts WHERE name = 'HELIX_01'").fetchone()
    assert row == ("helix", "MAT_COPPER")


def test_insert_part_skips_duplicate(con):
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_part(con, PART_HELIX, verbose=False)
    insert_part(con, PART_HELIX, verbose=False)
    count = con.execute("SELECT COUNT(*) FROM parts WHERE name = 'HELIX_01'").fetchone()[0]
    assert count == 1


def test_insert_part_accepts_nested_material_dict(con):
    """Part dict may carry the full material under 'material' instead of 'material_name'."""
    insert_material(con, MATERIAL_COPPER, verbose=False)
    part_with_nested = {**PART_HELIX, "name": "H_NESTED", "material_name": None,
                        "material": {"name": "MAT_COPPER"}}
    insert_part(con, part_with_nested, verbose=False)
    row = con.execute("SELECT material_name FROM parts WHERE name = 'H_NESTED'").fetchone()
    assert row[0] == "MAT_COPPER"


def test_insert_part_defaults_status_to_in_stock(con):
    insert_material(con, MATERIAL_COPPER, verbose=False)
    part = {k: v for k, v in PART_HELIX.items() if k != "status"}
    insert_part(con, part, verbose=False)
    row = con.execute("SELECT status FROM parts WHERE name = 'HELIX_01'").fetchone()
    assert row[0] == "in_stock"


def test_insert_part_honors_explicit_status(con):
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_part(con, {**PART_HELIX, "status": "in_study"}, verbose=False)
    row = con.execute("SELECT status FROM parts WHERE name = 'HELIX_01'").fetchone()
    assert row[0] == "in_study"


def test_insert_part_rejects_invalid_status(con):
    insert_material(con, MATERIAL_COPPER, verbose=False)
    with pytest.raises(ValueError):
        insert_part(con, {**PART_HELIX, "status": "bogus"}, verbose=False)


def test_insert_part_rejects_unknown_material(con):
    with pytest.raises(ValueError, match="NOPE"):
        insert_part(con, {**PART_HELIX, "material_name": "NOPE"}, verbose=False)
    assert exists(con, "parts", "HELIX_01") is False


def test_insert_part_sets_manufactured_at_from_conforming_name(con, capsys):
    """Without a JSON date, the coded name is the fallback — and it warns."""
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_part(con, {**_undated(PART_HELIX, "manufactured_at"), "name": "H23012001"}, verbose=False)
    row = con.execute("SELECT manufactured_at FROM parts WHERE name = 'H23012001'").fetchone()
    assert str(row[0]) == "2023-01-20 00:00:00"
    out = capsys.readouterr().out
    assert "[WARN] part 'H23012001': no manufactured_at in JSON" in out
    assert "using 2023-01-20 from its name" in out


def test_insert_part_rejects_missing_manufactured_at_for_non_conforming_name(con):
    """No JSON date and no coded name: the fallback fails, nothing is written."""
    insert_material(con, MATERIAL_COPPER, verbose=False)
    with pytest.raises(ValueError, match="no manufactured_at in JSON and none can be derived"):
        insert_part(con, {**_undated(PART_HELIX, "manufactured_at"), "name": "M9Bi"}, verbose=False)
    assert exists(con, "parts", "M9Bi") is False


def test_insert_part_uses_manufactured_at_from_json(con, capsys):
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_part(con, {**PART_HELIX, "name": "M9Bi", "manufactured_at": "2013-01-19"}, verbose=False)
    row = con.execute("SELECT manufactured_at FROM parts WHERE name = 'M9Bi'").fetchone()
    assert str(row[0]) == "2013-01-19 00:00:00"
    assert "[WARN]" not in capsys.readouterr().out


def test_insert_part_keeps_time_of_day_from_json(con):
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_part(
        con, {**PART_HELIX, "name": "HybridSupra", "manufactured_at": "2021-12-25 08:00:00"}, verbose=False
    )
    row = con.execute("SELECT manufactured_at FROM parts WHERE name = 'HybridSupra'").fetchone()
    assert str(row[0]) == "2021-12-25 08:00:00"


def test_insert_part_json_date_wins_over_name_and_warns(con, capsys):
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_part(con, {**PART_HELIX, "name": "H23012001", "manufactured_at": "2023-01-21"}, verbose=False)
    row = con.execute("SELECT manufactured_at FROM parts WHERE name = 'H23012001'").fetchone()
    assert str(row[0]) == "2023-01-21 00:00:00"
    out = capsys.readouterr().out
    assert "[WARN] part 'H23012001': manufactured_at 2023-01-21 in JSON differs from 2023-01-20" in out


@pytest.mark.parametrize("value", ["20/01/2023", "2023-13-01", "yesterday"])
def test_insert_part_rejects_unparsable_manufactured_at(con, value):
    insert_material(con, MATERIAL_COPPER, verbose=False)
    with pytest.raises(ValueError, match="is not a date"):
        insert_part(con, {**PART_HELIX, "manufactured_at": value}, verbose=False)
    assert exists(con, "parts", PART_HELIX["name"]) is False


@pytest.mark.parametrize("value", ["1979-12-31", "2999-01-01"])
def test_insert_part_rejects_implausible_manufactured_at(con, value):
    insert_material(con, MATERIAL_COPPER, verbose=False)
    with pytest.raises(ValueError, match="outside the plausible range"):
        insert_part(con, {**PART_HELIX, "manufactured_at": value}, verbose=False)


def test_insert_part_ignores_created_at_for_manufactured_at(con):
    """The JSON export's own created_at must not influence manufactured_at."""
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_part(
        con,
        {**_undated(PART_HELIX, "manufactured_at"), "name": "H23012001", "created_at": "1999-01-01T00:00:00Z"},
        verbose=False,
    )
    row = con.execute("SELECT manufactured_at FROM parts WHERE name = 'H23012001'").fetchone()
    assert str(row[0]) == "2023-01-20 00:00:00"


# ---------------------------------------------------------------------------
# infer_magnet_type()
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("parts,expected", [
    ([{"type": "helix"}, {"type": "helix"}, {"type": "ring"}], "insert"),
    ([{"type": "bitter"}, {"type": "bitter"}], "bitters"),
    ([{"type": "supra"}, {"type": "supra"}], "supras"),
])
def test_infer_magnet_type(parts, expected):
    assert infer_magnet_type(parts) == expected


@pytest.mark.parametrize("parts", [
    [{"type": "helix"}, {"type": "bitter"}],  # mixed/hybrid — unsupported
    [{"type": "ring"}, {"type": "lead"}],     # no coil part at all
    [],
])
def test_infer_magnet_type_raises_for_invalid_coil_types(parts):
    with pytest.raises(ValueError):
        infer_magnet_type(parts)


# ---------------------------------------------------------------------------
# insert_magnet()
# ---------------------------------------------------------------------------


def test_insert_magnet_creates_row(con):
    insert_magnet(con, MAGNET_DATA, "insert", verbose=False)
    row = con.execute("SELECT type, status FROM magnets WHERE name = 'MAG_01'").fetchone()
    assert row == ("insert", "in_operation")


def test_insert_magnet_skips_duplicate(con):
    insert_magnet(con, MAGNET_DATA, "insert", verbose=False)
    insert_magnet(con, MAGNET_DATA, "insert", verbose=False)
    count = con.execute("SELECT COUNT(*) FROM magnets WHERE name = 'MAG_01'").fetchone()[0]
    assert count == 1


def test_insert_magnet_defaults_status_to_in_stock(con):
    data = {k: v for k, v in MAGNET_DATA.items() if k != "status"}
    insert_magnet(con, data, "insert", verbose=False)
    row = con.execute("SELECT status FROM magnets WHERE name = 'MAG_01'").fetchone()
    assert row[0] == "in_stock"


def test_insert_magnet_rejects_invalid_status(con):
    with pytest.raises(ValueError):
        insert_magnet(con, {**MAGNET_DATA, "status": "bogus"}, "insert", verbose=False)


def test_insert_magnet_sets_assembled_at_from_conforming_name(con, capsys):
    """Without a JSON date, the coded name is the fallback — and it warns."""
    insert_magnet(con, {**_undated(MAGNET_DATA, "assembled_at"), "name": "M23012001"}, "insert", verbose=False)
    row = con.execute("SELECT assembled_at FROM magnets WHERE name = 'M23012001'").fetchone()
    assert str(row[0]) == "2023-01-20 00:00:00"
    assert "[WARN] magnet 'M23012001': no assembled_at in JSON" in capsys.readouterr().out


def test_insert_magnet_rejects_missing_assembled_at_for_non_conforming_name(con):
    """No JSON date and no coded name: the fallback fails, nothing is written."""
    with pytest.raises(ValueError, match="no assembled_at in JSON and none can be derived"):
        insert_magnet(con, {**_undated(MAGNET_DATA, "assembled_at"), "name": "M9Bitters"}, "insert", verbose=False)
    assert exists(con, "magnets", "M9Bitters") is False


def test_insert_magnet_uses_assembled_at_from_json(con, capsys):
    insert_magnet(con, {**MAGNET_DATA, "name": "M9Bitters", "assembled_at": "2013-01-29"}, "insert", verbose=False)
    row = con.execute("SELECT assembled_at FROM magnets WHERE name = 'M9Bitters'").fetchone()
    assert str(row[0]) == "2013-01-29 00:00:00"
    assert "[WARN]" not in capsys.readouterr().out


def test_insert_magnet_rejects_implausible_assembled_at(con):
    with pytest.raises(ValueError, match="outside the plausible range"):
        insert_magnet(con, {**MAGNET_DATA, "assembled_at": "2999-01-01"}, "insert", verbose=False)
    assert exists(con, "magnets", MAGNET_DATA["name"]) is False


def test_insert_magnet_ignores_created_at_for_assembled_at(con):
    """The JSON export's own created_at must not influence assembled_at."""
    insert_magnet(
        con,
        {**_undated(MAGNET_DATA, "assembled_at"), "name": "M23012001", "created_at": "1999-01-01T00:00:00Z"},
        "insert",
        verbose=False,
    )
    row = con.execute("SELECT assembled_at FROM magnets WHERE name = 'M23012001'").fetchone()
    assert str(row[0]) == "2023-01-20 00:00:00"


# ---------------------------------------------------------------------------
# insert_magnet_parts()
# ---------------------------------------------------------------------------


def test_insert_magnet_parts_assigns_coil_index(con):
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_material(con, MATERIAL_STEEL, verbose=False)
    insert_part(con, {**PART_HELIX, "status": "in_stock"}, verbose=False)
    insert_part(con, {**PART_RING, "status": "in_stock"}, verbose=False)
    insert_magnet(con, MAGNET_DATA, "insert", verbose=False)

    parts = [{"name": "HELIX_01", "type": "helix"}, {"name": "RING_01", "type": "ring"}]
    insert_magnet_parts(con, "MAG_01", parts, verbose=False)

    rows = con.execute(
        "SELECT part_name, rank, coil_index FROM magnet_parts WHERE magnet_name = 'MAG_01' ORDER BY rank"
    ).fetchall()
    assert rows[0] == ("HELIX_01", 0, 1)   # helix → coil_index 1
    assert rows[1] == ("RING_01", 1, None)  # ring  → NULL


def test_insert_magnet_parts_skips_duplicate(con):
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_part(con, {**PART_HELIX, "status": "in_stock"}, verbose=False)
    insert_magnet(con, MAGNET_DATA, "insert", verbose=False)

    parts = [{"name": "HELIX_01", "type": "helix"}]
    insert_magnet_parts(con, "MAG_01", parts, verbose=False)
    insert_magnet_parts(con, "MAG_01", parts, verbose=False)

    count = con.execute("SELECT COUNT(*) FROM magnet_parts WHERE magnet_name = 'MAG_01'").fetchone()[0]
    assert count == 1


def test_insert_magnet_parts_multiple_coil_channels(con):
    """Three helices must get sequential coil_index 1, 2, 3."""
    mats = {**MATERIAL_COPPER}
    insert_material(con, mats, verbose=False)
    for i in range(1, 4):
        insert_part(con, {**PART_HELIX, "name": f"H_{i:02d}", "status": "in_stock"}, verbose=False)
    insert_magnet(con, MAGNET_DATA, "insert", verbose=False)

    parts = [{"name": f"H_{i:02d}", "type": "helix"} for i in range(1, 4)]
    insert_magnet_parts(con, "MAG_01", parts, verbose=False)

    indexes = con.execute(
        "SELECT coil_index FROM magnet_parts WHERE magnet_name = 'MAG_01' ORDER BY rank"
    ).fetchall()
    assert [r[0] for r in indexes] == [1, 2, 3]


def test_insert_magnet_parts_promotes_part_to_in_operation(con):
    """A part is promoted to in_operation as soon as it's attached to a
    magnet — no assembly involved at all."""
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_material(con, MATERIAL_STEEL, verbose=False)
    insert_part(con, {**PART_HELIX, "status": "in_stock"}, verbose=False)
    insert_part(con, {**PART_RING, "status": "in_stock"}, verbose=False)
    insert_magnet(con, MAGNET_DATA, "insert", verbose=False)

    parts = [{"name": "HELIX_01", "type": "helix"}, {"name": "RING_01", "type": "ring"}]
    insert_magnet_parts(con, "MAG_01", parts, verbose=False)

    assert con.execute("SELECT status FROM parts WHERE name = 'HELIX_01'").fetchone()[0] == "in_operation"
    assert con.execute("SELECT status FROM parts WHERE name = 'RING_01'").fetchone()[0] == "in_operation"


def test_insert_magnet_parts_rejects_non_in_stock_part(con):
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_part(con, {**PART_HELIX, "status": "in_operation"}, verbose=False)
    insert_magnet(con, MAGNET_DATA, "insert", verbose=False)
    with pytest.raises(ValueError, match="not 'in_stock'"):
        insert_magnet_parts(con, "MAG_01", [{"name": "HELIX_01", "type": "helix"}], verbose=False)


def _magnet_parts_log(con):
    return con.execute(
        "SELECT operation, record_name, status, details FROM operation_log "
        "WHERE table_name = 'magnet_parts' ORDER BY id"
    ).fetchall()


def test_insert_magnet_parts_logs_operation_log_row(con):
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_material(con, MATERIAL_STEEL, verbose=False)
    insert_part(con, {**PART_HELIX, "status": "in_stock"}, verbose=False)
    insert_part(con, {**PART_RING, "status": "in_stock"}, verbose=False)
    insert_magnet(con, MAGNET_DATA, "insert", verbose=False)

    parts = [{"name": "HELIX_01", "type": "helix"}, {"name": "RING_01", "type": "ring"}]
    insert_magnet_parts(con, "MAG_01", parts, verbose=False)

    rows = _magnet_parts_log(con)
    assert [(op, rec, status) for op, rec, status, _ in rows] == [("insert", "MAG_01", "ok")]
    assert json.loads(rows[0][3]) == {"parts": ["HELIX_01", "RING_01"], "inserted": 2, "already_present": 0}


def test_insert_magnet_parts_logs_error_row(con):
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_part(con, {**PART_HELIX, "status": "in_operation"}, verbose=False)
    insert_magnet(con, MAGNET_DATA, "insert", verbose=False)
    with pytest.raises(ValueError):
        insert_magnet_parts(con, "MAG_01", [{"name": "HELIX_01", "type": "helix"}], verbose=False)

    rows = _magnet_parts_log(con)
    assert [(op, rec, status) for op, rec, status, _ in rows] == [("insert", "MAG_01", "error")]
    assert "not 'in_stock'" in json.loads(rows[0][3])["error"]


def test_insert_magnet_parts_reuse_retires_old_magnet_and_closes_its_assembly(con):
    """A part already held by another still-active magnet is reclaimed: the
    old magnet is retired, its open assembly link is auto-closed (fallback
    07:00 same day as the new magnet's assembled_at), and the part links to
    the new magnet."""
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_part(con, {**PART_HELIX, "status": "in_stock"}, verbose=False)
    insert_magnet(con, {**_undated(MAGNET_DATA, "assembled_at"), "name": "M19061901", "status": "in_stock"}, "insert", verbose=False)
    insert_magnet_parts(con, "M19061901", [{"name": "HELIX_01", "type": "helix"}], verbose=False)
    insert_assembly(con, {
        "name": "OLD_A", "housing": "M9",
        "commissioned_at": "2019-06-19 08:00:00", "decommissioned_at": None,
    }, verbose=False)
    insert_assembly_magnets(con, "OLD_A", ["M19061901"], verbose=False)
    assert con.execute("SELECT status FROM parts WHERE name = 'HELIX_01'").fetchone()[0] == "in_operation"

    insert_magnet(con, {**_undated(MAGNET_DATA, "assembled_at"), "name": "M20022001", "status": "in_stock"}, "insert", verbose=False)
    insert_magnet_parts(con, "M20022001", [{"name": "HELIX_01", "type": "helix"}], verbose=False)

    assert con.execute("SELECT status FROM magnets WHERE name = 'M19061901'").fetchone()[0] == "retired"
    a_status, a_decommissioned_at = con.execute(
        "SELECT status, decommissioned_at FROM assemblies WHERE name = 'OLD_A'"
    ).fetchone()
    assert a_status == "disassembled"
    assert a_decommissioned_at.isoformat() == "2020-02-20T07:00:00"
    assert con.execute(
        "SELECT 1 FROM magnet_parts WHERE magnet_name = 'M20022001' AND part_name = 'HELIX_01'"
    ).fetchone() is not None
    assert con.execute("SELECT status FROM parts WHERE name = 'HELIX_01'").fetchone()[0] == "in_operation"


def test_insert_magnet_parts_reuse_does_not_override_explicit_decommissioned_at(con):
    """If the old assembly link already carries an explicit decommissioned_at,
    reclaiming the part must not touch it."""
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_part(con, {**PART_HELIX, "status": "in_stock"}, verbose=False)
    insert_magnet(con, {**_undated(MAGNET_DATA, "assembled_at"), "name": "M19061901", "status": "in_stock"}, "insert", verbose=False)
    insert_magnet_parts(con, "M19061901", [{"name": "HELIX_01", "type": "helix"}], verbose=False)
    insert_assembly(con, {
        "name": "OLD_A", "housing": "M9",
        "commissioned_at": "2019-06-19 08:00:00", "decommissioned_at": None,
    }, verbose=False)
    insert_assembly_magnets(con, "OLD_A", ["M19061901"], verbose=False)
    con.execute(
        "UPDATE assembly_magnets SET decommissioned_at = '2019-12-31 07:00:00' "
        "WHERE assembly_name = 'OLD_A' AND magnet_name = 'M19061901'"
    )

    insert_magnet(con, {**_undated(MAGNET_DATA, "assembled_at"), "name": "M20022001", "status": "in_stock"}, "insert", verbose=False)
    insert_magnet_parts(con, "M20022001", [{"name": "HELIX_01", "type": "helix"}], verbose=False)

    assert con.execute("SELECT status FROM magnets WHERE name = 'M19061901'").fetchone()[0] == "retired"
    assembly_decommissioned_at = con.execute(
        "SELECT decommissioned_at FROM assemblies WHERE name = 'OLD_A'"
    ).fetchone()[0]
    assert assembly_decommissioned_at is None


def test_insert_magnet_parts_rejects_unknown_part(con):
    insert_magnet(con, MAGNET_DATA, "insert", verbose=False)
    with pytest.raises(ValueError, match="not found"):
        insert_magnet_parts(con, "MAG_01", [{"name": "NOPE", "type": "helix"}], verbose=False)


def test_insert_magnet_parts_rejection_writes_zero_rows(con):
    """A rejected call must leave zero magnet_parts rows — validated up front,
    before any row is inserted, so a bad part later in the list doesn't leave
    a partial set from the good parts earlier in the list."""
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_material(con, MATERIAL_STEEL, verbose=False)
    insert_part(con, {**PART_HELIX, "status": "in_stock"}, verbose=False)
    insert_part(con, {**PART_RING, "status": "in_operation"}, verbose=False)
    insert_magnet(con, MAGNET_DATA, "insert", verbose=False)
    parts = [{"name": "HELIX_01", "type": "helix"}, {"name": "RING_01", "type": "ring"}]
    with pytest.raises(ValueError):
        insert_magnet_parts(con, "MAG_01", parts, verbose=False)
    count = con.execute("SELECT COUNT(*) FROM magnet_parts WHERE magnet_name = 'MAG_01'").fetchone()[0]
    assert count == 0


def test_insert_magnet_parts_warns_when_part_made_after_magnet(con, capsys):
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_part(con, {**PART_HELIX, "status": "in_stock", "manufactured_at": "2021-03-04"}, verbose=False)
    insert_magnet(con, MAGNET_DATA, "insert", verbose=False)  # assembled 2020-01-01
    insert_magnet_parts(con, "MAG_01", [{"name": "HELIX_01", "type": "helix"}], verbose=False)
    assert (
        "[WARN] helix 'HELIX_01' made 2021-03-04, after magnet 'MAG_01' assembled 2020-01-01."
        in capsys.readouterr().out
    )
    # a warning only: the part is still linked
    assert con.execute("SELECT 1 FROM magnet_parts WHERE part_name = 'HELIX_01'").fetchone() is not None


def test_insert_magnet_parts_same_day_part_does_not_warn(con, capsys):
    """Dates are compared by day: a part made at 08:00 on the assembly day is fine."""
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_part(con, {**PART_HELIX, "status": "in_stock", "manufactured_at": "2020-01-01 08:00:00"}, verbose=False)
    insert_magnet(con, MAGNET_DATA, "insert", verbose=False)
    insert_magnet_parts(con, "MAG_01", [{"name": "HELIX_01", "type": "helix"}], verbose=False)
    assert "[WARN]" not in capsys.readouterr().out


def test_insert_magnet_parts_dates_attach_event_with_stored_assembled_at(con):
    """An uncoded magnet's JSON assembled_at (not the import time) dates the part's attach event."""
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_part(con, {**PART_HELIX, "status": "in_stock", "manufactured_at": "2013-01-19"}, verbose=False)
    insert_magnet(con, {**MAGNET_DATA, "name": "M9Bitters", "assembled_at": "2013-01-29"}, "insert", verbose=False)
    insert_magnet_parts(con, "M9Bitters", [{"name": "HELIX_01", "type": "helix"}], verbose=False)
    history = json.loads(con.execute("SELECT status_history FROM parts WHERE name = 'HELIX_01'").fetchone()[0])
    attach = [e for e in history if e["description"] == "Attached to magnet 'M9Bitters'."]
    assert attach and attach[0]["date"] == "2013-01-29"


def test_insert_magnet_parts_reuse_retires_with_stored_assembled_at(con):
    """Reclaiming a part for an uncoded magnet uses its JSON assembled_at for the retirement."""
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_part(con, {**PART_HELIX, "status": "in_stock", "manufactured_at": "2019-01-01"}, verbose=False)
    insert_magnet(con, {**MAGNET_DATA, "name": "OLD_MAG", "status": "in_stock", "assembled_at": "2019-06-19"},
                  "insert", verbose=False)
    insert_magnet_parts(con, "OLD_MAG", [{"name": "HELIX_01", "type": "helix"}], verbose=False)
    insert_assembly(con, {
        "name": "OLD_A", "housing": "M9",
        "commissioned_at": "2019-06-19 08:00:00", "decommissioned_at": None,
    }, verbose=False)
    insert_assembly_magnets(con, "OLD_A", ["OLD_MAG"], verbose=False)

    insert_magnet(con, {**MAGNET_DATA, "name": "NEW_MAG", "status": "in_stock", "assembled_at": "2020-02-20"},
                  "insert", verbose=False)
    insert_magnet_parts(con, "NEW_MAG", [{"name": "HELIX_01", "type": "helix"}], verbose=False)

    a_decommissioned_at = con.execute(
        "SELECT decommissioned_at FROM assemblies WHERE name = 'OLD_A'"
    ).fetchone()[0]
    assert a_decommissioned_at.isoformat() == "2020-02-20T07:00:00"
    history = json.loads(con.execute("SELECT status_history FROM magnets WHERE name = 'OLD_MAG'").fetchone()[0])
    retired = [e for e in history if e["status"] == "retired"]
    assert retired and retired[0]["date"] == "2020-02-20 07:00:00"


def _old_magnet_in_open_assembly(con):
    """OLD_MAG (assembled 2019-06-19, open link in OLD_A) holds HELIX_01; NEW_MAG is assembled 2020-02-20."""
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_part(con, {**PART_HELIX, "status": "in_stock", "manufactured_at": "2019-01-01"}, verbose=False)
    insert_magnet(con, {**MAGNET_DATA, "name": "OLD_MAG", "status": "in_stock", "assembled_at": "2019-06-19"},
                  "insert", verbose=False)
    insert_magnet_parts(con, "OLD_MAG", [{"name": "HELIX_01", "type": "helix"}], verbose=False)
    insert_assembly(con, {
        "name": "OLD_A", "housing": "M9",
        "commissioned_at": "2019-06-19 08:00:00", "decommissioned_at": None,
    }, verbose=False)
    insert_assembly_magnets(con, "OLD_A", ["OLD_MAG"], verbose=False)
    insert_magnet(con, {**MAGNET_DATA, "name": "NEW_MAG", "status": "in_stock", "assembled_at": "2020-02-20"},
                  "insert", verbose=False)


def _magnet_history(con, name):
    return json.loads(con.execute("SELECT status_history FROM magnets WHERE name = ?", [name]).fetchone()[0])


def test_insert_magnet_parts_reuse_applies_known_retirement_instead_of_superseded(con):
    _old_magnet_in_open_assembly(con)
    known = {"OLD_MAG": {"magnet": "OLD_MAG", "status": "retired", "description": "Known retirement.",
                         "changed_at": "2019-12-01 07:00:00"}}

    insert_magnet_parts(con, "NEW_MAG", [{"name": "HELIX_01", "type": "helix"}], verbose=False,
                        known_statuses=known)

    history = _magnet_history(con, "OLD_MAG")
    assert [(e["status"], e["date"], e["description"]) for e in history if e["status"] == "retired"] == [
        ("retired", "2019-12-01 07:00:00", "Known retirement.")
    ]
    assert not any("Superseded" in e["description"] for e in history)
    assert con.execute(
        "SELECT decommissioned_at FROM assemblies WHERE name = 'OLD_A'"
    ).fetchone()[0].isoformat() == "2019-12-01T07:00:00"
    assert con.execute(
        "SELECT 1 FROM magnet_parts WHERE magnet_name = 'NEW_MAG' AND part_name = 'HELIX_01'"
    ).fetchone() is not None


def test_insert_magnet_parts_reuse_of_known_dead_magnet_part_raises(con):
    _old_magnet_in_open_assembly(con)
    known = {"OLD_MAG": {"magnet": "OLD_MAG", "status": "dead", "dead_parts": "ALL",
                         "description": "Incident.", "changed_at": "2019-12-01 07:00:00"}}

    with pytest.raises(ValueError, match="'dead'"):
        insert_magnet_parts(con, "NEW_MAG", [{"name": "HELIX_01", "type": "helix"}], verbose=False,
                            known_statuses=known)

    assert con.execute("SELECT status FROM magnets WHERE name = 'OLD_MAG'").fetchone()[0] == "dead"
    assert con.execute("SELECT status FROM parts WHERE name = 'HELIX_01'").fetchone()[0] == "dead"
    assert con.execute("SELECT COUNT(*) FROM magnet_parts WHERE magnet_name = 'NEW_MAG'").fetchone()[0] == 0
    assert not any("Superseded" in e["description"] for e in _magnet_history(con, "OLD_MAG"))


def test_insert_magnet_parts_reuse_of_known_retired_part_raises(con):
    _old_magnet_in_open_assembly(con)
    known = {"OLD_MAG": {"magnet": "OLD_MAG", "status": "retired", "retired_parts": ["HELIX_01"],
                         "description": "Coil withdrawn.", "changed_at": "2019-12-01 07:00:00"}}

    with pytest.raises(ValueError, match="'retired'"):
        insert_magnet_parts(con, "NEW_MAG", [{"name": "HELIX_01", "type": "helix"}], verbose=False,
                            known_statuses=known)

    assert con.execute("SELECT status FROM magnets WHERE name = 'OLD_MAG'").fetchone()[0] == "retired"
    assert con.execute("SELECT status FROM parts WHERE name = 'HELIX_01'").fetchone()[0] == "retired"
    assert con.execute("SELECT COUNT(*) FROM magnet_parts WHERE magnet_name = 'NEW_MAG'").fetchone()[0] == 0


def test_insert_magnet_parts_known_status_after_new_magnet_still_supersedes(con):
    _old_magnet_in_open_assembly(con)
    known = {"OLD_MAG": {"magnet": "OLD_MAG", "status": "retired", "changed_at": "2021-01-01 07:00:00"}}

    insert_magnet_parts(con, "NEW_MAG", [{"name": "HELIX_01", "type": "helix"}], verbose=False,
                        known_statuses=known)

    retired = [e for e in _magnet_history(con, "OLD_MAG") if e["status"] == "retired"]
    assert [(e["date"], e["description"]) for e in retired] == [
        ("2020-02-20 07:00:00", "Superseded by magnet 'NEW_MAG'.")
    ]


def test_insert_assembly_magnets_warns_when_magnet_assembled_after_commissioning(con, capsys):
    insert_magnet(con, {**MAGNET_DATA, "assembled_at": "2025-06-01"}, "insert", verbose=False)
    insert_assembly(con, ASSEMBLY_DATA, verbose=False)  # commissioned 2025-01-01
    insert_assembly_magnets(con, "ASSEMBLY_01", ["MAG_01"], verbose=False)
    assert (
        "[WARN] magnet 'MAG_01' assembled 2025-06-01, after assembly 'ASSEMBLY_01' commissioned 2025-01-01."
        in capsys.readouterr().out
    )
    assert con.execute("SELECT 1 FROM assembly_magnets WHERE magnet_name = 'MAG_01'").fetchone() is not None


def test_insert_assembly_magnets_does_not_warn_for_magnet_assembled_before(con, capsys):
    insert_magnet(con, MAGNET_DATA, "insert", verbose=False)  # assembled 2020-01-01
    insert_assembly(con, ASSEMBLY_DATA, verbose=False)
    insert_assembly_magnets(con, "ASSEMBLY_01", ["MAG_01"], verbose=False)
    assert "[WARN]" not in capsys.readouterr().out


# ---------------------------------------------------------------------------
# resolve_manufactured_at() / resolve_assembled_at()
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("value", [None, "None", "null", ""])
def test_resolve_manufactured_at_treats_empty_values_as_missing(value):
    with pytest.raises(ValueError, match="none can be derived"):
        resolve_manufactured_at({"name": "M9Bi", "manufactured_at": value})


def test_resolve_manufactured_at_returns_json_value_without_warning():
    assert resolve_manufactured_at({"name": "M9Bi", "manufactured_at": "2013-01-19"}) == ("2013-01-19", [])


def test_resolve_assembled_at_falls_back_to_name_with_warning():
    value, warnings = resolve_assembled_at({"name": "M23012001"})
    assert value == "2023-01-20"
    assert warnings == ["  [WARN] magnet 'M23012001': no assembled_at in JSON — using 2023-01-20 from its name."]


# ---------------------------------------------------------------------------
# insert_magnet_part_row()
# ---------------------------------------------------------------------------


def test_insert_magnet_part_row_inserts(con_populated):
    count = con_populated.execute(
        "SELECT COUNT(*) FROM magnet_parts WHERE magnet_name = 'MAG_01'"
    ).fetchone()[0]
    assert count == 2  # HELIX_01 + RING_01 from fixture


def test_insert_magnet_part_row_skips_duplicate(con_populated):
    insert_magnet_part_row(con_populated, "MAG_01", "HELIX_01", 0, 1)
    count = con_populated.execute(
        "SELECT COUNT(*) FROM magnet_parts WHERE magnet_name = 'MAG_01' AND part_name = 'HELIX_01'"
    ).fetchone()[0]
    assert count == 1


# ---------------------------------------------------------------------------
# parse_timestamp()
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("value,expected", [
    (None, None),
    ("None", None),
    ("null", None),
    ("NULL", None),
    ("", None),
    ("2025-01-01 00:00:00", "2025-01-01 00:00:00"),
    ("2025-11-12", "2025-11-12"),
])
def test_parse_timestamp(value, expected):
    assert parse_timestamp(value) == expected


# ---------------------------------------------------------------------------
# assembled_at_from_name() / manufactured_at_from_name()
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name,expected", [
    ("M23012001", "2023-01-20"),
    ("M09052601", "2009-05-26"),
    ("M9Bitters", None),
    ("M10Bitters", None),
    ("H23012001", None),  # wrong prefix for a magnet
    ("M231301", None),  # too short to carry a 2-digit serial
    ("M23132001", None),  # month 13 is invalid
])
def test_assembled_at_from_name(name, expected):
    assert assembled_at_from_name(name) == expected


@pytest.mark.parametrize("name,expected", [
    ("H23012001", "2023-01-20"),
    ("R09052601", "2009-05-26"),
    ("M9Bi", None),
    ("M9_newBi08", None),
    ("M23012001", None),  # wrong prefix for a part
])
def test_manufactured_at_from_name(name, expected):
    assert manufactured_at_from_name(name) == expected


# ---------------------------------------------------------------------------
# insert_assembly()
# ---------------------------------------------------------------------------


def test_insert_assembly_creates_row(con):
    insert_assembly(con, ASSEMBLY_DATA, verbose=False)
    row = con.execute(
        "SELECT housing, status FROM assemblies WHERE name = 'ASSEMBLY_01'"
    ).fetchone()
    assert row == ("M10", "in_operation")


def test_insert_assembly_skips_duplicate(con):
    insert_assembly(con, ASSEMBLY_DATA, verbose=False)
    insert_assembly(con, ASSEMBLY_DATA, verbose=False)
    count = con.execute("SELECT COUNT(*) FROM assemblies WHERE name = 'ASSEMBLY_01'").fetchone()[0]
    assert count == 1


def test_insert_assembly_null_decommissioned(con):
    insert_assembly(con, {**ASSEMBLY_DATA, "decommissioned_at": None}, verbose=False)
    row = con.execute("SELECT decommissioned_at FROM assemblies WHERE name = 'ASSEMBLY_01'").fetchone()
    assert row[0] is None


def test_insert_assembly_derives_disassembled_status(con):
    insert_assembly(con, {
        "name": "A1", "housing": "M10",
        "commissioned_at": "2025-01-01 00:00:00", "decommissioned_at": "2025-02-01 00:00:00",
    }, verbose=False)
    row = con.execute("SELECT status FROM assemblies WHERE name = 'A1'").fetchone()
    assert row[0] == "disassembled"


def test_insert_assembly_overrides_contradicting_status(con):
    insert_assembly(con, {
        "name": "A1", "housing": "M10", "status": "disassembled",
        "commissioned_at": "2025-01-01 00:00:00", "decommissioned_at": None,
    }, verbose=False)
    row = con.execute("SELECT status FROM assemblies WHERE name = 'A1'").fetchone()
    assert row[0] == "in_operation"


def test_insert_assembly_in_study_exempt_from_derivation(con):
    insert_assembly(con, {
        "name": "A1", "housing": "M10", "status": "in_study",
        "commissioned_at": "2025-01-01 00:00:00", "decommissioned_at": None,
    }, verbose=False)
    row = con.execute("SELECT status FROM assemblies WHERE name = 'A1'").fetchone()
    assert row[0] == "in_study"


def test_insert_assembly_in_study_exempt_from_overlap(con):
    insert_assembly(con, {
        "name": "A1", "housing": "M10",
        "commissioned_at": "2025-01-01 00:00:00", "decommissioned_at": None,
    }, verbose=False)
    insert_assembly(con, {
        "name": "A2", "housing": "M10", "status": "in_study",
        "commissioned_at": "2025-01-01 00:00:00", "decommissioned_at": None,
    }, verbose=False)
    row = con.execute("SELECT status FROM assemblies WHERE name = 'A2'").fetchone()
    assert row[0] == "in_study"


def test_insert_assembly_rejects_overlap_with_closed_assembly(con):
    insert_assembly(con, {
        "name": "A1", "housing": "M10",
        "commissioned_at": "2025-01-01 00:00:00", "decommissioned_at": "2025-02-01 00:00:00",
    }, verbose=False)
    with pytest.raises(ValueError, match="overlaps"):
        insert_assembly(con, {
            "name": "A2", "housing": "M10",
            "commissioned_at": "2025-01-15 00:00:00", "decommissioned_at": "2025-03-01 00:00:00",
        }, verbose=False)


def test_insert_assembly_rejects_starting_before_open_predecessor(con):
    insert_assembly(con, {
        "name": "A1", "housing": "M10",
        "commissioned_at": "2025-02-01 00:00:00", "decommissioned_at": None,
    }, verbose=False)
    with pytest.raises(ValueError, match="before"):
        insert_assembly(con, {
            "name": "A2", "housing": "M10",
            "commissioned_at": "2025-01-01 00:00:00", "decommissioned_at": None,
        }, verbose=False)


def test_insert_assembly_auto_closes_open_predecessor(con):
    insert_assembly(con, {
        "name": "A1", "housing": "M10",
        "commissioned_at": "2025-01-01 00:00:00", "decommissioned_at": None,
    }, verbose=False)
    insert_assembly(con, {
        "name": "A2", "housing": "M10",
        "commissioned_at": "2025-02-01 00:00:00", "decommissioned_at": None,
    }, verbose=False)
    row = con.execute(
        "SELECT status, decommissioned_at FROM assemblies WHERE name = 'A1'"
    ).fetchone()
    assert row[0] == "disassembled"
    assert row[1] is not None


def test_insert_assembly_auto_close_cascades_magnets_to_in_stock(con):
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_part(con, {**PART_HELIX, "status": "in_stock"}, verbose=False)
    insert_magnet(con, {k: v for k, v in MAGNET_DATA.items() if k != "status"}, "insert", verbose=False)
    insert_magnet_parts(con, "MAG_01", [{"name": "HELIX_01", "type": "helix"}], verbose=False)
    insert_assembly(con, {
        "name": "A1", "housing": "M10",
        "commissioned_at": "2025-01-01 00:00:00", "decommissioned_at": None,
    }, verbose=False)
    insert_assembly_magnets(con, "A1", ["MAG_01"], verbose=False)
    assert con.execute("SELECT status FROM magnets WHERE name = 'MAG_01'").fetchone()[0] == "in_operation"
    assert con.execute("SELECT status FROM parts WHERE name = 'HELIX_01'").fetchone()[0] == "in_operation"

    insert_assembly(con, {
        "name": "A2", "housing": "M10",
        "commissioned_at": "2025-02-01 00:00:00", "decommissioned_at": None,
    }, verbose=False)

    assert con.execute("SELECT status FROM magnets WHERE name = 'MAG_01'").fetchone()[0] == "in_stock"
    assert con.execute("SELECT status FROM parts WHERE name = 'HELIX_01'").fetchone()[0] == "in_operation"
    row = con.execute(
        "SELECT decommissioned_at FROM assembly_magnets WHERE assembly_name = 'A1' AND magnet_name = 'MAG_01'"
    ).fetchone()
    assert row[0] is not None


# ---------------------------------------------------------------------------
# decommission_assembly()
# ---------------------------------------------------------------------------


def test_decommission_assembly_sets_status_and_timestamp(con):
    insert_assembly(con, {
        "name": "A1", "housing": "M10",
        "commissioned_at": "2025-01-01 00:00:00", "decommissioned_at": None,
    }, verbose=False)
    decommission_assembly(con, "A1", decommissioned_at="2025-06-01 00:00:00", verbose=False)
    row = con.execute("SELECT status, decommissioned_at FROM assemblies WHERE name = 'A1'").fetchone()
    assert row[0] == "disassembled"
    assert row[1] is not None


def test_decommission_assembly_cascades_magnet_to_in_stock(con):
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_part(con, {**PART_HELIX, "status": "in_stock"}, verbose=False)
    insert_magnet(con, {k: v for k, v in MAGNET_DATA.items() if k != "status"}, "insert", verbose=False)
    insert_magnet_parts(con, "MAG_01", [{"name": "HELIX_01", "type": "helix"}], verbose=False)
    insert_assembly(con, {
        "name": "A1", "housing": "M10",
        "commissioned_at": "2025-01-01 00:00:00", "decommissioned_at": None,
    }, verbose=False)
    insert_assembly_magnets(con, "A1", ["MAG_01"], verbose=False)
    assert con.execute("SELECT status FROM magnets WHERE name = 'MAG_01'").fetchone()[0] == "in_operation"
    assert con.execute("SELECT status FROM parts WHERE name = 'HELIX_01'").fetchone()[0] == "in_operation"

    decommission_assembly(con, "A1", verbose=False)

    assert con.execute("SELECT status FROM magnets WHERE name = 'MAG_01'").fetchone()[0] == "in_stock"
    assert con.execute("SELECT status FROM parts WHERE name = 'HELIX_01'").fetchone()[0] == "in_operation"


def test_decommission_assembly_leaves_retired_magnet_untouched(con):
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_part(con, {**PART_HELIX, "status": "in_stock"}, verbose=False)
    insert_magnet(con, {k: v for k, v in MAGNET_DATA.items() if k != "status"}, "insert", verbose=False)
    insert_assembly(con, {
        "name": "A1", "housing": "M10",
        "commissioned_at": "2025-01-01 00:00:00", "decommissioned_at": None,
    }, verbose=False)
    insert_assembly_magnets(con, "A1", ["MAG_01"], verbose=False)
    update_magnet_status(con, "MAG_01", "retired", verbose=False)

    decommission_assembly(con, "A1", verbose=False)

    assert con.execute("SELECT status FROM magnets WHERE name = 'MAG_01'").fetchone()[0] == "retired"


def test_decommission_assembly_backfills_orphaned_link_with_assemblys_own_date(con):
    """An assembly already closed from creation (explicit decommissioned_at)
    can still have an open assembly_magnets link (insert_assembly_magnets
    doesn't read the assembly's own decommissioned_at for plain-string
    magnet entries). Re-calling decommission_assembly on it — e.g. via the
    auto-close paths, with no date of its own to pass in — must backfill
    that link (and log status_history) with the assembly's own true date,
    not a fresh now()/passed-in fallback."""
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_part(con, {**PART_HELIX, "status": "in_stock"}, verbose=False)
    insert_magnet(con, {k: v for k, v in MAGNET_DATA.items() if k != "status"}, "insert", verbose=False)
    insert_magnet_parts(con, "MAG_01", [{"name": "HELIX_01", "type": "helix"}], verbose=False)
    insert_assembly(con, {
        "name": "A1", "housing": "M10",
        "commissioned_at": "2025-01-01 00:00:00", "decommissioned_at": "2025-06-01 07:00:00",
    }, verbose=False)
    insert_assembly_magnets(con, "A1", ["MAG_01"], verbose=False)
    assert con.execute(
        "SELECT decommissioned_at FROM assembly_magnets WHERE assembly_name = 'A1' AND magnet_name = 'MAG_01'"
    ).fetchone()[0] is None

    decommission_assembly(con, "A1", verbose=False)  # no decommissioned_at passed -> would default to now()

    link_at, assembly_at = con.execute(
        "SELECT am.decommissioned_at, a.decommissioned_at FROM assembly_magnets am "
        "JOIN assemblies a ON a.name = am.assembly_name "
        "WHERE am.assembly_name = 'A1' AND am.magnet_name = 'MAG_01'"
    ).fetchone()
    assert assembly_at.isoformat() == "2025-06-01T07:00:00"
    assert link_at == assembly_at

    latest_event = json.loads(
        con.execute("SELECT status_history FROM assemblies WHERE name = 'A1'").fetchone()[0]
    )[-1]
    assert latest_event["date"] == "2025-06-01 07:00:00"


def test_decommission_assembly_raises_for_unknown(con):
    with pytest.raises(ValueError):
        decommission_assembly(con, "NOPE", verbose=False)


# ---------------------------------------------------------------------------
# insert_assembly_magnets()
# ---------------------------------------------------------------------------


def test_insert_assembly_magnets_creates_row(con_populated):
    insert_assembly_magnets(con_populated, "ASSEMBLY_01", ["MAG_01"], verbose=False)
    row = con_populated.execute(
        "SELECT z_offset FROM assembly_magnets WHERE assembly_name = 'ASSEMBLY_01' AND magnet_name = 'MAG_01'"
    ).fetchone()
    assert row is not None
    assert row[0] == 0.0


def test_insert_assembly_magnets_stores_offsets(con_populated):
    entry = {"name": "MAG_01", "z_offset": 1.5, "r_offset": 0.3, "parallax": 0.01}
    insert_assembly_magnets(con_populated, "ASSEMBLY_01", [entry], verbose=False)
    row = con_populated.execute(
        "SELECT z_offset, r_offset, parallax FROM assembly_magnets "
        "WHERE assembly_name = 'ASSEMBLY_01' AND magnet_name = 'MAG_01'"
    ).fetchone()
    assert row == (1.5, 0.3, 0.01)


def test_insert_assembly_magnets_skips_duplicate(con_populated):
    insert_assembly_magnets(con_populated, "ASSEMBLY_01", ["MAG_01"], verbose=False)
    insert_assembly_magnets(con_populated, "ASSEMBLY_01", ["MAG_01"], verbose=False)
    count = con_populated.execute(
        "SELECT COUNT(*) FROM assembly_magnets WHERE assembly_name = 'ASSEMBLY_01' AND magnet_name = 'MAG_01'"
    ).fetchone()[0]
    assert count == 1


def test_insert_assembly_magnets_commissions_magnet_and_parts(con):
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_part(con, {**PART_HELIX, "status": "in_stock"}, verbose=False)
    insert_magnet(con, {k: v for k, v in MAGNET_DATA.items() if k != "status"}, "insert", verbose=False)
    insert_magnet_part_row(con, "MAG_01", "HELIX_01", 0, 1)
    insert_assembly(con, {
        "name": "A1", "housing": "M10",
        "commissioned_at": "2025-01-01 00:00:00", "decommissioned_at": None,
    }, verbose=False)

    insert_assembly_magnets(con, "A1", ["MAG_01"], verbose=False)

    assert con.execute("SELECT status FROM magnets WHERE name = 'MAG_01'").fetchone()[0] == "in_operation"
    assert con.execute("SELECT status FROM parts WHERE name = 'HELIX_01'").fetchone()[0] == "in_operation"


def _last_event_date(con, table, name):
    history = json.loads(
        con.execute(f"SELECT status_history FROM {table} WHERE name = ?", [name]).fetchone()[0]
    )
    return history[-1]["date"]


@pytest.mark.parametrize("entry, expected", [
    ("MAG_01", "2025-01-01 00:00:00"),
    ({"name": "MAG_01", "commissioned_at": "2025-03-01 08:00:00"}, "2025-03-01 08:00:00"),
])
def test_insert_assembly_magnets_commissioning_events_use_commissioned_at(con, entry, expected):
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_part(con, {**PART_HELIX, "status": "in_stock"}, verbose=False)
    insert_magnet(con, {k: v for k, v in MAGNET_DATA.items() if k != "status"}, "insert", verbose=False)
    insert_magnet_part_row(con, "MAG_01", "HELIX_01", 0, 1)
    insert_assembly(con, {
        "name": "A1", "housing": "M10",
        "commissioned_at": "2025-01-01 00:00:00", "decommissioned_at": None,
    }, verbose=False)

    insert_assembly_magnets(con, "A1", [entry], verbose=False)

    assert _last_event_date(con, "magnets", "MAG_01") == expected
    assert _last_event_date(con, "parts", "HELIX_01") == expected


def test_insert_assembly_magnets_no_cascade_when_assembly_not_active(con):
    insert_magnet(con, {k: v for k, v in MAGNET_DATA.items() if k != "status"}, "insert", verbose=False)
    insert_assembly(con, {
        "name": "A1", "housing": "M10", "status": "in_study",
        "commissioned_at": "2025-01-01 00:00:00", "decommissioned_at": None,
    }, verbose=False)

    insert_assembly_magnets(con, "A1", ["MAG_01"], verbose=False)

    assert con.execute("SELECT status FROM magnets WHERE name = 'MAG_01'").fetchone()[0] == "in_stock"


def test_insert_assembly_magnets_auto_closes_predecessor_on_different_housing(con):
    """A magnet moved to a new housing auto-closes its still-open assembly
    link elsewhere (fallback 07:00 same day as the new commissioned_at),
    instead of being rejected."""
    insert_magnet(con, {k: v for k, v in MAGNET_DATA.items() if k != "status"}, "insert", verbose=False)
    insert_assembly(con, {
        "name": "A1", "housing": "M10",
        "commissioned_at": "2025-01-01 00:00:00", "decommissioned_at": None,
    }, verbose=False)
    insert_assembly_magnets(con, "A1", ["MAG_01"], verbose=False)

    insert_assembly(con, {
        "name": "A2", "housing": "M9",
        "commissioned_at": "2025-06-15 08:00:00", "decommissioned_at": None,
    }, verbose=False)
    insert_assembly_magnets(con, "A2", ["MAG_01"], verbose=False)

    a1_status, a1_decommissioned_at = con.execute(
        "SELECT status, decommissioned_at FROM assemblies WHERE name = 'A1'"
    ).fetchone()
    assert a1_status == "disassembled"
    assert a1_decommissioned_at.isoformat() == "2025-06-15T07:00:00"
    assert con.execute(
        "SELECT 1 FROM assembly_magnets WHERE assembly_name = 'A2' AND magnet_name = 'MAG_01'"
    ).fetchone() is not None


def _retire_mag_01(con, status="retired"):
    update_magnet_status(
        con, "MAG_01", status, description="Superseded by magnet 'NEW_MAG'.",
        changed_at="2020-02-20 07:00:00",
        dead_parts=["ALL"] if status == "dead" else None, verbose=False,
    )


@pytest.mark.parametrize("status", ["retired", "dead"])
def test_insert_assembly_magnets_refuses_retired_or_dead_magnet(con_populated, status):
    _retire_mag_01(con_populated, status)

    with pytest.raises(ValueError) as exc:
        insert_assembly_magnets(con_populated, "ASSEMBLY_01", ["MAG_01"], verbose=False)

    message = str(exc.value)
    assert "MAG_01" in message
    assert status in message
    assert "Superseded by magnet 'NEW_MAG'." in message
    assert con_populated.execute("SELECT COUNT(*) FROM assembly_magnets").fetchone()[0] == 0


def test_insert_assembly_magnets_retired_magnet_blocks_the_whole_list(con_populated):
    insert_magnet(con_populated, {**MAGNET_DATA, "name": "MAG_OK"}, "insert", verbose=False)
    _retire_mag_01(con_populated)

    with pytest.raises(ValueError):
        insert_assembly_magnets(con_populated, "ASSEMBLY_01", ["MAG_OK", "MAG_01"], verbose=False)

    assert con_populated.execute("SELECT COUNT(*) FROM assembly_magnets").fetchone()[0] == 0


def test_insert_assembly_magnets_skips_retired_magnet_already_linked(con_populated):
    insert_assembly_magnets(con_populated, "ASSEMBLY_01", ["MAG_01"], verbose=False)
    _retire_mag_01(con_populated)

    insert_assembly_magnets(con_populated, "ASSEMBLY_01", ["MAG_01"], verbose=False)

    assert con_populated.execute("SELECT COUNT(*) FROM assembly_magnets").fetchone()[0] == 1


# ---------------------------------------------------------------------------
# insert_experiments()
# ---------------------------------------------------------------------------


def test_insert_experiments_creates_rows(con_populated):
    records = [
        {"name": "run_001.txt", "file": "run_001.txt", "description": ""},
        {"name": "run_002.txt", "file": "run_002.txt", "description": ""},
    ]
    insert_experiments(con_populated, "ASSEMBLY_01", records, verbose=False)
    count = con_populated.execute(
        "SELECT COUNT(*) FROM experiments WHERE assembly_name = 'ASSEMBLY_01'"
    ).fetchone()[0]
    assert count == 2


def test_insert_experiments_skips_duplicate_file(con_populated):
    records = [{"name": "run_001.txt", "file": "run_001.txt"}]
    insert_experiments(con_populated, "ASSEMBLY_01", records, verbose=False)
    insert_experiments(con_populated, "ASSEMBLY_01", records, verbose=False)
    count = con_populated.execute(
        "SELECT COUNT(*) FROM experiments WHERE file = 'run_001.txt'"
    ).fetchone()[0]
    assert count == 1


def test_insert_experiments_logs_aggregate_counts(con_populated):
    records = [
        {"name": "run_001.txt", "file": "run_001.txt"},
        {"name": "run_002.txt", "file": "run_002.txt"},
    ]
    insert_experiments(con_populated, "ASSEMBLY_01", records, verbose=False)
    insert_experiments(con_populated, "ASSEMBLY_01", records, verbose=False)
    row = con_populated.execute(
        "SELECT status, details FROM operation_log "
        "WHERE table_name = 'experiments' AND record_name = 'ASSEMBLY_01' "
        "ORDER BY id DESC LIMIT 1"
    ).fetchone()
    assert row[0] == "ok"
    assert json.loads(row[1]) == {"inserted": 0, "skipped": 2}


# ---------------------------------------------------------------------------
# update_part_from_json()
# ---------------------------------------------------------------------------


def test_update_part_from_json_updates_only_present_fields(con):
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_part(con, PART_HELIX, verbose=False)
    update_part_from_json(con, {"name": "HELIX_01", "cad": "/new/cad.step"}, verbose=False)
    row = con.execute(
        "SELECT cad, geometry, design_office_reference FROM parts WHERE name = 'HELIX_01'"
    ).fetchone()
    assert row == ("/new/cad.step", None, "HL-TEST")


def test_update_part_from_json_leaves_status_and_type_untouched(con):
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_part(con, PART_HELIX, verbose=False)
    update_part_from_json(
        con, {"name": "HELIX_01", "type": "ring", "status": "dead", "cad": "/x.step"},
        verbose=False,
    )
    row = con.execute("SELECT type, status FROM parts WHERE name = 'HELIX_01'").fetchone()
    assert row == ("helix", "in_operation")


def test_update_part_from_json_recomputes_geometry_data_when_geometry_changes(con, monkeypatch):
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_part(con, PART_HELIX, verbose=False)
    monkeypatch.setattr("magnetdb_duckdb.crud.parts.load_geometry_json", lambda path: '{"__classname__": "Helix"}')
    update_part_from_json(con, {"name": "HELIX_01", "geometry": "/new/HELIX_01.yaml"}, verbose=False)
    row = con.execute("SELECT geometry, geometry_data FROM parts WHERE name = 'HELIX_01'").fetchone()
    assert row[0] == "/new/HELIX_01.yaml"
    assert row[1] is not None


def test_update_part_from_json_uses_explicit_geometry_data_over_recompute(con, monkeypatch):
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_part(con, PART_HELIX, verbose=False)
    monkeypatch.setattr(
        "magnetdb_duckdb.crud.parts.load_geometry_json",
        lambda path: (_ for _ in ()).throw(AssertionError("should not be called")),
    )
    update_part_from_json(
        con, {"name": "HELIX_01", "geometry_data": '{"__classname__": "Helix"}'}, verbose=False,
    )
    row = con.execute("SELECT geometry_data FROM parts WHERE name = 'HELIX_01'").fetchone()
    assert row[0] is not None


def test_update_part_from_json_raises_for_unknown_material(con):
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_part(con, PART_HELIX, verbose=False)
    with pytest.raises(ValueError):
        update_part_from_json(con, {"name": "HELIX_01", "material_name": "NOPE"}, verbose=False)


def test_update_part_from_json_changes_material_of_linked_part(con_populated):
    """A part linked in magnet_parts can get a corrected material (no FK on material_name)."""
    update_part_from_json(con_populated, {"name": "HELIX_01", "material_name": "MAT_STEEL"}, verbose=False)
    row = con_populated.execute("SELECT material_name FROM parts WHERE name = 'HELIX_01'").fetchone()
    assert row[0] == "MAT_STEEL"


def test_update_part_from_json_same_material_on_linked_part(con_populated):
    update_part_from_json(
        con_populated,
        {"name": "HELIX_01", "material": {"name": "MAT_COPPER"}, "cad": "/new/cad.step"},
        verbose=False,
    )
    row = con_populated.execute("SELECT material_name, cad FROM parts WHERE name = 'HELIX_01'").fetchone()
    assert row == ("MAT_COPPER", "/new/cad.step")


def test_update_part_from_json_raises_for_unknown_part(con):
    with pytest.raises(ValueError):
        update_part_from_json(con, {"name": "NOPE", "cad": "/x.step"}, verbose=False)


def test_update_part_from_json_nothing_to_update(con, capsys):
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_part(con, PART_HELIX, verbose=False)
    update_part_from_json(con, {"name": "HELIX_01"}, verbose=True)
    row = con.execute("SELECT cad FROM parts WHERE name = 'HELIX_01'").fetchone()
    assert row[0] is None
    assert "nothing to update" in capsys.readouterr().out


def test_update_part_from_json_dry_run_does_not_write(con, capsys):
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_part(con, PART_HELIX, verbose=False)
    update_part_from_json(con, {"name": "HELIX_01", "cad": "/new/cad.step"}, dry_run=True, verbose=True)
    row = con.execute("SELECT cad FROM parts WHERE name = 'HELIX_01'").fetchone()
    assert row[0] is None
    assert "dry-run" in capsys.readouterr().out


def test_update_part_from_json_refuses_geometry_breaking_a_magnet(con):
    add_supras_magnet(con)
    broken = '{"__classname__": "Supra", "name": "broken"}'
    with pytest.raises(ValueError, match="SUP_01"):
        update_part_from_json(con, {"name": "SUPRA_01", "geometry_data": broken}, verbose=False)

    assert con.execute("SELECT geometry_data FROM parts WHERE name = 'SUPRA_01'").fetchone()[0] == SUPRA_GEOMETRY
    assert con.execute("SELECT geometry_problem FROM magnets WHERE name = 'SUP_01'").fetchone()[0] is None
    assert con.execute(
        "SELECT COUNT(*) FROM operation_log WHERE operation = 'update' AND record_name IN ('SUPRA_01', 'SUP_01')"
    ).fetchone()[0] == 0


def test_update_part_from_json_repair_clears_geometry_problem(con):
    from magnetdb_duckdb.magnet_geometry import refresh_geometry_problem

    add_supras_magnet(con, geometry_data=None)
    assert refresh_geometry_problem(con, "SUP_01")

    update_part_from_json(con, {"name": "SUPRA_01", "geometry_data": SUPRA_GEOMETRY}, verbose=False)
    assert con.execute("SELECT geometry_problem FROM magnets WHERE name = 'SUP_01'").fetchone()[0] is None


# ---------------------------------------------------------------------------
# update_part_status()
# ---------------------------------------------------------------------------


def test_update_part_status_appends_history(con):
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_part(con, PART_HELIX, verbose=False)
    update_part_status(con, "HELIX_01", "retired", description="worn out", verbose=False)
    row = con.execute("SELECT status, status_history FROM parts WHERE name = 'HELIX_01'").fetchone()
    assert row[0] == "retired"
    history = json.loads(row[1])
    assert history[-1]["status"] == "retired"
    assert history[-1]["description"] == "worn out"


def test_update_part_status_raises_for_unknown_part(con):
    with pytest.raises(ValueError):
        update_part_status(con, "NOPE", "retired", verbose=False)


def test_update_part_status_raises_for_invalid_status(con):
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_part(con, PART_HELIX, verbose=False)
    with pytest.raises(ValueError):
        update_part_status(con, "HELIX_01", "bogus", verbose=False)


def test_update_part_status_logs_ok_row_with_old_and_new_status(con):
    insert_material(con, MATERIAL_COPPER, verbose=False)
    insert_part(con, PART_HELIX, verbose=False)
    update_part_status(con, "HELIX_01", "retired", verbose=False)
    row = con.execute(
        "SELECT status, details FROM operation_log "
        "WHERE table_name = 'parts' AND record_name = 'HELIX_01' AND operation = 'update_status'"
    ).fetchone()
    assert row[0] == "ok"
    assert json.loads(row[1]) == {"old_status": "in_operation", "new_status": "retired"}


def test_update_part_status_logs_error_row_for_unknown_part(con):
    with pytest.raises(ValueError):
        update_part_status(con, "NOPE", "retired", verbose=False)
    row = con.execute(
        "SELECT status, details FROM operation_log "
        "WHERE table_name = 'parts' AND record_name = 'NOPE'"
    ).fetchone()
    assert row[0] == "error"
    assert "not found" in json.loads(row[1])["error"]


# ---------------------------------------------------------------------------
# update_magnet_from_json()
# ---------------------------------------------------------------------------


def test_update_magnet_from_json_updates_only_present_fields(con_populated):
    update_magnet_from_json(
        con_populated, {"name": "MAG_01", "design_office_reference": "MAG-NEW"}, verbose=False,
    )
    row = con_populated.execute(
        "SELECT design_office_reference, geometry FROM magnets WHERE name = 'MAG_01'"
    ).fetchone()
    assert row == ("MAG-NEW", None)


def test_update_magnet_from_json_leaves_status_type_and_parts_untouched(con_populated):
    before_parts = con_populated.execute(
        "SELECT part_name FROM magnet_parts WHERE magnet_name = 'MAG_01' ORDER BY part_name"
    ).fetchall()
    update_magnet_from_json(
        con_populated,
        {"name": "MAG_01", "type": "bitters", "status": "dead", "design_office_reference": "X"},
        verbose=False,
    )
    row = con_populated.execute("SELECT type, status FROM magnets WHERE name = 'MAG_01'").fetchone()
    assert row == ("insert", "in_operation")
    after_parts = con_populated.execute(
        "SELECT part_name FROM magnet_parts WHERE magnet_name = 'MAG_01' ORDER BY part_name"
    ).fetchall()
    assert after_parts == before_parts


def test_update_magnet_from_json_recomputes_geometry_data_when_geometry_changes(con_populated, monkeypatch):
    monkeypatch.setattr("magnetdb_duckdb.crud.magnets.load_geometry_json", lambda path: '{"__classname__": "Insert"}')
    update_magnet_from_json(con_populated, {"name": "MAG_01", "geometry": "/new/MAG_01.yaml"}, verbose=False)
    row = con_populated.execute(
        "SELECT geometry, geometry_data FROM magnets WHERE name = 'MAG_01'"
    ).fetchone()
    assert row[0] == "/new/MAG_01.yaml"
    assert row[1] is not None


def test_update_magnet_from_json_raises_for_unknown_magnet(con):
    with pytest.raises(ValueError):
        update_magnet_from_json(con, {"name": "NOPE", "design_office_reference": "X"}, verbose=False)


def test_update_magnet_from_json_nothing_to_update(con_populated, capsys):
    update_magnet_from_json(con_populated, {"name": "MAG_01"}, verbose=True)
    assert "nothing to update" in capsys.readouterr().out


def test_update_magnet_from_json_dry_run_does_not_write(con_populated, capsys):
    update_magnet_from_json(
        con_populated, {"name": "MAG_01", "design_office_reference": "MAG-NEW"},
        dry_run=True, verbose=True,
    )
    row = con_populated.execute(
        "SELECT design_office_reference FROM magnets WHERE name = 'MAG_01'"
    ).fetchone()
    assert row[0] == "MAG-TEST-001"
    assert "dry-run" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# update_magnet_status()
# ---------------------------------------------------------------------------


def test_update_magnet_status_in_stock_leaves_parts_untouched(con_populated):
    update_magnet_status(con_populated, "MAG_01", "in_stock", verbose=False)
    assert con_populated.execute(
        "SELECT status FROM magnets WHERE name = 'MAG_01'"
    ).fetchone()[0] == "in_stock"
    assert con_populated.execute(
        "SELECT status FROM parts WHERE name = 'HELIX_01'"
    ).fetchone()[0] == "in_operation"
    assert con_populated.execute(
        "SELECT status FROM parts WHERE name = 'RING_01'"
    ).fetchone()[0] == "in_operation"


def test_update_magnet_status_retired_cascades_parts_to_in_stock(con_populated):
    update_magnet_status(con_populated, "MAG_01", "retired", verbose=False)
    assert con_populated.execute(
        "SELECT status FROM magnets WHERE name = 'MAG_01'"
    ).fetchone()[0] == "retired"
    assert con_populated.execute(
        "SELECT status FROM parts WHERE name = 'HELIX_01'"
    ).fetchone()[0] == "in_stock"
    assert con_populated.execute(
        "SELECT status FROM parts WHERE name = 'RING_01'"
    ).fetchone()[0] == "in_stock"


def test_update_magnet_status_raises_for_unknown_magnet(con):
    with pytest.raises(ValueError):
        update_magnet_status(con, "NOPE", "in_stock", verbose=False)


def test_update_magnet_status_dead_requires_dead_parts(con_populated):
    with pytest.raises(ValueError, match="at least one dead part"):
        update_magnet_status(con_populated, "MAG_01", "dead", verbose=False)


def test_update_magnet_status_dead_rejects_unknown_dead_part(con_populated):
    with pytest.raises(ValueError, match="do not belong"):
        update_magnet_status(con_populated, "MAG_01", "dead", dead_parts=["NOT_A_PART"], verbose=False)


def test_update_magnet_status_dead_succeeds_with_valid_dead_parts(con_populated):
    update_magnet_status(con_populated, "MAG_01", "dead", dead_parts=["HELIX_01"],
                         description="burst", verbose=False)
    assert con_populated.execute(
        "SELECT status FROM magnets WHERE name = 'MAG_01'"
    ).fetchone()[0] == "dead"
    assert con_populated.execute(
        "SELECT status FROM parts WHERE name = 'HELIX_01'"
    ).fetchone()[0] == "dead"
    # RING_01 wasn't named dead — the ordinary downward cascade still applies to it
    assert con_populated.execute(
        "SELECT status FROM parts WHERE name = 'RING_01'"
    ).fetchone()[0] == "in_stock"


def test_update_magnet_status_dead_parts_rejected_with_non_dead_status(con_populated):
    with pytest.raises(ValueError, match="only valid with"):
        update_magnet_status(con_populated, "MAG_01", "in_stock", dead_parts=["HELIX_01"], verbose=False)


def test_update_magnet_status_retired_parts_retires_named_part_only(con_populated):
    update_magnet_status(con_populated, "MAG_01", "retired", retired_parts=["HELIX_01"],
                         description="Too many spikes.", verbose=False)
    assert con_populated.execute(
        "SELECT status FROM magnets WHERE name = 'MAG_01'"
    ).fetchone()[0] == "retired"
    status, history = con_populated.execute(
        "SELECT status, status_history FROM parts WHERE name = 'HELIX_01'"
    ).fetchone()
    assert status == "retired"
    assert json.loads(history)[-1]["description"] == "Too many spikes."
    # RING_01 wasn't named — the ordinary downward cascade still frees it for reuse
    assert con_populated.execute(
        "SELECT status FROM parts WHERE name = 'RING_01'"
    ).fetchone()[0] == "in_stock"


def test_update_magnet_status_retired_rejects_unknown_retired_part(con_populated):
    with pytest.raises(ValueError, match="do not belong"):
        update_magnet_status(con_populated, "MAG_01", "retired", retired_parts=["NOT_A_PART"], verbose=False)
    assert con_populated.execute(
        "SELECT status FROM magnets WHERE name = 'MAG_01'"
    ).fetchone()[0] != "retired"


@pytest.mark.parametrize("status", ["in_stock", "dead"])
def test_update_magnet_status_retired_parts_rejected_with_non_retired_status(con_populated, status):
    before = con_populated.execute("SELECT status FROM parts WHERE name = 'HELIX_01'").fetchone()[0]
    with pytest.raises(ValueError, match="retired_parts is only valid"):
        update_magnet_status(con_populated, "MAG_01", status, retired_parts=["HELIX_01"],
                             dead_parts=["HELIX_01"] if status == "dead" else None, verbose=False)
    assert con_populated.execute("SELECT status FROM parts WHERE name = 'HELIX_01'").fetchone()[0] == before


def test_update_magnet_status_same_status_recall_logs_without_recascading(con_populated):
    update_magnet_status(con_populated, "MAG_01", "retired", verbose=False)
    history_1 = json.loads(
        con_populated.execute("SELECT status_history FROM magnets WHERE name = 'MAG_01'").fetchone()[0]
    )
    update_magnet_status(con_populated, "MAG_01", "retired", verbose=False)
    row = con_populated.execute(
        "SELECT status, status_history FROM magnets WHERE name = 'MAG_01'"
    ).fetchone()
    assert row[0] == "retired"
    history_2 = json.loads(row[1])
    assert len(history_2) == len(history_1) + 1
    assert con_populated.execute(
        "SELECT status FROM parts WHERE name = 'HELIX_01'"
    ).fetchone()[0] == "in_stock"


def test_update_magnet_status_dead_warns_without_description_or_attachment(con_populated, capsys):
    update_magnet_status(con_populated, "MAG_01", "dead", dead_parts=["HELIX_01"], verbose=False)
    assert "WARNING" in capsys.readouterr().out


def test_update_magnet_status_dead_no_warning_with_description(con_populated, capsys):
    update_magnet_status(con_populated, "MAG_01", "dead", dead_parts=["HELIX_01"],
                         description="incident report attached", verbose=False)
    assert "WARNING" not in capsys.readouterr().out


# ---------------------------------------------------------------------------
# update_assembly_magnet()
# ---------------------------------------------------------------------------


def test_update_assembly_magnet_updates_offset(con_populated):
    insert_assembly_magnets(con_populated, "ASSEMBLY_01", ["MAG_01"], verbose=False)
    update_assembly_magnet(con_populated, "ASSEMBLY_01", "MAG_01", z_offset=12.5)
    row = con_populated.execute(
        "SELECT z_offset FROM assembly_magnets WHERE assembly_name = 'ASSEMBLY_01' AND magnet_name = 'MAG_01'"
    ).fetchone()
    assert row[0] == 12.5


def test_update_assembly_magnet_updates_only_passed_fields(con_populated):
    insert_assembly_magnets(con_populated, "ASSEMBLY_01", [{"name": "MAG_01", "r_offset": 0.5}], verbose=False)
    update_assembly_magnet(con_populated, "ASSEMBLY_01", "MAG_01", z_offset=3.0)
    row = con_populated.execute(
        "SELECT z_offset, r_offset FROM assembly_magnets WHERE assembly_name = 'ASSEMBLY_01' AND magnet_name = 'MAG_01'"
    ).fetchone()
    assert row[0] == 3.0
    assert row[1] == 0.5  # unchanged


def test_update_assembly_magnet_raises_when_row_missing(con_populated):
    with pytest.raises(ValueError, match="No link"):
        update_assembly_magnet(con_populated, "ASSEMBLY_01", "NONEXISTENT", z_offset=1.0)


def test_update_assembly_magnet_nothing_to_update(con_populated, capsys):
    insert_assembly_magnets(con_populated, "ASSEMBLY_01", ["MAG_01"], verbose=False)
    update_assembly_magnet(con_populated, "ASSEMBLY_01", "MAG_01")
    captured = capsys.readouterr()
    assert "Nothing to update" in captured.out


# ---------------------------------------------------------------------------
# update_assembly_from_json()
# ---------------------------------------------------------------------------


def test_update_assembly_from_json_updates_description(con_populated):
    update_assembly_from_json(con_populated, {"name": "ASSEMBLY_01", "description": "new note"}, verbose=False)
    row = con_populated.execute(
        "SELECT description FROM assemblies WHERE name = 'ASSEMBLY_01'"
    ).fetchone()
    assert row[0] == "new note"


def test_update_assembly_from_json_leaves_status_and_housing_untouched(con_populated):
    update_assembly_from_json(
        con_populated,
        {"name": "ASSEMBLY_01", "description": "x", "status": "disassembled", "housing": "M99"},
        verbose=False,
    )
    row = con_populated.execute(
        "SELECT status, housing FROM assemblies WHERE name = 'ASSEMBLY_01'"
    ).fetchone()
    assert row == ("in_operation", "M10")


def test_update_assembly_from_json_raises_for_unknown_assembly(con):
    with pytest.raises(ValueError):
        update_assembly_from_json(con, {"name": "NOPE", "description": "x"}, verbose=False)


def test_update_assembly_from_json_nothing_to_update(con_populated, capsys):
    update_assembly_from_json(con_populated, {"name": "ASSEMBLY_01"}, verbose=True)
    assert "nothing to update" in capsys.readouterr().out


def test_update_assembly_from_json_dry_run_does_not_write(con_populated, capsys):
    update_assembly_from_json(
        con_populated, {"name": "ASSEMBLY_01", "description": "new note"}, dry_run=True, verbose=True,
    )
    row = con_populated.execute(
        "SELECT description FROM assemblies WHERE name = 'ASSEMBLY_01'"
    ).fetchone()
    assert row[0] == "Test assembly"
    assert "dry-run" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# view_magnets() / view_magnet()
# ---------------------------------------------------------------------------


def test_view_magnets_empty(con, capsys):
    view_magnets(con)
    assert "No magnets" in capsys.readouterr().out


def test_view_magnets_lists_row(con_populated, capsys):
    view_magnets(con_populated)
    out = capsys.readouterr().out
    assert "MAG_01" in out
    assert "insert" in out


def test_view_magnet_not_found(con, capsys):
    view_magnet(con, "NONEXISTENT")
    assert "not found" in capsys.readouterr().out


def test_view_magnet_shows_name_and_parts(con_populated, capsys):
    view_magnet(con_populated, "MAG_01")
    out = capsys.readouterr().out
    assert "MAG_01" in out
    assert "HELIX_01" in out
    assert "RING_01" in out


def test_view_magnet_shows_coil_index(con_populated, capsys):
    view_magnet(con_populated, "MAG_01")
    out = capsys.readouterr().out
    assert "coil#1" in out


# ---------------------------------------------------------------------------
# view_assemblies() / view_assembly()
# ---------------------------------------------------------------------------


def test_view_assemblies_empty(con, capsys):
    view_assemblies(con)
    assert "No assemblies" in capsys.readouterr().out


def test_view_assemblies_lists_row(con_populated, capsys):
    view_assemblies(con_populated)
    out = capsys.readouterr().out
    assert "ASSEMBLY_01" in out
    assert "M10" in out


def test_view_assembly_not_found(con, capsys):
    view_assembly(con, "NONEXISTENT")
    assert "not found" in capsys.readouterr().out


def test_view_assembly_shows_detail(con_populated, capsys):
    insert_assembly_magnets(con_populated, "ASSEMBLY_01", ["MAG_01"], verbose=False)
    records = [{"name": "run.txt", "file": "run.txt"}]
    insert_experiments(con_populated, "ASSEMBLY_01", records, verbose=False)
    view_assembly(con_populated, "ASSEMBLY_01")
    out = capsys.readouterr().out
    assert "ASSEMBLY_01" in out
    assert "M10" in out
    assert "MAG_01" in out
    assert "experiments: 1" in out


# ---------------------------------------------------------------------------
# delete_magnet()
# ---------------------------------------------------------------------------


def test_delete_magnet_removes_magnet_row(con_populated):
    delete_magnet(con_populated, "MAG_01")
    assert not exists(con_populated, "magnets", "MAG_01")


def test_delete_magnet_removes_part_links(con_populated):
    delete_magnet(con_populated, "MAG_01")
    count = con_populated.execute(
        "SELECT COUNT(*) FROM magnet_parts WHERE magnet_name = 'MAG_01'"
    ).fetchone()[0]
    assert count == 0


def test_delete_magnet_not_found(con, capsys):
    delete_magnet(con, "NONEXISTENT")
    assert "not found" in capsys.readouterr().out


def test_delete_magnet_leaves_parts_table_intact(con_populated):
    """Deleting a magnet must not cascade-delete the parts themselves."""
    delete_magnet(con_populated, "MAG_01")
    assert exists(con_populated, "parts", "HELIX_01")
    assert exists(con_populated, "parts", "RING_01")


# ---------------------------------------------------------------------------
# delete_assembly()
# ---------------------------------------------------------------------------


def test_delete_assembly_removes_assembly_row(con_populated):
    delete_assembly(con_populated, "ASSEMBLY_01")
    assert not exists(con_populated, "assemblies", "ASSEMBLY_01")


def test_delete_assembly_removes_assembly_magnet_links(con_populated):
    insert_assembly_magnets(con_populated, "ASSEMBLY_01", ["MAG_01"], verbose=False)
    delete_assembly(con_populated, "ASSEMBLY_01")
    count = con_populated.execute(
        "SELECT COUNT(*) FROM assembly_magnets WHERE assembly_name = 'ASSEMBLY_01'"
    ).fetchone()[0]
    assert count == 0


def test_delete_assembly_removes_experiments(con_populated):
    records = [{"name": "run.txt", "file": "run.txt"}]
    insert_experiments(con_populated, "ASSEMBLY_01", records, verbose=False)
    delete_assembly(con_populated, "ASSEMBLY_01")
    count = con_populated.execute(
        "SELECT COUNT(*) FROM experiments WHERE assembly_name = 'ASSEMBLY_01'"
    ).fetchone()[0]
    assert count == 0


def _tables_under_assemblies(con) -> set[str]:
    """Tables that refer to assemblies through foreign keys, directly or not."""
    edges = con.execute(
        "SELECT table_name, regexp_extract(constraint_text, 'REFERENCES (\\w+)', 1) "
        "FROM duckdb_constraints() WHERE constraint_type = 'FOREIGN KEY'"
    ).fetchall()
    found, todo = set(), ["assemblies"]
    while todo:
        parent = todo.pop()
        children = {child for child, ref in edges if ref == parent} - found
        found |= children
        todo += children
    return found


def _add_assembly_data(con, assembly: str, n: int) -> None:
    """One row for *assembly* in every table that refers to it; *n* is the id of its files."""
    if not exists(con, "assemblies", assembly):
        insert_assembly(
            con, {**ASSEMBLY_DATA, "name": assembly, "status": "in_study"}, verbose=False
        )
    con.execute("INSERT INTO assembly_magnets (assembly_name, magnet_name) VALUES (?, 'MAG_01')", [assembly])
    con.execute(
        "INSERT INTO housing_config_versions (name, valid_from, overrides) "
        "VALUES ('V1', '2020-01-01', '{}') ON CONFLICT DO NOTHING"
    )
    con.execute(
        "INSERT INTO pupitre_etl_magnet (assembly_name, magnet_name, housing_version, spec) "
        "VALUES (?, 'MAG_01', 'V1', '{}')", [assembly]
    )
    con.execute("INSERT INTO experiments (id, name, file, assembly_name) VALUES (?, ?, ?, ?)",
                [n, f"{n}.txt", f"{n}.txt", assembly])
    con.execute("INSERT INTO operationaldata (id, name, file, assembly_name) VALUES (?, ?, ?, ?)",
                [n, f"{n}.tdms", f"{n}.tdms", assembly])
    con.execute("INSERT INTO overview_records (filename, assembly_name) VALUES (?, ?)", [f"ov{n}", assembly])
    for key, prefix in (("experiment_id", "exp"), ("operationaldata_id", "op")):
        con.execute(f"INSERT INTO {prefix}_stats_processed ({key}) VALUES (?)", [n])
        con.execute(f"INSERT INTO {prefix}_run_scalars ({key}, channel, value) VALUES (?, 'energy_j', 1)", [n])
        con.execute(
            f"INSERT INTO {prefix}_assembly_bin_stats "
            f"({key}, field_bin_low, field_bin_high, channel, n_samples, sum_dt) "
            "VALUES (?, 0, 1, 'Ptot', 1, 1)", [n]
        )
        con.execute(
            f"INSERT INTO {prefix}_part_bin_stats "
            f"({key}, part_name, field_bin_low, field_bin_high, channel, n_samples, sum_dt) "
            "VALUES (?, 'HELIX_01', 0, 1, 'Ucoil', 1, 1)", [n]
        )
    con.execute(
        "INSERT INTO hoop_stress_processed (experiment_id, bin_config, magnet_type) VALUES (?, '', 'insert')", [n]
    )
    con.execute(
        "INSERT INTO hoop_stress_bin_stats "
        "(experiment_id, part_name, stress_bin_low, stress_bin_high, n_samples, sum_dt) "
        "VALUES (?, 'HELIX_01', 0, 1, 1, 1)", [n]
    )
    con.execute("INSERT INTO hoop_stress_fatigue VALUES (?, 'HELIX_01', 1, 1)", [n])
    con.execute("INSERT INTO hoop_stress_fatigue_bins VALUES (?, 'HELIX_01', 0, 1, 0, 1, 1)", [n])
    for table, key in (("experiments", str(n)), ("overview_records", f"ov{n}")):
        con.execute(
            "INSERT INTO record_tags (record_table, record_key, tag, rule) "
            "VALUES (?, ?, 'check:dcct_mismatch', 'r')", [table, key]
        )


@pytest.fixture
def con_two_assemblies(con_populated):
    """ASSEMBLY_01 (files 1) and ASSEMBLY_02 (files 2), each with a row in every dependent table."""
    _add_assembly_data(con_populated, "ASSEMBLY_01", 1)
    _add_assembly_data(con_populated, "ASSEMBLY_02", 2)
    return con_populated


def test_delete_assembly_removes_all_its_data_and_only_its_data(con_two_assemblies):
    con = con_two_assemblies
    tables = _tables_under_assemblies(con) | {"assemblies", "record_tags"}

    def counts() -> dict[str, int]:
        return {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in sorted(tables)}

    before = counts()
    # a table missing here refers to assemblies: add it to _add_assembly_data
    # and to delete_assembly
    assert [t for t, n in before.items() if n < 2] == []
    delete_assembly(con, "ASSEMBLY_01")
    assert counts() == {t: n // 2 for t, n in before.items()}
    assert exists(con, "assemblies", "ASSEMBLY_02")
    assert con.execute("SELECT list(id) FROM experiments").fetchone()[0] == [2]
    assert con.execute("SELECT list(DISTINCT record_key ORDER BY record_key) FROM record_tags").fetchone()[0] == ["2", "ov2"]


def test_delete_assembly_unlinks_user_sessions(con_two_assemblies):
    con = con_two_assemblies
    con.execute(
        "INSERT INTO users (acronym, experiments_ids, overview_records_ids) VALUES "
        "('only', [1], ['ov1']), ('shared', [1, 2], ['ov2', 'ov1']), ('other', [2], ['ov2']), ('none', NULL, NULL)"
    )
    delete_assembly(con, "ASSEMBLY_01")
    rows = con.execute("SELECT acronym, experiments_ids, overview_records_ids FROM users ORDER BY 1").fetchall()
    assert rows == [
        ("none", None, None), ("only", None, None), ("other", [2], ["ov2"]), ("shared", [2], ["ov2"]),
    ]


def test_delete_assembly_logs_the_row_counts(con_two_assemblies):
    delete_assembly(con_two_assemblies, "ASSEMBLY_01")
    details = con_two_assemblies.execute(
        "SELECT details FROM operation_log WHERE operation = 'delete' AND record_name = 'ASSEMBLY_01'"
    ).fetchone()[0]
    deleted = json.loads(details)["deleted"]
    assert deleted["experiments"] == 1
    assert deleted["exp_run_scalars"] == 1
    assert deleted["record_tags"] == 2


def test_delete_assembly_not_confirmed_changes_nothing(con_two_assemblies, capsys):
    seen = []
    delete_assembly(con_two_assemblies, "ASSEMBLY_01", confirm=lambda counts: seen.append(counts))
    assert seen[0]["overview_records"] == 1
    assert exists(con_two_assemblies, "assemblies", "ASSEMBLY_01")
    assert con_two_assemblies.execute("SELECT COUNT(*) FROM exp_run_scalars").fetchone()[0] == 2
    assert "Aborted" in capsys.readouterr().out


def test_delete_assembly_not_found(con, capsys):
    delete_assembly(con, "NONEXISTENT")
    assert "not found" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# _parse_overview_filename()
# ---------------------------------------------------------------------------


def test_parse_overview_filename_valid():
    housing, t0 = _parse_overview_filename("M9_Overview_220127-1756")
    assert housing == "M9"
    assert t0 == datetime(2022, 1, 27, 17, 56, tzinfo=FILE_TZ)


def test_parse_overview_filename_bad_timestamp():
    housing, t0 = _parse_overview_filename("M9_Overview_notatimestamp")
    assert housing == "M9"
    assert t0 is None


# ---------------------------------------------------------------------------
# _find_assembly_for_timestamp()
# ---------------------------------------------------------------------------


def _insert_m9_assemblies(con):
    """Two consecutive M9 operational windows, with a gap in between."""
    insert_assembly(con, {
        "name": "M9_ASSEMBLY_A", "housing": "M9",
        "commissioned_at": "2022-01-01 00:00:00",
        "decommissioned_at": "2022-01-10 00:00:00",
    }, verbose=False)
    insert_assembly(con, {
        "name": "M9_ASSEMBLY_B", "housing": "M9",
        "commissioned_at": "2022-01-18 00:00:00",
        "decommissioned_at": None,
    }, verbose=False)


def test_find_assembly_for_timestamp_matches_unique_assembly(con):
    _insert_m9_assemblies(con)
    t0 = datetime(2022, 1, 27, 17, 56, tzinfo=FILE_TZ)
    assert _find_assembly_for_timestamp(con, "M9", t0, FILE_TZ) == "M9_ASSEMBLY_B"


def test_find_assembly_for_timestamp_matches_open_ended_window(con):
    _insert_m9_assemblies(con)
    t0 = datetime(2022, 1, 5, 12, 0, tzinfo=FILE_TZ)
    assert _find_assembly_for_timestamp(con, "M9", t0, FILE_TZ) == "M9_ASSEMBLY_A"


def test_find_assembly_for_timestamp_no_match_in_gap(con):
    _insert_m9_assemblies(con)
    t0 = datetime(2022, 1, 14, 0, 0, tzinfo=FILE_TZ)
    assert _find_assembly_for_timestamp(con, "M9", t0, FILE_TZ) is None


def test_find_assembly_for_timestamp_ambiguous_match(con):
    _insert_m9_assemblies(con)
    # insert_assembly() now rejects/auto-closes overlapping windows (the new
    # no-overlap invariant), so this deliberately-ambiguous fixture — two
    # open windows on the same housing — is inserted directly to simulate
    # legacy data that predates the invariant.
    con.execute(
        "INSERT INTO assemblies (name, status, housing, commissioned_at, decommissioned_at) "
        "VALUES (?,?,?,?,?)",
        ["M9_ASSEMBLY_OVERLAP", "in_operation", "M9", "2022-01-20 00:00:00", None],
    )
    t0 = datetime(2022, 1, 27, 17, 56, tzinfo=FILE_TZ)
    assert _find_assembly_for_timestamp(con, "M9", t0, FILE_TZ) is None


def test_find_assembly_for_timestamp_no_housing_match(con):
    _insert_m9_assemblies(con)
    t0 = datetime(2022, 1, 27, 17, 56, tzinfo=FILE_TZ)
    assert _find_assembly_for_timestamp(con, "M10", t0, FILE_TZ) is None


# ---------------------------------------------------------------------------
# resolve_overview_assembly()
# ---------------------------------------------------------------------------


def test_resolve_overview_assembly_matches_unique_assembly(con):
    _insert_m9_assemblies(con)
    housing, t0, assembly_name = resolve_overview_assembly(con, "M9_Overview_220127-1756", FILE_TZ)
    assert housing == "M9"
    assert t0 == datetime(2022, 1, 27, 17, 56)
    assert assembly_name == "M9_ASSEMBLY_B"


def test_resolve_overview_assembly_bad_filename_returns_housing_only(con):
    _insert_m9_assemblies(con)
    housing, t0, assembly_name = resolve_overview_assembly(con, "M9_Overview_notatimestamp", FILE_TZ)
    assert housing == "M9"
    assert t0 is None
    assert assembly_name is None


def test_resolve_overview_assembly_no_assembly_match_still_returns_housing_and_t0(con):
    _insert_m9_assemblies(con)
    housing, t0, assembly_name = resolve_overview_assembly(con, "M9_Overview_220114-0000", FILE_TZ)
    assert housing == "M9"
    assert t0 == datetime(2022, 1, 14, 0, 0)
    assert assembly_name is None


# ---------------------------------------------------------------------------
# insert_overview_record_from_dict()
# ---------------------------------------------------------------------------


def test_insert_overview_record_from_dict_reduces_sources_to_basename(con):
    insert_overview_record_from_dict(
        con,
        {
            "filename": "M10_Overview_250127-1605",
            "overview": "/mnt/LNCMIG-Data/records/pbsurv/M10/Overview/M10_Overview_250127-1605.tdms",
            "archive": (
                "/mnt/LNCMIG-Data/records/pbsurv/M10/Fichiers_Archive/M10_Archive_250127-1605.tdms, "
                "/mnt/LNCMIG-Data/records/pbsurv/M10/Fichiers_Archive/M10_Archive_250127-2105.tdms"
            ),
            "pupitre": ["/mnt/LNCMIG-Data/records/srv-data-install/M10/2025.01.27 - 15:39:29.txt"],
            "signal_stats": "/mnt/LNCMIG-Data/records/pbsurv/M10/Fichiers_stats/M10_Stats_250127-1605.tdms",
        },
        verbose=False,
    )
    row = con.execute(
        "SELECT sources_overview, sources_archive, sources_pupitre, sources_signal_stats "
        "FROM overview_records WHERE filename = 'M10_Overview_250127-1605'"
    ).fetchone()
    assert row == (
        ["M10_Overview_250127-1605.tdms"],
        ["M10_Archive_250127-1605.tdms", "M10_Archive_250127-2105.tdms"],
        ["2025.01.27 - 15:39:29.txt"],
        ["M10_Stats_250127-1605.tdms"],
    )


@pytest.mark.parametrize("legacy_key", ["stats", "sources_stats"])
def test_insert_overview_record_from_dict_reads_legacy_stats_key(con, legacy_key):
    """summary.json files written before the signal_stats rename still load."""
    insert_overview_record_from_dict(
        con,
        {
            "filename": "M8_Overview_260226-0948",
            legacy_key: "/data/M8/Fichiers_stats/M8_Stats_260226-094838.tdms",
        },
        verbose=False,
    )
    row = con.execute(
        "SELECT sources_signal_stats FROM overview_records "
        "WHERE filename = 'M8_Overview_260226-0948'"
    ).fetchone()
    assert row[0] == ["M8_Stats_260226-094838.tdms"]


# ---------------------------------------------------------------------------
# merge_duplicate_pupitre_records()
# ---------------------------------------------------------------------------


def _overview_dict(filename, t0, duration, teb, bp, pupitre, housing="M9", **extra):
    return {
        "filename": filename,
        "housing": housing,
        "t0": t0,
        "duration": duration,
        "teb": teb,
        "bp": bp,
        "sources_pupitre": pupitre,
        **extra,
    }


def _ensure_assembly(con, assembly_name, housing):
    """Insert a minimal housing_config + assemblies row, satisfying overview_records's FK."""
    if con.execute("SELECT 1 FROM housing_config WHERE name = ?", [housing]).fetchone() is None:
        con.execute(
            "INSERT INTO housing_config (name, coil_assignment, formats) VALUES (?, MAP{}, [])",
            [housing],
        )
    if con.execute("SELECT 1 FROM assemblies WHERE name = ?", [assembly_name]).fetchone() is None:
        con.execute(
            "INSERT INTO assemblies (name, housing, status, commissioned_at, decommissioned_at) "
            "VALUES (?, ?, 'active', '2022-01-01 00:00:00', NULL)",
            [assembly_name, housing],
        )


def _insert_overview(con, *args, **kwargs):
    data = _overview_dict(*args, **kwargs)
    if data.get("assembly_name"):
        _ensure_assembly(con, data["assembly_name"], data["housing"])
    insert_overview_record_from_dict(con, data, verbose=False)


def test_merge_duplicate_pupitre_records_merges_shared_pupitre_lower_t0_first(con):
    # 1700 ends at 17:01:40 (duration=100s); 1702 starts 20s later — within
    # the default 60s adjacency threshold.
    _insert_overview(
        con, "M9_Overview_220127-1700", "2022-01-27 17:00:00", 100.0, 10.0, 1.0,
        ["p1.tdms", "p2.tdms"], assembly_name="M9_ASSEMBLY_A",
        signatures={"sigA": {"min": 0, "max": 1}},
    )
    _insert_overview(
        con, "M9_Overview_220127-1702", "2022-01-27 17:02:00", 200.0, 20.0, 2.0,
        ["p2.tdms", "p3.tdms"], assembly_name="M9_ASSEMBLY_A",
        signatures={"sigB": {"min": 2, "max": 3}},
    )

    result = merge_duplicate_pupitre_records(con, verbose=False)
    assert result == {"groups_checked": 1, "merges": 1}

    rows = con.execute("SELECT filename FROM overview_records ORDER BY filename").fetchall()
    assert rows == [("M9_Overview_220127-1700",), ("M9_Overview_220127-1702",)]

    sources_pupitre, duration, teb, bp, signatures, merged_into = con.execute(
        "SELECT sources_pupitre, duration, teb, bp, signatures, merged_into "
        "FROM overview_records WHERE filename = 'M9_Overview_220127-1700'"
    ).fetchone()
    assert sources_pupitre == ["p1.tdms", "p2.tdms", "p3.tdms"]
    # 320s span (17:00:00 -> 17:05:20), not the 300s sum: includes the 20s
    # real gap between the first row's end (17:01:40) and the second's t0.
    assert duration == pytest.approx(320.0)
    assert teb == pytest.approx((10.0 * 100.0 + 20.0 * 200.0) / 300.0)
    assert bp == pytest.approx((1.0 * 100.0 + 2.0 * 200.0) / 300.0)
    assert json.loads(signatures) == {
        "sigA": {"min": 0, "max": 1},
        "sigB": {"min": 2, "max": 3},
    }
    assert merged_into is None

    absorbed_merged_into = con.execute(
        "SELECT merged_into FROM overview_records WHERE filename = 'M9_Overview_220127-1702'"
    ).fetchone()[0]
    assert absorbed_merged_into == "M9_Overview_220127-1700"


def test_merge_duplicate_pupitre_records_merges_shared_pupitre_higher_t0_first(con):
    _insert_overview(
        con, "M9_Overview_220127-1702", "2022-01-27 17:02:00", 200.0, 20.0, 2.0,
        ["p2.tdms", "p3.tdms"], assembly_name="M9_ASSEMBLY_A",
    )
    _insert_overview(
        con, "M9_Overview_220127-1700", "2022-01-27 17:00:00", 100.0, 10.0, 1.0,
        ["p1.tdms", "p2.tdms"], assembly_name="M9_ASSEMBLY_A",
    )

    merge_duplicate_pupitre_records(con, verbose=False)

    sources_pupitre, duration, merged_into = con.execute(
        "SELECT sources_pupitre, duration, merged_into FROM overview_records "
        "WHERE filename = 'M9_Overview_220127-1700'"
    ).fetchone()
    assert sources_pupitre == ["p1.tdms", "p2.tdms", "p3.tdms"]
    assert duration == pytest.approx(320.0)
    assert merged_into is None

    assert con.execute(
        "SELECT merged_into FROM overview_records WHERE filename = 'M9_Overview_220127-1702'"
    ).fetchone()[0] == "M9_Overview_220127-1700"


def test_merge_duplicate_pupitre_records_no_merge_when_gap_too_large(con):
    """Regression test: a shared pupitre file alone must not trigger a merge.

    Real data shows one pupitre log can legitimately span several genuinely
    distinct Overview captures hours apart (pupitre rotates on a much
    coarser cadence than pigbrother TDMS captures) — sharing a
    sources_pupitre entry is not sufficient on its own.
    """
    _insert_overview(
        con, "M9_Overview_220127-1700", "2022-01-27 17:00:00", 100.0, 10.0, 1.0,
        ["p1.tdms", "p2.tdms"], assembly_name="M9_ASSEMBLY_A",
    )
    _insert_overview(
        con, "M9_Overview_220127-1800", "2022-01-27 18:00:00", 200.0, 20.0, 2.0,
        ["p2.tdms", "p3.tdms"], assembly_name="M9_ASSEMBLY_A",
    )

    result = merge_duplicate_pupitre_records(con, verbose=False)
    assert result == {"groups_checked": 1, "merges": 0}

    rows = con.execute(
        "SELECT filename, merged_into FROM overview_records ORDER BY filename"
    ).fetchall()
    assert rows == [
        ("M9_Overview_220127-1700", None),
        ("M9_Overview_220127-1800", None),
    ]

    # Widening the threshold enough (~58 minutes here) makes it merge after all.
    result = merge_duplicate_pupitre_records(con, verbose=False, max_gap_seconds=3600.0)
    assert result == {"groups_checked": 1, "merges": 1}
    assert con.execute(
        "SELECT merged_into FROM overview_records WHERE filename = 'M9_Overview_220127-1800'"
    ).fetchone()[0] == "M9_Overview_220127-1700"


def test_merge_duplicate_pupitre_records_no_merge_when_housing_differs(con):
    _insert_overview(
        con, "M9_Overview_220127-1700", "2022-01-27 17:00:00", 100.0, 10.0, 1.0,
        ["shared.tdms"], housing="M9", assembly_name="M9_ASSEMBLY_A",
    )
    _insert_overview(
        con, "M10_Overview_220127-1800", "2022-01-27 18:00:00", 200.0, 20.0, 2.0,
        ["shared.tdms"], housing="M10", assembly_name="M10_ASSEMBLY_A",
    )

    result = merge_duplicate_pupitre_records(con, verbose=False)
    assert result == {"groups_checked": 2, "merges": 0}

    rows = con.execute(
        "SELECT filename, merged_into FROM overview_records ORDER BY filename"
    ).fetchall()
    assert rows == [
        ("M10_Overview_220127-1800", None),
        ("M9_Overview_220127-1700", None),
    ]


def test_merge_duplicate_pupitre_records_no_merge_when_assembly_name_differs(con):
    _insert_overview(
        con, "M9_Overview_220127-1700", "2022-01-27 17:00:00", 100.0, 10.0, 1.0,
        ["shared.tdms"], assembly_name="M9_ASSEMBLY_A",
    )
    _insert_overview(
        con, "M9_Overview_220127-1800", "2022-01-27 18:00:00", 200.0, 20.0, 2.0,
        ["shared.tdms"], assembly_name="M9_ASSEMBLY_B",
    )

    result = merge_duplicate_pupitre_records(con, verbose=False)
    assert result == {"groups_checked": 2, "merges": 0}

    rows = con.execute(
        "SELECT filename, merged_into FROM overview_records ORDER BY filename"
    ).fetchall()
    assert rows == [
        ("M9_Overview_220127-1700", None),
        ("M9_Overview_220127-1800", None),
    ]


def test_merge_duplicate_pupitre_records_no_merge_without_shared_pupitre(con):
    _insert_overview(
        con, "M9_Overview_220127-1700", "2022-01-27 17:00:00", 100.0, 10.0, 1.0,
        ["p1.tdms"], assembly_name="M9_ASSEMBLY_A",
    )
    _insert_overview(
        con, "M9_Overview_220127-1800", "2022-01-27 18:00:00", 200.0, 20.0, 2.0,
        ["p2.tdms"], assembly_name="M9_ASSEMBLY_A",
    )

    result = merge_duplicate_pupitre_records(con, verbose=False)
    assert result == {"groups_checked": 1, "merges": 0}

    rows = con.execute(
        "SELECT filename, merged_into FROM overview_records ORDER BY filename"
    ).fetchall()
    assert rows == [
        ("M9_Overview_220127-1700", None),
        ("M9_Overview_220127-1800", None),
    ]


def test_merge_duplicate_pupitre_records_chains_three_way(con):
    # Each record ends 100s after its t0 and the next starts 20s later —
    # all three gaps (20s) are within the default 60s threshold.
    _insert_overview(
        con, "M9_Overview_220127-1700", "2022-01-27 17:00:00", 100.0, 10.0, 1.0,
        ["p1.tdms", "p2.tdms"], assembly_name="M9_ASSEMBLY_A",
    )
    _insert_overview(
        con, "M9_Overview_220127-1702", "2022-01-27 17:02:00", 100.0, 10.0, 1.0,
        ["p2.tdms", "p3.tdms"], assembly_name="M9_ASSEMBLY_A",
    )
    _insert_overview(
        con, "M9_Overview_220127-1704", "2022-01-27 17:04:00", 100.0, 10.0, 1.0,
        ["p3.tdms", "p4.tdms"], assembly_name="M9_ASSEMBLY_A",
    )

    result = merge_duplicate_pupitre_records(con, verbose=False)
    assert result == {"groups_checked": 1, "merges": 2}

    rows = con.execute(
        "SELECT filename, merged_into FROM overview_records ORDER BY filename"
    ).fetchall()
    assert rows == [
        ("M9_Overview_220127-1700", None),
        ("M9_Overview_220127-1702", "M9_Overview_220127-1700"),
        ("M9_Overview_220127-1704", "M9_Overview_220127-1700"),
    ]
    sources_pupitre, duration = con.execute(
        "SELECT sources_pupitre, duration FROM overview_records "
        "WHERE filename = 'M9_Overview_220127-1700'"
    ).fetchone()
    assert sources_pupitre == ["p1.tdms", "p2.tdms", "p3.tdms", "p4.tdms"]
    # 340s span (17:00:00 -> 17:05:40): the 300s sum plus the two 20s real
    # gaps between consecutive captures.
    assert duration == pytest.approx(340.0)


def test_merge_duplicate_pupitre_records_chain_does_not_drift_with_summed_duration(con):
    """Regression test: a long chain must compare against each survivor's real
    last end, not against t0 + cumulative summed duration.

    Summing durations across merges silently swallows the small real
    dead-time gaps already absorbed into earlier links of the chain. Four
    records here each have a real 25s gap to the next — well within the
    default 60s threshold — but the two internal gaps (25s + 25s = 50s)
    would inflate the *naive* t0+duration comparison for the last link to
    75s (over threshold) if the survivor's true last end weren't tracked
    separately. This mirrors what real M9 December 2025 data showed.
    """
    _insert_overview(
        con, "M9_Overview_220127-1700", "2022-01-27 17:00:00", 100.0, 10.0, 1.0,
        ["p1.tdms", "p2.tdms"], assembly_name="M9_ASSEMBLY_A",
    )
    _insert_overview(
        con, "M9_Overview_220127-1702", "2022-01-27 17:02:05", 100.0, 10.0, 1.0,
        ["p2.tdms", "p3.tdms"], assembly_name="M9_ASSEMBLY_A",
    )
    _insert_overview(
        con, "M9_Overview_220127-1704", "2022-01-27 17:04:10", 100.0, 10.0, 1.0,
        ["p3.tdms", "p4.tdms"], assembly_name="M9_ASSEMBLY_A",
    )
    _insert_overview(
        con, "M9_Overview_220127-1706", "2022-01-27 17:06:15", 100.0, 10.0, 1.0,
        ["p4.tdms", "p5.tdms"], assembly_name="M9_ASSEMBLY_A",
    )

    result = merge_duplicate_pupitre_records(con, verbose=False)
    assert result == {"groups_checked": 1, "merges": 3}

    rows = con.execute(
        "SELECT filename, merged_into FROM overview_records ORDER BY filename"
    ).fetchall()
    assert rows == [
        ("M9_Overview_220127-1700", None),
        ("M9_Overview_220127-1702", "M9_Overview_220127-1700"),
        ("M9_Overview_220127-1704", "M9_Overview_220127-1700"),
        ("M9_Overview_220127-1706", "M9_Overview_220127-1700"),
    ]
    duration = con.execute(
        "SELECT duration FROM overview_records WHERE filename = 'M9_Overview_220127-1700'"
    ).fetchone()[0]
    # 475s span (17:00:00 -> 17:07:55): the 400s sum plus the three internal
    # real gaps (25s + 25s + 25s) now included instead of swallowed.
    assert duration == pytest.approx(475.0)


def test_merge_duplicate_pupitre_records_flattens_pointer_on_re_merge(con):
    _insert_overview(
        con, "M9_Overview_220127-1700", "2022-01-27 17:00:00", 100.0, 10.0, 1.0,
        ["p1.tdms", "p2.tdms"], assembly_name="M9_ASSEMBLY_A",
    )
    _insert_overview(
        con, "M9_Overview_220127-1702", "2022-01-27 17:02:00", 100.0, 10.0, 1.0,
        ["p2.tdms"], assembly_name="M9_ASSEMBLY_A",
    )
    merge_duplicate_pupitre_records(con, verbose=False)
    assert con.execute(
        "SELECT merged_into FROM overview_records WHERE filename = 'M9_Overview_220127-1702'"
    ).fetchone()[0] == "M9_Overview_220127-1700"

    # An even-earlier row sharing p2.tdms (now carried by the 17:00 survivor)
    # becomes the new survivor; the 17:02 row's pointer must flatten onto it.
    # Ends at 16:59:50 (duration=50s) — 10s before the 17:00 survivor's t0.
    _insert_overview(
        con, "M9_Overview_220127-1659", "2022-01-27 16:59:00", 50.0, 5.0, 0.5,
        ["p2.tdms"], assembly_name="M9_ASSEMBLY_A",
    )
    merge_duplicate_pupitre_records(con, verbose=False)

    rows = con.execute(
        "SELECT filename, merged_into FROM overview_records ORDER BY filename"
    ).fetchall()
    assert rows == [
        ("M9_Overview_220127-1659", None),
        ("M9_Overview_220127-1700", "M9_Overview_220127-1659"),
        ("M9_Overview_220127-1702", "M9_Overview_220127-1659"),
    ]


def test_merge_duplicate_pupitre_records_idempotent_on_rerun(con):
    _insert_overview(
        con, "M9_Overview_220127-1700", "2022-01-27 17:00:00", 100.0, 10.0, 1.0,
        ["p1.tdms", "p2.tdms"], assembly_name="M9_ASSEMBLY_A",
    )
    _insert_overview(
        con, "M9_Overview_220127-1702", "2022-01-27 17:02:00", 200.0, 20.0, 2.0,
        ["p2.tdms", "p3.tdms"], assembly_name="M9_ASSEMBLY_A",
    )

    first = merge_duplicate_pupitre_records(con, verbose=False)
    assert first["merges"] == 1
    before = con.execute(
        "SELECT filename, duration, merged_into FROM overview_records ORDER BY filename"
    ).fetchall()

    second = merge_duplicate_pupitre_records(con, verbose=False)
    assert second["merges"] == 0
    after = con.execute(
        "SELECT filename, duration, merged_into FROM overview_records ORDER BY filename"
    ).fetchall()
    assert before == after


def test_view_overview_records_excludes_merged_rows(con, capsys):
    _insert_overview(
        con, "M9_Overview_220127-1700", "2022-01-27 17:00:00", 100.0, 10.0, 1.0,
        ["p1.tdms", "p2.tdms"], assembly_name="M9_ASSEMBLY_A",
    )
    _insert_overview(
        con, "M9_Overview_220127-1702", "2022-01-27 17:02:00", 200.0, 20.0, 2.0,
        ["p2.tdms", "p3.tdms"], assembly_name="M9_ASSEMBLY_A",
    )
    merge_duplicate_pupitre_records(con, verbose=False)

    view_overview_records(con)
    out = capsys.readouterr().out
    assert "M9_Overview_220127-1700" in out
    assert "M9_Overview_220127-1702" not in out


def test_view_overview_records_prints_per_source_type_counts(con, capsys):
    _insert_overview(
        con, "M9_Overview_220127-1700", "2022-01-27 17:00:00", 100.0, 10.0, 1.0,
        ["p1.tdms", "p2.tdms"], assembly_name="M9_ASSEMBLY_A",
        sources_signal_stats=[],
    )

    view_overview_records(con)
    out = capsys.readouterr().out
    assert "sources: pupitre=2" in out
    assert "signal_stats=" not in out


# ---------------------------------------------------------------------------
# infer_overview_record_fields()
# ---------------------------------------------------------------------------


def test_infer_overview_record_fields_resolves_assembly_and_t0(con):
    _insert_m9_assemblies(con)
    insert_overview_record_from_dict(con, {"filename": "M9_Overview_220127-1756"}, verbose=False)

    status = infer_overview_record_fields(con, "M9_Overview_220127-1756", FILE_TZ, verbose=False)

    assert status == "resolved"
    row = con.execute(
        "SELECT assembly_name, housing, t0, duration, teb, bp FROM overview_records "
        "WHERE filename = 'M9_Overview_220127-1756'"
    ).fetchone()
    assert row == ("M9_ASSEMBLY_B", "M9", datetime(2022, 1, 27, 17, 56), 0.0, 0.0, 0.0)


def test_infer_overview_record_fields_no_assembly_match_leaves_assembly_name_null(con):
    _insert_m9_assemblies(con)
    insert_overview_record_from_dict(con, {"filename": "M9_Overview_220114-0000"}, verbose=False)

    status = infer_overview_record_fields(con, "M9_Overview_220114-0000", FILE_TZ, verbose=False)

    assert status == "no_assembly_match"
    row = con.execute(
        "SELECT assembly_name FROM overview_records WHERE filename = 'M9_Overview_220114-0000'"
    ).fetchone()
    assert row == (None,)


def test_infer_overview_record_fields_bad_filename(con):
    insert_overview_record_from_dict(con, {"filename": "not_a_valid_filename"}, verbose=False)
    status = infer_overview_record_fields(con, "not_a_valid_filename", FILE_TZ, verbose=False)
    assert status == "bad_filename"


def test_infer_overview_record_fields_not_found(con):
    status = infer_overview_record_fields(con, "does_not_exist", FILE_TZ, verbose=False)
    assert status == "not_found"


def test_infer_overview_record_fields_resolves_source_basenames(con, monkeypatch, tmp_path):
    """sources_overview/sources_pupitre store basenames only; both must be
    re-expanded against PIGBROTHER_DATA_DIR/PUPITRE_DATA_DIR before loading."""
    overview_dir = tmp_path / "pigbrother" / "M9" / "Overview"
    overview_dir.mkdir(parents=True)
    (overview_dir / "M9_Overview_220127-1756.tdms").touch()
    pupitre_dir = tmp_path / "pupitre" / "M9"
    pupitre_dir.mkdir(parents=True)
    (pupitre_dir / "pupitre1.txt").touch()
    monkeypatch.setattr(
        "python_magnetrun.data_dirs.PIGBROTHER_DATA_DIR", str(tmp_path / "pigbrother")
    )
    monkeypatch.setattr(
        "python_magnetrun.data_dirs.PUPITRE_DATA_DIR", str(tmp_path / "pupitre")
    )

    _insert_m9_assemblies(con)
    insert_overview_record_from_dict(
        con,
        {
            "filename": "M9_Overview_220127-1756",
            "sources_overview": ["M9_Overview_220127-1756.tdms"],
            "sources_pupitre": ["pupitre1.txt"],
        },
        verbose=False,
    )

    seen_paths = []

    def _fake_load(path):
        seen_paths.append(path)
        raise RuntimeError("stub load — only path resolution is under test")

    monkeypatch.setattr("python_magnetrun.magnetdata.load_magnetdata", _fake_load)

    status = infer_overview_record_fields(con, "M9_Overview_220127-1756", FILE_TZ, verbose=False)

    assert status == "resolved"
    # The overview file is loaded twice: once here for duration, once more
    # by the _postprocess_overview_record() call this function makes on
    # success (mode inference) — both must resolve to the same real path.
    assert seen_paths == [
        str(overview_dir / "M9_Overview_220127-1756.tdms"),
        str(pupitre_dir / "pupitre1.txt"),
        str(overview_dir / "M9_Overview_220127-1756.tdms"),
    ]


def test_infer_overview_record_fields_averages_polars_pupitre_data(con, monkeypatch, tmp_path):
    """PolarsMagnetData exposes a polars ``.Data``; teb/bp means must still be computed."""
    import polars as pl

    pupitre_dir = tmp_path / "pupitre" / "M9"
    pupitre_dir.mkdir(parents=True)
    (pupitre_dir / "pupitre1.txt").touch()
    monkeypatch.setattr(
        "python_magnetrun.data_dirs.PUPITRE_DATA_DIR", str(tmp_path / "pupitre")
    )

    _insert_m9_assemblies(con)
    insert_overview_record_from_dict(
        con,
        {"filename": "M9_Overview_220127-1756", "sources_pupitre": ["pupitre1.txt"]},
        verbose=False,
    )

    class _FakePolarsMagnetData:
        Data = pl.DataFrame({"teb": [10.0, None, 14.0], "BP": [2.0, 4.0, None]})

    monkeypatch.setattr(
        "python_magnetrun.magnetdata.load_magnetdata",
        lambda _path: _FakePolarsMagnetData(),
    )

    status = infer_overview_record_fields(con, "M9_Overview_220127-1756", FILE_TZ, verbose=False)

    assert status == "resolved"
    row = con.execute(
        "SELECT teb, bp FROM overview_records WHERE filename = 'M9_Overview_220127-1756'"
    ).fetchone()
    assert row == (12.0, 3.0)


# ---------------------------------------------------------------------------
# infer_operating_mode()
# ---------------------------------------------------------------------------


def test_infer_operating_mode_normal_when_ih_near_zero():
    df = {"Courant_GR1": [0.0, 1.0, 2.0, 0.5], "Courant_GR2": [100.0, 200.0, 300.0, 400.0]}
    assert infer_operating_mode(df) == "NORMAL"


def test_infer_operating_mode_normal_when_ib_near_zero():
    df = {"Courant_GR1": [100.0, 200.0, 300.0], "Courant_GR2": [0.0, 1.0, 2.0]}
    assert infer_operating_mode(df) == "NORMAL"


def test_infer_operating_mode_normal_from_slope_fit():
    ib = list(range(60, 1060, 10))
    df = {"Courant_GR1": ib, "Courant_GR2": ib}  # slope == 1.0
    assert infer_operating_mode(df) == "NORMAL"


def test_infer_operating_mode_eco_from_slope_fit():
    ib = list(range(60, 1060, 10))
    df = {"Courant_GR1": [2.0 * v for v in ib], "Courant_GR2": ib}  # slope == 2.0
    assert infer_operating_mode(df) == "ECO"


def test_infer_operating_mode_unknown_when_insufficient_points():
    df = {"Courant_GR1": [100.0], "Courant_GR2": [100.0]}
    assert infer_operating_mode(df) == "UNKNOWN"


def test_infer_operating_mode_unknown_when_all_nan():
    nan = float("nan")
    df = {"Courant_GR1": [nan, nan], "Courant_GR2": [nan, nan]}
    assert infer_operating_mode(df) == "UNKNOWN"


def test_infer_operating_mode_raises_when_both_columns_missing():
    with pytest.raises(ValueError):
        infer_operating_mode({})


def test_infer_operating_mode_normal_when_only_ih_present():
    df = {"Courant_GR1": [100.0, 200.0, 300.0]}
    assert infer_operating_mode(df) == "NORMAL"


def test_infer_operating_mode_normal_when_only_ib_present():
    df = {"Courant_GR2": [100.0, 200.0, 300.0]}
    assert infer_operating_mode(df) == "NORMAL"


def _bitters_gr1_insert_gr2():
    """M10-style pair: GR1 = Bitters, GR2 = insert (data issue #17).

    The insert follows the Bitters (slope 1) up to 250 A, then rises 10 times
    faster: the fit window taken on the Bitters gives NORMAL, the one taken on
    the insert current gives ECO.
    """
    ib = [float(v) for v in range(0, 1001, 5)]
    ih = [v if v <= 250 else 250 + 10 * (v - 250) for v in ib]
    return {"Courant_GR1": ib, "Courant_GR2": ih}


def test_infer_operating_mode_ih_ib_keywords_select_the_channels():
    df = _bitters_gr1_insert_gr2()
    assert infer_operating_mode(df) == "ECO"  # GR1 taken as IH: wrong on M10
    assert infer_operating_mode(df, ih="Courant_GR2", ib="Courant_GR1") == "NORMAL"


def test_infer_operating_mode_keywords_single_channel_is_normal():
    df = {"Courant_GR2": [100.0, 200.0, 300.0]}
    assert infer_operating_mode(df, ih="Courant_GR2", ib="Courant_GR1") == "NORMAL"


def test_infer_operating_mode_keywords_raise_when_both_missing():
    with pytest.raises(ValueError):
        infer_operating_mode({}, ih="Courant_GR2", ib="Courant_GR1")


# ---------------------------------------------------------------------------
# _overview_current_channels()
# ---------------------------------------------------------------------------

GR1_IH = ("Courant_GR1", "Courant_GR2")
GR2_IH = ("Courant_GR2", "Courant_GR1")


@pytest.mark.parametrize(
    "housing, t0, expected",
    [
        ("M9", datetime(2022, 1, 27, 17, 56, tzinfo=FILE_TZ), GR1_IH),
        ("M8", datetime(2026, 3, 6, 9, 11, tzinfo=FILE_TZ), GR2_IH),
        ("M10", datetime(2022, 1, 15, 12, 0, tzinfo=FILE_TZ), GR2_IH),
        # M10-210325: supplies A1 + A2 (GR1) feed the insert
        ("M10", datetime(2021, 4, 29, 15, 9, tzinfo=FILE_TZ), GR1_IH),
        ("M10", None, GR2_IH),  # no time: base wiring
        # single circuit, unknown housing: today's default
        ("M5", datetime(2015, 1, 1, tzinfo=FILE_TZ), GR1_IH),
        ("M7", datetime(2014, 3, 20, tzinfo=FILE_TZ), GR1_IH),
        ("X99", datetime(2022, 1, 1, tzinfo=FILE_TZ), GR1_IH),
    ],
)
def test_overview_current_channels(housing, t0, expected):
    from magnetdb_duckdb.crud import _overview_current_channels

    assert _overview_current_channels(housing, t0) == expected


# ---------------------------------------------------------------------------
# _postprocess_overview_record()
# ---------------------------------------------------------------------------


class _FakeTdmsData:
    """Stand-in for a loaded TdmsMagnetData: exposes just the .Data dict."""

    def __init__(self, df):
        self.Data = {"Courants_Alimentations": df}


def test_postprocess_overview_record_not_found(con):
    status = _postprocess_overview_record(con, "does_not_exist", verbose=False)
    assert status == "not_found"


def test_postprocess_overview_record_skipped_no_assembly(con):
    insert_overview_record_from_dict(con, {"filename": "M9_Overview_220127-1756"}, verbose=False)

    status = _postprocess_overview_record(con, "M9_Overview_220127-1756", verbose=False)

    assert status == "skipped_no_assembly"


def test_postprocess_overview_record_skipped_no_sources(con):
    _insert_m9_assemblies(con)
    insert_overview_record_from_dict(
        con,
        {"filename": "M9_Overview_220127-1756", "assembly_name": "M9_ASSEMBLY_B"},
        verbose=False,
    )

    status = _postprocess_overview_record(con, "M9_Overview_220127-1756", verbose=False)

    assert status == "skipped_no_sources"


def test_postprocess_overview_record_applied_sets_mode(con, monkeypatch):
    _insert_m9_assemblies(con)
    insert_overview_record_from_dict(
        con,
        {
            "filename": "M9_Overview_220127-1756",
            "assembly_name": "M9_ASSEMBLY_B",
            "sources_overview": ["M9_Overview_220127-1756.tdms"],
        },
        verbose=False,
    )

    ib = list(range(60, 1060, 10))
    fake_df = {"Courant_GR1": ib, "Courant_GR2": ib}  # slope == 1.0 -> NORMAL
    monkeypatch.setattr(
        "python_magnetrun.magnetdata.load_magnetdata",
        lambda path: _FakeTdmsData(fake_df),
    )

    status = _postprocess_overview_record(con, "M9_Overview_220127-1756", verbose=False)

    assert status == "applied"
    row = con.execute(
        "SELECT mode FROM overview_records WHERE filename = 'M9_Overview_220127-1756'"
    ).fetchone()
    assert row == ("NORMAL",)


def test_postprocess_overview_record_skipped_no_mode_data(con, monkeypatch):
    # Uses a filename distinct from the other tests' "M9_Overview_220127-1756":
    # that name matches a real .tdms file on some dev machines' mounted
    # PIGBROTHER_DATA_DIR, whose insert-time internal postprocess call would
    # load real data and set mode before this test's monkeypatch is installed.
    _insert_m9_assemblies(con)
    insert_overview_record_from_dict(
        con,
        {
            "filename": "M9_Overview_010101-0101",
            "assembly_name": "M9_ASSEMBLY_B",
            "sources_overview": ["M9_Overview_010101-0101.tdms"],
        },
        verbose=False,
    )

    fake_df = {}  # neither Courant_GR1 nor Courant_GR2 -> malformed source file
    monkeypatch.setattr(
        "python_magnetrun.magnetdata.load_magnetdata",
        lambda path: _FakeTdmsData(fake_df),
    )

    status = _postprocess_overview_record(con, "M9_Overview_010101-0101", verbose=False)

    assert status == "skipped_no_mode_data"
    row = con.execute(
        "SELECT mode FROM overview_records WHERE filename = 'M9_Overview_010101-0101'"
    ).fetchone()
    assert row == (None,)


def test_postprocess_overview_record_resolves_bare_basename(con, monkeypatch, tmp_path):
    """sources_overview stores a basename only; it must be re-expanded against
    PIGBROTHER_DATA_DIR/<housing>/Overview/ before being handed to load_magnetdata."""
    overview_dir = tmp_path / "M9" / "Overview"
    overview_dir.mkdir(parents=True)
    (overview_dir / "M9_Overview_220127-1756.tdms").touch()
    monkeypatch.setattr("python_magnetrun.data_dirs.PIGBROTHER_DATA_DIR", str(tmp_path))

    _insert_m9_assemblies(con)
    insert_overview_record_from_dict(
        con,
        {
            "filename": "M9_Overview_220127-1756",
            "assembly_name": "M9_ASSEMBLY_B",
            "sources_overview": ["M9_Overview_220127-1756.tdms"],
        },
        verbose=False,
    )

    ib = list(range(60, 1060, 10))
    fake_df = {"Courant_GR1": ib, "Courant_GR2": ib}  # slope == 1.0 -> NORMAL
    seen_paths = []

    def _fake_load(path):
        seen_paths.append(path)
        return _FakeTdmsData(fake_df)

    monkeypatch.setattr("python_magnetrun.magnetdata.load_magnetdata", _fake_load)

    status = _postprocess_overview_record(con, "M9_Overview_220127-1756", verbose=False)

    assert status == "applied"
    assert seen_paths == [str(overview_dir / "M9_Overview_220127-1756.tdms")]


def _insert_overview_operationaldata(con, name: str, mode: str | None) -> None:
    """One Overview operationaldata row of M9_ASSEMBLY_B with the given stored mode."""
    con.execute(
        "INSERT INTO operationaldata (name, file, assembly_name, type, mode) "
        "VALUES (?, ?, 'M9_ASSEMBLY_B', 'Overview', ?)",
        [name, f"pbsurv/M9/Overview/{name}.tdms", mode],
    )


def test_postprocess_overview_record_uses_stored_mode(con, monkeypatch):
    """A mode stored in operationaldata is used as is: the Overview file is not loaded."""
    _insert_m9_assemblies(con)
    _insert_overview_operationaldata(con, "M9_Overview_220127-1756", "ECO")

    def _no_load(path):
        raise AssertionError(f"load_magnetdata called on {path}")

    monkeypatch.setattr("python_magnetrun.magnetdata.load_magnetdata", _no_load)
    insert_overview_record_from_dict(
        con,
        {
            "filename": "M9_Overview_220127-1756",
            "assembly_name": "M9_ASSEMBLY_B",
            "sources_overview": ["M9_Overview_220127-1756.tdms"],
        },
        verbose=False,
    )

    status = _postprocess_overview_record(con, "M9_Overview_220127-1756", verbose=False)

    assert status == "applied"
    row = con.execute(
        "SELECT mode FROM overview_records WHERE filename = 'M9_Overview_220127-1756'"
    ).fetchone()
    assert row == ("ECO",)


def test_postprocess_overview_record_loads_file_when_stored_mode_is_null(con, monkeypatch):
    """With no stored mode, the Overview file is still loaded to infer it."""
    _insert_m9_assemblies(con)
    _insert_overview_operationaldata(con, "M9_Overview_220127-1756", None)

    ib = list(range(60, 1060, 10))
    fake_df = {"Courant_GR1": ib, "Courant_GR2": ib}  # slope == 1.0 -> NORMAL
    monkeypatch.setattr(
        "python_magnetrun.magnetdata.load_magnetdata",
        lambda path: _FakeTdmsData(fake_df),
    )
    insert_overview_record_from_dict(
        con,
        {
            "filename": "M9_Overview_220127-1756",
            "assembly_name": "M9_ASSEMBLY_B",
            "sources_overview": ["M9_Overview_220127-1756.tdms"],
        },
        verbose=False,
    )

    status = _postprocess_overview_record(con, "M9_Overview_220127-1756", verbose=False)

    assert status == "applied"
    row = con.execute(
        "SELECT mode FROM overview_records WHERE filename = 'M9_Overview_220127-1756'"
    ).fetchone()
    assert row == ("NORMAL",)


def test_postprocess_overview_record_load_path_uses_housing_channels(con, monkeypatch):
    """On M10 the loaded file is classified with GR2 as IH (data issue #17)."""
    insert_assembly(con, {
        "name": "M10_ASSEMBLY_T", "housing": "M10",
        "commissioned_at": "2025-01-01 00:00:00", "decommissioned_at": None,
    }, verbose=False)
    monkeypatch.setattr(
        "python_magnetrun.magnetdata.load_magnetdata",
        lambda path: _FakeTdmsData(_bitters_gr1_insert_gr2()),
    )
    insert_overview_record_from_dict(
        con,
        {
            "filename": "M10_Overview_250115-1200",
            "assembly_name": "M10_ASSEMBLY_T",
            "sources_overview": ["M10_Overview_250115-1200.tdms"],
        },
        verbose=False,
    )

    status = _postprocess_overview_record(con, "M10_Overview_250115-1200", verbose=False)

    assert status == "applied"
    row = con.execute(
        "SELECT mode FROM overview_records WHERE filename = 'M10_Overview_250115-1200'"
    ).fetchone()
    assert row == ("NORMAL",)


# ---------------------------------------------------------------------------
# build_overview_records_from_operationaldata()
# ---------------------------------------------------------------------------

# M9_Overview_220127-1756: 17:56 Paris = 16:56 UTC (January, UTC+1);
# stored t_start / t_end are naive UTC, as written by phase C.
_OV_NAME = "M9_Overview_220127-1756"
_OV_START = datetime(2022, 1, 27, 16, 56, 5)
_OV_END = datetime(2022, 1, 27, 17, 56, 5)


def _od(con, relpath, file_type, t_start, t_end=None, assembly="M9_ASSEMBLY_B", mode=None) -> int:
    """Insert one operationaldata row; t_end defaults to t_start (point-in-time files)."""
    return con.execute(
        "INSERT INTO operationaldata (name, file, assembly_name, type, t_start, t_end, mode) "
        "VALUES (?, ?, ?, ?, ?, ?, ?) RETURNING id",
        [relpath.rsplit("/", 1)[-1].rsplit(".", 1)[0], relpath, assembly, file_type,
         t_start, t_end if t_end is not None else t_start, mode],
    ).fetchone()[0]


def _od_overview(con, name=_OV_NAME, t_start=_OV_START, t_end=_OV_END,
                 assembly="M9_ASSEMBLY_B", housing="M9") -> int:
    return _od(con, f"pbsurv/{housing}/Overview/{name}.tdms", "Overview", t_start, t_end,
               assembly=assembly, mode="NORMAL")


def _od_scalars(con, od_id, teb_mean, teb_count, bp_mean, bp_count) -> None:
    for channel, value in (("teb_mean", teb_mean), ("teb_count", teb_count),
                           ("bp_mean", bp_mean), ("bp_count", bp_count)):
        con.execute("INSERT INTO op_run_scalars VALUES (?, ?, ?, NULL)", [od_id, channel, value])


def _overview_row(con, filename=_OV_NAME) -> dict | None:
    cols = ["filename", "assembly_name", "housing", "mode", "t0", "duration", "teb", "bp",
            "sources_overview", "sources_archive", "sources_pupitre", "sources_default",
            "sources_trigger", "sources_spike", "sources_signal_stats", "sources_hybrid_kHz",
            "sources_pupitre_runlog", "merged_into"]
    row = con.execute(
        f"SELECT {', '.join(cols)} FROM overview_records WHERE filename = ?", [filename]
    ).fetchone()
    return dict(zip(cols, row, strict=True)) if row else None


@pytest.fixture
def no_file_loads(monkeypatch):
    """The builder must not read any file: modes come from operationaldata."""
    def _no_load(path):
        raise AssertionError(f"load_magnetdata called on {path}")

    monkeypatch.setattr("python_magnetrun.magnetdata.load_magnetdata", _no_load)


def test_build_overview_records_from_operationaldata_selects_sources(con, no_file_loads):
    _insert_m9_assemblies(con)
    insert_assembly(con, {"name": "M10_ASSEMBLY", "housing": "M10",
                          "commissioned_at": "2022-01-01 00:00:00"}, verbose=False)
    _od_overview(con)
    arc = "pbsurv/M9/Fichiers_Archive/"
    # started the day before, still running: kept
    _od(con, arc + "M9_Archive_220126-2300.tdms", "Archive",
        datetime(2022, 1, 26, 22, 0), datetime(2022, 1, 27, 17, 0))
    # ends exactly at the overview start / starts exactly at its end: strict overlap, excluded
    _od(con, arc + "M9_Archive_220127-1500.tdms", "Archive", datetime(2022, 1, 27, 14, 0), _OV_START)
    _od(con, arc + "M9_Archive_220127-1856.tdms", "Archive", _OV_END, datetime(2022, 1, 27, 19, 0))
    # 20 s archive inside the window: below the 30 s minimum, excluded
    _od(con, arc + "M9_Archive_220127-1810.tdms", "Archive",
        datetime(2022, 1, 27, 17, 10), datetime(2022, 1, 27, 17, 10, 20))
    _od(con, "srv-data-install/M9/2022.01.27 - 17:50:00.txt", "Pupitre",
        datetime(2022, 1, 27, 16, 50), datetime(2022, 1, 27, 18, 10))
    # 10 s signal stats: no minimum duration, kept
    _od(con, "pbsurv/M9/Fichiers_stats/M9_Stats_220127-180000.tdms", "SignalStats",
        datetime(2022, 1, 27, 17, 0), datetime(2022, 1, 27, 17, 0, 10))
    # point-in-time captures: kept at the overview start, excluded at its end
    _od(con, "pbsurv/M9/Fichiers_Spike/M9_Spikes_220127-175605.tdms", "Spike", _OV_START)
    _od(con, "pbsurv/M9/Fichiers_Default/M9_Default_220127-185605.tdms", "Default", _OV_END)
    # same housing, registered under another assembly: kept
    _od(con, "pbsurv/M9/Fichiers_Manuel_Trig/M9_ManuelTrig_220127-182000.tdms", "Trigger",
        datetime(2022, 1, 27, 17, 20), assembly="M9_ASSEMBLY_A")
    # another housing: excluded
    _od(con, "pbsurv/M10/Fichiers_Archive/M10_Archive_220127-1800.tdms", "Archive",
        datetime(2022, 1, 27, 17, 0), datetime(2022, 1, 27, 18, 0), assembly="M10_ASSEMBLY")

    counts = build_overview_records_from_operationaldata(con, "M9_ASSEMBLY_B", verbose=False)

    assert counts == {"written": 1, "skipped_existing": 0, "skipped_no_times": 0}
    row = _overview_row(con)
    assert row == {
        "filename": _OV_NAME,
        "assembly_name": "M9_ASSEMBLY_B",
        "housing": "M9",
        "mode": "NORMAL",
        "t0": datetime(2022, 1, 27, 16, 56),  # from the file name (minute precision)
        "duration": 3600.0,
        "teb": 0.0,
        "bp": 0.0,
        "sources_overview": [f"{_OV_NAME}.tdms"],
        "sources_archive": ["M9_Archive_220126-2300.tdms"],
        "sources_pupitre": ["2022.01.27 - 17:50:00.txt"],
        "sources_default": [],
        "sources_trigger": ["M9_ManuelTrig_220127-182000.tdms"],
        "sources_spike": ["M9_Spikes_220127-175605.tdms"],
        "sources_signal_stats": ["M9_Stats_220127-180000.tdms"],
        "sources_hybrid_kHz": [],
        "sources_pupitre_runlog": [],
        "merged_into": None,
    }


def test_build_overview_records_from_operationaldata_incident_capture_overlap(con, no_file_loads):
    """A Default/Trigger capture named just before the overview is kept when its read end overlaps it."""
    _insert_m9_assemblies(con)
    _od_overview(con)
    dflt = "pbsurv/M9/Fichiers_Default/"
    # named 20 s before the start, capture read up to 40 s after it: kept
    _od(con, dflt + "M9_Default_220127-175545_Courants50Hz.tdms", "Default",
        _OV_START - timedelta(seconds=20), _OV_START + timedelta(seconds=40))
    # named 19 s before the start, never read (t_end = t_start): excluded
    _od(con, dflt + "M9_Default_220127-175546_DefautNums.tdms", "Default",
        _OV_START - timedelta(seconds=19))
    # capture read, ends exactly at the overview start: strict overlap, excluded
    _od(con, "pbsurv/M9/Fichiers_Manuel_Trig/M9_ManuelTrig_220127-175505.tdms", "Trigger",
        _OV_START - timedelta(seconds=60), _OV_START)

    build_overview_records_from_operationaldata(con, "M9_ASSEMBLY_B", verbose=False)

    row = _overview_row(con)
    assert row["sources_default"] == ["M9_Default_220127-175545_Courants50Hz.tdms"]
    assert row["sources_trigger"] == []


def test_build_overview_records_from_operationaldata_crosses_midnight(con, no_file_loads):
    """A pupitre file named after midnight (Paris) belongs to the overview it overlaps."""
    _insert_m9_assemblies(con)
    # 23:45 Paris = 22:45 UTC, ends 00:30 Paris the next day
    _od_overview(con, "M9_Overview_220127-2345",
                 datetime(2022, 1, 27, 22, 45), datetime(2022, 1, 27, 23, 30))
    _od(con, "srv-data-install/M9/2022.01.28 - 00:10:00.txt", "Pupitre",
        datetime(2022, 1, 27, 23, 10), datetime(2022, 1, 27, 23, 40))

    build_overview_records_from_operationaldata(con, "M9_ASSEMBLY_B", verbose=False)

    row = _overview_row(con, "M9_Overview_220127-2345")
    assert row["sources_pupitre"] == ["2022.01.28 - 00:10:00.txt"]
    assert row["duration"] == 2700.0


def test_build_overview_records_from_operationaldata_weights_teb_bp(con, no_file_loads):
    """teb / bp = SUM(mean * count) / SUM(count) over pupitre files that have the scalars."""
    _insert_m9_assemblies(con)
    _od_overview(con)
    p1 = _od(con, "srv-data-install/M9/2022.01.27 - 17:50:00.txt", "Pupitre",
             datetime(2022, 1, 27, 16, 50), datetime(2022, 1, 27, 17, 20))
    p2 = _od(con, "srv-data-install/M9/2022.01.27 - 18:20:00.txt", "Pupitre",
             datetime(2022, 1, 27, 17, 20), datetime(2022, 1, 27, 17, 50))
    _od(con, "srv-data-install/M9/2022.01.27 - 18:50:00.txt", "Pupitre",  # no scalars
        datetime(2022, 1, 27, 17, 50), datetime(2022, 1, 27, 18, 30))
    _od_scalars(con, p1, teb_mean=10.0, teb_count=100, bp_mean=20.0, bp_count=100)
    _od_scalars(con, p2, teb_mean=20.0, teb_count=300, bp_mean=24.0, bp_count=300)

    build_overview_records_from_operationaldata(con, "M9_ASSEMBLY_B", verbose=False)

    row = _overview_row(con)
    assert len(row["sources_pupitre"]) == 3
    assert row["teb"] == pytest.approx(17.5)
    assert row["bp"] == pytest.approx(23.0)


_M8_OV_NAME = "M8_Overview_220127-1756"
_HYBRID_COLUMNS = ("sources_hybrid_kHz", "sources_hybrid_rms",
                   "sources_hybrid_trigger", "sources_hybrid_vprocess")


def _m8_overview_with_pupitre(con) -> None:
    """One M8 Overview with one pupitre source carrying teb / bp scalars."""
    insert_assembly(con, {"name": "M8_ASSEMBLY", "housing": "M8",
                          "commissioned_at": "2022-01-01 00:00:00"}, verbose=False)
    _od_overview(con, _M8_OV_NAME, assembly="M8_ASSEMBLY", housing="M8")
    p = _od(con, "srv-data-install/M8/2022.01.27 - 17:56:30.txt", "Pupitre",
            datetime(2022, 1, 27, 16, 56, 30), datetime(2022, 1, 27, 17, 50),
            assembly="M8_ASSEMBLY")
    _od_scalars(con, p, teb_mean=12.0, teb_count=10, bp_mean=4.0, bp_count=10)


def _hybrid_lists(con, filename=_M8_OV_NAME) -> tuple:
    return con.execute(
        f"SELECT {', '.join(_HYBRID_COLUMNS)} FROM overview_records WHERE filename = ?", [filename]
    ).fetchone()


def test_build_overview_records_from_operationaldata_builds_m8(con, no_file_loads):
    _m8_overview_with_pupitre(con)

    counts = build_overview_records_from_operationaldata(con, "M8_ASSEMBLY", verbose=False)

    assert counts == {"written": 1, "skipped_existing": 0, "skipped_no_times": 0}
    row = _overview_row(con, _M8_OV_NAME)
    assert row["housing"] == "M8"
    assert row["mode"] == "NORMAL"
    assert row["sources_pupitre"] == ["2022.01.27 - 17:56:30.txt"]
    assert row["teb"] == pytest.approx(12.0)
    assert row["bp"] == pytest.approx(4.0)
    assert _hybrid_lists(con) == ([], [], [], [])


def test_build_overview_records_from_operationaldata_keeps_hybrid_lists_on_replace(
    con, no_file_loads
):
    """An M8 row loaded from summary.json keeps its hybrid lists when the builder rewrites it."""
    _m8_overview_with_pupitre(con)
    hybrid = (["13HOST_1_LIST_0.bin"],
              ["FEPC-LNCMI__2022-01-27_1600--2022-01-27_1700.rms"],
              ["TRIGGER__2022-01-27__17-00"],
              ["20220127_160000__20220127_165959.vprocess"])
    insert_overview_record_from_dict(
        con,
        {"filename": _M8_OV_NAME, "assembly_name": "M8_ASSEMBLY", "duration": 1.0,
         **dict(zip(_HYBRID_COLUMNS, hybrid, strict=True))},
        verbose=False,
    )

    counts = build_overview_records_from_operationaldata(
        con, "M8_ASSEMBLY", reprocess=True, verbose=False
    )

    assert counts["written"] == 1
    row = _overview_row(con, _M8_OV_NAME)
    assert row["duration"] == 3600.0
    assert row["sources_pupitre"] == ["2022.01.27 - 17:56:30.txt"]
    assert row["teb"] == pytest.approx(12.0)
    assert _hybrid_lists(con) == hybrid


def test_build_overview_records_from_operationaldata_skips_rows_without_times(con, no_file_loads):
    _insert_m9_assemblies(con)
    _od(con, f"pbsurv/M9/Overview/{_OV_NAME}.tdms", "Overview", None, mode="NORMAL")

    counts = build_overview_records_from_operationaldata(con, "M9_ASSEMBLY_B", verbose=False)

    assert counts == {"written": 0, "skipped_existing": 0, "skipped_no_times": 1}
    assert _overview_row(con) is None


def test_build_overview_records_from_operationaldata_skip_then_reprocess(con, no_file_loads):
    _insert_m9_assemblies(con)
    _od_overview(con)
    insert_overview_record_from_dict(
        con, {"filename": _OV_NAME, "assembly_name": "M9_ASSEMBLY_B", "duration": 1.0},
        verbose=False,
    )

    counts = build_overview_records_from_operationaldata(con, "M9_ASSEMBLY_B", verbose=False)
    assert counts["skipped_existing"] == 1
    assert _overview_row(con)["duration"] == 1.0

    counts = build_overview_records_from_operationaldata(
        con, "M9_ASSEMBLY_B", reprocess=True, verbose=False
    )
    assert counts["written"] == 1
    assert _overview_row(con)["duration"] == 3600.0


def test_build_overview_records_from_operationaldata_reprocess_clears_merges(con, no_file_loads):
    """With reprocess, a rewritten row and the rows merged into it are live again."""
    _insert_m9_assemblies(con)
    _od_overview(con)
    for name in (_OV_NAME, "M9_Overview_220127-1800", "M9_Overview_220127-1700"):
        insert_overview_record_from_dict(con, {"filename": name}, verbose=False)
    con.execute("UPDATE overview_records SET merged_into = 'M9_Overview_220127-1700' "
                "WHERE filename = ?", [_OV_NAME])
    con.execute(f"UPDATE overview_records SET merged_into = '{_OV_NAME}' "
                "WHERE filename = 'M9_Overview_220127-1800'")

    build_overview_records_from_operationaldata(con, "M9_ASSEMBLY_B", reprocess=True, verbose=False)

    assert _overview_row(con)["merged_into"] is None
    assert _overview_row(con, "M9_Overview_220127-1800")["merged_into"] is None


def test_build_overview_records_from_operationaldata_dry_run_writes_nothing(con, no_file_loads):
    _insert_m9_assemblies(con)
    _od_overview(con)

    counts = build_overview_records_from_operationaldata(
        con, "M9_ASSEMBLY_B", dry_run=True, verbose=False
    )

    assert counts["written"] == 1
    assert _overview_row(con) is None


# ---------------------------------------------------------------------------
# Impact tracking of updates: change journal + stale hoop-stress marks
# ---------------------------------------------------------------------------


@pytest.fixture
def con_hoop(con_populated):
    """con_populated + MAG_01 linked to ASSEMBLY_01, one experiment with processed hoop stats."""
    con = con_populated
    insert_assembly_magnets(con, "ASSEMBLY_01", [{"name": "MAG_01", "commissioned_at": "2025-01-01 00:00:00"}],
                            verbose=False)
    insert_experiments(con, "ASSEMBLY_01", [{"name": "e1", "file": "e1.txt"}], verbose=False)
    exp_id = con.execute("SELECT id FROM experiments WHERE name = 'e1'").fetchone()[0]
    con.execute(
        "INSERT INTO hoop_stress_processed (experiment_id, bin_config, magnet_type) VALUES (?, 'k', 'all')",
        [exp_id],
    )
    return con


def _last_update_log(con, table: str, record_name: str):
    row = con.execute(
        "SELECT id, details FROM operation_log WHERE operation = 'update' AND table_name = ? "
        "AND record_name = ? ORDER BY id DESC LIMIT 1",
        [table, record_name],
    ).fetchone()
    return (row[0], json.loads(row[1])) if row else (None, None)


def _stale_reason(con):
    return con.execute("SELECT stale_reason FROM hoop_stress_processed").fetchone()[0]


def _is_marked(con) -> bool:
    return con.execute(
        "SELECT stale_since IS NOT NULL FROM hoop_stress_processed"
    ).fetchone()[0]


def test_update_part_material_change_logs_and_marks_hoop_stale(con_hoop, capsys):
    update_part_from_json(con_hoop, {"name": "HELIX_01", "material_name": "MAT_STEEL"}, verbose=True)

    op_id, details = _last_update_log(con_hoop, "parts", "HELIX_01")
    assert details["changes"] == {"material_name": ["MAT_COPPER", "MAT_STEEL"]}
    assert details["stale"]["assemblies"] == ["ASSEMBLY_01"]
    assert details["stale"]["experiments"] == 1
    assert _is_marked(con_hoop) and _stale_reason(con_hoop) == op_id
    assert "now stale (material_name changed)" in capsys.readouterr().out


def test_update_part_cad_change_logs_without_marking(con_hoop):
    update_part_from_json(con_hoop, {"name": "HELIX_01", "cad": "/new/cad.step"}, verbose=False)

    _op_id, details = _last_update_log(con_hoop, "parts", "HELIX_01")
    assert details == {"changes": {"cad": [None, "/new/cad.step"]}}
    assert not _is_marked(con_hoop)


def test_update_part_geometry_data_logged_as_changed_and_marks_stale(con_hoop):
    update_part_from_json(con_hoop, {"name": "HELIX_01", "geometry_data": '{"r": [1, 2]}'}, verbose=False)

    _op_id, details = _last_update_log(con_hoop, "parts", "HELIX_01")
    assert details["changes"] == {"geometry_data": "changed"}
    assert _is_marked(con_hoop)


def test_update_part_identical_values_change_nothing(con_hoop, capsys):
    update_part_from_json(
        con_hoop,
        {"name": "HELIX_01", "material": {"name": "MAT_COPPER"}, "design_office_reference": "HL-TEST"},
        verbose=True,
    )
    assert _last_update_log(con_hoop, "parts", "HELIX_01") == (None, None)
    assert not _is_marked(con_hoop)
    assert "no change" in capsys.readouterr().out


def test_update_part_dry_run_reports_without_logging_or_marking(con_hoop, capsys):
    update_part_from_json(con_hoop, {"name": "HELIX_01", "material_name": "MAT_STEEL"}, dry_run=True)

    out = capsys.readouterr().out
    assert "would update material_name" in out
    assert "would become stale" in out
    assert _last_update_log(con_hoop, "parts", "HELIX_01") == (None, None)
    assert not _is_marked(con_hoop)
    assert con_hoop.execute("SELECT material_name FROM parts WHERE name = 'HELIX_01'").fetchone()[0] == "MAT_COPPER"


def test_update_magnet_geometry_change_marks_hoop_stale(con_hoop):
    update_magnet_from_json(con_hoop, {"name": "MAG_01", "geometry_data": '{"helices": []}'}, verbose=False)

    _op_id, details = _last_update_log(con_hoop, "magnets", "MAG_01")
    assert details["changes"] == {"geometry_data": "changed"}
    assert _is_marked(con_hoop)


def test_update_magnet_same_geometry_json_with_other_spacing_is_no_change(con_hoop):
    con_hoop.execute("UPDATE magnets SET geometry_data = '{\"a\": 1}' WHERE name = 'MAG_01'")
    update_magnet_from_json(con_hoop, {"name": "MAG_01", "geometry_data": '{"a":1}'}, verbose=False)
    assert _last_update_log(con_hoop, "magnets", "MAG_01") == (None, None)


def test_update_magnet_description_change_logs_without_marking(con_hoop):
    update_magnet_from_json(con_hoop, {"name": "MAG_01", "description": "note"}, verbose=False)

    _op_id, details = _last_update_log(con_hoop, "magnets", "MAG_01")
    assert details == {"changes": {"description": [None, "note"]}}
    assert not _is_marked(con_hoop)


def test_update_assembly_description_change_is_logged(con_hoop):
    update_assembly_from_json(con_hoop, {"name": "ASSEMBLY_01", "description": "new note"}, verbose=False)

    _op_id, details = _last_update_log(con_hoop, "assemblies", "ASSEMBLY_01")
    assert details == {"changes": {"description": ["Test assembly", "new note"]}}
    assert not _is_marked(con_hoop)


def test_update_assembly_magnet_z_offset_marks_hoop_stale(con_hoop):
    update_assembly_magnet(con_hoop, "ASSEMBLY_01", "MAG_01", z_offset=12.5)

    op_id, details = _last_update_log(con_hoop, "assembly_magnets", "ASSEMBLY_01/MAG_01")
    assert details["changes"] == {"z_offset": [0.0, 12.5]}
    assert _is_marked(con_hoop) and _stale_reason(con_hoop) == op_id


def test_update_assembly_magnet_r_offset_logs_without_marking(con_hoop):
    update_assembly_magnet(con_hoop, "ASSEMBLY_01", "MAG_01", r_offset=0.5)

    _op_id, details = _last_update_log(con_hoop, "assembly_magnets", "ASSEMBLY_01/MAG_01")
    assert details == {"changes": {"r_offset": [0.0, 0.5]}}
    assert not _is_marked(con_hoop)


def test_update_assembly_magnet_same_commissioned_at_other_format_is_no_change(con_hoop, capsys):
    update_assembly_magnet(con_hoop, "ASSEMBLY_01", "MAG_01", commissioned_at="2025-01-01T00:00:00")

    assert _last_update_log(con_hoop, "assembly_magnets", "ASSEMBLY_01/MAG_01") == (None, None)
    assert not _is_marked(con_hoop)
    assert "no change" in capsys.readouterr().out


def test_decommission_assembly_reports_records_dated_after_end(con_populated, capsys):
    insert_experiments(
        con_populated, "ASSEMBLY_01",
        [{"name": "late", "file": "M10_2025.06.01 - 10:00:00.txt"},
         {"name": "early", "file": "M10_2025.02.01 - 10:00:00.txt"}],
        verbose=False,
    )
    decommission_assembly(con_populated, "ASSEMBLY_01", decommissioned_at="2025-03-01 00:00:00")

    out = capsys.readouterr().out
    assert "still assigned to 'ASSEMBLY_01'" in out
    assert "late" in out
    assert "early" not in out


def test_decommission_assembly_prints_no_report_when_nothing_is_late(con_populated, capsys):
    decommission_assembly(con_populated, "ASSEMBLY_01", decommissioned_at="2025-03-01 00:00:00")
    assert "still assigned" not in capsys.readouterr().out


def test_update_material_property_change_marks_assemblies_using_it(con_hoop):
    update_material_from_json(con_hoop, {"name": "MAT_COPPER", "rpe": 500e6}, verbose=False)

    op_id, details = _last_update_log(con_hoop, "materials", "MAT_COPPER")
    assert details["changes"] == {"rpe": [490e6, 500e6]}
    assert details["stale"]["assemblies"] == ["ASSEMBLY_01"]
    assert _is_marked(con_hoop) and _stale_reason(con_hoop) == op_id
    assert con_hoop.execute("SELECT rpe FROM materials WHERE name = 'MAT_COPPER'").fetchone()[0] == 500e6


def test_update_material_only_present_keys_are_considered(con_hoop):
    update_material_from_json(con_hoop, {"name": "MAT_COPPER", "nuance": "CuAg3"}, verbose=False)
    row = con_hoop.execute("SELECT nuance, rpe FROM materials WHERE name = 'MAT_COPPER'").fetchone()
    assert row == ("CuAg3", 490e6)


def test_update_material_description_change_logs_without_marking(con_hoop):
    update_material_from_json(con_hoop, {"name": "MAT_COPPER", "description": "note"}, verbose=False)

    _op_id, details = _last_update_log(con_hoop, "materials", "MAT_COPPER")
    assert details == {"changes": {"description": ["Copper alloy", "note"]}}
    assert not _is_marked(con_hoop)


def test_update_material_identical_content_is_noop(con_hoop):
    update_material_from_json(con_hoop, MATERIAL_COPPER, verbose=False)
    assert _last_update_log(con_hoop, "materials", "MAT_COPPER") == (None, None)
    assert not _is_marked(con_hoop)


def test_update_material_unknown_material_raises(con):
    with pytest.raises(ValueError, match="NOPE"):
        update_material_from_json(con, {"name": "NOPE", "rpe": 1.0}, verbose=False)


def test_update_material_dry_run_writes_nothing(con_hoop, capsys):
    update_material_from_json(con_hoop, {"name": "MAT_COPPER", "rpe": 1.0}, dry_run=True)
    assert "would become stale" in capsys.readouterr().out
    assert con_hoop.execute("SELECT rpe FROM materials WHERE name = 'MAT_COPPER'").fetchone()[0] == 490e6
    assert not _is_marked(con_hoop)


def test_update_assembly_magnet_commissioned_at_change_marks_hoop_stale(con_hoop):
    update_assembly_magnet(con_hoop, "ASSEMBLY_01", "MAG_01", commissioned_at="2025-02-01 00:00:00")

    _op_id, details = _last_update_log(con_hoop, "assembly_magnets", "ASSEMBLY_01/MAG_01")
    assert details["changes"] == {"commissioned_at": ["2025-01-01 00:00:00", "2025-02-01 00:00:00"]}
    assert _is_marked(con_hoop)


# ---------------------------------------------------------------------------
# view_operationaldata() --from / --to
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("file_type,name", [
    ("SignalStats", "M10_Stats_250115-120005.tdms"),
    ("SignalStats", "M10_Stats__250115-1200.tdms"),
    ("Trigger", "M10_ManuelTrig_250115-120005.tdms"),
])
def test_view_operationaldata_time_filter_keeps_new_types(con_populated, capsys, file_type, name):
    """SignalStats and Trigger file names carry a timestamp the time filter can read."""
    con_populated.execute(
        "INSERT INTO operationaldata (name, description, file, assembly_name, type, status) "
        "VALUES (?, '', ?, 'ASSEMBLY_01', ?, 'pending')",
        [name.removesuffix(".tdms"), f"pbsurv/M10/dir/{name}", file_type],
    )
    view_operationaldata(con_populated, from_ts="2025-01-15 00:00:00", to_ts="2025-01-16 00:00:00")
    assert name in capsys.readouterr().out
