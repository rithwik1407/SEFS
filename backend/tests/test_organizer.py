import pytest
from sqlalchemy import select

from sefs.db import Database, Operation
from sefs.document import sha256_file
from sefs.filesystem import MoveError, Organizer, SelfEventFilter


@pytest.fixture
def env(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    db = Database(tmp_path / "t.db")
    org = Organizer(root, SelfEventFilter())
    yield root, db, org
    db.dispose()


def test_move_preserves_content_and_journals(env):
    root, db, org = env
    f = root / "a.txt"
    f.write_text("hello")
    sha = sha256_file(f)
    with db.session() as s:
        res = org.move_file(s, 1, "a.txt", "Topic", sha, "b1")
        assert res.dst_rel == "Topic/a.txt"
        op = s.get(Operation, res.op_id)
        assert op.status == "COMMITTED"
    assert not f.exists()
    assert sha256_file(root / "Topic" / "a.txt") == sha


def test_move_never_overwrites(env):
    root, db, org = env
    (root / "Topic").mkdir()
    (root / "Topic" / "a.txt").write_text("existing")
    (root / "a.txt").write_text("incoming")
    with db.session() as s:
        res = org.move_file(s, 1, "a.txt", "Topic", sha256_file(root / "a.txt"), "b1")
    assert res.dst_rel == "Topic/a (2).txt"
    assert (root / "Topic" / "a.txt").read_text() == "existing"
    assert (root / "Topic" / "a (2).txt").read_text() == "incoming"


def test_move_refuses_changed_file(env):
    root, db, org = env
    (root / "a.txt").write_text("v1")
    with db.session() as s:
        with pytest.raises(MoveError):
            org.move_file(s, 1, "a.txt", "Topic", "0" * 64, "b1")
        op = s.scalars(select(Operation)).one()
        assert op.status == "ROLLED_BACK"
    assert (root / "a.txt").exists()


def test_dry_run_touches_nothing(env):
    root, db, org = env
    org.dry_run = True
    (root / "a.txt").write_text("x")
    with db.session() as s:
        org.move_file(s, 1, "a.txt", "Topic", "", "b1")
    assert (root / "a.txt").exists() and not (root / "Topic").exists()


def test_undo_batch(env):
    root, db, org = env
    for n in ("a", "b"):
        (root / f"{n}.txt").write_text(n)
    with db.session() as s:
        for n in ("a", "b"):
            org.move_file(s, None, f"{n}.txt", "T", sha256_file(root / f"{n}.txt"), "batch")
        undone = org.undo_batch(s, "batch")
    assert len(undone) == 2
    assert (root / "a.txt").read_text() == "a" and (root / "b.txt").read_text() == "b"
    assert org.remove_dir_if_empty("T") and not (root / "T").exists()


def test_remove_dir_only_when_empty(env):
    root, db, org = env
    (root / "T").mkdir()
    (root / "T" / "keep.txt").write_text("x")
    assert not org.remove_dir_if_empty("T")
    assert (root / "T" / "keep.txt").exists()


def test_crash_recovery(env):
    root, db, org = env
    (root / "T").mkdir()
    (root / "done.txt").write_text("1")
    (root / "T" / "done.txt").write_text("1")
    (root / "done.txt").unlink()           # move finished, journal not updated
    (root / "never.txt").write_text("2")   # move never started
    with db.session() as s:
        s.add(Operation(batch_id="x", kind="move", src="done.txt", dst="T/done.txt", status="PENDING"))
        s.add(Operation(batch_id="x", kind="move", src="never.txt", dst="T/never.txt", status="PENDING"))
        s.commit()
        assert org.recover(s) == 2
        statuses = {o.src: o.status for o in s.scalars(select(Operation)).all()}
    assert statuses == {"done.txt": "COMMITTED", "never.txt": "ROLLED_BACK"}
    assert (root / "never.txt").exists() and (root / "T" / "done.txt").exists()


def test_rename_dir(env):
    root, db, org = env
    (root / "Old").mkdir()
    (root / "Old" / "f.txt").write_text("x")
    with db.session() as s:
        res = org.rename_dir(s, "Old", "New", "b")
    assert res.dst_rel == "New" and (root / "New" / "f.txt").exists()


def test_old_database_gets_new_columns(tmp_path):
    import sqlite3
    db_path = tmp_path / "old.db"
    con = sqlite3.connect(db_path)
    con.execute("CREATE TABLE files (id INTEGER PRIMARY KEY, rel_path VARCHAR(1024), name VARCHAR(255))")
    con.commit()
    con.close()
    db = Database(db_path)
    cols = {r[1] for r in sqlite3.connect(db_path).execute("PRAGMA table_info(files)")}
    assert {"z", "target_folder_id", "pinned"} <= cols
    db.dispose()
