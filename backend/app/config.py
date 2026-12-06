"""All settings in one place. Secrets come from the environment (backend/.env), never from code."""
import os
import secrets
from pathlib import Path
from urllib.parse import quote, unquote

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DATA_DIR = Path(os.getenv("DATA_DIR", BASE_DIR / "data"))
DB_PATH = DATA_DIR / "app.db"
CHROMA_DIR = DATA_DIR / "chroma"
SAMPLE_DOCS_DIR = BASE_DIR / "sample_docs"
# Postgres connection string (Supabase). Empty = use the local SQLite file instead.
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
if "@" in DATABASE_URL:
    # A password pasted as-is may contain @ : / # which break the URI, so percent-encode it.
    _creds, _host = DATABASE_URL.rsplit("@", 1)
    _scheme, _, _userpass = _creds.partition("://")
    _user, _, _password = _userpass.partition(":")
    DATABASE_URL = f"{_scheme}://{_user}:{quote(unquote(_password), safe='')}@{_host}"

# LLM
MODEL = os.getenv("ANTHROPIC_MODEL", "claude-opus-5-5")
EFFORT = os.getenv("ANTHROPIC_EFFORT", "medium")
MAX_TOKENS = 16000
MAX_AGENT_STEPS = 8          # LLM round-trips per user message; stops runaway tool loops
HISTORY_MESSAGES = 20        # past messages sent to the model for follow-up context

# Auth
SECRET_KEY = os.getenv("SECRET_KEY") or secrets.token_hex(32)
TOKEN_TTL_SECONDS = 8 * 3600
DEMO_MODE = os.getenv("DEMO_MODE", "true").lower() == "true"

# RAG (reasoning for each value is in the README)
CHUNK_SIZE = 800             # characters
CHUNK_OVERLAP = 150          # characters
TOP_K = 4
CANDIDATES = 12              # vector-search candidates that go into the keyword re-rank
KEYWORD_WEIGHT = 0.25        # how much keyword overlap adds to cosine similarity
MIN_SCORE = 0.40             # chunks scoring below this are dropped (tuned on the test questions)
COLLECTION = "policies"

# Input limits
ALLOWED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_MESSAGE_CHARS = 2000
