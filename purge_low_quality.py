import argparse
import subprocess
import json
from pathlib import Path

# ===== CONFIG =====
ROOT_FOLDER = Path(".")
MIN_WIDTH = 1080
MIN_HEIGHT = 1920
MIN_FPS = 24
MIN_BITRATE = 2_000_000  # 2 Mbps

VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".avi", ".webm"}


def get_video_info(video_path):
    cmd = [
        "ffprobe",
        "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "stream=width,height,r_frame_rate,bit_rate",
        "-of", "json",
        str(video_path)
    ]

    result = subprocess.run(cmd, capture_output=True, text=True)

    if result.returncode != 0:
        return None

    try:
        data = json.loads(result.stdout)
        stream = data["streams"][0]

        width = int(stream.get("width", 0))
        height = int(stream.get("height", 0))

        fps_raw = stream.get("r_frame_rate", "0/1")
        num, den = map(int, fps_raw.split("/"))
        fps = num / den if den != 0 else 0

        bitrate = int(stream.get("bit_rate", 0)) if stream.get("bit_rate") else 0

        return width, height, fps, bitrate

    except Exception:
        return None


def is_vertical_916(width, height):
    if height <= width:
        return False
    ratio = height / width
    return abs(ratio - (16 / 9)) < 0.2


def should_delete(info):
    if not info:
        return True, "Unreadable/corrupt"

    width, height, fps, bitrate = info

    if width < MIN_WIDTH or height < MIN_HEIGHT:
        return True, "Resolution too low"

    if fps < MIN_FPS:
        return True, "FPS too low"

    if bitrate < MIN_BITRATE:
        return True, "Bitrate too low"

    if not is_vertical_916(width, height):
        return True, "Not vertical 9:16"

    return False, ""


def purge_low_quality(root_folder: Path):
    deleted_count = 0

    for video in root_folder.rglob("*"):
        if not video.is_file():
            continue

        if video.suffix.lower() not in VIDEO_EXTENSIONS:
            continue

        print(f"Checking: {video}")

        info = get_video_info(video)
        delete, reason = should_delete(info)

        if delete:
            print(f"DELETING: {video} | Reason: {reason}")
            video.unlink(missing_ok=True)
            deleted_count += 1

    print(f"\nDone. Deleted {deleted_count} low-quality videos.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Delete low-quality videos from a folder.")
    parser.add_argument("--folder", "-f", type=Path, default=ROOT_FOLDER, help="Folder to scan")
    args = parser.parse_args()
    purge_low_quality(args.folder.resolve())
