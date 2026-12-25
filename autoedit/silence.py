"""Loudness-based dead-air detection, in the spirit of auto-editor.

Word timings miss the silences that never had a word in them: a camera set down,
a breath, wind. Measuring loudness catches those, and the cut list is trimmed to
what actually carries speech.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import List, Sequence, Tuple

from .edl import Segment


def detect_silences(path: Path, noise_db: int = -38, min_dur: float = 0.55) -> List[Tuple[float, float]]:
    cmd = [
        "ffmpeg", "-hide_banner", "-nostats", "-i", str(path),
        "-af", f"silencedetect=n={noise_db}dB:d={min_dur}", "-f", "null", "-",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    starts = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", res.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", res.stderr)]
    out: List[Tuple[float, float]] = []
    for i, s in enumerate(starts):
        e = ends[i] if i < len(ends) else 1e9
        out.append((s, e))
    return out


def trim_to_speech(segments: Sequence[Segment], silences: Sequence[Tuple[float, float]]) -> List[Segment]:
    """Drop leading/trailing silence inside each kept segment and split on long internal gaps."""
    out: List[Segment] = []
    for seg in segments:
        start, end = seg.start, seg.end
        changed = True
        while changed:                      # trim silence off both ends
            changed = False
            for s, e in silences:
                if s <= start + 0.02 and e > start:
                    start = min(e + 0.02, end - 0.25)
                    changed = True
                if e >= end - 0.02 and s < end:
                    end = max(s - 0.02, start + 0.25)
                    changed = True
        if end - start < 0.5:
            continue
        # a long internal silence is a cut, not a pause
        pieces = [(start, end)]
        for s, e in silences:
            if start + 0.3 < s and e < end - 0.3 and (e - s) > 0.7:
                new_pieces = []
                for a, b in pieces:
                    if s > a and e < b:
                        new_pieces.extend([(a, s + 0.05), (e - 0.05, b)])
                    else:
                        new_pieces.append((a, b))
                pieces = new_pieces
        for a, b in pieces:
            if b - a >= 0.5:
                words = [w for w in seg.words if w.end > a and w.start < b]
                text = " ".join(w.text.strip() for w in words) or seg.text
                out.append(Segment(round(a, 3), round(b, 3), text, words, seg.source))
    return out
