"""FastAPI app: REST for queries/actions, one WebSocket for live updates.

The server binds to 127.0.0.1 only. If ``SEFS_API_TOKEN`` is set every request
must carry it (``X-SEFS-Token`` header, or ``?token=`` for the WebSocket); the
Electron shell generates a random token per launch and passes it to both sides.
"""

from __future__ import annotations

import asyncio
import logging
import os
import subprocess
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import re
import uuid

from fastapi import (
    FastAPI, File as FormFile, HTTPException, Query, Request, UploadFile, WebSocket,
    WebSocketDisconnect,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from .. import __version__
from ..config import SUPPORTED_EXTENSIONS, Settings
from ..db import Event, File, Folder, Operation, Snapshot
from ..filesystem import to_abs, to_rel, unique_path
from ..intelligence import search as semantic_search
from ..intelligence import similar_files, similarity_edges
from ..services import Engine, event_dict, iso

log = logging.getLogger(__name__)


# ---------------------------------------------------------------- schemas
class WorkspaceIn(BaseModel):
    root: str


class SettingsIn(BaseModel):
    embedder: str | None = None
    model_name: str | None = None
    similarity_threshold: float | None = Field(default=None, ge=0, le=1)
    auto_threshold: bool | None = None
    min_cluster_size: int | None = Field(default=None, ge=1, le=50)
    hysteresis_margin: float | None = Field(default=None, ge=0, le=0.5)
    auto_organize: bool | None = None
    dry_run: bool | None = None
    excluded_dirs: list[str] | None = None


class PinIn(BaseModel):
    pinned: bool


class MoveIn(BaseModel):
    folder_id: int


class RenameIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class UndoIn(BaseModel):
    batch_id: str | None = None


# ---------------------------------------------------------------- helpers
def file_dict(f: File, folders: dict[int, Folder] | None = None) -> dict:
    folders = folders or {}
    fo = folders.get(f.folder_id) if f.folder_id else None
    target = folders.get(f.target_folder_id) if f.target_folder_id else None
    return {
        "id": f.id, "name": f.name, "path": f.rel_path, "ext": f.ext, "size": f.size,
        "mtime": f.mtime, "status": f.status, "error": f.error, "summary": f.summary,
        "word_count": f.word_count, "page_count": f.page_count,
        "keywords": [k for k in f.keywords.split(", ") if k],
        "folder_id": f.folder_id, "folder": fo.name if fo else None,
        "target_folder_id": f.target_folder_id, "target_folder": target.name if target else None,
        "misplaced": bool(f.target_folder_id and f.target_folder_id != f.folder_id and not f.pinned),
        "similarity": round(f.folder_similarity, 4), "entropy": round(f.entropy, 4),
        "pinned": f.pinned, "x": f.x, "y": f.y, "z": f.z,
        "processed_at": iso(f.processed_at),
    }


def folder_dict(fo: Folder, count: int = 0) -> dict:
    return {
        "id": fo.id, "name": fo.name, "path": fo.rel_path,
        "keywords": [k for k in fo.keywords.split(", ") if k], "reason": fo.label_reason,
        "pending_name": fo.pending_name, "name_locked": fo.name_locked,
        "is_fallback": fo.is_fallback, "cohesion": round(fo.cohesion, 4),
        "active": fo.active, "file_count": count,
    }


MAX_UPLOAD_BYTES = 200 * 1024 * 1024
_UNSAFE_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def safe_file_name(name: str) -> str:
    """Keep the user's file name but make it valid and harmless on Windows."""
    name = Path(name.replace("\\", "/")).name          # drop any directories
    name = _UNSAFE_NAME.sub("_", name).strip(" .")
    stem, ext = os.path.splitext(name)
    return (stem[:120] or "document") + ext.lower()


def find_ui_dir() -> Path | None:
    """The built web UI (desktop/dist), served at / so one URL runs everything."""
    env = os.environ.get("SEFS_UI_DIR")
    candidates = [Path(env)] if env else []
    candidates.append(Path(__file__).resolve().parents[3] / "desktop" / "dist")
    for c in candidates:
        if (c / "index.html").is_file():
            return c
    return None


def open_with_os(path: Path, reveal: bool = False) -> None:
    """Open a file (or show it in Explorer) without going through a shell."""
    if sys.platform.startswith("win"):
        if reveal:
            subprocess.Popen(["explorer", f"/select,{path}"])
        else:
            os.startfile(str(path))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", str(path)] if reveal else ["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path.parent if reveal else path)])


# ---------------------------------------------------------------- app
def create_app(settings: Settings | None = None, watch: bool = True) -> FastAPI:
    settings = settings or Settings.load()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.engine = Engine(settings, watch=watch)
        app.state.engine.start()
        yield
        app.state.engine.stop()

    app = FastAPI(title="SEFS API", version=__version__, lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=r"^(https?://(localhost|127\.0\.0\.1)(:\d+)?|null|file://.*|app://.*)$",
        allow_methods=["*"], allow_headers=["*"],
    )

    @app.middleware("http")
    async def token_guard(request: Request, call_next):
        token = settings.api_token
        if token and request.url.path.startswith("/api") and request.method != "OPTIONS":
            if request.headers.get("x-sefs-token") != token:
                return JSONResponse({"detail": "invalid or missing token"}, status_code=401)
        return await call_next(request)

    def eng(request: Request) -> Engine:
        return request.app.state.engine

    # ---------- status & settings
    @app.get("/api/health")
    def health():
        return {"ok": True, "version": __version__}

    @app.get("/api/status")
    def status(request: Request):
        e = eng(request)
        return {**e.status(), "metrics": e.metrics()}

    @app.get("/api/settings")
    def get_settings(request: Request):
        return eng(request).settings.to_public_dict()

    @app.put("/api/settings")
    def put_settings(body: SettingsIn, request: Request):
        e = eng(request)
        changes = body.model_dump(exclude_none=True)
        auto = changes.pop("auto_threshold", None)
        if auto:
            changes["similarity_threshold"] = None
            e.settings.similarity_threshold = None
        if "embedder" in changes and changes["embedder"] not in ("auto", "lexical", "transformer"):
            raise HTTPException(400, "embedder must be auto, lexical or transformer")
        e.settings.update(**changes)
        e.organizer.dry_run = e.settings.dry_run
        e.settings.save()
        if {"embedder", "model_name"} & changes.keys():
            from ..intelligence import make_embedder
            e.embedder = make_embedder(e.settings.embedder, e.settings.model_name)
        e.submit(e.recluster)
        return e.settings.to_public_dict()

    @app.put("/api/workspace")
    async def set_workspace(body: WorkspaceIn, request: Request):
        root = Path(body.root).expanduser()
        if not root.is_absolute():
            raise HTTPException(400, "root must be an absolute path")
        if root.exists() and not root.is_dir():
            raise HTTPException(400, "root is not a directory")
        if root.resolve() == Path(root.anchor).resolve() or root.resolve() == Path.home().resolve():
            raise HTTPException(400, "refusing to organize a drive root or your home folder; "
                                     "pick a dedicated folder")
        old: Engine = request.app.state.engine
        await asyncio.to_thread(old.stop)
        new_settings = Settings.load(root, host=settings.host, port=settings.port,
                                     api_token=settings.api_token)
        new_settings.save()
        e = Engine(new_settings, watch=watch)
        e.start()
        request.app.state.engine = e
        return e.status()

    # ---------- files & folders
    @app.get("/api/files")
    def list_files(request: Request, folder_id: int | None = None, status: str | None = None):
        with eng(request).db.session() as s:
            folders = {fo.id: fo for fo in s.scalars(select(Folder)).all()}
            q = select(File).order_by(File.name)
            if folder_id is not None:
                q = q.where(File.folder_id == folder_id)
            if status:
                q = q.where(File.status == status)
            return [file_dict(f, folders) for f in s.scalars(q).all()]

    @app.get("/api/files/{file_id}")
    def get_file(file_id: int, request: Request):
        e = eng(request)
        with e.db.session() as s:
            f = s.get(File, file_id)
            if f is None:
                raise HTTPException(404, "file not found")
            folders = {fo.id: fo for fo in s.scalars(select(Folder)).all()}
            d = file_dict(f, folders)
            d["similar"] = []
            for fid, sim in similar_files(e.index, file_id, 6):
                g = s.get(File, fid)
                if g:
                    d["similar"].append({"id": g.id, "name": g.name, "similarity": round(sim, 4),
                                         "folder": folders[g.folder_id].name if g.folder_id in folders else None})
            return d

    @app.get("/api/files/{file_id}/text")
    def file_text(file_id: int, request: Request, limit: int = Query(20000, le=200000)):
        with eng(request).db.session() as s:
            f = s.get(File, file_id)
            if f is None:
                raise HTTPException(404, "file not found")
            return {"id": f.id, "name": f.name, "text": f.text[:limit], "truncated": len(f.text) > limit}

    @app.get("/api/files/{file_id}/explain")
    def explain(file_id: int, request: Request):
        """Why is this file in this folder? Human-readable + the numbers behind it."""
        with eng(request).db.session() as s:
            f = s.get(File, file_id)
            if f is None:
                raise HTTPException(404, "file not found")
            target = s.get(Folder, f.target_folder_id) if f.target_folder_id else None
            ru = s.get(Folder, f.runner_up_folder_id) if f.runner_up_folder_id else None
            fk = [k for k in f.keywords.split(", ") if k]
            tk = [k for k in (target.keywords.split(", ") if target else []) if k]
            fk_words = {w for k in fk for w in k.split()}
            shared = [k for k in tk if set(k.split()) & fk_words][:6]
            if f.pinned:
                summary = "You placed this file yourself, so SEFS leaves it where it is."
            elif target is None:
                summary = "Not analysed yet."
            elif target.is_fallback:
                summary = ("This document is not similar enough to any group yet. "
                           "It will move as soon as related documents appear.")
            else:
                summary = (f"Placed in \"{target.name}\" with {f.folder_similarity:.0%} similarity "
                           f"to the folder's centre" + (f", sharing concepts like {', '.join(shared[:3])}"
                                                         if shared else "") + ".")
                if ru:
                    gap = f.folder_similarity - f.runner_up_similarity
                    summary += (f" Next best: \"{ru.name}\" ({f.runner_up_similarity:.0%}, "
                                f"{gap:+.0%} gap).")
            confidence = "high" if f.entropy < 0.3 else "medium" if f.entropy < 0.6 else "low"
            return {
                "file_id": f.id, "summary": summary, "folder": target.name if target else None,
                "similarity": f.folder_similarity, "entropy": f.entropy, "confidence": confidence,
                "shared_concepts": shared, "file_keywords": fk, "folder_keywords": tk,
                "runner_up": ru.name if ru else None, "runner_up_similarity": f.runner_up_similarity,
                "pinned": f.pinned,
            }

    @app.post("/api/files/{file_id}/open")
    def open_file(file_id: int, request: Request, reveal: bool = False):
        e = eng(request)
        with e.db.session() as s:
            f = s.get(File, file_id)
            if f is None:
                raise HTTPException(404, "file not found")
            path = to_abs(e.root, f.rel_path)
        if not path.exists():
            raise HTTPException(404, "file no longer exists on disk")
        open_with_os(path, reveal)
        return {"ok": True}

    @app.post("/api/files/{file_id}/pin")
    def pin(file_id: int, body: PinIn, request: Request):
        try:
            return eng(request).call(eng(request).set_pinned, file_id, body.pinned)
        except KeyError:
            raise HTTPException(404, "file not found")

    @app.post("/api/files/{file_id}/move")
    def move(file_id: int, body: MoveIn, request: Request):
        try:
            return eng(request).call(eng(request).move_to_folder, file_id, body.folder_id)
        except KeyError:
            raise HTTPException(404, "file or folder not found")

    @app.get("/api/folders")
    def list_folders(request: Request, include_inactive: bool = False):
        with eng(request).db.session() as s:
            counts = dict(s.execute(select(File.folder_id, func.count()).group_by(File.folder_id)).all())
            q = select(Folder).order_by(Folder.is_fallback, Folder.name)
            if not include_inactive:
                q = q.where(Folder.active)
            return [folder_dict(fo, counts.get(fo.id, 0)) for fo in s.scalars(q).all()]

    @app.patch("/api/folders/{folder_id}")
    def rename_folder(folder_id: int, body: RenameIn, request: Request):
        try:
            return eng(request).call(eng(request).rename_folder, folder_id, body.name)
        except KeyError:
            raise HTTPException(404, "folder not found")

    # ---------- semantic views
    @app.get("/api/graph")
    def graph(request: Request, k: int = 3, min_similarity: float = 0.0):
        e = eng(request)
        idx = e.index
        with e.db.session() as s:
            folders = {fo.id: fo for fo in s.scalars(select(Folder)).all()}
            files = s.scalars(select(File)).all()
            nodes = [file_dict(f, folders) for f in files]
            used = {f.folder_id for f in files} | {f.target_folder_id for f in files}
            fnodes = []
            for fid in used:
                fo = folders.get(fid) if fid else None
                if fo is None:
                    continue
                members = [f for f in files if f.target_folder_id == fid] or \
                          [f for f in files if f.folder_id == fid]
                c = len(members) or 1
                fnodes.append({**folder_dict(fo, len(members)),
                               "x": sum(m.x for m in members) / c,
                               "y": sum(m.y for m in members) / c,
                               "z": sum(m.z for m in members) / c})
        thr = min_similarity or (e.threshold_used or 0.2)
        edges = [{"source": a, "target": b, "similarity": round(sim, 4)}
                 for a, b, sim in similarity_edges(idx, k=k, min_sim=thr)]
        return {"files": nodes, "folders": fnodes, "edges": edges}

    @app.get("/api/search")
    def search(request: Request, q: str = Query(min_length=1, max_length=500), limit: int = 10,
               ext: str | None = None):
        e = eng(request)
        with e.db.session() as s:
            folders = {fo.id: fo for fo in s.scalars(select(Folder)).all()}
            allowed = None
            if ext:
                allowed = {f.id for f in s.scalars(select(File).where(File.ext == ext.lower())).all()}
            hits = semantic_search(e.index, q, limit, allowed)
            out = []
            for h in hits:
                f = s.get(File, h.file_id)
                if f is None:
                    continue
                d = file_dict(f, folders)
                d.update(score=round(h.score, 4), snippet=h.snippet, page=h.page,
                         matched_terms=h.matched_terms)
                out.append(d)
            return {"query": q, "results": out}

    @app.get("/api/metrics")
    def metrics(request: Request):
        return eng(request).metrics()

    @app.get("/api/metrics/history")
    def history(request: Request, limit: int = 200):
        with eng(request).db.session() as s:
            rows = s.scalars(select(Snapshot).order_by(Snapshot.id.desc()).limit(limit)).all()
            return [{"entropy": r.entropy, "disorder": r.disorder, "files": r.file_count,
                     "folders": r.folder_count, "at": iso(r.created_at)} for r in reversed(rows)]

    @app.get("/api/events")
    def events(request: Request, limit: int = Query(100, le=1000), before: int | None = None):
        with eng(request).db.session() as s:
            q = select(Event).order_by(Event.id.desc()).limit(limit)
            if before:
                q = q.where(Event.id < before)
            return [event_dict(ev) for ev in s.scalars(q).all()]

    @app.get("/api/operations")
    def operations(request: Request, limit: int = Query(100, le=1000)):
        with eng(request).db.session() as s:
            rows = s.scalars(select(Operation).order_by(Operation.id.desc()).limit(limit)).all()
            return [{"id": o.id, "batch_id": o.batch_id, "kind": o.kind, "src": o.src, "dst": o.dst,
                     "status": o.status, "error": o.error,
                     "at": iso(o.created_at)} for o in rows]

    # ---------- actions
    @app.post("/api/upload")
    async def upload(request: Request, files: list[UploadFile] = FormFile(...)):
        """Add documents to the workspace. They land in the root folder and the
        normal pipeline takes over: read, group, file into a semantic folder."""
        e = eng(request)
        incoming = e.settings.data_dir / "incoming"          # ignored by the watcher
        incoming.mkdir(parents=True, exist_ok=True)
        results = []
        for up in files:
            name = safe_file_name(up.filename or "document")
            ext = os.path.splitext(name)[1]
            if ext not in SUPPORTED_EXTENSIONS:
                results.append({"name": name, "status": "rejected",
                                "error": f"only {', '.join(SUPPORTED_EXTENSIONS)} files can be organized"})
                continue
            tmp = incoming / f"{uuid.uuid4().hex}{ext}"
            size = 0
            try:
                with open(tmp, "wb") as out:
                    while chunk := await up.read(1 << 20):
                        size += len(chunk)
                        if size > MAX_UPLOAD_BYTES:
                            raise ValueError("file is larger than 200 MB")
                        out.write(chunk)
                dest = unique_path(e.root / name)
                os.replace(tmp, dest)       # same volume: atomic, appears complete
            except Exception as exc:
                tmp.unlink(missing_ok=True)
                results.append({"name": name, "status": "rejected", "error": str(exc)})
                continue
            rel = to_rel(e.root, dest)
            e.submit(e._schedule_path, rel)  # don't rely on the watcher alone
            results.append({"name": dest.name, "path": rel, "size": size, "status": "saved"})
        return {"files": results}

    @app.get("/api/plan")
    def plan(request: Request):
        """Dry-run preview: what would 'organize' do right now?"""
        with eng(request).db.session() as s:
            folders = {fo.id: fo for fo in s.scalars(select(Folder)).all()}
            moves = []
            for f in s.scalars(select(File).where(File.pinned.is_(False), File.status == "ready")).all():
                if f.target_folder_id and f.target_folder_id != f.folder_id:
                    t = folders.get(f.target_folder_id)
                    moves.append({"file_id": f.id, "name": f.name, "from": f.rel_path,
                                  "to": f"{t.rel_path}/{f.name}" if t else None,
                                  "similarity": f.folder_similarity})
            renames = [{"folder_id": fo.id, "from": fo.name, "to": fo.pending_name}
                       for fo in folders.values() if fo.active and fo.pending_name]
            return {"moves": moves, "renames": renames}

    @app.post("/api/organize")
    def organize(request: Request):
        return eng(request).call(eng(request).organize)

    @app.post("/api/recluster")
    def recluster(request: Request):
        return eng(request).call(eng(request).recluster)

    @app.post("/api/scan")
    def scan(request: Request):
        return eng(request).call(eng(request).rescan)

    @app.post("/api/undo")
    def undo(body: UndoIn, request: Request):
        return eng(request).call(eng(request).undo, body.batch_id)

    # ---------- live updates
    @app.websocket("/ws")
    async def ws(websocket: WebSocket, token: str | None = None):
        if settings.api_token and token != settings.api_token:
            await websocket.close(code=4401)
            return
        await websocket.accept()
        loop = asyncio.get_running_loop()
        q: asyncio.Queue = asyncio.Queue(maxsize=1000)

        def push(payload: dict) -> None:
            def _put():
                if not q.full():
                    q.put_nowait(payload)
            loop.call_soon_threadsafe(_put)

        engine: Engine = websocket.app.state.engine
        unsubscribe = engine.subscribe(push)
        try:
            await websocket.send_json({"type": "hello", "status": engine.status()})
            while True:
                payload = await q.get()
                await websocket.send_json(payload)
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            unsubscribe()

    ui = find_ui_dir()
    if ui is not None:
        app.mount("/", StaticFiles(directory=ui, html=True), name="ui")
    return app
