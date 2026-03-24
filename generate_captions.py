"""Generate captions per video via OpenAI and overlay them."""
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


def _responses_aggregate_text(resp) -> str:
    """Collect visible text from a Responses API object (output_text + message content parts)."""
    direct = getattr(resp, "output_text", None)
    if isinstance(direct, str) and direct.strip():
        return direct

    chunks: list[str] = []
    output = getattr(resp, "output", None) or []
    for item in output:
        contents = getattr(item, "content", None)
        if contents is None and isinstance(item, dict):
            contents = item.get("content")
        if not contents:
            continue
        for block in contents:
            btype = getattr(block, "type", None)
            text = getattr(block, "text", None)
            if btype is None and isinstance(block, dict):
                btype = block.get("type")
                text = block.get("text")
            if btype == "refusal":
                continue
            if btype == "output_text" and isinstance(text, str) and text:
                chunks.append(text)
            elif isinstance(text, str) and text:
                # Some SDK shapes use a different `type` label for text parts
                chunks.append(text)
    return "".join(chunks)


def get_caption(client: OpenAI, user_prompt: str, video_path: Path, model: str) -> str:
    """
    Send exactly the user's prompt to the model (after substituting {filename} if present).
    No extra system instructions or hidden context — only what you typed (+ filename substitution).
    """
    filename = video_path.name
    if "{filename}" in user_prompt:
        try:
            user_content = user_prompt.format(filename=filename)
        except (KeyError, ValueError):
            user_content = user_prompt.replace("{filename}", filename)
    else:
        user_content = user_prompt
    raw = ""

    use_responses_api = "gpt-5-mini" in model.lower()

    # Chat Completions: single user message only (no system text).
    user_turn = [{"role": "user", "content": user_content}]

    if use_responses_api:
        # Responses API: plain string `input` is documented as equivalent to a user text message.
        # A bare [{role, content}] list has led to empty `output_text` with some SDK/model combos.
        resp = client.responses.create(
            model=model,
            input=user_content,
            # Reasoning models may consume budget before visible text; keep headroom.
            max_output_tokens=1024,
            reasoning={"effort": "low"},
        )
        deadline = time.monotonic() + 60
        while getattr(resp, "status", None) == "incomplete" and time.monotonic() < deadline:
            resp = client.responses.retrieve(resp.id)
            time.sleep(0.5)
        raw = _responses_aggregate_text(resp)
    else:
        resp = client.chat.completions.create(
            model=model,
            messages=user_turn,
            max_completion_tokens=512,
        )
        raw = (resp.choices[0].message.content or "")

    text = raw or ""
    if text:
        # Minimal cleanup only — do not reshape wording, line breaks, or quotes.
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        text = text.replace("\u2028", "\n").replace("\u2029", "\n")
        text = text.replace("\u00a0", " ")

    return text.strip()


def load_prompt(args: argparse.Namespace) -> str:
    if getattr(args, "prompt_file", None) and args.prompt_file:
        p = Path(args.prompt_file).resolve()
        if not p.is_file():
            print(f"Error: prompt file not found: {p}", file=sys.stderr)
            sys.exit(1)
        return p.read_text(encoding="utf-8").strip()
    if getattr(args, "prompt", None) and str(args.prompt).strip():
        return str(args.prompt).strip()
    return ""


def main():
    parser = argparse.ArgumentParser(
        description="Generate captions per video with OpenAI (custom prompt) and overlay them."
    )
    parser.add_argument(
        "input",
        type=Path,
        help="One video file, or a folder (all videos under it recursively).",
    )
    pgroup = parser.add_mutually_exclusive_group(required=True)
    pgroup.add_argument(
        "--prompt",
        "-p",
        default=None,
        help="OpenAI user prompt (sent as the only message). Use {filename} to insert the video basename.",
    )
    pgroup.add_argument(
        "--prompt-file",
        type=Path,
        default=None,
        metavar="PATH",
        help="Read prompt from UTF-8 file. Use {filename} to insert the video basename.",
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
    parser.add_argument(
        "--reveal-lines",
        action="store_true",
        help="Reveal each caption line one after another over the clip (see add_text_overlay).",
    )
    args = parser.parse_args()

    if not args.api_key:
        print("Error: Set OPENAI_API_KEY or pass --api-key", file=sys.stderr)
        return 1

    prompt_text = load_prompt(args)
    if not prompt_text:
        print("Error: Prompt is empty.", file=sys.stderr)
        return 1

    # Avoid UnicodeEncodeError in request headers if key has non-ASCII (e.g. invisible chars)
    api_key = (args.api_key or "").encode("ascii", "ignore").decode("ascii")
    if api_key != (args.api_key or ""):
        print("Warning: API key contained non-ASCII characters; they were removed. If requests fail, re-paste the key.", file=sys.stderr)

    client = OpenAI(api_key=api_key)

    input_path = args.input.resolve()
    if not input_path.exists():
        print(f"Input not found: {input_path}", file=sys.stderr)
        return 1

    if input_path.is_file():
        videos = [input_path] if input_path.suffix.lower() in VIDEO_EXTENSIONS else []
    else:
        # Whole folder: every supported video anywhere under this path (recursive).
        videos = [f for f in input_path.rglob("*") if f.is_file() and f.suffix.lower() in VIDEO_EXTENSIONS]

    videos = sorted(videos, key=lambda p: str(p).lower())

    if not videos:
        print("No video files found.", file=sys.stderr)
        return 1

    out_dir = args.output.resolve() if args.output else (input_path.parent if input_path.is_file() else input_path)
    if args.output and args.output.suffix:
        out_dir = args.output.parent
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"Found {len(videos)} video(s). Output folder: {out_dir}", flush=True)

    for i, video in enumerate(videos):
        print(f"[{i + 1}/{len(videos)}] Requesting caption for {video.name} ...", flush=True)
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
                start_percent=0.0,
                end_percent=1.0,
                effect="none",
                reveal_lines=args.reveal_lines,
                icon_path=None,
            )
            print(f"  Wrote: {out_file.resolve()}", flush=True)
        except Exception as e:
            print(f"  Error: {e}", file=sys.stderr)

    print(f"Done. Processed {len(videos)} videos.", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
