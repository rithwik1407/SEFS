"""SQLAlchemy models.

Identity rules:
* A ``File`` row is the identity of a document. Renames and moves update
  ``path`` in place, so history, pins and embeddings survive.
* A ``Folder`` row is a *semantic* folder. Its id stays stable across
  re-clustering (new clusters are matched to existing folders by membership
  overlap) so folders don't get renamed or recreated on every change.
* Every physical move performed by SEFS is an ``Operation`` in the journal.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean, DateTime, Float, ForeignKey, Integer, LargeBinary, String, Text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Folder(Base):
    __tablename__ = "folders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    rel_path: Mapped[str] = mapped_column(String(1024), unique=True)
    keywords: Mapped[str] = mapped_column(Text, default="")        # comma separated
    label_reason: Mapped[str] = mapped_column(Text, default="")
    pending_name: Mapped[str | None] = mapped_column(String(255), nullable=True)  # rename on next organize
    name_locked: Mapped[bool] = mapped_column(Boolean, default=False)  # user renamed it
    is_fallback: Mapped[bool] = mapped_column(Boolean, default=False)
    cohesion: Mapped[float] = mapped_column(Float, default=0.0)
    centroid: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    files: Mapped[list["File"]] = relationship(back_populates="folder")


class File(Base):
    __tablename__ = "files"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    rel_path: Mapped[str] = mapped_column(String(1024), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(255))
    ext: Mapped[str] = mapped_column(String(16))
    size: Mapped[int] = mapped_column(Integer, default=0)
    mtime: Mapped[float] = mapped_column(Float, default=0.0)
    sha256: Mapped[str] = mapped_column(String(64), index=True, default="")

    status: Mapped[str] = mapped_column(String(32), default="pending")  # pending|ready|empty|error
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary: Mapped[str] = mapped_column(Text, default="")              # first lines, for previews
    text: Mapped[str] = mapped_column(Text, default="")                 # cleaned text (capped)
    word_count: Mapped[int] = mapped_column(Integer, default=0)
    page_count: Mapped[int] = mapped_column(Integer, default=0)
    keywords: Mapped[str] = mapped_column(Text, default="")

    embedding: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    embedding_model: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # folder_id = where the file physically is; target_folder_id = where the
    # semantic engine thinks it belongs. They differ until "organize" runs.
    folder_id: Mapped[int | None] = mapped_column(ForeignKey("folders.id"), nullable=True)
    target_folder_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    runner_up_folder_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    runner_up_similarity: Mapped[float] = mapped_column(Float, default=0.0)
    folder_similarity: Mapped[float] = mapped_column(Float, default=0.0)
    entropy: Mapped[float] = mapped_column(Float, default=0.0)          # normalized assignment entropy
    pinned: Mapped[bool] = mapped_column(Boolean, default=False)         # user placed it: don't auto-move
    x: Mapped[float] = mapped_column(Float, default=0.0)                 # 2D semantic map position
    y: Mapped[float] = mapped_column(Float, default=0.0)
    z: Mapped[float] = mapped_column(Float, default=0.0)                 # 3D map depth

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    folder: Mapped[Folder | None] = relationship(back_populates="files")
    chunks: Mapped[list["Chunk"]] = relationship(back_populates="file", cascade="all, delete-orphan")


class Chunk(Base):
    __tablename__ = "chunks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    file_id: Mapped[int] = mapped_column(ForeignKey("files.id", ondelete="CASCADE"), index=True)
    idx: Mapped[int] = mapped_column(Integer)
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    text: Mapped[str] = mapped_column(Text)
    embedding: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)

    file: Mapped[File] = relationship(back_populates="chunks")


class Operation(Base):
    """Journal entry for one physical move. Status lifecycle:

    PENDING -> COMMITTED            (normal)
    PENDING -> ROLLED_BACK | FAILED (error, original left in place)
    COMMITTED -> UNDONE             (user pressed undo)
    """

    __tablename__ = "operations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    batch_id: Mapped[str] = mapped_column(String(64), index=True)
    kind: Mapped[str] = mapped_column(String(32))  # move|mkdir|rmdir
    file_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    src: Mapped[str] = mapped_column(String(1024), default="")
    dst: Mapped[str] = mapped_column(String(1024), default="")
    sha256: Mapped[str] = mapped_column(String(64), default="")
    status: Mapped[str] = mapped_column(String(32), default="PENDING")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Event(Base):
    """Activity feed: everything that happened, from the watcher or from SEFS."""

    __tablename__ = "events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(48), index=True)
    source: Mapped[str] = mapped_column(String(16), default="system")  # user|system
    message: Mapped[str] = mapped_column(Text, default="")
    path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    old_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    file_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class Snapshot(Base):
    """Entropy measurements over time, for the dashboard trend line."""

    __tablename__ = "snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entropy: Mapped[float] = mapped_column(Float)
    disorder: Mapped[float] = mapped_column(Float)
    file_count: Mapped[int] = mapped_column(Integer)
    folder_count: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
