"""FastAPI server for TripCut — Automated Trip Video & Reel Studio."""

from __future__ import annotations

import shutil
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import List

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .pipeline import (
    JOBS,

    JobState,
    is_running,
    load_job_state,
    reconcile_jobs,
    run_tripcut_job,
    save_job_state,
)
from .styles import STYLES, list_styles_payload

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
UPLOADS_ROOT = DATA_DIR / "uploads"
OUTPUTS_ROOT = DATA_DIR / "outputs"
STATIC_DIR = BASE_DIR / "static"

UPLOADS_ROOT.mkdir(parents=True, exist_ok=True)
OUTPUTS_ROOT.mkdir(parents=True, exist_ok=True)

EXECUTOR = ThreadPoolExecutor(max_workers=2)

# A restart leaves jobs persisted mid-run with no worker: make them retryable.
RECONCILED_JOBS = reconcile_jobs(OUTPUTS_ROOT)

app = FastAPI(
    title="TripCut Studio API",
    description="Turn hundreds of trip photos & videos into stylized Reels, Shorts, and Full Films.",
    version="1.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class CreateJobRequest(BaseModel):
    trip_title: str = "My Recent Trip"
    style_id: str = "vlog"
    framing: str = "fit_blur"
    quality: str = "1080p"


@app.get("/api/health")
def health() -> dict:
    return {
        "status": "ok",
        "ffmpeg_available": shutil.which("ffmpeg") is not None,
    }


@app.get("/api/styles")
def get_styles() -> dict:
    return {"styles": list_styles_payload()}


@app.post("/api/jobs")
def create_job(req: CreateJobRequest) -> dict:
    job_id = uuid.uuid4().hex[:12]
    style_id = req.style_id if req.style_id in STYLES else "vlog"
    job = JobState(
        job_id=job_id,
        trip_title=req.trip_title.strip() or "My Recent Trip",
        style_id=style_id,
        framing=req.framing if req.framing in ("fit_blur", "smart_crop") else "fit_blur",
        quality=req.quality if req.quality in ("1080p", "720p") else "1080p",
    )
    JOBS[job_id] = job
    (UPLOADS_ROOT / job_id).mkdir(parents=True, exist_ok=True)
    out_dir = OUTPUTS_ROOT / job_id
    out_dir.mkdir(parents=True, exist_ok=True)
    save_job_state(job, out_dir)
    return {"job_id": job_id, "job": job.__dict__}


@app.post("/api/jobs/{job_id}/upload")
async def upload_media_batch(job_id: str, files: List[UploadFile] = File(...)) -> dict:
    job = load_job_state(job_id, OUTPUTS_ROOT)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    job_upload_dir = UPLOADS_ROOT / job_id
    job_upload_dir.mkdir(parents=True, exist_ok=True)

    saved_count = 0
    for uf in files:
        if not uf.filename:
            continue
        safe_name = Path(uf.filename).name
        dest = job_upload_dir / safe_name
        if dest.exists():
            stem = dest.stem
            suffix = dest.suffix
            dest = job_upload_dir / f"{stem}_{uuid.uuid4().hex[:6]}{suffix}"

        with dest.open("wb") as out_f:
            while chunk := await uf.read(1024 * 1024):
                out_f.write(chunk)
        saved_count += 1

    job.total_files += saved_count
    save_job_state(job, OUTPUTS_ROOT / job_id)
    return {"job_id": job_id, "uploaded_in_batch": saved_count, "total_files": job.total_files}


@app.post("/api/jobs/{job_id}/start")
def start_job(
    job_id: str,
    trip_title: str = Form("My Recent Trip"),
    style_id: str = Form("vlog"),
    framing: str = Form("fit_blur"),
    quality: str = Form("1080p"),
) -> dict:
    job = load_job_state(job_id, OUTPUTS_ROOT)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if is_running(job_id) or job.status in ("analyzing", "rendering"):
        raise HTTPException(status_code=409, detail="Job is already running")

    job.trip_title = trip_title.strip() or job.trip_title
    job.style_id = style_id if style_id in STYLES else job.style_id
    job.framing = framing if framing in ("fit_blur", "smart_crop") else job.framing
    job.quality = quality if quality in ("1080p", "720p") else job.quality
    job.status = "queued"
    job.progress = 2
    job.cancel_requested = False
    job.message = "Queued for processing..."
    save_job_state(job, OUTPUTS_ROOT / job_id)

    EXECUTOR.submit(
        run_tripcut_job,
        job_id,
        UPLOADS_ROOT / job_id,
        OUTPUTS_ROOT / job_id,
        job.trip_title,
        job.style_id,
        job.framing,
        job.quality,
    )
    return {"job_id": job_id, "status": job.status}


@app.post("/api/jobs/{job_id}/cancel")
def cancel_job(job_id: str) -> dict:
    job = load_job_state(job_id, OUTPUTS_ROOT)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    job.cancel_requested = True
    if not is_running(job_id):
        # Nothing is left to read the flag (queued behind another job, or orphaned
        # by a restart), so cancel has to resolve here instead of never.
        job.status = "cancelled"
        job.message = "Render cancelled."
        job.eta_seconds = None
    else:
        job.message = "Cancelling after current clip..."
    save_job_state(job, OUTPUTS_ROOT / job_id)
    return {"job_id": job_id, "cancel_requested": True, "status": job.status}


@app.get("/api/jobs/{job_id}")
def get_job_status(job_id: str) -> dict:
    job = load_job_state(job_id, OUTPUTS_ROOT)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    payload = dict(job.__dict__)
    if job.zip_filename:
        payload["zip_download_url"] = f"/api/jobs/{job_id}/files/{job.zip_filename}"
    return payload


@app.get("/api/jobs/{job_id}/files/{filename}")
def download_output_file(job_id: str, filename: str) -> FileResponse:
    safe_name = Path(filename).name
    target = OUTPUTS_ROOT / job_id / safe_name
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    if safe_name.endswith(".zip"):
        media_type = "application/zip"
    elif safe_name.endswith(".jpg") or safe_name.endswith(".jpeg"):
        media_type = "image/jpeg"
    else:
        media_type = "video/mp4"
    return FileResponse(path=target, media_type=media_type, filename=safe_name)


if STATIC_DIR.exists():
    app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")
