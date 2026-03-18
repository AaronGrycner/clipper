"""Apply a CRT / VHS-style effect to one or more videos using ffmpeg."""
import argparse
import json
import subprocess
import sys
from pathlib import Path

VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}
DEBUG_LOG_PATH = Path("/home/aaron/Desktop/clipper 0/.cursor/debug-462835.log")


# region agent log
def _agent_log(run_id: str, hypothesis_id: str, location: str, message: str, data: dict) -> None:
    """Append a single NDJSON debug log line for this debug session."""
    try:
        payload = {
            "sessionId": "462835",
            "id": f"log_{int(__import__('time').time()*1000)}",
            "timestamp": int(__import__("time").time() * 1000),
            "location": location,
            "message": message,
            "data": data,
            "runId": run_id,
            "hypothesisId": hypothesis_id,
        }
        DEBUG_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with DEBUG_LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(json.dumps(payload) + "\n")
    except Exception:
        # Never let logging break the main flow
        pass


# endregion


def apply_crt_effect(input_path: Path, output_path: Path, strength: float = 1.0) -> None:
    """Apply a CRT-style effect using ffmpeg filters.

    The filter chain adds slight curvature, vignette, scanlines, chromatic aberration,
    and a bit of noise. Strength scales some of these parameters.
    """
    # Clamp strength to a reasonable range
    s = max(0.1, min(3.0, float(strength)))

    # Parameters scaled by strength
    vignette_strength = 0.3 * s
    noise_strength = 3 * s
    bend = 0.03 * s  # barrel distortion

    # Build filter chain:
    # - Lens / barrel distortion (barrel pin cushion)
    # - Slight blur and sharpen to mimic low-res CRT
    # - Chromatic aberration applied to the whole frame
    # - Vignette and a bit of noise
    #
    # Note: Scanline blending was removed to avoid size-mismatch issues on some ffmpeg builds.
    filter_chain = (
        f"lenscorrection=k1=-{bend:.3f}:k2=-{bend/2:.3f},"
        "gblur=sigma=0.5,unsharp=lx=3:ly=3:la=0.8,"
        "chromashift=cbh=1.5:cbv=-1.5:crh=-1.0:crv=1.0,"
        f"vignette=PI/{4/vignette_strength if vignette_strength > 0 else 4}:0,"
        f"noise=alls={int(noise_strength)}:allf=t+u"
    )

    # region agent log
    _agent_log(
        run_id="crt_effect",
        hypothesis_id="H1",
        location="add_crt_effect.py:apply_crt_effect",
        message="Constructed ffmpeg filter chain",
        data={
            "input": str(input_path),
            "output": str(output_path),
            "strength": s,
            "filter_chain": filter_chain,
        },
    )
    # endregion

    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(input_path),
        "-vf",
        filter_chain,
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "18",
        "-c:a",
        "copy",
        str(output_path),
    ]

    subprocess.run(cmd, check=True)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Apply a CRT / VHS-style effect to a video file or all videos in a folder."
    )
    parser.add_argument(
        "input",
        type=Path,
        help="Input video file or folder of videos",
    )
    parser.add_argument(
        "--strength",
        "-s",
        type=float,
        default=1.0,
        help="Effect strength (0.5–3.0, default 1.0)",
    )
    parser.add_argument(
        "--output",
        "-o",
        type=Path,
        help="Output file or folder (default: next to input with _crt suffix)",
    )
    args = parser.parse_args()

    inp = args.input.resolve()
    if not inp.exists():
        print(f"Error: input path not found: {inp}", file=sys.stderr)
        return 1

    if inp.is_file():
        videos = [inp] if inp.suffix.lower() in VIDEO_EXTENSIONS else []
    else:
        videos = [
            f for f in inp.rglob("*")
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
        out_dir = out_path or (inp.parent if inp.is_file() else inp)
        single_out = None

    if out_dir:
        out_dir.mkdir(parents=True, exist_ok=True)

    for i, video in enumerate(videos):
        if single_out is not None and len(videos) == 1:
            out_file = single_out
        else:
            out_file = out_dir / f"{video.stem}_crt{video.suffix}"
        print(f"[{i + 1}/{len(videos)}] {video.name} -> {out_file.name}")
        try:
            apply_crt_effect(video, out_file, strength=args.strength)
        except subprocess.CalledProcessError as e:
            print(f"Error processing {video}: {e}", file=sys.stderr)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

