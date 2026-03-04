import argparse
import sys
from pathlib import Path

from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow


SCOPES = ["https://www.googleapis.com/auth/drive.file"]


def get_drive_service(credentials_path: Path, token_path: Path):
    creds = None
    if token_path.exists():
        creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not credentials_path.exists():
                raise FileNotFoundError(
                    f"credentials.json not found at {credentials_path}. "
                    "Download it from Google Cloud Console (OAuth client for Desktop app)."
                )
            flow = InstalledAppFlow.from_client_secrets_file(
                str(credentials_path), SCOPES
            )
            creds = flow.run_local_server(port=0)

        token_path.write_text(creds.to_json())

    return build("drive", "v3", credentials=creds)


def upload_file(service, file_path: Path, drive_folder_id: str | None = None):
    file_metadata: dict[str, object] = {"name": file_path.name}
    if drive_folder_id:
        file_metadata["parents"] = [drive_folder_id]

    media = MediaFileUpload(str(file_path), resumable=True)

    uploaded = (
        service.files()
        .create(body=file_metadata, media_body=media, fields="id, webViewLink")
        .execute()
    )

    return uploaded.get("id"), uploaded.get("webViewLink")


def iter_files(root: Path):
    if root.is_file():
        yield root
        return

    for path in root.rglob("*"):
        if path.is_file():
            yield path


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Upload files from a local folder to Google Drive."
    )
    parser.add_argument(
        "local_path",
        nargs="?",
        default="output",
        help="File or folder to upload (default: ./output)",
    )
    parser.add_argument(
        "--folder-id",
        dest="folder_id",
        help="Optional Google Drive folder ID to upload into.",
    )
    parser.add_argument(
        "--credentials",
        default="credentials.json",
        help="Path to OAuth client secrets file (default: credentials.json).",
    )
    parser.add_argument(
        "--token",
        default="token.json",
        help="Path to stored user token (default: token.json).",
    )

    args = parser.parse_args(argv)

    local_path = Path(args.local_path).resolve()
    if not local_path.exists():
        print(f"Local path not found: {local_path}")
        return 1

    credentials_path = Path(args.credentials).resolve()
    token_path = Path(args.token).resolve()

    try:
        service = get_drive_service(credentials_path, token_path)
    except Exception as exc:
        print(f"Failed to initialize Google Drive client: {exc}")
        return 1

    files = list(iter_files(local_path))
    if not files:
        print(f"No files found under {local_path}")
        return 0

    print(f"Uploading {len(files)} file(s) from {local_path} to Google Drive...")

    success = 0
    for file_path in files:
        try:
            file_id, view_link = upload_file(service, file_path, args.folder_id)
            success += 1
            link_part = f" | {view_link}" if view_link else ""
            print(f"[OK] {file_path} -> {file_id}{link_part}")
        except Exception as exc:
            print(f"[FAIL] {file_path}: {exc}")

    print(f"\nDone. Successfully uploaded {success}/{len(files)} file(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

