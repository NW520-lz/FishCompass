"""SQLite database connection and schema initialization."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def get_connection(db_path: Path) -> Iterator[sqlite3.Connection]:
    """Open a SQLite connection with FK/WAL enabled and guarantee close on exit."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL,
    result_json TEXT,
    error_json TEXT,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs (status);

CREATE TABLE IF NOT EXISTS job_idempotency (
    route TEXT NOT NULL,
    key TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    job_id TEXT NOT NULL REFERENCES jobs(id),
    PRIMARY KEY (route, key)
);

CREATE TABLE IF NOT EXISTS capture_schedule (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    enabled INTEGER NOT NULL DEFAULT 0,
    source_id TEXT NOT NULL DEFAULT 'offline-day1',
    timezone TEXT NOT NULL DEFAULT 'Asia/Shanghai',
    local_time TEXT NOT NULL DEFAULT '09:00'
);

INSERT OR IGNORE INTO capture_schedule (id) VALUES (1);

CREATE TABLE IF NOT EXISTS scheduled_capture_days (
    local_day TEXT PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES jobs(id)
);

CREATE TABLE IF NOT EXISTS collection_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trigger_type TEXT NOT NULL,
    source TEXT NOT NULL,
    is_demo INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    batch_fingerprint TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    total_received INTEGER NOT NULL DEFAULT 0,
    unique_items_count INTEGER NOT NULL DEFAULT 0,
    new_observations_count INTEGER NOT NULL DEFAULT 0,
    error_message TEXT
);

CREATE INDEX IF NOT EXISTS idx_collection_runs_status_finished
    ON collection_runs (status, finished_at DESC, id DESC);

CREATE INDEX IF NOT EXISTS idx_collection_runs_fingerprint
    ON collection_runs (batch_fingerprint);

CREATE TABLE IF NOT EXISTS products (
    item_id TEXT PRIMARY KEY,
    latest_title TEXT NOT NULL,
    latest_url TEXT NOT NULL,
    latest_seller_id TEXT,
    latest_seller_name TEXT,
    latest_price REAL,
    latest_want_count INTEGER,
    latest_view_count INTEGER,
    latest_source TEXT NOT NULL,
    is_demo INTEGER NOT NULL DEFAULT 0,
    first_observed_at TEXT NOT NULL,
    last_observed_at TEXT NOT NULL,
    observation_count INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS product_observations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL REFERENCES collection_runs(id) ON DELETE CASCADE,
    item_id TEXT NOT NULL REFERENCES products(item_id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    seller_id TEXT,
    seller_name TEXT,
    price REAL,
    want_count INTEGER,
    view_count INTEGER,
    source TEXT NOT NULL,
    is_demo INTEGER NOT NULL DEFAULT 0,
    matched_keywords_json TEXT NOT NULL DEFAULT '[]',
    observed_at TEXT NOT NULL,
    UNIQUE (run_id, item_id)
);

CREATE INDEX IF NOT EXISTS idx_observations_run_id
    ON product_observations (run_id);

CREATE INDEX IF NOT EXISTS idx_observations_item_id
    ON product_observations (item_id, observed_at DESC);

CREATE TABLE IF NOT EXISTS monitored_models (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    category TEXT NOT NULL DEFAULT 'llm',
    aliases_json TEXT NOT NULL DEFAULT '[]',
    keywords_json TEXT NOT NULL DEFAULT '[]',
    is_integrated INTEGER NOT NULL DEFAULT 0,
    monitoring_enabled INTEGER NOT NULL DEFAULT 0,
    supported_features TEXT NOT NULL DEFAULT '',
    billing_unit TEXT NOT NULL DEFAULT '',
    price_tiers TEXT NOT NULL DEFAULT '',
    usage_limits TEXT NOT NULL DEFAULT '',
    delivery_method TEXT NOT NULL DEFAULT '',
    after_sales_policy TEXT NOT NULL DEFAULT '',
    category_permission_confirmed INTEGER NOT NULL DEFAULT 0,
    resale_eligibility_confirmed INTEGER NOT NULL DEFAULT 0,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS run_model_observations (
    run_id INTEGER NOT NULL REFERENCES collection_runs(id) ON DELETE CASCADE,
    model_id INTEGER NOT NULL REFERENCES monitored_models(id),
    observation_id INTEGER NOT NULL REFERENCES product_observations(id) ON DELETE CASCADE,
    PRIMARY KEY (run_id, model_id, observation_id)
);
CREATE INDEX IF NOT EXISTS idx_run_model_observations_model ON run_model_observations (model_id);

CREATE TABLE IF NOT EXISTS collection_settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    enabled INTEGER NOT NULL DEFAULT 0,
    daily_time TEXT NOT NULL DEFAULT '09:00',
    timezone TEXT NOT NULL DEFAULT 'Asia/Shanghai',
    adapter_type TEXT NOT NULL DEFAULT 'offline_fixture',
    active_fixture TEXT NOT NULL DEFAULT 'offline_day1.json',
    stale_hours INTEGER NOT NULL DEFAULT 26,
    last_scheduled_date TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ai_settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    base_url TEXT NOT NULL DEFAULT '',
    api_key TEXT NOT NULL DEFAULT '',
    model_name TEXT NOT NULL DEFAULT 'deepseek-chat',
    temperature REAL NOT NULL DEFAULT 0.6,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS listing_drafts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    model_id INTEGER NOT NULL REFERENCES monitored_models(id) ON DELETE CASCADE,
    version_label TEXT NOT NULL,
    title TEXT NOT NULL,
    price_display TEXT NOT NULL,
    body TEXT NOT NULL,
    selling_points_json TEXT NOT NULL DEFAULT '[]',
    cover_layout_notes TEXT NOT NULL DEFAULT '',
    generator_source TEXT NOT NULL DEFAULT 'local_template',
    compliance_warnings_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'draft',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS published_listings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    draft_id INTEGER NOT NULL REFERENCES listing_drafts(id) ON DELETE RESTRICT,
    model_id INTEGER NOT NULL REFERENCES monitored_models(id) ON DELETE CASCADE,
    xianyu_url TEXT NOT NULL,
    draft_title_snapshot TEXT NOT NULL,
    draft_version_snapshot TEXT NOT NULL,
    published_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS model_offer_revisions (
    sequence INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    model_id INTEGER NOT NULL REFERENCES monitored_models(id) ON DELETE CASCADE,
    offer_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_offer_revision_model ON model_offer_revisions (model_id, sequence DESC);

CREATE TABLE IF NOT EXISTS listing_draft_revisions (
    sequence INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    draft_id INTEGER NOT NULL REFERENCES listing_drafts(id) ON DELETE CASCADE,
    offer_revision_id TEXT REFERENCES model_offer_revisions(id),
    evidence_run_id INTEGER REFERENCES collection_runs(id),
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    price_display TEXT NOT NULL,
    selling_points_json TEXT NOT NULL,
    version_label TEXT NOT NULL,
    cover_layout_notes TEXT NOT NULL,
    generator_source TEXT NOT NULL,
    compliance_warnings_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_draft_revision_draft ON listing_draft_revisions (draft_id, sequence DESC);

CREATE TABLE IF NOT EXISTS draft_revision_idempotency (
    draft_id INTEGER NOT NULL REFERENCES listing_drafts(id) ON DELETE CASCADE,
    key TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    revision_id TEXT NOT NULL REFERENCES listing_draft_revisions(id) ON DELETE CASCADE,
    PRIMARY KEY (draft_id, key)
);

CREATE TABLE IF NOT EXISTS publication_idempotency (
    key TEXT PRIMARY KEY,
    fingerprint TEXT NOT NULL,
    publication_id INTEGER NOT NULL REFERENCES published_listings(id) ON DELETE CASCADE,
    response_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS test_metrics_daily (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    listing_id INTEGER NOT NULL REFERENCES published_listings(id) ON DELETE CASCADE,
    record_date TEXT NOT NULL,
    views INTEGER,
    wants INTEGER,
    valid_inquiries INTEGER,
    notes TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    UNIQUE (listing_id, record_date)
);

CREATE TABLE IF NOT EXISTS agent_playbooks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    model_id INTEGER REFERENCES monitored_models(id) ON DELETE CASCADE,
    rule_type TEXT NOT NULL,
    content TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'manual',
    confidence_score REAL NOT NULL DEFAULT 1.0,
    evidence_summary TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_agent_playbooks_model
    ON agent_playbooks (model_id, id DESC);
"""


def ensure_columns(conn: sqlite3.Connection, table: str, columns: dict[str, str]) -> None:
    """Apply additive migrations using schema identifiers supplied by the application."""
    current_columns = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
    for name, definition in columns.items():
        if name not in current_columns:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")


def init_db(db_path: Path, default_ai_base_url: str = "", default_ai_key: str = "", default_ai_model: str = "deepseek-chat") -> None:
    """Create tables and ensure singleton configuration rows exist."""
    now = utc_now_iso()
    with get_connection(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        conn.execute("BEGIN IMMEDIATE")
        ensure_columns(conn, "test_metrics_daily", {
            "superseded": "INTEGER NOT NULL DEFAULT 0",
        })
        ensure_columns(conn, "published_listings", {
            "draft_revision_id": "TEXT REFERENCES listing_draft_revisions(id) ON DELETE RESTRICT",
            "item_id": "TEXT",
            "publication_timezone": "TEXT",
        })
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_publication_item ON published_listings (item_id)"
        )
        ensure_columns(conn, "collection_runs", {
            "observed_at": "TEXT",
            "covered_keywords_json": "TEXT NOT NULL DEFAULT '[]'",
            "coverage_complete": "INTEGER NOT NULL DEFAULT 0",
            "model_snapshot_json": "TEXT NOT NULL DEFAULT '[]'",
            "failed_keywords_json": "TEXT NOT NULL DEFAULT '[]'",
            "replayed_run_id": "INTEGER REFERENCES collection_runs(id)",
        })
        conn.execute(
            """CREATE INDEX IF NOT EXISTS idx_collection_runs_trigger_observed
               ON collection_runs (trigger_type, observed_at DESC)"""
        )
        ensure_columns(conn, "monitored_models", {
            "monitoring_enabled": "INTEGER NOT NULL DEFAULT 0",
        })
        ensure_columns(conn, "product_observations", {
            "price_fen": "INTEGER",
            "description": "TEXT",
            "cover_url": "TEXT",
        })
        conn.execute(
            """
            INSERT INTO listing_draft_revisions (
                id, draft_id, title, description, price_display, selling_points_json, version_label,
                cover_layout_notes, generator_source, compliance_warnings_json, created_at
            )
            SELECT lower(hex(randomblob(16))), d.id, d.title, d.body, d.price_display, d.selling_points_json,
                   d.version_label, d.cover_layout_notes, d.generator_source, d.compliance_warnings_json, d.updated_at
            FROM listing_drafts d
            WHERE NOT EXISTS (SELECT 1 FROM listing_draft_revisions r WHERE r.draft_id = d.id)
            """
        )
        conn.execute(
            """
            INSERT OR IGNORE INTO collection_settings
                (id, enabled, daily_time, timezone, adapter_type, active_fixture, stale_hours, last_scheduled_date, updated_at)
            VALUES (1, 0, '09:00', 'Asia/Shanghai', 'offline_fixture', 'offline_day1.json', 26, NULL, ?)
            """,
            (now,),
        )
        conn.execute(
            """
            INSERT OR IGNORE INTO ai_settings
                (id, base_url, api_key, model_name, temperature, updated_at)
            VALUES (1, ?, ?, ?, 0.6, ?)
            """,
            (default_ai_base_url, default_ai_key, default_ai_model, now),
        )


def json_loads_list(raw: str | None) -> list[str]:
    """Decode a JSON array of strings safely."""
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return [str(item) for item in parsed]
    except json.JSONDecodeError:
        pass
    return []
