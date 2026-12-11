"""Thin wrapper around watchdog. It only translates OS notifications into
``FsEvent`` objects; debouncing, stability checks and the decision of what an
event *means* live in the engine, which processes events on one thread."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class FsEvent:
    kind: str                 # created|modified|deleted|moved|overflow
    path: str                 # absolute path (destination for moves)
    src_path: str | None = None
    is_dir: bool = False


class _Handler(FileSystemEventHandler):
    def __init__(self, sink: Callable[[FsEvent], None]) -> None:
        self.sink = sink

    def on_any_event(self, event: FileSystemEvent) -> None:
        et = event.event_type
        try:
            if et == "moved":
                self.sink(FsEvent("moved", str(event.dest_path), str(event.src_path), event.is_directory))
            elif et in ("created", "modified", "deleted"):
                self.sink(FsEvent(et, str(event.src_path), None, event.is_directory))
            elif et == "closed":  # Linux: a writer closed the file -> good moment to check it
                self.sink(FsEvent("modified", str(event.src_path), None, event.is_directory))
        except Exception:  # never let a handler bug kill the observer thread
            log.exception("watcher sink failed for %s", event)


class Watcher:
    def __init__(self, root: Path, sink: Callable[[FsEvent], None]) -> None:
        self.root = root
        self.sink = sink
        self._observer: Observer | None = None

    def start(self) -> None:
        if self._observer:
            return
        obs = Observer()
        obs.schedule(_Handler(self.sink), str(self.root), recursive=True)
        obs.daemon = True
        obs.start()
        self._observer = obs
        log.info("watching %s", self.root)

    def stop(self) -> None:
        if self._observer:
            self._observer.stop()
            self._observer.join(timeout=5)
            self._observer = None

    @property
    def alive(self) -> bool:
        return bool(self._observer and self._observer.is_alive())
