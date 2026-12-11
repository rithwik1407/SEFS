import pytest

from sefs.filesystem import (
    PathOutsideRoot, SelfEventFilter, is_ignored, safe_folder_name, to_abs, to_rel, unique_path,
)


def test_safe_folder_name_windows_rules():
    assert safe_folder_name('Q&A: "C++" <notes>?') == "Q&A C++ notes"
    assert safe_folder_name("CON") == "CON_"
    assert safe_folder_name("trailing dots...") == "trailing dots"
    assert safe_folder_name("   ") == "Unnamed"
    assert len(safe_folder_name("word " * 40)) <= 60


def test_unique_path_never_overwrites(tmp_path):
    p = tmp_path / "a.txt"
    assert unique_path(p) == p
    p.write_text("1")
    assert unique_path(p).name == "a (2).txt"
    (tmp_path / "a (2).txt").write_text("2")
    assert unique_path(p).name == "a (3).txt"


def test_ignored_paths():
    assert is_ignored(".sefs/sefs.db")
    assert is_ignored("folder/.hidden/x.txt")
    assert is_ignored("~$report.docx")
    assert is_ignored("download.pdf.crdownload")
    assert is_ignored("Private/notes.txt", ["Private"])
    assert not is_ignored("Machine Learning/notes.txt")


def test_root_confinement(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    assert to_rel(root, root / "a" / "b.txt") == "a/b.txt"
    with pytest.raises(PathOutsideRoot):
        to_rel(root, tmp_path / "other.txt")
    with pytest.raises(PathOutsideRoot):
        to_abs(root, "../escape.txt")
    with pytest.raises(PathOutsideRoot):
        to_rel(root, root)


def test_self_event_filter_consumes_own_move(tmp_path):
    f = SelfEventFilter(ttl=5)
    a, b, c = tmp_path / "a.txt", tmp_path / "T" / "a.txt", tmp_path / "U" / "a.txt"
    f.expect_move(a, b)
    assert f.is_own("moved", str(b), str(a))
    assert not f.is_own("modified", str(b))      # file edits are always re-checked
    # ...but the user moving it again right afterwards is NOT ours
    assert not f.is_own("moved", str(c), str(b))
    assert not f.is_own("moved", str(b), str(a))  # consumed


def test_self_event_filter_windows_shape(tmp_path):
    f = SelfEventFilter(ttl=5)
    a, b = tmp_path / "a.txt", tmp_path / "T" / "a.txt"
    f.expect_move(a, b)
    assert f.is_own("deleted", str(a))
    assert not f.is_own("deleted", str(a))        # consumed


def test_self_event_filter_dirs_and_expiry(tmp_path):
    import time
    f = SelfEventFilter(ttl=0.2)
    f.expect_dir(tmp_path / "New")
    assert f.is_own("created", str(tmp_path / "New"), is_dir=True)
    f.expect_move(tmp_path / "Old", tmp_path / "Renamed", is_dir=True)
    assert f.is_own("moved", str(tmp_path / "Renamed" / "x.txt"), str(tmp_path / "Old" / "x.txt"))
    time.sleep(0.25)
    assert not f.is_own("created", str(tmp_path / "New"), is_dir=True)
