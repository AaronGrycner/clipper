import subprocess
import sys
import os
import urllib.parse
from pathlib import Path
import shutil


def run_gallery_dl(search_term, cookies_file=None, cookies_from_browser=None):
    print("=== DEBUG START ===")

    # Show working directory
    cwd = Path.cwd()
    print(f"Current working directory: {cwd}")

    # Encode search term
    encoded = urllib.parse.quote(search_term)
    print(f"Encoded search term: {encoded}")

    # Create output directory
    output_dir = cwd / f"pinterest_{search_term.replace(' ', '_')}"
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

    command = [
        "gallery-dl",
        "--sleep", "1",
        "--retries", "5",
        "--range", "1-100000",
        "--download-archive", str(output_dir / "archive.txt"),
        "--filter", "extension in ('mp4','webm','mkv','mov','gif','webp')",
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
    parser = argparse.ArgumentParser(description="Download video clips from Pinterest search.")
    parser.add_argument("search_term", nargs="?", help="Pinterest search term")
    parser.add_argument("--cookies-from-browser", "-b", metavar="BROWSER",
                        help="Use cookies from browser (e.g. firefox, chrome) instead of file. Often works better when Pinterest blocks file-based cookies.")
    args = parser.parse_args()

    print("=== Pinterest Video Downloader ===")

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
    )


if __name__ == "__main__":
    main()
