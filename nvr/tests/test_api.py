from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("NVR_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("NVR_ADMIN_PASSWORD", "test-pass")
    monkeypatch.setenv("NVR_DISABLE_WORKERS", "1")

    import importlib
    import app.config as config
    import app.db as db
    import app.auth as auth
    import app.workers as workers
    import app.main as main

    importlib.reload(config)
    importlib.reload(db)
    importlib.reload(auth)
    importlib.reload(workers)
    importlib.reload(main)

    with TestClient(main.app) as test_client:
        yield test_client

    db.close()


def login(client: TestClient) -> None:
    response = client.post("/api/login", json={"username": "admin", "password": "test-pass"})
    assert response.status_code == 200


def test_login_required(client: TestClient) -> None:
    assert client.get("/api/cameras").status_code == 401
    bad = client.post("/api/login", json={"username": "admin", "password": "wrong"})
    assert bad.status_code == 401
    login(client)
    cameras = client.get("/api/cameras")
    assert cameras.status_code == 200
    assert cameras.json()[0]["url"] == "demo://test"


def test_camera_url_validation(client: TestClient) -> None:
    login(client)
    bad = client.post("/api/cameras", json={"name": "X", "url": "http://example.com/stream"})
    assert bad.status_code == 400
    created = client.post(
        "/api/cameras",
        json={"name": "Двор", "url": "rtsp://192.168.1.20:554/stream1"},
    )
    assert created.status_code == 200
    assert created.json()["name"] == "Двор"


def test_live_path_traversal_rejected(client: TestClient) -> None:
    login(client)
    camera_id = client.get("/api/cameras").json()[0]["id"]
    response = client.get(f"/api/cameras/{camera_id}/live/../credentials.txt")
    assert response.status_code in {400, 404}


def test_settings_roundtrip(client: TestClient) -> None:
    login(client)
    saved = client.put(
        "/api/settings",
        json={"retention_days": 3, "max_disk_gb": 5, "server_name": "Дом"},
    )
    assert saved.status_code == 200
    assert saved.json()["server_name"] == "Дом"
    assert client.get("/api/settings").json()["retention_days"] == 3
