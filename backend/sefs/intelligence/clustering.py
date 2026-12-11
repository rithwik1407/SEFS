"""Semantic clustering with stable folder identities.

Pipeline (all pure functions, so they're easy to test):

1. ``cluster_embeddings``  - group documents (agglomerative, cosine, average
   linkage, distance threshold) or HDBSCAN for big collections. Groups smaller
   than ``min_cluster_size`` become noise (-1).
2. ``match_to_folders``    - map the anonymous cluster labels onto existing
   folder ids by maximum membership overlap (Hungarian assignment), so a
   folder keeps its id/name when its content only shifts a little.
3. ``assign``              - final placement with *hysteresis*: a file only
   leaves its current folder when another folder is better by a margin, and
   pinned files (placed by the user) never move.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Hashable, Sequence

import numpy as np

from .embedder import l2_normalize

NOISE = -1


def auto_threshold(x: np.ndarray, z: float = 1.25, lo: float = 0.05, hi: float = 0.85) -> float:
    """Pick a merge threshold from the collection itself.

    Absolute cosine values mean very different things for different
    embedders (TF-IDF vectors of unrelated docs sit near 0.0, transformer
    vectors near 0.1-0.2). Using "background similarity + z standard
    deviations" makes the threshold meaningful for any backend.
    """
    n = len(x)
    if n < 3:
        return 0.3
    x = l2_normalize(x)
    s = x @ x.T
    off = s[~np.eye(n, dtype=bool)]
    return float(np.clip(off.mean() + z * off.std(), lo, hi))


def cluster_embeddings(
    x: np.ndarray,
    threshold: float | None = None,
    min_cluster_size: int = 2,
    method: str = "auto",
) -> np.ndarray:
    """Return a label per row; -1 means "no group" (goes to the fallback folder)."""
    n = len(x)
    if n == 0:
        return np.empty(0, dtype=int)
    if n == 1:
        return np.array([NOISE])
    x = l2_normalize(x)
    if threshold is None:
        threshold = auto_threshold(x)

    if method == "hdbscan" or (method == "auto" and n >= 300):
        from sklearn.cluster import HDBSCAN

        labels = HDBSCAN(min_cluster_size=max(min_cluster_size, 3), metric="cosine",
                         ).fit_predict(x).astype(int)
    else:
        from sklearn.cluster import AgglomerativeClustering

        labels = AgglomerativeClustering(
            n_clusters=None, metric="cosine", linkage="average",
            distance_threshold=1.0 - threshold,
        ).fit_predict(x).astype(int)

    # small groups -> noise
    ids, counts = np.unique(labels[labels != NOISE], return_counts=True)
    for cid, cnt in zip(ids, counts):
        if cnt < min_cluster_size:
            labels[labels == cid] = NOISE

    # Re-attach stragglers that are clearly close to a real group.
    real = [c for c in np.unique(labels) if c != NOISE]
    if real:
        cents = l2_normalize(np.stack([x[labels == c].mean(axis=0) for c in real]))
        for i in np.where(labels == NOISE)[0]:
            sims = cents @ x[i]
            j = int(np.argmax(sims))
            if sims[j] >= threshold:
                labels[i] = real[j]

    # relabel 0..k-1 by descending size for determinism
    uniq = [c for c in np.unique(labels) if c != NOISE]
    uniq.sort(key=lambda c: (-(labels == c).sum(), c))
    remap = {c: i for i, c in enumerate(uniq)}
    return np.array([remap.get(int(l), NOISE) for l in labels])


def match_to_folders(
    labels: Sequence[int],
    current: Sequence[Hashable | None],
    min_share: float = 0.34,
) -> dict[int, Hashable | None]:
    """Map each cluster label to an existing folder key (or None for "new").

    ``current[i]`` is the folder the i-th document currently belongs to.
    A cluster inherits folder F when they share the most documents and at
    least ``min_share`` of the cluster already lives in F.
    """
    from scipy.optimize import linear_sum_assignment

    clusters = sorted({int(l) for l in labels if l != NOISE})
    folders = sorted({c for c in current if c is not None}, key=str)
    mapping: dict[int, Hashable | None] = {c: None for c in clusters}
    if not clusters or not folders:
        return mapping
    overlap = np.zeros((len(clusters), len(folders)))
    ci = {c: i for i, c in enumerate(clusters)}
    fi = {f: j for j, f in enumerate(folders)}
    for l, f in zip(labels, current):
        if l != NOISE and f is not None:
            overlap[ci[int(l)], fi[f]] += 1
    rows, cols = linear_sum_assignment(-overlap)
    sizes = {c: sum(1 for l in labels if l == c) for c in clusters}
    for r, c in zip(rows, cols):
        if overlap[r, c] > 0 and overlap[r, c] / sizes[clusters[r]] >= min_share:
            mapping[clusters[r]] = folders[c]
    return mapping


@dataclass
class Placement:
    key: Hashable               # folder key (existing id, ("new", k) or FALLBACK)
    similarity: float           # cosine to the folder centroid
    entropy: float              # normalized uncertainty across folders (0..1)
    runner_up: Hashable | None = None
    runner_up_similarity: float = 0.0


@dataclass
class AssignmentResult:
    placements: list[Placement]
    centroids: dict[Hashable, np.ndarray] = field(default_factory=dict)
    cohesion: dict[Hashable, float] = field(default_factory=dict)


FALLBACK = "__fallback__"


def _centroids(x: np.ndarray, keys: list[Hashable]) -> dict[Hashable, np.ndarray]:
    out: dict[Hashable, np.ndarray] = {}
    for k in set(keys):
        if k == FALLBACK:
            continue
        idx = [i for i, kk in enumerate(keys) if kk == k]
        out[k] = l2_normalize(x[idx].mean(axis=0))
    return out


def assignment_entropy(sims: np.ndarray, temperature: float = 0.05) -> float:
    """Normalized Shannon entropy of a softmax over folder similarities.

    0 -> the document clearly belongs to one folder.
    1 -> it is equally similar to every folder (maximally ambiguous).
    """
    k = len(sims)
    if k <= 1:
        return 0.0
    z = (sims - sims.max()) / temperature
    p = np.exp(z)
    p /= p.sum()
    h = -(p * np.log(p + 1e-12)).sum()
    return float(h / np.log(k))


def assign(
    x: np.ndarray,
    labels: Sequence[int],
    current: Sequence[Hashable | None],
    pinned: Sequence[bool],
    margin: float = 0.05,
    threshold: float = 0.30,
) -> AssignmentResult:
    """Turn cluster labels into final folder keys, applying pins and hysteresis."""
    x = l2_normalize(x)
    n = len(labels)
    mapping = match_to_folders(labels, current)
    keys: list[Hashable] = []
    for i in range(n):
        l = int(labels[i])
        if pinned[i] and current[i] is not None:
            keys.append(current[i])
        elif l == NOISE:
            keys.append(FALLBACK)
        else:
            keys.append(mapping[l] if mapping[l] is not None else ("new", l))

    cents = _centroids(x, keys)

    # Hysteresis: prefer staying put unless the move is clearly better.
    if margin > 0:
        changed = False
        for i in range(n):
            if pinned[i]:
                continue
            cur, new = current[i], keys[i]
            if cur is None or cur == new or cur not in cents:
                continue
            s_cur = float(cents[cur] @ x[i])
            s_new = float(cents[new] @ x[i]) if new in cents else threshold
            if s_cur >= s_new - margin and s_cur >= threshold * 0.8:
                keys[i] = cur
                changed = True
        if changed:
            cents = _centroids(x, keys)

    ckeys = list(cents.keys())
    cmat = np.stack([cents[k] for k in ckeys]) if ckeys else np.zeros((0, x.shape[1]))
    placements: list[Placement] = []
    for i in range(n):
        sims = cmat @ x[i] if len(ckeys) else np.zeros(0)
        own = float(cents[keys[i]] @ x[i]) if keys[i] in cents else (
            float(sims.max()) if len(sims) else 0.0)
        ru, ru_sim = None, 0.0
        if len(ckeys) > 1:
            order = np.argsort(-sims)
            for j in order:
                if ckeys[j] != keys[i]:
                    ru, ru_sim = ckeys[j], float(sims[j])
                    break
        placements.append(Placement(
            key=keys[i], similarity=own,
            entropy=assignment_entropy(sims) if len(sims) else 0.0,
            runner_up=ru, runner_up_similarity=ru_sim,
        ))

    cohesion = {}
    for k, c in cents.items():
        idx = [i for i, kk in enumerate(keys) if kk == k]
        cohesion[k] = float(np.mean(x[idx] @ c))
    return AssignmentResult(placements=placements, centroids=cents, cohesion=cohesion)


def project_2d(x: np.ndarray, seed: int = 0) -> np.ndarray:
    """2D coordinates for the semantic map, scaled to roughly [-1, 1]."""
    n = len(x)
    if n == 0:
        return np.zeros((0, 2))
    if n == 1:
        return np.zeros((1, 2))
    if n == 2:
        return np.array([[-0.5, 0.0], [0.5, 0.0]])
    from sklearn.decomposition import PCA

    pts = PCA(n_components=2, random_state=seed).fit_transform(l2_normalize(x))
    span = np.abs(pts).max(axis=0)
    span[span == 0] = 1
    return pts / span


def semantic_layout(x: np.ndarray, keys: Sequence[Hashable], seed: int = 0, dims: int = 2) -> np.ndarray:
    """Cluster-aware 2D layout for the map.

    Plain PCA of high-dimensional embeddings tends to pile groups on top of
    each other. Instead: (1) place folder centres with classical MDS on the
    distances between folder centroids, (2) push centres apart until their
    discs don't overlap, (3) put each document around its centre using its
    offset from the centroid projected onto the two main within-group
    directions. Distances between folders stay meaningful (similar folders end
    up near each other) while every folder gets its own readable territory.
    """
    n = len(x)
    if n == 0:
        return np.zeros((0, dims))
    x = l2_normalize(x)
    uniq = list(dict.fromkeys(keys))
    k = len(uniq)
    idx = {key: [i for i, kk in enumerate(keys) if kk == key] for key in uniq}
    cents = l2_normalize(np.stack([x[idx[key]].mean(axis=0) for key in uniq]))

    # 1) classical MDS on cosine distance between centroids
    if k == 1:
        centers = np.zeros((1, dims))
    elif k == 2:
        centers = np.zeros((2, dims))
        centers[0, 0], centers[1, 0] = -0.5, 0.5
    else:
        d = np.clip(1 - cents @ cents.T, 0, 2)
        j = np.eye(k) - np.ones((k, k)) / k
        b = -0.5 * j @ (d ** 2) @ j
        vals, vecs = np.linalg.eigh(b)
        order = np.argsort(vals)[::-1][:dims]
        centers = vecs[:, order] * np.sqrt(np.maximum(vals[order], 1e-9))
        if centers.shape[1] < dims:
            centers = np.hstack([centers, np.zeros((k, dims - centers.shape[1]))])
        span = np.abs(centers).max() or 1.0
        centers = centers / span

    # radius of each folder's territory grows with its size
    radius = np.array([0.08 + 0.05 * np.sqrt(len(idx[key])) for key in uniq])

    # 2) separate overlapping territories
    rng = np.random.default_rng(seed)
    for _ in range(200):
        moved = False
        for a in range(k):
            for b_ in range(a + 1, k):
                delta = centers[b_] - centers[a]
                dist = float(np.linalg.norm(delta))
                need = radius[a] + radius[b_] + 0.3
                if dist < need:
                    if dist < 1e-6:
                        delta = rng.normal(size=dims)
                        dist = float(np.linalg.norm(delta))
                    push = (need - dist) / 2 * delta / dist
                    centers[a] -= push
                    centers[b_] += push
                    moved = True
        if not moved:
            break

    # 3) documents around their centre
    out = np.zeros((n, dims))
    for ci, key in enumerate(uniq):
        members = idx[key]
        if len(members) == 1:
            out[members[0]] = centers[ci]
            continue
        off = x[members] - cents[ci]
        try:
            _, _, vt = np.linalg.svd(off, full_matrices=False)
            proj = off @ vt[:dims].T
            if proj.shape[1] < dims:
                proj = np.hstack([proj, np.zeros((len(members), dims - proj.shape[1]))])
        except np.linalg.LinAlgError:
            proj = rng.normal(size=(len(members), dims))
        m = np.abs(proj).max() or 1.0
        out[members] = centers[ci] + proj / m * radius[ci]

    span = np.abs(out).max(axis=0)
    span[span == 0] = 1
    return out / span
