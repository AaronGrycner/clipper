"""List videos in a Google Drive folder and write a CSV for TikTok/scheduler import."""
import argparse
import csv
import sys

from pydrive2.auth import GoogleAuth
from pydrive2.drive import GoogleDrive

VIDEO_EXTENSIONS = (".mp4", ".mov", ".m4v")

DEFAULT_CAPTION = """Link in bio

#newmusic #spotifyplaylist #fyp"""

CSV_HEADER = ["Date", "Text", "Link", "Media URL", "Title", "Label"]


def main():
    parser = argparse.ArgumentParser(
        description="List videos in a Google Drive folder and create a CSV for TikTok/scheduler."
    )
    parser.add_argument(
        "--folder-id", "-f",
        required=True,
        help="Google Drive folder ID (from the folder URL)",
    )
    parser.add_argument(
        "--caption", "-c",
        default=DEFAULT_CAPTION,
        help="Caption text for all rows (default: Link in bio + hashtags)",
    )
    parser.add_argument(
        "--output", "-o",
        default="tiktok_posts.csv",
        help="Output CSV path (default: tiktok_posts.csv)",
    )
    args = parser.parse_args()

    gauth = GoogleAuth()
    gauth.LocalWebserverAuth()
    drive = GoogleDrive(gauth)

    file_list = drive.ListFile(
        {"q": f"'{args.folder_id}' in parents and trashed=false"}
    ).GetList()

    rows = []
    for file in file_list:
        name = file["title"].lower()
        if name.endswith(VIDEO_EXTENSIONS):
            file_id = file["id"]
            media_url = f"https://drive.google.com/uc?export=download&id={file_id}"
            rows.append([
                "",             # Date blank = autoschedule
                args.caption,   # Text
                "",             # Link
                media_url,      # Media URL
                "",             # Title
                "",             # Label
            ])

    out_path = args.output
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(CSV_HEADER)
        writer.writerows(rows)

    print(f"CSV created: {out_path}")
    print(f"{len(rows)} videos added.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
