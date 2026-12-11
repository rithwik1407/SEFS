# HTTP API

Base URL `http://127.0.0.1:<port>`. Interactive documentation is served at `/docs`.
When the engine runs with `SEFS_API_TOKEN`, send it as `X-SEFS-Token` (or `?token=` on the
WebSocket).

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | liveness |
| GET | `/api/status` | engine state, model, watcher, threshold in use, metrics |
| GET / PUT | `/api/settings` | read / change settings (`auto_threshold: true` resets the threshold to automatic) |
| PUT | `/api/workspace` | switch to another workspace folder (`{"root": "C:\\Users\\me\\Papers"}`) |
| GET | `/api/files?folder_id=&status=` | documents |
| GET | `/api/files/{id}` | one document plus its most similar documents |
| GET | `/api/files/{id}/text` | extracted text |
| GET | `/api/files/{id}/explain` | why it is in its folder: similarity, runner-up, shared concepts, confidence |
| POST | `/api/files/{id}/open?reveal=` | open the file, or show it in Explorer |
| POST | `/api/files/{id}/pin` | `{"pinned": true}` |
| POST | `/api/files/{id}/move` | `{"folder_id": 3}`; moves and pins |
| GET | `/api/folders` | semantic folders with counts, keywords, naming reason |
| PATCH | `/api/folders/{id}` | `{"name": "..."}`; renames on disk and locks the name |
| GET | `/api/graph` | files with 2D positions, folders, nearest-neighbour edges |
| GET | `/api/search?q=&limit=&ext=` | semantic search with best passage and page |
| POST | `/api/upload` | multipart `files`: adds PDF/TXT/MD files to the workspace root, where the pipeline picks them up |
| GET | `/api/plan` | moves and renames the next organize would make |
| POST | `/api/organize` | apply the plan now |
| POST | `/api/recluster` | regroup now |
| POST | `/api/scan` | full rescan of the workspace |
| POST | `/api/undo` | `{"batch_id": null}` undoes the last organization |
| GET | `/api/metrics` | current entropy, disorder, misplaced count |
| GET | `/api/metrics/history` | entropy snapshots over time |
| GET | `/api/events?limit=&before=` | activity log |
| GET | `/api/operations` | move journal |
| WS | `/ws` | live messages |

WebSocket messages:

```json
{"type": "hello", "status": {...}}
{"type": "status", "state": "processing"}
{"type": "activity", "event": {"kind": "user_move", "source": "user", "message": "...", ...}}
{"type": "graph_changed"}
```
