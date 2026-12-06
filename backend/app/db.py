"""SQLite access. One short-lived connection per unit of work; every query is parameterised."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS employees (
    id            INTEGER PRIMARY KEY,
    name          TEXT NOT NULL,
    email         TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    department    TEXT NOT NULL CHECK (department IN ('HR','IT','Operations')),
    role          TEXT NOT NULL,
    manager_id    INTEGER REFERENCES employees(id),
    is_admin      INTEGER NOT NULL DEFAULT 0,
    joined_on     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS leave_balances (
    employee_id INTEGER NOT NULL REFERENCES employees(id),
    leave_type  TEXT NOT NULL CHECK (leave_type IN ('casual','sick','earned')),
    entitled    INTEGER NOT NULL CHECK (entitled >= 0),
    used        INTEGER NOT NULL DEFAULT 0 CHECK (used >= 0),
    PRIMARY KEY (employee_id, leave_type)
);
CREATE TABLE IF NOT EXISTS leave_requests (
    id          INTEGER PRIMARY KEY,
    employee_id INTEGER NOT NULL REFERENCES employees(id),
    leave_type  TEXT NOT NULL CHECK (leave_type IN ('casual','sick','earned')),
    start_date  TEXT NOT NULL,
    end_date    TEXT NOT NULL,
    days        INTEGER NOT NULL CHECK (days > 0),
    reason      TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending','approved','rejected','cancelled')),
    created_at  TEXT NOT NULL,
    CHECK (end_date >= start_date)
);
CREATE TABLE IF NOT EXISTS tickets (
    id          INTEGER PRIMARY KEY,
    employee_id INTEGER NOT NULL REFERENCES employees(id),
    category    TEXT NOT NULL CHECK (category IN ('IT','HR','Operations')),
    priority    TEXT NOT NULL CHECK (priority IN ('low','medium','high')),
    title       TEXT NOT NULL,
    description TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','in_progress','closed')),
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS email_drafts (
    id          INTEGER PRIMARY KEY,
    employee_id INTEGER NOT NULL REFERENCES employees(id),
    to_email    TEXT NOT NULL,
    subject     TEXT NOT NULL,
    body        TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS documents (
    id          INTEGER PRIMARY KEY,
    filename    TEXT NOT NULL UNIQUE,
    title       TEXT NOT NULL,
    file_type   TEXT NOT NULL,
    version     INTEGER NOT NULL DEFAULT 1,
    chunk_count INTEGER NOT NULL DEFAULT 0,
    status      TEXT NOT NULL CHECK (status IN ('indexed','failed')),
    error       TEXT,
    uploaded_by INTEGER REFERENCES employees(id),
    uploaded_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS conversations (
    id          INTEGER PRIMARY KEY,
    employee_id INTEGER NOT NULL REFERENCES employees(id),
    title       TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id              INTEGER PRIMARY KEY,
    conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role            TEXT NOT NULL CHECK (role IN ('user','assistant','event')),
    content         TEXT NOT NULL,
    meta            TEXT NOT NULL DEFAULT '{}',
    created_at      TEXT NOT NULL
);
-- A write the agent has proposed. Nothing reaches leave_requests / tickets until it is confirmed.
CREATE TABLE IF NOT EXISTS pending_actions (
    id              INTEGER PRIMARY KEY,
    employee_id     INTEGER NOT NULL REFERENCES employees(id),
    conversation_id INTEGER REFERENCES conversations(id) ON DELETE SET NULL,
    tool_name       TEXT NOT NULL,
    payload         TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending','confirmed','cancelled','failed')),
    result          TEXT,
    created_at      TEXT NOT NULL,
    resolved_at     TEXT
);
CREATE TABLE IF NOT EXISTS tool_logs (
    id              INTEGER PRIMARY KEY,
    ts              TEXT NOT NULL,
    employee_id     INTEGER REFERENCES employees(id),
    conversation_id INTEGER,
    tool_name       TEXT NOT NULL,
    input           TEXT NOT NULL,
    output          TEXT NOT NULL,
    status          TEXT NOT NULL,
    duration_ms     INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conversation_id, id);
CREATE INDEX IF NOT EXISTS idx_leave_emp ON leave_requests(employee_id);
CREATE INDEX IF NOT EXISTS idx_tickets_emp ON tickets(employee_id);
CREATE INDEX IF NOT EXISTS idx_logs_ts ON tool_logs(id DESC);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def connect():
    """Yields a connection inside a transaction: commit on success, rollback on any error."""
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with connect() as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)


def rows(cursor) -> list[dict]:
    return [dict(r) for r in cursor.fetchall()]


def dumps(value) -> str:
    return json.dumps(value, default=str, ensure_ascii=False)
