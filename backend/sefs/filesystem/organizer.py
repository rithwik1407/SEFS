"""Journaled, verified physical moves.

Safety rules (enforced here, not by callers):
* Only paths inside the workspace root are touched.
* Nothing is ever overwritten: name clashes become ``name (2).ext``.
* Every move is written to the ``operations`` journal *before* the disk is
  touched, then verified with SHA-256 after, so a crash in between can be
  resolved on the next start (``recover``).
* SEFS never deletes user content. The only deletions are of *empty*
  directories that SEFS itself created.
"""

from __future__ import annotations

import errno
import logging
import os
import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.models import Operation, utcnow
from ..document.hashing import sha256_file
from .paths import ensure_inside, to_abs, to_rel, unique_path
from .suppress import SelfEventFilter

log = logging.getLogger(__name__)


class MoveError(RuntimeError):
    pass


@dataclass
class MoveResult:
    op_id: int
    src_rel: str
    dst_rel: str


def new_batch_id() -> str:
    return uuid.uuid4().hex[:12]


def _no_clobber_rename(src: Path, dst: Path) -> None:
    """Rename that fails instead of replacing an existing destination."""
    if dst.exists():
        raise FileExistsError(str(dst))
    if os.name == "nt":
        os.rename(src, dst)  # raises if dst exists on Windows
        return
    if src.is_dir():
        os.rename(src, dst)
        return
    try:
        os.link(src, dst)     # atomic and fails if dst exists
    except OSError as exc:
        if exc.errno in (errno.EPERM, errno.ENOTSUP, errno.EMLINK):
            # filesystem without hard links (FAT/exFAT, some mounts)
            if dst.exists():
                raise FileExistsError(str(dst)) from exc
            os.rename(src, dst)
            return
        raise
    os.unlink(src)


class Organizer:
    def __init__(self, root: Path, suppress: SelfEventFilter, dry_run: bool = False) -> None:
        self.root = root
        self.suppress = suppress
        self.dry_run = dry_run

    # ---- directories ------------------------------------------------
    def ensure_dir(self, rel: str) -> Path:
        path = to_abs(self.root, rel)
        if not path.exists() and not self.dry_run:
            self.suppress.expect_dir(path)
            path.mkdir(parents=True, exist_ok=True)
        return path

    def remove_dir_if_empty(self, rel: str) -> bool:
        path = to_abs(self.root, rel)
        if self.dry_run or not path.is_dir():
            return False
        try:
            next(path.iterdir())
            return False
        except StopIteration:
            pass
        self.suppress.expect_dir(path)
        try:
            path.rmdir()
            return True
        except OSError:
            return False

    def rename_dir(self, s: Session, src_rel: str, dst_rel: str, batch_id: str) -> MoveResult:
        src = to_abs(self.root, src_rel)
        dst = unique_path(to_abs(self.root, dst_rel))
        op = Operation(batch_id=batch_id, kind="rename_dir", src=src_rel,
                       dst=to_rel(self.root, dst), status="PENDING")
        s.add(op)
        s.flush()
        if self.dry_run:
            op.status = "DRY_RUN"
            return MoveResult(op.id, src_rel, op.dst)
        self.suppress.expect_move(src, dst, is_dir=True)
        try:
            _no_clobber_rename(src, dst)
        except OSError as exc:
            op.status, op.error, op.finished_at = "FAILED", str(exc), utcnow()
            raise MoveError(f"cannot rename {src_rel}: {exc}") from exc
        op.status, op.finished_at = "COMMITTED", utcnow()
        return MoveResult(op.id, src_rel, op.dst)

    # ---- files ------------------------------------------------------
    def move_file(self, s: Session, file_id: int | None, src_rel: str, dst_dir_rel: str,
                  expected_sha: str, batch_id: str) -> MoveResult:
        src = to_abs(self.root, src_rel)
        if not src.is_file():
            raise MoveError(f"source missing: {src_rel}")
        dst_dir = to_abs(self.root, dst_dir_rel) if dst_dir_rel else self.root
        ensure_inside(self.root, dst_dir / "x")
        dst = unique_path(dst_dir / src.name)
        dst_rel = to_rel(self.root, dst)

        # Journal first. Commit so the intent survives a crash.
        op = Operation(batch_id=batch_id, kind="move", file_id=file_id, src=src_rel,
                       dst=dst_rel, sha256=expected_sha, status="PENDING")
        s.add(op)
        s.commit()

        if self.dry_run:
            op.status, op.finished_at = "DRY_RUN", utcnow()
            s.commit()
            return MoveResult(op.id, src_rel, dst_rel)

        try:
            actual = sha256_file(src)
            if expected_sha and actual != expected_sha:
                raise MoveError("file changed since it was analysed; will re-process first")
            if not dst_dir.exists():
                self.suppress.expect_dir(dst_dir)
                dst_dir.mkdir(parents=True, exist_ok=True)
            self.suppress.expect_move(src, dst)
            try:
                _no_clobber_rename(src, dst)
            except OSError as exc:
                if getattr(exc, "errno", None) != errno.EXDEV and not isinstance(exc, PermissionError):
                    raise
                if isinstance(exc, PermissionError):
                    raise MoveError(f"file is locked or access denied: {exc}") from exc
                # cross-device: copy, verify, then remove the original
                shutil.copy2(src, dst)
                if sha256_file(dst) != actual:
                    dst.unlink(missing_ok=True)
                    raise MoveError("copy verification failed")
                src.unlink()
            if sha256_file(dst) != actual:  # paranoia: content must be identical
                raise MoveError("hash mismatch after move")
        except Exception as exc:
            op.status, op.error, op.finished_at = "ROLLED_BACK", str(exc), utcnow()
            self._rollback(src, dst)
            s.commit()
            if isinstance(exc, MoveError):
                raise
            raise MoveError(str(exc)) from exc

        op.status, op.finished_at = "COMMITTED", utcnow()
        s.commit()
        return MoveResult(op.id, src_rel, dst_rel)

    def _rollback(self, src: Path, dst: Path) -> None:
        """Put things back the way they were if a move half-happened."""
        try:
            if not src.exists() and dst.exists():
                self.suppress.expect_move(dst, src)
                _no_clobber_rename(dst, src)
        except OSError as exc:  # leave both paths as they are, never delete
            log.error("rollback failed for %s -> %s: %s", src, dst, exc)

    # ---- undo & crash recovery --------------------------------------
    def undo_batch(self, s: Session, batch_id: str) -> list[MoveResult]:
        ops = s.scalars(
            select(Operation).where(Operation.batch_id == batch_id,
                                    Operation.status == "COMMITTED")
            .order_by(Operation.id.desc())
        ).all()
        undo_batch = f"undo-{batch_id}"
        results: list[MoveResult] = []
        for op in ops:
            src = to_abs(self.root, op.dst)  # reverse direction
            if not src.exists():
                continue
            dst = unique_path(to_abs(self.root, op.src))
            dst.parent.mkdir(parents=True, exist_ok=True)
            self.suppress.expect_dir(dst.parent)
            self.suppress.expect_move(src, dst, is_dir=src.is_dir())
            try:
                _no_clobber_rename(src, dst)
            except OSError as exc:
                log.error("undo failed for op %s: %s", op.id, exc)
                continue
            op.status, op.finished_at = "UNDONE", utcnow()
            back = Operation(batch_id=undo_batch, kind=f"undo_{op.kind}", file_id=op.file_id,
                             src=op.dst, dst=to_rel(self.root, dst), sha256=op.sha256,
                             status="COMMITTED", finished_at=utcnow())
            s.add(back)
            s.flush()
            results.append(MoveResult(back.id, op.dst, back.dst))
        s.commit()
        return results

    def recover(self, s: Session) -> int:
        """Resolve operations left PENDING by a crash. Returns how many."""
        pending = s.scalars(select(Operation).where(Operation.status == "PENDING")).all()
        for op in pending:
            src = to_abs(self.root, op.src) if op.src else None
            dst = to_abs(self.root, op.dst) if op.dst else None
            src_ok = bool(src and src.exists())
            dst_ok = bool(dst and dst.exists())
            if dst_ok and not src_ok:
                op.status = "COMMITTED"                    # move finished before the crash
            elif src_ok and not dst_ok:
                op.status = "ROLLED_BACK"                  # never happened
            elif src_ok and dst_ok and op.kind == "move" and dst.is_file():
                # interrupted cross-device copy: drop the copy only if identical
                if op.sha256 and sha256_file(dst) == op.sha256 == sha256_file(src):
                    dst.unlink()
                op.status = "ROLLED_BACK"
            else:
                op.status = "FAILED"
            op.error = (op.error or "") + " [resolved by crash recovery]"
            op.finished_at = utcnow()
        s.commit()
        return len(pending)
