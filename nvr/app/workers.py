from __future__ import annotations

import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config, db
from .ffmpeg_cmd import live_command, motion_command, record_command, snapshot_command

FRAME_W = 160
FRAME_H = 90
FRAME_SIZE = FRAME_W * FRAME_H


def _log_path(camera_id: int, kind: str) -> Path:
    return config.DATA_DIR / "logs" / f"cam_{camera_id}_{kind}.log"


def _start_process(cmd: list[str], log_file: Path, stdout=None) -> subprocess.Popen:
    log_file.parent.mkdir(parents=True, exist_ok=True)
    handle = open(log_file, "ab")
    return subprocess.Popen(
        cmd,
        stdout=stdout if stdout is not None else subprocess.DEVNULL,
        stderr=handle,
        stdin=subprocess.DEVNULL,
    )


def _stop_process(proc: subprocess.Popen | None) -> None:
    if proc is None or proc.poll() is not None:
        if proc is not None and proc.stderr:
            try:
                proc.stderr.close()
            except Exception:
                pass
        return
    proc.terminate()
    try:
        proc.wait(timeout=4)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=2)
    if proc.stderr:
        try:
            proc.stderr.close()
        except Exception:
            pass


def add_event(
    camera_id: int | None,
    event_type: str,
    details: str = "",
    snapshot_path: str | None = None,
) -> None:
    with db.cursor() as cur:
        cur.execute(
            """
            INSERT INTO events(camera_id, type, started_at, snapshot_path, details)
            VALUES (?, ?, ?, ?, ?)
            """,
            (camera_id, event_type, db.utcnow(), snapshot_path, details),
        )


class CameraWorker:
    def __init__(self, camera: dict):
        self.camera = camera
        self.camera_id = int(camera["id"])
        self.live_proc: subprocess.Popen | None = None
        self.record_proc: subprocess.Popen | None = None
        self.motion_proc: subprocess.Popen | None = None
        self.motion_thread: threading.Thread | None = None
        self.stop_event = threading.Event()
        self.last_motion_at = 0.0
        self.record_until = 0.0
        self.online = False
        self._prev_frame: bytes | None = None
        self._lock = threading.Lock()

    @property
    def live_dir(self) -> Path:
        path = config.DATA_DIR / "live" / str(self.camera_id)
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def archive_dir(self) -> Path:
        path = config.DATA_DIR / "archive" / str(self.camera_id)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def start(self) -> None:
        self.stop_event.clear()
        self._start_live()
        self._sync_recording()
        if self.camera.get("motion_enabled"):
            self._start_motion()

    def stop(self) -> None:
        self.stop_event.set()
        with self._lock:
            _stop_process(self.live_proc)
            _stop_process(self.record_proc)
            _stop_process(self.motion_proc)
            self.live_proc = None
            self.record_proc = None
            self.motion_proc = None
        if self.motion_thread and self.motion_thread.is_alive():
            self.motion_thread.join(timeout=2)

    def update_camera(self, camera: dict) -> None:
        changed = (
            camera["url"] != self.camera["url"]
            or camera["enabled"] != self.camera["enabled"]
            or camera["record_mode"] != self.camera["record_mode"]
            or camera["motion_enabled"] != self.camera["motion_enabled"]
        )
        self.camera = camera
        if changed:
            self.stop()
            if camera["enabled"]:
                self.start()

    def tick(self) -> None:
        if self.stop_event.is_set() or not self.camera.get("enabled"):
            return
        playlist = self.live_dir / "index.m3u8"
        alive = playlist.exists() and (time.time() - playlist.stat().st_mtime) < 12
        if alive != self.online:
            self.online = alive
            add_event(
                self.camera_id,
                "online" if alive else "offline",
                "Камера снова в сети" if alive else "Нет сигнала с камеры",
            )
        if self.live_proc is None or self.live_proc.poll() is not None:
            self._start_live()
        self._sync_recording()
        if self.camera.get("motion_enabled") and (
            self.motion_proc is None or self.motion_proc.poll() is not None
        ):
            self._start_motion()
        self._write_snapshot()

    def _start_live(self) -> None:
        with self._lock:
            _stop_process(self.live_proc)
            playlist = str(self.live_dir / "index.m3u8")
            pattern = str(self.live_dir / "seg_%03d.ts")
            self.live_proc = _start_process(
                live_command(self.camera["url"], playlist, pattern),
                _log_path(self.camera_id, "live"),
            )

    def _should_record(self) -> bool:
        mode = self.camera.get("record_mode") or "continuous"
        if mode == "off":
            return False
        if mode == "continuous":
            return True
        return time.time() < self.record_until

    def _sync_recording(self) -> None:
        want = self._should_record()
        running = self.record_proc is not None and self.record_proc.poll() is None
        if want and not running:
            with self._lock:
                pattern = str(self.archive_dir / f"{self.camera_id}_%Y%m%dT%H%M%S.mp4")
                self.record_proc = _start_process(
                    record_command(self.camera["url"], pattern, config.SEGMENT_SECONDS),
                    _log_path(self.camera_id, "record"),
                )
        elif not want and running:
            with self._lock:
                _stop_process(self.record_proc)
                self.record_proc = None

    def _start_motion(self) -> None:
        with self._lock:
            _stop_process(self.motion_proc)
            self.motion_proc = _start_process(
                motion_command(self.camera["url"]),
                _log_path(self.camera_id, "motion"),
                stdout=subprocess.PIPE,
            )
        if self.motion_thread is None or not self.motion_thread.is_alive():
            self.motion_thread = threading.Thread(
                target=self._motion_loop,
                name=f"motion-{self.camera_id}",
                daemon=True,
            )
            self.motion_thread.start()

    def _motion_loop(self) -> None:
        while not self.stop_event.is_set():
            proc = self.motion_proc
            if proc is None or proc.stdout is None:
                time.sleep(0.4)
                continue
            chunk = proc.stdout.read(FRAME_SIZE)
            if not chunk or len(chunk) < FRAME_SIZE:
                time.sleep(0.3)
                continue
            prev = self._prev_frame
            self._prev_frame = chunk
            if prev is None or len(prev) != FRAME_SIZE:
                continue
            diff = sum(abs(a - b) for a, b in zip(prev, chunk)) / FRAME_SIZE
            sensitivity = int(self.camera.get("motion_sensitivity") or 6)
            threshold = max(1.8, 8.5 - sensitivity * 0.7)
            if diff >= threshold:
                now = time.time()
                self.record_until = now + 20
                if now - self.last_motion_at > 40:
                    self.last_motion_at = now
                    snapshot = self._capture_snapshot()
                    add_event(
                        self.camera_id,
                        "motion",
                        f"Движение, уровень {diff:.1f}",
                        snapshot,
                    )

    def snapshot_path(self) -> Path:
        return config.DATA_DIR / "snapshots" / f"{self.camera_id}.jpg"

    def _write_snapshot(self) -> None:
        path = self.snapshot_path()
        if path.exists() and (time.time() - path.stat().st_mtime) < 8:
            return
        self._capture_snapshot(path)

    def _capture_snapshot(self, path: Path | None = None) -> str | None:
        target = path or (
            config.DATA_DIR
            / "snapshots"
            / f"event_{self.camera_id}_{int(time.time())}.jpg"
        )
        try:
            subprocess.run(
                snapshot_command(self.camera["url"], str(target)),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=8,
                check=False,
            )
        except (subprocess.TimeoutExpired, OSError):
            return None
        if target.exists() and target.stat().st_size > 0:
            return str(target)
        return None


class WorkerManager:
    def __init__(self) -> None:
        self.workers: dict[int, CameraWorker] = {}
        self.stop_event = threading.Event()
        self.thread: threading.Thread | None = None
        self.lock = threading.Lock()

    def start(self) -> None:
        if config.DISABLE_WORKERS:
            return
        self.stop_event.clear()
        self.sync()
        self.thread = threading.Thread(target=self._loop, name="nvr-manager", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.stop_event.set()
        with self.lock:
            workers = list(self.workers.values())
            self.workers.clear()
        for worker in workers:
            worker.stop()
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=3)

    def camera_online(self, camera_id: int) -> bool:
        worker = self.workers.get(camera_id)
        return bool(worker and worker.online)

    def sync(self) -> None:
        with db.cursor() as cur:
            cur.execute("SELECT * FROM cameras")
            cameras = [db.row_to_dict(row) for row in cur.fetchall()]
        wanted = {int(cam["id"]): cam for cam in cameras if cam and cam["enabled"]}
        with self.lock:
            for camera_id in list(self.workers):
                if camera_id not in wanted:
                    self.workers.pop(camera_id).stop()
            for camera_id, camera in wanted.items():
                worker = self.workers.get(camera_id)
                if worker is None:
                    worker = CameraWorker(camera)
                    self.workers[camera_id] = worker
                    worker.start()
                else:
                    worker.update_camera(camera)

    def _loop(self) -> None:
        last_index = 0.0
        last_cleanup = 0.0
        while not self.stop_event.is_set():
            try:
                self.sync()
                with self.lock:
                    workers = list(self.workers.values())
                for worker in workers:
                    worker.tick()
                now = time.time()
                if now - last_index > 8:
                    index_segments()
                    last_index = now
                if now - last_cleanup > 60:
                    cleanup_archive()
                    last_cleanup = now
            except Exception as exc:
                log = config.DATA_DIR / "logs" / "manager.log"
                log.parent.mkdir(parents=True, exist_ok=True)
                with log.open("a", encoding="utf-8") as handle:
                    handle.write(f"{db.utcnow()} {exc}\n")
            self.stop_event.wait(3)


def _parse_segment_start(path: Path) -> datetime | None:
    stem = path.stem
    parts = stem.split("_", 1)
    if len(parts) != 2:
        return None
    try:
        naive = datetime.strptime(parts[1], "%Y%m%dT%H%M%S")
    except ValueError:
        return None
    # ffmpeg strftime пишет локальное время компьютера.
    return naive.astimezone().astimezone(timezone.utc)


def _probe_duration(path: Path) -> float | None:
    try:
        result = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "csv=p=0",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError):
        return None
    try:
        return float(result.stdout.strip())
    except ValueError:
        return None


def index_segments() -> None:
    archive_root = config.DATA_DIR / "archive"
    if not archive_root.exists():
        return
    now = time.time()
    for camera_dir in archive_root.iterdir():
        if not camera_dir.is_dir() or not camera_dir.name.isdigit():
            continue
        camera_id = int(camera_dir.name)
        for path in camera_dir.glob("*.mp4"):
            if now - path.stat().st_mtime < 3:
                continue
            started = _parse_segment_start(path)
            if started is None:
                continue
            with db.cursor() as cur:
                cur.execute("SELECT id, ended_at FROM segments WHERE path = ?", (str(path),))
                existing = cur.fetchone()
            duration = _probe_duration(path)
            ended = None
            if duration:
                ended = (started + timedelta(seconds=duration)).replace(microsecond=0).isoformat()
            size = path.stat().st_size
            if existing:
                if existing["ended_at"] is None and ended:
                    with db.cursor() as cur:
                        cur.execute(
                            "UPDATE segments SET ended_at = ?, duration = ?, size_bytes = ? WHERE id = ?",
                            (ended, duration, size, existing["id"]),
                        )
                continue
            with db.cursor() as cur:
                cur.execute("SELECT id FROM cameras WHERE id = ?", (camera_id,))
                if not cur.fetchone():
                    continue
                cur.execute(
                    """
                    INSERT OR IGNORE INTO segments(camera_id, path, started_at, ended_at, duration, size_bytes)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        camera_id,
                        str(path),
                        started.replace(microsecond=0).isoformat(),
                        ended,
                        duration,
                        size,
                    ),
                )


def cleanup_archive() -> None:
    try:
        retention_days = int(db.get_setting("retention_days", "7"))
    except ValueError:
        retention_days = 7
    try:
        max_disk_gb = float(db.get_setting("max_disk_gb", "20"))
    except ValueError:
        max_disk_gb = 20

    cutoff = datetime.now(timezone.utc) - timedelta(days=max(1, retention_days))
    with db.cursor() as cur:
        cur.execute(
            "SELECT id, path FROM segments WHERE started_at < ? ORDER BY started_at",
            (cutoff.replace(microsecond=0).isoformat(),),
        )
        old_rows = cur.fetchall()
    for row in old_rows:
        _delete_segment(row["id"], row["path"])

    max_bytes = max_disk_gb * 1024 * 1024 * 1024
    while True:
        with db.cursor() as cur:
            cur.execute("SELECT COALESCE(SUM(size_bytes), 0) AS total FROM segments")
            total = cur.fetchone()["total"]
            if total <= max_bytes:
                break
            cur.execute("SELECT id, path FROM segments ORDER BY started_at LIMIT 1")
            oldest = cur.fetchone()
        if not oldest:
            break
        _delete_segment(oldest["id"], oldest["path"])


def _delete_segment(segment_id: int, path: str) -> None:
    file_path = Path(path)
    try:
        if file_path.exists():
            file_path.unlink()
    except OSError:
        pass
    with db.cursor() as cur:
        cur.execute("DELETE FROM segments WHERE id = ?", (segment_id,))


manager = WorkerManager()
