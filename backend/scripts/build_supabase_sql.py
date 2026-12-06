"""Writes the two Supabase SQL files from the app's own schema and seed data, so they cannot drift.

  supabase/reset_and_seed.sql   deletes everything in the public schema, recreates it and loads all data
  supabase/add_sample_data.sql  deletes nothing: adds the missing tables and loads data only into empty tables

Run from backend/ with DATABASE_URL set (the documents are copied from the database):
    python scripts/build_supabase_sql.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import db, seed  # noqa: E402
from app.auth import hash_password  # noqa: E402

OUT_DIR = Path(__file__).resolve().parent.parent.parent / "supabase"
NL = chr(10)


def lit(value) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, int):
        return str(value)
    return "'" + str(value).replace("'", "''") + "'"


def values(rows) -> str:
    return ("," + NL).join("  (" + ", ".join(lit(v) for v in row) + ")" for row in rows)


# ---------- the data, as (group, table, columns, rows) blocks ----------

T = seed.T
password_hash = hash_password(seed.DEMO_PASSWORD)


def source_meta(doc, section, page, text) -> str:
    return db.dumps({"sources": [{"n": 1, "document": doc, "section": section, "page": page, "text": text}],
                     "tools": seed.SEARCHED, "drafts": [], "actions": []})


people = [
    ("people", "employees", "id, name, email, department, role, manager_id, is_admin, joined_on, password_hash",
     values((*emp, password_hash) for emp in seed.EMPLOYEES)),
    ("people", "leave_balances", "employee_id, leave_type, entitled, used",
     values((emp[0], leave_type, entitled, seed.USED[emp[0]][leave_type])
            for emp in seed.EMPLOYEES for leave_type, entitled in seed.ENTITLED.items())),
]
activity = [
    ("activity", "leave_requests", "employee_id, leave_type, start_date, end_date, days, reason, status, created_at",
     values((*r, created + T) for *r, created in seed.LEAVE)),
    ("activity", "tickets", "employee_id, category, priority, title, description, status, created_at",
     values((*r, created + T) for *r, created in seed.TICKETS)),
    ("activity", "email_drafts", "employee_id, to_email, subject, body, created_at",
     values((*r, created + T) for *r, created in seed.DRAFTS)),
    ("activity", "tool_logs", "employee_id, tool_name, input, output, status, duration_ms, ts",
     values((e, tool, db.dumps(i), db.dumps(o), status, ms, created + T)
            for e, tool, i, o, status, ms, created in seed.LOGS)),
]
chats = [
    ("chats", "conversations", "id, employee_id, title, created_at",
     values((i, emp, q[:60], created + T) for i, (emp, created, q, *_) in enumerate(seed.CHATS, 1))),
    ("chats", "messages", "conversation_id, role, content, meta, created_at",
     values(row for i, (emp, created, q, a, source) in enumerate(seed.CHATS, 1) for row in (
         (i, "user", q, "{}", created + T), (i, "assistant", a, source_meta(*source), created + T)))),
]


def knowledge() -> list:
    """Documents, their text, chunks with embeddings and original files, copied from the database."""
    if not db.IS_POSTGRES:
        return []
    with db.connect() as conn:
        docs = db.rows(conn.execute("SELECT * FROM documents ORDER BY id"))
        texts = db.rows(conn.execute("SELECT doc_id, content FROM document_text ORDER BY doc_id"))
        chunks = db.rows(conn.execute(
            "SELECT id, doc_id, document, filename, section, page, chunk_index, uploaded_at, text, "
            "embedding::text AS embedding FROM chunks ORDER BY doc_id, chunk_index"))
        files = db.rows(conn.execute("SELECT doc_id, content FROM document_files ORDER BY doc_id"))
    if not docs:
        return []
    cols = ["id", "filename", "title", "file_type", "version", "chunk_count", "status", "error", "uploaded_by", "uploaded_at"]
    chunk_cols = ["id", "doc_id", "document", "filename", "section", "page", "chunk_index", "uploaded_at", "text"]
    return [
        ("docs", "documents", ", ".join(cols), values([d[c] for c in cols] for d in docs)),
        ("docs", "document_text", "doc_id, content", values((t["doc_id"], t["content"]) for t in texts)),
        # each chunk carries its embedding: 384 numbers from the all-MiniLM-L6-v2 model
        ("docs", "chunks", ", ".join(chunk_cols) + ", embedding", ("," + NL).join(
            "  (" + ", ".join(lit(c[k]) for k in chunk_cols) + f", '{c['embedding']}'::extensions.vector)" for c in chunks)),
        ("docs", "document_files", "doc_id, content", ("," + NL).join(
            f"  ({f['doc_id']}, decode('{bytes(f['content']).hex()}', 'hex'))" for f in files)),
    ]


docs = knowledge()
NO_DOCS = "" if docs else "-- Documents are NOT included (generated without a seeded Supabase database). Run `python -m app.seed`." + NL
SEQUENCES = NL.join(f"SELECT setval(pg_get_serial_sequence('{t}', 'id'), (SELECT MAX(id) FROM {t}));"
                    for t in ("employees", "conversations", "documents"))
CHECK = "-- Quick check: one row per table with the number of rows it holds" + NL + (NL + "UNION ALL ").join(
    f"SELECT '{t}' AS table_name, COUNT(*) AS rows FROM {t}" for t in
    ("employees", "leave_balances", "leave_requests", "tickets", "email_drafts", "conversations", "messages",
     "tool_logs", "documents", "chunks")) + ";" + NL


def plain(blocks) -> str:
    return NL.join(f"INSERT INTO {table} ({cols}) VALUES{NL}{rows};{NL}" for _, table, cols, rows in blocks)


def only_if_empty(blocks) -> str:
    """The same inserts, each skipped unless its group's tables were empty when the script started."""
    return NL.join(f"INSERT INTO {table} ({cols}){NL}SELECT * FROM (VALUES{NL}{rows}{NL}) AS new_rows"
                   f"{NL}WHERE (SELECT {group} FROM _load);{NL}" for group, table, cols, rows in blocks)


reset = f"""-- AI Knowledge Assistant: reset and seed (Supabase / Postgres)
-- Generated by backend/scripts/build_supabase_sql.py. Do not edit by hand.
--
-- WARNING: this DELETES THE WHOLE public SCHEMA of the project: every table, view and function
-- in it and all their data, whichever app they belong to. It cannot be undone.
-- To add data without deleting anything, use add_sample_data.sql instead.
-- Supabase's own schemas (auth, storage) are not touched.
--
-- Run the whole file once in Supabase: SQL Editor -> New query -> paste -> Run.
-- It contains everything: employees, balances, requests, tickets, drafts, chats, activity log and the
-- policy documents with their search data. Nothing else needs to be run afterwards.
-- Every seeded employee signs in with the password: {seed.DEMO_PASSWORD}

BEGIN;

-- 1. Delete EVERYTHING in the public schema: every table, view, function, type and all their data
DROP SCHEMA IF EXISTS public CASCADE;
CREATE SCHEMA public;
GRANT USAGE ON SCHEMA public TO postgres, anon, authenticated, service_role;
GRANT ALL ON SCHEMA public TO postgres, service_role;
COMMENT ON SCHEMA public IS 'standard public schema';

-- 2. Create this app's tables
{db.postgres_schema()}
-- 3. Employees (logins) and leave balances
{plain(people)}
-- 4. Sample activity for every employee, so My requests and the Admin view have data
{plain(activity)}
-- 5. Sample chats
{plain(chats)}
-- 6. The knowledge base: the policy documents the assistant answers from
{NO_DOCS}{plain(docs)}
-- new rows added later continue after the loaded ids
{SEQUENCES}

COMMIT;

{CHECK}"""

add = f"""-- AI Knowledge Assistant: add sample data (Supabase / Postgres)
-- Generated by backend/scripts/build_supabase_sql.py. Do not edit by hand.
--
-- SAFE TO RUN ON AN EXISTING PROJECT: this file deletes nothing and changes no existing row.
--   * It creates any of the app's tables that are missing (existing tables are left as they are).
--   * It loads each kind of data only if its tables are still empty:
--       employees + leave balances | leave requests, tickets, drafts, activity log | chats | documents
--     A kind that already has rows is skipped completely, so running the file twice adds nothing.
--
-- Run the whole file in Supabase: SQL Editor -> New query -> paste -> Run.

BEGIN;

-- 1. Create whatever is missing
{db.postgres_schema()}
-- 2. Note which kinds of data are still empty (read once, before anything is added)
CREATE TEMP TABLE _load ON COMMIT DROP AS SELECT
  NOT EXISTS (SELECT 1 FROM employees) AS people,
  NOT EXISTS (SELECT 1 FROM leave_requests) AND NOT EXISTS (SELECT 1 FROM tickets)
    AND NOT EXISTS (SELECT 1 FROM email_drafts) AND NOT EXISTS (SELECT 1 FROM tool_logs) AS activity,
  NOT EXISTS (SELECT 1 FROM conversations) AS chats,
  NOT EXISTS (SELECT 1 FROM documents) AS docs;

-- 3. Employees (logins, password {seed.DEMO_PASSWORD}) and leave balances
{only_if_empty(people)}
-- 4. Sample leave requests, tickets, email drafts and activity log
{only_if_empty(activity)}
-- 5. Sample chats
{only_if_empty(chats)}
-- 6. The policy documents with their text, search data and original files
{NO_DOCS}{only_if_empty(docs)}
-- new rows added later continue after the loaded ids
{SEQUENCES}

-- What this run added (true) or skipped because data was already there (false)
SELECT people AS added_employees, activity AS added_requests_and_logs, chats AS added_chats, docs AS added_documents FROM _load;

COMMIT;

{CHECK}"""

OUT_DIR.mkdir(exist_ok=True)
for name, text in (("reset_and_seed.sql", reset), ("add_sample_data.sql", add)):
    (OUT_DIR / name).write_bytes(text.encode("utf-8"))
    print(f"wrote {OUT_DIR / name} ({len(text.splitlines())} lines)")
