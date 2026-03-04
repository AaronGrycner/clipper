import argparse
import os
import subprocess
import random

VIDEO_EXTENSIONS = (".mp4", ".mov", ".avi", ".mkv", ".webm")

# Subtle transformation settings
BASE_BRIGHTNESS = 0.03
CROP_PERCENT = 0.01
NOISE_STRENGTH = 3
TIME_STRETCH = 1.01


def process_video(input_path):
    directory, filename = os.path.split(input_path)
    name, ext = os.path.splitext(filename)

    temp_output = os.path.join(directory, f"{name}_processed{ext}")

    if os.path.exists(temp_output):
        print(f"Skipping (temp exists): {temp_output}")
        return

    brightness = BASE_BRIGHTNESS + random.uniform(-0.01, 0.01)

    # Crop then scale back to original size to avoid resolution loss
    vf_filter = (
        f"hflip,"
        f"eq=brightness={brightness},"
        f"crop=iw*(1-{CROP_PERCENT}):ih*(1-{CROP_PERCENT}),"
        f"scale=iw/0.99:ih/0.99:flags=lanczos,"
        f"noise=alls={NOISE_STRENGTH}:allf=t,"
        f"setpts={1/TIME_STRETCH}*PTS"
    )

    af_filter = f"atempo={TIME_STRETCH}"

    cmd = [
        "ffmpeg",
        "-y",
        "-i", input_path,
        "-vf", vf_filter,
        "-af", af_filter,
        "-c:v", "libx264",
        "-preset", "medium",
        "-threads", "0",
        "-crf", "16",
        "-c:a", "aac",
        "-b:a", "192k",
        temp_output
    ]

    print(f"Processing: {input_path}")

    result = subprocess.run(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL
    )

    if result.returncode == 0 and os.path.exists(temp_output) and os.path.getsize(temp_output) > 0:
        os.replace(temp_output, input_path)
        print(f"Replaced: {input_path}\n")
    else:
        print(f"FAILED: {input_path}\n")
        if os.path.exists(temp_output):
            os.remove(temp_output)


def main(folder: str = "."):
    for root, dirs, files in os.walk(folder):
        for file in files:
            if file.lower().endswith(VIDEO_EXTENSIONS):
                full_path = os.path.join(root, file)
                process_video(full_path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Process videos for nondetection.")
    parser.add_argument("--folder", "-f", default=".", help="Folder to process")
    args = parser.parse_args()
    main(args.folder)
