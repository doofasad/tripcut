"""End-to-end TripCut job orchestration: analyze, persist state, render pack, posters & zip."""

from __future__ import annotations

import json
import re
import time
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from .analyzer import (
    AUDIO_EXTENSIONS,
    MediaItem,
    analyze_media_folder,
    build_sequence_for_target,
)
from .renderer import RenderOutput, assemble_video, generate_poster_frame
from .styles import STYLES


@dataclass
class JobState:
    job_id: str
    trip_title: str
    style_id: str
    framing: str
    quality: str
    status: str = "queued"  # queued, analyzing, rendering, completed, cancelled, failed
    progress: int = 0
    message: str = "Waiting to start..."
    eta_seconds: Optional[int] = None
    total_files: int = 0
    analyzed_photos: int = 0
    analyzed_videos: int = 0
    skipped_files: List[str] = field(default_factory=list)
    outputs: List[dict] = field(default_factory=list)
    zip_filename: Optional[str] = None
    error: Optional[str] = None
    cancel_requested: bool = False


JOBS: Dict[str, JobState] = {}
# Jobs with a worker actually attached in this process. After a restart this is
# empty, which is how a persisted "rendering" job is told apart from a live one.
RUNNING: set = set()

RUNNING_STATES = ("queued", "analyzing", "rendering")


def is_running(job_id: str) -> bool:
    return job_id in RUNNING


def reconcile_jobs(outputs_root: Path) -> int:
    """Mark jobs a restart left mid-run as interrupted, so they can be retried.

    A job persisted as queued/analyzing/rendering has no worker after the process
    restarts. Leaving it as "rendering" makes it impossible to start again and
    impossible to cancel, so on startup those become "interrupted".
    """
    if not outputs_root.exists():
        return 0
    fixed = 0
    for job_dir in sorted(outputs_root.iterdir()):
        if not job_dir.is_dir():
            continue
        job_file = job_dir / "job.json"
        if not job_file.exists():
            continue
        try:
            job = JobState(**json.loads(job_file.read_text(encoding="utf-8")))
        except Exception:
            continue
        if job.status in RUNNING_STATES:
            job.status = "interrupted"
            job.message = "Interrupted by a server restart. Start it again to re-render."
            job.eta_seconds = None
            job.cancel_requested = False
            save_job_state(job, job_dir)
            JOBS[job.job_id] = job
            fixed += 1
    return fixed


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return slug[:32] or "tripcut"


def save_job_state(job: JobState, output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    tmp = output_dir / "job.json.tmp"
    target = output_dir / "job.json"
    tmp.write_text(json.dumps(asdict(job), indent=2), encoding="utf-8")
    tmp.replace(target)


def load_job_state(job_id: str, outputs_root: Path) -> Optional[JobState]:
    if job_id in JOBS:
        return JOBS[job_id]
    job_file = outputs_root / job_id / "job.json"
    if not job_file.exists():
        return None
    try:
        data = json.loads(job_file.read_text(encoding="utf-8"))
        job = JobState(**data)
        JOBS[job_id] = job
        return job
    except Exception:
        return None


def run_tripcut_job(
    job_id: str,
    upload_dir: Path,
    output_dir: Path,
    trip_title: str,
    style_id: str,
    framing: str = "fit_blur",
    quality: str = "1080p",
) -> None:
    job = JOBS[job_id]
    if job.cancel_requested or job.status == "cancelled":
        job.status = "cancelled"
        job.message = "Render cancelled."
        job.eta_seconds = None
        save_job_state(job, output_dir)
        return
    RUNNING.add(job_id)
    style = STYLES.get(style_id, STYLES["vlog"])
    slug = _slugify(trip_title)
    t_start = time.monotonic()

    if quality == "720p":
        vert_w, vert_h = 720, 1280
        land_w, land_h = 1280, 720
    else:
        vert_w, vert_h = 1080, 1920
        land_w, land_h = 1920, 1080

    work_dir = output_dir / "_work"
    work_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    def persist() -> None:
        save_job_state(job, output_dir)

    def is_cancelled() -> bool:
        return job.cancel_requested

    try:
        job.status = "analyzing"
        job.progress = 6
        job.message = "Inspecting photos & videos (EXIF dates, resolution, highlights)..."
        persist()

        all_files = [p for p in sorted(upload_dir.iterdir()) if p.is_file()]
        music_files = [p for p in all_files if p.suffix.lower() in AUDIO_EXTENSIONS]
        music_path = music_files[0] if music_files else None

        items: List[MediaItem] = analyze_media_folder(all_files)
        accepted_paths = {m.path for m in items} | set(music_files)
        job.skipped_files = [p.name for p in all_files if p not in accepted_paths]

        if not items:
            raise ValueError("No valid photos or videos were found in your upload.")

        job.analyzed_photos = sum(1 for m in items if m.media_type == "photo")
        job.analyzed_videos = sum(1 for m in items if m.media_type == "video")
        job.progress = 15
        job.message = (
            f"Analyzed {job.analyzed_photos} photos & {job.analyzed_videos} videos. "
            f"Sequencing {style.name}..."
        )
        job.status = "rendering"
        persist()

        rendered: List[RenderOutput] = []

        # Plan all targets up front so we can report accurate clip-by-clip progress & ETA
        targets = []
        reel_plan = build_sequence_for_target(
            items=items,
            max_clips=12,
            photo_dur=max(1.2, style.photo_duration * 0.85),
            video_max_dur=max(1.8, style.video_max_duration * 0.75),
            min_dur=style.min_clip_duration,
            motions=style.photo_motions,
            prefer_high_score=True,
            target_total_seconds=32.0,
        )
        targets.append(
            (
                "reel_1",
                "Highlight Reel",
                "reel",
                "Instagram Reels (9:16)",
                "9:16",
                vert_w,
                vert_h,
                f"{slug}_instagram_reel_9x16.mp4",
                f"{style.name} · Highlight Reel",
                reel_plan,
                False,
            )
        )

        short_plan = build_sequence_for_target(
            items=items,
            max_clips=14,
            photo_dur=max(0.9, style.photo_duration * 0.55),
            video_max_dur=max(1.4, style.video_max_duration * 0.5),
            min_dur=0.8,
            motions=list(reversed(style.photo_motions or ["zoom_in"])),
            prefer_high_score=True,
            target_total_seconds=22.0,
        )
        targets.append(
            (
                "short_1",
                "Rapid Montage Short",
                "short",
                "YouTube Shorts / TikTok (9:16)",
                "9:16",
                vert_w,
                vert_h,
                f"{slug}_youtube_short_9x16.mp4",
                "Quick Montage · Shorts & TikTok",
                short_plan,
                False,
            )
        )

        if len(items) >= 6:
            second_half = items[len(items) // 2 :]
            story_plan = build_sequence_for_target(
                items=second_half,
                max_clips=10,
                photo_dur=style.photo_duration,
                video_max_dur=style.video_max_duration * 0.85,
                min_dur=style.min_clip_duration,
                motions=style.photo_motions,
                prefer_high_score=False,
                target_total_seconds=28.0,
            )
            targets.append(
                (
                    "short_2",
                    "Trip Story Short (Part II)",
                    "short",
                    "Reels / Shorts / TikTok (9:16)",
                    "9:16",
                    vert_w,
                    vert_h,
                    f"{slug}_story_short_part2_9x16.mp4",
                    "Best Moments · Vertical Story",
                    story_plan,
                    False,
                )
            )

        full_plan = build_sequence_for_target(
            items=items,
            max_clips=45,
            photo_dur=style.photo_duration,
            video_max_dur=style.video_max_duration,
            min_dur=style.min_clip_duration,
            motions=style.photo_motions,
            prefer_high_score=False,
            target_total_seconds=None,
        )
        targets.append(
            (
                "full_1",
                "Full-Size Trip Film",
                "full",
                "YouTube / Full HD (16:9)",
                "16:9",
                land_w,
                land_h,
                f"{slug}_full_film_16x9.mp4",
                f"{style.name} · Full Travel Film",
                full_plan,
                True,  # Draw day/chapter cards on full film
            )
        )

        total_clips_all = max(1, sum(len(t[9]) for t in targets))
        clips_done_before = 0

        for (
            out_id,
            out_title,
            category,
            platform_label,
            aspect,
            tw,
            th,
            filename,
            subtitle,
            plan,
            draw_chapters,
        ) in targets:
            if is_cancelled():
                raise InterruptedError("Job cancelled by user")

            out_path = output_dir / filename
            poster_name = f"{out_path.stem}_poster.jpg"
            poster_path = output_dir / poster_name

            def on_clip_progress(c_idx: int, c_total: int, msg: str) -> None:
                done_now = clips_done_before + c_idx
                pct = 15 + int((done_now / total_clips_all) * 78)
                elapsed = time.monotonic() - t_start
                if done_now >= 2:
                    rate = elapsed / done_now
                    job.eta_seconds = max(1, int((total_clips_all - done_now) * rate))
                job.progress = min(94, pct)
                job.message = f"{out_title}: clip {c_idx}/{c_total}"
                persist()

            dur = assemble_video(
                clip_plans=plan,
                out_path=out_path,
                work_dir=work_dir,
                target_w=tw,
                target_h=th,
                style=style,
                framing=framing,
                title=trip_title,
                subtitle=subtitle,
                music_path=music_path,
                draw_chapters=draw_chapters,
                progress_cb=on_clip_progress,
                cancel_check=is_cancelled,
            )
            if is_cancelled():
                raise InterruptedError("Job cancelled by user")
            generate_poster_frame(out_path, poster_path, dur)
            clips_done_before += len(plan)

            rendered.append(
                RenderOutput(
                    id=out_id,
                    title=out_title,
                    category=category,
                    platform_label=platform_label,
                    aspect_ratio=aspect,
                    width=tw,
                    height=th,
                    duration=dur,
                    filename=out_path.name,
                    poster_filename=poster_name,
                    file_path=out_path,
                    file_size_bytes=out_path.stat().st_size,
                    clip_count=len(plan),
                )
            )

        if is_cancelled():
            raise InterruptedError("Job cancelled by user")

        job.progress = 96
        job.eta_seconds = 2
        job.message = "Packaging download bundle..."
        persist()

        zip_name = f"{slug}_export_pack.zip"
        zip_path = output_dir / zip_name
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for r in rendered:
                zf.write(r.file_path, arcname=r.filename)

        job.outputs = [
            {
                "id": r.id,
                "title": r.title,
                "category": r.category,
                "platform_label": r.platform_label,
                "aspect_ratio": r.aspect_ratio,
                "width": r.width,
                "height": r.height,
                "duration": r.duration,
                "filename": r.filename,
                "file_size_bytes": r.file_size_bytes,
                "clip_count": r.clip_count,
                "download_url": f"/api/jobs/{job_id}/files/{r.filename}",
                "poster_url": f"/api/jobs/{job_id}/files/{r.poster_filename}",
            }
            for r in rendered
        ]
        job.zip_filename = zip_name
        job.progress = 100
        job.eta_seconds = 0
        job.status = "completed"
        job.message = f"Done! Created {len(rendered)} edited videos."
        persist()

    except InterruptedError:
        job.status = "cancelled"
        job.eta_seconds = None
        job.message = "Render cancelled."
        persist()
    except Exception as exc:
        job.status = "failed"
        job.eta_seconds = None
        job.error = str(exc)
        job.message = f"Render failed: {exc}"
        persist()
    finally:
        RUNNING.discard(job_id)
