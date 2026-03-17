"""Superimpose centered text on videos using TikTok-style font."""
import argparse
import subprocess
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
FONTS_DIR = PROJECT_ROOT / "fonts"

# TikTok Sans from Google Fonts - put TikTokSans-Regular.ttf in fonts/
TIKTOK_FONT_NAMES = [
    "TikTokSans-Regular.ttf",
    "TikTokSans-Regular.otf",
    "TikTokSans-Medium.ttf",
    "TikTokSans-SemiBold.ttf",
]


def find_tiktok_font() -> str | None:
    """Find TikTok Sans font file, or None for fontconfig fallback."""
    if not FONTS_DIR.exists():
        return None
    for name in TIKTOK_FONT_NAMES:
        path = FONTS_DIR / name
        if path.exists():
            return str(path)
    return None


def add_text_overlay(
    input_path: Path,
    output_path: Path,
    text: str,
    *,
    font_size: int = 22,
    font_color: str = "white",
    outline_color: str = "black",
    outline_width: int = 2,
    font_path: str | None = None,
    position: str = "center",
) -> None:
    """Overlay centered text on video using ffmpeg drawtext."""
    fontfile = font_path or find_tiktok_font()
    if fontfile:
        font_opt = f"fontfile='{fontfile}'"
    else:
        # Fallback: DejaVu Sans (Linux) or Arial (Windows) - widely available
        font_opt = "font='DejaVu Sans'"

    # Normalize newlines and split into at most two lines
    norm = text.replace("\r\n", "\n").replace("\r", "\n")
    parts = norm.split("\n", 1)
    line1 = parts[0].strip()
    line2 = parts[1].strip() if len(parts) > 1 else ""

    def esc(s: str) -> str:
        return s.replace("'", "\\'").replace(":", "\\:")

    # Map logical positions to drawtext x,y expressions (for first line)
    if position == "top":
        y1, y2 = "h/4-20", "h/4+20"
    elif position == "bottom":
        y1, y2 = "3*h/4-20", "3*h/4+20"
    elif position == "top-left":
        y1, y2 = "20", "60"
    elif position == "top-right":
        y1, y2 = "20", "60"
    elif position == "bottom-left":
        y1, y2 = "h-80", "h-40"
    elif position == "bottom-right":
        y1, y2 = "h-80", "h-40"
    else:  # center (default)
        y1, y2 = "h/2-20", "h/2+20"

    if position in ("top-left", "bottom-left"):
        x_expr = "20"
    elif position in ("top-right", "bottom-right"):
        x_expr = "w-text_w-20"
    else:
        x_expr = "(w-text_w)/2"

    filters = []
    if line1:
        filters.append(
            "drawtext=text='{}':{}:fontsize={}:fontcolor={}:borderw={}:bordercolor={}:x={}:y={}".format(
                esc(line1), font_opt, font_size, font_color, outline_width, outline_color, x_expr, y1
            )
        )
    if line2:
        filters.append(
            "drawtext=text='{}':{}:fontsize={}:fontcolor={}:borderw={}:bordercolor={}:x={}:y={}".format(
                esc(line2), font_opt, font_size, font_color, outline_width, outline_color, x_expr, y2
            )
        )

    filter_chain = ",".join(filters) if filters else ""

    cmd = [
        "ffmpeg",
        "-y",
        "-i", str(input_path),
        "-vf", filter_chain,
        "-c:v", "libx264",
        "-preset", "medium",
        "-crf", "16",
        "-pix_fmt", "yuv420p",
        "-c:a", "copy",
        str(output_path),
    ]

    subprocess.run(cmd, check=True)


VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm"}


def main():
    parser = argparse.ArgumentParser(
        description="Add centered text overlay to videos (TikTok-style font)."
    )
    parser.add_argument("input", type=Path, help="Input video file or folder")
    parser.add_argument("--output", "-o", type=Path, help="Output path (file or folder for batch)")
    parser.add_argument("--text", "-t", required=True, help="Text to overlay")
    parser.add_argument("--font-size", type=int, default=72, help="Font size (default: 72)")
    parser.add_argument("--font-color", default="white", help="Text color (default: white)")
    parser.add_argument("--outline", type=int, default=2, help="Outline width for readability (default: 2)")
    parser.add_argument("--font", type=Path, help="Path to .ttf font file (overrides auto-detect)")
    parser.add_argument(
        "--position",
        choices=["center", "top", "bottom", "top-left", "top-right", "bottom-left", "bottom-right"],
        default="center",
        help="Where to place text on screen (default: center)",
    )
    parser.add_argument("--batch", "-b", action="store_true", help="Process all videos in input folder")
    args = parser.parse_args()

    input_path = args.input.resolve()
    if not input_path.exists():
        print(f"Input not found: {input_path}")
        return 1

    font_path = str(args.font) if args.font and args.font.exists() else None

    # If input is a folder, always process all videos inside (batch mode)
    if input_path.is_dir():
        videos = [f for f in input_path.rglob("*") if f.is_file() and f.suffix.lower() in VIDEO_EXTENSIONS]
        if not videos:
            print(f"No video files in {input_path}")
            return 1
        out_dir = args.output.resolve() if args.output else input_path
        if args.output and args.output.suffix:
            out_dir = args.output.parent
        out_dir.mkdir(parents=True, exist_ok=True)
        for i, v in enumerate(videos):
            out = out_dir / f"{v.stem}_text{v.suffix}"
            print(f"[{i+1}/{len(videos)}] {v.name} -> {out.name}")
            add_text_overlay(
                v,
                out,
                args.text,
                font_size=args.font_size,
                font_color=args.font_color,
                outline_width=args.outline,
                font_path=font_path,
                position=args.position,
            )
        print(f"Done. Processed {len(videos)} videos.")
        return 0

    output_path = args.output
    if output_path is None:
        stem = input_path.stem
        output_path = input_path.parent / f"{stem}_text{input_path.suffix}"
    output_path = output_path.resolve()
    # If --output is a directory, write the file inside it
    if output_path.is_dir():
        output_path = output_path / f"{input_path.stem}_text{input_path.suffix}"

    print(f"Adding text to {input_path}")
    print(f"Output: {output_path}")

    add_text_overlay(
        input_path,
        output_path,
        args.text,
        font_size=args.font_size,
        font_color=args.font_color,
        outline_width=args.outline,
        font_path=font_path,
        position=args.position,
    )

    print(f"Done: {output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
