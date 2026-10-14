"""
Tests for knowledge_service — PDF extraction, chapter detection, chunking.

The PyMuPDF/PyPDF2 layer is faked so these run without any real PDF and
without loading FAISS or the embedding model.
"""

import sys
import types

import pytest

from veronica.learning import knowledge_service as ks


# ---------------------------------------------------------------------------
# Fakes for the PDF backends
# ---------------------------------------------------------------------------

class _FakePage:
    def __init__(self, text):
        self._text = text

    def get_text(self, _mode="text"):       # PyMuPDF interface
        return self._text

    def extract_text(self):                 # PyPDF2 interface
        return self._text


class _FakeDoc:
    """Stands in for a fitz document, tracking whether it was closed."""

    def __init__(self, pages, fail_at=None, page_count=None):
        self._pages = [_FakePage(t) for t in pages]
        self._fail_at = fail_at
        self.page_count = len(pages) if page_count is None else page_count
        self.closed = False

    def __iter__(self):
        for i, page in enumerate(self._pages):
            if self._fail_at is not None and i == self._fail_at:
                raise RuntimeError("simulated PyMuPDF failure")
            yield page

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.closed = True
        return False

    def close(self):
        self.closed = True


@pytest.fixture
def fake_fitz(monkeypatch):
    """Install a fake fitz.open; returns a setter for the document to serve."""
    holder = {}

    def _install(pages, fail_at=None, page_count=None):
        doc = _FakeDoc(pages, fail_at=fail_at, page_count=page_count)
        holder["doc"] = doc
        monkeypatch.setattr(ks.fitz, "open", lambda *a, **k: doc)
        return doc

    return _install


@pytest.fixture
def fake_pypdf2(monkeypatch):
    """Install a fake PyPDF2 module (imported lazily inside the function)."""

    def _install(pages):
        module = types.ModuleType("PyPDF2")

        class _Reader:
            def __init__(self, _fh):
                self.pages = [_FakePage(t) for t in pages]

        module.PdfReader = _Reader
        monkeypatch.setitem(sys.modules, "PyPDF2", module)
        return module

    return _install


# ---------------------------------------------------------------------------
# _extract_pdf_text
# ---------------------------------------------------------------------------

def test_extract_returns_one_by_one_indexed_entry_per_page(fake_fitz, tmp_path):
    fake_fitz(["first", "second", "third"])
    pdf = tmp_path / "b.pdf"
    pdf.write_bytes(b"%PDF-")

    pages = ks._extract_pdf_text(str(pdf))

    assert [p["page"] for p in pages] == [1, 2, 3]
    assert pages[0]["text"] == "first"


def test_extract_skips_blank_pages(fake_fitz, tmp_path):
    fake_fitz(["real text", "   ", "", "more text"])
    pdf = tmp_path / "b.pdf"
    pdf.write_bytes(b"%PDF-")

    pages = ks._extract_pdf_text(str(pdf))

    assert [p["page"] for p in pages] == [1, 4], "blank pages dropped, numbers kept"


def test_extract_closes_document_on_success(fake_fitz, tmp_path):
    doc = fake_fitz(["a", "b"])
    pdf = tmp_path / "b.pdf"
    pdf.write_bytes(b"%PDF-")

    ks._extract_pdf_text(str(pdf))

    assert doc.closed is True


def test_extract_closes_document_even_when_extraction_fails(fake_fitz, fake_pypdf2, tmp_path):
    """
    A mid-loop failure must still release the handle. On Windows a leaked
    handle keeps the PDF locked, so a later re-ingest or delete fails.
    """
    doc = fake_fitz(["a", "b", "c"], fail_at=1)
    fake_pypdf2(["fallback"])
    pdf = tmp_path / "b.pdf"
    pdf.write_bytes(b"%PDF-")

    ks._extract_pdf_text(str(pdf))

    assert doc.closed is True, "document handle leaked on the error path"


def test_partial_pymupdf_failure_does_not_duplicate_pages(fake_fitz, fake_pypdf2, tmp_path):
    """
    PyMuPDF yields page 1, then fails. The PyPDF2 fallback re-reads the whole
    document. Its results must replace the partial ones, not append to them.
    """
    fake_fitz(["page one", "page two", "page three"], fail_at=1)
    fake_pypdf2(["page one", "page two", "page three"])
    pdf = tmp_path / "b.pdf"
    pdf.write_bytes(b"%PDF-")

    pages = ks._extract_pdf_text(str(pdf))

    assert [p["page"] for p in pages] == [1, 2, 3]
    texts = [p["text"] for p in pages]
    assert len(texts) == len(set(texts)), f"duplicate pages leaked through: {texts}"


def test_extract_returns_empty_when_both_backends_fail(fake_fitz, monkeypatch, tmp_path):
    fake_fitz(["a"], fail_at=0)
    monkeypatch.setitem(sys.modules, "PyPDF2", None)
    pdf = tmp_path / "b.pdf"
    pdf.write_bytes(b"%PDF-")

    assert ks._extract_pdf_text(str(pdf)) == []


# ---------------------------------------------------------------------------
# _pdf_page_count
# ---------------------------------------------------------------------------

def test_page_count_reports_true_document_length(fake_fitz, tmp_path):
    """
    A book ending in image-only pages still has those pages. The count must
    come from the document, not from the last page that happened to yield text.
    """
    fake_fitz(["text", "text", "", ""], page_count=4)
    pdf = tmp_path / "b.pdf"
    pdf.write_bytes(b"%PDF-")

    extracted = ks._extract_pdf_text(str(pdf))

    assert extracted[-1]["page"] == 2, "only two pages carry text"
    assert ks._pdf_page_count(str(pdf)) == 4, "but the book is four pages long"


def test_page_count_closes_the_document(fake_fitz, tmp_path):
    doc = fake_fitz(["a", "b"], page_count=2)
    pdf = tmp_path / "b.pdf"
    pdf.write_bytes(b"%PDF-")

    ks._pdf_page_count(str(pdf))

    assert doc.closed is True


def test_page_count_returns_fallback_when_unreadable(monkeypatch, tmp_path):
    def _boom(*_a, **_k):
        raise RuntimeError("unreadable pdf")

    monkeypatch.setattr(ks.fitz, "open", _boom)

    assert ks._pdf_page_count(str(tmp_path / "b.pdf"), fallback=7) == 7


def test_page_count_fallback_defaults_to_zero(monkeypatch, tmp_path):
    monkeypatch.setattr(ks.fitz, "open", lambda *a, **k: (_ for _ in ()).throw(RuntimeError()))

    assert ks._pdf_page_count(str(tmp_path / "b.pdf")) == 0


# ---------------------------------------------------------------------------
# _detect_chapters
# ---------------------------------------------------------------------------

def test_detect_chapters_finds_headings_in_document_order():
    text = "Chapter 1: Beginnings\nbody\nChapter 2: The Middle\nbody\nChapter 3: The End\n"

    assert ks._detect_chapters(text) == [
        "Chapter 1: Beginnings",
        "Chapter 2: The Middle",
        "Chapter 3: The End",
    ]


def test_detect_chapters_deduplicates_case_insensitively():
    """A heading repeated in a running header must appear once."""
    text = "Chapter 1: Intro\nbody\nCHAPTER 1: INTRO\nmore body\n"

    chapters = ks._detect_chapters(text)

    assert len(chapters) == 1


def test_detect_chapters_ignores_very_short_headings():
    text = "1. Ab\nbody\n"

    assert ks._detect_chapters(text) == []


def test_detect_chapters_returns_empty_for_unstructured_text():
    assert ks._detect_chapters("just some prose with no headings at all") == []


def test_detect_chapters_handles_numbered_sections():
    text = "1.1 Getting Started\nbody\n1.2 Going Further\nbody\n"

    assert ks._detect_chapters(text) == ["1.1 Getting Started", "1.2 Going Further"]


def test_detect_chapters_headings_never_span_lines():
    """
    Regression: `\\s` inside the heading character classes also matched "\\n",
    so a heading ran past its own line and absorbed the paragraph beneath it.
    """
    text = (
        "Chapter 1: The Start\n"
        "This is body text that must not become part of the heading.\n"
        "1.1 A Subsection Here\n"
        "More body text underneath.\n"
    )

    for heading in ks._detect_chapters(text):
        assert "\n" not in heading, f"heading spans lines: {heading!r}"


def test_detect_chapters_handles_crlf_line_endings():
    """PDFs extracted on Windows frequently carry \\r\\n."""
    text = "Chapter 1: The Start\r\nbody\r\nChapter 2: The End\r\nbody\r\n"

    chapters = ks._detect_chapters(text)

    assert chapters == ["Chapter 1: The Start", "Chapter 2: The End"]
    for heading in chapters:
        assert "\r" not in heading and "\n" not in heading


def test_current_chapter_not_confused_by_multiline_heading():
    """
    With headings that leaked body text, _current_chapter's substring lookup
    would fail to match and silently return the wrong chapter.
    """
    text = "Chapter 1: Alpha\nbody one\nChapter 2: Beta\nbody two\n"
    chapters = ks._detect_chapters(text)

    seen = "Chapter 1: Alpha\nbody one\n"
    assert ks._current_chapter(seen, chapters) == "Chapter 1: Alpha"


# ---------------------------------------------------------------------------
# _current_chapter
# ---------------------------------------------------------------------------

def test_current_chapter_returns_most_recent_heading():
    chapters = ["Chapter 1: A", "Chapter 2: B"]
    seen = "Chapter 1: A\nbody\nChapter 2: B\nbody so far"

    assert ks._current_chapter(seen, chapters) == "Chapter 2: B"


def test_current_chapter_empty_before_any_heading():
    assert ks._current_chapter("preface text", ["Chapter 1: A"]) == ""


def test_current_chapter_empty_when_no_chapters_detected():
    assert ks._current_chapter("anything at all", []) == ""


# ---------------------------------------------------------------------------
# Books registry
# ---------------------------------------------------------------------------

def test_find_book_is_case_and_whitespace_insensitive():
    books = [{"name": "Atomic Habits"}, {"name": "Deep Work"}]

    assert ks._find_book(books, "  atomic habits  ")["name"] == "Atomic Habits"
    assert ks._find_book(books, "DEEP WORK")["name"] == "Deep Work"


def test_find_book_returns_none_when_absent():
    assert ks._find_book([{"name": "Deep Work"}], "Missing Title") is None


def test_find_book_tolerates_entries_without_a_name():
    assert ks._find_book([{}, {"name": "Deep Work"}], "deep work") is not None


def test_books_registry_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(ks, "_BOOKS_JSON", tmp_path / "books.json")
    books = [{"name": "Deep Work", "pages": 300}]

    ks._save_books_registry(books)

    assert ks._load_books_registry() == books


def test_load_books_registry_empty_when_file_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(ks, "_BOOKS_JSON", tmp_path / "nope.json")

    assert ks._load_books_registry() == []


def test_load_books_registry_survives_corrupt_json(tmp_path, monkeypatch):
    path = tmp_path / "books.json"
    path.write_text("{broken", encoding="utf-8")
    monkeypatch.setattr(ks, "_BOOKS_JSON", path)

    assert ks._load_books_registry() == []


# ---------------------------------------------------------------------------
# Chunking configuration
# ---------------------------------------------------------------------------

def test_chunk_overlap_is_smaller_than_chunk_size():
    """An overlap >= size makes RecursiveCharacterTextSplitter raise."""
    assert ks._CHUNK_OVERLAP < ks._CHUNK_SIZE
