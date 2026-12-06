"""The agent loop itself: grounding, citations, failure handling and loop limits (scripted LLM)."""
import anthropic
import httpx
import pytest

from app import agent, config
from conftest import PRIYA, call, chat, count, done, say


def test_answer_streams_and_is_saved(client, llm):
    llm([say("Hello "), say("Priya.")])
    events = chat(client, PRIYA, "hi")
    assert [e["type"] for e in events] == ["start", "text", "text", "done"]
    assert done(events)["message"]["content"] == "Hello Priya."
    assert count("messages") == 2


def test_only_cited_sources_are_attached(client, llm):
    llm([call("search_knowledge_base", {"query": "casual leave days per year"})],
        [say("You are entitled to 12 days of casual leave per year [1].")])
    message = done(chat(client, PRIYA, "How many casual leaves am I entitled to in a year?"))["message"]
    assert len(message["sources"]) == 1
    source = message["sources"][0]
    assert (source["n"], source["document"]) == (1, "Leave Policy") and "Casual leave" in source["section"]
    assert "12 days" in source["text"], "the retrieved passage is shown to the user"


def test_no_sources_are_shown_when_the_knowledge_base_has_no_answer(client, llm):
    seen = llm([call("search_knowledge_base", {"query": "weather in Paris"})],
               [say("The policy documents do not cover that.")])
    message = done(chat(client, PRIYA, "What is the weather in Paris?"))["message"]
    assert message["sources"] == []
    tool_result = seen[1]["messages"][-1]["content"][0]
    assert '"results": []' in tool_result["content"] and "do not guess" in tool_result["content"]


def test_tool_results_go_back_to_the_model_in_one_message(client, llm):
    seen = llm([call("get_leave_balance", {}, "a"), call("get_employee_profile", {}, "b")], [say("ok")])
    chat(client, PRIYA, "balance and profile")
    results = seen[1]["messages"][-1]
    assert results["role"] == "user" and [r["tool_use_id"] for r in results["content"]] == ["a", "b"]
    assert all(r["type"] == "tool_result" and not r["is_error"] for r in results["content"])


def test_invalid_tool_input_is_returned_to_the_model_as_an_error(client, llm):
    seen = llm([call("create_ticket", {"category": "Finance"})], [say("That category is not available.")])
    chat(client, PRIYA, "raise a finance ticket")
    result = seen[1]["messages"][-1]["content"][0]
    assert result["is_error"] and "Invalid input" in result["content"]


def test_system_prompt_names_the_user_and_the_date(client, llm):
    seen = llm([say("ok")])
    chat(client, PRIYA, "hi")
    assert "Priya Sharma" in seen[0]["system"] and "Monday, 07 December 2026" in seen[0]["system"]


def test_runaway_tool_loop_is_stopped(client, llm):
    seen = llm([call("get_leave_balance", {})])  # the model never stops calling tools
    events = chat(client, PRIYA, "loop forever")
    assert len(seen) == config.MAX_AGENT_STEPS
    assert "too many steps" in next(e for e in events if e["type"] == "error")["message"]
    assert "too many steps" in done(events)["message"]["content"]


def api_error(cls, status):
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    return cls("boom", response=httpx.Response(status, request=request), body=None)


@pytest.mark.parametrize("error,expected", [
    (lambda: api_error(anthropic.AuthenticationError, 401), "API key is missing or invalid"),
    (lambda: api_error(anthropic.RateLimitError, 429), "busy right now"),
    (lambda: anthropic.APIConnectionError(request=httpx.Request("POST", "https://api.anthropic.com")), "Could not reach"),
    (lambda: api_error(anthropic.InternalServerError, 500), "returned an error"),
    (lambda: TypeError('"Could not resolve authentication method. Expected one of api_key..."'), "API key is missing or invalid"),
    (lambda: RuntimeError("anything else"), "Something went wrong"),
])
def test_llm_failures_become_a_clear_message_not_a_crash(client, monkeypatch, error, expected):
    def failing(system, messages):
        raise error()
        yield  # pragma: no cover
    monkeypatch.setattr(agent, "stream_llm", failing)
    events = chat(client, PRIYA, "hello")
    assert expected in next(e for e in events if e["type"] == "error")["message"]
    assert expected in done(events)["message"]["content"]
    assert count("messages", "role = 'user'") == 1, "the user's message is kept"


def test_failure_after_a_tool_call_keeps_what_already_happened(client, monkeypatch):
    replies = iter([[call("get_leave_balance", {})]])

    def flaky(system, messages):
        blocks = next(replies, None)
        if blocks is None:
            raise api_error(anthropic.InternalServerError, 529)
        yield "final", type("R", (), {"content": blocks, "stop_reason": "tool_use"})()
    monkeypatch.setattr(agent, "stream_llm", flaky)
    message = done(chat(client, PRIYA, "balance"))["message"]
    assert message["tools"] == [{"name": "get_leave_balance", "status": "ok"}]
    assert "returned an error" in message["content"] and count("tool_logs") == 1


def test_model_refusal_is_handled(client, llm):
    llm([say("")], stop_reason="refusal")
    events = chat(client, PRIYA, "something disallowed")
    assert "can't help" in done(events)["message"]["content"]


def test_truncated_tool_call_is_not_executed(client, llm):
    llm([call("create_ticket", {"category": "IT"})], stop_reason="max_tokens")
    events = chat(client, PRIYA, "raise a ticket")
    assert "cut off" in done(events)["message"]["content"]
    assert count("tool_logs") == 0 and count("pending_actions") == 0


def test_history_is_limited_and_always_starts_with_the_user(client, llm):
    seen = llm([say("ok")])
    conversation_id = done(chat(client, PRIYA, "message 0"))["conversation_id"]
    for i in range(1, 14):
        chat(client, PRIYA, f"message {i}", conversation_id)
    last = seen[-1]["messages"]
    assert len(last) <= config.HISTORY_MESSAGES and last[0]["role"] == "user" and last[-1]["role"] == "user"
    assert all(a["role"] != b["role"] for a, b in zip(last, last[1:])), "roles must alternate"
