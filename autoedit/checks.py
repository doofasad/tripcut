"""Post-render self-check: probe, black frames, dead silence, caption overflow.

The editor does not hand back a reel it has not looked at. Every issue found
here lands in manifest.json next to the reel it belongs to.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import List, Sequence

from .edl import Cue

MAX_CUE_CHARS = 42          # 72px, 1080 wide: more than this wraps past two lines
MIN_LUMA = 10.0             # below this a frame is effectively black


def _ffmpeg_stderr(args: List[str]) -> str:
    res = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", *args],
                         capture_output=True, text=True, timeout=600)
    return res.stderr


def probe_streams(path: Path) -> dict:
    res = subprocess.run(
        ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_streams", "-show_format", str(path)],
        capture_output=True, text=True, timeout=60,
    )
    import json
    data = json.loads(res.stdout or "{}")
    v = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), {})
    a = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), {})
    return {
        "width": int(v.get("width") or 0),
        "height": int(v.get("height") or 0),
        "video": bool(v),
        "audio": bool(a),
        "duration": float(data.get("format", {}).get("duration") or 0.0),
    }


def black_ranges(path: Path, min_dur: float = 0.12) -> List[tuple]:
    err = _ffmpeg_stderr(["-i", str(path), "-vf", f"blackdetect=d={min_dur}:pix_th=0.10", "-f", "null", "-"])
    return [(float(a), float(b)) for a, b in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", err)]


def silent_ranges(path: Path, min_dur: float = 0.9, noise_db: int = -42) -> List[tuple]:
    err = _ffmpeg_stderr(["-i", str(path), "-af", f"silencedetect=n={noise_db}dB:d={min_dur}", "-f", "null", "-"])
    starts = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", err)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", err)]
    out = []
    for i, s in enumerate(starts):
        e = ends[i] if i < len(ends) else None
        out.append((s, e))
    return out


def mean_luma_at(path: Path, t: float) -> float:
    res = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{max(0.0, t):.2f}", "-i", str(path),
         "-frames:v", "1", "-vf", "scale=64:114,format=gray", "-f", "rawvideo", "-"],
        capture_output=True, timeout=60,
    )
    raw = res.stdout
    if not raw:
        return 0.0
    return sum(raw) / len(raw)


def check_reel(path: Path, cues: Sequence[Cue], cut_points: Sequence[float]) -> dict:
    issues: List[str] = []
    info = probe_streams(path)
    if not info["video"]:
        issues.append("no video stream")
    if info["width"] != 1080 or info["height"] != 1920:
        issues.append(f"wrong size {info['width']}x{info['height']}")
    if not info["audio"]:
        issues.append("no audio stream")
    if info["duration"] < 4.0:
        issues.append(f"too short to post ({info['duration']:.1f}s)")

    for a, b in black_ranges(path):
        issues.append(f"black frames {a:.1f}-{b:.1f}s")

    for s, e in silent_ranges(path):
        span = (e - s) if e is not None else max(0.0, info["duration"] - s)
        if span >= 1.2 and s > 0.3:                 # silence inside the cut, not the tail
            issues.append(f"dead air {s:.1f}-{(e if e is not None else info['duration']):.1f}s")

    long_cues = [c for c in cues if len(c.text) > MAX_CUE_CHARS]
    if long_cues:
        issues.append(f"{len(long_cues)} caption(s) over {MAX_CUE_CHARS} chars, will wrap past two lines")

    dark = []
    for t in cut_points:
        luma = mean_luma_at(path, t)
        if luma < MIN_LUMA:
            dark.append(round(t, 2))
    if dark:
        issues.append(f"near-black frame at cut(s): {dark[:5]}")

    return {"reel": path.name, "ok": not issues, "issues": issues, "duration": round(info["duration"], 2)}
