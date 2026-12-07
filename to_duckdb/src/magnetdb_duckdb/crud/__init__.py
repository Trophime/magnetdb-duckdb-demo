"""CRUD helpers for the student magnetdb DuckDB.

All functions accept an open ``duckdb.DuckDBPyConnection``.
Callers are responsible for opening, committing, and closing the connection
and for calling ``schema.ensure_schema(con)`` before the first write.

The code is in one module per entity; every name is also available here
(``from magnetdb_duckdb.crud import insert_part``). To replace a function in a
test, patch it in the module that uses it.

- ``common``: JSON loading, updates, status history, operation log
- ``dates``: manufacture, assembly and decommissioning dates
- ``lifecycle``: status changes of parts and magnets, and their cascades
- ``materials``, ``parts``, ``magnets``, ``assemblies``, ``housing``: one entity
  each, with its ``view_*`` and ``delete_*`` functions
- ``records``: experiments and operational data
- ``overview``: overview records, insert and view
- ``overview_infer``: their fields inferred from the file name and the data
- ``overview_build``: their build from ``operationaldata``, merge of duplicates
"""

# ruff: noqa: F401 (re-exports)

from magnetdb_duckdb.crud.assemblies import (
    _ASSEMBLY_MAGNET_FIELDS,
    _FLOAT_FIELDS,
    _JSON_FIELDS,
    _TIMESTAMP_FIELDS,
    _assembly_is_active,
    _cascade_assembly_disassembly,
    _insert_assembly_magnets,
    _magnet_entry_name,
    _print_decommission_report,
    _resolve_housing_overlap,
    _warn_magnet_assembled_after_commissioning,
    decommission_assembly,
    delete_assembly,
    insert_assembly,
    insert_assembly_magnets,
    retired_magnet_errors,
    update_assembly_from_json,
    update_assembly_magnet,
    view_assemblies,
    view_assembly,
)
from magnetdb_duckdb.crud.common import (
    _TRAILING_COMMA_RE,
    _UPDATE_JSON_COLUMNS,
    _UPDATE_LOG_AS_CHANGED,
    _UPDATE_TIMESTAMP_COLUMNS,
    _append_status_history,
    _apply_update,
    _changed_fields,
    _log_operation,
    _log_value,
    _normalized,
    _print_status_history,
    _record_update,
    _table_exists,
    _valid_lifecycle_status,
    exists,
    list_objects,
    load_geometry_json,
    load_json,
    view_operation_log,
)
from magnetdb_duckdb.crud.dates import (
    _JSON_DATE_FORMATS,
    EARLIEST_PLAUSIBLE_DATE,
    _check_plausible,
    _date_from_coded_name,
    _fallback_decommission_at,
    _magnet_assembled_at,
    _parse_json_date,
    _resolve_date,
    assembled_at_from_name,
    manufactured_at_from_name,
    parse_timestamp,
    resolve_assembled_at,
    resolve_manufactured_at,
)
from magnetdb_duckdb.crud.housing import (
    _B_UCOILS,
    _COIL_TO_SUFFIX,
    _H_UCOILS,
    _PIGBROTHER_FORMULA_MAP,
    _SUFFIX_TO_COIL,
    _derive_housing_config_dict,
    _housing_config_data_from_magnetrun,
    _housing_config_dict,
    _insert_housing_config_versions,
    export_housing_config_json,
    insert_housing_config,
    insert_housing_config_from_magnetrun,
    sync_housing_config_from_magnetrun,
    view_housing_config,
    view_housing_configs,
)
from magnetdb_duckdb.crud.lifecycle import (
    _DOWN_CASCADE_STATUSES,
    _cascade_parts_status,
    _set_magnet_status,
    _update_magnet_status,
    update_magnet_status,
    update_part_status,
)
from magnetdb_duckdb.crud.magnets import (
    _link_magnet_parts,
    _reclaim_reused_parts,
    _warn_part_made_after_magnet,
    delete_magnet,
    infer_magnet_type,
    insert_magnet,
    insert_magnet_part_row,
    insert_magnet_parts,
    update_magnet_from_json,
    view_magnet,
    view_magnets,
)
from magnetdb_duckdb.crud.materials import (
    _MATERIAL_UPDATE_FIELDS,
    delete_material,
    insert_material,
    update_material_from_json,
    view_material,
    view_materials,
)
from magnetdb_duckdb.crud.overview import (
    _OVERVIEW_JSON_COLUMNS,
    _OVERVIEW_RECORD_COLUMNS,
    _OVERVIEW_SOURCE_LIST_COLUMNS,
    _duration_str,
    _execute_overview_record_write,
    _fileset_lists,
    _overview_record_to_columns,
    _write_overview_record_row,
    attach_assembly_to_overview_record,
    insert_overview_record,
    insert_overview_record_from_dict,
    upsert_overview_record,
    view_overview_records,
)
from magnetdb_duckdb.crud.overview_build import (
    _HYBRID_SOURCE_COLUMNS,
    _MIN_DURATION_TYPES,
    _MIN_SOURCE_DURATION_S,
    _OPERATIONALDATA_SOURCE_COLUMNS,
    _UTC,
    _apply_overview_record_merge_update,
    _find_pupitre_duplicate_pair,
    _merge_overview_rows,
    _overview_gap_seconds,
    _row_end,
    _sql_list,
    _weighted_scalar,
    build_overview_records_from_operationaldata,
    merge_duplicate_pupitre_records,
)
from magnetdb_duckdb.crud.overview_infer import (
    _OVERVIEW_FILENAME_TS_FMT,
    _OVERVIEW_FILENAME_TS_RE,
    _find_assembly_for_timestamp,
    _mean_across_frames,
    _overview_current_channels,
    _parse_overview_filename,
    _postprocess_overview_record,
    _resolve_source_path,
    infer_operating_mode,
    infer_overview_record_fields,
    resolve_overview_assembly,
)
from magnetdb_duckdb.crud.parts import (
    _check_material_exists,
    check_geometry_data,
    insert_part,
    print_geometry_check,
    update_part_from_json,
    view_part,
    view_parts,
)
from magnetdb_duckdb.crud.records import (
    _EXP_FILE_TS,
    _OD_FILE_TS,
    insert_experiments,
    view_experiments,
    view_operationaldata,
)
