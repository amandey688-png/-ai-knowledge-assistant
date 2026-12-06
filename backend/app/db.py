"""Database access (Supabase Postgres or local SQLite). One short-lived connection per unit of work; every query is parameterised."""
import atexit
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
-- The readable text of each document, shown to employees on the Documents page.
CREATE TABLE IF NOT EXISTS document_text (
    doc_id  INTEGER PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
    content TEXT NOT NULL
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


TABLES = ["employees", "leave_balances", "leave_requests", "tickets", "email_drafts", "documents", "document_text",
          "conversations", "messages", "pending_actions", "tool_logs"]

IS_POSTGRES = bool(config.DATABASE_URL)

# Postgres only: the knowledge base itself (pgvector). On SQLite the chunks live in local Chroma.
KNOWLEDGE_TABLES = ["chunks", "document_files"]
KNOWLEDGE_SCHEMA = """
CREATE SCHEMA IF NOT EXISTS extensions;
CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA extensions;
-- One row per chunk of a document, with its embedding (all-MiniLM-L6-v2, 384 dimensions).
-- ponytail: no vector index; an exact scan is fast up to tens of thousands of chunks. Add HNSW beyond that.
CREATE TABLE IF NOT EXISTS chunks (
    id          TEXT PRIMARY KEY,
    doc_id      INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    document    TEXT NOT NULL,
    filename    TEXT NOT NULL,
    section     TEXT NOT NULL,
    page        INTEGER NOT NULL DEFAULT 0,
    chunk_index INTEGER NOT NULL,
    uploaded_at TEXT NOT NULL,
    text        TEXT NOT NULL,
    embedding   extensions.vector(384) NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chunks_doc ON chunks(doc_id);
-- The original uploaded file, so the knowledge base can be rebuilt from the database alone.
CREATE TABLE IF NOT EXISTS document_files (
    doc_id  INTEGER PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
    content BYTEA NOT NULL
);
"""


def postgres_schema() -> str:
    """The same schema for Postgres / Supabase.

    Row Level Security is switched on with no policies, so Supabase's public REST API cannot
    read these tables. The backend connects as the database owner, which bypasses RLS.
    """
    ddl = SCHEMA.replace("INTEGER PRIMARY KEY", "INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY")
    return ddl + KNOWLEDGE_SCHEMA + "".join(
        f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY;\n" for t in TABLES + KNOWLEDGE_TABLES)


class _PostgresConnection:
    """Lets the app use one SQL style for both databases: '?' placeholders and conn.execute()."""

    def __init__(self, conn):
        self._conn = conn

    def execute(self, sql: str, params=()):
        return self._conn.execute(sql.replace("?", "%s"), params or None)

    def executescript(self, sql: str):
        self._conn.execute(sql)

    def commit(self):
        self._conn.commit()


_pool = None


def _postgres_pool():
    global _pool
    if _pool is None:
        from psycopg.rows import dict_row
        from psycopg_pool import ConnectionPool
        # prepare_threshold=None: Supabase's connection pooler does not support prepared statements
        _pool = ConnectionPool(config.DATABASE_URL, min_size=4, max_size=8, open=True,
                               kwargs={"row_factory": dict_row, "prepare_threshold": None})
        atexit.register(_pool.close)
    return _pool


@contextmanager
def connect(read_only: bool = False):
    """Yields a connection inside a transaction: commit on success, rollback on any error.

    read_only=True is for code that only runs SELECTs. On Postgres it skips the transaction, which saves the
    BEGIN and COMMIT round trips: one trip to a distant database instead of three.
    """
    if IS_POSTGRES:
        with _postgres_pool().connection() as conn:  # commits or rolls back, then returns to the pool
            conn.autocommit = read_only
            try:
                yield _PostgresConnection(conn)
            finally:
                if read_only:
                    conn.autocommit = False
        return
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
        if IS_POSTGRES:
            conn.executescript(postgres_schema())
        else:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(SCHEMA)


def insert(conn, sql: str, params) -> int:
    """Runs an INSERT and returns the new row's id (same SQL on SQLite and Postgres)."""
    return conn.execute(sql + " RETURNING id", params).fetchone()["id"]


def lock_employee(conn, employee_id: int) -> None:
    """Makes this transaction wait for any other write by the same employee to finish."""
    if IS_POSTGRES:
        conn.execute("SELECT id FROM employees WHERE id = ? FOR UPDATE", (employee_id,))
    else:
        conn.execute("BEGIN IMMEDIATE")


def rows(cursor) -> list[dict]:
    return [dict(r) for r in cursor.fetchall()]


def dumps(value) -> str:
    return json.dumps(value, default=str, ensure_ascii=False)
