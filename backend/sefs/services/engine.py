"""The SEFS engine: turns filesystem events into semantic organization.

Threading model
---------------
All state-changing work runs on ONE worker thread, fed by a queue. The
watchdog thread only enqueues events and API calls enqueue jobs and wait for
the result. Serializing everything removes a whole class of races
(two events for the same file, a move while re-clustering, ...). Read-only API
calls go straight to SQLite and to the immutable ``SemanticIndex`` snapshot.

Event flow
----------
watcher -> _handle_fs -> (debounce + stability check) -> _process_path
        -> extraction / embedding -> schedule recluster (debounced)
        -> recluster -> (auto_organize) organize -> broadcast to the UI
"""

from __future__ import annotations

import logging
import os
import posixpath
import queue
import threading
import time
from collections import defaultdict
from concurrent.futures import Future
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import Settings
from ..db import Chunk, Database, Event, File, Folder, Operation, Snapshot
from ..document import chunk_pages, clean_text, extract, sha256_file, summarize
from ..filesystem import (
    FsEvent, MoveError, Organizer, PathOutsideRoot, SelfEventFilter, Watcher,
    is_ignored, is_supported, new_batch_id, safe_folder_name, to_abs, to_rel,
)
from ..document.extract import Page
from ..intelligence import (
    FALLBACK, SemanticIndex, assign, auto_threshold, cluster_embeddings,
    document_keywords, document_vector, from_bytes, keep_existing_name,
    label_groups, l2_normalize, make_embedder, semantic_layout, to_bytes,
)

log = logging.getLogger(__name__)

Listener = Callable[[dict], None]


def _now() -> float:
    return time.monotonic()


class Engine:
    def __init__(self, settings: Settings, watch: bool = True) -> None:
        self.settings = settings
        settings.ensure_dirs()
        self.root: Path = settings.root
        self.db = Database(settings.db_path)
        self.suppress = SelfEventFilter()
        self.organizer = Organizer(self.root, self.suppress, dry_run=settings.dry_run)
        self.embedder = make_embedder(settings.embedder, settings.model_name)
        self.index = SemanticIndex(self.embedder)
        self.watcher = Watcher(self.root, self._enqueue_fs) if watch else None

        self._q: "queue.Queue[tuple[Future | None, Callable, tuple]]" = queue.Queue()
        self._pending: dict[str, float] = {}             # rel path -> due time
        self._pending_stat: dict[str, tuple[int, float]] = {}
        self._pending_retries: dict[str, int] = defaultdict(int)
        self._missing: dict[int, float] = {}             # file id -> forget-after time
        self._recluster_due: float | None = None
        self._next_reconcile = _now() + settings.reconcile_interval_s
        self._listeners: list[Listener] = []
        self._listeners_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

        self.state = "idle"
        self.last_recluster: datetime | None = None
        self.last_error: str | None = None
        self.threshold_used: float | None = None

    # ------------------------------------------------------------------
    # lifecycle
    # ------------------------------------------------------------------
    def start(self) -> None:
        if self._thread:
            return
        with self.db.session() as s:
            n = self.organizer.recover(s)
            if n:
                self._log(s, "recovery", f"Finished {n} move{'s' if n != 1 else ''} interrupted when SEFS last closed")
        self._thread = threading.Thread(target=self._run, name="sefs-engine", daemon=True)
        self._thread.start()
        self.submit(self._reconcile, True)
        if self.watcher:
            self.watcher.start()

    def stop(self) -> None:
        if self.watcher:
            self.watcher.stop()
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=10)
            self._thread = None
        self.db.dispose()

    def submit(self, fn: Callable, *args) -> Future:
        fut: Future = Future()
        self._q.put((fut, fn, args))
        return fut

    def call(self, fn: Callable, *args, timeout: float = 300) -> Any:
        """Run ``fn`` on the engine thread and wait for its result."""
        if threading.current_thread() is self._thread:
            return fn(*args)
        return self.submit(fn, *args).result(timeout=timeout)

    def wait_idle(self, timeout: float = 30) -> bool:
        """Block until the queue, pending checks and reclusters are drained (tests/CLI)."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            self.call(lambda: None)
            if not self._pending and self._recluster_due is None and self._q.empty() \
                    and not self._missing:
                return True
            time.sleep(0.05)
        return False

    # ------------------------------------------------------------------
    # pub/sub for the UI
    # ------------------------------------------------------------------
    def subscribe(self, fn: Listener) -> Callable[[], None]:
        with self._listeners_lock:
            self._listeners.append(fn)

        def unsubscribe() -> None:
            with self._listeners_lock:
                if fn in self._listeners:
                    self._listeners.remove(fn)
        return unsubscribe

    def _broadcast(self, payload: dict) -> None:
        with self._listeners_lock:
            listeners = list(self._listeners)
        for fn in listeners:
            try:
                fn(payload)
            except Exception:
                log.exception("listener failed")

    def _log(self, s: Session, kind: str, message: str, *, source: str = "system",
             path: str | None = None, old_path: str | None = None,
             file_id: int | None = None) -> None:
        ev = Event(kind=kind, source=source, message=message, path=path,
                   old_path=old_path, file_id=file_id)
        s.add(ev)
        s.flush()
        self._broadcast({"type": "activity", "event": event_dict(ev)})

    def _set_state(self, state: str) -> None:
        if state != self.state:
            self.state = state
            self._broadcast({"type": "status", "state": state})

    # ------------------------------------------------------------------
    # worker loop
    # ------------------------------------------------------------------
    def _run(self) -> None:
        while not self._stop.is_set():
            timeout = max(0.05, min(1.0, self._next_deadline() - _now()))
            try:
                fut, fn, args = self._q.get(timeout=timeout)
            except queue.Empty:
                fut = None
                fn = None
            if fn is not None:
                try:
                    result = fn(*args)
                    if fut:
                        fut.set_result(result)
                except Exception as exc:
                    log.exception("engine job failed")
                    self.last_error = str(exc)
                    if fut:
                        fut.set_exception(exc)
            try:
                self._tick()
            except Exception as exc:
                log.exception("engine tick failed")
                self.last_error = str(exc)
                self._set_state("idle")

    def _next_deadline(self) -> float:
        cands = [self._next_reconcile]
        if self._pending:
            cands.append(min(self._pending.values()))
        if self._recluster_due is not None:
            cands.append(self._recluster_due)
        if self._missing:
            cands.append(min(self._missing.values()))
        return min(cands)

    def _tick(self) -> None:
        now = _now()
        for rel in [r for r, due in self._pending.items() if due <= now]:
            self._pending.pop(rel, None)
            self._process_path(rel)
        if self._missing and min(self._missing.values()) <= now:
            self._forget_missing(now)
        if (self._recluster_due is not None and self._recluster_due <= now
                and not self._pending and not self._missing):
            self._recluster_due = None
            self.recluster()
        if now >= self._next_reconcile:
            self._next_reconcile = now + self.settings.reconcile_interval_s
            self._reconcile(False)
        if not self._pending and self._recluster_due is None and self.state != "idle":
            self._set_state("idle")

    def _schedule_recluster(self) -> None:
        self._recluster_due = _now() + self.settings.recluster_debounce_s

    def _schedule_path(self, rel: str, delay: float | None = None) -> None:
        self._pending[rel] = _now() + (self.settings.stability_wait_s if delay is None else delay)
        self._set_state("processing")

    # ------------------------------------------------------------------
    # filesystem events
    # ------------------------------------------------------------------
    def _enqueue_fs(self, ev: FsEvent) -> None:  # called on the watchdog thread
        self._q.put((None, self._handle_fs, (ev,)))

    def _rel(self, path: str | None) -> str | None:
        if not path:
            return None
        try:
            return to_rel(self.root, path)
        except PathOutsideRoot:
            return None

    def _handle_fs(self, ev: FsEvent) -> None:
        if self.suppress.is_own(ev.kind, ev.path, ev.src_path, ev.is_dir):
            return
        excluded = self.settings.excluded_dirs
        rel = self._rel(ev.path)
        src_rel = self._rel(ev.src_path)

        if ev.kind == "moved":
            src_ok = src_rel is not None and not is_ignored(src_rel, excluded)
            dst_ok = rel is not None and not is_ignored(rel, excluded)
            if ev.is_dir:
                if src_ok and dst_ok:
                    self._on_dir_moved(src_rel, rel)
                elif src_ok:
                    self._on_deleted(src_rel, True)
                elif dst_ok:
                    self._scan_dir(rel)
                return
            src_ok = src_ok and is_supported(src_rel)
            dst_ok = dst_ok and is_supported(rel)
            if src_ok and dst_ok:
                self._on_file_moved(src_rel, rel)
            elif src_ok:
                self._on_deleted(src_rel, False)
            elif dst_ok:
                self._schedule_path(rel)   # e.g. "report.pdf.crdownload" -> "report.pdf"
            return

        if rel is None or is_ignored(rel, excluded):
            return
        if ev.kind == "deleted":
            self._on_deleted(rel, ev.is_dir)
        elif ev.kind == "created" and ev.is_dir:
            self._scan_dir(rel)            # a folder dropped in with files inside
        elif ev.kind in ("created", "modified") and not ev.is_dir and is_supported(rel):
            self._schedule_path(rel)
        elif ev.kind == "overflow":
            self._reconcile(False)

    def _scan_dir(self, rel: str) -> None:
        base = to_abs(self.root, rel)
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            for name in filenames:
                r = to_rel(self.root, Path(dirpath) / name)
                if is_supported(r) and not is_ignored(r, self.settings.excluded_dirs):
                    self._schedule_path(r)

    def _on_deleted(self, rel: str, is_dir: bool) -> None:
        # Windows reports a cross-folder move as delete + create. Don't forget
        # the file straight away: if the same content reappears within the grace
        # period it is matched by hash and treated as a move.
        grace = self.settings.stability_wait_s + 3.0
        with self.db.session() as s:
            if is_dir:
                files = s.scalars(select(File).where(File.rel_path.like(f"{_like(rel)}/%", escape="\\"))).all()
            else:
                files = [f for f in [s.scalar(select(File).where(File.rel_path == rel))] if f]
            for f in files:
                f.status = "missing"
                self._missing[f.id] = _now() + grace
        self._pending.pop(rel, None)

    def _forget_missing(self, now: float) -> None:
        due = [fid for fid, t in self._missing.items() if t <= now]
        with self.db.session() as s:
            for fid in due:
                self._missing.pop(fid, None)
                f = s.get(File, fid)
                if f is None or f.status != "missing":
                    continue
                if to_abs(self.root, f.rel_path).exists():   # came back
                    f.status = "pending"
                    self._schedule_path(f.rel_path, 0)
                    continue
                self._log(s, "file_deleted", f"{f.name} was deleted", source="user",
                          path=f.rel_path, file_id=f.id)
                s.delete(f)
            self._deactivate_empty_folders(s)
        self._schedule_recluster()

    def _on_file_moved(self, src_rel: str, dst_rel: str) -> None:
        with self.db.session() as s:
            f = s.scalar(select(File).where(File.rel_path == src_rel))
            if f is None:
                self._schedule_path(dst_rel)
                return
            self._apply_user_move(s, f, dst_rel)
        self._schedule_recluster()

    def _apply_user_move(self, s: Session, f: File, dst_rel: str) -> None:
        old = f.rel_path
        old_parent, new_parent = posixpath.dirname(old), posixpath.dirname(dst_rel)
        f.rel_path = dst_rel
        f.name = posixpath.basename(dst_rel)
        f.ext = posixpath.splitext(dst_rel)[1].lower()
        if f.status == "missing":
            f.status = "ready" if f.text else "pending"
        self._missing.pop(f.id, None)
        if old_parent != new_parent:
            folder = self._folder_for_dir(s, new_parent)
            f.folder_id = folder.id if folder else None
            f.target_folder_id = f.folder_id
            # The user put it there on purpose: respect that and stop auto-moving it.
            f.pinned = True
            where = folder.name if folder else (new_parent or "the root folder")
            self._log(s, "user_move", f"You moved {f.name} to {where}. SEFS will leave it there.",
                      source="user", path=dst_rel, old_path=old, file_id=f.id)
        else:
            self._log(s, "file_renamed", f"Renamed {posixpath.basename(old)} to {f.name}",
                      source="user", path=dst_rel, old_path=old, file_id=f.id)

    def _on_dir_moved(self, src_rel: str, dst_rel: str) -> None:
        with self.db.session() as s:
            folder = s.scalar(select(Folder).where(Folder.rel_path == src_rel))
            files = s.scalars(select(File).where(File.rel_path.like(f"{_like(src_rel)}/%", escape="\\"))).all()
            for f in files:
                f.rel_path = dst_rel + f.rel_path[len(src_rel):]
            if folder:
                folder.rel_path = dst_rel
                new_name = posixpath.basename(dst_rel)
                if new_name != folder.name:
                    folder.name = new_name
                    folder.name_locked = True   # user's name wins from now on
                    folder.pending_name = None
                self._log(s, "folder_renamed", f"You renamed a folder to \"{new_name}\". SEFS keeps your name.",
                          source="user", path=dst_rel, old_path=src_rel)
            else:
                self._log(s, "folder_moved", f"You moved the folder {src_rel} to {dst_rel}",
                          source="user", path=dst_rel, old_path=src_rel)
        self._schedule_recluster()

    def _folder_for_dir(self, s: Session, rel_dir: str) -> Folder | None:
        if not rel_dir:
            return None
        return s.scalar(select(Folder).where(Folder.rel_path == rel_dir))

    # ------------------------------------------------------------------
    # per-file processing
    # ------------------------------------------------------------------
    def _process_path(self, rel: str) -> None:
        path = to_abs(self.root, rel)
        if not path.is_file():
            return
        try:
            st = path.stat()
        except OSError:
            return
        # Stability: size and mtime must not change between two checks, and
        # the file must be readable (Word/Acrobat may still hold a lock).
        sig = (st.st_size, st.st_mtime)
        if self._pending_stat.get(rel) != sig:
            self._pending_stat[rel] = sig
            self._schedule_path(rel, self.settings.stability_wait_s / 2)
            return
        try:
            sha = sha256_file(path)
        except OSError:
            self._pending_retries[rel] += 1
            if self._pending_retries[rel] < 20:
                self._schedule_path(rel, 2.0)
            return
        self._pending_stat.pop(rel, None)
        self._pending_retries.pop(rel, None)

        with self.db.session() as s:
            f = s.scalar(select(File).where(File.rel_path == rel))
            if f is None:
                moved = self._find_moved(s, sha)
                if moved is not None:
                    self._apply_user_move(s, moved, rel)
                    moved.size, moved.mtime = st.st_size, st.st_mtime
                    self._schedule_recluster()
                    return
            if f is not None and f.sha256 == sha and f.status in ("ready", "empty"):
                f.size, f.mtime = st.st_size, st.st_mtime
                return
            is_new = f is None
            if is_new:
                folder = self._folder_for_dir(s, posixpath.dirname(rel))
                f = File(rel_path=rel, name=path.name, ext=path.suffix.lower(),
                         folder_id=folder.id if folder else None)
                s.add(f)
            f.size, f.mtime, f.sha256 = st.st_size, st.st_mtime, sha
            self._analyze(s, f, path)
            msg = f"Added {f.name}" if is_new else f"{f.name} changed, read it again"
            self._log(s, "file_added" if is_new else "file_modified", msg,
                      source="user", path=rel, file_id=f.id)
        self._schedule_recluster()

    def _find_moved(self, s: Session, sha: str) -> File | None:
        """A known file whose old path is gone but whose content just appeared elsewhere."""
        for cand in s.scalars(select(File).where(File.sha256 == sha)).all():
            if cand.status == "missing" or not to_abs(self.root, cand.rel_path).exists():
                return cand
        return None

    def _analyze(self, s: Session, f: File, path: Path) -> None:
        self._set_state("processing")
        doc = extract(path, self.settings.max_chars)
        f.page_count = doc.page_count
        f.processed_at = datetime.now(timezone.utc)
        f.chunks.clear()
        if doc.status != "ok":
            f.status = "empty" if doc.status == "empty" else "error"
            f.error = doc.error
            f.text, f.summary, f.word_count = "", "", 0
            f.embedding = None
            return
        pages = [Page(p.number, clean_text(p.text)) for p in doc.pages]
        text = "\n\n".join(p.text for p in pages if p.text)
        f.text = text
        f.summary = summarize(text)
        f.word_count = len(text.split())
        f.error = None
        chunks = chunk_pages(pages, self.settings.chunk_size, self.settings.chunk_overlap)
        f.chunks.extend(Chunk(idx=c.idx, page=c.page, text=c.text) for c in chunks)
        f.status = "ready"
        if not self.embedder.corpus_dependent and chunks:
            vecs = self.embedder.encode([c.text for c in chunks])
            for ch, v in zip(f.chunks, vecs):
                ch.embedding = to_bytes(v)
            f.embedding = to_bytes(document_vector(vecs, [len(c.text) for c in chunks]))
            f.embedding_model = self.embedder.name
        else:
            f.embedding_model = self.embedder.name

    # ------------------------------------------------------------------
    # reconciliation: disk is the source of truth
    # ------------------------------------------------------------------
    def _reconcile(self, initial: bool) -> None:
        """Full scan. Catches anything the watcher missed (buffer overflow,
        changes while SEFS was closed) and matches offline moves by hash."""
        self._set_state("processing")
        on_disk: dict[str, os.stat_result] = {}
        for dirpath, dirnames, filenames in os.walk(self.root):
            rel_dir = "" if Path(dirpath) == self.root else to_rel(self.root, dirpath)
            dirnames[:] = [d for d in dirnames
                           if not is_ignored(posixpath.join(rel_dir, d) if rel_dir else d,
                                             self.settings.excluded_dirs)]
            for name in filenames:
                rel = posixpath.join(rel_dir, name) if rel_dir else name
                if is_supported(rel) and not is_ignored(rel, self.settings.excluded_dirs):
                    try:
                        on_disk[rel] = (Path(dirpath) / name).stat()
                    except OSError:
                        continue
        changed = False
        with self.db.session() as s:
            known = {f.rel_path: f for f in s.scalars(select(File)).all()}
            gone = {rel: f for rel, f in known.items() if rel not in on_disk}
            new = [rel for rel in on_disk if rel not in known]
            # offline moves/renames: same content, new path
            by_sha: dict[str, File] = {}
            for f in gone.values():
                by_sha.setdefault(f.sha256, f)
            for rel in list(new):
                try:
                    sha = sha256_file(to_abs(self.root, rel))
                except OSError:
                    continue
                f = by_sha.pop(sha, None)
                if f is not None:
                    gone.pop(f.rel_path, None)
                    self._apply_user_move(s, f, rel)
                    new.remove(rel)
                    changed = True
            for f in gone.values():
                self._log(s, "file_deleted", f"{f.name} was deleted while SEFS was not watching",
                          source="user", path=f.rel_path, file_id=f.id)
                s.delete(f)
                changed = True
            for rel, f in known.items():
                if rel in on_disk and rel not in gone:
                    st = on_disk[rel]
                    if f.status in ("pending", "missing", "error") or \
                            st.st_size != f.size or abs(st.st_mtime - f.mtime) > 1e-3:
                        f.status = "pending" if f.status == "missing" else f.status
                        self._schedule_path(rel, 0)
            for rel in new:
                self._schedule_path(rel, 0)
            # files sitting in a semantic folder: keep folder_id in sync with disk
            folders = {fo.rel_path: fo.id for fo in s.scalars(select(Folder)).all()}
            for f in s.scalars(select(File)).all():
                fid = folders.get(posixpath.dirname(f.rel_path))
                if f.folder_id != fid:
                    f.folder_id = fid
                    changed = True
            self._deactivate_empty_folders(s)
            if initial:
                self._log(s, "scan", f"Scanned the workspace: {len(on_disk)} documents")
        if changed or initial:
            self._schedule_recluster()

    # ------------------------------------------------------------------
    # semantic index + clustering
    # ------------------------------------------------------------------
    def _rebuild_index(self, s: Session, files: list[File]) -> None:
        emb = self.embedder
        texts = [f.text for f in files]
        chunk_rows = s.execute(
            select(Chunk.file_id, Chunk.text, Chunk.page, Chunk.embedding)
            .where(Chunk.file_id.in_([f.id for f in files])).order_by(Chunk.file_id, Chunk.idx)
        ).all()
        if emb.corpus_dependent:
            emb.fit(texts)
            doc = emb.encode(texts)
            cmat = emb.encode([r.text for r in chunk_rows]) if chunk_rows else np.zeros((0, doc.shape[1]), np.float32)
        else:
            vecs = []
            for f in files:
                v = from_bytes(f.embedding)
                if v is None or f.embedding_model != emb.name:
                    path = to_abs(self.root, f.rel_path)
                    self._analyze(s, f, path)
                    v = from_bytes(f.embedding)
                vecs.append(v)
            doc = l2_normalize(np.stack(vecs))
            cvecs = [from_bytes(r.embedding) for r in chunk_rows]
            if chunk_rows and all(v is not None for v in cvecs):
                cmat = np.stack(cvecs)
            elif chunk_rows:
                cmat = emb.encode([r.text for r in chunk_rows])
            else:
                cmat = np.zeros((0, doc.shape[1]), np.float32)
        self.index = SemanticIndex(
            embedder=emb, file_ids=[f.id for f in files], doc_matrix=doc,
            chunk_file_ids=np.array([r.file_id for r in chunk_rows], dtype=int),
            chunk_texts=[r.text for r in chunk_rows],
            chunk_pages=[r.page for r in chunk_rows], chunk_matrix=cmat,
        )

    def recluster(self) -> dict:
        self._set_state("clustering")
        with self.db.session() as s:
            files = s.scalars(select(File).where(File.status == "ready").order_by(File.id)).all()
            if not files:
                self.index = SemanticIndex(self.embedder)
                self._deactivate_empty_folders(s)
                return {"files": 0, "folders": 0}
            self._rebuild_index(s, files)
            x = self.index.doc_matrix
            folders = {fo.id: fo for fo in s.scalars(select(Folder).where(Folder.active)).all()}
            fallback_ids = {fid for fid, fo in folders.items() if fo.is_fallback}

            # Files the user pinned outside any semantic folder (or into Unsorted)
            # are left completely alone.
            part = [i for i, f in enumerate(files)
                    if not (f.pinned and (f.folder_id is None or f.folder_id in fallback_ids))]
            pinned = [files[i].pinned for i in part]
            current = [
                files[i].folder_id if files[i].folder_id in folders and files[i].folder_id not in fallback_ids
                else None for i in part
            ]
            xp = x[part] if part else np.zeros((0, x.shape[1]))
            threshold = self.settings.similarity_threshold
            if threshold is None or threshold <= 0:
                threshold = auto_threshold(xp)
            self.threshold_used = float(threshold)
            labels = cluster_embeddings(xp, threshold, self.settings.min_cluster_size)
            res = assign(xp, labels, current, pinned, self.settings.hysteresis_margin, threshold)

            groups: dict[Any, list[str]] = defaultdict(list)
            for j, i in enumerate(part):
                groups[res.placements[j].key].append(files[i].text)
            names = label_groups({k: v for k, v in groups.items() if k != FALLBACK})

            used = {fo.rel_path.lower() for fo in s.scalars(select(Folder)).all()}
            key_folder: dict[Any, Folder] = {}
            for key in groups:
                if key == FALLBACK:
                    key_folder[key] = self._fallback_folder(s, used)
                    continue
                lab = names[key]
                if isinstance(key, tuple):  # brand-new group
                    rel = self._unique_folder_rel(lab.name, used)
                    fo = Folder(name=posixpath.basename(rel), rel_path=rel, active=True)
                    s.add(fo)
                    s.flush()
                    self._log(s, "folder_created", f"Created folder \"{fo.name}\" for {len(groups[key])} related documents", path=rel)
                else:
                    fo = folders[key]
                    want = safe_folder_name(lab.name)
                    if (not fo.name_locked and want != fo.name
                            and not keep_existing_name(fo.name, lab.keywords)):
                        fo.pending_name = want
                    else:
                        fo.pending_name = None
                fo.active = True
                fo.keywords = ", ".join(lab.keywords[:10])
                fo.label_reason = lab.reason
                key_folder[key] = fo

            for key, fo in key_folder.items():
                if key in res.centroids:
                    fo.centroid = to_bytes(res.centroids[key])
                    fo.cohesion = res.cohesion.get(key, 0.0)

            changed = sum(1 for key in key_folder if isinstance(key, tuple))
            for j, i in enumerate(part):
                p, f = res.placements[j], files[i]
                if f.target_folder_id != key_folder[p.key].id:
                    changed += 1
                f.target_folder_id = key_folder[p.key].id
                f.folder_similarity = p.similarity
                f.entropy = p.entropy
                ru = key_folder.get(p.runner_up) if p.runner_up is not None else None
                f.runner_up_folder_id = ru.id if ru else None
                f.runner_up_similarity = p.runner_up_similarity
            part_set = set(part)
            for i, f in enumerate(files):
                if i not in part_set:
                    f.target_folder_id = f.folder_id
                    f.entropy = 0.0

            for f, kws in zip(files, document_keywords([f.text for f in files])):
                f.keywords = ", ".join(kws)
            layout_keys = [f.target_folder_id if f.target_folder_id is not None else ("solo", f.id)
                           for f in files]
            for f, (px, py, pz) in zip(files, semantic_layout(x, layout_keys, dims=3)):
                f.x, f.y, f.z = float(px), float(py), float(pz)

            metrics = self._metrics(s)
            s.add(Snapshot(entropy=metrics["entropy"], disorder=metrics["disorder"],
                           file_count=metrics["files"], folder_count=metrics["folders"]))
            self.last_recluster = datetime.now(timezone.utc)
            s.flush()
            if changed:
                self._log(s, "reclustered",
                          f"Regrouped {len(files)} documents into {len(key_folder)} folders; "
                          f"{changed} placement{'s' if changed != 1 else ''} changed")

        self._broadcast({"type": "graph_changed"})
        if self.settings.auto_organize and not self.settings.dry_run:
            self.organize()
        return {"files": len(files), "folders": len(key_folder)}

    def _fallback_folder(self, s: Session, used: set[str]) -> Folder:
        fo = s.scalar(select(Folder).where(Folder.is_fallback))
        if fo is None:
            rel = self._unique_folder_rel(self.settings.fallback_folder, used)
            fo = Folder(name=posixpath.basename(rel), rel_path=rel, is_fallback=True,
                        label_reason="documents that are not similar enough to any group")
            s.add(fo)
            s.flush()
        return fo

    def _unique_folder_rel(self, name: str, used: set[str]) -> str:
        base = safe_folder_name(name)
        cand, i = base, 2
        while cand.lower() in used or (self.root / cand).exists():
            cand = f"{base} ({i})"
            i += 1
        used.add(cand.lower())
        return cand

    def _deactivate_empty_folders(self, s: Session) -> None:
        for fo in s.scalars(select(Folder).where(Folder.active)).all():
            n = s.scalar(select(func.count()).select_from(File).where(
                (File.folder_id == fo.id) | (File.target_folder_id == fo.id)))
            if not n:
                fo.active = False

    # ------------------------------------------------------------------
    # physical organization
    # ------------------------------------------------------------------
    def organize(self) -> dict:
        """Apply the plan: rename folders whose meaning changed, then move files."""
        self._set_state("organizing")
        batch = new_batch_id()
        moved = failed = renamed = 0
        org = self.organizer
        org.dry_run = self.settings.dry_run
        with self.db.session() as s:
            for fo in s.scalars(select(Folder).where(Folder.active, Folder.pending_name.is_not(None))).all():
                used = {f.rel_path.lower() for f in s.scalars(select(Folder)).all() if f.id != fo.id}
                new_rel = self._unique_folder_rel(fo.pending_name, used)
                old_rel = fo.rel_path
                try:
                    if to_abs(self.root, old_rel).exists():
                        res = org.rename_dir(s, old_rel, new_rel, batch)
                        new_rel = res.dst_rel
                    for f in s.scalars(select(File).where(File.rel_path.like(f"{_like(old_rel)}/%", escape="\\"))).all():
                        f.rel_path = new_rel + f.rel_path[len(old_rel):]
                    fo.rel_path, fo.name, fo.pending_name = new_rel, posixpath.basename(new_rel), None
                    renamed += 1
                    self._log(s, "folder_renamed", f"\"{posixpath.basename(old_rel)}\" renamed to "
                              f"\"{fo.name}\" because its content changed", path=new_rel, old_path=old_rel)
                except MoveError as exc:
                    self._log(s, "error", f"Could not rename folder {old_rel}: {exc}", path=old_rel)
            s.commit()

            folders = {fo.id: fo for fo in s.scalars(select(Folder)).all()}
            todo = s.scalars(select(File).where(
                File.status == "ready", File.pinned.is_(False),
                File.target_folder_id.is_not(None))).all()
            for f in todo:
                if f.target_folder_id == f.folder_id:
                    continue
                target = folders.get(f.target_folder_id)
                if target is None:
                    continue
                try:
                    org.ensure_dir(target.rel_path)
                    res = org.move_file(s, f.id, f.rel_path, target.rel_path, f.sha256, batch)
                except MoveError as exc:
                    failed += 1
                    self._log(s, "error", f"Could not move {f.name}: {exc}", path=f.rel_path, file_id=f.id)
                    if "changed since" in str(exc):
                        self._schedule_path(f.rel_path, 0)
                    continue
                old = f.rel_path
                if not self.settings.dry_run:
                    f.rel_path, f.name = res.dst_rel, posixpath.basename(res.dst_rel)
                    f.folder_id = target.id
                moved += 1
                self._log(s, "system_move", f"Moved {posixpath.basename(old)} to {target.name}",
                          path=res.dst_rel, old_path=old, file_id=f.id)
            s.commit()

            # tidy up: folders SEFS created that are now empty
            self._deactivate_empty_folders(s)
            for fo in s.scalars(select(Folder).where(Folder.active.is_(False))).all():
                if org.remove_dir_if_empty(fo.rel_path):
                    self._log(s, "folder_removed", f"Removed the empty folder \"{fo.name}\"", path=fo.rel_path)
            if moved or renamed:
                self._log(s, "organized", f"Moved {moved} file{'s' if moved != 1 else ''}"
                          + (f" and renamed {renamed} folder{'s' if renamed != 1 else ''}" if renamed else "")
                          + (f"; {failed} could not be moved" if failed else ""))
            m = self._metrics(s)
            s.add(Snapshot(entropy=m["entropy"], disorder=m["disorder"],
                           file_count=m["files"], folder_count=m["folders"]))
        if moved or renamed:
            self.last_batch_id = batch
        self._broadcast({"type": "graph_changed"})
        self._set_state("idle")
        return {"batch_id": batch, "moved": moved, "renamed": renamed, "failed": failed}

    last_batch_id: str | None = None

    def undo(self, batch_id: str | None = None) -> dict:
        with self.db.session() as s:
            if batch_id is None:
                batch_id = s.scalar(
                    select(Operation.batch_id).where(Operation.status == "COMMITTED",
                                                     ~Operation.batch_id.like("undo-%"))
                    .order_by(Operation.id.desc()).limit(1))
            if not batch_id:
                return {"undone": 0}
            results = self.organizer.undo_batch(s, batch_id)
            for r in results:
                # r.src_rel is where the thing was, r.dst_rel where it is now
                for f in s.scalars(select(File).where(
                        (File.rel_path == r.src_rel) | File.rel_path.like(f"{_like(r.src_rel)}/%", escape="\\"))).all():
                    f.rel_path = r.dst_rel + f.rel_path[len(r.src_rel):]
                    f.name = posixpath.basename(f.rel_path)
                fo = s.scalar(select(Folder).where(Folder.rel_path == r.src_rel))
                if fo:
                    fo.rel_path, fo.name = r.dst_rel, posixpath.basename(r.dst_rel)
            folders = {fo.rel_path: fo.id for fo in s.scalars(select(Folder)).all()}
            for f in s.scalars(select(File)).all():
                f.folder_id = folders.get(posixpath.dirname(f.rel_path))
            # Undo means "I don't want this": stop auto-organizing until re-enabled.
            self.settings.auto_organize = False
            self.settings.save()
            self._log(s, "undo", f"Undid {len(results)} move{'s' if len(results) != 1 else ''}. Automatic organizing is paused.")
        self._schedule_recluster()
        self._broadcast({"type": "graph_changed"})
        return {"undone": len(results), "batch_id": batch_id}

    # ------------------------------------------------------------------
    # user actions
    # ------------------------------------------------------------------
    def set_pinned(self, file_id: int, pinned: bool) -> dict:
        with self.db.session() as s:
            f = s.get(File, file_id)
            if f is None:
                raise KeyError(file_id)
            f.pinned = pinned
            self._log(s, "pin" if pinned else "unpin",
                      f"{'Pinned' if pinned else 'Unpinned'} {f.name}" + (". SEFS will not move it." if pinned else ". SEFS may move it again."),
                      source="user", path=f.rel_path, file_id=f.id)
        self._schedule_recluster()
        return {"id": file_id, "pinned": pinned}

    def move_to_folder(self, file_id: int, folder_id: int) -> dict:
        """Manual placement from the UI. Same semantics as moving it in Explorer."""
        with self.db.session() as s:
            f, fo = s.get(File, file_id), s.get(Folder, folder_id)
            if f is None or fo is None:
                raise KeyError("file or folder not found")
            self.organizer.ensure_dir(fo.rel_path)
            res = self.organizer.move_file(s, f.id, f.rel_path, fo.rel_path, f.sha256, new_batch_id())
            old = f.rel_path
            f.rel_path, f.name = res.dst_rel, posixpath.basename(res.dst_rel)
            f.folder_id = f.target_folder_id = fo.id
            f.pinned = True
            self._log(s, "user_move", f"You moved {f.name} to {fo.name}. SEFS will leave it there.",
                      source="user", path=f.rel_path, old_path=old, file_id=f.id)
        self._schedule_recluster()
        return {"id": file_id, "folder_id": folder_id}

    def rename_folder(self, folder_id: int, name: str) -> dict:
        with self.db.session() as s:
            fo = s.get(Folder, folder_id)
            if fo is None:
                raise KeyError(folder_id)
            used = {f.rel_path.lower() for f in s.scalars(select(Folder)).all() if f.id != fo.id}
            new_rel = self._unique_folder_rel(name, used)
            old_rel = fo.rel_path
            if to_abs(self.root, old_rel).exists():
                new_rel = self.organizer.rename_dir(s, old_rel, new_rel, new_batch_id()).dst_rel
            for f in s.scalars(select(File).where(File.rel_path.like(f"{_like(old_rel)}/%", escape="\\"))).all():
                f.rel_path = new_rel + f.rel_path[len(old_rel):]
            fo.rel_path, fo.name = new_rel, posixpath.basename(new_rel)
            fo.name_locked, fo.pending_name = True, None
            self._log(s, "folder_renamed", f"You renamed a folder to \"{fo.name}\". SEFS keeps your name.",
                      source="user", path=new_rel, old_path=old_rel)
        self._broadcast({"type": "graph_changed"})
        return {"id": folder_id, "name": posixpath.basename(new_rel)}

    def rescan(self) -> dict:
        self._reconcile(True)
        return {"ok": True}

    # ------------------------------------------------------------------
    # metrics
    # ------------------------------------------------------------------
    def _metrics(self, s: Session) -> dict:
        files = s.scalars(select(File).where(File.status == "ready")).all()
        n = len(files)
        if not n:
            return {"entropy": 0.0, "disorder": 0.0, "uncertainty": 0.0, "misplaced": 0,
                    "files": 0, "folders": 0}
        misplaced = [f for f in files if not f.pinned and f.target_folder_id is not None
                     and f.target_folder_id != f.folder_id]
        uncertainty = float(np.mean([f.entropy for f in files]))
        # Semantic entropy of the workspace: a misplaced file contributes full
        # disorder (1.0); a correctly placed one contributes only how ambiguous
        # its placement is. 1.0 = chaos, 0.0 = every file clearly where it belongs.
        mis_ids = {f.id for f in misplaced}
        entropy = float(np.mean([1.0 if f.id in mis_ids else f.entropy for f in files]))
        folders = s.scalar(select(func.count()).select_from(Folder).where(Folder.active)) or 0
        return {"entropy": entropy, "disorder": len(misplaced) / n, "uncertainty": uncertainty,
                "misplaced": len(misplaced), "files": n, "folders": int(folders)}

    def metrics(self) -> dict:
        with self.db.session() as s:
            return self._metrics(s)

    def status(self) -> dict:
        return {
            "state": self.state,
            "root": str(self.root),
            "embedder": self.embedder.name,
            "watching": bool(self.watcher and self.watcher.alive),
            "queue": self._q.qsize(),
            "pending": len(self._pending),
            "auto_organize": self.settings.auto_organize,
            "dry_run": self.settings.dry_run,
            "threshold": self.threshold_used,
            "last_recluster": self.last_recluster.isoformat() if self.last_recluster else None,
            "last_error": self.last_error,
        }


def _like(prefix: str) -> str:
    return prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def event_dict(ev: Event) -> dict:
    return {
        "id": ev.id, "kind": ev.kind, "source": ev.source, "message": ev.message,
        "path": ev.path, "old_path": ev.old_path, "file_id": ev.file_id,
        "created_at": iso(ev.created_at),
    }


def iso(dt: datetime | None) -> str | None:
    """SQLite drops tz info; all stored times are UTC, so say so explicitly."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


__all__ = ["Engine", "event_dict", "iso"]
