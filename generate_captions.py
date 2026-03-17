"""Generate unique captions per video via OpenAI and overlay them."""
import argparse
import os
import sys
import time
from pathlib import Path

# Add project root for imports
PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))

from add_text_overlay import add_text_overlay, VIDEO_EXTENSIONS

try:
    from openai import OpenAI
except ImportError:
    print("Install openai: pip install openai", file=sys.stderr)
    sys.exit(1)


DEFAULT_PROMPT = (
    "Generate a single short, catchy caption for a TikTok-style vertical video. "
    "Reply with only the caption text, no quotes or explanation. "
    "Video filename: {filename}"
)

HOOK_PROMPT = """Generate ONE emotional TikTok hook.

STRICT RULES:
- Exactly two lines.
- Each line must be 3 to 6 words.
- Melancholy tone.
- First line sets up the second.
- Second line reveals a twist or realization.
- Write it like viral TikTok on-screen text.
- Avoid clichés.
- No emojis.
- No quotes.
- No hashtags.
- No extra text.

Vibe: {vibe}"""


def get_caption(client: OpenAI, user_prompt: str, video_path: Path, model: str) -> str:
    """Call OpenAI to get one caption for the video. Uses Responses API for gpt-5-mini, Chat Completions otherwise."""
    filename = video_path.name
    user_content = user_prompt + "\n\nVideo (for variety): " + filename
    raw = ""

    use_responses_api = "gpt-5-mini" in model.lower()

    system_instruction = (
        "You output exactly ONE caption, even if the prompt asks for more than one. "
        "You never list multiple options. "
        "Do not add extra blank lines, numbering, bullets, labels, or any other text."
    )

    if use_responses_api:
        # GPT-5-mini: use Responses API with reasoning effort (required for this model).
        # Use enough max_output_tokens for reasoning + two-line caption (100 was truncating before caption).
        resp = client.responses.create(
            model=model,
            input=[
                {"role": "system", "content": system_instruction},
                {"role": "user", "content": user_content},
            ],
            max_output_tokens=512,
            reasoning={"effort": "low"},  # low = fast, economical for short captions
        )
        # If response is incomplete (e.g. hit limit or still generating), poll until completed so we get output_text.
        deadline = time.monotonic() + 60
        while getattr(resp, "status", None) == "incomplete" and time.monotonic() < deadline:
            resp = client.responses.retrieve(resp.id)
            time.sleep(0.5)
        raw = (getattr(resp, "output_text", None) or "").strip()
        # Fallback: some SDKs expose output via output_items
        if not raw and getattr(resp, "output", None):
            for item in resp.output:
                if getattr(item, "content", None):
                    for block in item.content:
                        if getattr(block, "text", None):
                            raw = (raw + " " + block.text).strip()
    else:
        # gpt-4o-mini and others: Chat Completions API
        resp = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": system_instruction},
                {"role": "user", "content": user_content},
            ],
            max_completion_tokens=100,
        )
        raw = (resp.choices[0].message.content or "").strip().strip('"\'')
    print(f"[OpenAI raw] {video_path.name}: {raw!r}")

    text = raw
    if text:
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        text = text.replace("\u2028", "\n").replace("\u2029", "\n")
        text = text.replace("\u00a0", " ")

        # If no newline exists, split on sentence punctuation
        if "\n" not in text:
            for sep in [". ", "? ", "! "]:
                if sep in text:
                    first, rest = text.split(sep, 1)
                    text = first + sep.strip() + "\n" + rest
                    break

        # Now remove all periods
        text = text.replace(".", "")

    if not text or not text.strip():
        return ""

    return text.strip()


def main():
    parser = argparse.ArgumentParser(
        description="Generate a unique caption per video with OpenAI and overlay it."
    )
    parser.add_argument("input", type=Path, help="Video file or folder of videos")
    parser.add_argument("--vibe", "-v", default="",
                        help="Vibe for the two-line hook (e.g. 'late night in the city', 'lost love'). Used in the fixed hook prompt.")
    parser.add_argument("--prompt", "-p", default=None,
                        help="Override: custom prompt template with {vibe} and optional {filename}. If not set, uses the built-in two-line hook prompt.")
    parser.add_argument("--api-key", "-k", default=os.environ.get("OPENAI_API_KEY"),
                        help="OpenAI API key (or set OPENAI_API_KEY)")
    parser.add_argument("--output", "-o", type=Path,
                        help="Output file or folder (default: next to each input with _text suffix)")
    parser.add_argument("--model", "-m", default="gpt-5-mini",
                        help="OpenAI model (default: gpt-5-mini)")
    parser.add_argument("--font-size", type=int, default=22, help="Overlay font size")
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
        "--position",
        choices=["center", "top", "bottom", "top-left", "top-right", "bottom-left", "bottom-right"],
        default="center",
        help="Text position on screen (default: center)",
    )
    parser.add_argument(
        "--icon",
        type=Path,
        help="Optional PNG icon to draw below the caption",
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

    if not args.api_key:
        print("Error: Set OPENAI_API_KEY or pass --api-key", file=sys.stderr)
        return 1

    # Avoid UnicodeEncodeError in request headers if key has non-ASCII (e.g. invisible chars)
    api_key = (args.api_key or "").encode("ascii", "ignore").decode("ascii")
    if api_key != (args.api_key or ""):
        print("Warning: API key contained non-ASCII characters; they were removed. If requests fail, re-paste the key.", file=sys.stderr)

    input_path = args.input.resolve()
    if not input_path.exists():
        print(f"Input not found: {input_path}", file=sys.stderr)
        return 1

    client = OpenAI(api_key=api_key)

    if args.prompt:
        prompt_text = args.prompt.format(vibe=args.vibe or "")
    else:
        prompt_text = HOOK_PROMPT.format(vibe=args.vibe or "melancholy")

    if input_path.is_file():
        videos = [input_path] if input_path.suffix.lower() in VIDEO_EXTENSIONS else []
    else:
        videos = [f for f in input_path.rglob("*") if f.is_file() and f.suffix.lower() in VIDEO_EXTENSIONS]

    if not videos:
        print("No video files found.", file=sys.stderr)
        return 1

    out_dir = args.output.resolve() if args.output else (input_path.parent if input_path.is_file() else input_path)
    if args.output and args.output.suffix:
        out_dir = args.output.parent
    out_dir.mkdir(parents=True, exist_ok=True)

    icon_path = args.icon.resolve() if args.icon and args.icon.exists() else None

    for i, video in enumerate(videos):
        caption = get_caption(client, prompt_text, video, args.model)
        if not caption or not caption.strip():
            print(f"[{i+1}/{len(videos)}] {video.name} -> (empty caption, skipping overlay)", file=sys.stderr)
            continue
        out_file = out_dir / f"{video.stem}_text{video.suffix}"
        print(f"[{i+1}/{len(videos)}] {video.name} -> \"{caption}\" -> {out_file.name}")
        try:
            add_text_overlay(
                video,
                out_file,
                caption,
                font_size=args.font_size,
                position=args.position,
                start_percent=args.start,
                end_percent=args.end,
                effect=args.effect,
                icon_path=icon_path,
                icon_size_percent=args.icon_size,
                icon_offset=args.icon_offset,
            )
        except Exception as e:
            print(f"  Error: {e}", file=sys.stderr)

    print(f"Done. Processed {len(videos)} videos.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
