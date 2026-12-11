"""Text extraction for PDF and plain-text documents.

Extraction never raises for bad input: corrupted, encrypted or empty files
produce an ``ExtractedDocument`` with ``status`` set accordingly, so one bad
file can't stall the pipeline.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)


@dataclass
class Page:
    number: int | None
    text: str


@dataclass
class ExtractedDocument:
    pages: list[Page] = field(default_factory=list)
    status: str = "ok"            # ok|empty|encrypted|error|unsupported
    error: str | None = None
    page_count: int = 0
    truncated: bool = False

    @property
    def text(self) -> str:
        return "\n\n".join(p.text for p in self.pages if p.text)


def extract(path: Path, max_chars: int = 200_000) -> ExtractedDocument:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return extract_pdf(path, max_chars)
    if suffix in (".txt", ".md"):
        return extract_text(path, max_chars)
    return ExtractedDocument(status="unsupported", error=f"unsupported extension {suffix}")


def extract_pdf(path: Path, max_chars: int = 200_000) -> ExtractedDocument:
    try:
        import pymupdf as fitz
    except ImportError:  # pragma: no cover - older PyMuPDF only ships "fitz"
        try:
            import fitz
        except ImportError:
            return ExtractedDocument(status="error", error="PyMuPDF is not installed")

    try:
        doc = fitz.open(path)
    except Exception as exc:  # corrupted / not a pdf
        return ExtractedDocument(status="error", error=f"cannot open PDF: {exc}")

    try:
        if doc.needs_pass:
            return ExtractedDocument(status="encrypted", error="PDF is password protected",
                                     page_count=doc.page_count)
        out = ExtractedDocument(page_count=doc.page_count)
        total = 0
        # Page-by-page so huge PDFs never sit fully in memory as one string.
        for i, page in enumerate(doc):
            try:
                txt = page.get_text("text") or ""
            except Exception as exc:  # a single broken page
                log.warning("page %s of %s unreadable: %s", i + 1, path.name, exc)
                continue
            if total + len(txt) > max_chars:
                txt = txt[: max(0, max_chars - total)]
                out.truncated = True
            out.pages.append(Page(number=i + 1, text=txt))
            total += len(txt)
            if out.truncated:
                break
        if not out.text.strip():
            out.status = "empty"
            out.error = "no extractable text (scanned PDF?)"
        return out
    finally:
        doc.close()


_ENCODINGS = ("utf-8-sig", "utf-16", "cp1252", "latin-1")


def extract_text(path: Path, max_chars: int = 200_000) -> ExtractedDocument:
    try:
        raw = path.read_bytes()[: max_chars * 4]
    except OSError as exc:
        return ExtractedDocument(status="error", error=str(exc))

    text = None
    # utf-16 only when there is a BOM, otherwise it "succeeds" on anything.
    candidates = _ENCODINGS if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else (
        "utf-8-sig", "cp1252", "latin-1")
    for enc in candidates:
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:  # pragma: no cover - latin-1 always decodes
        return ExtractedDocument(status="error", error="unknown text encoding")

    truncated = len(text) > max_chars
    text = text[:max_chars]
    out = ExtractedDocument(pages=[Page(number=None, text=text)], page_count=1, truncated=truncated)
    if not text.strip():
        out.status = "empty"
    return out
