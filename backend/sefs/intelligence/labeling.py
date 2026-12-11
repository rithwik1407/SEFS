"""Human-readable folder names from cluster content (class-based TF-IDF).

Naming is deliberately independent of clustering: it only describes groups
that the semantic engine already formed. An optional LLM namer could be
plugged in later, but the offline c-TF-IDF namer is the deterministic default.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import Hashable, Mapping, Sequence

import numpy as np

# Words that are frequent in documents but useless as folder names.
EXTRA_STOPWORDS = {
    "document", "documents", "page", "pages", "file", "files", "chapter", "section",
    "introduction", "conclusion", "summary", "notes", "note", "example", "examples",
    "using", "used", "use", "based", "new", "also", "one", "two", "first", "second",
    "figure", "table", "et", "al", "pdf", "txt", "http", "https", "www", "com",
    "include", "includes", "including", "make", "makes", "way", "ways", "like",
    "well", "important", "different", "following", "get", "can", "may", "will",
    "time", "work", "need", "needs", "part", "set", "number", "data", "type",
    "add", "added", "adding", "hold", "holds", "keep", "keeps", "start", "starts",
    "take", "takes", "put", "give", "gives", "let", "lets", "help", "helps", "good",
    "best", "better", "great", "small", "large", "big", "high", "low", "long", "short",
    "minute", "minutes", "hour", "hours", "day", "days", "year", "years", "month",
    "months", "week", "weeks", "today", "thing", "things", "lot", "lots", "really",
    "just", "know", "want", "said", "says", "say", "see", "look", "looks", "come",
    "go", "goes", "going", "easy", "quick", "quickly", "simple",
}


@dataclass
class Label:
    name: str
    keywords: list[str]
    reason: str


def _stopwords() -> list[str]:
    from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS

    return sorted(set(ENGLISH_STOP_WORDS) | EXTRA_STOPWORDS)


_SENT_SPLIT = re.compile(r"[.!?;:,()\[\]\n\"]+")
_TOKEN = re.compile(r"[a-zA-Z][a-zA-Z0-9+#'-]*[a-zA-Z0-9+#]|[a-zA-Z]{2,}")


def _fold(token: str) -> str:
    """Tiny plural folding so 'network' and 'networks' count as one term."""
    if len(token) > 4 and token.endswith("s") and not token.endswith(("ss", "us", "is")):
        return token[:-1]
    return token


def make_analyzer():
    stop = set(_stopwords())

    def analyze(doc: str) -> list[str]:
        out: list[str] = []
        for sentence in _SENT_SPLIT.split(doc.lower()):
            toks = [_fold(t.strip("'-")) for t in _TOKEN.findall(sentence)]
            toks = [t for t in toks if len(t) > 1]
            for i, t in enumerate(toks):
                if t in stop or len(t) < 3 or t.isdigit():
                    continue
                out.append(t)
                if i + 1 < len(toks):
                    nxt = toks[i + 1]
                    if nxt not in stop and len(nxt) >= 3 and not nxt.isdigit():
                        out.append(f"{t} {nxt}")
        return out

    return analyze


def _surface_form(term: str, corpus: str) -> str:
    """Pick the most common original casing (keeps 'CNN', 'React', 'SQL')."""
    pattern = re.compile(
        r"\b" + r"\s+".join(re.escape(w) + r"s?" for w in term.split()) + r"\b", re.I)
    forms = Counter(" ".join(m.group(0).split()) for m in pattern.finditer(corpus[:500_000]))
    words = term.split()
    if forms:
        best = forms.most_common(1)[0][0].split()
        out = []
        for w, b in zip(words, best):
            if b.isupper() and len(b) <= 6:
                out.append(b if not b.lower().endswith("s") or w.endswith("s") else b[: len(w)])
            elif any(c.isupper() for c in b[1:]):
                out.append(b[: len(w)] if len(b) > len(w) else b)
            else:
                out.append(b[:1].upper() + b[1:].lower())
        return " ".join(out)
    return " ".join(w.capitalize() for w in words)


def ctfidf_terms(groups: Mapping[Hashable, Sequence[str]], top_n: int = 10) -> dict[Hashable, list[tuple[str, float]]]:
    """Top distinguishing terms per group (BERTopic-style class TF-IDF)."""
    from sklearn.feature_extraction.text import CountVectorizer

    keys = list(groups.keys())
    docs = [" \n ".join(groups[k]) for k in keys]
    if not keys or not any(d.strip() for d in docs):
        return {k: [] for k in keys}
    cv = CountVectorizer(analyzer=make_analyzer())
    try:
        counts = cv.fit_transform(docs).astype(np.float64)
    except ValueError:
        return {k: [] for k in keys}
    vocab = np.array(cv.get_feature_names_out())
    tf = counts.multiply(1 / np.maximum(counts.sum(axis=1), 1)).tocsr()
    freq = np.asarray(counts.sum(axis=0)).ravel()
    avg = counts.sum() / max(len(keys), 1)
    idf = np.log(1 + avg / np.maximum(freq, 1))
    scores = tf.multiply(idf).tocsr()
    is_bigram = np.array([" " in v for v in vocab])
    analyze = cv.build_analyzer()
    term_index = cv.vocabulary_
    out: dict[Hashable, list[tuple[str, float]]] = {}
    for i, k in enumerate(keys):
        row = scores.getrow(i).toarray().ravel()
        # Coverage: in how many of the group's documents does the term occur?
        # A folder name should describe the whole group, not one member.
        coverage = np.zeros(len(vocab))
        members = [t for t in groups[k] if t and t.strip()]
        for text in members:
            for term in set(analyze(text)):
                j = term_index.get(term)
                if j is not None:
                    coverage[j] += 1
        coverage /= max(len(members), 1)
        row = row * (0.4 + coverage)
        # A bigram shared by several documents is a real phrase ("neural
        # network") and a better name than either word alone.
        shared = coverage * max(len(members), 1) >= 2
        row = np.where(is_bigram & shared, row * 1.8, row)
        row = np.where(is_bigram & ~shared, row * 0.5, row)
        order = np.argsort(-row)
        terms: list[tuple[str, float]] = []
        for j in order:
            if row[j] <= 0 or len(terms) >= top_n:
                break
            t = vocab[j]
            if any(t in chosen.split() or chosen in t.split() or
                   set(t.split()) & set(chosen.split()) for chosen, _ in terms):
                continue
            terms.append((t, float(row[j])))
        out[k] = terms
    return out


def make_label(terms: list[tuple[str, float]], corpus: str) -> Label:
    if not terms:
        return Label(name="Miscellaneous", keywords=[], reason="no distinctive terms found")
    words = [t for t, _ in terms]
    first = terms[0]
    parts = [_surface_form(first[0], corpus)]
    if " " not in first[0] and len(terms) > 1 and terms[1][1] >= 0.5 * first[1]:
        parts.append(_surface_form(terms[1][0], corpus))
    name = " & ".join(parts)
    reason = (
        f"most distinctive terms in this group: {', '.join(words[:5])} "
        f"(class TF-IDF, top score {first[1]:.3f})"
    )
    return Label(name=name, keywords=words, reason=reason)


def label_groups(groups: Mapping[Hashable, Sequence[str]]) -> dict[Hashable, Label]:
    terms = ctfidf_terms(groups)
    return {k: make_label(terms[k], "\n".join(groups[k])) for k in groups}


def keep_existing_name(existing: str, keywords: Sequence[str]) -> bool:
    """A folder keeps its name while that name still describes its content."""
    name_terms = {w.lower() for w in re.findall(r"[A-Za-z0-9+#]+", existing) if len(w) > 2}
    if not name_terms:
        return False
    kw = set()
    for k in keywords[:10]:
        kw.update(k.lower().split())
    return len(name_terms & kw) / len(name_terms) >= 0.5


def document_keywords(texts: Sequence[str], top_n: int = 8) -> list[list[str]]:
    """Top TF-IDF terms per document (against the rest of the collection)."""
    from sklearn.feature_extraction.text import TfidfVectorizer

    if not texts:
        return []
    try:
        vec = TfidfVectorizer(analyzer=make_analyzer(), sublinear_tf=True)
        m = vec.fit_transform(texts)
    except ValueError:
        return [[] for _ in texts]
    vocab = np.array(vec.get_feature_names_out())
    out = []
    for i in range(m.shape[0]):
        row = m.getrow(i)
        order = np.argsort(-row.data)[: top_n * 2]
        terms: list[str] = []
        for t in vocab[row.indices[order]]:
            if any(set(t.split()) & set(c.split()) for c in terms):
                continue
            terms.append(str(t))
            if len(terms) >= top_n:
                break
        out.append(terms)
    return out
