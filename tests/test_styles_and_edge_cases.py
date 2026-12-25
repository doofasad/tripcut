"""Comprehensive tests for TripCut styles, EXIF/framing edge cases, custom music, and API."""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from backend.analyzer import analyze_media_folder
from backend.main import app
from backend.renderer import assemble_video
from backend.styles import STYLES


def _make_sample_photo(
    path: Path, size: tuple[int, int], color: tuple[int, int, int], label: str
) -> None:
    img = Image.new("RGB", size, color=color)
    draw = ImageDraw.Draw(img)
    draw.rectangle([40, 40, size[0] - 40, size[1] - 40], outline=(255, 255, 255), width=4)
    draw.text((60, 60), label, fill=(255, 255, 255))
    img.save(path, "JPEG", quality=90)


def _make_sample_video(
    path: Path, size: str = "640x360", duration: float = 1.6, with_audio: bool = True
) -> None:
    cmd = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"testsrc2=size={size}:rate=30:duration={duration}",
    ]
    if with_audio:
        cmd.extend(["-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}"])
    cmd.extend(["-c:v", "libx264", "-preset", "ultrafast"])
    if with_audio:
        cmd.extend(["-c:a", "aac"])
    cmd.append(str(path))
    subprocess.run(cmd, check=True)


def _make_sample_audio(path: Path, duration: float = 5.0) -> None:
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=523.25:duration={duration}",
            "-c:a",
            "libmp3lame",
            str(path),
        ],
        check=True,
    )


def _probe_streams(path: Path) -> dict:
    res = subprocess.run(
        [
            "ffprobe",
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_streams",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(res.stdout)


@pytest.mark.parametrize("style_id", list(STYLES.keys()))
@pytest.mark.parametrize("framing", ["fit_blur", "smart_crop"])
def test_all_styles_and_framings_render_cleanly(
    tmp_path: Path, style_id: str, framing: str
) -> None:
    """Verify every editing style and framing mode renders valid MP4s with mixed portrait/landscape & silent video."""
    p_land = tmp_path / "01_land.jpg"
    p_port = tmp_path / "02_port.jpg"
    v_silent = tmp_path / "03_silent.mp4"
    _make_sample_photo(p_land, (800, 600), (40, 100, 180), "Landscape")
    _make_sample_photo(p_port, (600, 900), (180, 60, 80), "Portrait")
    _make_sample_video(v_silent, size="480x360", duration=1.5, with_audio=False)

    items = analyze_media_folder([p_land, p_port, v_silent])
    assert len(items) == 3

    from backend.analyzer import build_sequence_for_target

    style = STYLES[style_id]
    plan = build_sequence_for_target(
        items=items,
        max_clips=3,
        photo_dur=1.0,
        video_max_dur=1.5,
        min_dur=0.8,
        motions=style.photo_motions,
    )
    out_mp4 = tmp_path / f"out_{style_id}_{framing}.mp4"
    dur = assemble_video(
        clip_plans=plan,
        out_path=out_mp4,
        work_dir=tmp_path / f"work_{style_id}_{framing}",
        target_w=360,
        target_h=640,
        style=style,
        framing=framing,
        title="Test Trip",
        subtitle=style.name,
    )
    assert out_mp4.exists() and out_mp4.stat().st_size > 10_000
    assert dur > 1.5
    probe = _probe_streams(out_mp4)
    assert {s["codec_type"] for s in probe["streams"]} == {"video", "audio"}


def test_custom_music_and_error_handling(tmp_path: Path) -> None:
    """Verify custom audio track upload works and invalid job IDs return 404."""
    client = TestClient(app)
    assert client.get("/api/jobs/nonexistent").status_code == 404
    assert client.get("/api/jobs/nonexistent/files/missing.mp4").status_code == 404

    p1 = tmp_path / "photo1.jpg"
    p2 = tmp_path / "photo2.jpg"
    music = tmp_path / "track.mp3"
    _make_sample_photo(p1, (1280, 720), (20, 120, 140), "Day 1")
    _make_sample_photo(p2, (1280, 720), (140, 80, 20), "Day 2")
    _make_sample_audio(music, duration=6.0)

    job_id = client.post(
        "/api/jobs",
        json={"trip_title": "Music Test", "style_id": "cinematic", "quality": "720p"},
    ).json()["job_id"]

    files = [
        ("files", (f.name, f.read_bytes(), "application/octet-stream"))
        for f in (p1, p2, music)
    ]
    up = client.post(f"/api/jobs/{job_id}/upload", files=files)
    assert up.status_code == 200
    assert up.json()["total_files"] == 3

    client.post(
        f"/api/jobs/{job_id}/start",
        data={"trip_title": "Music Test", "style_id": "cinematic", "quality": "720p"},
    )
    job_data = {}
    for _ in range(120):
        job_data = client.get(f"/api/jobs/{job_id}").json()
        if job_data["status"] in ("completed", "failed"):
            break
        time.sleep(1.0)
    assert job_data["status"] == "completed", job_data.get("error")
    assert job_data["analyzed_photos"] == 2
    assert len(job_data["outputs"]) == 3  # reel, short, full (since < 6 items)

    # Verify poster frame URLs return valid JPEG
    for out in job_data["outputs"]:
        poster_res = client.get(out["poster_url"])
        assert poster_res.status_code == 200
        assert poster_res.headers["content-type"] == "image/jpeg"

    # Simulate server restart: clear in-memory JOBS and verify disk persistence recovers it
    from backend.pipeline import JOBS

    JOBS.clear()
    recovered = client.get(f"/api/jobs/{job_id}")
    assert recovered.status_code == 200
    assert recovered.json()["status"] == "completed"
    assert len(recovered.json()["outputs"]) == 3


def test_heic_devanagari_long_title_and_chunked_xfade(tmp_path: Path) -> None:
    """Verify HEIC decoding, Devanagari + long wrapped titles, and chunked xfade (>12 clips)."""
    import pillow_heif

    pillow_heif.register_heif_opener()

    heic_path = tmp_path / "iphone_trip.heic"
    img = Image.new("RGB", (800, 600), color=(45, 110, 165))
    img.save(heic_path, format="HEIF")

    items = analyze_media_folder([heic_path])
    assert len(items) == 1
    assert items[0].media_type == "photo"

    from backend.analyzer import ClipPlan

    # 14 clips triggers chunked xfade (>12) and draws Hindi/Devanagari long wrapped title
    plans = [ClipPlan(item=items[0], start_time=0.0, duration=0.9, motion="zoom_in") for _ in range(14)]
    out_mp4 = tmp_path / "hindi_chunked.mp4"
    dur = assemble_video(
        clip_plans=plans,
        out_path=out_mp4,
        work_dir=tmp_path / "work_hindi",
        target_w=360,
        target_h=640,
        style=STYLES["cinematic"],
        framing="fit_blur",
        title="जयपुर से उदयपुर की एक बहुत ही लंबी और शानदार रोड ट्रिप यात्रा 2026",
        subtitle="Cinematic Film · Day 1",
        draw_chapters=True,
    )
    assert out_mp4.exists() and out_mp4.stat().st_size > 15_000
    assert dur > 6.0

