"""Command line entry point.

    python -m sefs serve                      # organizes ~/SEFS Workspace, UI at http://127.0.0.1:8765
    python -m sefs serve    --root "C:\\Users\\me\\Papers"
    python -m sefs organize --root "C:\\Users\\me\\Papers" --dry-run
    python -m sefs search   --root "C:\\Users\\me\\Papers" "notes about attention in transformers"
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time

from .config import Settings


def _settings(args) -> Settings:
    overrides = {}
    if getattr(args, "dry_run", False):
        overrides["dry_run"] = True
    if getattr(args, "embedder", None):
        overrides["embedder"] = args.embedder
    s = Settings.load(args.root, **overrides)
    if getattr(args, "port", None):
        s.port = args.port
    return s


def cmd_serve(args) -> None:
    import uvicorn

    from .api import create_app

    s = _settings(args)
    s.ensure_dirs()
    from .api.app import find_ui_dir

    print(f"SEFS is organizing: {s.root}")
    if find_ui_dir():
        print(f"Open SEFS in your browser:  http://{s.host}:{s.port}")
    else:
        print("Web UI not built yet: run  npm run build  in the desktop folder")
    print(f"API docs:                    http://{s.host}:{s.port}/docs")
    uvicorn.run(create_app(s), host=s.host, port=s.port, log_level="warning")


def _run_once(s: Settings):
    from .services import Engine

    e = Engine(s, watch=False)
    e.start()
    e.wait_idle(600)
    time.sleep(0.2)
    e.wait_idle(600)
    return e


def cmd_organize(args) -> None:
    s = _settings(args)
    s.recluster_debounce_s = 0.1
    s.stability_wait_s = 0.1
    e = _run_once(s)
    try:
        from sqlalchemy import select

        from .db import File, Folder
        with e.db.session() as ses:
            folders = {f.id: f for f in ses.scalars(select(Folder)).all()}
            rows = ses.scalars(select(File).order_by(File.rel_path)).all()
            for f in rows:
                t = folders.get(f.target_folder_id)
                print(f"{f.rel_path:60s} -> {t.name if t else '-'}  ({f.folder_similarity:.2f})")
        m = e.metrics()
        print(json.dumps(m, indent=2))
        if s.dry_run:
            print("dry run: nothing was moved")
    finally:
        e.stop()


def cmd_search(args) -> None:
    s = _settings(args)
    s.auto_organize = False
    e = _run_once(s)
    try:
        from .db import File
        from .intelligence import search
        with e.db.session() as ses:
            for h in search(e.index, args.query, args.limit):
                f = ses.get(File, h.file_id)
                print(f"{h.score:.3f}  {f.rel_path}\n        {h.snippet}")
    finally:
        e.stop()


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="sefs", description="Semantic Entropy File System")
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("serve", help="watch a folder and serve the API/UI backend")
    p.add_argument("--root", required=False)
    p.add_argument("--port", type=int)
    p.add_argument("--embedder", choices=["auto", "lexical", "transformer"])
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(fn=cmd_serve)

    p = sub.add_parser("organize", help="analyse and organize once, then exit")
    p.add_argument("--root", required=True)
    p.add_argument("--embedder", choices=["auto", "lexical", "transformer"])
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(fn=cmd_organize)

    p = sub.add_parser("search", help="semantic search from the terminal")
    p.add_argument("--root", required=True)
    p.add_argument("--embedder", choices=["auto", "lexical", "transformer"])
    p.add_argument("--limit", type=int, default=5)
    p.add_argument("query")
    p.set_defaults(fn=cmd_search)

    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    args.fn(args)


if __name__ == "__main__":
    main(sys.argv[1:])
