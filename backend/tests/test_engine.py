"""End-to-end engine tests on a real temporary directory (watcher off,
filesystem events are fed in directly so the tests are deterministic)."""

import shutil
from collections import defaultdict

import pytest
from sqlalchemy import select

from sefs.db import File, Folder, Operation
from sefs.document import sha256_file
from sefs.filesystem import FsEvent
from sefs.services import Engine

from conftest import DOCS, TOPIC_OF, fast_settings, settle, write_docs


@pytest.fixture
def engine(workspace):
    write_docs(workspace)
    e = Engine(fast_settings(workspace), watch=False)
    e.start()
    settle(e)
    yield e
    e.stop()


def disk_layout(root):
    out = {}
    for p in root.rglob("*"):
        if p.is_file() and ".sefs" not in p.parts:
            out[p.stem] = p.parent.name if p.parent != root else ""
    return out


def test_initial_organization_groups_by_topic(engine, workspace):
    layout = disk_layout(workspace)
    assert set(layout) == set(DOCS)
    by_folder = defaultdict(set)
    for name, folder in layout.items():
        by_folder[folder].add(TOPIC_OF[name])
    # nothing left in the root, and most folders hold one topic only
    assert "" not in by_folder
    pure = sum(1 for topics in by_folder.values() if len(topics) == 1)
    assert pure >= len(by_folder) - 1
    m = engine.metrics()
    assert m["files"] == len(DOCS) and m["misplaced"] == 0 and m["entropy"] < 0.5


def test_content_hashes_survive_organization(workspace):
    write_docs(workspace)
    before = {p.name: sha256_file(p) for p in workspace.iterdir() if p.is_file()}
    e = Engine(fast_settings(workspace), watch=False)
    e.start()
    settle(e)
    after = {p.name: sha256_file(p) for p in workspace.rglob("*.*") if ".sefs" not in p.parts}
    e.stop()
    assert before == after


def test_new_file_joins_its_topic(engine, workspace):
    with engine.db.session() as s:
        space_folder = s.scalar(select(File).where(File.name == "x_final.txt")).folder_id
    p = workspace / "telescope_notes.txt"
    p.write_text("Astronomers pointed the space telescope at distant galaxies and stars, measuring "
                 "how the universe expands. Dark matter and black holes shape every galaxy.")
    engine.call(engine._handle_fs, FsEvent("created", str(p)))
    settle(engine)
    with engine.db.session() as s:
        f = s.scalar(select(File).where(File.name == "telescope_notes.txt"))
        assert f.folder_id == space_folder
    assert not p.exists()


def test_user_move_is_detected_and_pinned(engine, workspace):
    with engine.db.session() as s:
        f = s.scalar(select(File).where(File.name == "notes_x.txt"))
        src = workspace / f.rel_path
        other = s.scalar(select(Folder).where(Folder.id != f.folder_id, Folder.active,
                                              Folder.is_fallback.is_(False)))
    dst = workspace / other.rel_path / "notes_x.txt"
    shutil.move(src, dst)
    engine.call(engine._handle_fs, FsEvent("moved", str(dst), str(src)))
    settle(engine)
    with engine.db.session() as s:
        f = s.scalar(select(File).where(File.name == "notes_x.txt"))
        assert f.pinned and f.folder_id == other.id and f.rel_path.startswith(other.rel_path)
    assert dst.exists()   # SEFS did not fight the user


def test_windows_style_move_delete_then_create(engine, workspace):
    """Explorer cross-folder moves arrive as delete + create; identity must survive."""
    with engine.db.session() as s:
        f = s.scalar(select(File).where(File.name == "temp2.txt"))
        fid, src = f.id, workspace / f.rel_path
    dst = workspace / "temp2_moved.txt"
    shutil.move(src, dst)
    engine.call(engine._handle_fs, FsEvent("deleted", str(src)))
    engine.call(engine._handle_fs, FsEvent("created", str(dst)))
    settle(engine)
    with engine.db.session() as s:
        f = s.get(File, fid)
        assert f is not None and f.name == "temp2_moved.txt" and f.pinned


def test_rename_in_place_keeps_identity(engine, workspace):
    with engine.db.session() as s:
        f = s.scalar(select(File).where(File.name == "doc12.txt"))
        fid, src = f.id, workspace / f.rel_path
    dst = src.with_name("css_layouts.txt")
    src.rename(dst)
    engine.call(engine._handle_fs, FsEvent("moved", str(dst), str(src)))
    settle(engine)
    with engine.db.session() as s:
        f = s.get(File, fid)
        assert f.name == "css_layouts.txt" and not f.pinned


def test_deletion_removes_from_index(engine, workspace):
    with engine.db.session() as s:
        f = s.scalar(select(File).where(File.name == "random.txt"))
        fid, path = f.id, workspace / f.rel_path
    path.unlink()
    engine.call(engine._handle_fs, FsEvent("deleted", str(path)))
    settle(engine, rounds=6)
    with engine.db.session() as s:
        assert s.get(File, fid) is None


def test_modification_triggers_reanalysis(engine, workspace):
    with engine.db.session() as s:
        f = s.scalar(select(File).where(File.name == "notes_old.txt"))
        fid, path, old_sha = f.id, workspace / f.rel_path, f.sha256
    path.write_text(DOCS["notes_old"] + " Rebalance the portfolio once a year.", encoding="utf-8")
    engine.call(engine._handle_fs, FsEvent("modified", str(path)))
    settle(engine)
    with engine.db.session() as s:
        f = s.get(File, fid)
        assert f.sha256 != old_sha and "Rebalance" in f.text


def test_offline_changes_are_reconciled(workspace):
    write_docs(workspace)
    e = Engine(fast_settings(workspace), watch=False)
    e.start()
    settle(e)
    with e.db.session() as s:
        f = s.scalar(select(File).where(File.name == "untitled.txt"))
        fid, path = f.id, workspace / f.rel_path
    e.stop()
    # while SEFS is "closed": move one file to the root and delete another
    moved = workspace / "react_hooks.txt"
    shutil.move(path, moved)
    gone = next(workspace.rglob("misc_44.txt"))
    gone.unlink()
    e2 = Engine(fast_settings(workspace), watch=False)
    e2.start()
    settle(e2)
    with e2.db.session() as s:
        f = s.get(File, fid)
        assert f is not None and f.name == "react_hooks.txt" and f.pinned
        assert s.scalar(select(File).where(File.name == "misc_44.txt")) is None
    e2.stop()


def test_undo_restores_previous_layout(workspace):
    write_docs(workspace)
    before = sorted(p.name for p in workspace.iterdir())
    e = Engine(fast_settings(workspace), watch=False)
    e.start()
    settle(e)
    res = e.call(e.undo)
    settle(e)
    assert res["undone"] > 0
    assert e.settings.auto_organize is False
    after = sorted(p.name for p in workspace.iterdir() if p.name != ".sefs" and p.is_file())
    assert after == [n for n in before if n != ".sefs"]
    e.stop()


def test_dry_run_moves_nothing(workspace):
    write_docs(workspace)
    before = sorted(p.name for p in workspace.iterdir())
    e = Engine(fast_settings(workspace, dry_run=True), watch=False)
    e.start()
    settle(e)
    m = e.metrics()
    with e.db.session() as s:
        assert s.scalar(select(Operation)) is None or all(
            o.status == "DRY_RUN" for o in s.scalars(select(Operation)).all())
    e.stop()
    assert sorted(p.name for p in workspace.iterdir() if p.name != ".sefs") == \
        [n for n in before if n != ".sefs"]
    assert m["misplaced"] == len(DOCS)   # everything still needs organizing


def test_rename_folder_locks_name(engine, workspace):
    with engine.db.session() as s:
        fo = s.scalar(select(Folder).where(Folder.active, Folder.is_fallback.is_(False)))
    engine.call(engine.rename_folder, fo.id, "My Custom Name")
    settle(engine)
    with engine.db.session() as s:
        fo = s.get(Folder, fo.id)
        assert fo.name == "My Custom Name" and fo.name_locked
    assert (workspace / "My Custom Name").is_dir()


def test_internal_moves_do_not_loop(engine, workspace):
    """Notifications caused by SEFS's own moves must not trigger more work."""
    with engine.db.session() as s:
        f = s.scalar(select(File).where(File.name == "draft_v3.txt"))
        p = workspace / f.rel_path
        n_ops = len(s.scalars(select(Operation)).all())
    src = workspace / "draft_v3.txt"
    engine.suppress.expect_move(src, p)
    engine.call(engine._handle_fs, FsEvent("moved", str(p), str(src)))
    engine.call(engine._handle_fs, FsEvent("modified", str(p)))   # re-checked, hash unchanged
    settle(engine)
    with engine.db.session() as s:
        assert len(s.scalars(select(Operation)).all()) == n_ops
        f = s.scalar(select(File).where(File.name == "draft_v3.txt"))
        assert not f.pinned
