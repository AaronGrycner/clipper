"""List videos in a Google Drive folder and write a CSV for TikTok/scheduler import."""
import argparse
import csv
import sys
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build


# drive.readonly = list folder by ID; drive.file = same token works for upload_to_drive
SCOPES = [
    "https://www.googleapis.com/auth/drive.readonly",
    "https://www.googleapis.com/auth/drive.file",
]

VIDEO_EXTENSIONS = (".mp4", ".mov", ".m4v")

DEFAULT_CAPTION = """Link in bio

#newmusic #spotifyplaylist #fyp"""

CSV_HEADER = ["Date", "Text", "Link", "Media URL", "Title", "Label"]


def get_drive_service(credentials_path: Path, token_path: Path):
    creds = None
    if token_path.exists():
        creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)

    needs_reauth = not creds or not creds.valid
    if creds and creds.valid and getattr(creds, "scopes", None):
        if "https://www.googleapis.com/auth/drive.readonly" not in creds.scopes:
            needs_reauth = True  # token from upload_to_drive only has drive.file
    if creds and creds.expired and getattr(creds, "refresh_token", None) and not needs_reauth:
        creds.refresh(Request())
        needs_reauth = False
    if needs_reauth:
        if not credentials_path.exists():
            raise FileNotFoundError(
                f"credentials.json not found at {credentials_path}. "
                "Use the same file as for Upload to Drive (from Google Cloud Console)."
            )
        flow = InstalledAppFlow.from_client_secrets_file(
            str(credentials_path), SCOPES
        )
        creds = flow.run_local_server(port=0)
        token_path.write_text(creds.to_json())

    return build("drive", "v3", credentials=creds)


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
    parser.add_argument(
        "--credentials",
        default="credentials.json",
        help="Path to OAuth credentials (default: credentials.json). Same as Upload to Drive.",
    )
    parser.add_argument(
        "--token",
        default="token.json",
        help="Path to stored token (default: token.json). Same as Upload to Drive.",
    )
    args = parser.parse_args()

    project_root = Path(__file__).resolve().parent
    credentials_path = Path(args.credentials).resolve()
    if not credentials_path.is_absolute():
        credentials_path = project_root / credentials_path
    token_path = Path(args.token).resolve()
    if not token_path.is_absolute():
        token_path = project_root / token_path

    try:
        service = get_drive_service(credentials_path, token_path)
    except Exception as exc:
        print(f"Failed to initialize Google Drive: {exc}", file=sys.stderr)
        return 1

    folder_id = args.folder_id
    rows = []
    page_token = None
    while True:
        result = (
            service.files()
            .list(
                q=f"'{folder_id}' in parents and trashed=false",
                spaces="drive",
                fields="nextPageToken, files(id, name)",
                pageSize=1000,
                pageToken=page_token or "",
            )
            .execute()
        )
        for f in result.get("files", []):
            name = (f.get("name") or "").lower()
            if name.endswith(VIDEO_EXTENSIONS):
                file_id = f["id"]
                media_url = f"https://drive.google.com/uc?export=download&id={file_id}"
                rows.append([
                    "",             # Date blank = autoschedule
                    args.caption,   # Text
                    "",             # Link
                    media_url,      # Media URL
                    "",             # Title
                    "",             # Label
                ])
        page_token = result.get("nextPageToken")
        if not page_token:
            break

    out_path = Path(args.output).resolve()
    if not out_path.is_absolute():
        out_path = project_root / out_path
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(CSV_HEADER)
        writer.writerows(rows)

    print(f"CSV created: {out_path}")
    print(f"{len(rows)} videos added.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
