"""Natural-language search over the in-memory semantic index."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import numpy as np

from .embedder import Embedder, l2_normalize

_WORD = re.compile(r"[A-Za-z0-9+#]{3,}")


@dataclass
class SemanticIndex:
    embedder: Embedder
    file_ids: list[int] = field(default_factory=list)
    doc_matrix: np.ndarray = field(default_factory=lambda: np.zeros((0, 1), np.float32))
    chunk_file_ids: np.ndarray = field(default_factory=lambda: np.zeros(0, int))
    chunk_texts: list[str] = field(default_factory=list)
    chunk_pages: list[int | None] = field(default_factory=list)
    chunk_matrix: np.ndarray = field(default_factory=lambda: np.zeros((0, 1), np.float32))

    def row_of(self, file_id: int) -> int | None:
        try:
            return self.file_ids.index(file_id)
        except ValueError:
            return None

    def vector(self, file_id: int) -> np.ndarray | None:
        r = self.row_of(file_id)
        return None if r is None else self.doc_matrix[r]


@dataclass
class SearchHit:
    file_id: int
    score: float
    snippet: str
    page: int | None
    matched_terms: list[str]


def _snippet(text: str, terms: list[str], width: int = 240) -> str:
    flat = " ".join(text.split())
    pos = -1
    for t in terms:
        pos = flat.lower().find(t.lower())
        if pos >= 0:
            break
    if pos < 0 or len(flat) <= width:
        return flat[:width] + ("…" if len(flat) > width else "")
    start = max(0, pos - width // 3)
    body = flat[start:start + width]
    end = "" if start + width >= len(flat) else "…"
    return ("…" if start else "") + body.rstrip(" .") + end if end else ("…" if start else "") + body


def search(index: SemanticIndex, query: str, top_k: int = 10,
           allowed: set[int] | None = None) -> list[SearchHit]:
    query = query.strip()
    if not query or not index.file_ids:
        return []
    from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS

    q = l2_normalize(index.embedder.encode([query]))[0]
    q_terms = [t.lower() for t in _WORD.findall(query) if t.lower() not in ENGLISH_STOP_WORDS]

    doc_scores = index.doc_matrix @ q if len(index.doc_matrix) else np.zeros(0)
    best_chunk: dict[int, tuple[float, int]] = {}
    if len(index.chunk_matrix):
        cs = index.chunk_matrix @ q
        for ci, (fid, s) in enumerate(zip(index.chunk_file_ids, cs)):
            fid = int(fid)
            if fid not in best_chunk or s > best_chunk[fid][0]:
                best_chunk[fid] = (float(s), ci)

    hits: list[SearchHit] = []
    for row, fid in enumerate(index.file_ids):
        if allowed is not None and fid not in allowed:
            continue
        d = float(doc_scores[row])
        c, ci = best_chunk.get(fid, (d, -1))
        # Whole-document meaning plus the single best passage.
        score = 0.5 * d + 0.5 * c
        text = index.chunk_texts[ci] if ci >= 0 else ""
        matched = sorted({t for t in q_terms if t in text.lower()})
        score += 0.02 * len(matched)  # light lexical tie-breaker
        hits.append(SearchHit(
            file_id=fid, score=score, snippet=_snippet(text, matched or q_terms),
            page=index.chunk_pages[ci] if ci >= 0 else None, matched_terms=matched,
        ))
    hits.sort(key=lambda h: -h.score)
    if not hits:
        return []
    # Drop the long tail of weak matches: keep results within reach of the best one.
    floor = max(0.05, hits[0].score * 0.35)
    return [h for h in hits[:top_k] if h.score >= floor]


def similar_files(index: SemanticIndex, file_id: int, top_k: int = 8) -> list[tuple[int, float]]:
    v = index.vector(file_id)
    if v is None:
        return []
    sims = index.doc_matrix @ v
    order = np.argsort(-sims)
    return [(index.file_ids[i], float(sims[i])) for i in order
            if index.file_ids[i] != file_id][:top_k]


def similarity_edges(index: SemanticIndex, k: int = 3, min_sim: float = 0.25) -> list[tuple[int, int, float]]:
    """Top-k nearest neighbours per document, deduplicated, for the graph view."""
    n = len(index.file_ids)
    if n < 2:
        return []
    sims = index.doc_matrix @ index.doc_matrix.T
    np.fill_diagonal(sims, -1)
    edges: dict[tuple[int, int], float] = {}
    for i in range(n):
        for j in np.argsort(-sims[i])[:k]:
            if sims[i, j] < min_sim:
                continue
            a, b = sorted((index.file_ids[i], index.file_ids[int(j)]))
            edges[(a, b)] = float(sims[i, j])
    return [(a, b, s) for (a, b), s in edges.items()]
