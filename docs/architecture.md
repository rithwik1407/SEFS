# Architecture

This document explains how SEFS is put together and why. It is written to be read before
changing the engine, and to answer the questions an interviewer is likely to ask.

## 1. Processes

| Process | Language | Job |
|---|---|---|
| Electron main | Node | Picks a free port and a random token, starts the engine, opens the window, restarts the engine if it dies (3 tries), kills its process tree on quit. |
| UI | React + TS + three.js | Served by the engine at `/` (or by Electron). In Electron it runs sandboxed with context isolation and learns the API address and token only through `preload.cjs`. |
| Engine | Python | `python -m sefs serve`. FastAPI on `127.0.0.1` (API, WebSocket, built UI, uploads) plus the watcher and the engine thread. |

The engine is a normal Python program, so it can be tested and run without Electron
(`pytest`, `python -m sefs organize`).

## 2. Engine threading model

```
 watchdog thread ──enqueue FsEvent──┐
 API request threads ──submit job───┼──▶ queue ──▶ ENGINE THREAD ──▶ SQLite (WAL)
 timers (debounce, rescan) ─────────┘                    │
                                                         └──▶ listeners ──▶ WebSocket clients
```

Every state change happens on one thread. This rules out a whole class of bugs: two events for
the same file processed concurrently, a user move arriving in the middle of a reorganization, a
re-cluster reading half-written rows. Read-only API calls go straight to SQLite (WAL mode lets
readers run alongside the writer) and to the `SemanticIndex`, which is replaced atomically, never
mutated.

The worker loop waits on the queue with a timeout equal to the next deadline (a pending file
check, the debounced re-cluster, the forget-deleted-file timer or the periodic rescan) and then
runs `_tick()`.

## 3. From a filesystem event to a folder

1. **Filter.** Paths outside the root, under `.sefs/`, hidden, temporary (`~$x.docx`,
   `.crdownload`, `.part`) or excluded in settings are ignored. Notifications that SEFS itself
   caused are dropped (section 5).
2. **Debounce and stability.** A created/modified file is scheduled for `stability_wait_s`. When
   it comes due, its size and mtime must be the same as at the previous check and it must be
   readable; otherwise it is re-scheduled. This handles large copies and apps that hold locks.
3. **Identity.** The file is hashed (streamed SHA-256). If the path is new but the hash matches a
   file whose old path is gone, it is the same document moved, not a new one.
4. **Unchanged?** Same path and hash as before: only metadata is updated. This makes duplicate
   notifications free.
5. **Extract, clean, chunk.** PyMuPDF page by page (capped at `max_chars`), encoding detection for
   text, NFKC normalization, hyphenation repair, overlapping chunks that never cross a page so
   search can cite the page.
6. **Embed.** With the transformer backend, chunk vectors are computed now and cached; the
   document vector is their length-weighted mean. With the lexical backend, vectors depend on
   the whole collection and are computed during re-clustering.
7. **Re-cluster (debounced).** Bursts of events (copying 200 files) cause one re-cluster, not 200.
8. **Organize** if automatic organizing is on and preview mode is off.
9. **Broadcast** `graph_changed`; the UI reloads what it shows.

## 4. The semantic pipeline

### Embeddings

`intelligence/embedder.py` defines one interface with two implementations.

* `TransformerEmbedder`: sentence-transformers, default `all-MiniLM-L6-v2` (384 dimensions,
  normalized). Corpus independent, so vectors are cached per file and per chunk in SQLite with
  the model name; switching models triggers re-embedding.
* `LexicalEmbedder`: TF-IDF over words plus character 3 to 5-grams (word bounded), compressed
  with truncated SVD above 200 documents. Character n-grams make `network`/`networks`/
  `networked` overlap without a stemmer, which matters for short notes. No downloads, and
  deterministic, which makes it the backend for tests.

`auto` picks the transformer when the package is installed.

### Clustering

`cluster_embeddings()` uses agglomerative clustering with cosine distance and average linkage,
cut at `1 - threshold`. It does not need the number of folders in advance, and it is
deterministic. HDBSCAN takes over from 300 documents, where its density-based noise handling pays
off. Groups smaller than `min_cluster_size` become noise, and noise points clearly close to a real
group are re-attached.

**Automatic threshold.** Absolute cosine values mean different things per model (unrelated
TF-IDF vectors sit near 0.0, unrelated MiniLM vectors near 0.1 to 0.2). So by default the
threshold is "mean pairwise similarity + 1.25 standard deviations" of the collection itself,
clipped to [0.05, 0.85]. Users can override it in Settings.

### Stable folder identities

Re-clustering produces anonymous labels. `match_to_folders()` builds an overlap matrix between
new clusters and current folders and solves it with the Hungarian algorithm
(`scipy.optimize.linear_sum_assignment`). A cluster inherits a folder when they share the most
documents and at least a third of the cluster already lives there. Without this step, adding one
file could rename or recreate every folder.

### Hysteresis and pins

`assign()` then applies two rules:

* **Pinned files never move.** A file is pinned when the user moves it (Explorer or the UI) or
  presses "Pin here". Pinned files still shape their folder's centroid, so a user's manual
  sorting teaches SEFS what the folder is about.
* **Hysteresis.** A file stays in its current folder unless another folder's centroid is more
  similar by at least `hysteresis_margin` (default 0.05). This prevents files from flapping
  between two similar folders as the collection changes.

### Naming

`labeling.py` computes class-based TF-IDF (as in BERTopic): term frequency within the group,
times an IDF over groups. Two additions improve names noticeably:

* **Coverage weighting.** A term's score is multiplied by `0.4 + share of the group's documents
  containing it`, so a name describes the group rather than one loud member.
* **Phrase preference.** Bigrams that occur in at least two documents get a boost; bigrams are
  built inside sentences only, after stop-word filtering, so "applications. When negotiating"
  never becomes "applications negotiating".

The most common original casing is restored (`CNN`, `React`). A folder keeps its name while at
least half of the name's words are still among its top terms, or forever once the user renamed
it. A new name is stored as `pending_name` and applied, journaled, on the next organize.

Naming is separate from clustering on purpose: an optional LLM namer could be plugged in
without any risk of it deciding which documents belong together.

### Entropy

For each file, `assignment_entropy()` takes a softmax (temperature 0.05) over its similarity to
every folder centroid and returns the Shannon entropy divided by `log(k)`. The workspace metric is
described in the README. A `Snapshot` row is written after every re-cluster and organize, which is
what the Overview trend line shows.

### The map

PCA of high-dimensional embeddings tends to stack groups on top of each other.
`semantic_layout(dims=3)` instead places folder centres with classical MDS on the distances
between centroids (similar folders end up near each other), pushes centres apart until their
territories don't overlap, and places each document around its centre using its offset from the
centroid along the group's three main directions. The browser renders this with three.js:
spheres for documents, translucent shells for folders, nearest-neighbour edges, orbit controls,
and smooth interpolation whenever positions change.

## 5. Filesystem safety

### Journal

```
PENDING ──▶ COMMITTED ──▶ UNDONE
   │
   ├──▶ ROLLED_BACK   (hash changed, lock, error: original left in place)
   └──▶ FAILED
```

`Organizer.move_file()`:

1. confirms the source exists and still has the hash the analysis was based on (otherwise the
   file is re-processed first);
2. picks a free destination name (`name (2).ext`);
3. writes a `PENDING` operation and **commits**;
4. registers the move with the self-event filter;
5. renames without clobbering: `os.rename` on Windows (fails if the target exists), `link` +
   `unlink` on POSIX, copy + verify + delete across devices;
6. verifies the destination hash;
7. marks the operation `COMMITTED`, or rolls back and marks it `ROLLED_BACK`.

`recover()` runs at start-up: a `PENDING` move whose destination exists and source doesn't is
`COMMITTED`; the reverse is `ROLLED_BACK`; an interrupted cross-device copy with identical
content drops the copy.

### Uploads

`POST /api/upload` streams each file into `.sefs/incoming/` (ignored by the watcher) under a
random name, then renames it into the workspace root in one step, so the pipeline never sees a
half-written file. File names are reduced to their last component and cleaned of characters
Windows rejects; only PDF/TXT/MD are accepted, up to 200 MB each. From there the normal pipeline
takes over, and the UI follows each file through the activity events.

### Self-event filter

`filesystem/suppress.py` stores the exact moves SEFS is about to make. A `moved(src, dst)`
notification, or Windows' `deleted(src)`, matching a registered move is consumed once. File
`created`/`modified` notifications are never dropped: re-checking them costs one hash, and it
guarantees that a user editing a file one second after SEFS moved it is not missed.

### User actions

| What the user does | What SEFS does |
|---|---|
| Moves a file to another folder | updates the path, pins the file, logs "You moved…" |
| Renames a file in place | updates path and name, keeps everything else |
| Renames a SEFS folder | updates the folder, locks its name |
| Deletes a file | waits a grace period (it may be a Windows move), then forgets it |
| Edits a file | re-extracts and re-embeds; it may move if its topic changed |
| Presses Undo | reverses the last batch and pauses automatic organizing |

## 6. Data model

```
folders  (id, name, rel_path, keywords, label_reason, pending_name, name_locked,
          is_fallback, cohesion, centroid, active)
files    (id, rel_path, name, ext, size, mtime, sha256, status, error, summary, text,
          word_count, page_count, keywords, embedding, embedding_model,
          folder_id → folders,          -- where it physically is
          target_folder_id,             -- where the engine wants it
          runner_up_folder_id, runner_up_similarity,
          folder_similarity, entropy, pinned, x, y)
chunks   (id, file_id → files, idx, page, text, embedding)
operations (id, batch_id, kind, file_id, src, dst, sha256, status, error)
events   (id, kind, source user|system, message, path, old_path, file_id, created_at)
snapshots (id, entropy, disorder, file_count, folder_count, created_at)
```

Keeping `folder_id` and `target_folder_id` separate is what makes preview mode, the "Waiting to
be applied" list and the misplaced count possible.

All runtime data lives in `<workspace>/.sefs/` (database, settings), which the watcher
ignores. A workspace can be moved to another machine as a whole.

## 7. Security

* The API binds to `127.0.0.1` only.
* Electron generates a random 192-bit token per launch; every `/api` request and the WebSocket
  must present it.
* CORS only admits localhost, `file://` and `app://` origins.
* The renderer runs sandboxed with context isolation and no Node integration; navigation and
  new windows are blocked.
* Every path goes through `to_abs`/`to_rel`/`ensure_inside`; anything resolving outside the root
  is rejected, so a crafted API call can't move files elsewhere.
* Files are opened with `os.startfile` / `open` / `xdg-open` with argument lists, never a shell.
* Drive roots and the home folder are refused as workspaces.
* Documents are parsed, never executed; PyMuPDF errors are contained per file and per page.

## 8. Known limits

* Scanned PDFs have no text layer; they are marked "empty" (OCR is on the roadmap).
* One workspace at a time per engine.
* Re-clustering is a full pass. It is fast up to a few thousand documents; beyond that an
  incremental assignment step (nearest centroid for new files, full pass on a timer) is the next
  step.
