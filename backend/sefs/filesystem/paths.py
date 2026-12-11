"""Path helpers. Every filesystem operation in SEFS goes through these so the
root-confinement and Windows naming rules are enforced in one place."""

from __future__ import annotations

import os
import re
from pathlib import Path, PurePosixPath

from ..config import DATA_DIR_NAME, SUPPORTED_EXTENSIONS

_WIN_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10)),
}
_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
# Office lock files, editor swap files, partial downloads
_TEMP_PATTERNS = re.compile(r"^(~\$|\.~|\.#)|(\.(tmp|part|crdownload|swp|download)$)", re.I)


class PathOutsideRoot(ValueError):
    pass


def to_rel(root: Path, path: Path | str) -> str:
    p = Path(path)
    if not p.is_absolute():
        p = root / p
    try:
        rel = os.path.relpath(os.path.abspath(p), os.path.abspath(root))
    except ValueError as exc:  # different drive on Windows
        raise PathOutsideRoot(str(path)) from exc
    if rel == "." or rel.startswith(".." + os.sep) or rel == "..":
        raise PathOutsideRoot(str(path))
    return PurePosixPath(*Path(rel).parts).as_posix()


def to_abs(root: Path, rel: str) -> Path:
    p = (root / Path(*PurePosixPath(rel).parts)).resolve()
    ensure_inside(root, p)
    return p


def ensure_inside(root: Path, path: Path) -> None:
    root_r = os.path.normcase(os.path.abspath(root))
    path_r = os.path.normcase(os.path.abspath(path))
    if os.path.commonpath([root_r, path_r]) != root_r or path_r == root_r:
        raise PathOutsideRoot(str(path))


def is_supported(path: Path | str) -> bool:
    return Path(path).suffix.lower() in SUPPORTED_EXTENSIONS


def is_ignored(rel: str, excluded: list[str] | tuple[str, ...] = ()) -> bool:
    parts = PurePosixPath(rel).parts
    if not parts:
        return True
    if parts[0] == DATA_DIR_NAME:
        return True
    if any(p.startswith(".") for p in parts):
        return True
    if _TEMP_PATTERNS.search(parts[-1]):
        return True
    for ex in excluded:
        ex_parts = PurePosixPath(ex.replace("\\", "/").strip("/")).parts
        if ex_parts and tuple(parts[: len(ex_parts)]) == ex_parts:
            return True
    return False


def safe_folder_name(name: str, max_len: int = 60) -> str:
    """Make a label usable as a Windows (and POSIX) directory name."""
    name = _BAD_CHARS.sub(" ", name)
    name = " ".join(name.split()).strip(" .")
    if not name:
        name = "Unnamed"
    if name.split(".")[0].upper() in _WIN_RESERVED:
        name = f"{name}_"
    if len(name) > max_len:
        name = name[:max_len].rsplit(" ", 1)[0].strip(" .") or name[:max_len]
    return name


def unique_path(path: Path) -> Path:
    """``report.pdf`` -> ``report (2).pdf`` if taken. Never overwrite."""
    if not path.exists():
        return path
    stem, suffix = path.stem, path.suffix
    i = 2
    while True:
        cand = path.with_name(f"{stem} ({i}){suffix}")
        if not cand.exists():
            return cand
        i += 1
