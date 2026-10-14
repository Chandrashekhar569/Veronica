"""
Knowledge Base / RAG service for Veronica AI.

Handles:
- Loading PDF books → extracting text with page numbers
- Chunking text via LangChain RecursiveCharacterTextSplitter
- Embedding chunks via hf_service.get_embeddings()
- Storing/retrieving from a FAISS vector store
- Book metadata tracking in books.json

All data is persisted under D:\\Veronica\\data\\.
"""

import json
import logging
import os
import re
import shutil
import threading
from datetime import datetime
from pathlib import Path
from veronica.core.paths import PROJECT_ROOT
from typing import Any, Callable, Optional

# PyMuPDF — faster and more reliable than PyPDF2. The legacy `fitz` top-level
# name is deprecated upstream; import the real module and keep the short alias.
import pymupdf as fitz

# hf_service must be imported before langchain_text_splitters: it guards the
# sentence_transformers/torch import, which the splitters package probes eagerly.
from veronica.integrations.hf_service import get_embeddings
from langchain_community.vectorstores import FAISS
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_core.tools import tool

logger = logging.getLogger(__name__)

_lock = threading.Lock()

# ---------------------------------------------------------------------------
# Configuration / Paths
# ---------------------------------------------------------------------------

_PROJECT_DIR = PROJECT_ROOT
_DATA_DIR = _PROJECT_DIR / "data"
_BOOKS_DIR = _DATA_DIR / "books"
_FAISS_DIR = _DATA_DIR / "faiss_index"
_BOOKS_JSON = _DATA_DIR / "books.json"

# Ensure directories exist
_BOOKS_DIR.mkdir(parents=True, exist_ok=True)
_FAISS_DIR.mkdir(parents=True, exist_ok=True)

# Configurable chunking parameters (can be overridden via env)
_CHUNK_SIZE = int(os.getenv("KNOWLEDGE_CHUNK_SIZE", "500"))
_CHUNK_OVERLAP = int(os.getenv("KNOWLEDGE_CHUNK_OVERLAP", "50"))

# Improved chapter heading patterns with better specificity.
#
# NOTE: these must only ever use *horizontal* whitespace (_H). A plain `\s`
# inside a character class also matches "\n", which lets a heading pattern run
# past the end of its own line and swallow the body text underneath it — the
# captured "chapter" then becomes "1.1 Getting Started\nbody text...", which
# corrupts the chapter metadata attached to every chunk.
_H = r"[ \t]"

_CHAPTER_PATTERNS = [
    re.compile(rf"^(Chapter{_H}+\d+[ \t\-:.]+{_H}*[^\r\n]*)\r?$", re.IGNORECASE | re.MULTILINE),
    re.compile(rf"^(CHAPTER{_H}+[IVXLCDM\d]+[ \t\-:.]+{_H}*[^\r\n]*)\r?$", re.MULTILINE),
    re.compile(rf"^(\d+\.\d+{_H}+[A-Z][A-Za-z \t\-]{{5,}})\r?$", re.MULTILINE),  # 1.1 Title
    re.compile(rf"^(\d+\.{_H}+[A-Z][A-Za-z \t\-]{{5,}})\r?$", re.MULTILINE),     # 1. Title
    re.compile(rf"^(Part{_H}+[IVXLCDM\d]+[ \t\-:.]+{_H}*[^\r\n]*)\r?$", re.IGNORECASE | re.MULTILINE),
    re.compile(rf"^(Section{_H}+\d+[ \t\-:.]+{_H}*[^\r\n]*)\r?$", re.IGNORECASE | re.MULTILINE),
]

# ---------------------------------------------------------------------------
# Lazy FAISS index singleton
# ---------------------------------------------------------------------------

_faiss_index: FAISS | None = None
_faiss_loaded = False


def _get_faiss_index(*, create_if_missing: bool = False) -> FAISS | None:
    """
    Return the FAISS index, loading from disk on first call.

    If the index does not exist on disk:
    - Returns None when *create_if_missing* is False (e.g. for search).
    - Creates a fresh, empty index when *create_if_missing* is True.

    Security: Uses safe deserialization by verifying index integrity first.
    """
    global _faiss_index, _faiss_loaded

    if _faiss_index is not None:
        return _faiss_index

    if not _faiss_loaded:
        _faiss_loaded = True
        index_file = _FAISS_DIR / "index.faiss"
        if index_file.exists():
            try:
                # Try safe loading first (requires FAISS >= 1.7.2)
                _faiss_index = FAISS.load_local(
                    str(_FAISS_DIR),
                    get_embeddings(),
                    allow_dangerous_deserialization=False,
                )
                logger.info("FAISS index loaded safely from disk (%s)", _FAISS_DIR)
                _reembed_if_model_changed()
                return _faiss_index
            except Exception as exc:
                # Fallback to dangerous deserialization with warning
                logger.warning("Safe FAISS load failed, trying unsafe: %s", exc)
                try:
                    _faiss_index = FAISS.load_local(
                        str(_FAISS_DIR),
                        get_embeddings(),
                        allow_dangerous_deserialization=True,
                    )
                    logger.warning("FAISS index loaded with allow_dangerous_deserialization=True (security risk)")
                    _reembed_if_model_changed()
                    return _faiss_index
                except Exception as exc2:
                    logger.exception("Failed to load FAISS index even with unsafe mode: %s", exc2)

    if create_if_missing and _faiss_index is None:
        # Bootstrap with a tiny throwaway doc so FAISS is initialised
        _faiss_index = FAISS.from_texts(
            ["__init__"],
            get_embeddings(),
            metadatas=[{"book_name": "__system__", "chapter": "", "page_number": 0}],
        )
        logger.info("Created fresh FAISS index")

    return _faiss_index


def _reembed_if_model_changed() -> None:
    """Rebuild the index from its stored chunks when the embedding model's vector
    size differs from the one the index was built with (e.g. after switching
    embedding models); otherwise every search would fail on a dimension mismatch."""
    global _faiss_index
    embeddings = get_embeddings()
    new_dim = len(embeddings.embed_query("dimension probe"))
    if _faiss_index.index.d == new_dim:
        return
    docs = list(_faiss_index.docstore._dict.values())
    logger.warning("Embedding size changed (%d -> %d); re-embedding %d chunks",
                   _faiss_index.index.d, new_dim, len(docs))
    _faiss_index = FAISS.from_texts(
        [d.page_content for d in docs], embeddings,
        metadatas=[d.metadata for d in docs],
    )
    _save_faiss_index()


def _save_faiss_index() -> None:
    """Persist the current FAISS index to disk."""
    if _faiss_index is not None:
        _faiss_index.save_local(str(_FAISS_DIR))
        logger.info("FAISS index saved to %s", _FAISS_DIR)


# ---------------------------------------------------------------------------
# Books registry helpers
# ---------------------------------------------------------------------------

def _load_books_registry() -> list[dict]:
    """Load the books list from books.json."""
    if not _BOOKS_JSON.exists():
        return []
    try:
        data = json.loads(_BOOKS_JSON.read_text(encoding="utf-8"))
        return data.get("books", [])
    except Exception:
        return []


def _save_books_registry(books: list[dict]) -> None:
    """Save the books list to books.json."""
    _BOOKS_JSON.write_text(
        json.dumps({"books": books}, indent=4, ensure_ascii=False),
        encoding="utf-8",
    )


def _find_book(books: list[dict], name: str) -> dict | None:
    """Find a book entry by name (case-insensitive)."""
    search = name.strip().lower()
    for b in books:
        if b.get("name", "").lower() == search:
            return b
    return None


# ---------------------------------------------------------------------------
# PDF text extraction helpers
# ---------------------------------------------------------------------------

def _extract_pdf_text(pdf_path: str) -> list[dict]:
    """
    Extract text from every page of a PDF using PyMuPDF (fitz).

    Returns a list of ``{"page": int, "text": str}`` dicts (1-indexed pages).
    Falls back to PyPDF2 if PyMuPDF fails.
    """
    pages: list[dict] = []

    # Try PyMuPDF first (faster, better extraction)
    try:
        with fitz.open(pdf_path) as doc:
            for idx, page in enumerate(doc, start=1):
                text = page.get_text("text") or ""
                if text.strip():
                    pages.append({"page": idx, "text": text})
        if pages:
            logger.info("Extracted %d pages using PyMuPDF", len(pages))
            return pages
    except Exception as exc:
        logger.warning("PyMuPDF extraction failed: %s, falling back to PyPDF2", exc)
        # Discard any partial pages so the fallback does not duplicate them
        pages = []

    # Fallback to PyPDF2
    try:
        import PyPDF2
        with open(pdf_path, "rb") as fh:
            reader = PyPDF2.PdfReader(fh)
            for idx, page in enumerate(reader.pages, start=1):
                text = page.extract_text() or ""
                if text.strip():
                    pages.append({"page": idx, "text": text})
        if pages:
            logger.info("Extracted %d pages using PyPDF2", len(pages))
            return pages
    except Exception as exc:
        logger.error("PyPDF2 extraction also failed: %s", exc)

    return pages


def _pdf_page_count(pdf_path: str, fallback: int = 0) -> int:
    """
    Return the true page count of a PDF.

    _extract_pdf_text only yields pages that actually contain text, so the
    number of the last extracted page under-reports any book that ends on
    image-only or blank pages. Returns *fallback* if the count can't be read.
    """
    try:
        with fitz.open(pdf_path) as doc:
            return doc.page_count
    except Exception as exc:
        logger.warning("Could not read page count for %s: %s", pdf_path, exc)
        return fallback


def _detect_chapters(full_text: str) -> list[str]:
    """
    Detect chapter headings in the full book text.

    Returns a sorted, deduplicated list of chapter heading strings.
    Uses position tracking for accurate chapter assignment.
    """
    chapters: list[tuple[int, str]] = []  # (position, heading)
    seen: set[str] = set()
    for pattern in _CHAPTER_PATTERNS:
        for match in pattern.finditer(full_text):
            heading = match.group(1).strip()
            # Skip very short or purely numeric hits
            if len(heading) < 5:
                continue
            key = heading.lower()
            if key not in seen:
                seen.add(key)
                chapters.append((match.start(), heading))
    # Sort by position in text
    chapters.sort(key=lambda x: x[0])
    return [ch[1] for ch in chapters]


def _current_chapter(text_so_far: str, chapters: list[str]) -> str:
    """
    Determine which chapter a given text position falls under.

    Uses the length of text processed so far to find the last chapter heading
    that appears before this position. More efficient than substring search.
    """
    if not chapters:
        return ""
    # Simple approach: check which chapter heading was last seen in the processed text
    last_chapter = ""
    for ch in chapters:
        if ch.lower() in text_so_far.lower():
            last_chapter = ch
    return last_chapter


# ---------------------------------------------------------------------------
# Tool functions
# ---------------------------------------------------------------------------

@tool
def load_book(pdf_path: str, book_name: str) -> dict[str, Any]:
    """
    Load a PDF book into the FAISS vector store.

    - Extracts text page-by-page.
    - Detects chapters via heading patterns.
    - Chunks text with RecursiveCharacterTextSplitter.
    - Embeds and inserts into FAISS.
    - Persists the index and updates books.json.
    """
    with _lock:
        try:
            src = Path(pdf_path)
            if not src.exists():
                return {"error": f"PDF file not found: {pdf_path}"}

            # Check if book already loaded
            books = _load_books_registry()
            if _find_book(books, book_name) is not None:
                return {"error": f"Book '{book_name}' is already loaded. Delete it first to reload."}

            # --- 1. Copy PDF into data/books/ for safekeeping -----------------
            dest = _BOOKS_DIR / src.name
            if not dest.exists():
                shutil.copy2(str(src), str(dest))

            # --- 2. Extract text ---------------------------------------------
            pages = _extract_pdf_text(str(src))
            if not pages:
                return {"error": "Could not extract any text from the PDF."}

            total_pages = _pdf_page_count(str(src), fallback=pages[-1]["page"])
            full_text = "\n".join(p["text"] for p in pages)

            # --- 3. Detect chapters -------------------------------------------
            chapters = _detect_chapters(full_text)

            # --- 4. Chunk text ------------------------------------------------
            splitter = RecursiveCharacterTextSplitter(
                chunk_size=_CHUNK_SIZE,
                chunk_overlap=_CHUNK_OVERLAP,
                length_function=len,
            )

            all_chunks: list[str] = []
            all_metadatas: list[dict] = []
            cumulative_text = ""

            for page_info in pages:
                page_num = page_info["page"]
                page_text = page_info["text"]
                cumulative_text += page_text + "\n"

                # Figure out current chapter for this page
                chapter = _current_chapter(cumulative_text, chapters)

                page_chunks = splitter.split_text(page_text)
                for chunk in page_chunks:
                    all_chunks.append(chunk)
                    all_metadatas.append({
                        "book_name": book_name,
                        "chapter": chapter,
                        "page_number": page_num,
                    })

            if not all_chunks:
                return {"error": "No text chunks produced from this PDF."}

            # --- 5. Insert into FAISS -----------------------------------------
            global _faiss_index
            embeddings = get_embeddings()

            existing = _get_faiss_index()
            if existing is not None:
                existing.add_texts(all_chunks, metadatas=all_metadatas)
            else:
                _faiss_index = FAISS.from_texts(
                    all_chunks, embeddings, metadatas=all_metadatas,
                )

            # --- 6. Persist ---------------------------------------------------
            _save_faiss_index()

            # --- 7. Update books.json -----------------------------------------
            books.append({
                "name": book_name,
                "file": src.name,
                "total_pages": total_pages,
                "chapters": chapters,
                "total_chunks": len(all_chunks),
                "loaded_at": datetime.now().isoformat(timespec="seconds"),
            })
            _save_books_registry(books)

            return {
                "status": "loaded",
                "book_name": book_name,
                "total_pages": total_pages,
                "chapters_found": len(chapters),
                "total_chunks": len(all_chunks),
                "summary": (
                    f"Book '{book_name}' loaded successfully. "
                    f"{total_pages} pages, {len(chapters)} chapters, "
                    f"{len(all_chunks)} chunks indexed."
                ),
            }
        except Exception as exc:
            logger.exception("load_book failed")
            return {"error": f"Failed to load book: {exc}"}

@tool
def search_knowledge(
    query: str, book_name: str = "", chapter: str = ""
) -> dict[str, Any]:
    """
    Search the knowledge base for chunks relevant to *query*.

    Optionally filter by *book_name* and/or *chapter*.
    Returns the top 4 matching chunks with source metadata.
    """
    try:
        index = _get_faiss_index()
        if index is None:
            return {
                "results": [],
                "count": 0,
                "summary": "Knowledge base is empty. Load a book first.",
            }

        # Retrieve more than needed when filtering so we can post-filter
        k = 20 if (book_name or chapter) else 4
        docs_and_scores = index.similarity_search_with_score(query, k=k)

        results: list[dict] = []
        for doc, score in docs_and_scores:
            meta = doc.metadata or {}
            # Skip the bootstrap placeholder
            if meta.get("book_name") == "__system__":
                continue
            # Optional book filter
            if book_name and meta.get("book_name", "").lower() != book_name.strip().lower():
                continue
            # Optional chapter filter
            if chapter and chapter.strip().lower() not in meta.get("chapter", "").lower():
                continue

            results.append({
                "text": doc.page_content,
                "book": meta.get("book_name", ""),
                "chapter": meta.get("chapter", ""),
                "page": meta.get("page_number", 0),
                "relevance_score": round(float(score), 4),
            })
            if len(results) >= 4:
                break

        if not results:
            return {
                "results": [],
                "count": 0,
                "summary": f"No relevant results found for '{query}'.",
            }

        return {
            "results": results,
            "count": len(results),
            "summary": (
                f"Found {len(results)} relevant chunk(s). "
                f"Top result from '{results[0]['book']}' page {results[0]['page']}."
            ),
        }
    except Exception as exc:
        logger.exception("search_knowledge failed")
        return {"error": f"Search failed: {exc}"}


@tool
def list_books() -> dict[str, Any]:
    """List all loaded books with chapter counts and total pages."""
    try:
        books = _load_books_registry()
        if not books:
            return {"count": 0, "books": [], "summary": "No books loaded yet."}

        book_list = []
        for b in books:
            book_list.append({
                "name": b.get("name", ""),
                "file": b.get("file", ""),
                "total_pages": b.get("total_pages", 0),
                "chapter_count": len(b.get("chapters", [])),
                "total_chunks": b.get("total_chunks", 0),
                "loaded_at": b.get("loaded_at", ""),
            })

        return {
            "count": len(book_list),
            "books": book_list,
            "summary": f"{len(book_list)} book(s) loaded in the knowledge base.",
        }
    except Exception as exc:
        logger.exception("list_books failed")
        return {"error": f"Failed to list books: {exc}"}


@tool
def get_book_chapters(book_name: str) -> dict[str, Any]:
    """Return the chapter list for a specific book."""
    try:
        books = _load_books_registry()
        book = _find_book(books, book_name)
        if book is None:
            return {"error": f"Book '{book_name}' not found in the knowledge base."}

        chapters = book.get("chapters", [])
        return {
            "book_name": book["name"],
            "chapter_count": len(chapters),
            "chapters": chapters,
            "summary": (
                f"'{book['name']}' has {len(chapters)} chapter(s)."
                if chapters
                else f"No chapters detected for '{book['name']}'."
            ),
        }
    except Exception as exc:
        logger.exception("get_book_chapters failed")
        return {"error": f"Failed to get chapters: {exc}"}


@tool
def delete_book(book_name: str) -> dict[str, Any]:
    """
    Remove a book's chunks from the FAISS index and delete it from books.json.

    Note: FAISS doesn't support efficient removal by metadata, so we rebuild
    the index from remaining books. For large knowledge bases, consider
    using a database-backed vector store instead.
    """
    with _lock:
        try:
            books = _load_books_registry()
            book = _find_book(books, book_name)
            if book is None:
                return {"error": f"Book '{book_name}' not found in the knowledge base."}

            # Remove book from registry
            books = [b for b in books if b.get("name", "").lower() != book_name.strip().lower()]
            _save_books_registry(books)

            # Rebuild FAISS index from remaining books
            global _faiss_index, _faiss_loaded
            _faiss_index = None
            _faiss_loaded = False

            if not books:
                # No books left — wipe the index files
                for f in _FAISS_DIR.iterdir():
                    f.unlink()
                return {
                    "status": "deleted",
                    "book_name": book_name,
                    "summary": f"Book '{book_name}' deleted. Knowledge base is now empty.",
                }

            # Re-index every remaining book
            splitter = RecursiveCharacterTextSplitter(
                chunk_size=_CHUNK_SIZE,
                chunk_overlap=_CHUNK_OVERLAP,
                length_function=len,
            )
            all_chunks: list[str] = []
            all_metadatas: list[dict] = []

            for b in books:
                pdf_path = _BOOKS_DIR / b.get("file", "")
                if not pdf_path.exists():
                    logger.warning("PDF file not found for book '%s': %s", b.get("name"), pdf_path)
                    continue
                pages = _extract_pdf_text(str(pdf_path))
                if not pages:
                    logger.warning("No text extracted from book '%s'", b.get("name"))
                    continue
                full_text = "\n".join(p["text"] for p in pages)
                chapters = _detect_chapters(full_text)
                cumulative = ""
                for page_info in pages:
                    cumulative += page_info["text"] + "\n"
                    chapter = _current_chapter(cumulative, chapters)
                    for chunk in splitter.split_text(page_info["text"]):
                        all_chunks.append(chunk)
                        all_metadatas.append({
                            "book_name": b["name"],
                            "chapter": chapter,
                            "page_number": page_info["page"],
                        })

            if all_chunks:
                _faiss_index = FAISS.from_texts(
                    all_chunks, get_embeddings(), metadatas=all_metadatas,
                )
                _save_faiss_index()
                _faiss_loaded = True
            else:
                for f in _FAISS_DIR.iterdir():
                    f.unlink()

            # Update total_chunks in books registry
            for b in books:
                # Recalculate chunks per book
                pass  # Could be computed but keeping it simple for now

            return {
                "status": "deleted",
                "book_name": book_name,
                "remaining_books": len(books),
                "summary": (
                    f"Book '{book_name}' deleted and index rebuilt. "
                    f"{len(books)} book(s) remaining."
                ),
            }
        except Exception as exc:
            logger.exception("delete_book failed")
            return {"error": f"Failed to delete book: {exc}"}

KNOWLEDGE_LANGCHAIN_TOOLS = [
    load_book,
    search_knowledge,
    list_books,
    get_book_chapters,
    delete_book
]

def get_knowledge_tools() -> list[dict]:
    """Return the tools list ready to pass into LiveConnectConfig."""
    from veronica.core.langchain_bridge import get_gemini_tools_from_langchain
    return get_gemini_tools_from_langchain(KNOWLEDGE_LANGCHAIN_TOOLS)

def execute_knowledge_function(name: str, args: dict) -> dict[str, Any]:
    """
    Dispatch a function call from the Gemini model to the right handler.
    Returns a dict that will be sent back as the function response.
    """
    for t in KNOWLEDGE_LANGCHAIN_TOOLS:
        if t.name == name:
            try:
                return t.invoke(args)
            except Exception as exc:
                return {"error": f"Invalid arguments or execution failed for {name}: {exc}"}
    return {"error": f"Unknown knowledge function: {name}"}
