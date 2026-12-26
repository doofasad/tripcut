"""FFmpeg rendering for the auto editor: normalize, cut, caption, mix, finish.

Everything here is ffmpeg + Pillow + libass. No proprietary tools, no keys.
"""
from __future__ import annotations

import math
import shutil
import subprocess
from pathlib import Path
from typing import List, Optional, Sequence

from PIL import Image, ImageDraw

from .edl import Cue

W, H, FPS = 1080, 1920, 30
ACCENT_HEX = "#e5a93c"
ACCENT_ASS = "&H3CA9E5&"      # ASS is BGR
WHITE_ASS = "&H00FFFFFF&"
CAPTION_FONT = "Noto Sans"


def _run(cmd: List[str], timeout: int = 900) -> None:
    res = subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *cmd],
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {res.stderr.strip()[:800]}")


def _dur(path: Path) -> float:
    res = subprocess.run(
        ["ffprobe", "-v", "quiet", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True, text=True, timeout=30,
    )
    try:
        return round(float(res.stdout.strip()), 3)
    except ValueError:
        return 0.0


def _video_filter(w: int, h: int) -> str:
    # Fill the frame, then crop: never letterbox, never stretch.
    return (
        f"scale={w}:{h}:force_original_aspect_ratio=increase,"
        f"crop={w}:{h},fps={FPS},setsar=1,format=yuv420p"
    )


def normalize_video(src: Path, start: float, end: float, out: Path,
                    has_audio: bool, w: int = W, h: int = H) -> float:
    """Cut one keep-segment out of a source clip as a frame-identical 9:16 piece."""
    dur = max(0.2, end - start)
    fade_out = max(0.0, dur - 0.04)
    args = ["-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", str(src)]
    if has_audio:
        args += ["-map", "0:v:0", "-map", "0:a:0"]
        af = (f"aresample=48000,aformat=channel_layouts=stereo,"
              f"afade=t=in:st=0:d=0.03,afade=t=out:st={fade_out:.3f}:d=0.04")
    else:
        args += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
                 "-map", "0:v:0", "-map", "1:a:0", "-shortest"]
        af = "anull"
    args += ["-vf", _video_filter(w, h), "-af", af,
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
             "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
             str(out)]
    _run(args)
    return _dur(out) or dur


def normalize_photo(src: Path, dur: float, out: Path, w: int = W, h: int = H,
                    zoom_in: bool = True) -> float:
    """A still becomes a slow push-in, the way the trip film does it."""
    frames = max(15, int(round(dur * FPS)))
    z = "min(zoom+0.0010,1.12)" if zoom_in else "max(1.12-0.0010*on,1.0)"
    vf = (
        f"scale={w*2}:{h*2}:force_original_aspect_ratio=increase,crop={w*2}:{h*2},"
        f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:"
        f"s={w}x{h}:fps={FPS},setsar=1,format=yuv420p"
    )
    _run(["-loop", "1", "-i", str(src), "-f", "lavfi", "-i",
          "anullsrc=channel_layout=stereo:sample_rate=48000",
          "-vf", vf, "-t", f"{dur:.3f}", "-map", "0:v:0", "-map", "1:a:0",
          "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
          "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
          str(out)])
    return _dur(out) or dur


def concat(parts: Sequence[Path], out: Path, work: Path) -> float:
    """Join normalized pieces. Identical codecs, so this is a stream copy."""
    lst = work / f"{out.stem}_concat.txt"
    lst.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts))
    _run(["-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(out)])
    return _dur(out)


def make_scrim(out: Path, w: int = W, h: int = H) -> None:
    """Bottom-weighted gradient scrim so captions read on any footage."""
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    px = img.load()
    start = int(h * 0.50)
    for y in range(start, h):
        t = (y - start) / max(1, h - start)
        a = int(178 * (t ** 1.9))
        for x in range(0, w, 2):
            px[x, y] = (0, 0, 0, a)
            px[x + 1, y] = (0, 0, 0, a)
    top = int(h * 0.26)
    for y in range(0, top):
        a = int(135 * (1 - y / max(1, top)) ** 1.5)
        for x in range(0, w, 2):
            px[x, y] = (0, 0, 0, a)
            px[x + 1, y] = (0, 0, 0, a)
    img.save(out, "PNG")


def _ass_escape(text: str) -> str:
    return text.replace("\\", "").replace("{", "(").replace("}", ")")


def _ass_time(t: float) -> str:
    t = max(0.0, t)
    h = int(t // 3600)
    m = int((t % 3600) // 60)
    s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def build_ass(cues: Sequence[Cue], hook: str, hook_end: float, out: Path,
              w: int = W, h: int = H) -> None:
    """One text layer: a hook for the first two seconds, then centred captions."""
    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {w}",
        f"PlayResY: {h}",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Caption,{CAPTION_FONT},72,{WHITE_ASS},{WHITE_ASS},&H00000000,&H64000000,"
        "-1,0,0,0,100,100,0,0,1,4,2,2,90,90,330,1",
        f"Style: Hook,{CAPTION_FONT},86,{WHITE_ASS},{WHITE_ASS},&H00000000,&H64000000,"
        "-1,0,0,0,100,100,0,0,1,4,2,8,70,70,300,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    if hook:
        lines.append(
            f"Dialogue: 0,{_ass_time(0.0)},{_ass_time(hook_end)},Hook,,0,0,0,,"
            f"{{\\fad(120,150)}}{_ass_escape(hook)}"
        )
    for c in cues:
        if c.start < hook_end:      # the hook is the text on screen for those seconds
            continue
        words = c.text.split()
        if 0 <= c.emphasis < len(words):
            words[c.emphasis] = f"{{\\c{ACCENT_ASS}}}{words[c.emphasis]}{{\\c{WHITE_ASS}}}"
        text = _ass_escape(" ".join(words)) if "{" not in " ".join(words) else " ".join(words)
        lines.append(
            f"Dialogue: 0,{_ass_time(c.start)},{_ass_time(max(c.end, c.start + 0.35))},"
            f"Caption,,0,0,0,,{text}"
        )
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")


GREY_ASS = "&H008C8C8C&"      # dimmed trail


def build_ass_trail(cues: Sequence[Cue], hook: str, hook_end: float, out: Path,
                    w: int = W, h: int = H) -> None:
    """Word-trail captions: up to three words, spoken ones dimmed, the current one
    white inside an accent selection box."""
    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}",
        "WrapStyle: 2", "ScaledBorderAndShadow: yes", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Trail,{CAPTION_FONT},72,{WHITE_ASS},{WHITE_ASS},&H00000000,&H64000000,"
        "-1,0,0,0,100,100,0,0,1,4,2,2,90,90,330,1",
        f"Style: Hook,{CAPTION_FONT},86,{WHITE_ASS},{WHITE_ASS},&H00000000,&H64000000,"
        "-1,0,0,0,100,100,0,0,1,4,2,8,70,70,300,1",
        "", "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    if hook:
        lines.append(
            f"Dialogue: 0,{_ass_time(0.0)},{_ass_time(hook_end)},Hook,,0,0,0,,"
            f"{{\\fad(120,150)}}{_ass_escape(hook)}"
        )
    for cue in cues:
        if cue.start < hook_end or not cue.words:
            continue
        words = cue.words
        for j, (_word, w_start, _w_end) in enumerate(words):
            seg_start = max(w_start, cue.start)
            seg_end = words[j + 1][1] if j + 1 < len(words) else max(cue.end, seg_start + 0.12)
            seg_end = max(seg_end, seg_start + 0.10)
            rendered = []
            for k, (word, _s, _e) in enumerate(words):
                clean = _ass_escape(word)
                if k == j:      # current word: white, sitting in an accent box
                    rendered.append(f"{{\\c{WHITE_ASS}\\bord16\\3c{ACCENT_ASS}}}{clean}{{\\bord0\\3c&H00000000&}}")
                else:           # spoken trail (and the words still to come): dimmed
                    rendered.append(f"{{\\c{GREY_ASS}}}{clean}{{\\c{WHITE_ASS}}}")
            lines.append(
                f"Dialogue: 0,{_ass_time(seg_start)},{_ass_time(seg_end)},Trail,,0,0,0,,"
                + " ".join(rendered)
            )
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")


def compare_labels(out: Path, w: int = W, h: int = H, left: str = "RAW", right: str = "AUTO CUT") -> None:
    """Transparent overlay with the two panel labels and a divider."""
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    from PIL import ImageFont

    font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 34)
    panel_top = (h - 960) // 2
    for text, cx in ((left, w // 4), (right, 3 * w // 4)):
        tw = draw.textlength(text, font=font)
        draw.text((cx - tw / 2, panel_top - 52), text, font=font, fill=(235, 235, 235, 255))
    draw.rectangle([w // 2 - 1, panel_top, w // 2 + 1, panel_top + 960], fill=(60, 60, 64, 255))
    img.save(out, "PNG")


def raw_panel(spans: Sequence[tuple], out: Path, work: Path, w: int = 540, h: int = 960) -> float:
    """The same source spans, uncut: fillers and dead air left in on purpose."""
    parts = []
    for i, (src, start, end) in enumerate(spans):
        part = work / f"raw_{i:02d}.mp4"
        normalize_video(Path(src), start, end, part, has_audio=True, w=w, h=h)
        parts.append(part)
    return concat(parts, out, work)


def reveal_piece(reel: Path, offset: float, dur: float, raw_src: Path, raw_start: float,
                 out: Path, w: int = 540, h: int = 960, reveal: float = 0.45) -> float:
    """One segment of the finished reel, opening on its raw frame and dissolving in.

    The slice comes from the composite (captions, scrim, mix already burned), so the
    right-hand panel is what the reel actually looks like, not just its cut footage.
    """
    _run([
        "-ss", f"{max(0.0, offset):.3f}", "-t", f"{dur:.3f}", "-i", str(reel),
        "-ss", f"{max(0.0, raw_start):.3f}", "-t", f"{dur:.3f}", "-i", str(raw_src),
        "-filter_complex",
        (
            f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1[base];"
            f"[1:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1,"
            f"format=yuva420p,fade=t=out:st=0:d={min(reveal, max(0.1, dur * 0.6)):.2f}:alpha=1[rawf];"
            f"[base][rawf]overlay=shortest=1[vout]"
        ),
        "-map", "[vout]", "-map", "0:a:0", "-t", f"{dur:.3f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "160k", str(out),
    ])
    return _dur(out) or dur


def scale_piece(src: Path, dur: float, out: Path, w: int = 540, h: int = 960) -> float:
    """A cut piece resized for the comparison panel (used for stills)."""
    _run(["-i", str(src), "-t", f"{dur:.3f}",
          "-vf", f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1",
          "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
          "-c:a", "aac", "-b:a", "160k", str(out)])
    return _dur(out) or dur


_LABEL_FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def _fit_label(name: str, cell_w: float, max_size: int = 19, min_size: int = 12) -> tuple:
    """A whole name that fits the cell: two words, then one, shrinking to fit.

    Never chops a word in half: a shorter name is used instead.
    """
    from PIL import ImageFont

    words = name.split()
    for count in (2, 1):
        candidate = " ".join(words[:count])
        for size in range(max_size, min_size - 1, -1):
            try:
                font = ImageFont.truetype(_LABEL_FONT, size)
            except Exception:
                return candidate, max_size
            if font.getlength(candidate) <= cell_w - 14:
                return candidate, size
    return " ".join(words[:1]), min_size


def build_chrome_ass(beats: Sequence[tuple], total: float, title: str, out: Path,
                     w: int = W, h: int = H) -> None:
    """Title strip, segmented beat rail with the current beat lit, and elapsed time.

    beats: [(name, start, end)] already grouped to at most eight. Every drawing
    event is explicitly positioned (an7 + pos 0,0) and carries all cells, so no
    two drawing events are ever on screen at once and nothing stacks.
    """
    rail_y, rail_h, rail_x0, rail_x1 = 1490, 54, 60, 1020
    span = rail_x1 - rail_x0
    total = max(0.5, total)
    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}",
        "WrapStyle: 2", "ScaledBorderAndShadow: yes", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Chrome,{CAPTION_FONT},34,&H00F4F4F5,&H00F4F4F5,&H00000000,&H00000000,"
        "-1,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1",
        f"Style: Beat,{CAPTION_FONT},19,&H00F4F4F5,&H00F4F4F5,&H00000000,&H00000000,"
        "0,0,0,0,100,100,0,0,1,1,0,7,0,0,0,1",
        f"Style: Clock,{CAPTION_FONT},26,&H00B4B4BC,&H00B4B4BC,&H00000000,&H00000000,"
        "0,0,0,0,100,100,0,0,1,0,0,8,0,0,0,1",
        "", "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    end = _ass_time(total)
    origin = "{\\an7\\pos(0,0)"
    lines.append(
        f"Dialogue: 0,{_ass_time(0)},{end},Chrome,,0,0,0,,"
        f"{origin}\\p1\\c&H1A1414&\\alpha&H40&}}m 0 120 l {w} 120 {w} 208 0 208{{\\p0}}"
    )
    lines.append(
        f"Dialogue: 0,{_ass_time(0)},{end},Chrome,,0,0,0,,"
        f"{{\\pos(60,136)}}{_ass_escape(title)}"
    )

    def cell(x0: float, x1: float) -> str:
        x1 = max(x0 + 8, x1 - 3)
        return (f"m {x0:.0f} {rail_y} l {x1:.0f} {rail_y} {x1:.0f} {rail_y + rail_h} "
                f"{x0:.0f} {rail_y + rail_h}")

    edges = [(rail_x0 + span * (s / total), rail_x0 + span * (e / total)) for _n, s, e in beats]
    # libass draws only the first shape block of an event, so the rail bed is one
    # static event and the lit cell is its own event one layer up.
    dark = "".join(cell(a, b) for a, b in edges)
    lines.append(
        f"Dialogue: 0,{_ass_time(0)},{end},Chrome,,0,0,0,,"
        f"{origin}\\p1\\c&H2A2A31&}}{dark}{{\\p0}}"
    )
    for i, (_name, start, stop) in enumerate(beats):
        lines.append(
            f"Dialogue: 1,{_ass_time(start)},{_ass_time(stop)},Chrome,,0,0,0,,"
            f"{origin}\\p1\\c&H4E4444&}}{cell(*edges[i])}{{\\p0}}"
        )
        x0, x1 = edges[i]
        lines.append(
            f"Dialogue: 1,{_ass_time(start)},{_ass_time(stop)},Chrome,,0,0,0,,"
            f"{origin}\\p1\\c{ACCENT_ASS}&}}m {x0:.0f} {rail_y + rail_h - 6} l "
            f"{max(x0 + 8, x1 - 3):.0f} {rail_y + rail_h - 6} {max(x0 + 8, x1 - 3):.0f} "
            f"{rail_y + rail_h} {x0:.0f} {rail_y + rail_h}{{\\p0}}"
        )

    for (name, _s, _e), (a, b) in zip(beats, edges):
        width = max(24.0, b - a - 3)
        label, size = _fit_label(name, width)
        lines.append(
            f"Dialogue: 2,{_ass_time(0)},{end},Beat,,0,0,0,,"
            f"{{\\pos({a + 8:.0f},{rail_y + 17})\\fs{size}}}{_ass_escape(label)}"
        )

    t = 0
    while t <= int(total) + 1:
        clock = f"{t // 60:02d}:{t % 60:02d} / {int(total) // 60:02d}:{int(total) % 60:02d}"
        lines.append(
            f"Dialogue: 0,{_ass_time(t)},{_ass_time(min(t + 1, total + 1))},Clock,,0,0,0,,"
            f"{{\\pos(540,1580)}}{clock}"
        )
        t += 1
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")


def compose_compare(raw_video: Path, cut_video: Path, labels: Path, out: Path,
                    chrome: Optional[Path] = None, w: int = W, h: int = H) -> float:
    """Raw on the left, the cut revealing itself on the right, chrome over the top."""
    raw_dur, cut_dur = _dur(raw_video), _dur(cut_video)
    total = max(raw_dur, cut_dur)
    pw, ph = w // 2, 960
    args = ["-i", str(raw_video), "-i", str(cut_video), "-i", str(labels)]
    if chrome is not None:
        args += ["-i", str(chrome)]
    tail = f"[lab]ass={chrome.as_posix()}[vout];" if chrome is not None else "[lab]null[vout];"
    _run([
        *args,
        "-filter_complex",
        (
            f"[0:v]scale={pw}:{ph}:force_original_aspect_ratio=increase,crop={pw}:{ph},"
            f"tpad=stop_mode=clone:stop_duration=30,fps={FPS},setsar=1[r];"
            f"[1:v]scale={pw}:{ph}:force_original_aspect_ratio=increase,crop={pw}:{ph},"
            f"tpad=stop_mode=clone:stop_duration=30,fps={FPS},setsar=1[c];"
            f"[r][c]hstack=inputs=2[stack];"
            f"[stack]pad={w}:{h}:0:{(h - ph) // 2}:black[pad];"
            f"[pad][2:v]overlay=0:0[lab];"
            f"{tail}"
            f"[1:a]apad=whole_dur={total:.3f},atrim=0:{total:.3f}[aout]"
        ),
        "-map", "[vout]", "-map", "[aout]", "-t", f"{total:.3f}",
        "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out),
    ])
    return _dur(out) or total


def music_bed(duration: float, out: Path, mood: str = "warm") -> None:
    """Royalty-free pad generated on the spot, so a reel always has a bed.

    Swap in a real track with --music; this exists so nothing blocks on licences.
    """
    dur = max(3.0, duration + 1.0)
    if mood == "drive":
        expr = (
            "0.10*sin(2*PI*110.0*t)*(0.6+0.4*sin(2*PI*0.5*t))"
            "+0.07*sin(2*PI*164.81*t)*(0.6+0.4*sin(2*PI*0.25*t))"
            "+0.05*sin(2*PI*220.0*t)"
        )
    else:
        expr = (
            "0.10*sin(2*PI*130.81*t)*(0.7+0.3*sin(2*PI*0.2*t))"
            "+0.07*sin(2*PI*196.0*t)*(0.7+0.3*sin(2*PI*0.15*t))"
            "+0.05*sin(2*PI*261.63*t)"
        )
    _run(["-f", "lavfi", "-i", f"aevalsrc=exprs='{expr}':c=stereo:s=48000:d={dur:.2f}",
          "-af", f"lowpass=f=2200,afade=t=in:st=0:d=1.2,afade=t=out:st={max(0.5, dur-2.0):.2f}:d=2.0",
          "-c:a", "aac", "-b:a", "160k", str(out)])


def finish(joined: Path, ass_path: Path, scrim: Path, music: Optional[Path], out: Path,
           total_dur: float, w: int = W, h: int = H, crf: int = 19) -> float:
    """Captions + scrim + ducked music bed + loudness, in a single pass."""
    args = ["-i", str(joined), "-i", str(scrim)]
    vf = f"[0:v]ass={ass_path.as_posix()}[vsub];[vsub][1:v]overlay=0:0[vout]"
    if music:
        args += ["-stream_loop", "-1", "-i", str(music)]
        af = (
            f"[2:a]atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS,volume=0.22[m];"
            f"[m][0:a]sidechaincompress=threshold=0.04:ratio=8:attack=15:release=350[duck];"
            f"[0:a][duck]amix=inputs=2:duration=first:dropout_transition=0,"
            f"loudnorm=I=-14:TP=-1.5:LRA=11[aout]"
        )
    else:
        af = "[0:a]loudnorm=I=-14:TP=-1.5:LRA=11[aout]"
    _run([
        *args,
        "-filter_complex", f"{vf};{af}",
        "-map", "[vout]", "-map", "[aout]",
        "-c:v", "libx264", "-preset", "medium", "-crf", str(crf),
        "-pix_fmt", "yuv420p", "-r", str(FPS),
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-movflags", "+faststart", str(out),
    ])
    return _dur(out) or total_dur
