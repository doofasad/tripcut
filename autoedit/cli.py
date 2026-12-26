"""Command line entry point for the auto reel editor.

    python -m autoedit.cli --input ./raw --out ./reels

Input: a folder of clips (and photos). Output: a set of finished 1080x1920
reels, each one postable, plus manifest.json describing what was cut and why.
No timeline, no per-clip decisions: the transcript decides the cuts.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path
from typing import List

from . import checks, render
from .asr import transcribe
from .silence import detect_silences, trim_to_speech
from .edl import (
    Segment,
    build_segments,
    caption_cues,
    hook_line,
    pack_reels,
    reel_duration,
)
from .probe import inventory


def log(msg: str) -> None:
    print(msg, flush=True)


def _tokens(text: str) -> set:
    return {w.strip(".,!?;:\"").lower() for w in text.split() if w.strip(".,!?;:\"")}


def dedupe(segments: List[Segment], threshold: float = 0.75) -> List[Segment]:
    """Two takes of the same line should not both survive (retake collapse)."""
    kept: List[Segment] = []
    for seg in segments:
        a = _tokens(seg.text)
        if not a:
            continue
        dup = False
        for other in kept:
            b = _tokens(other.text)
            if b and len(a & b) / len(a | b) >= threshold:
                dup = True
                break
        if not dup:
            kept.append(seg)
    return kept


def _beat_name(seg: Segment | None) -> str:
    if seg is None:
        return "STILL"
    words = [w.strip(".,!?;:\"").upper() for w in seg.text.split() if w.strip(".,!?;:\"")]
    return " ".join(words[:2]) or "CUT"


def _beats(part_info: List[tuple], max_beats: int = 6) -> List[tuple]:
    """Group the cut's own segments into at most eight rail beats, in order."""
    spans: List[tuple] = []
    clock = 0.0
    for _piece, seg, dur, offset in part_info:
        spans.append((_beat_name(seg), offset, offset + dur))
    if not spans:
        return []
    per = max(1, int(-(-len(spans) // max_beats)))     # ceil division
    beats: List[tuple] = []
    for i in range(0, len(spans), per):
        chunk = spans[i:i + per]
        beats.append((chunk[0][0], chunk[0][1], chunk[-1][2]))
    return beats[:max_beats]


def _spans(reel: List[Segment]) -> List[tuple]:
    """The uncut range each source contributes, in reel order: what the raw panel shows."""
    order: List[str] = []
    bounds: dict = {}
    for seg in reel:
        if seg.source not in bounds:
            order.append(seg.source)
            bounds[seg.source] = [seg.start, seg.end]
        else:
            bounds[seg.source][0] = min(bounds[seg.source][0], seg.start)
            bounds[seg.source][1] = max(bounds[seg.source][1], seg.end)
    return [(src, bounds[src][0], bounds[src][1]) for src in order]


def build_reel(
    idx: int,
    reel: List[Segment],
    photos: List[Path],
    out_dir: Path,
    work: Path,
    music: Path | None,
    crf: int,
    caption_style: str = "plain",
    side_by_side: bool = False,
    photos_per_reel: int = 2,
) -> dict:
    """Render one reel: cut the kept speech, interleave b-roll, caption, mix."""
    reel_work = work / f"reel_{idx:02d}"
    reel_work.mkdir(parents=True, exist_ok=True)
    parts: List[Path] = []
    part_info: List[tuple] = []     # (cut piece, segment or None for a still, duration)
    timeline: List[tuple] = []      # ("speech", segment, offset) / ("photo", path, offset)
    clock = 0.0

    # Photos are b-roll: one every few lines, never on the hook.
    photo_every = max(2, len(reel) // max(1, photos_per_reel)) if photos else 0
    photo_i = 0
    for i, seg in enumerate(reel):
        part = reel_work / f"part_{len(parts):03d}.mp4"
        dur = render.normalize_video(
            Path(seg.source), seg.start, seg.end, part, has_audio=True
        )
        parts.append(part)
        part_info.append((part, seg, dur, clock))
        timeline.append(("speech", seg, clock))
        clock += dur
        if photos and photo_every and i > 0 and i % photo_every == 0 and photo_i < len(photos):
            shot = reel_work / f"part_{len(parts):03d}.mp4"
            pdur = render.normalize_photo(photos[photo_i], 1.7, shot, zoom_in=(photo_i % 2 == 0))
            parts.append(shot)
            part_info.append((shot, None, pdur, clock))
            clock += pdur
            photo_i += 1

    joined = reel_work / "joined.mp4"
    total = render.concat(parts, joined, reel_work)

    offsets = [off for kind, _item, off in timeline if kind == "speech"]
    cues = caption_cues(reel, offsets)
    hook = hook_line(reel[0])
    hook_end = min(2.2, max(0.9, reel[0].duration - 0.05))

    ass = reel_work / "captions.ass"
    if caption_style == "trail":
        render.build_ass_trail(cues, hook, hook_end, ass)
    else:
        render.build_ass(cues, hook, hook_end, ass)
    scrim = work / "scrim.png"
    if not scrim.exists():
        render.make_scrim(scrim)

    if music is None:
        music = work / "bed.m4a"
        if not music.exists():
            render.music_bed(total + 1.0, music, mood="drive")

    out_file = out_dir / f"reel_{idx:02d}.mp4"
    dur = render.finish(joined, ass, scrim, music, out_file, total, crf=crf)
    report = checks.check_reel(out_file, cues, offsets)

    compare_file = None
    if side_by_side:
        raw_file = reel_work / "raw_panel.mp4"
        render.raw_panel(_spans(reel), raw_file, reel_work)

        reveal_file = reel_work / "reveal_panel.mp4"
        pieces = []
        for k, (piece, seg, piece_dur, off) in enumerate(part_info):
            rv = reel_work / f"rv_{k:03d}.mp4"
            if seg is not None:
                render.reveal_piece(out_file, off, piece_dur, Path(seg.source), seg.start, rv)
            else:
                render.scale_piece(piece, piece_dur, rv)
            pieces.append(rv)
        render.concat(pieces, reveal_file, reel_work)

        chrome = work / "chrome.ass"
        render.build_chrome_ass(_beats(part_info), total, f"REEL {idx:02d}  ·  {hook}", chrome)
        labels = work / "compare_labels.png"
        if not labels.exists():
            render.compare_labels(labels)
        compare_file = out_dir / f"reel_{idx:02d}_before_after.mp4"
        render.compose_compare(raw_file, reveal_file, labels, compare_file, chrome=chrome)

    return {
        "checks": report,
        "compare": str(compare_file) if compare_file else None,
        "reel": out_file.name,
        "path": str(out_file),
        "duration": dur,
        "hook": hook,
        "segments": len(reel),
        "photos_inserted": photo_i,
        "caption_cues": len(cues),
        "lines": [s.text for s in reel],
        "sources": sorted({Path(s.source).name for s in reel}),
    }


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="autoedit", description="Speech-driven automatic reel editor")
    ap.add_argument("--input", required=True, help="folder of raw clips/photos")
    ap.add_argument("--out", required=True, help="output folder for the reel set")
    ap.add_argument("--reels", type=int, default=3, help="how many reels to cut from the batch")
    ap.add_argument("--target", type=float, default=24.0, help="target seconds per reel")
    ap.add_argument("--model", default="base.en", help="whisper model (base.en, small.en, medium.en)")
    ap.add_argument("--music", default=None, help="optional music file to use as the bed")
    ap.add_argument("--crf", type=int, default=19, help="x264 quality, lower is better")
    ap.add_argument("--no-photos", action="store_true", help="ignore stills in the input")
    ap.add_argument("--caption-style", choices=["plain", "trail"], default="plain",
                    help="plain: one line, one accent keyword. trail: spoken words dimmed, "
                         "current word white in a box")
    ap.add_argument("--side-by-side", action="store_true",
                    help="also render a before/after video: raw clip beside the auto cut")
    ap.add_argument("--keep-work", action="store_true", help="keep intermediate clips")
    args = ap.parse_args(argv)

    in_dir = Path(args.input).expanduser().resolve()
    out_dir = Path(args.out).expanduser().resolve()
    if not in_dir.is_dir():
        log(f"input folder not found: {in_dir}")
        return 2
    out_dir.mkdir(parents=True, exist_ok=True)
    work = out_dir / "_work"
    work.mkdir(parents=True, exist_ok=True)

    t0 = time.time()
    sources, rejected = inventory(in_dir)
    videos = [s for s in sources if s.kind == "video"]
    photos = [] if args.no_photos else [s.path for s in sources if s.kind == "photo"]
    audio = [s.path for s in sources if s.kind == "audio"]
    log(f"found {len(videos)} videos, {len(photos)} photos, {len(audio)} audio, {len(rejected)} rejected")
    for p, why in rejected:
        log(f"  rejected {p.name}: {why}")

    speech_videos = [v for v in videos if v.has_audio]
    for v in videos:
        if not v.has_audio:
            log(f"  no audio, skipped for cutting: {v.path.name}")

    if not speech_videos:
        log("no clips with speech: the auto editor cuts on words, so it needs at least one talking clip")
        return 3

    segments: List[Segment] = []
    asr_dir = out_dir / "_asr"
    for v in speech_videos:
        log(f"transcribing {v.path.name} ({v.duration:.1f}s)")
        words = transcribe(v.path, asr_dir, size=args.model)
        segs = build_segments(words, source=str(v.path))
        silences = detect_silences(v.path)
        segs = trim_to_speech(segs, silences)
        kept = sum(s.duration for s in segs)
        log(f"  {len(words)} words -> {len(segs)} lines, {kept:.1f}s kept of {v.duration:.1f}s "
            f"({len(silences)} silences measured)")
        segments.extend(segs)

    order = {str(src.path): i for i, src in enumerate(sources)}
    segments.sort(key=lambda s: (order.get(s.source, 10 ** 6), s.start))
    before = len(segments)
    segments = dedupe(segments)
    if len(segments) != before:
        log(f"  dropped {before - len(segments)} repeated take(s)")
    reels = pack_reels(segments, target_seconds=args.target, max_reels=args.reels)
    if not reels:
        log("nothing survived the cut (all filler or too short)")
        return 4

    music = Path(args.music).expanduser().resolve() if args.music else (audio[0] if audio else None)
    manifest = {"input": str(in_dir), "reels": [], "rejected": [{"file": p.name, "why": w} for p, w in rejected],
                "segments_kept": len(segments), "seconds_kept": round(sum(s.duration for s in segments), 2)}

    for i, reel in enumerate(reels, start=1):
        log(f"rendering reel {i}/{len(reels)} ({len(reel)} lines, {reel_duration(reel):.1f}s of speech)")
        entry = build_reel(
            i, reel, photos, out_dir, work, music, args.crf,
            caption_style=args.caption_style, side_by_side=args.side_by_side,
        )
        manifest["reels"].append(entry)
        log(f"  -> {entry['path']}  {entry['duration']:.1f}s  hook: {entry['hook']}")
        if entry.get("compare"):
            log(f"     before/after: {entry['compare']}")
        if entry["checks"]["ok"]:
            log("     self-check: clean")
        else:
            for issue in entry["checks"]["issues"]:
                log(f"     self-check: {issue}")

    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    if not args.keep_work:
        shutil.rmtree(work, ignore_errors=True)
    log(f"done in {time.time() - t0:.1f}s: {len(manifest['reels'])} reels in {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
