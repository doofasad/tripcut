"""Unit tests for the auto editor's cut logic (no ffmpeg, no model)."""
from __future__ import annotations

from autoedit.edl import (
    Word,
    build_segments,
    caption_cues,
    hook_line,
    pack_reels,
    reel_duration,
)


def _w(text, start, end):
    return Word(text=text, start=start, end=end)


def test_fillers_and_dead_air_are_removed():
    words = [
        _w("Um,", 0.0, 0.25), _w("so", 0.3, 0.45), _w("we", 0.5, 0.6),
        _w("drove", 0.65, 0.95), _w("up.", 1.0, 1.3),
        # 2.5s of dead air here
        _w("uh", 3.9, 4.1), _w("It", 4.2, 4.35), _w("was", 4.4, 4.55),
        _w("cold.", 4.6, 4.95),
    ]
    segs = build_segments(words, source="a.mp4")
    assert [s.text for s in segs] == ["so we drove up.", "It was cold."]
    assert segs[1].start > 3.9          # the dead air is gone from the timeline
    assert all("um" not in s.text.lower().split() for s in segs)


def test_filler_inside_a_sentence_splits_it():
    words = [
        _w("The", 0.0, 0.2), _w("road", 0.25, 0.5), _w("um", 0.55, 0.75),
        _w("was", 0.8, 0.95), _w("empty.", 1.0, 1.4),
    ]
    segs = build_segments(words, source="a.mp4", min_duration=0.3)
    assert [s.text for s in segs] == ["The road", "was empty."]


def test_short_stray_words_are_dropped():
    words = [_w("Yes.", 0.0, 0.2), _w("We", 5.0, 5.2), _w("stayed", 5.25, 5.6),
             _w("two", 5.65, 5.9), _w("nights.", 5.95, 6.4)]
    segs = build_segments(words, source="a.mp4")
    assert [s.text for s in segs] == ["We stayed two nights."]


def test_pack_reels_balances_and_caps():
    segs = [build_segments([_w(f"Line number {i} is here.", i * 3.0, i * 3.0 + 2.0)], source="a.mp4")[0]
            for i in range(12)]           # 12 x ~2.2s = ~26s
    reels = pack_reels(segs, target_seconds=10.0, max_reels=3)
    assert len(reels) == 3
    assert sum(len(r) for r in reels) == 12          # nothing lost
    assert all(reel_duration(r) > 4.0 for r in reels)


def test_every_reel_opens_on_its_strongest_line():
    plain = build_segments([_w("We", 0.0, 0.2), _w("went", 0.25, 0.5), _w("out.", 0.55, 0.9)], source="a.mp4")[0]
    hooky = build_segments([_w("Nobody", 2.0, 2.4), _w("told", 2.45, 2.7), _w("us", 2.75, 2.9),
                            _w("about", 2.95, 3.2), _w("the", 3.25, 3.35), _w("cold.", 3.4, 3.8)], source="a.mp4")[0]
    reel = pack_reels([plain, hooky], target_seconds=60.0, max_reels=1)[0]
    assert reel[0].text.startswith("Nobody")


def test_captions_never_overlap_and_stay_short():
    words = [_w("one", 0.0, 0.3), _w("two", 0.31, 0.6), _w("three", 0.61, 0.9),
             _w("four", 0.91, 1.2), _w("five", 1.21, 1.5)]
    seg = build_segments(words, source="a.mp4")[0]
    cues = caption_cues([seg], [0.0])
    assert all(len(c.text.split()) <= 3 for c in cues)
    for a, b in zip(cues, cues[1:]):
        assert a.end <= b.start + 1e-6
    assert all(c.text == c.text.upper() for c in cues)


def test_hook_line_does_not_end_on_a_connective():
    seg = build_segments(
        [_w("So", 0.0, 0.2), _w("we", 0.25, 0.4), _w("left", 0.45, 0.7), _w("Manali", 0.75, 1.1),
         _w("at", 1.15, 1.3), _w("four", 1.35, 1.6), _w("in", 1.65, 1.75),
         _w("the", 1.8, 1.9), _w("morning.", 1.95, 2.4)], source="a.mp4")[0]
    hook = hook_line(seg)
    assert hook == "SO WE LEFT MANALI AT FOUR"
