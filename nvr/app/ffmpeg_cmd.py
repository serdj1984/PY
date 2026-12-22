from __future__ import annotations

import re
from urllib.parse import urlparse

from . import config

SAFE_NAME = re.compile(r"^[A-Za-z0-9._-]+$")
ALLOWED_SCHEMES = ("rtsp", "rtsps", "demo")


def validate_camera_url(url: str) -> str:
    value = (url or "").strip()
    if not value or len(value) > 500:
        raise ValueError("Укажите адрес камеры")
    if any(ch in value for ch in (" ", "\n", "\r", "\t")):
        raise ValueError("Адрес камеры не должен содержать пробелы")
    parsed = urlparse(value)
    if parsed.scheme not in ALLOWED_SCHEMES:
        raise ValueError("Поддерживаются адреса rtsp://, rtsps:// и demo://")
    if parsed.scheme == "demo":
        return "demo://test"
    if not parsed.hostname:
        raise ValueError("В адресе камеры нет хоста")
    return value


def is_demo(url: str) -> bool:
    return urlparse(url).scheme == "demo"


def input_args(url: str) -> list[str]:
    if is_demo(url):
        return ["-re", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=15"]
    return [
        "-rtsp_transport",
        "tcp",
        "-timeout",
        "5000000",
        "-i",
        url,
    ]


def video_filter_args(url: str, extra: str | None = None) -> list[str]:
    filters: list[str] = []
    if is_demo(url):
        font = config.find_font()
        if font:
            filters.append(
                f"drawtext=fontfile={font}:text='DEMO CAM':x=24:y=24:fontsize=36:fontcolor=white:box=1:boxcolor=black@0.45"
            )
    if extra:
        filters.append(extra)
    if not filters:
        return []
    return ["-vf", ",".join(filters)]


def live_command(url: str, playlist: str, segment_pattern: str) -> list[str]:
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
    cmd += input_args(url)
    cmd += video_filter_args(url)
    cmd += [
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-tune",
        "zerolatency",
        "-pix_fmt",
        "yuv420p",
        "-g",
        "30",
        "-f",
        "hls",
        "-hls_time",
        "1",
        "-hls_list_size",
        "6",
        "-hls_flags",
        "delete_segments+append_list+omit_endlist",
        "-hls_segment_filename",
        segment_pattern,
        playlist,
    ]
    return cmd


def record_command(url: str, output_pattern: str, segment_seconds: int) -> list[str]:
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
    cmd += input_args(url)
    cmd += video_filter_args(url)
    cmd += [
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-pix_fmt",
        "yuv420p",
        "-g",
        "30",
        "-f",
        "segment",
        "-segment_time",
        str(segment_seconds),
        "-reset_timestamps",
        "1",
        "-strftime",
        "1",
        output_pattern,
    ]
    return cmd


def motion_command(url: str) -> list[str]:
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error"]
    cmd += input_args(url)
    cmd += video_filter_args(url, "fps=2,scale=160:90,format=gray")
    cmd += ["-an", "-f", "rawvideo", "-"]
    return cmd


def snapshot_command(url: str, output: str) -> list[str]:
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
    cmd += input_args(url)
    cmd += video_filter_args(url)
    cmd += ["-frames:v", "1", "-q:v", "4", output]
    return cmd


def safe_media_name(name: str) -> bool:
    return bool(SAFE_NAME.fullmatch(name))
