"""End-to-end TripCut job orchestration: analyze, sequence, render pack, and zip."""

from __future__ import annotations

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
from .renderer import RenderOutput, assemble_video
from .styles import STYLES


@dataclass
class JobState:
    job_id: str
    trip_title: str
    style_id: str
    framing: str
    quality: str
    status: str = "queued"  # queued, analyzing, rendering, completed, failed
    progress: int = 0
    message: str = "Waiting to start..."
    total_files: int = 0
    analyzed_photos: int = 0
    analyzed_videos: int = 0
    outputs: List[dict] = field(default_factory=list)
    zip_filename: Optional[str] = None
    error: Optional[str] = None


JOBS: Dict[str, JobState] = {}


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
    style = STYLES.get(style_id, STYLES["vlog"])

    # Resolution dimensions
    if quality == "720p":
        vert_w, vert_h = 720, 1280
        land_w, land_h = 1280, 720
    else:
        vert_w, vert_h = 1080, 1920
        land_w, land_h = 1920, 1080

    work_dir = output_dir / "_work"
    work_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    try:
        job.status = "analyzing"
        job.progress = 8
        job.message = "Inspecting photos & videos (EXIF dates, resolution, highlights)..."

        all_files = [p for p in sorted(upload_dir.iterdir()) if p.is_file()]
        music_files = [p for p in all_files if p.suffix.lower() in AUDIO_EXTENSIONS]
        music_path = music_files[0] if music_files else None

        items: List[MediaItem] = analyze_media_folder(all_files)
        if not items:
            raise ValueError("No valid photos or videos were found in your upload.")

        job.analyzed_photos = sum(1 for m in items if m.media_type == "photo")
        job.analyzed_videos = sum(1 for m in items if m.media_type == "video")
        job.progress = 20
        job.message = (
            f"Analyzed {job.analyzed_photos} photos & {job.analyzed_videos} videos. "
            f"Curating {style.name} edits..."
        )
        job.status = "rendering"

        rendered: List[RenderOutput] = []

        def update_msg(msg: str) -> None:
            job.message = msg

        # 1. Instagram Reel (9:16) - Top curated highlights (~25-35s)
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
        reel_path = output_dir / "01_instagram_reel_9x16.mp4"
        job.progress = 30
        reel_dur = assemble_video(
            clip_plans=reel_plan,
            out_path=reel_path,
            work_dir=work_dir,
            target_w=vert_w,
            target_h=vert_h,
            style=style,
            framing=framing,
            title=trip_title,
            subtitle=f"{style.name} · Highlight Reel",
            music_path=music_path,
            progress_cb=update_msg,
        )
        rendered.append(
            RenderOutput(
                id="reel_1",
                title="Highlight Reel",
                category="reel",
                platform_label="Instagram Reels (9:16)",
                aspect_ratio="9:16",
                width=vert_w,
                height=vert_h,
                duration=reel_dur,
                filename=reel_path.name,
                file_path=reel_path,
                file_size_bytes=reel_path.stat().st_size,
                clip_count=len(reel_plan),
            )
        )

        # 2. YouTube Short / TikTok Rapid Montage (9:16) - Fast punchy cuts (~18-24s)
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
        short_path = output_dir / "02_youtube_short_tiktok_9x16.mp4"
        job.progress = 52
        short_dur = assemble_video(
            clip_plans=short_plan,
            out_path=short_path,
            work_dir=work_dir,
            target_w=vert_w,
            target_h=vert_h,
            style=style,
            framing=framing,
            title=trip_title,
            subtitle="Quick Montage · Shorts & TikTok",
            music_path=music_path,
            progress_cb=update_msg,
        )
        rendered.append(
            RenderOutput(
                id="short_1",
                title="Rapid Montage Short",
                category="short",
                platform_label="YouTube Shorts / TikTok (9:16)",
                aspect_ratio="9:16",
                width=vert_w,
                height=vert_h,
                duration=short_dur,
                filename=short_path.name,
                file_path=short_path,
                file_size_bytes=short_path.stat().st_size,
                clip_count=len(short_plan),
            )
        )

        # 3. Extra Story Short (9:16) if enough media (>= 6 items)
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
            story_path = output_dir / "03_story_short_part2_9x16.mp4"
            job.progress = 68
            story_dur = assemble_video(
                clip_plans=story_plan,
                out_path=story_path,
                work_dir=work_dir,
                target_w=vert_w,
                target_h=vert_h,
                style=style,
                framing=framing,
                title=f"{trip_title} · Part II",
                subtitle="Best Moments · Vertical Story",
                music_path=music_path,
                progress_cb=update_msg,
            )
            rendered.append(
                RenderOutput(
                    id="short_2",
                    title="Trip Story Short (Part II)",
                    category="short",
                    platform_label="Reels / Shorts / TikTok (9:16)",
                    aspect_ratio="9:16",
                    width=vert_w,
                    height=vert_h,
                    duration=story_dur,
                    filename=story_path.name,
                    file_path=story_path,
                    file_size_bytes=story_path.stat().st_size,
                    clip_count=len(story_plan),
                )
            )

        # 4. Full-Size Trip Film (16:9) - Chronological full journey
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
        full_path = output_dir / "04_full_trip_film_16x9.mp4"
        job.progress = 80
        full_dur = assemble_video(
            clip_plans=full_plan,
            out_path=full_path,
            work_dir=work_dir,
            target_w=land_w,
            target_h=land_h,
            style=style,
            framing=framing,
            title=trip_title,
            subtitle=f"{style.name} · Full Travel Film",
            music_path=music_path,
            progress_cb=update_msg,
        )
        rendered.append(
            RenderOutput(
                id="full_1",
                title="Full-Size Trip Film",
                category="full",
                platform_label="YouTube / Full HD (16:9)",
                aspect_ratio="16:9",
                width=land_w,
                height=land_h,
                duration=full_dur,
                filename=full_path.name,
                file_path=full_path,
                file_size_bytes=full_path.stat().st_size,
                clip_count=len(full_plan),
            )
        )

        # 5. Bundle all rendered videos into a single ZIP archive
        job.progress = 95
        job.message = "Packaging all videos into download bundle..."
        zip_name = "tripcut_export_pack.zip"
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
            }
            for r in rendered
        ]
        job.zip_filename = zip_name
        job.progress = 100
        job.status = "completed"
        job.message = f"Done! Created {len(rendered)} edited videos ready for social upload."

    except Exception as exc:
        job.status = "failed"
        job.error = str(exc)
        job.message = f"Render failed: {exc}"
