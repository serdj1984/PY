from __future__ import annotations

import shutil
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import auth, config, db
from .ffmpeg_cmd import safe_media_name, validate_camera_url
from .workers import cleanup_archive, index_segments, manager

RECORD_MODES = {"continuous", "motion", "off"}
EVENT_STATUSES = {"new", "suspicious", "alarm", "processing", "false"}


class LoginIn(BaseModel):
    username: str
    password: str


class PasswordIn(BaseModel):
    current_password: str
    new_password: str


class CameraIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    url: str
    enabled: bool = True
    record_mode: str = "continuous"
    motion_enabled: bool = True
    motion_sensitivity: int = Field(default=6, ge=1, le=10)


class CameraPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    url: str | None = None
    enabled: bool | None = None
    record_mode: str | None = None
    motion_enabled: bool | None = None
    motion_sensitivity: int | None = Field(default=None, ge=1, le=10)


class EventPatch(BaseModel):
    status: str | None = None
    comment: str | None = Field(default=None, max_length=500)


class SettingsIn(BaseModel):
    retention_days: int = Field(ge=1, le=365)
    max_disk_gb: float = Field(ge=1, le=10000)
    server_name: str = Field(min_length=1, max_length=80)


def _camera_public(row: dict) -> dict:
    camera_id = int(row["id"])
    return {
        "id": camera_id,
        "name": row["name"],
        "url": row["url"],
        "enabled": bool(row["enabled"]),
        "record_mode": row["record_mode"],
        "motion_enabled": bool(row["motion_enabled"]),
        "motion_sensitivity": int(row["motion_sensitivity"]),
        "online": manager.camera_online(camera_id),
        "created_at": row["created_at"],
    }


def _get_camera(camera_id: int) -> dict:
    with db.cursor() as cur:
        cur.execute("SELECT * FROM cameras WHERE id = ?", (camera_id,))
        row = db.row_to_dict(cur.fetchone())
    if not row:
        raise HTTPException(status_code=404, detail="Камера не найдена")
    return row


def _ensure_demo_camera() -> None:
    with db.cursor() as cur:
        cur.execute("SELECT COUNT(*) AS n FROM cameras")
        count = cur.fetchone()["n"]
        if count:
            return
        cur.execute(
            """
            INSERT INTO cameras(name, url, enabled, record_mode, motion_enabled, motion_sensitivity, created_at)
            VALUES (?, ?, 1, 'continuous', 1, 6, ?)
            """,
            ("Демо камера", "demo://test", db.utcnow()),
        )


@asynccontextmanager
async def lifespan(_app: FastAPI):
    config.ensure_dirs()
    db.init_db()
    generated = auth.ensure_admin()
    _ensure_demo_camera()
    if generated:
        print(f"Первый вход: admin / {generated}")
        print(f"Пароль также записан в {config.DATA_DIR / 'credentials.txt'}")
    manager.start()
    yield
    manager.stop()
    db.close()


app = FastAPI(title="NVR", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=config.WEB_DIR), name="static")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(config.WEB_DIR / "index.html")


@app.post("/api/login")
def login(payload: LoginIn, response: Response) -> dict:
    user = auth.authenticate(payload.username.strip(), payload.password)
    if not user:
        raise HTTPException(status_code=401, detail="Неверный логин или пароль")
    token = auth.create_session(user["id"])
    set_cookie_response = {"ok": True, "username": user["username"]}
    auth.set_session_cookie(response, token)
    return set_cookie_response


@app.post("/api/logout")
def logout(request: Request, response: Response) -> dict:
    auth.delete_session(request.cookies.get(auth.SESSION_COOKIE))
    auth.clear_session_cookie(response)
    return {"ok": True}


@app.get("/api/me")
def me(request: Request) -> dict:
    user = auth.current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Нужно войти в систему")
    return {"username": user["username"], "server_name": db.get_setting("server_name", "Домашний сервер")}


@app.post("/api/password")
def password(payload: PasswordIn, request: Request, response: Response) -> dict:
    user = auth.require_user(request)
    auth.change_password(user["id"], payload.current_password, payload.new_password)
    auth.clear_session_cookie(response)
    return {"ok": True}


@app.get("/api/status")
def status(request: Request) -> dict:
    auth.require_user(request)
    archive = config.DATA_DIR / "archive"
    used = 0
    if archive.exists():
        for path in archive.rglob("*.mp4"):
            used += path.stat().st_size
    usage = shutil.disk_usage(config.DATA_DIR)
    with db.cursor() as cur:
        cur.execute("SELECT COUNT(*) AS n FROM cameras")
        cameras = cur.fetchone()["n"]
        cur.execute("SELECT COUNT(*) AS n FROM events WHERE status = 'new'")
        new_events = cur.fetchone()["n"]
    return {
        "cameras": cameras,
        "new_events": new_events,
        "archive_bytes": used,
        "disk_free_bytes": usage.free,
        "disk_total_bytes": usage.total,
        "server_name": db.get_setting("server_name", "Домашний сервер"),
    }


@app.get("/api/cameras")
def list_cameras(request: Request) -> list[dict]:
    auth.require_user(request)
    with db.cursor() as cur:
        cur.execute("SELECT * FROM cameras ORDER BY id")
        rows = [db.row_to_dict(row) for row in cur.fetchall()]
    return [_camera_public(row) for row in rows if row]


@app.post("/api/cameras")
def create_camera(payload: CameraIn, request: Request) -> dict:
    auth.require_user(request)
    try:
        url = validate_camera_url(payload.url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if payload.record_mode not in RECORD_MODES:
        raise HTTPException(status_code=400, detail="Неизвестный режим записи")
    with db.cursor() as cur:
        cur.execute(
            """
            INSERT INTO cameras(name, url, enabled, record_mode, motion_enabled, motion_sensitivity, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload.name.strip(),
                url,
                int(payload.enabled),
                payload.record_mode,
                int(payload.motion_enabled),
                payload.motion_sensitivity,
                db.utcnow(),
            ),
        )
        camera_id = cur.lastrowid
    manager.sync()
    return _camera_public(_get_camera(camera_id))


@app.patch("/api/cameras/{camera_id}")
def patch_camera(camera_id: int, payload: CameraPatch, request: Request) -> dict:
    auth.require_user(request)
    camera = _get_camera(camera_id)
    data = payload.model_dump(exclude_unset=True)
    if "url" in data and data["url"] is not None:
        try:
            data["url"] = validate_camera_url(data["url"])
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    if "record_mode" in data and data["record_mode"] not in RECORD_MODES:
        raise HTTPException(status_code=400, detail="Неизвестный режим записи")
    if "name" in data and data["name"] is not None:
        data["name"] = data["name"].strip()
    for key in ("enabled", "motion_enabled"):
        if key in data and data[key] is not None:
            data[key] = int(data[key])
    if data:
        assignments = ", ".join(f"{key} = ?" for key in data)
        values = list(data.values()) + [camera_id]
        with db.cursor() as cur:
            cur.execute(f"UPDATE cameras SET {assignments} WHERE id = ?", values)
    manager.sync()
    return _camera_public(_get_camera(camera_id))


@app.delete("/api/cameras/{camera_id}")
def delete_camera(camera_id: int, request: Request) -> dict:
    auth.require_user(request)
    _get_camera(camera_id)
    with db.cursor() as cur:
        cur.execute("DELETE FROM cameras WHERE id = ?", (camera_id,))
    manager.sync()
    live_dir = config.DATA_DIR / "live" / str(camera_id)
    if live_dir.exists():
        shutil.rmtree(live_dir, ignore_errors=True)
    return {"ok": True}


@app.get("/api/cameras/{camera_id}/snapshot.jpg")
def camera_snapshot(camera_id: int, request: Request) -> FileResponse:
    auth.require_user(request)
    _get_camera(camera_id)
    path = config.DATA_DIR / "snapshots" / f"{camera_id}.jpg"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Снимок ещё не готов")
    return FileResponse(path, media_type="image/jpeg")


@app.get("/api/cameras/{camera_id}/live/{name}")
def camera_live(camera_id: int, name: str, request: Request) -> FileResponse:
    auth.require_user(request)
    _get_camera(camera_id)
    if not safe_media_name(name):
        raise HTTPException(status_code=400, detail="Некорректное имя файла")
    path = (config.DATA_DIR / "live" / str(camera_id) / name).resolve()
    live_root = (config.DATA_DIR / "live" / str(camera_id)).resolve()
    if live_root not in path.parents and path != live_root:
        raise HTTPException(status_code=400, detail="Некорректный путь")
    if not path.exists():
        raise HTTPException(status_code=404, detail="Поток ещё не готов")
    media = "application/vnd.apple.mpegurl" if name.endswith(".m3u8") else "video/mp2t"
    return FileResponse(path, media_type=media)


@app.get("/api/archive")
def archive(request: Request, camera_id: int, date: str) -> dict:
    auth.require_user(request)
    _get_camera(camera_id)
    try:
        day = datetime.strptime(date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Дата должна быть в формате ГГГГ-ММ-ДД") from exc
    local_tz = datetime.now().astimezone().tzinfo
    local_start = datetime.strptime(date, "%Y-%m-%d").replace(tzinfo=local_tz)
    start = local_start.astimezone(timezone.utc).isoformat()
    end = (local_start + timedelta(days=1)).astimezone(timezone.utc).isoformat()
    index_segments()
    with db.cursor() as cur:
        cur.execute(
            """
            SELECT id, started_at, ended_at, duration, size_bytes
            FROM segments
            WHERE camera_id = ? AND started_at >= ? AND started_at < ?
            ORDER BY started_at
            """,
            (camera_id, start, end),
        )
        segments = [db.row_to_dict(row) for row in cur.fetchall()]
        cur.execute(
            """
            SELECT id, type, started_at, status
            FROM events
            WHERE camera_id = ? AND started_at >= ? AND started_at < ?
            ORDER BY started_at
            """,
            (camera_id, start, end),
        )
        events = [db.row_to_dict(row) for row in cur.fetchall()]
    return {"segments": segments, "events": events}


@app.get("/api/segments/{segment_id}/video.mp4")
def segment_video(segment_id: int, request: Request) -> FileResponse:
    auth.require_user(request)
    with db.cursor() as cur:
        cur.execute("SELECT path FROM segments WHERE id = ?", (segment_id,))
        row = cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Запись не найдена")
    path = Path(row["path"]).resolve()
    archive_root = (config.DATA_DIR / "archive").resolve()
    if archive_root not in path.parents or not path.exists():
        raise HTTPException(status_code=404, detail="Файл записи не найден")
    return FileResponse(path, media_type="video/mp4", filename=path.name)


@app.get("/api/events")
def list_events(
    request: Request,
    camera_id: int | None = None,
    event_type: str | None = None,
    status: str | None = None,
    limit: int = 80,
) -> list[dict]:
    auth.require_user(request)
    limit = max(1, min(limit, 200))
    query = """
        SELECT events.*, cameras.name AS camera_name
        FROM events
        LEFT JOIN cameras ON cameras.id = events.camera_id
        WHERE 1 = 1
    """
    args: list = []
    if camera_id is not None:
        query += " AND events.camera_id = ?"
        args.append(camera_id)
    if event_type:
        query += " AND events.type = ?"
        args.append(event_type)
    if status:
        query += " AND events.status = ?"
        args.append(status)
    query += " ORDER BY events.started_at DESC LIMIT ?"
    args.append(limit)
    with db.cursor() as cur:
        cur.execute(query, args)
        rows = [db.row_to_dict(row) for row in cur.fetchall()]
    result = []
    for row in rows:
        if not row:
            continue
        item = dict(row)
        item["has_snapshot"] = bool(row.get("snapshot_path"))
        item.pop("snapshot_path", None)
        result.append(item)
    return result


@app.patch("/api/events/{event_id}")
def patch_event(event_id: int, payload: EventPatch, request: Request) -> dict:
    auth.require_user(request)
    with db.cursor() as cur:
        cur.execute("SELECT * FROM events WHERE id = ?", (event_id,))
        row = db.row_to_dict(cur.fetchone())
    if not row:
        raise HTTPException(status_code=404, detail="Событие не найдено")
    status = payload.status if payload.status is not None else row["status"]
    comment = payload.comment if payload.comment is not None else row["comment"]
    if status not in EVENT_STATUSES:
        raise HTTPException(status_code=400, detail="Неизвестный статус события")
    with db.cursor() as cur:
        cur.execute(
            "UPDATE events SET status = ?, comment = ? WHERE id = ?",
            (status, comment, event_id),
        )
        cur.execute(
            """
            SELECT events.*, cameras.name AS camera_name
            FROM events LEFT JOIN cameras ON cameras.id = events.camera_id
            WHERE events.id = ?
            """,
            (event_id,),
        )
        updated = db.row_to_dict(cur.fetchone())
    assert updated
    updated["has_snapshot"] = bool(updated.get("snapshot_path"))
    updated.pop("snapshot_path", None)
    return updated


@app.get("/api/events/{event_id}/snapshot.jpg")
def event_snapshot(event_id: int, request: Request) -> FileResponse:
    auth.require_user(request)
    with db.cursor() as cur:
        cur.execute("SELECT snapshot_path FROM events WHERE id = ?", (event_id,))
        row = cur.fetchone()
    if not row or not row["snapshot_path"]:
        raise HTTPException(status_code=404, detail="Снимок не найден")
    path = Path(row["snapshot_path"]).resolve()
    snap_root = (config.DATA_DIR / "snapshots").resolve()
    if snap_root not in path.parents or not path.exists():
        raise HTTPException(status_code=404, detail="Снимок не найден")
    return FileResponse(path, media_type="image/jpeg")


@app.get("/api/settings")
def get_settings(request: Request) -> dict:
    auth.require_user(request)
    settings = db.get_settings()
    return {
        "retention_days": int(settings.get("retention_days", "7")),
        "max_disk_gb": float(settings.get("max_disk_gb", "20")),
        "server_name": settings.get("server_name", "Домашний сервер"),
    }


@app.put("/api/settings")
def put_settings(payload: SettingsIn, request: Request) -> dict:
    auth.require_user(request)
    db.set_setting("retention_days", str(payload.retention_days))
    db.set_setting("max_disk_gb", str(payload.max_disk_gb))
    db.set_setting("server_name", payload.server_name.strip())
    cleanup_archive()
    return get_settings(request)


@app.exception_handler(HTTPException)
async def http_error(_request: Request, exc: HTTPException) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
