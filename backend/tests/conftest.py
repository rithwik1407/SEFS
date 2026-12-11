import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))

from make_demo_data import DOCS, write_pdf  # noqa: E402
from sefs.config import Settings  # noqa: E402

TOPICS = {
    "ml": ["scan_001", "notes_final2", "draft_v3"],
    "web": ["untitled", "misc_44", "doc12"],
    "finance": ["scan_007", "notes_old", "file_final"],
    "cooking": ["scan_013", "random", "notes_x"],
    "career": ["scan_021", "doc_new", "temp2"],
    "space": ["scan_030", "notes_space", "x_final"],
}
TOPIC_OF = {name: t for t, names in TOPICS.items() for name in names}


def write_docs(root: Path, names=None, pdf=("scan_001", "scan_030")) -> None:
    root.mkdir(parents=True, exist_ok=True)
    for name in names or DOCS:
        if name in pdf:
            write_pdf(root / f"{name}.pdf", DOCS[name])
        else:
            (root / f"{name}.txt").write_text(DOCS[name], encoding="utf-8")


def fast_settings(root: Path, **kw) -> Settings:
    base = dict(embedder="lexical", stability_wait_s=0.1, recluster_debounce_s=0.1,
                reconcile_interval_s=3600)
    base.update(kw)
    return Settings(root=root, **base)


def settle(engine, rounds: int = 3) -> None:
    for _ in range(rounds):
        assert engine.wait_idle(60)
        time.sleep(0.15)
    assert engine.wait_idle(60)


@pytest.fixture
def workspace(tmp_path):
    return tmp_path / "ws"
