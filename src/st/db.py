"""Database module for SurfaceTrace-IN.

Owned by Shreyash.
Uses SQLite in WAL mode with plain SQL. All timestamps stored in UTC ISO format.
"""
from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

# Default path to database file
DEFAULT_DATA_DIR = Path(__file__).resolve().parents[2] / "data"
DEFAULT_DB_PATH = DEFAULT_DATA_DIR / "st.db"


def get_db_path() -> Path:
    """Resolve database path from environment or default."""
    custom = os.environ.get("DATABASE_PATH")
    if custom:
        return Path(custom)
    data_dir = os.environ.get("DATA_DIR")
    if data_dir:
        return Path(data_dir) / "st.db"
    return DEFAULT_DB_PATH


def get_conn(db_path: Path | str | None = None) -> sqlite3.Connection:
    """Return a connection to the SQLite database in WAL mode.

    Sets row_factory to sqlite3.Row and turns on foreign keys.
    """
    path = Path(db_path) if db_path else get_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: Path | str | None = None) -> None:
    """Initialize the database schema."""
    conn = get_conn(db_path)
    with conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS documents (
              id INTEGER PRIMARY KEY,
              url TEXT UNIQUE NOT NULL,
              title TEXT,
              source TEXT NOT NULL,         -- 'seed' | 'web_search' | 'ahmia' | 'github' | 'rss'
              query TEXT,
              text TEXT,                    -- cleaned page text, max 20000 chars
              status TEXT NOT NULL DEFAULT 'new',  -- new | fetched | done | failed | blocked
              error TEXT,
              fetched_at TEXT,              -- UTC ISO
              origin TEXT NOT NULL DEFAULT 'live', -- 'demo' | 'live'
              discovered_at TEXT            -- UTC ISO (used for 24h live TTL)
            );

            CREATE TABLE IF NOT EXISTS onion_mentions (
              id INTEGER PRIMARY KEY,
              onion TEXT NOT NULL,          -- lowercase, ends with .onion, passed v3 checksum
              doc_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
              context TEXT NOT NULL,        -- max 300 chars
              UNIQUE (onion, doc_id)
            );

            CREATE TABLE IF NOT EXISTS leads (
              onion TEXT PRIMARY KEY,
              score INTEGER NOT NULL DEFAULT 0,          -- 0..100
              band TEXT NOT NULL DEFAULT 'low',          -- low | medium | high
              doc_count INTEGER NOT NULL DEFAULT 0,
              source_count INTEGER NOT NULL DEFAULT 0,
              review_status TEXT NOT NULL DEFAULT 'new', -- new | relevant | irrelevant | escalate
              reviewer TEXT,
              note TEXT,
              updated_at TEXT,
              operational_status TEXT NOT NULL DEFAULT 'active', -- active | taken_down | seized
              origin TEXT NOT NULL DEFAULT 'live', -- 'demo' | 'live'
              discovered_at TEXT            -- UTC ISO (used for 24h live TTL)
            );

            CREATE TABLE IF NOT EXISTS runs (
              id INTEGER PRIMARY KEY,
              stage TEXT NOT NULL,          -- collect | fetch | extract | score
              started_at TEXT NOT NULL,
              finished_at TEXT,
              items INTEGER DEFAULT 0,
              error TEXT
            );

            CREATE TABLE IF NOT EXISTS lead_status_history (
              id INTEGER PRIMARY KEY,
              run_id INTEGER NOT NULL,
              onion TEXT NOT NULL REFERENCES leads(onion) ON DELETE CASCADE,
              operational_status TEXT NOT NULL DEFAULT 'active',
              recorded_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS app_meta (
              key TEXT PRIMARY KEY,
              value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS volatility_telemetry (
              id INTEGER PRIMARY KEY,
              run_id INTEGER UNIQUE NOT NULL,
              recorded_at TEXT NOT NULL,
              total_leads INTEGER NOT NULL DEFAULT 0,
              active_count INTEGER NOT NULL DEFAULT 0,
              taken_down_count INTEGER NOT NULL DEFAULT 0,
              seized_count INTEGER NOT NULL DEFAULT 0,
              high_total INTEGER NOT NULL DEFAULT 0,
              high_active INTEGER NOT NULL DEFAULT 0,
              medium_total INTEGER NOT NULL DEFAULT 0,
              medium_active INTEGER NOT NULL DEFAULT 0,
              low_total INTEGER NOT NULL DEFAULT 0,
              low_active INTEGER NOT NULL DEFAULT 0,
              purged_live_count INTEGER NOT NULL DEFAULT 0,
              live_total INTEGER NOT NULL DEFAULT 0,
              live_active INTEGER NOT NULL DEFAULT 0,
              live_taken_down INTEGER NOT NULL DEFAULT 0,
              live_seized INTEGER NOT NULL DEFAULT 0
            );

            CREATE INDEX IF NOT EXISTS idx_documents_status ON documents(status);
            CREATE INDEX IF NOT EXISTS idx_mentions_onion ON onion_mentions(onion);
            CREATE INDEX IF NOT EXISTS idx_leads_score ON leads(score DESC);
            CREATE INDEX IF NOT EXISTS idx_history_run ON lead_status_history(run_id);
            CREATE INDEX IF NOT EXISTS idx_history_onion ON lead_status_history(onion);
            CREATE INDEX IF NOT EXISTS idx_history_recorded_at ON lead_status_history(recorded_at);
            """
        )
        try:
            cur = conn.cursor()
            cur.execute("PRAGMA table_info(leads)")
            lead_cols = [r[1] for r in cur.fetchall()]
            if lead_cols and "operational_status" not in lead_cols:
                conn.execute(
                    "ALTER TABLE leads ADD COLUMN operational_status TEXT NOT NULL DEFAULT 'active'"
                )
            if lead_cols and "origin" not in lead_cols:
                conn.execute(
                    "ALTER TABLE leads ADD COLUMN origin TEXT NOT NULL DEFAULT 'live'"
                )
                # Classify existing synthetic benchmark leads cleanly as 'demo'
                conn.execute(
                    """
                    UPDATE leads
                    SET origin = 'demo'
                    WHERE note LIKE 'Verified terrorism nexus in India%'
                       OR note LIKE 'Extremist radicalization context%'
                       OR note LIKE 'Generic forum with weak relevance%'
                       OR note LIKE 'Irrelevant surface chatter%'
                       OR note LIKE 'Rule 4 Protocol: Context indicated%'
                       OR onion IN (
                           SELECT DISTINCT om.onion
                           FROM onion_mentions om
                           JOIN documents d ON om.doc_id = d.id
                           WHERE d.url LIKE '%?ref=doc_%'
                              OR d.url LIKE 'https://security-intel-portal.net/%'
                              OR d.url LIKE 'https://github.com/threat-research-group/%'
                              OR d.url LIKE 'https://cyber-bulletin-india.org/%'
                       )
                    """
                )
            if lead_cols and "discovered_at" not in lead_cols:
                conn.execute("ALTER TABLE leads ADD COLUMN discovered_at TEXT")
                conn.execute(
                    "UPDATE leads SET discovered_at = COALESCE(updated_at, ?) WHERE discovered_at IS NULL",
                    (datetime.now(timezone.utc).isoformat(),),
                )

            cur.execute("PRAGMA table_info(documents)")
            doc_cols = [r[1] for r in cur.fetchall()]
            if doc_cols and "origin" not in doc_cols:
                conn.execute(
                    "ALTER TABLE documents ADD COLUMN origin TEXT NOT NULL DEFAULT 'live'"
                )
                conn.execute(
                    """
                    UPDATE documents
                    SET origin = 'demo'
                    WHERE url LIKE '%?ref=doc_%'
                       OR url LIKE 'https://security-intel-portal.net/%'
                       OR url LIKE 'https://ahmia.fi/search/?q=india+extremism&p=%'
                       OR url LIKE 'https://github.com/threat-research-group/%'
                       OR url LIKE 'https://cyber-bulletin-india.org/%'
                    """
                )
            if doc_cols and "discovered_at" not in doc_cols:
                conn.execute("ALTER TABLE documents ADD COLUMN discovered_at TEXT")
                conn.execute(
                    "UPDATE documents SET discovered_at = COALESCE(fetched_at, ?) WHERE discovered_at IS NULL",
                    (datetime.now(timezone.utc).isoformat(),),
                )

            cur.execute("PRAGMA table_info(volatility_telemetry)")
            tel_cols = [r[1] for r in cur.fetchall()]
            if tel_cols:
                if "live_total" not in tel_cols:
                    conn.execute("ALTER TABLE volatility_telemetry ADD COLUMN live_total INTEGER NOT NULL DEFAULT 0")
                if "live_active" not in tel_cols:
                    conn.execute("ALTER TABLE volatility_telemetry ADD COLUMN live_active INTEGER NOT NULL DEFAULT 0")
                if "live_taken_down" not in tel_cols:
                    conn.execute("ALTER TABLE volatility_telemetry ADD COLUMN live_taken_down INTEGER NOT NULL DEFAULT 0")
                if "live_seized" not in tel_cols:
                    conn.execute("ALTER TABLE volatility_telemetry ADD COLUMN live_seized INTEGER NOT NULL DEFAULT 0")
        except Exception:
            pass
    conn.close()


def save_hits(hits: list[dict], db_path: Path | str | None = None) -> int:
    """Save collector search hits into documents table.

    hit = {"url": str, "title": str | None, "source": str, "query": str | None}
    Ignores duplicate URLs. Returns the number of newly inserted rows.
    """
    if not hits:
        return 0

    now_utc = datetime.now(timezone.utc).isoformat()
    conn = get_conn(db_path)
    inserted = 0
    with conn:
        for hit in hits:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO documents (url, title, source, query, status, origin, discovered_at)
                VALUES (?, ?, ?, ?, 'new', ?, ?)
                """,
                (
                    hit.get("url"),
                    hit.get("title"),
                    hit.get("source", "unknown"),
                    hit.get("query"),
                    hit.get("origin", "live"),
                    now_utc,
                ),
            )
            if cur.rowcount > 0:
                inserted += 1
    conn.close()
    return inserted


def log_run(
    stage: str,
    items: int,
    error: str | None = None,
    started_at: str | None = None,
    db_path: Path | str | None = None,
) -> None:
    """Record a pipeline stage execution in the runs table."""
    now_utc = datetime.now(timezone.utc).isoformat()
    start_time = started_at or now_utc

    conn = get_conn(db_path)
    with conn:
        conn.execute(
            """
            INSERT INTO runs (stage, started_at, finished_at, items, error)
            VALUES (?, ?, ?, ?, ?)
            """,
            (stage, start_time, now_utc, items, error),
        )
    conn.close()

