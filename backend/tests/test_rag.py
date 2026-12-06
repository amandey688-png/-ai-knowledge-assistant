"""Retrieval quality, citations, ingestion errors and re-ingestion. Uses the real embedding model."""
import pytest

from app import config, rag
from conftest import count


@pytest.mark.parametrize("question,document,section,fact", [
    ("How many casual leaves am I entitled to in a year?", "Leave Policy", "Casual leave", "12 days"),
    ("Can I carry forward my remaining leaves to next year?", "Leave Policy", "leave", "carried forward"),
    ("What is the reimbursement limit for travel?", "Travel And Reimbursement Policy", "", "INR"),
    ("hotel limit per night in Mumbai", "Travel And Reimbursement Policy", "Hotel", "INR 6,000"),
    ("How often must I change my password?", "IT Usage Policy", "Passwords", "90 days"),
    ("What is the gift limit from vendors?", "Code of Conduct", "Gifts", "INR 2,000"),
    ("When is salary credited?", "Onboarding Guide", "Salary", "last working day"),
    ("My laptop is not charging, what should I do?", "IT Usage Policy", "Laptops", "IT ticket"),
    ("How long is maternity leave?", "Leave Policy", "Parental", "26 weeks"),
])
def test_question_finds_the_right_section(question, document, section, fact):
    top = rag.search(question)[0]
    assert top["document"] == document
    assert section in top["section"]
    assert fact in top["text"]


@pytest.mark.parametrize("question", [
    "What is the weather in Paris?",
    "Who won the cricket world cup?",
    "Write me a python script",
    "Tell me a joke",
    "stock option vesting schedule",
])
def test_out_of_scope_question_finds_nothing(question):
    assert rag.search(question) == []


def test_results_are_capped_at_top_k_and_sorted():
    hits = rag.search("leave policy days per year")
    assert 0 < len(hits) <= config.TOP_K
    assert [h["score"] for h in hits] == sorted((h["score"] for h in hits), reverse=True)


def test_pdf_citation_carries_the_page_number():
    assert rag.search("hotel limit per night in metro cities")[0]["page"] == 1
    assert rag.search("deadline for submitting an expense claim")[0]["page"] == 2


def test_every_hit_has_citation_fields():
    for hit in rag.search("casual leave"):
        assert hit["document"] and hit["section"] and hit["filename"] and hit["text"]


def test_new_document_is_searchable_immediately_and_reingestion_replaces_it():
    question = "work from home internet allowance"
    assert not any("Remote Work" in h["document"] for h in rag.search(question))
    try:
        v1 = rag.ingest("remote_work_policy.md", b"# Remote Work Policy\n\n## Internet allowance\n\n"
                        b"Employees working from home receive an internet allowance of INR 1,000 per month.", 1)
        assert (v1["version"], v1["status"], v1["chunk_count"]) == (1, "indexed", 1)
        assert "INR 1,000" in rag.search(question)[0]["text"]

        v2 = rag.ingest("remote_work_policy.md", b"# Remote Work Policy\n\n## Internet allowance\n\n"
                        b"Employees working from home receive an internet allowance of INR 1,500 per month.", 1)
        assert v2["id"] == v1["id"] and v2["version"] == 2
        texts = " ".join(h["text"] for h in rag.search(question))
        assert "INR 1,500" in texts and "INR 1,000" not in texts, "old chunks must be gone"
        assert count("documents", "filename = 'remote_work_policy.md'") == 1
    finally:
        rag.delete_document(v1["id"])
    assert not any("Remote Work" in h["document"] for h in rag.search(question))


def test_a_bad_reupload_keeps_the_old_index():
    doc = rag.ingest("keep_me.pdf.md", b"# Keep Me\n\nThe quarterly townhall is held in the Jupiter auditorium.", 1)
    try:
        with pytest.raises(rag.IngestError):
            rag.ingest("keep_me.pdf.md", b"   \n ", 1)
        assert "Jupiter" in rag.search("where is the quarterly townhall held")[0]["text"]
    finally:
        rag.delete_document(doc["id"])


@pytest.mark.parametrize("filename,data,message", [
    ("malware.exe", b"MZ", "Unsupported file type"),
    ("notes", b"text", "Unsupported file type"),
    ("empty.txt", b"", "empty"),
    ("blank.md", b"  \n\n ", "No readable text"),
    ("broken.pdf", b"this is not a pdf", "Could not read"),
    ("broken.docx", b"this is not a docx", "Could not read"),
])
def test_bad_uploads_are_rejected_with_a_clear_message(filename, data, message):
    before = count("documents")
    with pytest.raises(rag.IngestError, match=message):
        rag.ingest(filename, data, 1)
    assert count("documents") == before


def test_oversized_upload_is_rejected(monkeypatch):
    monkeypatch.setattr(config, "MAX_UPLOAD_BYTES", 10)
    with pytest.raises(rag.IngestError, match="larger than"):
        rag.ingest("big.txt", b"x" * 11, 1)


def test_delete_unknown_document():
    assert rag.delete_document(999999) is False
