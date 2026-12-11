"""Recognises filesystem events caused by SEFS itself.

Before SEFS moves or creates anything it registers the exact operation here.
The watcher then drops the matching notifications, so SEFS never reacts to
its own moves (which would loop forever) - while a user moving the same file
a second later is still seen, because only the registered (kind, path) pairs
are swallowed, not everything that touches the path.

Windows reports a cross-folder move as ``deleted`` + ``created``, Linux and
same-folder renames as one ``moved``; both shapes are recognised. File
``created``/``modified`` notifications are never dropped: the engine re-hashes
and ignores them when nothing changed.
"""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path


def _key(path: Path | str) -> str:
    return os.path.normcase(os.path.abspath(path))


class SelfEventFilter:
    def __init__(self, ttl: float = 10.0) -> None:
        self.ttl = ttl
        self._src: dict[str, float] = {}       # paths we are moving away from
        self._dst: dict[str, float] = {}       # paths we are moving to
        self._dirs: dict[str, float] = {}      # dirs we create / remove
        self._moved_dirs: dict[str, float] = {}  # dirs we rename (children follow)
        self._lock = threading.Lock()

    # ---- registration (called by the organizer) ----
    def expect_move(self, src: Path | str, dst: Path | str, is_dir: bool = False) -> None:
        until = time.monotonic() + self.ttl
        with self._lock:
            self._src[_key(src)] = until
            self._dst[_key(dst)] = until
            if is_dir:
                self._moved_dirs[_key(src)] = until
                self._moved_dirs[_key(dst)] = until

    def expect_dir(self, path: Path | str) -> None:
        with self._lock:
            self._dirs[_key(path)] = time.monotonic() + self.ttl

    # ---- matching (called on the engine thread) ----
    def _expire(self) -> None:
        now = time.monotonic()
        for d in (self._src, self._dst, self._dirs, self._moved_dirs):
            for k in [k for k, t in d.items() if t <= now]:
                del d[k]

    def _under_moved_dir(self, k: str) -> bool:
        return any(k.startswith(d + os.sep) for d in self._moved_dirs)

    def is_own(self, kind: str, path: str | None, src_path: str | None = None,
               is_dir: bool = False) -> bool:
        if not path:
            return False
        k = _key(path)
        with self._lock:
            self._expire()
            if kind == "moved" and src_path:
                s = _key(src_path)
                if s in self._src and k in self._dst:
                    del self._src[s]      # consumed: a later user move is not ours
                    return True
                return self._under_moved_dir(s) and self._under_moved_dir(k)
            if kind == "deleted":
                if k in self._src:
                    del self._src[k]
                    return True
                return k in self._dirs or self._under_moved_dir(k)
            if kind in ("created", "modified") and is_dir:
                return k in self._dirs or k in self._moved_dirs or self._under_moved_dir(k)
            # created/modified *files* are never swallowed: re-checking them is
            # cheap (the engine compares hashes) and it means a user editing a
            # file right after SEFS moved it is never missed.
            return False
