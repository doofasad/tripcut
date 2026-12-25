"""ffprobe wrapper used by ingest."""
from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

VIDEO_EXT = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi"}
PHOTO_EXT = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tiff", ".heic", ".heif"}
AUDIO_EXT = {".mp3", ".wav", ".aac", ".m4a", ".ogg", ".flac"}


@dataclass
class Source:
    path: Path
    kind: str  # video | photo | audio
    duration: float = 0.0
    width: int = 0
    height: int = 0
    has_audio: bool = False
    fps: float = 30.0
    captured_at: Optional[datetime] = None
    error: Optional[str] = None


def _local_time(raw: Optional[str], assume_utc: bool = False) -> Optional[datetime]:
    """Timestamp -> naive local time.

    MP4 creation_time is UTC (often written without an offset); photo EXIF is
    local wall-clock. Converting instead of stripping the offset is what keeps a
    mixed folder in the order it was actually shot.
    """
    if not raw:
        return None
    cleaned = raw.strip()
    try:
        aware = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
    except ValueError:
        aware = None
    if aware is not None and aware.tzinfo is not None:
        return aware.astimezone().replace(tzinfo=None)
    for fmt in ("%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            parsed = datetime.strptime(cleaned[:19], fmt)
        except ValueError:
            continue
        if assume_utc:
            return parsed.replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None)
        return parsed
    return None


def probe(path: Path) -> Source:
    kind = "video" if path.suffix.lower() in VIDEO_EXT else (
        "photo" if path.suffix.lower() in PHOTO_EXT else "audio"
    )
    src = Source(path=path, kind=kind)
    if kind == "photo":
        try:
            from PIL import Image

            with Image.open(path) as img:
                src.width, src.height = img.size
                exif = img.getexif()
                if exif:
                    from PIL import ExifTags

                    tags = {ExifTags.TAGS.get(k, k): v for k, v in exif.items()}
                    src.captured_at = _local_time(
                        tags.get("DateTimeOriginal") or tags.get("DateTime")
                    )
            src.duration = 0.0
        except Exception as exc:  # unreadable image (bad HEIC, truncated jpg)
            src.error = f"{type(exc).__name__}: {exc}"
        return src

    cmd = [
        "ffprobe", "-v", "quiet", "-print_format", "json",
        "-show_format", "-show_streams", str(path),
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if res.returncode != 0:
            src.error = (res.stderr or "ffprobe failed").strip()[:300]
            return src
        data = json.loads(res.stdout)
    except Exception as exc:
        src.error = f"{type(exc).__name__}: {exc}"
        return src

    fmt = data.get("format", {})
    streams = data.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    src.has_audio = a is not None
    try:
        src.duration = float(fmt.get("duration") or 0.0)
    except (TypeError, ValueError):
        src.duration = 0.0
    if v:
        src.width = int(v.get("width") or 0)
        src.height = int(v.get("height") or 0)
        try:
            num, den = v.get("r_frame_rate", "30/1").split("/")
            src.fps = float(num) / float(den or 1) or 30.0
        except Exception:
            src.fps = 30.0
        rotation = 0
        for sd in v.get("side_data_list", []) or []:
            if "rotation" in sd:
                rotation = abs(int(sd["rotation"]))
        if rotation in (90, 270):
            src.width, src.height = src.height, src.width
    tags = (v or {}).get("tags", {}) if v else {}
    src.captured_at = _local_time(
        fmt.get("tags", {}).get("creation_time") or tags.get("creation_time"),
        assume_utc=True,
    )
    if kind == "video" and (not v or src.duration <= 0):
        src.error = "no video stream or zero duration"
    return src


def inventory(folder: Path):
    """Return (usable sources, rejected [(path, reason)])."""
    usable, rejected = [], []
    for p in sorted(folder.rglob("*")):
        if not p.is_file() or p.name.startswith("."):
            continue
        if p.suffix.lower() not in VIDEO_EXT | PHOTO_EXT | AUDIO_EXT:
            rejected.append((p, "unsupported extension"))
            continue
        src = probe(p)
        if src.error:
            rejected.append((p, src.error))
        else:
            usable.append(src)
    # shoot order, not filename order: a mixed folder is the case that matters
    usable.sort(key=lambda s: (s.captured_at is None, s.captured_at or datetime.max, s.path.name))
    return usable, rejected
