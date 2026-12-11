from __future__ import annotations

from dataclasses import dataclass

from .extract import Page


@dataclass
class TextChunk:
    idx: int
    text: str
    page: int | None


def chunk_pages(pages: list[Page], size: int = 1200, overlap: int = 200) -> list[TextChunk]:
    """Split text into overlapping chunks, preferring paragraph/sentence edges.

    Chunks never cross page boundaries so every chunk can cite its page.
    """
    if overlap >= size:
        raise ValueError("overlap must be smaller than chunk size")
    chunks: list[TextChunk] = []
    for page in pages:
        text = page.text.strip()
        start = 0
        while start < len(text):
            end = min(start + size, len(text))
            if end < len(text):
                window = text[start:end]
                # back off to a natural boundary in the last 30% of the window
                for sep in ("\n\n", ". ", "\n", " "):
                    cut = window.rfind(sep)
                    if cut > size * 0.7:
                        end = start + cut + len(sep)
                        break
            piece = text[start:end].strip()
            if piece:
                chunks.append(TextChunk(idx=len(chunks), text=piece, page=page.number))
            if end >= len(text):
                break
            start = max(end - overlap, start + 1)
    return chunks
