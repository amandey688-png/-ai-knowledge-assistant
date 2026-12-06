"""End-to-end workflows through the HTTP API with a scripted LLM: propose -> confirm / cancel."""
from app import db
from conftest import PRIYA, SNEHA, call, chat, count, done, headers, say

LEAVE = {"leave_type": "casual", "start_date": "2026-12-10", "end_date": "2026-12-11", "reason": "Family event"}
TICKET = {"category": "IT", "priority": "medium", "title": "Laptop not charging",
          "description": "The charger light does not come on."}


def propose(client, llm, employee_id, tool, tool_input):
    llm([call(tool, tool_input)], [say("Please review and confirm.")])
    message = done(chat(client, employee_id, "please do it"))["message"]
    return message["actions"][0], done


def test_leave_request_needs_confirmation_then_is_created(client, llm):
    action, _ = propose(client, llm, PRIYA, "create_leave_request", LEAVE)
    assert action["status"] == "pending" and action["payload"]["days"] == 2
    assert count("leave_requests") == 0, "nothing may be written before the user confirms"

    result = client.post(f"/api/actions/{action['id']}/confirm", headers=headers(PRIYA)).json()
    assert result["status"] == "confirmed" and result["result"]["type"] == "leave_request"
    with db.connect() as conn:
        row = dict(conn.execute("SELECT * FROM leave_requests").fetchone())
    assert (row["employee_id"], row["leave_type"], row["start_date"], row["end_date"], row["days"], row["status"]) == \
           (PRIYA, "casual", "2026-12-10", "2026-12-11", 2, "pending")

    balance = client.get("/api/my/requests", headers=headers(PRIYA)).json()["balances"]
    assert next(b for b in balance if b["leave_type"] == "casual")["available"] == 7


def test_cancel_creates_nothing(client, llm):
    action, _ = propose(client, llm, PRIYA, "create_ticket", TICKET)
    result = client.post(f"/api/actions/{action['id']}/cancel", headers=headers(PRIYA)).json()
    assert result["status"] == "cancelled" and count("tickets") == 0


def test_confirming_twice_creates_one_row(client, llm):
    action, _ = propose(client, llm, PRIYA, "create_ticket", TICKET)
    first = client.post(f"/api/actions/{action['id']}/confirm", headers=headers(PRIYA))
    second = client.post(f"/api/actions/{action['id']}/confirm", headers=headers(PRIYA))
    assert (first.status_code, second.status_code) == (200, 409)
    assert "already confirmed" in second.json()["detail"] and count("tickets") == 1


def test_cannot_confirm_after_cancel(client, llm):
    action, _ = propose(client, llm, PRIYA, "create_ticket", TICKET)
    client.post(f"/api/actions/{action['id']}/cancel", headers=headers(PRIYA))
    assert client.post(f"/api/actions/{action['id']}/confirm", headers=headers(PRIYA)).status_code == 409
    assert count("tickets") == 0


def test_unknown_action_is_404(client):
    assert client.post("/api/actions/999999/confirm", headers=headers(PRIYA)).status_code == 404


def test_balance_is_rechecked_at_confirm_time(client, llm):
    # Sneha has 1 casual day left. Two 1-day proposals are both valid when proposed...
    first, _ = propose(client, llm, SNEHA, "create_leave_request", {**LEAVE, "end_date": "2026-12-10"})
    second, _ = propose(client, llm, SNEHA, "create_leave_request",
                        {**LEAVE, "start_date": "2026-12-14", "end_date": "2026-12-14"})
    # ...but only the first confirm can succeed.
    assert client.post(f"/api/actions/{first['id']}/confirm", headers=headers(SNEHA)).json()["status"] == "confirmed"
    result = client.post(f"/api/actions/{second['id']}/confirm", headers=headers(SNEHA)).json()
    assert result["status"] == "failed" and "Not enough casual leave" in result["message"]
    assert count("leave_requests") == 1


def test_multi_step_request_chains_tools_and_logs_each_call(client, llm):
    """'My laptop is not charging. Raise an IT ticket and draft an email to my manager.'"""
    llm([call("get_employee_profile", {})],
        [call("create_ticket", TICKET), call("draft_email", {"to": "manager", "subject": "Laptop issue",
                                                              "body": "Hi Rahul, my laptop is not charging."})],
        [say("The IT ticket is ready for your confirmation, and I drafted the email to Rahul.")])
    events = chat(client, PRIYA, "My laptop is not charging. Raise an IT ticket and draft an email to my manager.")
    message = done(events)["message"]

    assert [t["name"] for t in message["tools"]] == ["get_employee_profile", "create_ticket", "draft_email"]
    assert [t["status"] for t in message["tools"]] == ["ok", "pending_confirmation", "ok"]
    assert message["actions"][0]["tool_name"] == "create_ticket"
    assert message["drafts"][0]["to"] == "rahul.mehta@meridianworks.example"
    assert {e["status"] for e in events if e["type"] == "tool"} >= {"running", "ok", "pending_confirmation"}
    assert count("tickets") == 0 and count("tool_logs") == 3

    client.post(f"/api/actions/{message['actions'][0]['id']}/confirm", headers=headers(PRIYA))
    assert count("tickets", "employee_id = ? AND category = 'IT'", (PRIYA,)) == 1
    logs = client.get("/api/admin/logs", headers=headers(1)).json()
    assert logs[0]["tool_name"] == "confirm:create_ticket" and logs[0]["status"] == "confirmed"
    assert len(logs) == 4 and all(log["employee"] == "Priya Sharma" for log in logs)


def test_conversation_history_is_kept_for_follow_ups(client, llm):
    seen = llm([say("You have 9 casual leave days available.")])
    first = done(chat(client, PRIYA, "How many casual leaves do I have left?"))
    chat(client, PRIYA, "And how many of those can I carry forward?", first["conversation_id"])

    second_request = seen[1]["messages"]
    assert [m["role"] for m in second_request] == ["user", "assistant", "user"]
    assert "casual leaves do I have left" in second_request[0]["content"]
    assert "9 casual leave days" in second_request[1]["content"]
    assert "carry forward" in second_request[2]["content"]


def test_the_confirm_outcome_is_visible_to_the_assistant_next_turn(client, llm):
    seen = llm([call("create_ticket", TICKET)], [say("Please confirm.")], [say("It is ticket number 1.")])
    first = done(chat(client, PRIYA, "raise a ticket"))
    client.post(f"/api/actions/{first['message']['actions'][0]['id']}/confirm", headers=headers(PRIYA))
    chat(client, PRIYA, "what is the ticket number?", first["conversation_id"])
    last_user_turn = seen[-1]["messages"][-1]["content"]
    assert "[System event] IT ticket #" in last_user_turn and "what is the ticket number?" in last_user_turn


def test_stored_messages_show_the_live_action_status(client, llm):
    action, _ = propose(client, llm, PRIYA, "create_ticket", TICKET)
    conversation = client.get("/api/conversations", headers=headers(PRIYA)).json()[0]
    client.post(f"/api/actions/{action['id']}/confirm", headers=headers(PRIYA))
    messages = client.get(f"/api/conversations/{conversation['id']}/messages", headers=headers(PRIYA)).json()
    assert [m["role"] for m in messages] == ["user", "assistant", "event"]
    assert messages[1]["actions"][0]["status"] == "confirmed"


def test_my_requests_page_shows_created_items(client, llm):
    action, _ = propose(client, llm, PRIYA, "create_ticket", TICKET)
    client.post(f"/api/actions/{action['id']}/confirm", headers=headers(PRIYA))
    mine = client.get("/api/my/requests", headers=headers(PRIYA)).json()
    assert mine["tickets"][0]["title"] == "Laptop not charging" and mine["tickets"][0]["status"] == "open"


def test_follow_up_sees_which_tools_and_sources_backed_the_earlier_answer(client, llm):
    """Without this the model cannot tell a grounded earlier answer from a guess and retracts it."""
    seen = llm([call("search_knowledge_base", {"query": "casual leave days per year"})],
               [say("You get 12 days of casual leave per year [1].")],
               [say("Yes.")])
    first = done(chat(client, PRIYA, "How many casual leaves do I get?"))
    chat(client, PRIYA, "Are you sure?", first["conversation_id"])
    follow_up = seen[-1]["messages"][-1]["content"]
    assert "[System event] The answer above was based on these tool calls: search_knowledge_base (ok)." in follow_up
    assert "[1] Leave Policy, 2. Casual leave" in follow_up and follow_up.endswith("Are you sure?")
