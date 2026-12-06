"""Unit tests for text cleaning, heading detection and chunking."""
import pytest

from app import rag

DOC = """# Policy

Intro paragraph.

## 1. First

""" + " ".join(f"Sentence number {i} about the first topic." for i in range(60)) + """

## 2. Second

Short section.
"""


def chunks_of(text, **kw):
    return rag.chunk_pages([(None, text)], **kw)


def test_sections_come_from_headings():
    assert [c["section"] for c in chunks_of("# A\n\none\n\n## B\n\ntwo")] == ["A", "B"]


def test_a_chunk_never_crosses_a_heading():
    for chunk in chunks_of(DOC):
        if chunk["section"] == "2. Second":
            assert chunk["text"] == "Short section."
        assert "Short section." not in chunk["text"] or chunk["section"] == "2. Second"


def test_chunks_respect_the_size_limit():
    chunks = chunks_of(DOC, size=300, overlap=60)
    assert len(chunks) > 5
    assert all(len(c["text"]) <= 300 + 60 + 1 for c in chunks)


def test_consecutive_chunks_overlap():
    first, second = [c["text"] for c in chunks_of(DOC, size=300, overlap=60) if c["section"] == "1. First"][:2]
    shared = second[:40]
    assert shared in first, "the next chunk should start with the tail of the previous one"


def test_no_overlap_when_disabled():
    first, second = [c["text"] for c in chunks_of(DOC, size=300, overlap=0) if c["section"] == "1. First"][:2]
    assert second[:30] not in first


def test_text_without_sentence_breaks_is_still_split():
    chunks = chunks_of("# H\n\n" + "x" * 2500, size=800, overlap=0)
    assert len(chunks) >= 3 and all(len(c["text"]) <= 800 for c in chunks)


def test_nothing_is_lost():
    words = set(DOC.replace("#", "").split())
    chunked = set(" ".join(c["text"] + " " + c["section"] for c in chunks_of(DOC, size=300, overlap=60)).split())
    assert words <= chunked


def test_page_numbers_are_kept():
    chunks = rag.chunk_pages([(1, "# A\n\npage one text"), (2, "page two text")])
    assert [(c["page"], c["section"]) for c in chunks] == [(1, "A"), (2, "A")]


def test_list_items_stay_on_their_own_lines():
    chunk = chunks_of("# H\n\n- one\n- two")[0]
    assert chunk["text"] == "- one\n- two"


@pytest.mark.parametrize("text", ["", "   \n\n  ", "# Only a heading"])
def test_empty_input_gives_no_chunks(text):
    assert chunks_of(text) == []


def test_clean_normalises_whitespace():
    assert rag.clean("a\x00  b\r\n\r\n\r\n\r\nc \n d") == "a b\n\nc\nd"


@pytest.mark.parametrize("line,is_heading", [
    ("2 Air and rail travel", True),
    ("2.1 Casual Leave", True),
    ("ONBOARDING GUIDE", True),
    ("30 days of the trip end date.", False),
    ("1. Submit the form within a week", False),
    ("Claims must be submitted within 30 days", False),
    ("head before booking.", False),
])
def test_plain_text_heading_detection(line, is_heading):
    assert rag._mark_plain_headings(line).strip().startswith("# ") is is_heading


@pytest.mark.parametrize("name,expected", [
    ("../../etc/passwd.md", "passwd.md"),
    ("C:\\Windows\\system32\\evil.txt", "evil.txt"),
    ("my <script>.pdf", "my _script_.pdf"),
    ("...", ""),
])
def test_safe_filename(name, expected):
    assert rag.safe_filename(name) == expected
