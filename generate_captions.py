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


ONE_LINER_PROMPT = """Generate ONE emotional TikTok-style on-screen hook.

STRICT RULES:
- Return EXACTLY one line of text.
- No newline characters.
- 5 to 10 words.
- Emotional/melancholy tone.
- Avoid clichés.
- No emojis.
- No quotes.
- No hashtags.
- No extra commentary or labels.

Emotion/vibe: {vibe}"""


def wrap_one_liner_to_two_lines(text: str, *, font_size: int) -> str:
    """
    Insert a single newline to wrap long captions into up to two lines.

    We keep the model output logically one-liner, but allow this display wrap
    so long sentences don't overflow horizontally.
    """
    words = text.split(" ")
    if len(words) <= 1:
        return text

    # Character budget per line (heuristic).
    # We intentionally use a LOWER budget than “edge overflow” so wrapping happens
    # earlier for a cleaner TikTok-like look.
    # For font_size=30 -> ~40 chars/line (vs ~55 previously); for larger fonts -> fewer.
    scale = 30 / max(12, font_size)
    max_chars_per_line = max(14, int(40 * scale))
    min_chars_per_line = int(max_chars_per_line * 0.35)

    # Prefer splits that create two “balanced” lines and often land on punctuation.
    punctuation_ends = {",", ":", ";", "-", "–", "—"}

    def fits(i: int) -> bool:
        if i <= 0 or i >= len(words):
            return False
        line1 = " ".join(words[:i])
        line2 = " ".join(words[i:])
        return len(line1) <= max_chars_per_line and len(line2) <= max_chars_per_line

    best_i = None
    best_score = None
    # Try all split points where both lines fit.
    for i in range(2, len(words) - 1):
        if not fits(i):
            continue
        line1 = " ".join(words[:i]).strip()
        line2 = " ".join(words[i:]).strip()
        len1 = len(line1)
        len2 = len(line2)
        if len1 < min_chars_per_line:
            continue

        # Score: balance lengths + prefer punctuation boundary.
        last_word = words[i - 1].rstrip()
        punct_bonus = -3 if last_word and last_word[-1] in punctuation_ends else 0
        balance_penalty = abs(len1 - len2)
        score = balance_penalty + punct_bonus

        if best_score is None or score < best_score:
            best_score = score
            best_i = i

    # If nothing fits comfortably, fall back to an earlier/greedy wrap.
    if best_i is None:
        line1_words = []
        line1_len = 0
        for w in words:
            next_len = line1_len + (1 if line1_words else 0) + len(w)
            if next_len <= max_chars_per_line:
                line1_words.append(w)
                line1_len = next_len
            else:
                break
        if not line1_words or len(line1_words) == len(words):
            return text
        line1 = " ".join(line1_words).strip()
        line2 = " ".join(words[len(line1_words):]).strip()
        if not line2:
            return text
        return f"{line1}\n{line2}"

    line1 = " ".join(words[:best_i]).strip()
    line2 = " ".join(words[best_i:]).strip()
    if not line1 or not line2:
        return text
    return f"{line1}\n{line2}"


def get_caption(client: OpenAI, user_prompt: str, video_path: Path, model: str, font_size: int) -> str:
    """Call OpenAI to get one emotional one-liner caption for the video."""
    filename = video_path.name
    user_content = user_prompt + "\n\nVideo (for variety): " + filename
    raw = ""

    use_responses_api = "gpt-5-mini" in model.lower()

    system_instruction = (
        "You output exactly ONE line of on-screen text. "
        "No newline characters. "
        "No quotes. "
        "No extra commentary."
    )

    if use_responses_api:
        # GPT-5-mini: use Responses API with reasoning effort (required for this model).
        # Use enough max_output_tokens for reasoning + one-line caption (100 was truncating before caption).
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

    text = raw or ""
    if text:
        # Normalize and force single-line output.
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        text = text.replace("\u2028", "\n").replace("\u2029", "\n")
        text = text.replace("\u00a0", " ")
        text = " ".join(text.split())
        text = text.strip().strip('"\'')
        # If the model included trailing sentence punctuation, remove it.
        text = text.rstrip(".")

    if not text.strip():
        return ""

    text = text.strip()
    # Wrap long output for display.
    return wrap_one_liner_to_two_lines(text, font_size=font_size)


def main():
    parser = argparse.ArgumentParser(
        description="Generate one emotional one-liner per video with OpenAI and overlay it."
    )
    parser.add_argument("input", type=Path, help="Video file or folder of videos")
    parser.add_argument(
        "--vibe",
        "-v",
        default="melancholy",
        help="Emotion/vibe for the one-line prompt (e.g. 'late night in the city', 'lost love').",
    )
    parser.add_argument("--api-key", "-k", default=os.environ.get("OPENAI_API_KEY"),
                        help="OpenAI API key (or set OPENAI_API_KEY)")
    parser.add_argument("--output", "-o", type=Path,
                        help="Output file or folder (default: next to each input with _text suffix)")
    parser.add_argument("--model", "-m", default="gpt-5-mini",
                        help="OpenAI model (default: gpt-5-mini)")
    parser.add_argument("--font-size", type=int, default=22, help="Overlay font size")
    parser.add_argument(
        "--position",
        choices=["center", "top", "bottom", "top-left", "top-right", "bottom-left", "bottom-right"],
        default="center",
        help="Text position on screen (default: center)",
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

    prompt_text = ONE_LINER_PROMPT.format(vibe=args.vibe or "melancholy")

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

    for i, video in enumerate(videos):
        caption = get_caption(client, prompt_text, video, args.model, args.font_size)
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
                start_percent=0.0,
                end_percent=1.0,
                effect="none",
                icon_path=None,
            )
        except Exception as e:
            print(f"  Error: {e}", file=sys.stderr)

    print(f"Done. Processed {len(videos)} videos.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
