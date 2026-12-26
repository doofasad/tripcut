# TripCut Auto — speech-driven automatic reel editor

Give it a folder of talking clips (and stills) and it returns a set of finished
vertical reels, each one postable. There is no timeline and nothing to drag:
the transcript decides the cuts.

```bash
pip install faster-whisper            # local ASR, no API key
python -m autoedit.cli --input ./raw --out ./reels --reels 3 --target 24
```

Output: `reels/reel_01.mp4`, `reel_02.mp4`, ... at 1080x1920, plus
`manifest.json` (the hook, the lines kept, sources, durations).

## What it does, in order

1. **Inventory.** Every file is probed. Unsupported or broken files are listed
   with the reason instead of silently vanishing.
2. **Transcribe.** faster-whisper (local, CPU) gives word-level timings, cached
   per source in `_asr/` so a re-run costs nothing.
3. **Cut.** Words become keep-segments: filler words (`um`, `uh`, `hmm`, ...) are
   removed, dead air longer than the sentence gap is removed, lines shorter than
   0.65s are dropped, and the rest keeps 80ms of lead and 160ms of tail air so
   cuts do not clip consonants.
4. **Pack.** Segments are split into a few reels of roughly `--target` seconds,
   balanced so no reel is a stub. Every reel opens on its strongest line: the
   hook, chosen by length, numbers, and opener words.
5. **Render.** Each kept segment is cut and normalized to 1080x1920 (fill and
   crop, never letterbox), photos become slow push-ins, the pieces are joined,
   then one pass burns captions, lays a bottom gradient scrim, mixes a music bed
   ducked under the speech, and normalizes loudness to -14 LUFS.

## The look (fixed, by design)

One accent (`#e5a93c`), one text layer, no title pill on frame 0, no end card:
the last frame cuts back to the first so the reel loops. Captions are uppercase,
three words per cue, centred, 72px, with one keyword in the accent colour. A
hook line holds the first two seconds in place of captions, never over them.

## Two output modes

**Word-trail captions** (`--caption-style trail`). One to three words at a time,
driven by the word timings already in the pipeline: the words already spoken sit
in grey, the word being spoken is white inside an accent selection box, and the
line advances word by word. Same single text layer, same 72px centred position.

**Before / after** (`--side-by-side`). Besides the reel, it renders
`reel_NN_before_after.mp4`: the raw footage on the left exactly as shot (fillers
and dead air left in), the finished cut on the right, labelled, one vertical
video. The raw panel covers the same source spans the reel was cut from, so the
difference on screen is only the edit.

The comparison carries its own chrome: a title strip at the top, a segmented beat
rail underneath with the cut's own segment names and the current beat lit, and an
elapsed / total clock. Each segment reveals itself: the right panel opens on the
raw frame of that segment and dissolves into the composite, so the before-to-after
change is shown per cut rather than as one flat two-up for the whole run.

## Knobs

| flag | meaning |
| --- | --- |
| `--reels N` | how many reels to cut from the batch (default 3) |
| `--target SECONDS` | target length per reel (default 24) |
| `--music FILE` | your own bed; otherwise a generated pad is used |
| `--model base.en` | whisper model: `tiny.en` is fast, `small.en` is better |
| `--no-photos` | ignore stills |
| `--crf 19` | x264 quality, lower is better |
| `--keep-work` | keep intermediate clips for inspection |
| `--caption-style trail` | word-trail captions: spoken words dimmed grey, the current word white inside an accent box |
| `--side-by-side` | also render `reel_NN_before_after.mp4`: the raw span on the left, the auto cut on the right |

## Honest limits

- **Speech only.** A clip with no audio track is skipped for cutting, and a batch
  with no speech at all stops with a clear message. Music-only montages need a
  different planner.
- **English-tuned.** The filler list is English. Other languages transcribe, but
  fillers (`matlab`, `arre`) are not stripped yet.
- **No visual intelligence.** Cuts come from audio, so a shaky, dark, or
  out-of-focus take is kept if the words are good. Frame scoring (blur, exposure,
  near-duplicates) is the next layer.
- **Hook text is the first clause, not a written hook.** It is honest to the
  footage; a written hook per reel is a separate step.
- **The music bed is generated**, deliberately, so nothing blocks on licensing.
  Drop a licensed track in with `--music` for real posts.
- **One look.** Style presets (the five from the web studio) are not wired in yet.

## Licences

ffmpeg (LGPL/GPL build), faster-whisper (MIT), Pillow (HPND), Noto Sans (OFL).
All fine for commercial use; the music bed is generated, so it carries no
licence at all.
