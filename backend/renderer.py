"""FFmpeg + Pillow video rendering engine for TripCut."""

from __future__ import annotations

import math
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont, ImageOps

try:
    import pillow_heif

    pillow_heif.register_heif_opener()
except ImportError:
    pass

from .analyzer import ClipPlan
from .styles import EditingStyle


@dataclass
class RenderOutput:
    id: str
    title: str
    category: str  # "short", "reel", "full"
    platform_label: str
    aspect_ratio: str
    width: int
    height: int
    duration: float
    filename: str
    poster_filename: str
    file_path: Path
    file_size_bytes: int
    clip_count: int


def _run_ffmpeg(args: List[str], timeout: int = 300) -> None:
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg failed ({res.returncode}): {res.stderr.strip()}")


def _probe_duration(path: Path) -> float:
    cmd = [
        "ffprobe",
        "-v",
        "quiet",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
    try:
        return round(float(res.stdout.strip()), 2)
    except ValueError:
        return 0.0


def _hex_to_rgba(hex_color: str, alpha: int = 255) -> Tuple[int, int, int, int]:
    h = hex_color.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return (r, g, b, alpha)


def _needs_indic_font(text: str) -> bool:
    return any("\u0900" <= ch <= "\u097F" or ord(ch) > 0x024F for ch in text)


def _load_font(size: int, text: str = "") -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    indic_first = [
        "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf",
        "/usr/share/fonts/opentype/unifont/unifont.otf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    latin_first = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    ]
    candidates = indic_first if _needs_indic_font(text) else latin_first
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                pass
    return ImageFont.load_default()


def _wrap_and_fit_title(
    draw: ImageDraw.ImageDraw,
    text: str,
    max_width: int,
    initial_size: int,
    min_size: int = 22,
) -> Tuple[List[str], ImageFont.FreeTypeFont | ImageFont.ImageFont]:
    """Auto-shrink and wrap title to at most 2 lines within max_width (85% frame width)."""
    words = text.split()
    for size in range(initial_size, min_size - 1, -3):
        font = _load_font(size, text)
        # Try 1 line
        if draw.textlength(text, font=font) <= max_width:
            return [text], font
        # Try wrapping into 2 lines at best split point
        if len(words) >= 2:
            best_lines: Optional[List[str]] = None
            for split_idx in range(1, len(words)):
                l1 = " ".join(words[:split_idx])
                l2 = " ".join(words[split_idx:])
                if (
                    draw.textlength(l1, font=font) <= max_width
                    and draw.textlength(l2, font=font) <= max_width
                ):
                    best_lines = [l1, l2]
                    break
            if best_lines:
                return best_lines, font

    # Fallback: truncate cleanly with ellipsis at min_size
    font = _load_font(min_size, text)
    trimmed = text
    while len(trimmed) > 3 and draw.textlength(trimmed + "…", font=font) > max_width:
        trimmed = trimmed[:-1]
    return [trimmed + "…"], font


def _create_title_overlay_png(
    out_path: Path,
    width: int,
    height: int,
    title: str,
    subtitle: str,
    style: EditingStyle,
) -> None:
    """Create a transparent PNG overlay with auto-wrapped, multi-script typography."""
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    base_scale = min(width, height)
    pad_x = int(base_scale * 0.04)
    pad_y = int(base_scale * 0.026)
    max_box_w = int(width * 0.85)
    max_text_w = max_box_w - pad_x * 2 - 24

    title_lines, title_font = _wrap_and_fit_title(
        draw, title, max_width=max_text_w, initial_size=max(32, int(base_scale * 0.056))
    )
    sub_size = max(18, int(base_scale * 0.028))
    sub_font = _load_font(sub_size, subtitle)
    while len(subtitle) > 4 and draw.textlength(subtitle, font=sub_font) > max_text_w:
        sub_size = max(14, sub_size - 2)
        sub_font = _load_font(sub_size, subtitle)
        if sub_size <= 14:
            break

    accent_rgba = _hex_to_rgba(style.accent_color, 235)
    bg_rgba = (12, 12, 14, 190)

    line_heights = []
    max_line_w = 0
    for ln in title_lines:
        bbox = draw.textbbox((0, 0), ln, font=title_font)
        max_line_w = max(max_line_w, int(bbox[2] - bbox[0]))
        line_heights.append(int(bbox[3] - bbox[1]))

    s_bbox = draw.textbbox((0, 0), subtitle, font=sub_font)
    s_w = int(s_bbox[2] - s_bbox[0])
    s_h = int(s_bbox[3] - s_bbox[1])

    total_t_h = sum(line_heights) + max(0, len(line_heights) - 1) * 8
    box_w = min(max_box_w, max(max_line_w, s_w) + pad_x * 2 + 24)
    box_h = total_t_h + s_h + pad_y * 2 + 16

    if style.title_position == "center":
        box_x = (width - box_w) // 2
        box_y = (height - box_h) // 2
    elif style.title_position == "top_center":
        box_x = (width - box_w) // 2
        box_y = int(height * 0.11)
    else:
        box_x = int(width * 0.075)
        box_y = int(height * 0.74)

    draw.rounded_rectangle(
        [box_x, box_y, box_x + box_w, box_y + box_h],
        radius=14,
        fill=bg_rgba,
        outline=accent_rgba,
        width=2,
    )
    draw.rounded_rectangle(
        [box_x + 12, box_y + 14, box_x + 18, box_y + box_h - 14],
        radius=3,
        fill=accent_rgba,
    )

    text_x = box_x + 32
    cur_y = box_y + pad_y
    for ln, lh in zip(title_lines, line_heights):
        draw.text((text_x, cur_y), ln, font=title_font, fill=(255, 255, 255, 255))
        cur_y += lh + 8
    draw.text((text_x, cur_y + 4), subtitle, font=sub_font, fill=accent_rgba)

    img.save(out_path, "PNG")


def _create_chapter_badge_png(
    out_path: Path,
    width: int,
    height: int,
    chapter_label: str,
    style: EditingStyle,
) -> None:
    """Create a 1.2s lower-third chapter card PNG (e.g. 'Day 1', 'Day 2')."""
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    font_size = max(22, int(min(width, height) * 0.034))
    font = _load_font(font_size, chapter_label)
    accent = _hex_to_rgba(style.accent_color, 240)

    bbox = draw.textbbox((0, 0), chapter_label, font=font)
    tw, th = int(bbox[2] - bbox[0]), int(bbox[3] - bbox[1])
    pad_x, pad_y = 24, 14
    box_w = min(int(width * 0.7), tw + pad_x * 2 + 16)
    box_h = th + pad_y * 2
    box_x = int(width * 0.06)
    box_y = int(height * 0.84)

    draw.rounded_rectangle(
        [box_x, box_y, box_x + box_w, box_y + box_h],
        radius=10,
        fill=(14, 14, 16, 200),
        outline=accent,
        width=2,
    )
    draw.text((box_x + pad_x, box_y + pad_y - 2), chapter_label, font=font, fill=(255, 255, 255, 255))
    img.save(out_path, "PNG")


def _prepare_photo_file(src: Path, dst: Path) -> None:
    """Apply EXIF orientation transpose (including HEIC) and save as clean RGB JPEG."""
    with Image.open(src) as img:
        transposed = ImageOps.exif_transpose(img).convert("RGB")
        transposed.thumbnail((2400, 2400), Image.Resampling.LANCZOS)
        transposed.save(dst, "JPEG", quality=92)


def _aspect_filter(target_w: int, target_h: int, framing: str) -> str:
    if framing == "fit_blur":
        return (
            f"split[bg][fg];"
            f"[bg]scale={target_w}:{target_h}:force_original_aspect_ratio=increase,"
            f"crop={target_w}:{target_h},boxblur=20:5,eq=brightness=-0.12[bg2];"
            f"[fg]scale={target_w}:{target_h}:force_original_aspect_ratio=decrease[fg2];"
            f"[bg2][fg2]overlay=(W-w)/2:(H-h)/2"
        )
    return (
        f"scale={target_w}:{target_h}:force_original_aspect_ratio=increase,"
        f"crop={target_w}:{target_h}"
    )


def _render_normalized_clip(
    plan: ClipPlan,
    out_path: Path,
    work_dir: Path,
    target_w: int,
    target_h: int,
    style: EditingStyle,
    framing: str,
    chapter_badge: Optional[Path] = None,
    fps: int = 30,
) -> None:
    """Render a single photo or video ClipPlan into a normalized MP4 segment."""
    dur = plan.duration
    frames = max(15, int(round(dur * fps)))
    grade = f"{style.eq_filter},{style.colorbalance_filter},setsar=1,format=yuv420p"

    if plan.item.media_type == "photo":
        norm_img = work_dir / f"img_{plan.item.id}.jpg"
        if not norm_img.exists():
            _prepare_photo_file(plan.item.path, norm_img)

        motion = plan.motion
        if motion == "zoom_out":
            z_expr = "max(1.18-0.0012*on,1.0)"
            x_expr = "iw/2-(iw/zoom/2)"
            y_expr = "ih/2-(ih/zoom/2)"
        elif motion == "pan_right":
            z_expr = "1.14"
            x_expr = "min(on*2,(iw-iw/zoom))"
            y_expr = "ih/2-(ih/zoom/2)"
        elif motion == "pan_left":
            z_expr = "1.14"
            x_expr = "max((iw-iw/zoom)-on*2,0)"
            y_expr = "ih/2-(ih/zoom/2)"
        else:
            z_expr = "min(zoom+0.0012,1.18)"
            x_expr = "iw/2-(iw/zoom/2)"
            y_expr = "ih/2-(ih/zoom/2)"

        aspect_vf = _aspect_filter(target_w, target_h, framing)
        up_w = int(round(target_w * 1.25 / 2) * 2)
        up_h = int(round(target_h * 1.25 / 2) * 2)
        vf = (
            f"{aspect_vf},"
            f"scale={up_w}:{up_h},"
            f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':d={frames}:s={target_w}x{target_h}:fps={fps},"
            f"{grade}"
        )

        if chapter_badge and chapter_badge.exists():
            _run_ffmpeg(
                [
                    "-loop",
                    "1",
                    "-i",
                    str(norm_img),
                    "-f",
                    "lavfi",
                    "-i",
                    "anullsrc=channel_layout=stereo:sample_rate=44100",
                    "-i",
                    str(chapter_badge),
                    "-filter_complex",
                    f"[0:v]{vf}[base];[base][2:v]overlay=0:0:enable='between(t,0.05,1.25)'[vout]",
                    "-map",
                    "[vout]",
                    "-map",
                    "1:a:0",
                    "-t",
                    f"{dur:.2f}",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "ultrafast",
                    "-crf",
                    "19",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "128k",
                    "-shortest",
                    str(out_path),
                ]
            )
        else:
            _run_ffmpeg(
                [
                    "-loop",
                    "1",
                    "-i",
                    str(norm_img),
                    "-f",
                    "lavfi",
                    "-i",
                    "anullsrc=channel_layout=stereo:sample_rate=44100",
                    "-vf",
                    vf,
                    "-t",
                    f"{dur:.2f}",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "ultrafast",
                    "-crf",
                    "19",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "128k",
                    "-shortest",
                    str(out_path),
                ]
            )
    else:
        aspect_vf = _aspect_filter(target_w, target_h, framing)
        vf = f"{aspect_vf},fps={fps},{grade}"

        if plan.item.has_audio and style.keep_original_audio:
            vol = style.original_audio_volume
            if chapter_badge and chapter_badge.exists():
                _run_ffmpeg(
                    [
                        "-ss",
                        f"{plan.start_time:.2f}",
                        "-t",
                        f"{dur:.2f}",
                        "-i",
                        str(plan.item.path),
                        "-i",
                        str(chapter_badge),
                        "-filter_complex",
                        f"[0:v]{vf}[base];[base][1:v]overlay=0:0:enable='between(t,0.05,1.25)'[vout]",
                        "-map",
                        "[vout]",
                        "-map",
                        "0:a:0",
                        "-af",
                        f"aresample=44100,aformat=channel_layouts=stereo,volume={vol:.2f}",
                        "-c:v",
                        "libx264",
                        "-preset",
                        "veryfast",
                        "-crf",
                        "21",
                        "-c:a",
                        "aac",
                        "-b:a",
                        "128k",
                        str(out_path),
                    ]
                )
            else:
                _run_ffmpeg(
                    [
                        "-ss",
                        f"{plan.start_time:.2f}",
                        "-t",
                        f"{dur:.2f}",
                        "-i",
                        str(plan.item.path),
                        "-vf",
                        vf,
                        "-af",
                        f"aresample=44100,aformat=channel_layouts=stereo,volume={vol:.2f}",
                        "-c:v",
                        "libx264",
                        "-preset",
                        "veryfast",
                        "-crf",
                        "21",
                        "-c:a",
                        "aac",
                        "-b:a",
                        "128k",
                        str(out_path),
                    ]
                )
        else:
            _run_ffmpeg(
                [
                    "-ss",
                    f"{plan.start_time:.2f}",
                    "-t",
                    f"{dur:.2f}",
                    "-i",
                    str(plan.item.path),
                    "-f",
                    "lavfi",
                    "-i",
                    "anullsrc=channel_layout=stereo:sample_rate=44100",
                    "-vf",
                    vf,
                    "-map",
                    "0:v:0",
                    "-map",
                    "1:a:0",
                    "-t",
                    f"{dur:.2f}",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "veryfast",
                    "-crf",
                    "21",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "128k",
                    "-shortest",
                    str(out_path),
                ]
            )


def _xfade_join(
    seg_paths: List[Path],
    seg_durations: List[float],
    out_path: Path,
    style: EditingStyle,
) -> float:
    """Join segments with xfade + acrossfade, chunking into batches of 12 so large films keep transitions."""
    if len(seg_paths) == 1:
        seg_paths[0].replace(out_path)
        return seg_durations[0]

    if len(seg_paths) > 12:
        batch_paths: List[Path] = []
        batch_durs: List[float] = []
        for idx in range(0, len(seg_paths), 12):
            chunk_p = seg_paths[idx : idx + 12]
            chunk_d = seg_durations[idx : idx + 12]
            b_out = out_path.parent / f"batch_{idx // 12:02d}.mp4"
            dur = _xfade_join(chunk_p, chunk_d, b_out, style)
            batch_paths.append(b_out)
            batch_durs.append(dur)
        return _xfade_join(batch_paths, batch_durs, out_path, style)

    td = min(style.transition_duration, min(seg_durations) * 0.38)
    inputs: List[str] = []
    for sp in seg_paths:
        inputs.extend(["-i", str(sp)])

    v_chains: List[str] = []
    a_chains: List[str] = []
    offset = seg_durations[0] - td
    prev_v = "[0:v]"
    prev_a = "[0:a]"
    for i in range(1, len(seg_paths)):
        out_v = f"[v{i}]" if i < len(seg_paths) - 1 else "[vout]"
        out_a = f"[a{i}]" if i < len(seg_paths) - 1 else "[aout]"
        v_chains.append(
            f"{prev_v}[{i}:v]xfade=transition={style.transition_type}:duration={td:.2f}:offset={max(0.1, offset):.2f}{out_v}"
        )
        a_chains.append(f"{prev_a}[{i}:a]acrossfade=d={td:.2f}{out_a}")
        prev_v = out_v
        prev_a = out_a
        offset += seg_durations[i] - td

    filter_complex = ";".join(v_chains + a_chains)
    _run_ffmpeg(
        [
            *inputs,
            "-filter_complex",
            filter_complex,
            "-map",
            "[vout]",
            "-map",
            "[aout]",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "21",
            "-c:a",
            "aac",
            "-b:a",
            "160k",
            str(out_path),
        ]
    )
    return _probe_duration(out_path) or sum(seg_durations)


def generate_procedural_music(out_path: Path, duration: float, mood: str) -> None:
    """Generate a pleasant, royalty-free ambient/upbeat synth bed via FFmpeg."""
    dur = max(5.0, duration + 2.0)
    if mood == "cinematic":
        expr = (
            "0.16*sin(2*PI*130.81*t)*exp(-0.08*mod(t,4))"
            "+0.12*sin(2*PI*196.00*t)*exp(-0.06*mod(t,4))"
            "+0.10*sin(2*PI*261.63*t)*sin(2*PI*0.25*t)"
            "+0.08*sin(2*PI*311.13*t)"
        )
    elif mood == "chill":
        expr = (
            "0.14*sin(2*PI*174.61*t)*(0.6+0.4*sin(2*PI*0.5*t))"
            "+0.11*sin(2*PI*220.00*t)"
            "+0.09*sin(2*PI*261.63*t)"
            "+0.06*sin(2*PI*329.63*t)*(0.5+0.5*sin(2*PI*0.25*t))"
        )
    elif mood == "energetic":
        expr = (
            "0.16*sin(2*PI*110.0*t)*(0.5+0.5*sin(2*PI*4.0*t))"
            "+0.12*sin(2*PI*220.0*t)*exp(-2.5*mod(t,0.5))"
            "+0.10*sin(2*PI*329.63*t)*exp(-2.0*mod(t+0.25,0.5))"
            "+0.08*sin(2*PI*440.0*t)*exp(-3.0*mod(t,0.25))"
        )
    else:
        expr = (
            "0.15*sin(2*PI*196.0*t)*exp(-1.5*mod(t,0.5))"
            "+0.12*sin(2*PI*246.94*t)*exp(-1.2*mod(t+0.25,0.5))"
            "+0.10*sin(2*PI*293.66*t)*(0.6+0.4*sin(2*PI*1.0*t))"
            "+0.07*sin(2*PI*392.0*t)"
        )

    _run_ffmpeg(
        [
            "-f",
            "lavfi",
            "-i",
            f"aevalsrc=exprs='{expr}':c=stereo:s=44100:d={dur:.2f}",
            "-af",
            f"lowpass=f=2400,afade=t=in:st=0:d=1.2,afade=t=out:st={max(1.0, dur - 2.0):.2f}:d=2.0",
            "-c:a",
            "aac",
            "-b:a",
            "160k",
            str(out_path),
        ]
    )


def generate_poster_frame(video_path: Path, poster_path: Path, duration: float) -> None:
    """Grab a JPEG poster frame at 1.0s (or 0.3s for very short clips)."""
    seek = 1.0 if duration >= 1.5 else 0.3
    _run_ffmpeg(
        [
            "-ss",
            f"{seek:.2f}",
            "-i",
            str(video_path),
            "-frames:v",
            "1",
            "-q:v",
            "3",
            str(poster_path),
        ]
    )


def assemble_video(
    clip_plans: List[ClipPlan],
    out_path: Path,
    work_dir: Path,
    target_w: int,
    target_h: int,
    style: EditingStyle,
    framing: str,
    title: str,
    subtitle: str,
    music_path: Optional[Path] = None,
    draw_chapters: bool = False,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> float:
    """Render clips, draw chapter cards, join with chunked xfade, add title overlay & music."""
    if not clip_plans:
        raise ValueError("No clips provided to assemble_video")

    seg_dir = work_dir / f"segs_{target_w}x{target_h}_{out_path.stem}"
    seg_dir.mkdir(parents=True, exist_ok=True)

    seg_paths: List[Path] = []
    seg_durations: List[float] = []
    last_chapter: Optional[str] = None

    for idx, cp in enumerate(clip_plans):
        if cancel_check and cancel_check():
            raise InterruptedError("Job cancelled by user")

        if progress_cb:
            progress_cb(idx + 1, len(clip_plans), f"Rendering clip {idx + 1}/{len(clip_plans)} ({out_path.stem})")

        badge_path: Optional[Path] = None
        if draw_chapters and idx > 0 and cp.item.chapter != last_chapter:
            badge_path = seg_dir / f"chapter_{idx:04d}.png"
            _create_chapter_badge_png(badge_path, target_w, target_h, cp.item.chapter, style)
        last_chapter = cp.item.chapter

        seg_file = seg_dir / f"seg_{idx:04d}.mp4"
        _render_normalized_clip(
            cp, seg_file, work_dir, target_w, target_h, style, framing, chapter_badge=badge_path
        )
        seg_paths.append(seg_file)
        actual_dur = _probe_duration(seg_file) or cp.duration
        seg_durations.append(actual_dur)

    joined_video = seg_dir / "joined_raw.mp4"
    total_dur = _xfade_join(seg_paths, seg_durations, joined_video, style)

    overlay_png = seg_dir / "title_overlay.png"
    _create_title_overlay_png(overlay_png, target_w, target_h, title, subtitle, style)

    if music_path and music_path.exists():
        bed_music = music_path
    else:
        bed_music = work_dir / f"synth_{style.music_mood}_{int(math.ceil(total_dur))}.m4a"
        if not bed_music.exists():
            generate_procedural_music(bed_music, total_dur, style.music_mood)

    overlay_end = min(3.4, total_dur * 0.85)
    m_vol = style.music_volume
    fade_out_start = max(0.5, total_dur - 1.5)

    _run_ffmpeg(
        [
            "-i",
            str(joined_video),
            "-i",
            str(overlay_png),
            "-stream_loop",
            "-1",
            "-i",
            str(bed_music),
            "-filter_complex",
            (
                f"[0:v][1:v]overlay=0:0:enable='between(t,0.15,{overlay_end:.2f})'[vfinal];"
                f"[2:a]atrim=0:{total_dur:.2f},asetpts=PTS-STARTPTS,"
                f"volume={m_vol:.2f},afade=t=in:st=0:d=0.8,afade=t=out:st={fade_out_start:.2f}:d=1.5[m];"
                f"[0:a][m]amix=inputs=2:duration=first:dropout_transition=2[afinal]"
            ),
            "-map",
            "[vfinal]",
            "-map",
            "[afinal]",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "20",
            "-movflags",
            "+faststart",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            str(out_path),
        ]
    )

    return _probe_duration(out_path) or total_dur
