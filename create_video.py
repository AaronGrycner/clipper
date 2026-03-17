import argparse
import subprocess
import random
import tempfile
import shutil
from pathlib import Path
import librosa

TARGET_WIDTH = 1080
TARGET_HEIGHT = 1920

AUDIO_EXTENSIONS = (".wav", ".mp3")


def get_audio_duration(audio_path):
    result = subprocess.run(
        [
            "ffprobe",
            "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(audio_path)
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=True
    )

    return float(result.stdout.strip())


def get_video_duration(video_path):
    result = subprocess.run(
        [
            "ffprobe",
            "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(video_path)
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=True
    )
    return float(result.stdout.strip())


def get_video_duration_safe(video_path):
    """Return duration in seconds or None if ffprobe fails (e.g. corrupt file)."""
    try:
        return get_video_duration(video_path)
    except (subprocess.CalledProcessError, ValueError):
        return None


def get_beat_interval(audio_path):
    y, sr = librosa.load(str(audio_path))
    tempo, _ = librosa.beat.beat_track(y=y, sr=sr)
    if tempo <= 0:
        return 2.0
    return max(60.0 / tempo, 1.5)


def build_clip(input_file, start, duration, output_file, apply_effects=False):

    filters = []

    # Base scale + crop (safe vertical formatting). Lanczos for sharper upscaling.
    filters.append(
        f"scale={TARGET_WIDTH}:{TARGET_HEIGHT}:force_original_aspect_ratio=increase:flags=lanczos"
    )
    filters.append(f"crop={TARGET_WIDTH}:{TARGET_HEIGHT}")

    # --- Optional Effects ---
    if apply_effects:

        # 🎥 Random slow motion (20% chance)
        if random.random() < 0.2:
            filters.append("setpts=1.25*PTS")

        # 🔍 Ken Burns subtle zoom (40% chance)
        if random.random() < 0.4:
            zoom_speed = random.uniform(0.0005, 0.0015)
            filters.append(
                f"zoompan=z='min(zoom+{zoom_speed},1.08)':d=1"
            )

        # ✨ Subtle brightness flicker (synced style pulse)
        brightness_strength = random.uniform(0.03, 0.06)
        filters.append(
            f"eq=brightness='sin(t*6)*{brightness_strength}'"
        )

    filter_chain = ",".join(filters)

    subprocess.run([
        "ffmpeg",
        "-y",
        "-fflags", "+genpts",
        "-i", str(input_file),
        "-ss", str(start),
        "-t", str(duration),
        "-avoid_negative_ts", "make_zero",
        "-vf", filter_chain,
        "-an",
        "-r", "30",  # Force consistent FPS
        "-c:v", "libx264",
        "-preset", "medium",
        "-crf", "16",
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        str(output_file)
    ], check=True)


def select_from_list(items, label):
    if not items:
        print(f"No {label} found.")
        return None

    print(f"\nAvailable {label}:")
    for i, item in enumerate(items):
        print(f"{i + 1}. {item.name}")

    while True:
        choice = input(f"\nSelect a {label[:-1]} by number: ").strip()
        if choice.isdigit():
            index = int(choice) - 1
            if 0 <= index < len(items):
                return items[index]
        print("Invalid selection. Try again.")


def run(selected_folder: Path, audio_files: list[Path], base_output_name: str, num_videos: int, apply_effects: bool, output_dir: Path | None = None):
    if output_dir is None:
        output_dir = Path.cwd() / "output"
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    video_files = [
        f for f in selected_folder.iterdir()
        if f.suffix.lower() in [".mp4", ".mov", ".webm", ".mkv"]
    ]

    if not video_files:
        print("No video files found in selected folder.")
        return

    if not audio_files:
        print("No audio files provided.")
        return

    print(f"\nUsing folder: {selected_folder.name}")
    multi_audio = len(audio_files) > 1
    if not multi_audio:
        print(f"Using audio: {audio_files[0].name}")
    else:
        print(f"Using {len(audio_files)} audio files (random per video).")

    for vid_num in range(1, num_videos + 1):
        # Pick audio: if multiple, pick random for this video
        selected_wav = random.choice(audio_files) if multi_audio else audio_files[0]
        audio_duration = get_audio_duration(selected_wav)
        beat_interval = get_beat_interval(selected_wav)

        print(f"\n--- Generating Video {vid_num}/{num_videos} ---")
        print(f"Using audio: {selected_wav.name}")

        temp_dir = Path(tempfile.mkdtemp())
        concat_file = temp_dir / "concat.txt"

        current_time = 0
        clip_index = 0

        # Shuffle once per video
        shuffled_clips = video_files.copy()
        random.shuffle(shuffled_clips)

        clip_pointer = 0

        while current_time < audio_duration:

            # Cycle through shuffled list before repeating
            if clip_pointer >= len(shuffled_clips):
                random.shuffle(shuffled_clips)
                clip_pointer = 0

            file = shuffled_clips[clip_pointer]
            clip_pointer += 1

            clip_duration = get_video_duration_safe(file)
            if clip_duration is None or clip_duration <= 0:
                continue  # skip corrupt or zero-length file, pick next clip

            # Calculate duration normally
            duration = min(beat_interval, audio_duration - current_time)

            # --- Snap duration to full frames ---
            FPS = 30  # force consistent output fps
            duration_frames = max(1, round(duration * FPS))  # at least 1 frame to avoid empty output
            duration = duration_frames / FPS

            if clip_duration <= duration:
                start = 0
            else:
                start = random.uniform(0, clip_duration - duration)

            out_clip = temp_dir / f"clip_{clip_index}.mp4"

            build_clip(file, start, duration, out_clip, apply_effects)

            with open(concat_file, "a") as f:
                f.write(f"file '{out_clip.as_posix()}'\n")

            current_time += duration
            clip_index += 1

        video_only = temp_dir / "video_only.mp4"

        subprocess.run([
            "ffmpeg",
            "-y",
            "-f", "concat",
            "-safe", "0",
            "-i", str(concat_file),
            "-c:v", "copy",
            str(video_only)
        ], check=True)

        output_name = output_dir / f"{base_output_name}_{vid_num}.mp4"

        subprocess.run([
            "ffmpeg",
            "-y",
            "-i", str(video_only),
            "-i", str(selected_wav),
            "-c:v", "copy",
            "-c:a", "aac",
            "-shortest",
            output_name
        ], check=True)

        shutil.rmtree(temp_dir)

        print(f"Saved: {output_name}")

    print("\nAll videos generated successfully.")


def main():
    print("=== FFmpeg Vertical Music Video Builder ===")
    parser = argparse.ArgumentParser(description="Build vertical music videos from clips.")
    parser.add_argument("--clip-folder", "-c", type=Path, help="Folder containing video clips")
    parser.add_argument("--wav", "-w", type=Path, help="WAV or MP3 audio file")
    parser.add_argument("--sound-folder", type=Path, help="Folder of WAV/MP3 files (random sound per video)")
    parser.add_argument("--output", "-o", default="final_vertical", help="Base output filename")
    parser.add_argument("--output-dir", "-d", type=Path, default=None, help="Folder to save videos (default: ./output)")
    parser.add_argument("--num", "-n", type=int, default=1, help="Number of videos to generate")
    parser.add_argument("--effects", "-e", action="store_true", help="Apply cinematic effects")
    args = parser.parse_args()

    if args.clip_folder and (args.wav or args.sound_folder):
        # CLI mode
        selected_folder = args.clip_folder.resolve()
        if not selected_folder.exists():
            print(f"Clip folder not found: {selected_folder}")
            return
        audio_files: list[Path] = []
        if args.sound_folder:
            sf = args.sound_folder.resolve()
            if not sf.exists() or not sf.is_dir():
                print(f"Sound folder not found: {sf}")
                return
            audio_files.extend(
                f for f in sf.iterdir()
                if f.is_file() and f.suffix.lower() in AUDIO_EXTENSIONS
            )
        if args.wav:
            selected_wav = args.wav.resolve()
            if not selected_wav.exists():
                print(f"Audio file not found: {selected_wav}")
                return
            audio_files.append(selected_wav)
        if not audio_files:
            print("No audio files found (WAV/MP3).")
            return
        out_dir = args.output_dir.resolve() if args.output_dir else None
        run(selected_folder, audio_files, args.output, args.num, args.effects, output_dir=out_dir)
        return

    # Interactive mode
    cwd = Path.cwd()
    output_dir = cwd / "output"
    print(f"Current directory: {cwd}")

    clip_folders = [
        d for d in cwd.iterdir()
        if d.is_dir() and d.name not in ["sounds", "output", "cookies"]
    ]
    selected_folder = select_from_list(clip_folders, "clip folders")
    if not selected_folder:
        return

    sounds_dir = cwd / "sounds"
    if not sounds_dir.exists():
        print("No 'sounds' directory found in current folder.")
        return
    audio_files = [f for f in sounds_dir.iterdir() if f.is_file() and f.suffix.lower() in AUDIO_EXTENSIONS]
    selected_wav = select_from_list(audio_files, "audio files (WAV/MP3)")
    if not selected_wav:
        return

    base_output_name = input("Enter base output filename (default final_vertical): ").strip() or "final_vertical"
    num_videos_input = input("How many videos would you like to generate? ").strip()
    if not num_videos_input.isdigit() or int(num_videos_input) <= 0:
        print("Invalid number.")
        return
    num_videos = int(num_videos_input)
    apply_effects_input = input("Apply cinematic effects? (y/n): ").strip().lower()
    apply_effects = apply_effects_input == "y"

    run(selected_folder, [selected_wav], base_output_name, num_videos, apply_effects)


if __name__ == "__main__":
    main()
