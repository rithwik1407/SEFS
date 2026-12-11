# SEFS: Semantic Entropy File System

SEFS watches a folder on your computer, reads every PDF and text file in it, and arranges them
into folders by **what they are about**, not by name or date. The folders are real folders on
disk, so the structure you see in SEFS is the structure Windows Explorer shows too. When you add,
edit, rename, move or delete files, SEFS notices and keeps both sides in sync.

![Semantic map](docs/images/map.png)

```
Before                         After
MyDocuments/                   MyDocuments/
  scan_001.pdf                   Networks & Gradient Descent/
  notes_final2.txt                 scan_001.pdf  notes_final2.txt  draft_v3.txt
  draft_v3.txt                   Job & Interview/
  scan_021.pdf                     scan_021.pdf  doc_new.txt  temp2.txt
  doc_new.txt                    Stars & Space Telescope/
  scan_030.pdf                     scan_030.pdf  notes_space.txt  x_final.txt
  ...                            ...
```

The file names in the demo are deliberately meaningless. The grouping comes only from the content.

## What it does

| | |
|---|---|
| **Reads documents** | PDF (page by page, PyMuPDF) and TXT/MD with encoding detection. Scanned, encrypted and corrupt files are reported, never crash the pipeline. |
| **Understands meaning** | Sentence-transformer embeddings (all-MiniLM-L6-v2) when installed, or a built-in word + character n-gram model that needs no download. Everything runs locally; no document leaves the machine. |
| **Groups related files** | Agglomerative clustering on cosine similarity (HDBSCAN for large collections). The merge threshold is derived from the collection itself, so it works for any model. |
| **Names folders** | Class-based TF-IDF finds the terms that set a group apart ("Neural Networks", "Job & Interview"). Acronyms keep their casing. A folder keeps its name until its content really changes. |
| **Moves real files** | Journaled, hash-verified moves that never overwrite anything. One-click undo of the last organization. Crash recovery on the next start. |
| **Respects you** | Drag a file somewhere in Explorer and SEFS pins it there instead of moving it back. Rename a folder and SEFS keeps your name. |
| **Shows its reasoning** | For every file: similarity to its folder, the runner-up folder, shared concepts, and how confident the placement is. |
| **Searches by meaning** | "notes about attention in transformers" finds the right document and the passage that matches. |
| **Live 2D map** | Documents as points, folders as territories, updated over a WebSocket as files change. |

## Semantic entropy

The project is named after the number SEFS tries to drive down. For every document SEFS computes
how clearly it belongs to one folder: a softmax over its similarity to every folder centre, then
the normalized Shannon entropy of that distribution (0 = obviously one folder, 1 = equally close
to all). The workspace entropy is

```
entropy = mean over documents of ( 1.0                if the file sits in the wrong folder
                                   placement entropy  otherwise )
```

A folder of unsorted downloads scores close to 1. After SEFS organizes it, what is left is only the
genuine ambiguity of documents that sit between topics. The Overview page plots it over time.

![Overview](docs/images/overview.png)

## Quick start (Windows 11, PowerShell)

Requirements: Python 3.10+ and Node.js 18+.

```powershell
git clone https://github.com/rithwik1407/SEFS.git
cd SEFS
.\scripts\setup.ps1                 # venv, Python packages, npm packages
.\scripts\setup.ps1 -WithTransformers   # optional: better semantics (~90 MB model download on first run)

# try it on a throwaway folder first
python scripts\make_demo_data.py D:\SEFS_Demo --pdf

# run the desktop app (starts the engine for you)
cd desktop
npm run electron:dev
```

Then choose `D:\SEFS_Demo` in **Settings > Workspace folder**.

Running the pieces separately is handy while developing:

```powershell
# terminal 1: engine + API on http://127.0.0.1:8765 (OpenAPI docs at /docs)
.\.venv\Scripts\Activate.ps1
cd backend
python -m sefs serve --root D:\SEFS_Demo

# terminal 2: UI in the browser at http://localhost:5173
cd desktop
npm run dev
```

There is also a command line for one-off runs:

```powershell
python -m sefs organize --root D:\SEFS_Demo --dry-run    # show the plan, move nothing
python -m sefs search --root D:\SEFS_Demo "how do I prepare for interviews"
```

> SEFS refuses to use a drive root or your home folder as its workspace. Point it at a dedicated
> folder, and turn on **Preview mode** in Settings the first time you use it on real files.

## How it works

```
 Windows Explorer / any app
            │ create, edit, rename, move, delete
            ▼
 ┌──────────────────────┐    ┌───────────────────────────────────────────────┐
 │ Watcher (watchdog)   │───▶│ Engine (one worker thread, event queue)       │
 └──────────────────────┘    │  debounce ▸ stability check ▸ hash            │
 ┌──────────────────────┐    │  extract ▸ clean ▸ chunk ▸ embed              │
 │ Reconciler (scans)   │───▶│  cluster ▸ match to folders ▸ hysteresis      │
 └──────────────────────┘    │  name ▸ plan ▸ journaled moves ▸ broadcast    │
                             └───────────┬──────────────────────┬────────────┘
                                         │ SQLite (WAL)         │ WebSocket + REST
                                         ▼                      ▼
                                   files, folders,       Electron + React UI
                                   chunks, journal,      (map, overview, folders,
                                   events, snapshots      search, activity, settings)
```

The details, including the reasoning behind each design decision, are in
[docs/architecture.md](docs/architecture.md). The HTTP API is described in [docs/api.md](docs/api.md).

### Keeping the disk and the database consistent

This is the hard part of the project, so it gets the most care:

* **One writer.** Every state change runs on a single engine thread. The watcher and the API only
  enqueue work, so two events for the same file can never race.
* **Journal before disk.** A move is written to the `operations` table and committed before the
  file is touched, then verified with SHA-256 afterwards. On start-up, unfinished entries are
  resolved by looking at what actually exists on disk.
* **No overwrites, no deletions.** Name clashes become `report (2).pdf`. The only thing SEFS ever
  deletes is an *empty* folder it created itself.
* **No feedback loops.** Before moving a file SEFS registers the exact move; the matching
  notifications are dropped. A user moving the same file a second later is still seen.
* **Windows quirks.** Explorer reports a move between folders as *delete + create*. A deleted
  file is kept for a short grace period and matched by content hash, so its identity, pin and
  history survive.
* **Missed events.** The watcher's buffer can overflow. A full reconciliation scan runs at start-up
  and every five minutes, and matches files moved while SEFS was closed by hash.
* **Stability.** Folders don't reshuffle on every tiny change: clusters inherit existing folder
  ids by overlap (Hungarian matching), and a file only changes folder when the new one fits
  better by a margin (hysteresis, configurable as "Stickiness").

## Tests

```powershell
cd backend
python -m pytest
```

61 tests cover extraction edge cases, clustering quality on the demo corpus, folder identity
and hysteresis, no-overwrite moves, undo, crash recovery, user moves (including the Windows
delete + create shape), offline changes, the REST/WebSocket API, and a live run with the real
OS watcher.

## Project layout

```
backend/
  sefs/
    config.py            settings (env, settings.json, defaults)
    db/                  SQLAlchemy models, session handling
    document/            extraction, cleaning, chunking, hashing
    intelligence/        embedders, clustering, naming, search, layout
    filesystem/          watcher, organizer (journal, undo, recovery), path rules
    services/engine.py   the orchestrator
    api/app.py           FastAPI REST + WebSocket
    cli.py               serve / organize / search
  tests/
desktop/
  electron/              main process + preload bridge
  src/                   React UI (pages/, components/)
scripts/                 setup, demo data
docs/                    architecture, API, screenshots
```

## Roadmap

See [PROJECT_STATUS.md](PROJECT_STATUS.md) for what is done, what is verified and what is next.
