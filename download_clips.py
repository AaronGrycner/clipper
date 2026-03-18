import subprocess
import sys
import os
import urllib.parse
from pathlib import Path
import shutil


# Extension filters for gallery-dl: pictures vs videos
PICTURE_EXTENSIONS = ("jpg", "jpeg", "png", "webp", "gif")
VIDEO_EXTENSIONS = ("mp4", "webm", "mkv", "mov", "gif", "webp")


def run_gallery_dl(
    search_term,
    cookies_file=None,
    cookies_from_browser=None,
    media_type="videos",
    max_files=None,
    output_dir=None,
):
    print("=== DEBUG START ===")

    # Show working directory
    cwd = Path.cwd()
    print(f"Current working directory: {cwd}")

    # Encode search term
    encoded = urllib.parse.quote(search_term)
    print(f"Encoded search term: {encoded}")

    # Create output directory: custom folder or cwd, then subfolder per search
    base_dir = Path(output_dir).resolve() if output_dir else cwd
    output_dir = base_dir / f"pinterest_{search_term.replace(' ', '_')}"
    print(f"Output directory will be: {output_dir}")

    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        print("Directory creation attempted.")
        print(f"Directory exists? {output_dir.exists()}")
    except Exception as e:
        print(f"ERROR creating directory: {e}")
        return

    # Check gallery-dl availability
    if shutil.which("gallery-dl") is None:
        print("ERROR: gallery-dl not found in PATH.")
        return
    else:
        print("gallery-dl found.")

    url = f"https://www.pinterest.com/search/pins/?q={encoded}"

    # Build extension filter for media type
    if media_type == "pictures":
        ext_tuple = PICTURE_EXTENSIONS
    elif media_type == "videos":
        ext_tuple = VIDEO_EXTENSIONS
    else:
        ext_tuple = tuple(set(PICTURE_EXTENSIONS) | set(VIDEO_EXTENSIONS))
    filter_str = "extension in (" + ",".join(f"'{e}'" for e in ext_tuple) + ")"

    # Range: limit number of items (pins) to download
    range_val = "1-100000"
    if max_files is not None and max_files > 0:
        range_val = f"1-{max_files}"

    command = [
        "gallery-dl",
        "--sleep", "1",
        "--retries", "5",
        "--range", range_val,
        "--download-archive", str(output_dir / "archive.txt"),
        "--filter", filter_str,
        "-D", str(output_dir),
        url
    ]

    if cookies_from_browser:
        print(f"Using cookies from browser: {cookies_from_browser}")
        command.extend(["--cookies-from-browser", cookies_from_browser])
    elif cookies_file:
        print(f"Using cookies file: {cookies_file}")
        command.extend(["--cookies", cookies_file])

    print("\nRunning command:")
    print(" ".join(command))
    print("\n=== gallery-dl output ===\n")

    result = subprocess.run(command)

    print("\n=== PROCESS COMPLETE ===")
    print(f"Return code: {result.returncode}")
    print("=== DEBUG END ===")


def main():
    import argparse
    parser = argparse.ArgumentParser(description="Download clips (pictures/videos) from Pinterest search.")
    parser.add_argument("search_term", nargs="?", help="Pinterest search term")
    parser.add_argument("--cookies-from-browser", "-b", metavar="BROWSER",
                        help="Use cookies from browser (e.g. firefox, chrome) instead of file. Often works better when Pinterest blocks file-based cookies.")
    parser.add_argument("--media-type", "-m", choices=("pictures", "videos", "both"), default="videos",
                        help="Download pictures only, videos only, or both (default: videos)")
    parser.add_argument("--max-files", "-n", type=int, default=None, metavar="N",
                        help="Maximum number of pins/items to download (default: no limit)")
    parser.add_argument("--output-dir", "-o", type=str, default=None, metavar="DIR",
                        help="Folder to save downloads (default: current directory; creates pinterest_<term> subfolder)")
    args = parser.parse_args()

    print("=== Pinterest Downloader ===")

    cookies_path = Path.cwd() / "cookies" / "cookies.txt"
    if not args.cookies_from_browser and not cookies_path.exists():
        print(f"ERROR: Cookies file not found at {cookies_path}. Use --cookies-from-browser firefox (or chrome) to use browser cookies instead.")
        return

    search_term = args.search_term
    if not search_term:
        search_term = input("Enter Pinterest search term: ").strip()
        if not search_term:
            print("Search term cannot be empty.")
            return

    run_gallery_dl(
        search_term,
        cookies_file=str(cookies_path) if cookies_path.exists() else None,
        cookies_from_browser=args.cookies_from_browser,
        media_type=args.media_type,
        max_files=args.max_files,
        output_dir=args.output_dir,
    )


if __name__ == "__main__":
    main()
