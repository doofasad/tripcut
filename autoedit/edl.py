"""Cut planning: word timings in, keep-segments and reel sets out.

Pure functions only (no ffmpeg, no model), so the edit logic is unit-testable.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import List, Sequence

FILLERS = {
    "um", "umm", "ummm", "uh", "uhh", "uhhh", "uhm", "erm", "er", "ah", "ahh",
    "hmm", "hmmm", "mm", "mmm", "eh", "uh-huh",
}
# Words that make a line work as an opener.
HOOK_WORDS = {
    "why", "how", "never", "nobody", "everyone", "secret", "actually", "but",
    "stop", "most", "free", "worst", "best", "mistake", "truth", "every",
}
SENTENCE_GAP = 0.55      # a gap this long starts a new sentence
LEAD_PAD = 0.08          # keep a little air before the first word
TAIL_PAD = 0.16          # and after the last
MIN_SEGMENT = 0.65       # anything shorter is a stray word, not a line
MERGE_GAP = 0.12         # segments closer than this are joined


@dataclass
class Word:
    text: str
    start: float
    end: float


@dataclass
class Segment:
    start: float
    end: float
    text: str
    words: List[Word] = field(default_factory=list)
    source: str = ""

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)


def _bare(text: str) -> str:
    return text.strip().lower().strip(".,!?;:\"'\u201c\u201d")


def is_filler(word: str) -> bool:
    return _bare(word) in FILLERS


def sentences(words: Sequence[Word]) -> List[List[Word]]:
    """Group words into sentences: on a long gap, or on terminal punctuation."""
    out: List[List[Word]] = []
    cur: List[Word] = []
    for w in words:
        if cur and (w.start - cur[-1].end) > SENTENCE_GAP:
            out.append(cur)
            cur = []
        cur.append(w)
        if w.text.strip().endswith((".", "?", "!", "\u2026")) and len(cur) > 2:
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


def _runs_without_fillers(words: Sequence[Word]) -> List[tuple]:
    """Split a sentence around filler words so the fillers can be cut out.

    Returns (words, cut_before) pairs: cut_before is True when a filler was
    removed immediately before this run, so the two halves must stay separate.
    """
    runs: List[tuple] = []
    cur: List[Word] = []
    cut_before = False
    for w in words:
        if is_filler(w.text):
            if cur:
                runs.append((cur, cut_before))
                cur = []
            cut_before = True
            continue
        cur.append(w)
    if cur:
        runs.append((cur, cut_before))
    return runs


def build_segments(words: Sequence[Word], source: str = "", min_duration: float = MIN_SEGMENT) -> List[Segment]:
    """Word timings -> keep-segments with dead air and fillers already removed."""
    segs: List[Segment] = []
    cut_flags: List[bool] = []
    for sent in sentences(words):
        for run, cut_before in _runs_without_fillers(sent):
            if not run:
                continue
            start = max(0.0, run[0].start - LEAD_PAD)
            end = run[-1].end + TAIL_PAD
            if end - start < min_duration:
                continue
            text = " ".join(w.text.strip() for w in run).strip()
            segs.append(Segment(round(start, 3), round(end, 3), text, list(run), source))
            cut_flags.append(cut_before)

    merged: List[Segment] = []
    for s, cut_before in zip(segs, cut_flags):
        if merged and not cut_before and (s.start - merged[-1].end) < MERGE_GAP:
            prev = merged[-1]
            prev.end = s.end
            prev.text = f"{prev.text} {s.text}".strip()
            prev.words = prev.words + s.words
        else:
            merged.append(s)
    return merged


def hook_score(seg: Segment) -> float:
    """How well this line works as the first two seconds."""
    words = [w.text.strip() for w in seg.words]
    score = 0.0
    if 3 <= len(words) <= 12:
        score += 2.0
    if any(ch.isdigit() for ch in seg.text):
        score += 2.0
    if any(w[:1].isupper() for w in words[1:]):
        score += 1.0
    score += sum(1.5 for w in words if _bare(w) in HOOK_WORDS)
    if seg.duration < 1.2:
        score -= 2.0
    if seg.duration > 6.0:
        score -= 1.0
    return score


def _with_hook_first(reel: List[Segment]) -> List[Segment]:
    if len(reel) < 2:
        return list(reel)
    best = max(range(len(reel)), key=lambda i: hook_score(reel[i]))
    return [reel[best]] + [s for i, s in enumerate(reel) if i != best]


def pack_reels(
    segments: Sequence[Segment],
    target_seconds: float = 24.0,
    max_reels: int = 3,
) -> List[List[Segment]]:
    """Chronological segments -> a few reels of roughly target_seconds each.

    Each reel opens on its strongest line (the hook) and keeps the rest in
    shooting order, so one batch of footage yields a set of postable reels.
    """
    if not segments:
        return []
    total = sum(s.duration for s in segments)
    n = max(1, min(max_reels, int(math.ceil(total / max(1.0, target_seconds)))))
    per = total / n
    reels: List[List[Segment]] = [[] for _ in range(n)]
    running = 0.0
    slot = 0
    for s in segments:
        if slot < n - 1 and running + s.duration > per * (slot + 1):
            slot += 1
        reels[slot].append(s)
        running += s.duration
    return [_with_hook_first(r) for r in reels if r]


@dataclass
class Cue:
    start: float          # seconds from reel start
    end: float
    text: str
    emphasis: int = -1    # index of the word to paint in the accent colour
    style: str = "Caption"
    words: List[tuple] = field(default_factory=list)   # (text, start, end) on the reel timeline


def caption_cues(reel: Sequence[Segment], offsets: Sequence[float], words_per_cue: int = 3) -> List[Cue]:
    """Per-word timings -> short caption cues on the reel's own timeline."""
    cues: List[Cue] = []
    for seg, seg_start in zip(reel, offsets):
        ws = seg.words
        i = 0
        while i < len(ws):
            chunk = ws[i:i + words_per_cue]
            # never let one cue straddle a long pause
            while len(chunk) > 1 and chunk[-1].start - chunk[0].end > 0.5:
                chunk = chunk[:-1]
            text_words = [w.text.strip() for w in chunk]
            emphasis = max(range(len(text_words)), key=lambda k: (len(text_words[k]), text_words[k][:1].isupper()))
            cues.append(
                Cue(
                    start=round(seg_start + chunk[0].start - seg.start, 3),
                    end=round(seg_start + chunk[-1].end - seg.start, 3),
                    text=" ".join(text_words).upper(),
                    emphasis=emphasis,
                    words=[
                        (
                            w.text.strip().upper(),
                            round(seg_start + w.start - seg.start, 3),
                            round(seg_start + w.end - seg.start, 3),
                        )
                        for w in chunk
                    ],
                )
            )
            i += len(chunk)
    # two cues on screen at once read as a caption jump: never overlap
    for a, b in zip(cues, cues[1:]):
        if a.end >= b.start:
            a.end = max(a.start + 0.2, round(b.start - 0.01, 3))
    return cues


def hook_line(seg: Segment, max_words: int = 8) -> str:
    """Short uppercase opener: the first clause of the hook line, never mid-phrase."""
    raw = seg.text.replace("\u2014", ",").replace(" - ", ", ")
    clause = raw.split(",")[0].strip()
    words = [w.strip(".,!?;:\"") for w in clause.split() if w.strip(".,!?;:\"")]
    if len(words) < 3:                      # clause too short to carry the opener
        words = [w.strip(".,!?;:\"") for w in raw.split() if w.strip(".,!?;:\"")]
    for i, w in enumerate(words):
        if i >= 3 and w.lower() in {"and", "but", "because", "which", "that", "where", "when"}:
            words = words[:i]
            break
    trimmed = words[:max_words]
    while len(trimmed) > 2 and trimmed[-1].lower() in {
        "the", "a", "an", "in", "at", "of", "to", "on", "and", "for", "with", "is", "was",
    }:
        trimmed = trimmed[:-1]
    return " ".join(trimmed).upper().rstrip(",;:")


def reel_duration(reel: Sequence[Segment]) -> float:
    return round(sum(s.duration for s in reel), 2)
