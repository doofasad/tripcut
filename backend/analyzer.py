"""Media inspection, EXIF/metadata extraction, scoring, and story sequencing."""

from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional, Tuple

from PIL import Image, ImageStat, ExifTags

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:
    pass

PHOTO_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tiff", ".heic", ".heif"}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi"}
AUDIO_EXTENSIONS = {".mp3", ".wav", ".aac", ".m4a", ".ogg", ".flac"}


@dataclass
class MediaItem:
    id: str
    path: Path
    filename: str
    media_type: str  # "photo" or "video"
    width: int
    height: int
    duration: float  # 0.0 for photos until assigned
    has_audio: bool
    captured_at: Optional[datetime]
    score: float  # 0.0 - 100.0 quality/interest score
    chapter: str = "Trip Highlights"
    extra: dict = field(default_factory=dict)

    @property
    def aspect_ratio(self) -> float:
        return self.width / max(self.height, 1)

    @property
    def is_portrait(self) -> bool:
        return self.height > self.width


def _natural_sort_key(text: str) -> List[object]:
    return [int(tok) if tok.isdigit() else tok.lower() for tok in re.split(r"(\d+)", text)]


def _parse_datetime(raw: Optional[str], assume_utc: bool = False) -> Optional[datetime]:
    """Parse a timestamp to naive *local* time.

    Photo EXIF is local wall-clock time and stays as it is. Video creation_time is
    UTC by definition (and often written without an offset), so it is converted to
    local time instead of having its offset stripped: otherwise every clip sorts
    hours away from the photos taken at the same moment.
    """
    if not raw:
        return None
    cleaned = raw.strip()
    aware: Optional[datetime] = None
    try:
        aware = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
        if aware.tzinfo is None:
            aware = None
    except ValueError:
        aware = None

    if aware is not None:
        return aware.astimezone().replace(tzinfo=None)

    for fmt in (
        "%Y:%m:%d %H:%M:%S",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%dT%H:%M:%S.%f",
    ):
        try:
            parsed = datetime.strptime(cleaned[:19], fmt)
        except ValueError:
            continue
        if assume_utc:
            return parsed.replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None)
        return parsed
    return None


def _analyze_photo(path: Path, item_id: str) -> Optional[MediaItem]:
    try:
        with Image.open(path) as img:
            exif_data = img.getexif()
            captured_at = None
            if exif_data:
                tag_map = {ExifTags.TAGS.get(k, k): v for k, v in exif_data.items()}
                captured_at = _parse_datetime(
                    tag_map.get("DateTimeOriginal") or tag_map.get("DateTime")
                )

            width, height = img.size
            # Score based on resolution + color richness + contrast variance
            thumb = img.convert("RGB").resize((160, 160))
            stat = ImageStat.Stat(thumb)
            stddev_avg = sum(stat.stddev) / 3.0
            res_score = min(40.0, (width * height) / (1920 * 1080) * 30.0)
            vibrance_score = min(45.0, stddev_avg * 0.75)
            # Slight bonus for landscape/standard ratios, slight penalty for tiny images
            total_score = round(min(100.0, max(15.0, res_score + vibrance_score + 15.0)), 2)

            return MediaItem(
                id=item_id,
                path=path,
                filename=path.name,
                media_type="photo",
                width=width,
                height=height,
                duration=0.0,
                has_audio=False,
                captured_at=captured_at,
                score=total_score,
            )
    except Exception:
        return None


def _analyze_video(path: Path, item_id: str) -> Optional[MediaItem]:
    cmd = [
        "ffprobe",
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=20)
        data = json.loads(res.stdout)
    except Exception:
        return None

    streams = data.get("streams", [])
    fmt = data.get("format", {})
    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    if not video_stream:
        return None

    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    width = int(video_stream.get("width", 1280))
    height = int(video_stream.get("height", 720))

    # Handle rotation metadata if present
    side_data = video_stream.get("side_data_list", [])
    rotation = 0
    for sd in side_data:
        if "rotation" in sd:
            rotation = abs(int(sd["rotation"]))
    tags = video_stream.get("tags", {})
    if "rotate" in tags:
        try:
            rotation = abs(int(tags["rotate"]))
        except ValueError:
            pass
    if rotation in (90, 270):
        width, height = height, width

    duration = float(fmt.get("duration") or video_stream.get("duration") or 3.0)
    captured_at = _parse_datetime(
        fmt.get("tags", {}).get("creation_time")
        or video_stream.get("tags", {}).get("creation_time"),
        assume_utc=True,          # MP4 creation_time is UTC
    )

    # Videos naturally get a slight engagement boost over static photos
    res_score = min(40.0, (width * height) / (1920 * 1080) * 30.0)
    dur_score = min(30.0, duration * 3.0)
    audio_bonus = 10.0 if audio_stream else 0.0
    total_score = round(min(100.0, max(25.0, res_score + dur_score + audio_bonus + 20.0)), 2)

    return MediaItem(
        id=item_id,
        path=path,
        filename=path.name,
        media_type="video",
        width=width,
        height=height,
        duration=max(0.5, duration),
        has_audio=audio_stream is not None,
        captured_at=captured_at,
        score=total_score,
    )


def analyze_media_folder(files: List[Path]) -> List[MediaItem]:
    """Analyze, score, sort chronologically, and assign chapters to uploaded media."""
    items: List[MediaItem] = []
    for idx, fpath in enumerate(files):
        ext = fpath.suffix.lower()
        item_id = f"m_{idx:04d}"
        if ext in PHOTO_EXTENSIONS:
            item = _analyze_photo(fpath, item_id)
        elif ext in VIDEO_EXTENSIONS:
            item = _analyze_video(fpath, item_id)
        else:
            item = None

        if item is not None:
            items.append(item)

    # Chronological sort: captured_at if available, else natural filename sort
    items.sort(
        key=lambda m: (
            0 if m.captured_at else 1,
            m.captured_at or datetime.max,
            _natural_sort_key(m.filename),
        )
    )

    # Assign trip chapters (by date if EXIF/creation_time spans multiple days, else sequential parts)
    dated = [m for m in items if m.captured_at is not None]
    unique_days = sorted({m.captured_at.date() for m in dated})
    if len(unique_days) >= 2:
        day_map = {day: f"Day {i + 1}" for i, day in enumerate(unique_days)}
        for m in items:
            if m.captured_at:
                m.chapter = day_map[m.captured_at.date()]
            else:
                m.chapter = "Bonus Moments"
    elif len(items) >= 8:
        chunk = max(1, len(items) // 3)
        for i, m in enumerate(items):
            if i < chunk:
                m.chapter = "Part 1 · Arrival"
            elif i < chunk * 2:
                m.chapter = "Part 2 · Exploring"
            else:
                m.chapter = "Part 3 · Finale"
    else:
        for m in items:
            m.chapter = "Trip Highlights"

    return items


@dataclass
class ClipPlan:
    item: MediaItem
    start_time: float  # for videos
    duration: float
    motion: str  # for photos


def build_sequence_for_target(
    items: List[MediaItem],
    max_clips: int,
    photo_dur: float,
    video_max_dur: float,
    min_dur: float,
    motions: List[str],
    prefer_high_score: bool = True,
    target_total_seconds: Optional[float] = None,
) -> List[ClipPlan]:
    """Select and sequence clips for a Reel, Short, or Full Film."""
    if not items:
        return []

    if prefer_high_score and len(items) > max_clips:
        # Pick top-scored items, then restore chronological order for story flow
        top = sorted(items, key=lambda m: m.score, reverse=True)[:max_clips]
        order_index = {m.id: i for i, m in enumerate(items)}
        selected = sorted(top, key=lambda m: order_index[m.id])
    else:
        # Evenly sample if items exceed max_clips so the whole trip is represented
        if len(items) > max_clips:
            step = len(items) / max_clips
            selected = [items[int(i * step)] for i in range(max_clips)]
        else:
            selected = list(items)

    plan: List[ClipPlan] = []
    running_total = 0.0
    for idx, item in enumerate(selected):
        if item.media_type == "photo":
            dur = photo_dur
            start = 0.0
        else:
            dur = min(video_max_dur, max(min_dur, item.duration))
            # Pick a middle-ish highlight window if video is long
            if item.duration > dur + 1.0:
                start = round((item.duration - dur) * 0.25, 2)
            else:
                start = 0.0

        if target_total_seconds and running_total + dur > target_total_seconds and len(plan) >= 3:
            break

        motion = motions[idx % len(motions)] if motions else "zoom_in"
        plan.append(ClipPlan(item=item, start_time=start, duration=round(dur, 2), motion=motion))
        running_total += dur

    return plan
