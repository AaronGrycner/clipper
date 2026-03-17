"""Overlay a smaller video on top of a background video (e.g. picture-in-picture)."""
import argparse
import subprocess
import sys
from pathlib import Path

VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}

POSITIONS = {
    "top-left": "20:20",
    "top-right": "main_w-overlay_w-20:20",
    "bottom-left": "20:main_h-overlay_h-20",
    "bottom-right": "main_w-overlay_w-20:main_h-overlay_h-20",
    "center": "(main_w-overlay_w)/2:(main_h-overlay_h)/2",
}


def get_video_duration(path: Path) -> float:
    """Return video duration in seconds using ffprobe."""
    result = subprocess.run(
        [
            "ffprobe",
            "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=True,
    )
    return float(result.stdout.strip())


def add_video_overlay(
    background_path: Path,
    overlay_path: Path,
    output_path: Path,
    *,
    position: str = "bottom-right",
    size_percent: float = 25.0,
    loop_overlay: bool = True,
    margin: int = 20,
    start_percent: float = 0.0,
    end_percent: float = 1.0,
    effect: str = "none",
) -> None:
    """Composite overlay video on top of background video using ffmpeg.

    Args:
        background_path: Main (background) video.
        overlay_path: Small video to overlay.
        output_path: Output file path.
        position: One of top-left, top-right, bottom-left, bottom-right, center.
        size_percent: Overlay width as percentage of background width (e.g. 25 = 25%).
        loop_overlay: If True, loop the overlay video when shorter than background.
        margin: Pixel margin from edges for corner positions.
    """
    pos_expr = POSITIONS.get(position) or POSITIONS["bottom-right"]
    # Allow custom margin in expression
    if margin != 20:
        pos_expr = pos_expr.replace("20", str(margin))

    # Clamp and validate timing percentages and compute absolute times
    start_p = max(0.0, min(1.0, float(start_percent)))
    end_p = max(0.0, min(1.0, float(end_percent)))
    if not (0.0 <= start_p < end_p <= 1.0):
        raise ValueError(f"Invalid start/end percents: start={start_percent}, end={end_percent}")
    duration_total = get_video_duration(background_path)
    t_start = duration_total * start_p
    t_end = duration_total * end_p
    window = max(0.0, t_end - t_start)
    flick_window = min(0.3, window / 2.0) if window > 0 else 0.0

    # Scale overlay to size_percent of main width, keep aspect ratio. scale2ref: [overlay][ref]scale2ref=...
    scale_w = f"iw*{size_percent}/100"
    scale_ref = f"[1:v][0:v]scale2ref={scale_w}:-1[ov][ref]"

    def overlay_filter(input_label: str, out_label: str, extra_enable: str | None = None) -> str:
        enable_base = f"between(t,{t_start:.3f},{t_end:.3f})"
        if extra_enable:
            enable = f":enable='{enable_base}*{extra_enable}'"
        else:
            enable = f":enable='{enable_base}'"
        return f"{input_label}[ov]overlay={pos_expr}:shortest=1{enable}[{out_label}]"

    if effect == "flicker-in" and flick_window > 0:
        freq = 20.0
        mid = t_start + flick_window
        # Flicker during [t_start, mid], then stable until t_end
        extra = (
            f"(gt(mod((t-{t_start:.3f})*{freq:.1f},1),0.5)*between(t,{t_start:.3f},{mid:.3f})"
            f" + between(t,{mid:.3f},{t_end:.3f}))"
        )
        overlay_chain = overlay_filter("[ref]", "out", extra_enable=extra)
    elif effect == "flicker-out" and flick_window > 0:
        freq = 20.0
        mid = t_end - flick_window
        # Stable from t_start to mid, then flicker until t_end
        extra = (
            f"(between(t,{t_start:.3f},{mid:.3f})"
            f" + gt(mod((t-{mid:.3f})*{freq:.1f},1),0.5)*between(t,{mid:.3f},{t_end:.3f}))"
        )
        overlay_chain = overlay_filter("[ref]", "out", extra_enable=extra)
    elif effect == "flicker-in-out" and flick_window > 0:
        freq = 20.0
        mid_start = t_start + flick_window
        mid_end = t_end - flick_window
        # Flicker at start, stable in middle, flicker at end
        extra = (
            f"(gt(mod((t-{t_start:.3f})*{freq:.1f},1),0.5)*between(t,{t_start:.3f},{mid_start:.3f})"
            f" + between(t,{mid_start:.3f},{mid_end:.3f})"
            f" + gt(mod((t-{mid_end:.3f})*{freq:.1f},1),0.5)*between(t,{mid_end:.3f},{t_end:.3f}))"
        )
        overlay_chain = overlay_filter("[ref]", "out", extra_enable=extra)
    else:
        # No special effect: overlay visible between start and end
        overlay_chain = overlay_filter("[ref]", "out")

    filter_complex = f"{scale_ref};{overlay_chain}"

    cmd = [
        "ffmpeg",
        "-y",
        "-i", str(background_path),
    ]
    if loop_overlay:
        cmd.extend(["-stream_loop", "-1"])
    cmd.extend([
        "-i", str(overlay_path),
        "-filter_complex", filter_complex,
        "-map", "[out]",
        "-map", "0:a?",
        "-c:v", "libx264",
        "-preset", "medium",
        "-crf", "16",
        "-pix_fmt", "yuv420p",
        "-c:a", "copy",
        "-shortest",
        str(output_path),
    ])

    subprocess.run(cmd, check=True)


def main():
    parser = argparse.ArgumentParser(
        description="Overlay a smaller video on top of background video(s) (picture-in-picture)."
    )
    parser.add_argument(
        "background",
        type=Path,
        help="Background video file or folder of videos",
    )
    parser.add_argument(
        "overlay",
        type=Path,
        help="Overlay video file (the small sub-video)",
    )
    parser.add_argument(
        "--position", "-p",
        choices=list(POSITIONS),
        default="bottom-right",
        help="Position of overlay (default: bottom-right)",
    )
    parser.add_argument(
        "--size", "-s",
        type=float,
        default=25.0,
        help="Overlay width as %% of background width (default: 25)",
    )
    parser.add_argument(
        "--no-loop",
        action="store_true",
        help="Do not loop overlay when shorter than background",
    )
    parser.add_argument(
        "--margin", "-m",
        type=int,
        default=20,
        help="Pixel margin from edges (default: 20)",
    )
    parser.add_argument(
        "--start",
        type=float,
        default=0.0,
        help="Overlay start as fraction of video duration (0.0–1.0, default 0.0)",
    )
    parser.add_argument(
        "--end",
        type=float,
        default=1.0,
        help="Overlay end as fraction of video duration (0.0–1.0, default 1.0)",
    )
    parser.add_argument(
        "--effect",
        choices=["none", "flicker-in", "flicker-out", "flicker-in-out"],
        default="none",
        help="Overlay effect (default: none)",
    )
    parser.add_argument(
        "--output", "-o",
        type=Path,
        help="Output file or folder (default: next to input with _overlay suffix)",
    )
    args = parser.parse_args()

    background = args.background.resolve()
    overlay = args.overlay.resolve()

    if not background.exists():
        print(f"Error: background path not found: {background}", file=sys.stderr)
        return 1
    if not overlay.exists() or not overlay.is_file():
        print(f"Error: overlay video not found: {overlay}", file=sys.stderr)
        return 1

    if background.is_file():
        videos = [background] if background.suffix.lower() in VIDEO_EXTENSIONS else []
    else:
        videos = [
            f for f in background.rglob("*")
            if f.is_file() and f.suffix.lower() in VIDEO_EXTENSIONS
        ]

    if not videos:
        print("No video files found.", file=sys.stderr)
        return 1

    out_path = args.output.resolve() if args.output else None
    if out_path and out_path.suffix.lower() in VIDEO_EXTENSIONS:
        out_dir = out_path.parent
        single_out = out_path
    else:
        out_dir = out_path or (background.parent if background.is_file() else background)
        single_out = None

    if out_dir:
        out_dir.mkdir(parents=True, exist_ok=True)

    for i, video in enumerate(videos):
        if single_out is not None and len(videos) == 1:
            out_file = single_out
        else:
            out_file = out_dir / f"{video.stem}_overlay{video.suffix}"
        print(f"[{i + 1}/{len(videos)}] {video.name} -> {out_file.name}")
        try:
            add_video_overlay(
                video,
                overlay,
                out_file,
                position=args.position,
                size_percent=args.size,
                loop_overlay=not args.no_loop,
                margin=args.margin,
                start_percent=args.start,
                end_percent=args.end,
                effect=args.effect,
            )
        except subprocess.CalledProcessError as e:
            print(f"  Error: {e}", file=sys.stderr)
            return 1

    print(f"Done. Processed {len(videos)} video(s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
