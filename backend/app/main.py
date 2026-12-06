"""HTTP API. Routes stay thin: check who is calling, validate input, call a module, shape the output."""
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from . import agent, auth, config, db, rag, seed, tools

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("api")


@asynccontextmanager
async def lifespan(_: FastAPI):
    seed.seed_employees()  # creates the schema; adds demo employees only when the table is empty
    yield


app = FastAPI(title="AI Knowledge Assistant", lifespan=lifespan)


@app.exception_handler(Exception)
async def unhandled(_: Request, exc: Exception):
    log.exception("unhandled error")
    return JSONResponse({"detail": "Something went wrong on the server. Please try again."}, status_code=500)


@app.exception_handler(tools.ActionError)
async def action_error(_: Request, exc: tools.ActionError):
    return JSONResponse({"detail": exc.message}, status_code=exc.status_code)


# ---------- health + auth ----------

@app.get("/api/health")
def health():
    with db.connect(read_only=True) as conn:
        conn.execute("SELECT 1")
    return {"status": "ok"}


class LoginIn(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)


@app.post("/api/auth/login")
def login(body: LoginIn):
    with db.connect(read_only=True) as conn:
        row = conn.execute("SELECT id, password_hash FROM employees WHERE email = ?",
                           (body.email.strip().lower(),)).fetchone()
    # same message for unknown email and wrong password, so emails cannot be probed
    if not row or not auth.verify_password(body.password, row["password_hash"]):
        raise HTTPException(401, "Wrong email or password.")
    return {"token": auth.make_token(row["id"])}


@app.get("/api/auth/demo-accounts")
def demo_accounts():
    """Lets the login page list the seeded accounts. Disabled when DEMO_MODE is false."""
    if not config.DEMO_MODE:
        return []
    with db.connect(read_only=True) as conn:
        return db.rows(conn.execute("SELECT name, email, department, role, is_admin FROM employees ORDER BY id"))


@app.get("/api/me")
def me(user: dict = Depends(auth.current_user)):
    return user


# ---------- chat ----------

class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=config.MAX_MESSAGE_CHARS)
    conversation_id: int | None = None


def _own_conversation(conn, conversation_id: int, user: dict):
    row = conn.execute("SELECT * FROM conversations WHERE id = ? AND employee_id = ?",
                       (conversation_id, user["id"])).fetchone()
    if not row:
        raise HTTPException(404, "Conversation not found.")
    return row


@app.post("/api/chat")
def chat(body: ChatIn, user: dict = Depends(auth.current_user)):
    """Streams the agent's work as Server-Sent Events."""
    message = body.message.strip()
    if not message:
        raise HTTPException(422, "Type a message first.")
    with db.connect() as conn:
        if body.conversation_id is None:
            conversation_id = db.insert(conn,
                "INSERT INTO conversations (employee_id, title, created_at) VALUES (?,?,?)",
                (user["id"], message[:60], db.now()))
        else:
            conversation_id = _own_conversation(conn, body.conversation_id, user)["id"]

    def events():
        yield f"data: {json.dumps({'type': 'start', 'conversation_id': conversation_id})}\n\n"
        for event in agent.run_turn(user, conversation_id, message):
            yield f"data: {json.dumps(event, default=str)}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/conversations")
def conversations(user: dict = Depends(auth.current_user)):
    with db.connect(read_only=True) as conn:
        return db.rows(conn.execute(
            "SELECT id, title, created_at FROM conversations WHERE employee_id = ? ORDER BY id DESC LIMIT 50",
            (user["id"],)))


@app.get("/api/conversations/{conversation_id}/messages")
def conversation_messages(conversation_id: int, user: dict = Depends(auth.current_user)):
    with db.connect(read_only=True) as conn:
        _own_conversation(conn, conversation_id, user)
        stored = conn.execute("SELECT * FROM messages WHERE conversation_id = ? ORDER BY id", (conversation_id,))
        return [agent.message_view(conn, row) for row in stored.fetchall()]


@app.post("/api/actions/{action_id}/confirm")
def confirm_action(action_id: int, user: dict = Depends(auth.current_user)):
    return tools.resolve_action(user, action_id, confirm=True)


@app.post("/api/actions/{action_id}/cancel")
def cancel_action(action_id: int, user: dict = Depends(auth.current_user)):
    return tools.resolve_action(user, action_id, confirm=False)


# ---------- my requests ----------

@app.get("/api/my/requests")
def my_requests(user: dict = Depends(auth.current_user)):
    uid = (user["id"],)
    parts = {
        "balances": lambda conn: tools.leave_balances(conn, user["id"]),
        "leave_requests": lambda conn: db.rows(conn.execute(
            "SELECT id, leave_type, start_date, end_date, days, reason, status, created_at "
            "FROM leave_requests WHERE employee_id = ? ORDER BY id DESC", uid)),
        "tickets": lambda conn: db.rows(conn.execute(
            "SELECT id, category, priority, title, description, status, created_at "
            "FROM tickets WHERE employee_id = ? ORDER BY id DESC", uid)),
        "drafts": lambda conn: db.rows(conn.execute(
            "SELECT id, to_email, subject, body, created_at FROM email_drafts "
            "WHERE employee_id = ? ORDER BY id DESC LIMIT 20", uid)),
    }

    def read(query):
        with db.connect(read_only=True) as conn:
            return query(conn)

    # the four reads run side by side, so the page waits for one trip to the database instead of four
    with ThreadPoolExecutor(len(parts)) as pool:
        return dict(zip(parts, pool.map(read, parts.values())))


# ---------- documents ----------

@app.get("/api/documents")
def list_documents(user: dict = Depends(auth.current_user)):
    with db.connect(read_only=True) as conn:
        return db.rows(conn.execute(
            "SELECT d.id, d.filename, d.title, d.file_type, d.version, d.chunk_count, d.status, d.error, "
            "d.uploaded_at, e.name AS uploaded_by FROM documents d LEFT JOIN employees e ON e.id = d.uploaded_by "
            "ORDER BY d.filename"))


@app.get("/api/documents/{doc_id}/content")
def document_content(doc_id: int, user: dict = Depends(auth.current_user)):
    """The readable text of one document, for any signed-in employee."""
    with db.connect(read_only=True) as conn:
        row = conn.execute(
            "SELECT d.id, d.title, d.uploaded_at, t.content FROM documents d "
            "JOIN document_text t ON t.doc_id = d.id WHERE d.id = ?", (doc_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Document not found.")
    return dict(row)


@app.post("/api/documents")
def upload_document(file: UploadFile = File(...), admin: dict = Depends(auth.require_admin)):
    data = file.file.read(config.MAX_UPLOAD_BYTES + 1)  # never read more than the limit into memory
    try:
        doc = rag.ingest(file.filename or "", data, uploaded_by=admin["id"])
    except rag.IngestError as exc:
        tools.log_call(admin["id"], None, "admin:upload_document", {"filename": file.filename}, {"error": str(exc)}, "error")
        raise HTTPException(422, str(exc))
    tools.log_call(admin["id"], None, "admin:upload_document", {"filename": file.filename},
                   {"chunks": doc["chunk_count"], "version": doc["version"]}, "ok")
    return doc


@app.delete("/api/documents/{doc_id}")
def delete_document(doc_id: int, admin: dict = Depends(auth.require_admin)):
    if not rag.delete_document(doc_id):
        raise HTTPException(404, "Document not found.")
    tools.log_call(admin["id"], None, "admin:delete_document", {"doc_id": doc_id}, {"deleted": True}, "ok")
    return {"deleted": True}


# ---------- admin ----------

@app.get("/api/admin/logs")
def admin_logs(limit: int = 200, _: dict = Depends(auth.require_admin)):
    with db.connect(read_only=True) as conn:
        return db.rows(conn.execute(
            "SELECT l.id, l.ts, l.tool_name, l.input, l.output, l.status, l.duration_ms, l.conversation_id, "
            "e.name AS employee FROM tool_logs l LEFT JOIN employees e ON e.id = l.employee_id "
            "ORDER BY l.id DESC LIMIT ?", (max(1, min(limit, 500)),)))


@app.get("/api/admin/tickets")
def admin_tickets(_: dict = Depends(auth.require_admin)):
    with db.connect(read_only=True) as conn:
        return db.rows(conn.execute(
            "SELECT t.id, e.name AS employee, t.category, t.priority, t.title, t.description, t.status, t.created_at "
            "FROM tickets t JOIN employees e ON e.id = t.employee_id ORDER BY t.id DESC"))


@app.get("/api/admin/leave-requests")
def admin_leave_requests(_: dict = Depends(auth.require_admin)):
    with db.connect(read_only=True) as conn:
        return db.rows(conn.execute(
            "SELECT r.id, e.name AS employee, r.leave_type, r.start_date, r.end_date, r.days, r.reason, r.status, "
            "r.created_at FROM leave_requests r JOIN employees e ON e.id = r.employee_id ORDER BY r.id DESC"))
