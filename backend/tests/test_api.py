import pytest
from fastapi.testclient import TestClient

from sefs.api import create_app

from conftest import fast_settings, settle, write_docs


@pytest.fixture
def client(workspace):
    write_docs(workspace)
    app = create_app(fast_settings(workspace), watch=False)
    with TestClient(app) as c:
        settle(c.app.state.engine)
        yield c


def test_status_and_metrics(client):
    st = client.get("/api/status").json()
    assert st["state"] in ("idle", "processing", "clustering", "organizing")
    assert st["metrics"]["files"] == 18


def test_folders_files_graph(client):
    folders = client.get("/api/folders").json()
    assert len(folders) >= 5 and all(f["file_count"] > 0 for f in folders)
    files = client.get("/api/files").json()
    assert len(files) == 18 and all(f["status"] == "ready" for f in files)
    g = client.get("/api/graph").json()
    assert len(g["files"]) == 18 and g["edges"] and g["folders"]
    fid = files[0]["id"]
    detail = client.get(f"/api/files/{fid}").json()
    assert detail["similar"] and detail["keywords"]
    ex = client.get(f"/api/files/{fid}/explain").json()
    assert ex["summary"] and ex["confidence"] in ("high", "medium", "low")
    assert "text" in client.get(f"/api/files/{fid}/text").json()


def test_search(client):
    r = client.get("/api/search", params={"q": "how to prepare for a coding interview"}).json()
    assert r["results"][0]["name"].startswith("doc_new")
    assert r["results"][0]["snippet"]


def test_pin_rename_plan_undo(client):
    files = client.get("/api/files").json()
    fid = files[0]["id"]
    assert client.post(f"/api/files/{fid}/pin", json={"pinned": True}).json()["pinned"]
    folder = client.get("/api/folders").json()[0]
    r = client.patch(f"/api/folders/{folder['id']}", json={"name": "Renamed By Me"}).json()
    assert r["name"] == "Renamed By Me"
    assert "moves" in client.get("/api/plan").json()
    assert client.post("/api/undo", json={}).status_code == 200
    events = client.get("/api/events").json()
    kinds = {e["kind"] for e in events}
    assert {"pin", "folder_renamed", "undo"} <= kinds


def test_settings_roundtrip(client):
    s = client.put("/api/settings", json={"hysteresis_margin": 0.1, "auto_organize": False}).json()
    assert s["hysteresis_margin"] == 0.1 and s["auto_organize"] is False
    assert client.put("/api/settings", json={"embedder": "bogus"}).status_code == 400


def test_workspace_guard(client, tmp_path):
    assert client.put("/api/workspace", json={"root": "relative/path"}).status_code == 400
    r = client.put("/api/workspace", json={"root": str(tmp_path / "other")})
    assert r.status_code == 200 and r.json()["root"].endswith("other")


def test_token_guard(workspace):
    write_docs(workspace, names=["random"])
    app = create_app(fast_settings(workspace, api_token="secret"), watch=False)
    with TestClient(app) as c:
        assert c.get("/api/status").status_code == 401
        assert c.get("/api/status", headers={"X-SEFS-Token": "secret"}).status_code == 200


def test_websocket_hello(client):
    with client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["type"] == "hello"


def test_upload_files_get_organized(workspace):
    from conftest import DOCS
    workspace.mkdir(parents=True)
    app = create_app(fast_settings(workspace), watch=False)
    with TestClient(app) as c:
        names = ["scan_030", "notes_space", "x_final", "scan_013", "random", "notes_x"]
        files = [("files", (f"{n}.txt", DOCS[n].encode(), "text/plain")) for n in names]
        files.append(("files", ("virus.exe", b"MZ", "application/octet-stream")))
        files.append(("files", ("..\\..\\sneaky.txt", DOCS["doc12"].encode(), "text/plain")))
        r = c.post("/api/upload", files=files).json()["files"]
        statuses = {f["name"]: f["status"] for f in r}
        assert statuses["virus.exe"] == "rejected"
        assert statuses["sneaky.txt"] == "saved"          # directories stripped
        assert not (workspace.parent / "sneaky.txt").exists()
        settle(c.app.state.engine, rounds=4)
        listed = c.get("/api/files").json()
        assert len(listed) == 7
        folders = {f["folder"] for f in listed if f["name"] in ("scan_030.txt", "notes_space.txt", "x_final.txt")}
        assert len(folders) == 1 and None not in folders   # the space notes ended up together
        assert all("z" in f for f in listed)


def test_ui_is_served_when_built(workspace, tmp_path, monkeypatch):
    ui = tmp_path / "ui"
    ui.mkdir()
    (ui / "index.html").write_text("<!doctype html><title>SEFS</title>")
    monkeypatch.setenv("SEFS_UI_DIR", str(ui))
    workspace.mkdir(parents=True)
    with TestClient(create_app(fast_settings(workspace), watch=False)) as c:
        assert "SEFS" in c.get("/").text
        assert c.get("/api/health").json()["ok"]
