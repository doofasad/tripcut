"""Speech-to-text with word timings, cached per source.

faster-whisper runs locally (CPU, int8) so no API key and no per-minute cost.
The transcript is the surface the editor reads; the model never sees pixels.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import List

from .edl import Word

_MODEL = None
_MODEL_KEY = None


def _model(size: str = "base.en", device: str = "cpu", compute_type: str = "int8"):
    global _MODEL, _MODEL_KEY
    key = (size, device, compute_type)
    if _MODEL is None or _MODEL_KEY != key:
        from faster_whisper import WhisperModel

        _MODEL = WhisperModel(size, device=device, compute_type=compute_type)
        _MODEL_KEY = key
    return _MODEL


def transcribe(path: Path, cache_dir: Path, size: str = "base.en", device: str = "cpu") -> List[Word]:
    """Return word-level timings for one file, cached as JSON next to the run."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache = cache_dir / f"{path.stem}.{size}.json"
    if cache.exists():
        try:
            return [Word(**w) for w in json.loads(cache.read_text())]
        except Exception:
            pass

    model = _model(size=size, device=device)
    language = "en" if size.endswith(".en") else None
    segments, _info = model.transcribe(
        str(path),
        word_timestamps=True,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 250, "speech_pad_ms": 60},
        beam_size=1,
        condition_on_previous_text=False,
        language=language,
    )
    words: List[Word] = []
    for seg in segments:
        for w in seg.words or []:
            text = (w.word or "").strip()
            if not text:
                continue
            words.append(Word(text=text, start=round(float(w.start), 3), end=round(float(w.end), 3)))
    cache.write_text(json.dumps([w.__dict__ for w in words], indent=0))
    return words
