"""Superimpose centered text (and optional icon) on videos using TikTok-style font."""
import argparse
import subprocess
import tempfile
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


def _sanitize_overlay_line(s: str) -> str:
    """Strip characters ffmpeg drawtext / the font cannot render (controls, ZWSP, BOM)."""
    if not s:
        return ""
    s = s.replace("\ufeff", "")
    for z in ("\u200b", "\u200c", "\u200d", "\u2060"):
        s = s.replace(z, "")
    s = s.replace("\t", " ")
    # Printable + normal spaces (isprintable is False for e.g. U+00A0 in some Pythons — keep common space)
    out = []
    for ch in s:
        if ch.isprintable() or ch in ("\xa0",):
            out.append(ch)
    # ASCII apostrophe (') ends drawtext=text='...' early in libavfilter; U+2019 renders the same for most fonts.
    return "".join(out).strip().replace("'", "\u2019")


def _y_exprs_for_position(position: str, n: int, font_size: int) -> list[str]:
    """Vertical stack of drawtext y expressions (one per line)."""
    if n <= 0:
        return []
    step = max(int(font_size * 1.2), 18)
    half = (n - 1) * step / 2.0
    if position == "top":
        return [f"h/4-{half:.1f}+{i}*{step}" for i in range(n)]
    if position == "bottom":
        return [f"3*h/4-{half:.1f}+{i}*{step}" for i in range(n)]
    if position == "top-left":
        return [f"20+{i}*{step}" for i in range(n)]
    if position == "top-right":
        return [f"20+{i}*{step}" for i in range(n)]
    if position == "bottom-left":
        return [f"h-40-{half:.1f}+{i}*{step}" for i in range(n)]
    if position == "bottom-right":
        return [f"h-40-{half:.1f}+{i}*{step}" for i in range(n)]
    return [f"h/2-{half:.1f}+{i}*{step}" for i in range(n)]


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
    start_percent: float = 0.0,
    end_percent: float = 1.0,
    effect: str = "none",
    reveal_lines: bool = False,
    icon_path: Path | None = None,
    icon_size_percent: float = 10.0,
    icon_offset: int = 10,
) -> None:
    """Overlay centered text on video using ffmpeg drawtext.

    If ``reveal_lines`` is True and there are multiple lines, each line's visibility
    starts at an evenly spaced time within the overlay window; earlier lines stay
    visible (staggered cumulative reveal).
    """
    fontfile = font_path or find_tiktok_font()
    if fontfile:
        font_opt = f"fontfile='{fontfile}'"
    else:
        # Fallback: DejaVu Sans (Linux) or Arial (Windows) - widely available
        font_opt = "font='DejaVu Sans'"

    # Clamp and validate timing percentages
    start_p = max(0.0, min(1.0, float(start_percent)))
    end_p = max(0.0, min(1.0, float(end_percent)))
    if not (0.0 <= start_p < end_p <= 1.0):
        raise ValueError(f"Invalid start/end percents: start={start_percent}, end={end_percent}")

    # Compute absolute times based on input duration
    duration_total = get_video_duration(input_path)
    t_start = duration_total * start_p
    t_end = duration_total * end_p
    window = max(0.0, t_end - t_start)
    flick_window = min(0.3, window / 2.0) if window > 0 else 0.0

    # One drawtext per line. Literal newlines inside a single drawtext string render as tofu boxes.
    norm = text.replace("\r\n", "\n").replace("\r", "\n")
    norm = norm.replace("\u2028", "\n").replace("\u2029", "\n")
    lines = []
    for raw_ln in norm.split("\n"):
        clean = _sanitize_overlay_line(raw_ln)
        if clean:
            lines.append(clean)
    if not lines:
        raise ValueError("No printable text to draw after sanitizing.")

    y_exprs = _y_exprs_for_position(position, len(lines), font_size)

    n_lines = len(lines)
    if reveal_lines and n_lines > 1 and window > 0:
        line_t_starts = [t_start + i * (window / n_lines) for i in range(n_lines)]
    else:
        line_t_starts = [t_start] * n_lines

    def esc(s: str) -> str:
        return s.replace("'", "\\'").replace(":", "\\:")

    if position in ("top-left", "bottom-left"):
        x_expr = "20"
    elif position in ("top-right", "bottom-right"):
        x_expr = "w-text_w-20"
    else:
        x_expr = "(w-text_w)/2"

    filters = []

    def add_drawtext(line: str, y_expr: str, t_vis: float, extra_enable: str | None = None):
        if not line:
            return
        enable_base = f"between(t,{t_vis:.3f},{t_end:.3f})"
        if extra_enable:
            enable = f"'{enable_base}*{extra_enable}'"
        else:
            enable = f"'{enable_base}'"
        filters.append(
            "drawtext=text='{}':{}:fontsize={}:fontcolor={}:borderw={}:bordercolor={}:x={}:y={}:enable={}".format(
                esc(line), font_opt, font_size, font_color, outline_width, outline_color, x_expr, y_expr, enable
            )
        )

    freq = 20.0
    if effect == "flicker-in" and flick_window > 0:
        for line, y_expr, t_vs in zip(lines, y_exprs, line_t_starts):
            flick_end = min(t_vs + flick_window, t_end)
            add_drawtext(
                line,
                y_expr,
                t_vs,
                extra_enable=f"gt(mod((t-{t_vs:.3f})*{freq:.1f},1),0.5)*between(t,{t_vs:.3f},{flick_end:.3f})",
            )
            add_drawtext(line, y_expr, t_vs, extra_enable=f"between(t,{flick_end:.3f},{t_end:.3f})")
    elif effect == "flicker-out" and flick_window > 0:
        for line, y_expr, t_vs in zip(lines, y_exprs, line_t_starts):
            add_drawtext(line, y_expr, t_vs, extra_enable=f"between(t,{t_vs:.3f},{t_end-flick_window:.3f})")
            add_drawtext(
                line,
                y_expr,
                t_vs,
                extra_enable=f"gt(mod((t-{t_end-flick_window:.3f})*{freq:.1f},1),0.5)*between(t,{t_end-flick_window:.3f},{t_end:.3f})",
            )
    elif effect == "flicker-in-out" and flick_window > 0:
        mid_end = t_end - flick_window
        for line, y_expr, t_vs in zip(lines, y_exprs, line_t_starts):
            line_mid_start = min(t_vs + flick_window, t_end)
            add_drawtext(
                line,
                y_expr,
                t_vs,
                extra_enable=f"gt(mod((t-{t_vs:.3f})*{freq:.1f},1),0.5)*between(t,{t_vs:.3f},{line_mid_start:.3f})",
            )
            add_drawtext(line, y_expr, t_vs, extra_enable=f"between(t,{line_mid_start:.3f},{mid_end:.3f})")
            add_drawtext(
                line,
                y_expr,
                t_vs,
                extra_enable=f"gt(mod((t-{mid_end:.3f})*{freq:.1f},1),0.5)*between(t,{mid_end:.3f},{t_end:.3f})",
            )
    else:
        for line, y_expr, t_vs in zip(lines, y_exprs, line_t_starts):
            add_drawtext(line, y_expr, t_vs)

    filter_chain = ",".join(filters) if filters else ""

    # First pass: apply text overlay
    if icon_path is None:
        text_target = output_path
    else:
        # Use a temporary file when we also need to add an icon
        tmp = tempfile.NamedTemporaryFile(suffix=output_path.suffix, delete=False, dir=str(output_path.parent))
        text_target = Path(tmp.name)
        tmp.close()

    cmd_text = [
        "ffmpeg",
        "-y",
        "-i", str(input_path),
        "-vf", filter_chain,
        "-c:v", "libx264",
        "-preset", "medium",
        "-crf", "16",
        "-pix_fmt", "yuv420p",
        "-c:a", "copy",
        str(text_target),
    ]
    subprocess.run(cmd_text, check=True)

    if icon_path is None:
        return

    # Second pass: overlay icon beneath text, following same timing window
    size_pct = max(1.0, float(icon_size_percent))
    icon_scale = f"iw*{size_pct}/100"

    # Place icon just below the last text line
    last_y = y_exprs[-1]
    icon_y_expr = f"({last_y})+{icon_offset}"

    icon_filter = (
        f"[1:v]scale={icon_scale}:-1[ic];"
        f"[0:v][ic]overlay=(w-overlay_w)/2:{icon_y_expr}:enable='between(t,{t_start:.3f},{t_end:.3f})'"
    )

    cmd_icon = [
        "ffmpeg",
        "-y",
        "-i", str(text_target),
        "-i", str(icon_path),
        "-filter_complex", icon_filter,
        "-c:v", "libx264",
        "-preset", "medium",
        "-crf", "16",
        "-pix_fmt", "yuv420p",
        "-c:a", "copy",
        str(output_path),
    ]
    subprocess.run(cmd_icon, check=True)

    # Clean up temporary text-only file
    if text_target != output_path and text_target.exists():
        text_target.unlink()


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
        "--reveal-lines",
        action="store_true",
        help="Show each non-empty line one after another across the overlay time window (cumulative).",
    )
    parser.add_argument(
        "--icon",
        type=Path,
        help="Optional PNG icon to draw below the text",
    )
    parser.add_argument(
        "--icon-size",
        type=float,
        default=10.0,
        help="Icon width as percentage of video width (default: 10)",
    )
    parser.add_argument(
        "--icon-offset",
        type=int,
        default=10,
        help="Vertical offset (pixels) between text and icon (default: 10)",
    )
    args = parser.parse_args()

    input_path = args.input.resolve()
    if not input_path.exists():
        print(f"Input not found: {input_path}")
        return 1

    font_path = str(args.font) if args.font and args.font.exists() else None
    icon_path = args.icon.resolve() if args.icon and args.icon.exists() else None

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
                start_percent=args.start,
                end_percent=args.end,
                effect=args.effect,
                reveal_lines=args.reveal_lines,
                icon_path=icon_path,
                icon_size_percent=args.icon_size,
                icon_offset=args.icon_offset,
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
        start_percent=args.start,
        end_percent=args.end,
        effect=args.effect,
        reveal_lines=args.reveal_lines,
        icon_path=icon_path,
        icon_size_percent=args.icon_size,
        icon_offset=args.icon_offset,
    )

    print(f"Done: {output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
