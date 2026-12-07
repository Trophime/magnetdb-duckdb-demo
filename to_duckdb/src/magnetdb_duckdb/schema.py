"""
schema.py
=========
Canonical DuckDB schema for the student magnetdb.
Import ``SCHEMA_SQL`` or call ``ensure_schema(con)`` from any module that
needs to create or migrate the database.
"""

from magnetdb_duckdb.enums import PartType

COIL_TYPES: frozenset[str] = frozenset(
    {PartType.HELIX.value, PartType.BITTER.value, PartType.SUPRA.value}
)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS materials (
    name                    VARCHAR PRIMARY KEY,
    description             VARCHAR,
    nuance                  VARCHAR,
    t_ref                   DOUBLE,
    volumic_mass            DOUBLE,
    specific_heat           DOUBLE,
    alpha                   DOUBLE,
    electrical_conductivity DOUBLE,
    thermal_conductivity    DOUBLE,
    magnet_permeability     DOUBLE,
    young                   DOUBLE,
    poisson                 DOUBLE,
    expansion_coefficient   DOUBLE,
    rpe                     DOUBLE
);

CREATE TABLE IF NOT EXISTS parts (
    name                    VARCHAR PRIMARY KEY,
    type                    VARCHAR,
    status                  VARCHAR,
    -- No FK to materials(name): DuckDB runs an UPDATE of an indexed (FK)
    -- column as DELETE + INSERT, which fails once the part is referenced
    -- (magnet_parts, stats tables). Existence is checked in crud.py.
    material_name           VARCHAR,
    geometry                VARCHAR,
    geometry_data           JSON,
    cad                     VARCHAR,
    design_office_reference VARCHAR
);

CREATE TABLE IF NOT EXISTS magnets (
    name                    VARCHAR PRIMARY KEY,
    type                    VARCHAR,
    status                  VARCHAR,
    description             VARCHAR,
    geometry                VARCHAR,
    geometry_data           JSON,
    design_office_reference VARCHAR
);

-- idempotent migrations for databases that predate geometry_data columns
ALTER TABLE parts   ADD COLUMN IF NOT EXISTS geometry_data JSON;
ALTER TABLE magnets ADD COLUMN IF NOT EXISTS geometry_data JSON;

-- idempotent migration for databases that predate magnets.description
ALTER TABLE magnets ADD COLUMN IF NOT EXISTS description VARCHAR;

-- why the magnet's geometry cannot be rebuilt from its parts (NULL = it can);
-- see magnet_geometry.py
ALTER TABLE magnets ADD COLUMN IF NOT EXISTS geometry_problem VARCHAR;

-- idempotent migrations for databases that predate status_history
ALTER TABLE parts   ADD COLUMN IF NOT EXISTS status_history JSON DEFAULT '[]';
ALTER TABLE magnets ADD COLUMN IF NOT EXISTS status_history JSON DEFAULT '[]';

-- idempotent migrations for databases that predate assembled_at/manufactured_at
ALTER TABLE magnets ADD COLUMN IF NOT EXISTS assembled_at    TIMESTAMP;
ALTER TABLE parts   ADD COLUMN IF NOT EXISTS manufactured_at TIMESTAMP;

CREATE TABLE IF NOT EXISTS magnet_parts (
    magnet_name VARCHAR REFERENCES magnets(name),
    part_name   VARCHAR REFERENCES parts(name),
    rank        INTEGER,
    coil_index  INTEGER,
    PRIMARY KEY (magnet_name, part_name)
);

-- Housing configuration must be created before assemblies so the FK reference below resolves.
CREATE TABLE IF NOT EXISTS housing_config (
    name            VARCHAR PRIMARY KEY,
    coil_assignment MAP(VARCHAR, VARCHAR),
    formats         VARCHAR[],
    extra_config    JSON
);

-- Wiring changes over time of a housing (python_magnetrun HousingConfig
-- "versions"): from valid_from, overrides apply to the base wiring.
CREATE TABLE IF NOT EXISTS housing_config_versions (
    name        VARCHAR PRIMARY KEY,                     -- e.g. 'M8-260305'
    housing     VARCHAR REFERENCES housing_config(name),
    valid_from  TIMESTAMPTZ NOT NULL,
    overrides   JSON NOT NULL,                           -- {HousingConfig field: value}
    comment     VARCHAR
);

CREATE TABLE IF NOT EXISTS assemblies (
    name               VARCHAR PRIMARY KEY,
    description        VARCHAR,
    status             VARCHAR,
    housing            VARCHAR REFERENCES housing_config(name),
    commissioned_at    TIMESTAMP,
    decommissioned_at  TIMESTAMP
);

-- idempotent migration for databases that predate status_history
ALTER TABLE assemblies ADD COLUMN IF NOT EXISTS status_history JSON DEFAULT '[]';

-- idempotent data migration: the ad hoc 'decommisioned' (typo) status value
-- is replaced by the AssemblyStatus vocabulary's 'disassembled'.
UPDATE assemblies SET status = 'disassembled' WHERE status = 'decommisioned';

CREATE TABLE IF NOT EXISTS assembly_magnets (
    assembly_name      VARCHAR REFERENCES assemblies(name),
    magnet_name        VARCHAR REFERENCES magnets(name),
    z_offset           DOUBLE    DEFAULT 0.0,
    r_offset           DOUBLE    DEFAULT 0.0,
    parallax           DOUBLE    DEFAULT 0.0,
    commissioned_at    TIMESTAMP,
    decommissioned_at  TIMESTAMP,
    metadata           JSON      DEFAULT '{}',
    PRIMARY KEY (assembly_name, magnet_name)
);

-- idempotent migrations for databases that predate AssemblyMagnet positional fields
ALTER TABLE assembly_magnets ADD COLUMN IF NOT EXISTS z_offset          DOUBLE    DEFAULT 0.0;
ALTER TABLE assembly_magnets ADD COLUMN IF NOT EXISTS r_offset          DOUBLE    DEFAULT 0.0;
ALTER TABLE assembly_magnets ADD COLUMN IF NOT EXISTS parallax          DOUBLE    DEFAULT 0.0;
ALTER TABLE assembly_magnets ADD COLUMN IF NOT EXISTS commissioned_at   TIMESTAMP;
ALTER TABLE assembly_magnets ADD COLUMN IF NOT EXISTS decommissioned_at TIMESTAMP;
ALTER TABLE assembly_magnets ADD COLUMN IF NOT EXISTS metadata          JSON      DEFAULT '{}';

CREATE TABLE IF NOT EXISTS experiments (
    id          INTEGER PRIMARY KEY,
    name        VARCHAR,
    description VARCHAR,
    file        VARCHAR,
    assembly_name VARCHAR REFERENCES assemblies(name),
    status      VARCHAR DEFAULT 'pending'
);
-- File quality, kept separate from status (processing tokens).
-- header_class:   full | short | data | empty  (line 1 of the pupitre file)
-- file_integrity: ok | truncated | unreadable
-- file_checks:    reason, rows read, rows dropped, ...
ALTER TABLE experiments ADD COLUMN IF NOT EXISTS header_class    VARCHAR;
ALTER TABLE experiments ADD COLUMN IF NOT EXISTS file_integrity  VARCHAR;
ALTER TABLE experiments ADD COLUMN IF NOT EXISTS file_checks     JSON DEFAULT '{}';
ALTER TABLE experiments ADD COLUMN IF NOT EXISTS file_checked_at TIMESTAMP;
-- Spec-driven Pupitre ETL checks (prepare_pupitre results: housing_version,
-- current, channel), kept apart from file_checks
ALTER TABLE experiments ADD COLUMN IF NOT EXISTS etl_checks      JSON DEFAULT '[]';
ALTER TABLE experiments ADD COLUMN IF NOT EXISTS etl_checked_at  TIMESTAMP;

-- Magnet parts of the Pupitre ETL spec, one per (assembly, magnet, housing
-- version): {"channels", "remove", "add", "current"}
CREATE TABLE IF NOT EXISTS pupitre_etl_magnet (
    assembly_name   VARCHAR,
    magnet_name     VARCHAR,
    housing_version VARCHAR REFERENCES housing_config_versions(name),
    spec            JSON,
    updated_at      TIMESTAMP DEFAULT now(),
    PRIMARY KEY (assembly_name, magnet_name, housing_version),
    FOREIGN KEY (assembly_name, magnet_name) REFERENCES assembly_magnets (assembly_name, magnet_name)
);

-- File-check rules and tags (PLAN_file_check_rules.md). No foreign keys:
-- references are checked in etl_spec.py.
-- tags: <category>:<name>, one colour each (never #f8d7da / #fff3cd).
CREATE TABLE IF NOT EXISTS tags (
    name        VARCHAR PRIMARY KEY,
    color       VARCHAR NOT NULL,
    severity    INTEGER DEFAULT 1,
    description VARCHAR
);
-- attached by the built-in channel check
INSERT INTO tags VALUES ('check:channel_not_empty', '#e2d9f3', 1,
    'A removed pupitre channel (Ucoil/Icoil/DRcoil/Tcal n) is not exactly 0')
    ON CONFLICT DO NOTHING;
-- attached by the built-in field cross-check of overview records
INSERT INTO tags VALUES ('check:field_scale_mismatch', '#cff4fc', 2,
    'Pupitre and Overview fields differ by a factor (field factors in use)')
    ON CONFLICT DO NOTHING;
INSERT INTO tags VALUES ('check:field_time_mismatch', '#f7d6e6', 1,
    'Pupitre and Overview fields differ over time once the clock lag is removed')
    ON CONFLICT DO NOTHING;

-- One rule: housing set (housing rule), assembly_name (assembly rule) or
-- assembly_name + magnet_name (magnet rule); housing_version NULL = all versions.
CREATE SEQUENCE IF NOT EXISTS check_rules_id_seq START 1;
CREATE TABLE IF NOT EXISTS check_rules (
    id              INTEGER PRIMARY KEY DEFAULT nextval('check_rules_id_seq'),
    name            VARCHAR NOT NULL,
    housing         VARCHAR,
    assembly_name   VARCHAR,
    magnet_name     VARCHAR,
    housing_version VARCHAR,
    expr            VARCHAR NOT NULL,
    stat            VARCHAR NOT NULL,
    tol             DOUBLE  NOT NULL,
    unit            VARCHAR,
    tag             VARCHAR,
    sources         VARCHAR[] DEFAULT ['pupitre'],
    applies_to      VARCHAR DEFAULT 'experiments',
    description     VARCHAR
);

-- Tags attached by failed checks. record_key: experiments.id as text, or
-- overview_records.filename; rule: rule name, ch<n> for a channel, or
-- Field_scale / Field_time.
CREATE TABLE IF NOT EXISTS record_tags (
    record_table VARCHAR NOT NULL,
    record_key   VARCHAR NOT NULL,
    tag          VARCHAR NOT NULL,
    rule         VARCHAR NOT NULL,
    value        DOUBLE,
    tolerance    DOUBLE,
    tagged_at    TIMESTAMP DEFAULT now(),
    PRIMARY KEY (record_table, record_key, tag, rule)
);

CREATE SEQUENCE IF NOT EXISTS operationaldata_id_seq START 1;

CREATE TABLE IF NOT EXISTS operationaldata (
    id          INTEGER PRIMARY KEY DEFAULT nextval('operationaldata_id_seq'),
    name        VARCHAR,
    description VARCHAR,
    file        VARCHAR UNIQUE,
    assembly_name VARCHAR REFERENCES assemblies(name),
    type        VARCHAR DEFAULT 'Archive',
    status      VARCHAR DEFAULT 'pending',
    -- Per-file metadata, computed once by `populate operationaldata-metadata`
    -- (PLAN_overview_records_from_operationaldata.md): file start/end as naive
    -- timestamps in the DB timezone (UTC by default, like overview_records.t0),
    -- and the operating mode of Overview files (NULL for other types).
    t_start     TIMESTAMP,
    t_end       TIMESTAMP,
    mode        VARCHAR
);

-- idempotent migration for databases that predate the type column
ALTER TABLE operationaldata ADD COLUMN IF NOT EXISTS type VARCHAR DEFAULT 'Archive';
-- the id sequence default migration is in _ensure_operationaldata_id_default();
-- t_start / t_end / mode on older databases: _ensure_operationaldata_metadata_columns()

-- One row per processed overview file (OverviewRecord, data attribute excluded).
-- sources_* columns hold the file-path lists from FileSet.
-- signatures / sync_info / flow_params / metrics / debitbrut / plateaux are stored as JSON.
CREATE TABLE IF NOT EXISTS overview_records (
    filename                  VARCHAR PRIMARY KEY,
    assembly_name             VARCHAR REFERENCES assemblies(name),
    housing                   VARCHAR,
    mode                      VARCHAR,
    t0                        TIMESTAMP,
    duration                  DOUBLE    DEFAULT 0.0,
    teb                       DOUBLE    DEFAULT 0.0,
    bp                        DOUBLE    DEFAULT 0.0,
    sources_overview          VARCHAR[],
    sources_archive           VARCHAR[],
    sources_pupitre           VARCHAR[],
    sources_default           VARCHAR[],
    sources_trigger           VARCHAR[],
    sources_spike             VARCHAR[],
    sources_signal_stats      VARCHAR[],
    sources_hybrid_kHz        VARCHAR[],
    sources_hybrid_rms        VARCHAR[],
    sources_hybrid_trigger    VARCHAR[],
    sources_hybrid_vprocess   VARCHAR[],
    sources_pigbrother_runlog VARCHAR[],
    sources_pupitre_runlog    VARCHAR[],
    signatures                JSON      DEFAULT '{}',
    sync_info                 JSON      DEFAULT '{}',
    flow_params               JSON      DEFAULT '{}',
    metrics                   JSON      DEFAULT '{}',
    debitbrut                 JSON      DEFAULT '{}',
    plateaux                  JSON      DEFAULT '{}',
    merged_into               VARCHAR
);

-- idempotent migration for databases that predate assembly_name
ALTER TABLE overview_records ADD COLUMN IF NOT EXISTS assembly_name VARCHAR;
-- idempotent migration for databases that predate plateaux
ALTER TABLE overview_records ADD COLUMN IF NOT EXISTS plateaux JSON DEFAULT '{}';
-- idempotent migration for databases that predate merged_into (dedup tombstone:
-- NULL = live row; non-NULL = filename of the row this one was merged into)
ALTER TABLE overview_records ADD COLUMN IF NOT EXISTS merged_into VARCHAR;
-- Overview rules and field cross-check (check_overview_records.py); the clock
-- lag of each pupitre file goes to sync_info.pupitre_lags
ALTER TABLE overview_records ADD COLUMN IF NOT EXISTS checks     JSON DEFAULT '[]';
ALTER TABLE overview_records ADD COLUMN IF NOT EXISTS checked_at TIMESTAMP;
-- sources_signal_stats (pigbrother Stats files, formerly sources_stats) is
-- renamed / added in ensure_schema(), after this script.

-- ── Operational statistics tables ────────────────────────────────────────────

-- Tracks which operationaldata files have been processed (idempotency guard).
CREATE TABLE IF NOT EXISTS op_stats_processed (
    operationaldata_id  INTEGER PRIMARY KEY REFERENCES operationaldata(id),
    processed_at        TIMESTAMP DEFAULT now(),
    n_rows              INTEGER,
    dt_median           DOUBLE,
    bin_config          JSON
);

-- Per-run scalar quantities (not binned).
-- Intended use cases:
--   'energy_j'            = sum(Ptot[W] * dt)  (Ptot stored in MW, ×1e6)   electricity billing
--   'heat_extracted_j'    = sum((tsb-teb) * Q_m3s * rho_cp * dt)  fatal heat
--   'duration_s'          = sum(dt)                          total run length
--   'duration_field_on_s' = sum(dt) where Field > threshold  magnet-on time
-- unit: SI unit of `value` for this channel (see config.SCALAR_CHANNEL_UNITS).
CREATE TABLE IF NOT EXISTS op_run_scalars (
    operationaldata_id  INTEGER  REFERENCES operationaldata(id),
    channel             VARCHAR  NOT NULL,
    value               DOUBLE   NOT NULL,
    unit                VARCHAR,
    PRIMARY KEY (operationaldata_id, channel)
);
ALTER TABLE op_run_scalars ADD COLUMN IF NOT EXISTS unit VARCHAR;

-- Assembly-level field-bin distributions.
-- One row per (file, field bin, channel).
-- Channels: 'Pmagnet', 'Ptot', 'tsb', 'teb', 'debitbrut', ...
-- Derived at query time:
--   operating time (h)   = SUM(sum_dt) / 3600
--   time-weighted mean   = SUM(sum_x_dt) / SUM(sum_dt)
--   time-weighted stddev = sqrt(SUM(sum_x2_dt)/SUM(sum_dt) - mean^2)
--   peak value           = MAX(max_x)
CREATE TABLE IF NOT EXISTS op_assembly_bin_stats (
    operationaldata_id  INTEGER  REFERENCES operationaldata(id),
    field_bin_low       DOUBLE   NOT NULL,
    field_bin_high      DOUBLE   NOT NULL,
    channel             VARCHAR  NOT NULL,
    n_samples           BIGINT   NOT NULL,
    sum_dt              DOUBLE   NOT NULL,
    sum_x_dt            DOUBLE,
    sum_x2_dt           DOUBLE,
    min_x               DOUBLE,
    max_x               DOUBLE,
    PRIMARY KEY (operationaldata_id, field_bin_low, channel)
);

-- Per-part field-bin distributions.
-- One row per (file, part, field bin, channel).
-- Channels: 'Icoil', 'Ucoil', 'hoop_stress_proxy' (= I^2 [A^2], proportional to sigma_theta -- NOT MPa, see hoop_stress_bin_stats for actual stress)
-- Only rows where |Icoil| > current_threshold are included.
CREATE TABLE IF NOT EXISTS op_part_bin_stats (
    operationaldata_id  INTEGER  REFERENCES operationaldata(id),
    part_name           VARCHAR  REFERENCES parts(name),
    field_bin_low       DOUBLE   NOT NULL,
    field_bin_high      DOUBLE   NOT NULL,
    channel             VARCHAR  NOT NULL,
    n_samples           BIGINT   NOT NULL,
    sum_dt              DOUBLE   NOT NULL,
    sum_x_dt            DOUBLE,
    sum_x2_dt           DOUBLE,
    min_x               DOUBLE,
    max_x               DOUBLE,
    PRIMARY KEY (operationaldata_id, part_name, field_bin_low, channel)
);

-- ── Experiment statistics tables ─────────────────────────────────────────────

-- Tracks which experiment files have been processed (idempotency guard).
CREATE TABLE IF NOT EXISTS exp_stats_processed (
    experiment_id   INTEGER PRIMARY KEY REFERENCES experiments(id),
    processed_at    TIMESTAMP DEFAULT now(),
    n_rows          INTEGER,
    dt_median       DOUBLE,
    bin_config      JSON
);

-- Per-run scalar quantities for experiments (not binned).
-- Same intended channels as op_run_scalars:
--   'energy_j', 'heat_extracted_j', 'duration_s', 'duration_field_on_s'
-- unit: SI unit of `value` for this channel (see config.SCALAR_CHANNEL_UNITS).
CREATE TABLE IF NOT EXISTS exp_run_scalars (
    experiment_id   INTEGER  REFERENCES experiments(id),
    channel         VARCHAR  NOT NULL,
    value           DOUBLE   NOT NULL,
    unit            VARCHAR,
    PRIMARY KEY (experiment_id, channel)
);
ALTER TABLE exp_run_scalars ADD COLUMN IF NOT EXISTS unit VARCHAR;

-- Assembly-level field-bin distributions for experiments.
-- One row per (experiment, field bin, channel).
-- Derived at query time:
--   operating time (h)   = SUM(sum_dt) / 3600
--   time-weighted mean   = SUM(sum_x_dt) / SUM(sum_dt)
--   time-weighted stddev = sqrt(SUM(sum_x2_dt)/SUM(sum_dt) - mean^2)
--   peak value           = MAX(max_x)
CREATE TABLE IF NOT EXISTS exp_assembly_bin_stats (
    experiment_id   INTEGER  REFERENCES experiments(id),
    field_bin_low   DOUBLE   NOT NULL,
    field_bin_high  DOUBLE   NOT NULL,
    channel         VARCHAR  NOT NULL,
    n_samples       BIGINT   NOT NULL,
    sum_dt          DOUBLE   NOT NULL,
    sum_x_dt        DOUBLE,
    sum_x2_dt       DOUBLE,
    min_x           DOUBLE,
    max_x           DOUBLE,
    PRIMARY KEY (experiment_id, field_bin_low, channel)
);

-- Per-part field-bin distributions for experiments.
-- One row per (experiment, part, field bin, channel).
-- Channels: 'Icoil', 'Ucoil', 'hoop_stress_proxy' (= I^2 [A^2], proportional to sigma_theta -- NOT MPa, see hoop_stress_bin_stats for actual stress)
-- Only rows where |Icoil| > current_threshold are included.
CREATE TABLE IF NOT EXISTS exp_part_bin_stats (
    experiment_id   INTEGER  REFERENCES experiments(id),
    part_name       VARCHAR  REFERENCES parts(name),
    field_bin_low   DOUBLE   NOT NULL,
    field_bin_high  DOUBLE   NOT NULL,
    channel         VARCHAR  NOT NULL,
    n_samples       BIGINT   NOT NULL,
    sum_dt          DOUBLE   NOT NULL,
    sum_x_dt        DOUBLE,
    sum_x2_dt       DOUBLE,
    min_x           DOUBLE,
    max_x           DOUBLE,
    PRIMARY KEY (experiment_id, part_name, field_bin_low, channel)
);

-- ── Hoop-stress statistics tables ────────────────────────────────────────────

-- Idempotency guard: one bin_config per experiment (the stats tables below
-- carry no bin_config, so configurations must not mix). Re-running with
-- other bins is skipped; --reprocess (or a stale row) deletes all of the
-- experiment's hoop rows and re-inserts them.
-- bin_config is the canonical edges string, e.g. "0.0,100.0,200.0,300.0,400.0,500.0,600.0".
-- parquet_path stores the path to the Parquet file with the full time series.
-- stale_since / stale_reason: set when an update changed an input of this
-- result (stale_reason = operation_log.id); cleared by recomputation.
CREATE TABLE IF NOT EXISTS hoop_stress_processed (
    experiment_id   INTEGER  REFERENCES experiments(id),
    bin_config      VARCHAR  NOT NULL,
    processed_at    TIMESTAMP DEFAULT now(),
    magnet_type     VARCHAR  NOT NULL,
    parquet_path    VARCHAR,
    PRIMARY KEY (experiment_id, bin_config)
);

-- idempotent migration for databases that predate stale tracking
ALTER TABLE hoop_stress_processed ADD COLUMN IF NOT EXISTS stale_since  TIMESTAMP;
ALTER TABLE hoop_stress_processed ADD COLUMN IF NOT EXISTS stale_reason INTEGER;

-- Per-part stress-bin distributions.
-- One row per (experiment, part_name, stress_bin_low).
-- x = hoop stress [MPa].  stress_bin_low/high are also in MPa (see --bins in compute_hoop_stats.py).
-- Derived at query time:
--   operating time (h)    = SUM(sum_dt) / 3600
--   time-weighted mean    = SUM(sum_x_dt) / SUM(sum_dt)
--   time-weighted stddev  = sqrt(SUM(sum_x2_dt)/SUM(sum_dt) - mean^2)
--   peak stress           = MAX(max_x)
CREATE TABLE IF NOT EXISTS hoop_stress_bin_stats (
    experiment_id   INTEGER  REFERENCES experiments(id),
    part_name       VARCHAR  REFERENCES parts(name),
    stress_bin_low  DOUBLE   NOT NULL,
    stress_bin_high DOUBLE   NOT NULL,
    n_samples       BIGINT   NOT NULL,
    sum_dt          DOUBLE   NOT NULL,
    sum_x_dt        DOUBLE,
    sum_x2_dt       DOUBLE,
    min_x           DOUBLE,
    max_x           DOUBLE,
    PRIMARY KEY (experiment_id, part_name, stress_bin_low)
);

-- Per-part rainflow fatigue cycle counts.
-- n_cycles: total number of counted half-cycles (rainflow)
-- sum_range3: sum of (delta_sigma^3) [MPa^3] — S-N fatigue proxy (Miner's rule with m=3)
CREATE TABLE IF NOT EXISTS hoop_stress_fatigue (
    experiment_id   INTEGER  REFERENCES experiments(id),
    part_name       VARCHAR  REFERENCES parts(name),
    n_cycles        DOUBLE   NOT NULL,
    sum_range3      DOUBLE   NOT NULL,
    PRIMARY KEY (experiment_id, part_name)
);

-- Rainflow matrix: per-part cycle counts binned by (range, mean), both in
-- MPa and both using the same edges as hoop_stress_bin_stats' --bins (range
-- and mean are stress magnitudes in the same domain). Lets mean-stress-aware
-- analysis (Goodman/FKM correction, a real S-N-curve damage sum) be done
-- later directly from the DB, without re-deriving cycles from raw Parquet.
-- count may be fractional: rainflow half-cycles contribute 0.5.
CREATE TABLE IF NOT EXISTS hoop_stress_fatigue_bins (
    experiment_id   INTEGER  REFERENCES experiments(id),
    part_name       VARCHAR  REFERENCES parts(name),
    range_bin_low   DOUBLE   NOT NULL,
    range_bin_high  DOUBLE   NOT NULL,
    mean_bin_low    DOUBLE   NOT NULL,
    mean_bin_high   DOUBLE   NOT NULL,
    count           DOUBLE   NOT NULL,
    PRIMARY KEY (experiment_id, part_name, range_bin_low, mean_bin_low)
);

-- ── Users ─────────────────────────────────────────────────────────────────

-- One row per EXPERIENCES_LOG session: a distinct UserCode (= proposal Acronym,
-- fuzzy-matched) crossed with each base magnet (e.g. "M9i"/"M9e" -> "M9") and each
-- (HStart, HStop) session on it. research_area / type / call_number / access_mode
-- come from the matched proposals CSV row (Type, e.g. "EMFL"/"Supra"/"Instrumentation")
-- and are duplicated across an acronym's rows.
-- hstop is NULL where EXPERIENCES_LOG left it blank (session not closed).
-- experiments_ids holds experiments.id values whose file-embedded timestamp falls
-- within [hstart, hstop] on this row's housing; NULL until populated (see
-- demos/users_table_demo.py) and left NULL for rows with no hstop.
-- overview_records_ids holds overview_records.filename values (its primary key,
-- not an integer) whose t0 falls within [hstart, hstop] on this row's housing;
-- populated the same way and under the same NULL rules as experiments_ids.
-- No primary key: EXPERIENCES_LOG itself contains exact-duplicate session rows.
CREATE TABLE IF NOT EXISTS users (
    acronym               VARCHAR,
    research_area         VARCHAR,
    type                  VARCHAR,
    country               VARCHAR,
    local_contact         VARCHAR[],
    call_number           VARCHAR,
    access_mode           VARCHAR,
    housing               VARCHAR,
    hstart                TIMESTAMP,
    hstop                 TIMESTAMP,
    experiments_ids       INTEGER[],
    overview_records_ids  VARCHAR[]
);

-- ── Operation log ────────────────────────────────────────────────────────

CREATE SEQUENCE IF NOT EXISTS operation_log_id_seq START 1;

CREATE TABLE IF NOT EXISTS operation_log (
    id          INTEGER PRIMARY KEY DEFAULT nextval('operation_log_id_seq'),
    ts          TIMESTAMP DEFAULT current_timestamp,
    operation   VARCHAR,
    table_name  VARCHAR,
    record_name VARCHAR,
    username    VARCHAR,   -- getpass.getuser()
    status      VARCHAR DEFAULT 'ok',
    details     JSON       -- minimal: old/new status, aggregate counts, or {"error": "..."}
);
"""


def _ensure_operationaldata_id_default(con) -> None:
    """Give operationaldata.id its sequence default, only on databases that lack it."""
    # Fixes DBs created before the DEFAULT was added. Run only when missing:
    # DuckDB can't replay this ALTER from the WAL ("GetDefaultDatabase with no
    # default database set"), so running it on every connect left any process
    # killed before its checkpoint with a database that no longer opens.
    default = con.execute(
        "SELECT column_default FROM information_schema.columns "
        "WHERE table_name = 'operationaldata' AND column_name = 'id'"
    ).fetchone()
    if default is not None and default[0] is None:
        con.execute(
            "ALTER TABLE operationaldata ALTER COLUMN id SET DEFAULT nextval('operationaldata_id_seq')"
        )


def _ensure_operationaldata_metadata_columns(con) -> bool:
    """Add t_start / t_end / mode to an older operationaldata; True if any was added."""
    present = {
        row[0] for row in con.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = 'operationaldata'"
        ).fetchall()
    }
    missing = [
        (name, sql_type)
        for name, sql_type in (("t_start", "TIMESTAMP"), ("t_end", "TIMESTAMP"), ("mode", "VARCHAR"))
        if name not in present
    ]
    for name, sql_type in missing:
        con.execute(f"ALTER TABLE operationaldata ADD COLUMN {name} {sql_type}")
    return bool(missing)


def _ensure_sources_signal_stats(con) -> bool:
    """Rename overview_records.sources_stats (or add the column); True if changed."""
    columns = {
        row[0] for row in con.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = 'overview_records'"
        ).fetchall()
    }
    if "sources_signal_stats" in columns:
        return False
    if "sources_stats" in columns:
        con.execute(
            "ALTER TABLE overview_records RENAME COLUMN sources_stats TO sources_signal_stats"
        )
    else:
        con.execute("ALTER TABLE overview_records ADD COLUMN sources_signal_stats VARCHAR[]")
    return True


def ensure_schema(con) -> None:
    """Create all tables and apply idempotent migrations on *con*."""
    # users.hstart changed from TIMESTAMP[] (one row per acronym+housing) to a
    # scalar TIMESTAMP (one row per session), and the primary key was dropped;
    # DuckDB can't ALTER COLUMN across incompatible types or drop a primary
    # key, and the table is fully rebuilt by its populating script, so drop
    # and let CREATE TABLE recreate it.
    hstart_type = con.execute(
        "SELECT data_type FROM information_schema.columns "
        "WHERE table_name = 'users' AND column_name = 'hstart'"
    ).fetchone()
    if hstart_type is not None and hstart_type[0] != "TIMESTAMP":
        con.execute("DROP TABLE users")
    # users.local_contact changed from a scalar VARCHAR to a VARCHAR[] list
    # (a proposal can have several local contacts); DuckDB can't ALTER COLUMN
    # across incompatible types, and the table is fully rebuilt by its
    # populating script, so drop the column and let CREATE TABLE recreate it.
    local_contact_type = con.execute(
        "SELECT data_type FROM information_schema.columns "
        "WHERE table_name = 'users' AND column_name = 'local_contact'"
    ).fetchone()
    if local_contact_type is not None and local_contact_type[0] != "VARCHAR[]":
        con.execute("ALTER TABLE users DROP COLUMN local_contact")
    con.execute(SCHEMA_SQL)
    _ensure_operationaldata_id_default(con)
    # idempotent migration: experiment_ids was renamed to experiments_ids
    has_old_name = con.execute(
        "SELECT 1 FROM information_schema.columns "
        "WHERE table_name = 'users' AND column_name = 'experiment_ids'"
    ).fetchone()
    if has_old_name is not None:
        con.execute("ALTER TABLE users RENAME COLUMN experiment_ids TO experiments_ids")
    # idempotent migration for databases that predate experiments_ids
    con.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS experiments_ids INTEGER[]")
    # idempotent migration for databases that predate the type column
    con.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS type VARCHAR")
    # idempotent migration for databases that predate overview_records_ids
    con.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS overview_records_ids VARCHAR[]")
    # idempotent migration for databases that predate the local_contact column
    con.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS local_contact VARCHAR[]")
    # A24 migrations (PLAN_overview_records_from_operationaldata.md):
    # operationaldata.t_start / t_end / mode, and overview_records.sources_stats
    # renamed to sources_signal_stats (pigbrother Stats files, not DB
    # statistics). DuckDB can't replay an ALTER on operationaldata from the WAL
    # ("GetDefaultDatabase with no default database set": its id default is
    # re-bound), so checkpoint at once: a writer killed later leaves no such
    # ALTER in the WAL.
    added = _ensure_operationaldata_metadata_columns(con)
    renamed = _ensure_sources_signal_stats(con)
    if added or renamed:
        con.execute("CHECKPOINT")
