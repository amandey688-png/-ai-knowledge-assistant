"""Shared test setup. Tests use a throw-away data directory, never backend/data."""
import copy
import json
import os
import tempfile
from datetime import date
from types import SimpleNamespace as NS

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="kb-assistant-test-")
os.environ["SECRET_KEY"] = "test-secret-key"
os.environ["DATABASE_URL"] = ""  # tests always use SQLite, never the real Supabase database

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import agent, auth, db, main, seed, tools  # noqa: E402

TODAY = date(2026, 12, 7)  # a Monday; frozen so date rules are deterministic
ANITA, RAHUL, PRIYA, ARJUN, SNEHA, KARAN = 1, 2, 3, 4, 5, 6  # Anita is the admin


@pytest.fixture(scope="session", autouse=True)
def seeded():
    seed.seed_employees()
    seed.seed_documents()  # real embeddings: retrieval tests check real retrieval quality


@pytest.fixture(autouse=True)
def clean_state(monkeypatch):
    monkeypatch.setattr(tools, "today", lambda: TODAY)
    with db.connect() as conn:
        for table in ("messages", "pending_actions", "conversations", "tool_logs",
                      "email_drafts", "leave_requests", "tickets"):
            conn.execute(f"DELETE FROM {table}")
        for emp_id, used in seed.USED.items():
            for leave_type, days in used.items():
                conn.execute("UPDATE leave_balances SET used = ? WHERE employee_id = ? AND leave_type = ?",
                             (days, emp_id, leave_type))


@pytest.fixture
def client():
    with TestClient(main.app, raise_server_exceptions=False) as c:
        yield c


def headers(employee_id: int) -> dict:
    return {"Authorization": f"Bearer {auth.make_token(employee_id)}"}


def user(employee_id: int) -> dict:
    with db.connect() as conn:
        return dict(conn.execute("SELECT * FROM employees WHERE id = ?", (employee_id,)).fetchone())


def count(table: str, where: str = "1=1", params: tuple = ()) -> int:
    with db.connect() as conn:
        return conn.execute(f"SELECT COUNT(*) AS n FROM {table} WHERE {where}", params).fetchone()["n"]


# ---------- a scripted stand-in for Claude ----------

def say(text: str):
    return NS(type="text", text=text)


def call(name: str, tool_input: dict, call_id: str | None = None):
    return NS(type="tool_use", name=name, input=tool_input, id=call_id or f"call_{name}")


@pytest.fixture
def llm(monkeypatch):
    """llm([blocks], [blocks], ...) scripts Claude's replies; returns the list of requests it received."""
    def script(*replies, stop_reason=None):
        seen, queue = [], list(replies)

        def fake_stream(system, messages):
            seen.append({"system": system, "messages": copy.deepcopy(messages)})
            blocks = queue.pop(0) if len(queue) > 1 else queue[0]
            for block in blocks:
                if block.type == "text":
                    yield "text", block.text
            has_call = any(b.type == "tool_use" for b in blocks)
            yield "final", NS(content=blocks, stop_reason=stop_reason or ("tool_use" if has_call else "end_turn"))

        monkeypatch.setattr(agent, "stream_llm", fake_stream)
        return seen
    return script


def chat(client, employee_id: int, message: str, conversation_id: int | None = None) -> list[dict]:
    """Sends a chat message and returns the parsed stream events."""
    resp = client.post("/api/chat", json={"message": message, "conversation_id": conversation_id},
                       headers=headers(employee_id))
    assert resp.status_code == 200, resp.text
    return [json.loads(line[6:]) for line in resp.text.splitlines() if line.startswith("data: ")]


def done(events: list[dict]) -> dict:
    return next(e for e in events if e["type"] == "done")
