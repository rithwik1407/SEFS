"""Integration test with the real OS watcher (inotify here, ReadDirectoryChangesW
on Windows). Slower than the other tests; uses generous timeouts."""

import shutil
import time

from sqlalchemy import select

from sefs.db import File, Folder
from sefs.services import Engine

from conftest import DOCS, fast_settings, write_docs


def wait_for(cond, timeout=30.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.2)
    return False


def test_live_watcher_end_to_end(workspace):
    write_docs(workspace, names=[n for n in DOCS if n != "x_final"])
    e = Engine(fast_settings(workspace, stability_wait_s=0.3, recluster_debounce_s=0.5), watch=True)
    e.start()
    try:
        assert wait_for(lambda: not any(p.is_file() for p in workspace.iterdir())), \
            "root should be organized"

        # 1) a new document is picked up and filed next to its siblings
        (workspace / "x_final.txt").write_text(DOCS["x_final"], encoding="utf-8")

        def filed():
            with e.db.session() as s:
                a = s.scalar(select(File).where(File.name == "x_final.txt"))
                b = s.scalar(select(File).where(File.name == "notes_space.txt"))
                return a is not None and a.folder_id is not None and a.folder_id == b.folder_id
        assert wait_for(filed)

        # 2) the user drags a file into another folder in Explorer -> pinned, not moved back
        with e.db.session() as s:
            f = s.scalar(select(File).where(File.name == "random.txt"))
            other = s.scalar(select(Folder).where(Folder.active, Folder.id != f.folder_id,
                                                  Folder.is_fallback.is_(False)))
            src = workspace / f.rel_path
        dst = workspace / other.rel_path / "random.txt"
        shutil.move(src, dst)

        def pinned():
            with e.db.session() as s:
                f = s.scalar(select(File).where(File.name == "random.txt"))
                return f.pinned and f.folder_id == other.id
        assert wait_for(pinned)
        time.sleep(1.5)
        assert dst.exists()
    finally:
        e.stop()
