"""Embedding backends.

Two interchangeable backends share one interface:

* ``TransformerEmbedder`` - sentence-transformers (default model
  all-MiniLM-L6-v2, 384-d). Best semantic quality; vectors are
  corpus-independent so they are computed once per file and cached in SQLite.
* ``LexicalEmbedder`` - word + char n-gram TF-IDF (+ SVD for big corpora). Zero
  downloads, runs anywhere, deterministic. Vectors depend on the corpus, so
  the engine re-fits it whenever the collection changes. It is the fallback
  when sentence-transformers is not installed and the backend used in tests.
"""

from __future__ import annotations

import logging
import threading
from typing import Protocol, Sequence

import numpy as np

log = logging.getLogger(__name__)

TOKEN_PATTERN = r"(?u)\b[a-zA-Z][a-zA-Z0-9+#]{1,}\b"


def l2_normalize(m: np.ndarray) -> np.ndarray:
    m = np.asarray(m, dtype=np.float32)
    if m.ndim == 1:
        n = np.linalg.norm(m)
        return m / n if n > 0 else m
    norms = np.linalg.norm(m, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return m / norms


def to_bytes(v: np.ndarray) -> bytes:
    return np.asarray(v, dtype=np.float32).tobytes()


def from_bytes(b: bytes | None) -> np.ndarray | None:
    if not b:
        return None
    return np.frombuffer(b, dtype=np.float32)


class Embedder(Protocol):
    name: str
    corpus_dependent: bool

    def fit(self, texts: Sequence[str]) -> None: ...
    def encode(self, texts: Sequence[str]) -> np.ndarray: ...


class LexicalEmbedder:
    """Word + character n-gram TF-IDF, optionally compressed with SVD (LSA).

    Character n-grams (3-5, word-bounded) make "network"/"networks"/"networked"
    overlap without a stemmer, which matters a lot for short documents.
    """

    corpus_dependent = True

    def __init__(self, svd_threshold: int = 200, components: int = 256) -> None:
        self.name = "lexical-tfidf"
        self.svd_threshold = svd_threshold
        self.components = components
        self._word = None
        self._char = None
        self._svd = None
        self._lock = threading.Lock()

    def fit(self, texts: Sequence[str]) -> None:
        from scipy.sparse import hstack
        from sklearn.decomposition import TruncatedSVD
        from sklearn.feature_extraction.text import TfidfVectorizer

        texts = [t for t in texts if t and t.strip()] or ["empty document"]
        n = len(texts)
        word = TfidfVectorizer(stop_words="english", sublinear_tf=True,
                               token_pattern=TOKEN_PATTERN, max_df=0.9 if n >= 10 else 1.0,
                               max_features=40_000, dtype=np.float32)
        char = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True,
                               max_df=0.9 if n >= 10 else 1.0, max_features=80_000,
                               dtype=np.float32)
        try:
            xw = word.fit_transform(texts)
        except ValueError:  # only stop words
            word = None
            xw = None
        xc = char.fit_transform(texts)
        x = hstack([xw, xc]).tocsr() if xw is not None else xc
        svd = None
        if n >= self.svd_threshold and x.shape[1] > self.components:
            svd = TruncatedSVD(n_components=self.components, random_state=0).fit(x)
        with self._lock:
            self._word, self._char, self._svd = word, char, svd

    def encode(self, texts: Sequence[str]) -> np.ndarray:
        from scipy.sparse import hstack

        with self._lock:
            word, char, svd = self._word, self._char, self._svd
        if char is None:
            self.fit(texts)
            with self._lock:
                word, char, svd = self._word, self._char, self._svd
        texts = list(texts)
        xc = char.transform(texts)
        x = hstack([word.transform(texts), xc]).tocsr() if word is not None else xc
        out = svd.transform(x) if svd is not None else x.toarray()
        return l2_normalize(out)


LsaEmbedder = LexicalEmbedder  # backwards-compatible name


class TransformerEmbedder:
    corpus_dependent = False

    def __init__(self, model_name: str, batch_size: int = 32) -> None:
        self.name = model_name
        self.batch_size = batch_size
        self._model = None
        self._lock = threading.Lock()

    def _load(self):
        with self._lock:
            if self._model is None:
                from sentence_transformers import SentenceTransformer

                log.info("loading embedding model %s", self.name)
                self._model = SentenceTransformer(self.name)
        return self._model

    def fit(self, texts: Sequence[str]) -> None:  # stateless
        return None

    def encode(self, texts: Sequence[str]) -> np.ndarray:
        model = self._load()
        vecs = model.encode(list(texts), batch_size=self.batch_size,
                            normalize_embeddings=True, show_progress_bar=False)
        return np.asarray(vecs, dtype=np.float32)


def transformers_available() -> bool:
    try:
        import sentence_transformers  # noqa: F401
        return True
    except Exception:
        return False


def make_embedder(kind: str, model_name: str) -> Embedder:
    kind = (kind or "auto").lower()
    if kind in ("lexical", "lsa"):
        return LexicalEmbedder()
    if kind in ("transformer", "sentence-transformers"):
        return TransformerEmbedder(model_name)
    if transformers_available():
        return TransformerEmbedder(model_name)
    log.info("sentence-transformers not installed; using lexical TF-IDF embedder")
    return LexicalEmbedder()


def document_vector(chunk_vectors: np.ndarray, chunk_lengths: Sequence[int]) -> np.ndarray:
    """Length-weighted mean of chunk embeddings, re-normalized.

    Weighting by length stops a short heading-only chunk from pulling the
    document vector as hard as a full page of body text.
    """
    if len(chunk_vectors) == 0:
        raise ValueError("no chunks")
    w = np.asarray(chunk_lengths, dtype=np.float32)
    w = w / w.sum() if w.sum() > 0 else np.full(len(w), 1 / len(w), np.float32)
    return l2_normalize((chunk_vectors * w[:, None]).sum(axis=0))
