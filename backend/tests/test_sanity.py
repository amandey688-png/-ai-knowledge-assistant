"""Sanity / smoke tests: does the app start, is it seeded, do the basics answer."""
from app import seed, tools
from conftest import PRIYA, count, headers


def test_health(client):
    assert client.get("/api/health").json()["status"] == "ok"


def test_seed_data_present():
    assert count("employees") == 6
    assert count("leave_balances") == 18
    assert count("documents", "status = 'indexed' AND chunk_count > 0") == 6


def test_seed_is_idempotent():
    seed.seed_employees()
    assert count("employees") == 6


def test_login_and_me(client):
    token = client.post("/api/auth/login", json={
        "email": "priya.sharma@meridianworks.example", "password": seed.DEMO_PASSWORD}).json()["token"]
    me = client.get("/api/me", headers={"Authorization": f"Bearer {token}"}).json()
    assert me["name"] == "Priya Sharma" and me["department"] == "Operations"


def test_login_email_is_case_insensitive(client):
    resp = client.post("/api/auth/login", json={
        "email": " Priya.Sharma@MeridianWorks.example ", "password": seed.DEMO_PASSWORD})
    assert resp.status_code == 200


def test_demo_accounts_listed(client):
    accounts = client.get("/api/auth/demo-accounts").json()
    assert len(accounts) == 6 and {a["department"] for a in accounts} == {"HR", "IT", "Operations"}


def test_the_seven_tools_from_the_brief_exist():
    assert set(tools.TOOLS) == {
        "search_knowledge_base", "get_employee_profile", "get_leave_balance", "create_leave_request",
        "create_ticket", "list_my_requests", "draft_email"}
    for definition in tools.tool_definitions():
        assert definition["description"] and definition["input_schema"]["type"] == "object"


def test_pages_load_for_a_signed_in_user(client):
    for path in ("/api/documents", "/api/my/requests", "/api/conversations"):
        assert client.get(path, headers=headers(PRIYA)).status_code == 200
