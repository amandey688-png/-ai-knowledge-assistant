"""Demo data. `python -m app.seed` creates the employees and indexes the sample documents."""
from . import config, db, rag
from .auth import hash_password

DEMO_PASSWORD = "demo1234"

# id, name, email, department, role, manager_id, is_admin, joined_on
EMPLOYEES = [
    (1, "Anita Rao", "anita.rao@meridianworks.example", "HR", "HR Head", None, 1, "2019-04-01"),
    (2, "Rahul Mehta", "rahul.mehta@meridianworks.example", "Operations", "Operations Manager", 1, 0, "2020-08-17"),
    (3, "Priya Sharma", "priya.sharma@meridianworks.example", "Operations", "Operations Executive", 2, 0, "2023-02-06"),
    (4, "Arjun Nair", "arjun.nair@meridianworks.example", "IT", "IT Lead", 1, 0, "2021-01-11"),
    (5, "Sneha Iyer", "sneha.iyer@meridianworks.example", "IT", "IT Support Engineer", 4, 0, "2024-06-03"),
    (6, "Karan Patel", "karan.patel@meridianworks.example", "HR", "HR Executive", 1, 0, "2025-09-15"),
]
ENTITLED = {"casual": 12, "sick": 10, "earned": 18}
# employee id -> days already used this year
USED = {
    1: {"casual": 5, "sick": 1, "earned": 8},
    2: {"casual": 7, "sick": 3, "earned": 10},
    3: {"casual": 3, "sick": 4, "earned": 6},
    4: {"casual": 10, "sick": 0, "earned": 12},
    5: {"casual": 11, "sick": 2, "earned": 3},
    6: {"casual": 1, "sick": 0, "earned": 0},
}


def seed_employees() -> None:
    db.init_db()
    with db.connect() as conn:
        if conn.execute("SELECT COUNT(*) AS n FROM employees").fetchone()["n"]:
            return
        password_hash = hash_password(DEMO_PASSWORD)
        for emp in EMPLOYEES:
            conn.execute(
                "INSERT INTO employees (id, name, email, department, role, manager_id, is_admin, joined_on, password_hash) "
                "VALUES (?,?,?,?,?,?,?,?,?)", (*emp, password_hash))
            for leave_type, entitled in ENTITLED.items():
                conn.execute("INSERT INTO leave_balances VALUES (?,?,?,?)",
                             (emp[0], leave_type, entitled, USED[emp[0]][leave_type]))


def seed_documents() -> list[dict]:
    with db.connect() as conn:
        database_is_empty = not conn.execute("SELECT COUNT(*) AS n FROM documents").fetchone()["n"]
    if database_is_empty:
        rag.reset_index()  # the database was reset, so drop chunks left over from before
    docs = []
    for path in sorted(config.SAMPLE_DOCS_DIR.iterdir()):
        if path.suffix.lower() in config.ALLOWED_EXTENSIONS:
            docs.append(rag.ingest(path.name, path.read_bytes(), uploaded_by=1))
    return docs


# ---------- demo activity, so My requests and the Admin view are not empty ----------
# Priya (3) has no pending leave here, so the balances quoted in the demo script stay true.

T = "T10:15:00+00:00"
LEAVE = [  # employee, type, from, to, working days, reason, status, created
    (1, "earned", "2026-11-09", "2026-11-11", 3, "Family function", "approved", "2026-10-26"),
    (2, "casual", "2026-11-16", "2026-11-17", 2, "Personal work", "approved", "2026-11-09"),
    (2, "earned", "2026-12-21", "2026-12-22", 2, "Year-end travel", "pending", "2026-12-03"),
    (3, "sick", "2026-10-12", "2026-10-12", 1, "Fever", "approved", "2026-10-12"),
    (3, "casual", "2026-11-02", "2026-11-03", 2, "Family visit", "approved", "2026-10-27"),
    (3, "earned", "2026-11-23", "2026-11-27", 5, "Vacation", "rejected", "2026-11-10"),
    (4, "earned", "2026-10-19", "2026-10-23", 5, "Vacation", "approved", "2026-10-01"),
    (4, "casual", "2026-12-18", "2026-12-18", 1, "School event", "pending", "2026-12-04"),
    (5, "casual", "2026-11-12", "2026-11-13", 2, "Wedding in the family", "approved", "2026-11-02"),
    (5, "earned", "2026-12-28", "2026-12-29", 2, "Travel", "pending", "2026-12-05"),
    (6, "casual", "2026-12-24", "2026-12-24", 1, "Personal work", "pending", "2026-12-05"),
]
TICKETS = [  # employee, category, priority, title, description, status, created
    (3, "IT", "medium", "VPN keeps disconnecting", "The VPN drops every few minutes when working from home.", "in_progress", "2026-12-01"),
    (3, "Operations", "low", "Access card not working at the side gate", "My card opens the main door but not the side gate.", "closed", "2026-11-18"),
    (2, "IT", "high", "Shared drive is read-only", "The Operations shared drive does not let the team save files.", "open", "2026-12-04"),
    (4, "HR", "low", "Update my emergency contact", "Please update the emergency contact number on my profile.", "closed", "2026-11-20"),
    (5, "IT", "medium", "Second monitor request", "Requesting a second monitor for support dashboards.", "open", "2026-12-02"),
    (6, "HR", "medium", "Salary slip for November is missing", "I cannot see my November salary slip in the portal.", "in_progress", "2026-12-03"),
    (1, "Operations", "low", "Meeting room projector is dim", "The projector in room 2B is hard to read.", "open", "2026-12-05"),
]
DRAFTS = [  # employee, to, subject, body, created
    (3, "rahul.mehta@meridianworks.example", "VPN issue while working from home",
     "Hi Rahul,\n\nMy VPN keeps disconnecting when I work from home. I have raised an IT ticket and will keep you posted.\n\nThanks,\nPriya", "2026-12-01"),
    (2, "anita.rao@meridianworks.example", "Leave on 21 and 22 December",
     "Hi Anita,\n\nI have applied for earned leave on 21 and 22 December for year-end travel. Please approve when you can.\n\nThanks,\nRahul", "2026-12-03"),
]
LOGS = [  # employee, tool, input, output, status, ms, created
    (3, "search_knowledge_base", {"query": "casual leave entitlement"}, {"results": 2}, "ok", 412, "2026-12-01"),
    (3, "create_ticket", {"category": "IT", "priority": "medium", "title": "VPN keeps disconnecting"}, {"status": "pending_confirmation"}, "pending_confirmation", 38, "2026-12-01"),
    (3, "confirm:create_ticket", {"action_id": 1}, {"ticket_id": 1}, "confirmed", 51, "2026-12-01"),
    (3, "draft_email", {"subject": "VPN issue while working from home"}, {"draft_id": 1}, "ok", 44, "2026-12-01"),
    (2, "get_leave_balance", {}, {"total_available": 28}, "ok", 29, "2026-12-03"),
    (2, "create_leave_request", {"leave_type": "earned", "start_date": "2026-12-21", "end_date": "2026-12-22"}, {"status": "pending_confirmation"}, "pending_confirmation", 47, "2026-12-03"),
    (2, "confirm:create_leave_request", {"action_id": 2}, {"leave_request_id": 3}, "confirmed", 63, "2026-12-03"),
    (4, "create_leave_request", {"leave_type": "casual", "start_date": "2026-12-19", "end_date": "2026-12-19"}, {"error": "2026-12-19 is not a working day."}, "rejected", 21, "2026-12-04"),
    (5, "search_knowledge_base", {"query": "hotel limit per night"}, {"results": 1}, "ok", 388, "2026-12-05"),
    (6, "list_my_requests", {}, {"leave_requests": 1, "tickets": 1}, "ok", 33, "2026-12-05"),
    (1, "admin:upload_document", {"filename": "leave_policy.md"}, {"chunks": 9, "version": 1}, "ok", 0, "2026-12-06"),
]

SEARCHED = [{"name": "search_knowledge_base", "status": "ok"}]
CHATS = [  # employee, created, question, answer, (document, section, page, quoted text)
    (1, "2026-12-02", "What is the limit for accepting gifts from vendors?",
     "You can accept a gift from a vendor only if it is worth INR 2,000 or less per occasion [1]. Anything above that must be declined or handed to the Compliance team, and cash or gift cards can never be accepted [1].",
     ("Code of Conduct", "2. Gifts and hospitality", None, "Employees may accept gifts from vendors, customers or partners only when the value is INR 2,000 or less per occasion. Any gift above INR 2,000 must be declined or handed to the Compliance team. Cash and cash equivalents such as gift cards can never be accepted, whatever the amount.")),
    (2, "2026-12-03", "What is the hotel limit per night when I travel to Mumbai?",
     "Mumbai is a metro city, so hotel stays are reimbursed up to INR 6,000 per night [1]. In non-metro cities the limit is INR 4,000 per night [1].",
     ("Travel And Reimbursement Policy", "3 Hotel accommodation", 1, "Hotel stays are reimbursed up to INR 6,000 per night in metro cities (Mumbai, Delhi, Bengaluru, Chennai, Kolkata, Hyderabad) and up to INR 4,000 per night in all other cities. For international travel the hotel limit is USD 180 per night.")),
    (3, "2026-11-30", "How many casual leaves am I entitled to in a year?",
     "You are entitled to 12 days of casual leave per leave year [1].",
     ("Leave Policy", "2. Casual leave", None, "Every employee is entitled to 12 days of casual leave per leave year. Casual leave is meant for short personal needs.")),
    (3, "2026-12-01", "Do I need a medical certificate for sick leave?",
     "Only if the sick leave is longer than 2 consecutive working days [1].",
     ("Leave Policy", "3. Sick leave", None, "A medical certificate is required for sick leave longer than 2 consecutive working days.")),
    (4, "2026-12-04", "How often do I have to change my password?",
     "Every 90 days. Passwords must also be at least 12 characters long and must never be shared [1].",
     ("IT Usage Policy", "Passwords and sign-in", None, "Passwords must be at least 12 characters long and must be changed every 90 days. Passwords must never be shared.")),
    (5, "2026-12-05", "What is the hotel limit for international travel?",
     "For international travel the hotel limit is USD 180 per night [1].",
     ("Travel And Reimbursement Policy", "3 Hotel accommodation", 1, "Hotel stays are reimbursed up to INR 6,000 per night in metro cities (Mumbai, Delhi, Bengaluru, Chennai, Kolkata, Hyderabad) and up to INR 4,000 per night in all other cities. For international travel the hotel limit is USD 180 per night.")),
    (6, "2026-12-05", "When will I get my employee ID card?",
     "Your employee ID card is delivered within 5 working days of joining. Your laptop and access card are issued on day one [1].",
     ("Onboarding Guide", "1 Your first day", None, "Report to the reception desk at 9:30 AM on your joining date. Carry a government photo ID and your signed offer letter. Your laptop and access card request are issued on day one. Your employee ID card is delivered within 5 working days.")),
]


def seed_demo_activity() -> bool:
    """Adds sample leave requests, tickets, drafts and log entries for every employee. Skipped if any exist."""
    with db.connect() as conn:
        if conn.execute("SELECT (SELECT COUNT(*) FROM leave_requests) + (SELECT COUNT(*) FROM tickets) AS n").fetchone()["n"]:
            return False
        for *row, created in LEAVE:
            conn.execute("INSERT INTO leave_requests (employee_id, leave_type, start_date, end_date, days, reason, status, "
                         "created_at) VALUES (?,?,?,?,?,?,?,?)", (*row, created + T))
        for *row, created in TICKETS:
            conn.execute("INSERT INTO tickets (employee_id, category, priority, title, description, status, created_at) "
                         "VALUES (?,?,?,?,?,?,?)", (*row, created + T))
        for *row, created in DRAFTS:
            conn.execute("INSERT INTO email_drafts (employee_id, to_email, subject, body, created_at) VALUES (?,?,?,?,?)",
                         (*row, created + T))
        for emp, tool, tool_input, output, status, ms, created in LOGS:
            conn.execute("INSERT INTO tool_logs (employee_id, tool_name, input, output, status, duration_ms, ts) "
                         "VALUES (?,?,?,?,?,?,?)", (emp, tool, db.dumps(tool_input), db.dumps(output), status, ms, created + T))
        for emp, created, question, answer, (document, section, page, text) in CHATS:
            conv = db.insert(conn, "INSERT INTO conversations (employee_id, title, created_at) VALUES (?,?,?)",
                             (emp, question[:60], created + T))
            meta = {"sources": [{"n": 1, "document": document, "section": section, "page": page, "text": text}],
                    "tools": SEARCHED, "drafts": [], "actions": []}
            conn.execute("INSERT INTO messages (conversation_id, role, content, created_at) VALUES (?,?,?,?)",
                         (conv, "user", question, created + T))
            conn.execute("INSERT INTO messages (conversation_id, role, content, meta, created_at) VALUES (?,?,?,?,?)",
                         (conv, "assistant", answer, db.dumps(meta), created + T))
    return True


if __name__ == "__main__":
    seed_employees()
    print("Sample requests, tickets and activity added." if seed_demo_activity() else "Existing requests kept.")
    print("Employees ready. Indexing sample documents (the first run downloads the embedding model, about 80 MB)...")
    for doc in seed_documents():
        print(f"  {doc['filename']}: {doc['chunk_count']} chunks, version {doc['version']}")
    print(f"Done. Sign in with any seeded email and the password '{DEMO_PASSWORD}'.")
