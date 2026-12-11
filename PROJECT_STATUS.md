# Project status

## Done

- [x] Document pipeline: PDF/TXT/MD extraction, cleaning, chunking, hashing
- [x] Embeddings: sentence-transformers backend + offline lexical backend
- [x] Clustering with automatic threshold, noise handling, HDBSCAN for large sets
- [x] Stable folder identities, hysteresis, user pins
- [x] Folder naming (class TF-IDF with coverage and phrase weighting)
- [x] Workspace entropy metric and history
- [x] Watcher with debounce, stability checks, self-event filtering
- [x] Journaled no-overwrite moves, hash verification, rollback, undo, crash recovery
- [x] Detection of user moves, renames, deletions, edits (including the Windows delete + create shape)
- [x] Reconciliation scan at start-up and every 5 minutes
- [x] REST API, WebSocket live updates, token auth, CLI
- [x] Web UI served by the engine itself (one URL, no separate dev server)
- [x] 3D semantic map (three.js), 3D entropy orb, tilt cards, night/day themes, animated transitions
- [x] Upload from the browser (drag anywhere or Add files) with live per-file progress
- [x] Forward-only database migrations for upgraded workspaces
- [x] Electron shell that runs the engine
- [x] 65 automated tests (unit, integration, live watcher, API, uploads)

## Verified

| Check | How | Result |
|---|---|---|
| Backend test suite | `python -m pytest` on Linux, Python 3.13 | 65 passed |
| Clustering on the demo corpus (lexical backend) | 18 docs, 6 topics | all 6 topics recovered |
| UI build | `tsc -b`, `vite build` | no errors |
| UI against a live engine | headless Chromium (software WebGL) | 18 files uploaded through the page were filed into 6 folders; 3D map, orb, folders, inspector, search, both themes render with no console errors |
| Engine start on Windows 11 | user's laptop | `python -m sefs serve` started and loaded the transformer model |

## Not verified yet (do these on the Windows machine)

- [ ] Run the test suite on Windows 11 (`ReadDirectoryChangesW` watcher, `os.rename` semantics, `os.startfile`)
- [ ] Grouping quality with the transformer model on real documents
- [ ] `npm run electron:dev` and the packaged installer (`npm run dist`)
- [ ] Moves of files open in Word/Acrobat (expected: "file is locked", retried later)
- [ ] Workspace on a USB drive / exFAT (no hard links; the code falls back to checked rename)

## Next

1. OCR for scanned PDFs (Tesseract via `pytesseract`, opt-in).
2. Incremental placement for very large collections (nearest centroid for new files, full re-cluster on a timer).
3. Benchmarks at 100 / 1,000 / 5,000 documents: throughput, memory, event-to-move latency, search latency.
4. Bundle Python with the installer (PyInstaller or embedded Python) so users don't need a Python install.
5. Optional LLM folder names, behind a setting, never involved in grouping.
6. DOCX and PPTX extraction.
7. Split the three.js bundle (lazy-load the 3D scenes) to cut first-load size.

## Known issues

- With the lexical backend, very short documents that share few words can land in "Unsorted"; the transformer backend handles them much better.
- Folder names from keywords are sometimes two loosely related words ("Salt & Water"); renaming the folder locks your name.
