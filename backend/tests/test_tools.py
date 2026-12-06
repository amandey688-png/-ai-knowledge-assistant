"""The tool layer: validation, business rules, database-backed numbers and logging."""
from datetime import date

import pytest

from app import db, tools
from conftest import PRIYA, RAHUL, SNEHA, count, user


def run(employee_id, name, tool_input):
    ctx = tools.TurnContext()
    result, status = tools.run_tool(user(employee_id), name, tool_input, ctx)
    return result, status, ctx


LEAVE = {"leave_type": "casual", "start_date": "2026-12-10", "end_date": "2026-12-11", "reason": "Family event"}
TICKET = {"category": "IT", "priority": "medium", "title": "Laptop not charging",
          "description": "The charger light does not come on."}


# ---------- numbers come from the database ----------

def test_leave_balance_matches_the_database():
    result, status, _ = run(PRIYA, "get_leave_balance", {})
    assert status == "ok"
    casual = next(b for b in result["balances"] if b["leave_type"] == "casual")
    assert casual == {"leave_type": "casual", "entitled": 12, "used": 3, "pending": 0, "available": 9}
    assert result["total_available"] == 27, "the total is computed by the tool, not by the model"


def test_leave_balance_for_one_type():
    result, _, _ = run(PRIYA, "get_leave_balance", {"leave_type": "sick"})
    assert [b["leave_type"] for b in result["balances"]] == ["sick"]
    assert result["balances"][0]["available"] == 6


def test_pending_requests_reduce_the_available_balance():
    with db.connect() as conn:
        conn.execute("INSERT INTO leave_requests (employee_id, leave_type, start_date, end_date, days, reason, created_at) "
                     "VALUES (?,?,?,?,?,?,?)", (PRIYA, "casual", "2026-12-14", "2026-12-15", 2, "x", db.now()))
    result, _, _ = run(PRIYA, "get_leave_balance", {"leave_type": "casual"})
    assert result["balances"][0]["pending"] == 2 and result["balances"][0]["available"] == 7


def test_profile_includes_the_manager():
    result, _, _ = run(PRIYA, "get_employee_profile", {})
    assert result["department"] == "Operations" and result["manager"]["name"] == "Rahul Mehta"
    assert "password_hash" not in result


@pytest.mark.parametrize("start,end,days", [
    ("2026-12-10", "2026-12-11", 2),   # Thu-Fri
    ("2026-12-11", "2026-12-14", 2),   # Fri-Mon, weekend skipped
    ("2026-12-07", "2026-12-13", 5),   # a full week
    ("2026-12-12", "2026-12-13", 0),   # Sat-Sun
])
def test_working_days(start, end, days):
    assert tools.working_days(date.fromisoformat(start), date.fromisoformat(end)) == days


# ---------- write tools only propose ----------

def test_leave_request_is_proposed_not_created():
    result, status, ctx = run(PRIYA, "create_leave_request", LEAVE)
    assert status == "pending_confirmation" and result["status"] == "awaiting_user_confirmation"
    assert result["details"]["days"] == 2 and ctx.actions == [result["action_id"]]
    assert count("leave_requests") == 0 and count("pending_actions", "status = 'pending'") == 1


def test_ticket_is_proposed_not_created():
    _, status, _ = run(PRIYA, "create_ticket", TICKET)
    assert status == "pending_confirmation" and count("tickets") == 0


# ---------- validation ----------

@pytest.mark.parametrize("change,status,message", [
    ({"start_date": "2026-12-01", "end_date": "2026-12-02"}, "error", "past"),
    ({"start_date": "2026-12-11", "end_date": "2026-12-10"}, "invalid_input", "end_date must be on or after"),
    ({"start_date": "2026-12-12", "end_date": "2026-12-13"}, "error", "weekend"),
    ({"start_date": "2026-12-08", "end_date": "2026-12-24"}, "error", "Not enough casual leave"),
    ({"start_date": "2026-12-08", "end_date": "2027-02-15", "leave_type": "earned"}, "error", "more than 30"),
    ({"leave_type": "vacation"}, "invalid_input", "leave_type"),
    ({"start_date": "10 December"}, "invalid_input", "start_date"),
    ({"start_date": "2026-02-30"}, "invalid_input", "start_date"),
    ({"reason": ""}, "invalid_input", "reason"),
    ({"reason": "x" * 301}, "invalid_input", "reason"),
])
def test_invalid_leave_requests_are_rejected(change, status, message):
    result, got, _ = run(PRIYA, "create_leave_request", {**LEAVE, **change})
    assert got == status and message in result["error"]
    assert count("pending_actions") == 0 and count("leave_requests") == 0


def test_missing_fields_are_rejected():
    result, status, _ = run(PRIYA, "create_leave_request", {"leave_type": "casual"})
    assert status == "invalid_input" and "start_date" in result["error"]


def test_overlapping_leave_is_rejected():
    with db.connect() as conn:
        conn.execute("INSERT INTO leave_requests (employee_id, leave_type, start_date, end_date, days, reason, created_at) "
                     "VALUES (?,?,?,?,?,?,?)", (PRIYA, "sick", "2026-12-11", "2026-12-11", 1, "x", db.now()))
    result, status, _ = run(PRIYA, "create_leave_request", LEAVE)
    assert status == "error" and "overlap" in result["error"]


def test_insufficient_balance_uses_the_real_balance():
    # Sneha has used 11 of 12 casual days, so 2 days must fail and 1 day must pass
    result, status, _ = run(SNEHA, "create_leave_request", LEAVE)
    assert status == "error" and "1 available" in result["error"]
    _, status, _ = run(SNEHA, "create_leave_request", {**LEAVE, "end_date": "2026-12-10"})
    assert status == "pending_confirmation"


@pytest.mark.parametrize("change,field", [
    ({"category": "Finance"}, "category"),
    ({"priority": "urgent"}, "priority"),
    ({"title": "ab"}, "title"),
    ({"description": ""}, "description"),
    ({"description": "x" * 1001}, "description"),
    ({"category": None}, "category"),
])
def test_invalid_tickets_are_rejected(change, field):
    result, status, _ = run(PRIYA, "create_ticket", {**TICKET, **change})
    assert status == "invalid_input" and field in result["error"] and count("pending_actions") == 0


@pytest.mark.parametrize("tool_input", [None, "DROP TABLE employees", ["a"], 42])
def test_non_object_input_is_rejected(tool_input):
    _, status, _ = run(PRIYA, "create_ticket", tool_input)
    assert status == "invalid_input"


def test_unknown_tool_is_rejected():
    result, status, _ = run(PRIYA, "run_sql", {"query": "SELECT * FROM employees"})
    assert status == "rejected" and "Unknown tool" in result["error"]


def test_search_query_must_be_reasonable():
    assert run(PRIYA, "search_knowledge_base", {"query": ""})[1] == "invalid_input"
    assert run(PRIYA, "search_knowledge_base", {"query": "x" * 501})[1] == "invalid_input"


# ---------- other tools ----------

def test_search_returns_numbered_sources_and_marks_them_untrusted():
    result, status, ctx = run(PRIYA, "search_knowledge_base", {"query": "casual leave days per year"})
    assert status == "ok" and result["results"][0]["source"] == 1
    assert "untrusted" in result["note"]
    assert [s["n"] for s in ctx.sources] == list(range(1, len(ctx.sources) + 1))


def test_repeated_search_reuses_source_numbers():
    ctx = tools.TurnContext()
    for _ in range(2):
        tools.run_tool(user(PRIYA), "search_knowledge_base", {"query": "casual leave days per year"}, ctx)
    assert len(ctx.sources) <= 4


def test_search_with_no_match_says_so():
    result, status, ctx = run(PRIYA, "search_knowledge_base", {"query": "weather in Paris"})
    assert status == "ok" and result["results"] == [] and "do not guess" in result["note"] and ctx.sources == []


def test_draft_email_to_manager_resolves_the_address_and_does_not_send():
    result, status, ctx = run(PRIYA, "draft_email", {"to": "manager", "subject": "Laptop", "body": "Hi Rahul"})
    assert status == "ok" and result["draft"]["to"] == "rahul.mehta@meridianworks.example"
    assert "NOT been sent" in result["note"] and len(ctx.drafts) == 1
    assert count("email_drafts", "employee_id = ?", (PRIYA,)) == 1


def test_draft_email_rejects_a_bad_address():
    result, status, _ = run(PRIYA, "draft_email", {"to": "not-an-email", "subject": "s", "body": "b"})
    assert status == "error" and "valid email" in result["error"]


def test_list_my_requests_is_scoped_to_the_caller():
    with db.connect() as conn:
        conn.execute("INSERT INTO tickets (employee_id, category, priority, title, description, created_at) "
                     "VALUES (?,?,?,?,?,?)", (RAHUL, "HR", "low", "Rahul's ticket", "private", db.now()))
        conn.execute("INSERT INTO tickets (employee_id, category, priority, title, description, created_at) "
                     "VALUES (?,?,?,?,?,?)", (PRIYA, "IT", "low", "Priya's ticket", "mine", db.now()))
    result, _, _ = run(PRIYA, "list_my_requests", {})
    assert [t["title"] for t in result["tickets"]] == ["Priya's ticket"] and result["open_ticket_count"] == 1


# ---------- logging and failure handling ----------

def test_every_call_is_logged_with_input_output_and_status():
    run(PRIYA, "get_leave_balance", {})
    run(PRIYA, "create_ticket", {**TICKET, "priority": "urgent"})
    run(PRIYA, "no_such_tool", {})
    with db.connect() as conn:
        logs = db.rows(conn.execute("SELECT * FROM tool_logs ORDER BY id"))
    assert [(log["tool_name"], log["status"]) for log in logs] == [
        ("get_leave_balance", "ok"), ("create_ticket", "invalid_input"), ("no_such_tool", "rejected")]
    assert all(log["employee_id"] == PRIYA and log["ts"] and log["input"] and log["output"] for log in logs)


def test_a_crashing_tool_reports_an_error_and_does_not_invent_data(monkeypatch):
    def boom(*_):
        raise RuntimeError("database is locked")
    monkeypatch.setitem(tools.TOOLS, "get_leave_balance", (tools.LeaveBalanceInput, boom, "x"))
    result, status, _ = run(PRIYA, "get_leave_balance", {})
    assert status == "error" and "balances" not in result
    assert "database is locked" not in result["error"], "internal details must not leak"


def test_vector_store_failure_is_reported(monkeypatch):
    monkeypatch.setattr(tools.rag, "search", lambda q: (_ for _ in ()).throw(RuntimeError("chroma down")))
    result, status, _ = run(PRIYA, "search_knowledge_base", {"query": "casual leave"})
    assert status == "error" and "do not make up" in result["error"]
