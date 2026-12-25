# TripCut Studio

Turn **hundreds of trip photos and videos** into edited **Instagram Reels (9:16)**, **YouTube Shorts / TikToks (9:16)**, and a **Full-Size Travel Film (16:9)** — automatically, in one click.

## Why TripCut?

After a trip, you come home with 100s of unedited phone clips, camera photos, and drone shots — and zero time to scrub timelines. Most open-source clippers only slice talking-head podcasts using speech transcripts. **TripCut** is built specifically for mixed travel media:

- **Batch & Folder Upload:** Drag-and-drop hundreds of photos (`.jpg`, `.png`, `.webp`) and videos (`.mp4`, `.mov`, `.mkv`, `.webm`), or select an entire trip folder at once. Uploads stream in reliable batches.
- **Smart Curation & Chronological Sequencing:** Extracts EXIF `DateTimeOriginal` and video `creation_time` metadata, scores clips by resolution/vibrancy/duration, and sequences your story chronologically.
- **5 Distinct Editing Styles:**
  - **Travel Vlog** — Bright, energetic cuts, ambient audio preserved under music, lower-third titles.
  - **Cinematic Film** — Moody teal-orange grade, sweeping pacing, smooth cross-dissolves, centered editorial titles.
  - **Fast-Paced Reel** — Punchy 0.8s–2.0s cuts, vibrant saturation, dynamic zoom motion for TikTok & Reels.
  - **Chill Diary** — Warm nostalgic lo-fi tones with gentle dissolves.
  - **Adventure & Action** — Crisp, high-contrast outdoor look with brisk rhythmic wipes.
- **Complete Social Export Pack:** Generates multiple vertical `9:16` Reels/Shorts + a `16:9` Full-Size Trip Film + a one-click `Download All (.zip)` bundle.
- **Smart Aspect-Ratio Handling:** Choose **Blur Backdrop** (never crops out wide scenery in vertical 9:16) or **Smart Crop** (full-bleed vertical fill).
- **Built-in Soundtrack Generator:** Upload your own MP3/WAV, or let TripCut synthesize a royalty-free mood-matched backing track automatically.

---

## Quick Start

### Prerequisites
- **Python 3.11+**
- **FFmpeg** (`sudo apt install ffmpeg` on Ubuntu/Debian, `brew install ffmpeg` on macOS)

### Run Locally

```bash
git clone https://github.com/doofasad/tripcut.git
cd tripcut

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

uvicorn backend.main:app --host 0.0.0.0 --port 8000
```

Open **http://localhost:8000** in your browser.

### Run with Docker

```bash
docker build -t tripcut .
docker run -p 8000:8000 tripcut
```

---

## Project Structure

```text
tripcut/
├── backend/
│   ├── main.py        # FastAPI server, batch upload & streaming endpoints
│   ├── pipeline.py    # Job orchestration & ZIP export packaging
│   ├── analyzer.py    # EXIF / ffprobe metadata, scoring & clip sequencing
│   ├── renderer.py    # FFmpeg + Pillow rendering engine (Ken Burns, xfade, audio mix)
│   └── styles.py      # Editing style presets (Vlog, Cinematic, Fast Reel, Chill, Adventure)
├── static/
│   └── index.html     # Dark-mode creator studio web UI
├── tests/
│   └── test_pipeline.py
├── Dockerfile
├── requirements.txt
└── pyproject.toml
```

## Running Tests

```bash
pytest -v
```

## Auto reels (new, on branch `feat/auto-reel-editor`)

`autoedit/` is a second entry point: hand it a folder of talking clips and it
returns a set of finished 1080x1920 reels, cut on speech, captioned, scored and
self-checked. It does not touch the web studio above.

```bash
pip install faster-whisper
python -m autoedit.cli --input ./raw --out ./reels --reels 3
```

See [autoedit/README.md](autoedit/README.md) for what it cuts and what it does
not do yet.
