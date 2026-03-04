# Clipper Pipeline

Tools to download, curate, lightly transform, assemble, and upload vertical short‑form videos (TikTok/Reels/Shorts style).

## Scripts

- `download_clips.py` – Download clips from Pinterest search using `gallery-dl`.
- `purge_low_quality.py` – Remove low‑quality / non‑vertical source videos with `ffprobe`.
- `process_videos_for_nondetection.py` – Apply subtle transformations to reduce duplicate detection.
- `create_video.py` – Build beat‑synced 1080×1920 videos from clips and a WAV file.
- `add_text_overlay.py` – Overlay centered text using a TikTok‑style font.
- `upload_to_drive.py` – Upload finished videos to Google Drive.
- `gui.py` – Simple Tkinter GUI over the whole pipeline.

## Setup

```bash
python -m venv venv
source venv/bin/activate  # Linux/macOS
pip install -r requirements.txt
```

