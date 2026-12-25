"""FFmpeg + Pillow video rendering engine for TripCut."""

from __future__ import annotations

import math
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont, ImageOps

from .analyzer import ClipPlan
from .styles import EditingStyle


@dataclass
class RenderOutput:
    id: str
    title: str
    category: str  # "short", "reel", "full"
    platform_label: str  # e.g. "YouTube Shorts / TikTok (9:16)"
    aspect_ratio: str  # "9:16" or "16:9"
    width: int
    height: int
    duration: float
    filename: str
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


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                pass
    return ImageFont.load_default()


def _create_title_overlay_png(
    out_path: Path,
    width: int,
    height: int,
    title: str,
    subtitle: str,
    style: EditingStyle,
) -> None:
    """Create a transparent PNG overlay with crisp typography for the intro hook."""
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    base_scale = min(width, height)
    title_size = max(36, int(base_scale * 0.062))
    sub_size = max(22, int(base_scale * 0.032))
    title_font = _load_font(title_size)
    sub_font = _load_font(sub_size)

    accent_rgba = _hex_to_rgba(style.accent_color, 235)
    bg_rgba = (12, 14, 20, 175)

    # Measure text
    t_bbox = draw.textbbox((0, 0), title, font=title_font)
    t_w, t_h = t_bbox[2] - t_bbox[0], t_bbox[3] - t_bbox[1]
    s_bbox = draw.textbbox((0, 0), subtitle, font=sub_font)
    s_w, s_h = s_bbox[2] - s_bbox[0], s_bbox[3] - s_bbox[1]

    pad_x = int(base_scale * 0.04)
    pad_y = int(base_scale * 0.028)
    box_w = min(width - 60, max(t_w, s_w) + pad_x * 2)
    box_h = t_h + s_h + pad_y * 2 + 16

    if style.title_position == "center":
        box_x = (width - box_w) // 2
        box_y = (height - box_h) // 2
    elif style.title_position == "top_center":
        box_x = (width - box_w) // 2
        box_y = int(height * 0.12)
    else:  # bottom_left
        box_x = int(width * 0.06)
        box_y = int(height * 0.76)

    draw.rounded_rectangle(
        [box_x, box_y, box_x + box_w, box_y + box_h],
        radius=18,
        fill=bg_rgba,
        outline=accent_rgba,
        width=3,
    )
    # Accent bar on left
    draw.rounded_rectangle(
        [box_x + 12, box_y + 14, box_x + 20, box_y + box_h - 14],
        radius=4,
        fill=accent_rgba,
    )

    text_x = box_x + 36
    draw.text((text_x, box_y + pad_y), title, font=title_font, fill=(255, 255, 255, 255))
    draw.text((text_x, box_y + pad_y + t_h + 12), subtitle, font=sub_font, fill=accent_rgba)

    img.save(out_path, "PNG")


def _prepare_photo_file(src: Path, dst: Path) -> None:
    """Apply EXIF orientation transpose and save as clean RGB JPEG."""
    with Image.open(src) as img:
        transposed = ImageOps.exif_transpose(img).convert("RGB")
        # Cap huge 48MP photos to 2400px max dimension for fast FFmpeg zoompan
        transposed.thumbnail((2400, 2400), Image.Resampling.LANCZOS)
        transposed.save(dst, "JPEG", quality=92)


def _aspect_filter(
    target_w: int,
    target_h: int,
    framing: str,
) -> str:
    """Return FFmpeg video filter for aspect-ratio adaptation (fit_blur or smart_crop)."""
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

        # Build Ken Burns motion expression
        motion = plan.motion
        if motion == "zoom_out":
            z_expr = f"max(1.18-0.0012*on,1.0)"
            x_expr = "iw/2-(iw/zoom/2)"
            y_expr = "ih/2-(ih/zoom/2)"
        elif motion == "pan_right":
            z_expr = "1.14"
            x_expr = f"min(on*2,(iw-iw/zoom))"
            y_expr = "ih/2-(ih/zoom/2)"
        elif motion == "pan_left":
            z_expr = "1.14"
            x_expr = f"max((iw-iw/zoom)-on*2,0)"
            y_expr = "ih/2-(ih/zoom/2)"
        else:  # zoom_in
            z_expr = f"min(zoom+0.0012,1.18)"
            x_expr = "iw/2-(iw/zoom/2)"
            y_expr = "ih/2-(ih/zoom/2)"

        # Pre-fit photo to target aspect before zoompan so zoompan never distorts
        aspect_vf = _aspect_filter(target_w, target_h, framing)
        # Scale to 1.25x for smooth zoompan (max zoom 1.18) without 4x pixel overhead
        up_w = int(round(target_w * 1.25 / 2) * 2)
        up_h = int(round(target_h * 1.25 / 2) * 2)
        vf = (
            f"{aspect_vf},"
            f"scale={up_w}:{up_h},"
            f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':d={frames}:s={target_w}x{target_h}:fps={fps},"
            f"{grade}"
        )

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
    else:  # upbeat (vlog default)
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
    progress_cb: Optional[Callable[[str], None]] = None,
) -> float:
    """Render clips, join with transitions or concat, add title overlay & music."""
    if not clip_plans:
        raise ValueError("No clips provided to assemble_video")

    seg_dir = work_dir / f"segs_{target_w}x{target_h}_{out_path.stem}"
    seg_dir.mkdir(parents=True, exist_ok=True)

    seg_paths: List[Path] = []
    seg_durations: List[float] = []
    for idx, cp in enumerate(clip_plans):
        if progress_cb:
            progress_cb(f"Rendering clip {idx + 1}/{len(clip_plans)} for {out_path.name}")
        seg_file = seg_dir / f"seg_{idx:04d}.mp4"
        _render_normalized_clip(cp, seg_file, work_dir, target_w, target_h, style, framing)
        seg_paths.append(seg_file)
        actual_dur = _probe_duration(seg_file) or cp.duration
        seg_durations.append(actual_dur)

    joined_video = seg_dir / "joined_raw.mp4"

    # Use xfade for <= 18 clips for smooth stylized transitions; concat demuxer for larger films
    if 2 <= len(seg_paths) <= 18:
        td = min(style.transition_duration, min(seg_durations) * 0.4)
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
                str(joined_video),
            ]
        )
    else:
        concat_list = seg_dir / "concat.txt"
        concat_list.write_text(
            "\n".join(f"file '{p.resolve()}'" for p in seg_paths), encoding="utf-8"
        )
        _run_ffmpeg(
            [
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat_list),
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
                str(joined_video),
            ]
        )

    total_dur = _probe_duration(joined_video) or sum(seg_durations)

    # Create title overlay PNG (shown for first 3.2 seconds)
    overlay_png = seg_dir / "title_overlay.png"
    _create_title_overlay_png(overlay_png, target_w, target_h, title, subtitle, style)

    # Ensure music track exists
    if music_path and music_path.exists():
        bed_music = music_path
    else:
        bed_music = work_dir / f"synth_{style.music_mood}_{int(math.ceil(total_dur))}.m4a"
        if not bed_music.exists():
            generate_procedural_music(bed_music, total_dur, style.music_mood)

    # Composite title overlay + mix background music with clip audio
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
