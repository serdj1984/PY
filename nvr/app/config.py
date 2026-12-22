from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("NVR_DATA_DIR", BASE_DIR / "data")).resolve()
WEB_DIR = BASE_DIR / "web"

HOST = os.environ.get("NVR_HOST", "0.0.0.0")
PORT = int(os.environ.get("NVR_PORT", "8080"))

SEGMENT_SECONDS = int(os.environ.get("NVR_SEGMENT_SECONDS", "30"))
DISABLE_WORKERS = os.environ.get("NVR_DISABLE_WORKERS", "") == "1"
ADMIN_PASSWORD = os.environ.get("NVR_ADMIN_PASSWORD", "")

FONT_CANDIDATES = (
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    Path("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"),
    Path("C:/Windows/Fonts/arial.ttf"),
    Path("C:/Windows/Fonts/segoeui.ttf"),
)


def ensure_dirs() -> None:
    for path in (
        DATA_DIR,
        DATA_DIR / "archive",
        DATA_DIR / "live",
        DATA_DIR / "snapshots",
        DATA_DIR / "logs",
    ):
        path.mkdir(parents=True, exist_ok=True)


def find_font() -> str | None:
    for path in FONT_CANDIDATES:
        if path.is_file():
            return str(path)
    return None
