import numpy as np
import pytest
from sklearn.metrics import adjusted_rand_score

from sefs.intelligence import (
    FALLBACK, LexicalEmbedder, SemanticIndex, assign, assignment_entropy, auto_threshold,
    cluster_embeddings, document_vector, label_groups, make_embedder, match_to_folders,
    project_2d, search,
)

from conftest import DOCS, TOPIC_OF


@pytest.fixture(scope="module")
def corpus():
    names = list(DOCS)
    texts = [DOCS[n] for n in names]
    emb = LexicalEmbedder()
    emb.fit(texts)
    return names, texts, emb, emb.encode(texts)


def test_embeddings_are_normalized(corpus):
    *_, x = corpus
    assert np.allclose(np.linalg.norm(x, axis=1), 1, atol=1e-5)


def test_same_topic_is_more_similar(corpus):
    names, _, _, x = corpus
    topics = np.array([TOPIC_OF[n] for n in names])
    s = x @ x.T
    same = (topics[:, None] == topics[None, :]) & ~np.eye(len(names), dtype=bool)
    diff = topics[:, None] != topics[None, :]
    assert s[same].mean() > 3 * s[diff].mean()


def test_clustering_recovers_topics(corpus):
    names, _, _, x = corpus
    labels = cluster_embeddings(x, None, 2)
    truth = [TOPIC_OF[n] for n in names]
    assert adjusted_rand_score(truth, labels) >= 0.8


def test_clustering_edge_cases():
    assert len(cluster_embeddings(np.zeros((0, 4)))) == 0
    assert list(cluster_embeddings(np.ones((1, 4)))) == [-1]
    # two unrelated vectors -> no cluster of size >= 2
    x = np.eye(2, 4, dtype=np.float32)
    assert list(cluster_embeddings(x, 0.5, 2)) == [-1, -1]


def test_auto_threshold_bounds(corpus):
    *_, x = corpus
    t = auto_threshold(x)
    assert 0.05 <= t <= 0.85


def test_match_to_folders_keeps_identity():
    labels = [0, 0, 0, 1, 1]
    current = [10, 10, None, 20, 20]
    assert match_to_folders(labels, current) == {0: 10, 1: 20}
    # a cluster made of brand-new files gets no existing folder
    assert match_to_folders([0, 0], [None, None]) == {0: None}


def test_assign_respects_pins_and_hysteresis():
    rng = np.random.default_rng(0)
    a = rng.normal(size=8)
    b = rng.normal(size=8)
    x = np.stack([a, a + 0.1, a + 0.12, b, b + 0.1, (a + b) / 2])
    labels = np.array([0, 0, 0, 1, 1, 1])     # the mixed vector got clustered with b
    current = [1, 1, 1, 2, 2, 1]               # ...but it currently lives in folder 1
    pinned = [False] * 6
    res = assign(x, labels, current, pinned, margin=0.7, threshold=0.1)
    assert res.placements[5].key == 1          # hysteresis keeps it where it is
    res = assign(x, labels, current, [False] * 5 + [True], margin=0.0, threshold=0.1)
    assert res.placements[5].key == 1          # pinned keeps it too
    res = assign(x, labels, current, pinned, margin=0.0, threshold=0.1)
    assert res.placements[5].key == 2          # without either it follows the cluster


def test_noise_goes_to_fallback():
    x = np.eye(3, 5, dtype=np.float32)
    res = assign(x, [-1, -1, -1], [None] * 3, [False] * 3)
    assert all(p.key == FALLBACK for p in res.placements)


def test_entropy_range():
    assert assignment_entropy(np.array([0.9, 0.1, 0.1])) < 0.05
    assert assignment_entropy(np.array([0.5, 0.5, 0.5])) == pytest.approx(1.0)
    assert assignment_entropy(np.array([0.7])) == 0.0


def test_labels_describe_topics():
    groups = {
        "ml": [DOCS["scan_001"], DOCS["notes_final2"], DOCS["draft_v3"]],
        "space": [DOCS["scan_030"], DOCS["notes_space"], DOCS["x_final"]],
        "career": [DOCS["scan_021"], DOCS["doc_new"], DOCS["temp2"]],
    }
    labels = label_groups(groups)
    assert any(w in labels["ml"].name.lower() for w in ("network", "learning", "gradient"))
    assert any(w in labels["space"].name.lower() for w in ("star", "galax", "telescope", "black"))
    assert any(w in labels["career"].name.lower() for w in ("job", "interview", "resume"))
    assert len({l.name for l in labels.values()}) == 3
    assert all(l.reason for l in labels.values())


def test_label_preserves_acronyms():
    lab = label_groups({0: ["Our CNN model. The CNN uses CNN layers.", "CNN training with CNN."]})[0]
    assert "CNN" in lab.name


def test_search_finds_the_right_document(corpus):
    names, texts, emb, x = corpus
    idx = SemanticIndex(embedder=emb, file_ids=list(range(len(names))), doc_matrix=x,
                        chunk_file_ids=np.arange(len(names)), chunk_texts=texts,
                        chunk_pages=[None] * len(names), chunk_matrix=x)
    hits = search(idx, "how do I bake sourdough bread", 3)
    assert names[hits[0].file_id] == "random"
    hits = search(idx, "black hole event horizon", 3)
    assert names[hits[0].file_id] == "scan_030"
    assert "black" in hits[0].matched_terms


def test_document_vector_weighting():
    v = document_vector(np.array([[1.0, 0.0], [0.0, 1.0]], dtype=np.float32), [900, 100])
    assert v[0] > v[1] and np.isclose(np.linalg.norm(v), 1)


def test_projection_shape(corpus):
    *_, x = corpus
    p = project_2d(x)
    assert p.shape == (len(x), 2) and np.abs(p).max() <= 1.0 + 1e-6


def test_make_embedder_fallback():
    assert make_embedder("lexical", "x").name == "lexical-tfidf"


def test_semantic_layout_separates_folders(corpus):
    from sefs.intelligence import semantic_layout
    names, _, _, x = corpus
    keys = [TOPIC_OF[n] for n in names]
    pts = semantic_layout(x, keys)
    assert pts.shape == (len(names), 2)
    centers = {k: pts[[i for i, kk in enumerate(keys) if kk == k]].mean(axis=0) for k in set(keys)}
    # every document is closer to its own folder centre than to any other
    for i, k in enumerate(keys):
        own = np.linalg.norm(pts[i] - centers[k])
        assert all(own <= np.linalg.norm(pts[i] - c) + 1e-9 for c in centers.values())


def test_semantic_layout_3d(corpus):
    from sefs.intelligence import semantic_layout
    names, _, _, x = corpus
    pts = semantic_layout(x, [TOPIC_OF[n] for n in names], dims=3)
    assert pts.shape == (len(names), 3) and np.abs(pts[:, 2]).max() > 0
