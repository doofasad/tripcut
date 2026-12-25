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
