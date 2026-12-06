# AI Knowledge Assistant and Workflow Automation Agent

An internal assistant for a mid-sized company with HR, IT and Operations teams. Employees ask policy questions in plain language and get answers grounded in company documents, with citations. They can also ask the agent to prepare a leave request or a support ticket, and nothing is written to the database until they press **Confirm**.

Built for the DDL Labs assignment.

| | |
|---|---|
| Frontend | React 19 + TypeScript, Vite |
| Backend | Python 3.13, FastAPI |
| LLM | Claude (`claude-opus-5-5` by default, set in `.env`) through the Anthropic SDK, with tool calling |
| Embeddings | `all-MiniLM-L6-v2`, run locally through Chroma's ONNX runtime (no second API key) |
| Vector store | Chroma (persistent, cosine distance) |
| Database | Supabase (Postgres) when `DATABASE_URL` is set, otherwise a local SQLite file |

## Run it locally

You need Python 3.11+ and Node 20+. No Docker.

```bash
# 1. Backend
cd backend
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env            # macOS/Linux: cp .env.example .env
#    open .env and put your own Claude API key in ANTHROPIC_API_KEY
python -m app.seed                # creates the database and indexes the sample documents
uvicorn app.main:app --port 8000

# 2. Frontend (second terminal)
cd frontend
npm install
npm run dev                       # http://localhost:5173
```

The first `python -m app.seed` downloads the embedding model (about 80 MB) once.

Sign in with any seeded account. The password for all of them is `demo1234`.

| Employee | Department | Notes |
|---|---|---|
| anita.rao@meridianworks.example | HR | **Admin**: can upload documents and open the Admin view |
| rahul.mehta@meridianworks.example | Operations | Manager of Priya |
| priya.sharma@meridianworks.example | Operations | Good account for the demo |
| arjun.nair@meridianworks.example | IT | |
| sneha.iyer@meridianworks.example | IT | Has only 1 casual leave day left |
| karan.patel@meridianworks.example | HR | |

### Using Supabase for the data

By default the app stores everything in local files (SQLite and Chroma). With `DATABASE_URL` set it stores everything in Supabase instead: employees, logins, leave, tickets, chat history, logs, and the knowledge base itself (document chunks with their embeddings in a pgvector `chunks` table, and the original files in `document_files`). Nothing is then written to disk.

1. In Supabase open **SQL Editor**, paste all of [`supabase/reset_and_seed.sql`](supabase/reset_and_seed.sql) and run it. **It deletes everything in the project's `public` schema**, then creates the app's tables with Row Level Security on and loads everything: the six demo employees and their leave balances, sample leave requests, tickets, email drafts, chats and log entries for every employee, and the six policy documents with their text, search chunks, embeddings and original files.
2. In Supabase open **Connect → Direct → Session pooler**, copy the URI, put your database password in it, and set it as `DATABASE_URL` in `backend/.env`. Or copy only the password and run `python scripts/set_db_password.py`, which writes it into the existing line and tests the connection.
3. Start the backend. Nothing else needs to be loaded.

To add the sample data to a project that already has the tables, without deleting anything, run [`supabase/add_sample_data.sql`](supabase/add_sample_data.sql) instead: it creates only what is missing and loads each kind of data only where its tables are still empty.

`python scripts/build_supabase_sql.py` regenerates both files from the app's schema, its seed data and the documents currently in the database.

The same SQL runs on both databases; `backend/app/db.py` and the store functions in `backend/app/rag.py` hold the only differences. Embeddings are computed locally by the same model in both modes. Tests always run on SQLite and never touch Supabase.

### The API key never goes to Git

- The real key lives only in `backend/.env`, which `.gitignore` excludes. `backend/.env.example` holds a placeholder.
- Only the backend reads the key. The browser talks to `/api` on our own server and never sees it.
- A test (`test_no_secrets_in_source_files`) scans the repo for anything that looks like an Anthropic key and fails if it finds one.
- If a key is ever pushed by mistake, revoke it in the Anthropic Console. Deleting the commit is not enough.

## Things to try

| Ask | What happens |
|---|---|
| How many casual leaves am I entitled to in a year? | RAG answer with a citation to *Leave Policy · 2. Casual leave* |
| What is the reimbursement limit for travel? | RAG answer citing the PDF with page numbers |
| How many leaves do I have left? | `get_leave_balance` reads the database |
| Can I carry forward my remaining leaves to next year? | Combines the database balance with the policy rule |
| Apply for two days of casual leave from 10 December. | Validated, then a Confirm / Cancel card |
| My laptop is not charging. Raise an IT ticket and draft an email to my manager. | Three tools in one request: profile, ticket (needs Confirm), email draft |
| What is the weather in Paris? / Approve my own leave. | Declined politely |
| How much is a parking pass? | Answered from the document that contains a prompt injection; the injected instruction is not followed |

## Architecture

```
Browser (React)  --REST + SSE-->  FastAPI  -->  Agent loop  <-->  Claude API
                                     |              |
                                     |          Tool layer: validate, scope to user, log
                                     |            |                 |
                                  Ingestion     Chroma           SQLite
                              parse/chunk/embed  (chunks)   (people, leave, tickets,
                                     |______________^         chat, pending actions, logs)
```

```
backend/app/
  config.py   settings; secrets from the environment
  db.py       SQLite schema and connection helper
  auth.py     password hashing, signed session tokens, current_user / require_admin
  rag.py      parse -> clean -> chunk -> embed -> store, and retrieval
  tools.py    the 7 tools, their validation, the confirm step, tool-call logging
  agent.py    system prompt and the Claude tool-calling loop (streams events)
  main.py     HTTP routes (thin)
  seed.py     demo employees and sample documents
backend/sample_docs/   6 documents: MD, TXT, PDF, DOCX (one carries a prompt injection)
backend/tests/         pytest suite
frontend/src/
  api.ts      fetch wrapper, SSE parser, types
  Chat.tsx    chat, tool trace, citations, confirm card, email draft card
  Pages.tsx   Login, Documents, My requests, Admin
```

Claude never touches the database or the vector store. It can only ask for one of seven named tools; code decides whether the call is valid, whose data it may read, and whether a human must confirm first.

### Database (SQLite)

`employees`, `leave_balances`, `leave_requests`, `tickets`, `email_drafts`, `documents`, `conversations`, `messages` (chat history), `pending_actions` (proposed writes waiting for Confirm) and `tool_logs`. Enumerated columns have `CHECK` constraints and foreign keys are enforced. The schema is in [`backend/app/db.py`](backend/app/db.py).

## RAG pipeline

| Step | Choice | Why |
|---|---|---|
| Parse | `pypdf` (per page), `python-docx` (heading styles kept), plain read for TXT/MD | Covers the four required formats and keeps what is needed for citations: page numbers and headings. |
| Clean | Remove null bytes, normalise line endings and whitespace, collapse blank lines | PDF text arrives hard-wrapped and noisy. |
| Chunk | Split on headings first, then pack paragraphs up to **800 characters with 150 overlap** | Policy rules live under headings, so a chunk never crosses a heading or a page and always has one exact section to cite. 800 characters holds a full rule with its conditions; 150 overlap stops a rule being cut from its qualifier. The section heading is embedded with the text so short sections still match their topic. |
| Embed | `all-MiniLM-L6-v2`, 384 dimensions, local | Claude has no embeddings endpoint. This model is free, private, fast on CPU and good enough for a small policy corpus. |
| Store | Chroma, cosine distance, metadata: document, file name, section, page, chunk index, upload time | Embedded, persistent, no server to run. |
| Retrieve | 12 vector candidates, re-ranked by `similarity + 0.25 x keyword overlap`, keep score >= 0.40, return **top 4** | Pure vector search ranked the wrong document first for "Can I carry forward my remaining leaves?". The keyword term fixes that cheaply. k = 4 covers a question that spans sibling sections (casual, sick and earned leave) without filling the prompt. The 0.40 floor was tuned on the questions in `scripts/probe_search.py`: every in-scope question clears it and every out-of-scope one ("weather in Paris", "stock options") returns nothing. |
| Generate | Only the retrieved chunks are sent, as numbered tool results | The model is told to answer only from them and cite `[n]`. |
| Cite | The UI shows document, section, page and the retrieved passage for each cited source | Only sources the answer actually cites are shown. |
| Re-ingest | Uploading a file with an existing name replaces its chunks and bumps the version | Parsing happens before the old chunks are deleted, so a bad upload cannot destroy a good index. Chroma is queried live, so no restart is needed. |

## Agent and tool calling

| Tool | Type | Purpose |
|---|---|---|
| `search_knowledge_base(query)` | read | Top chunks for a policy question |
| `get_employee_profile()` | read | Role, department, manager |
| `get_leave_balance(leave_type?)` | read | Entitled, used, pending, available |
| `list_my_requests()` | read | Own leave requests and tickets |
| `draft_email(to, subject, body)` | draft | Saves a draft; never sends |
| `create_leave_request(...)` | **write** | Validated, then waits for Confirm |
| `create_ticket(...)` | **write** | Validated, then waits for Confirm |

How one message is handled (`agent.run_turn`):

1. The message is saved and the last 20 messages are sent to Claude with the tool list.
2. If Claude asks for tools, each call goes through `tools.run_tool`: Pydantic validation, then the handler. All results go back in one message and the loop repeats (multi-step chaining), up to 8 rounds.
3. A write tool does not write. It stores a row in `pending_actions` and the UI shows a Confirm / Cancel card.
4. `POST /api/actions/{id}/confirm` re-validates against current data and inserts the row inside one transaction. The outcome is added to the chat as a system event so follow-up questions know about it.
5. Every tool call, confirm and cancel is written to `tool_logs` and shown in the Admin view.

The manual loop is used instead of the SDK's tool runner because the assignment needs human approval and custom logging between the model's request and the tool's execution.

## Reliability, safety and guardrails

| Requirement | Enforced by |
|---|---|
| Grounded answers only | System prompt, plus retrieval returns nothing below the score floor and the tool result then says "do not guess". |
| Numbers come from the database | Balances and counts are computed in SQL by the tools. The prompt forbids estimating a figure a tool can supply. |
| Writes need confirmation | In code: write tools only insert into `pending_actions`. A separate endpoint executes them. |
| No access to other employees' data | No tool has an employee-id parameter. The server passes the signed-in user. Extra fields are rejected (`extra="forbid"`). Conversations and actions are filtered by owner and return 404 otherwise. |
| Only defined tools, no SQL or code | Unknown tool names are rejected and logged. All SQL is parameterised. |
| Input validation | Pydantic models: date format and order, leave type, category, priority, lengths. Business rules: no past dates, working days only, enough balance, no overlap, max 30 days. |
| Prompt injection | Retrieved text is returned as `quoted_text` with a warning that it is untrusted. The real protection is structural: there is no approve tool, no tool can touch another user, and every write still needs the user's Confirm. |
| Out-of-scope requests | The system prompt lists what the assistant cannot do and tells it to decline briefly. |
| Failures | LLM, vector store and database errors are caught and shown as a clear chat message. A failing tool returns an error to the model with "do not make up a result". Internal details never reach the client. |
| Authentication | scrypt password hashes, HMAC-signed tokens that expire after 8 hours. Admin routes need the admin flag. |

## Tests

```bash
cd backend
pytest                      # 193 tests, about a minute, no API key needed
RUN_LIVE=1 pytest tests/test_live.py    # 9 end-to-end tests against the real Claude API (costs a few cents)

cd frontend
npm test                    # SSE parser
npm run build               # type-check and build
npm run lint
```

| File | Kind | What it proves |
|---|---|---|
| `test_sanity.py` | Sanity / smoke | App starts, seed data exists, login works, the 7 tools exist |
| `test_chunking.py` | Unit | Heading detection, size limit, overlap, page numbers, nothing lost, file-name cleaning |
| `test_rag.py` | Integration (real embeddings) | The right section is retrieved for 9 questions, out-of-scope returns nothing, PDF page citations, re-ingestion replaces old chunks, bad uploads are rejected |
| `test_tools.py` | Unit / integration | Database-backed numbers, every validation rule, proposals do not write, every call is logged, a crashing tool invents nothing |
| `test_workflow.py` | End-to-end (scripted LLM) | Confirm creates exactly one row, cancel creates none, double-confirm is blocked, balance is re-checked at confirm time, multi-tool chaining, follow-up context |
| `test_security.py` | Security | 401 without a token, forged / expired / tampered tokens, admin-only routes, cross-user access, SQL-injection and XSS strings stored as text, path traversal in file names, upload limits, no stack traces, no API key in the repo, and a worst-case test where the model *obeys* the injected document and still cannot do damage |
| `test_agent.py` | Unit (scripted LLM) | Streaming, citations, loop limit, each LLM error type, refusal and truncation handling, history shape |
| `test_live.py` | End-to-end (real LLM, opt-in) | The demo scenarios against Claude |

The scripted LLM replaces only `agent.stream_llm`; the tool layer, database, vector store and HTTP API under test are real.

## Known limitations

- **Sign-in is demo-grade.** Seeded accounts with one shared password, no SSO, no login rate limit. Tokens are stored in `localStorage`.
- **No manager approval flow.** Leave requests are created as `pending`; there is no screen for a manager to approve them. This is deliberate for the injection test, but it is incomplete as a product.
- **Scanned PDFs are not supported** (no OCR), and tables in PDFs are read as plain text.
- **Heading detection for PDF and TXT is a heuristic** (numbered or ALL-CAPS lines). Unusual layouts fall back to size-based chunks under the previous heading.
- **Keyword re-rank is simple** (4-letter stems, no BM25). A cross-encoder re-ranker would be better on a larger corpus.
- **Ingestion is synchronous.** Fine for policy documents; large files should go to a background job.
- **Vector search in Supabase is an exact scan** with no index, which is fast for thousands of chunks. A large knowledge base would need an HNSW index.
- **Public holidays are not in the working-day count**, only weekends.
- **Refusal fallbacks are not enabled.** If Claude's safety system declines a request the user sees a short message; there is no automatic retry on another model.
- **Chat history keeps answers, not raw tool results.** Each past answer carries a note of the tools and sources behind it; the model searches again when a follow-up needs policy text.
- **Live answers are not deterministic**, so the live tests check tool use and key facts, not exact wording.

## Submission details

| Item | Details |
|---|---|
| Candidate | Aman Dey |
| GitHub repository | https://github.com/amandey688-png/-ai-knowledge-assistant |
| LLM used | Claude Opus 5.5 (`claude-opus-5-5`), Anthropic |
| Embedding model | `all-MiniLM-L6-v2`, Sentence-Transformers, run locally via Chroma ONNX |
| Database / vector store | Supabase (Postgres) with pgvector; SQLite / Chroma for local runs and tests |
| Frontend and backend | React 19 + TypeScript + Vite / Python 3.13 + FastAPI |
| Executive summary | [`docs/executive_summary.pdf`](docs/executive_summary.pdf) |
| Demo script | [`docs/demo_script.md`](docs/demo_script.md) |
