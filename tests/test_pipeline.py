"""End-to-end tests for TripCut API and FFmpeg rendering pipeline."""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from backend.main import app


def _make_sample_photo(path: Path, color: tuple[int, int, int], label: str) -> None:
    img = Image.new("RGB", (1280, 720), color=color)
    draw = ImageDraw.Draw(img)
    draw.rectangle([100, 100, 1180, 620], outline=(255, 255, 255), width=6)
    draw.text((140, 150), label, fill=(255, 255, 255))
    img.save(path, "JPEG", quality=90)


def _make_sample_video(path: Path, duration: float = 2.0) -> None:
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
            f"testsrc2=size=640x360:rate=30:duration={duration}",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:duration={duration}",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-c:a",
            "aac",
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


def test_health_and_styles() -> None:
    client = TestClient(app)
    h = client.get("/api/health")
    assert h.status_code == 200
    assert h.json()["ffmpeg_available"] is True

    s = client.get("/api/styles")
    assert s.status_code == 200
    style_ids = {item["id"] for item in s.json()["styles"]}
    assert {"vlog", "cinematic", "fast_reel", "chill_diary", "adventure"}.issubset(style_ids)


def test_end_to_end_trip_render(tmp_path: Path) -> None:
    client = TestClient(app)

    # Generate 4 photos + 2 videos
    media_files: list[Path] = []
    colors = [(30, 90, 160), (180, 70, 50), (40, 130, 90), (120, 60, 150)]
    for i, col in enumerate(colors):
        p = tmp_path / f"IMG_{i+1:03d}.jpg"
        _make_sample_photo(p, col, f"Trip Photo {i+1}")
        media_files.append(p)

    for i in range(2):
        v = tmp_path / f"VID_{i+1:03d}.mp4"
        _make_sample_video(v, duration=2.0)
        media_files.append(v)

    # Create job
    create_res = client.post(
        "/api/jobs",
        json={
            "trip_title": "Test Kyoto Trip",
            "style_id": "vlog",
            "framing": "fit_blur",
            "quality": "720p",
        },
    )
    assert create_res.status_code == 200
    job_id = create_res.json()["job_id"]

    # Upload batch
    files_payload = [("files", (p.name, p.read_bytes(), "application/octet-stream")) for p in media_files]
    up_res = client.post(f"/api/jobs/{job_id}/upload", files=files_payload)
    assert up_res.status_code == 200
    assert up_res.json()["total_files"] == 6

    # Start render
    start_res = client.post(
        f"/api/jobs/{job_id}/start",
        data={
            "trip_title": "Test Kyoto Trip",
            "style_id": "vlog",
            "framing": "fit_blur",
            "quality": "720p",
        },
    )
    assert start_res.status_code == 200

    # Poll until complete
    job_data = {}
    for _ in range(180):
        status_res = client.get(f"/api/jobs/{job_id}")
        assert status_res.status_code == 200
        job_data = status_res.json()
        if job_data["status"] in ("completed", "failed"):
            break
        time.sleep(1.0)

    assert job_data.get("status") == "completed", f"Job failed: {job_data.get('error')}"
    outputs = job_data["outputs"]
    assert len(outputs) == 4  # reel, short, story_short (since 6 items), full

    categories = {o["category"] for o in outputs}
    assert categories == {"reel", "short", "full"}

    # Verify each output is downloadable and has valid video+audio streams
    for out in outputs:
        dl = client.get(out["download_url"])
        assert dl.status_code == 200
        assert len(dl.content) > 10_000
        local_out = tmp_path / out["filename"]
        local_out.write_bytes(dl.content)
        probe = _probe_streams(local_out)
        codec_types = {s["codec_type"] for s in probe["streams"]}
        assert codec_types == {"video", "audio"}
        v_stream = next(s for s in probe["streams"] if s["codec_type"] == "video")
        assert int(v_stream["width"]) == out["width"]
        assert int(v_stream["height"]) == out["height"]

    # Verify ZIP bundle
    zip_res = client.get(job_data["zip_download_url"])
    assert zip_res.status_code == 200
    assert len(zip_res.content) > 20_000
