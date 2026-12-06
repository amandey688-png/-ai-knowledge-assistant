"""Knowledge base: parse -> clean -> chunk -> embed -> store, and top-k retrieval.

Embeddings: all-MiniLM-L6-v2 (ONNX, runs locally, 384 dimensions).
Vector store: pgvector in Supabase when DATABASE_URL is set, otherwise Chroma on disk. Cosine distance.
"""
import io
import re
from pathlib import Path

import chromadb

from . import config, db


class IngestError(Exception):
    """Raised with a message that is safe to show to the user."""


# ---------- vector store ----------
# Supabase / Postgres: chunks and embeddings are rows in the `chunks` table (pgvector).
# SQLite (local development and tests): chunks live in a Chroma folder on disk.

_client = None
_embedder = None


def collection():
    global _client
    if _client is None:
        config.CHROMA_DIR.mkdir(parents=True, exist_ok=True)
        _client = chromadb.PersistentClient(path=str(config.CHROMA_DIR))
    return _client.get_or_create_collection(
        config.COLLECTION, configuration={"hnsw": {"space": "cosine"}})


def embed(texts: list[str]) -> list[str]:
    """Embeds texts with the same local model Chroma uses; returns pgvector literals like '[0.1,0.2]'."""
    global _embedder
    if _embedder is None:
        from chromadb.utils import embedding_functions
        _embedder = embedding_functions.DefaultEmbeddingFunction()
    return ["[" + ",".join(f"{float(x):.7f}" for x in vector) + "]" for vector in _embedder(texts)]


def reset_index() -> None:
    """Removes every chunk. Used when the documents table has been wiped."""
    if db.IS_POSTGRES:
        with db.connect() as conn:
            conn.execute("DELETE FROM chunks")
        return
    collection()
    _client.delete_collection(config.COLLECTION)


# ---------- parsing ----------

def extract_pages(filename: str, data: bytes) -> list[tuple[int | None, str]]:
    """Returns [(page_number or None, text)]. Headings are normalised to Markdown '# ' lines."""
    ext = Path(filename).suffix.lower()
    try:
        if ext == ".pdf":
            from pypdf import PdfReader
            reader = PdfReader(io.BytesIO(data))
            return [(i + 1, _mark_plain_headings(page.extract_text() or ""))
                    for i, page in enumerate(reader.pages)]
        if ext == ".docx":
            from docx import Document
            lines = []
            for p in Document(io.BytesIO(data)).paragraphs:
                is_heading = p.style is not None and p.style.name.lower().startswith(("heading", "title"))
                lines.append(f"# {p.text}" if is_heading and p.text.strip() else p.text)
            return [(None, "\n\n".join(lines))]
        text = data.decode("utf-8", errors="replace")
        return [(None, text if ext == ".md" else _mark_plain_headings(text))]
    except IngestError:
        raise
    except Exception as exc:  # corrupt or password-protected file
        raise IngestError(f"Could not read this {ext} file. It may be corrupt or protected.") from exc


# "2.1 Casual Leave" (section number, capitalised, no sentence punctuation) or an ALL CAPS line.
_PLAIN_HEADING = re.compile(r"^(\d+(\.\d+)*\s+[A-Z][^.!?:]{2,70}|[A-Z][A-Z0-9 &/,\-]{4,70})$")


def _mark_plain_headings(text: str) -> str:
    """PDF and TXT have no heading markup, so detect heading-looking lines and mark them."""
    out = []
    for line in text.splitlines():
        stripped = line.strip()
        out.append(f"\n# {stripped}\n" if _PLAIN_HEADING.match(stripped) else line)
    return "\n".join(out)


def clean(text: str) -> str:
    text = text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" ?\n ?", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


# ---------- chunking ----------

_HEADING = re.compile(r"^#{1,6}\s+(.*\S)\s*$")


def _split_long(text: str, size: int) -> list[str]:
    """Splits one over-long paragraph at sentence ends, falling back to hard cuts."""
    pieces, current = [], ""
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        while len(sentence) > size:
            pieces.append(sentence[:size])
            sentence = sentence[size:]
        if current and len(current) + 1 + len(sentence) > size:
            pieces.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    if current:
        pieces.append(current)
    return pieces


def _tail(text: str, overlap: int) -> str:
    """The last `overlap` characters of a chunk, starting at a word boundary."""
    if overlap <= 0 or len(text) <= overlap:
        return ""
    tail = text[-overlap:]
    return tail[tail.find(" ") + 1:] if " " in tail else tail


def chunk_pages(pages: list[tuple[int | None, str]], size: int = config.CHUNK_SIZE,
                overlap: int = config.CHUNK_OVERLAP) -> list[dict]:
    """Heading-aware chunking.

    A chunk never crosses a heading or a page, so every chunk has exactly one section and
    page to cite. Inside a section, paragraphs are packed up to `size` characters and the
    next chunk starts with the last `overlap` characters of the previous one.
    """
    chunks: list[dict] = []
    section = "Introduction"

    def flush(paragraphs: list[str], page):
        body, previous = "", ""
        units = [u for p in paragraphs for u in (_split_long(p, size) if len(p) > size else [p])]
        for unit in units:
            if body and len(body) + 2 + len(unit) > size:
                chunks.append({"section": section, "page": page, "text": body})
                previous = _tail(body, overlap)
                body = f"{previous} {unit}".strip() if previous else unit
            else:
                body = f"{body}\n\n{unit}" if body else unit
        if body and body != previous:
            chunks.append({"section": section, "page": page, "text": body})

    for page, raw in pages:
        paragraphs: list[str] = []
        for block in clean(raw).split("\n\n"):
            lines, kept = block.split("\n"), []
            for line in lines:
                heading = _HEADING.match(line)
                if heading:
                    if kept:
                        paragraphs.append(" ".join(kept))
                        kept = []
                    flush(paragraphs, page)
                    paragraphs = []
                    section = heading.group(1).strip("# ").strip()
                elif line.strip():
                    kept.append(line.strip())
            if kept:
                # keep Markdown list items on their own lines; join hard-wrapped prose
                joiner = "\n" if all(k.startswith(("-", "*", "|")) for k in kept) else " "
                paragraphs.append(joiner.join(kept))
        flush(paragraphs, page)
    return chunks


# ---------- ingestion ----------

def safe_filename(name: str) -> str:
    name = Path(name.replace("\\", "/")).name          # drop any directory part
    name = re.sub(r"[^A-Za-z0-9._ -]", "_", name).strip(" .")
    return name[:120]


def ingest(filename: str, data: bytes, uploaded_by: int | None) -> dict:
    """Indexes a new document, or replaces the chunks of an existing one with the same name.

    Searchable immediately afterwards: the store is queried live, so no restart is needed.
    """
    filename = safe_filename(filename)
    ext = Path(filename).suffix.lower()
    if not filename or ext not in config.ALLOWED_EXTENSIONS:
        raise IngestError("Unsupported file type. Upload a PDF, DOCX, TXT or MD file.")
    if not data:
        raise IngestError("The file is empty.")
    if len(data) > config.MAX_UPLOAD_BYTES:
        raise IngestError(f"The file is larger than {config.MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")

    # Parse and chunk before touching the old version, so a bad upload never destroys a good index.
    pages = extract_pages(filename, data)
    chunks = chunk_pages(pages)
    if not chunks:
        raise IngestError("No readable text found. Scanned PDFs without a text layer are not supported.")

    # Title = the document's first heading, else the file name.
    first = re.search(r"^#{1,6}\s+(.*\S)", "\n".join(text for _, text in pages), re.M)
    title = first.group(1) if first else Path(filename).stem.replace("_", " ").replace("-", " ")
    title = (title.title() if title.isupper() or title.islower() else title)[:100]
    uploaded_at = db.now()
    with db.connect() as conn:
        existing = conn.execute("SELECT id, version FROM documents WHERE filename = ?", (filename,)).fetchone()
        if existing:
            doc_id, version = existing["id"], existing["version"] + 1
        else:
            doc_id = db.insert(conn,
                "INSERT INTO documents (filename, title, file_type, status, uploaded_by, uploaded_at) "
                "VALUES (?,?,?,?,?,?)", (filename, title, ext[1:], "indexed", uploaded_by, uploaded_at))
            version = 1
        ids = [f"{doc_id}:{version}:{i}" for i in range(len(chunks))]
        # the heading is embedded with the text so short sections still match their topic
        texts = [f"{title} - {c['section']}\n{c['text']}" for c in chunks]
        metas = [{"doc_id": doc_id, "document": title, "filename": filename,
                  "section": c["section"], "page": c["page"] or 0,
                  "chunk_index": i, "uploaded_at": uploaded_at} for i, c in enumerate(chunks)]
        try:
            if db.IS_POSTGRES:
                vectors = embed(texts)
            else:
                col = collection()
                col.delete(where={"doc_id": doc_id})
                col.add(ids=ids, documents=texts, metadatas=metas)
        except Exception as exc:
            conn.execute("UPDATE documents SET status='failed', error=?, chunk_count=0 WHERE id=?",
                         ("Vector store error while indexing.", doc_id))
            conn.commit()
            raise IngestError("The vector store failed while indexing this file. Try again.") from exc
        if db.IS_POSTGRES:
            # Same transaction as the documents row: a failure rolls back and keeps the old version.
            conn.execute("DELETE FROM chunks WHERE doc_id = ?", (doc_id,))
            for chunk_id, text, meta, vector in zip(ids, texts, metas, vectors):
                conn.execute(
                    "INSERT INTO chunks (id, doc_id, document, filename, section, page, chunk_index, "
                    "uploaded_at, text, embedding) VALUES (?,?,?,?,?,?,?,?,?,?::extensions.vector)",
                    (chunk_id, doc_id, title, filename, meta["section"], meta["page"], meta["chunk_index"],
                     uploaded_at, text, vector))
            conn.execute("DELETE FROM document_files WHERE doc_id = ?", (doc_id,))
            conn.execute("INSERT INTO document_files (doc_id, content) VALUES (?,?)", (doc_id, data))
        conn.execute(
            "UPDATE documents SET title=?, file_type=?, version=?, chunk_count=?, status='indexed', "
            "error=NULL, uploaded_by=?, uploaded_at=? WHERE id=?",
            (title, ext[1:], version, len(chunks), uploaded_by, uploaded_at, doc_id))
        conn.execute("DELETE FROM document_text WHERE doc_id = ?", (doc_id,))
        conn.execute("INSERT INTO document_text (doc_id, content) VALUES (?,?)",
                     (doc_id, "\n\n".join(clean(text) for _, text in pages)))
        return dict(conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone())


def delete_document(doc_id: int) -> bool:
    with db.connect() as conn:
        if not conn.execute("SELECT 1 FROM documents WHERE id = ?", (doc_id,)).fetchone():
            return False
        if not db.IS_POSTGRES:  # on Postgres the chunks go with the document (ON DELETE CASCADE)
            collection().delete(where={"doc_id": doc_id})
        conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
    return True


# ---------- retrieval ----------

_STOPWORDS = set("a an and are as at be by can could do does for from how i if in is it many me much my of on "
                 "or our please should that the their there this to was we what when where which who will with "
                 "would you your".split())


def _keywords(text: str) -> set[str]:
    """Lower-cased word stems (first 4 letters) without stopwords: 'carried' and 'carry' both give 'carr'."""
    return {w[:4] for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in _STOPWORDS and len(w) > 1}


def _candidates(query: str) -> list[tuple[str, dict, float]]:
    """The nearest chunks by cosine distance: [(text, metadata, distance)]."""
    if db.IS_POSTGRES:
        with db.connect(read_only=True) as conn:
            found = db.rows(conn.execute(
                "SELECT text, document, filename, section, page, "
                "embedding OPERATOR(extensions.<=>) ?::extensions.vector AS distance "
                "FROM chunks ORDER BY distance LIMIT ?", (embed([query])[0], config.CANDIDATES)))
        return [(r["text"], r, r["distance"]) for r in found]
    col = collection()
    if col.count() == 0:
        return []
    res = col.query(query_texts=[query], n_results=min(config.CANDIDATES, col.count()))
    return list(zip(res["documents"][0], res["metadatas"][0], res["distances"][0]))


def search(query: str, k: int = config.TOP_K, min_score: float = config.MIN_SCORE) -> list[dict]:
    """Hybrid retrieval: vector search for candidates, then a keyword-overlap re-rank.

    score = cosine similarity + KEYWORD_WEIGHT * (share of query keywords found in the chunk)
    Chunks scoring below min_score are dropped. An empty list means "the knowledge base does
    not cover this", and the agent then says so instead of guessing.
    """
    wanted = _keywords(query)
    hits = []
    for text, meta, distance in _candidates(query):
        overlap = len(wanted & _keywords(text)) / len(wanted) if wanted else 0
        score = (1 - distance) + config.KEYWORD_WEIGHT * overlap
        if score >= min_score:
            hits.append({"document": meta["document"], "filename": meta["filename"],
                         "section": meta["section"], "page": meta["page"] or None,
                         "text": text.split("\n", 1)[-1], "score": round(score, 3)})
    return sorted(hits, key=lambda h: h["score"], reverse=True)[:k]
