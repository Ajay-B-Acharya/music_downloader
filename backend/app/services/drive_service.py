import json
import logging
import os
import threading
from pathlib import Path
from typing import Optional, Tuple

from sqlalchemy.orm import Session

from app.config import BASE_DIR, settings
from app.database.connection import SessionLocal
from app.models.download import Download, DownloadStatus
from app.models.setting import AppSetting
from app.schemas.drive import DriveStatusResponse
from app.utils.file_manager import MIME_TYPES, resolve_storage_path
from app.utils.validators import validate_google_drive_folder_url

logger = logging.getLogger(__name__)

DRIVE_SCOPE = ["https://www.googleapis.com/auth/drive.file"]
SERVICE_ACCOUNT_SCOPE = ["https://www.googleapis.com/auth/drive"]

KEY_FOLDER_URL = "gdrive_folder_url"
KEY_FOLDER_ID = "gdrive_folder_id"
KEY_AUTO_UPLOAD = "gdrive_auto_upload"


class DriveConfigError(RuntimeError):
    """Raised when Google Drive credentials or folder are missing."""


class DriveUploadError(RuntimeError):
    """Raised when uploading a file to Google Drive fails."""


class GoogleDriveService:
    def __init__(self) -> None:
        self._oauth_states: dict[str, str] = {}
        self._lock = threading.Lock()

    # ---------- Persistence helpers ----------

    @staticmethod
    def _get_setting(db: Session, key: str) -> Optional[str]:
        row = db.query(AppSetting).filter(AppSetting.key == key).first()
        return row.value if row else None

    @staticmethod
    def _set_setting(db: Session, key: str, value: Optional[str]) -> None:
        row = db.query(AppSetting).filter(AppSetting.key == key).first()
        if row:
            row.value = value
        else:
            row = AppSetting(key=key, value=value)
            db.add(row)

    def get_saved_folder(self, db: Session) -> Tuple[Optional[str], Optional[str], bool]:
        folder_id = self._get_setting(db, KEY_FOLDER_ID)
        folder_url = self._get_setting(db, KEY_FOLDER_URL)
        auto_upload = (self._get_setting(db, KEY_AUTO_UPLOAD) or "false").lower() == "true"
        return folder_id, folder_url, auto_upload

    def save_folder(self, db: Session, raw_url: str, auto_upload: bool) -> DriveStatusResponse:
        folder_id, normalized_url = validate_google_drive_folder_url(raw_url)
        self._set_setting(db, KEY_FOLDER_ID, folder_id)
        self._set_setting(db, KEY_FOLDER_URL, normalized_url)
        self._set_setting(db, KEY_AUTO_UPLOAD, "true" if auto_upload else "false")
        db.commit()
        return self.get_status(db)

    def clear_folder(self, db: Session) -> DriveStatusResponse:
        self._set_setting(db, KEY_FOLDER_ID, None)
        self._set_setting(db, KEY_FOLDER_URL, None)
        self._set_setting(db, KEY_AUTO_UPLOAD, "false")
        db.commit()
        return self.get_status(db)

    # ---------- Credential discovery ----------

    @staticmethod
    def _load_service_account_info() -> Optional[dict]:
        if settings.GOOGLE_SERVICE_ACCOUNT_JSON.strip():
            try:
                return json.loads(settings.GOOGLE_SERVICE_ACCOUNT_JSON)
            except Exception as exc:
                logger.warning("Invalid GOOGLE_SERVICE_ACCOUNT_JSON: %s", exc)
                return None
        candidates = []
        if settings.GOOGLE_SERVICE_ACCOUNT_FILE:
            candidates.append(Path(settings.GOOGLE_SERVICE_ACCOUNT_FILE))
        candidates.extend([
            BASE_DIR / "data" / "service_account.json",
            BASE_DIR / "service_account.json",
            Path("/etc/secrets/service_account.json"),
        ])
        for candidate in candidates:
            if candidate.is_file():
                try:
                    return json.loads(candidate.read_text(encoding="utf-8"))
                except Exception as exc:
                    logger.warning("Failed reading service account file %s: %s", candidate, exc)
        return None

    @staticmethod
    def _load_oauth_client_config() -> Optional[dict]:
        if settings.GOOGLE_OAUTH_CREDENTIALS_JSON.strip():
            try:
                return json.loads(settings.GOOGLE_OAUTH_CREDENTIALS_JSON)
            except Exception as exc:
                logger.warning("Invalid GOOGLE_OAUTH_CREDENTIALS_JSON: %s", exc)
                return None
        candidates = []
        if settings.GOOGLE_OAUTH_CREDENTIALS_FILE:
            candidates.append(Path(settings.GOOGLE_OAUTH_CREDENTIALS_FILE))
        candidates.extend([
            BASE_DIR / "data" / "client_secret.json",
            BASE_DIR / "client_secret.json",
            Path("/etc/secrets/client_secret.json"),
        ])
        for candidate in candidates:
            if candidate.is_file():
                try:
                    return json.loads(candidate.read_text(encoding="utf-8"))
                except Exception as exc:
                    logger.warning("Failed reading OAuth client file %s: %s", candidate, exc)
        return None

    def _detect_auth_mode(self) -> Tuple[str, Optional[str]]:
        sa_info = self._load_service_account_info()
        if sa_info:
            return "service_account", sa_info.get("client_email")

        oauth_cfg = self._load_oauth_client_config()
        if oauth_cfg:
            token_file = settings.GOOGLE_OAUTH_TOKEN_FILE
            if token_file.is_file():
                return "oauth_ready", None
            return "oauth_needs_login", None

        return "unconfigured", None

    def get_status(self, db: Session) -> DriveStatusResponse:
        folder_id, folder_url, auto_upload = self.get_saved_folder(db)
        auth_mode, sa_email = self._detect_auth_mode()
        configured = auth_mode in ("service_account", "oauth_ready")
        ready = configured and bool(folder_id)

        if ready:
            message = "Connected and ready to save converted songs to Google Drive."
        elif auth_mode == "service_account":
            message = "Service account loaded. Paste a Drive folder link (shared with the service account email)."
        elif auth_mode == "oauth_ready":
            message = "Google account connected. Paste a Drive folder link to start saving."
        elif auth_mode == "oauth_needs_login":
            message = "Click 'Connect Google' to authorize uploads to your Drive folder."
        elif folder_id:
            message = (
                "Folder link saved. Add backend/data/client_secret.json or service_account.json "
                "(or set GOOGLE_SERVICE_ACCOUNT_JSON / GOOGLE_OAUTH_CREDENTIALS_JSON env vars)."
            )
        else:
            message = (
                "Paste a Google Drive folder link. Direct upload requires Google credentials "
                "(file in backend/data/ or JSON env var)."
            )

        return DriveStatusResponse(
            configured=configured,
            auth_mode=auth_mode,
            ready_to_upload=ready,
            folder_id=folder_id,
            folder_url=folder_url,
            auto_upload=auto_upload,
            service_account_email=sa_email,
            message=message,
        )

    # ---------- OAuth flow ----------

    @staticmethod
    def _resolve_redirect_uri(default_redirect_uri: Optional[str]) -> str:
        return (
            settings.GOOGLE_OAUTH_REDIRECT_URI.strip()
            or default_redirect_uri
            or "http://127.0.0.1:8000/api/drive/auth/callback"
        )

    def create_oauth_url(self, default_redirect_uri: Optional[str] = None) -> str:
        oauth_cfg = self._load_oauth_client_config()
        if not oauth_cfg:
            raise DriveConfigError(
                "Missing OAuth credentials. Add client_secret.json to backend/data/ "
                "or set GOOGLE_OAUTH_CREDENTIALS_JSON."
            )
        from google_auth_oauthlib.flow import Flow

        redirect_uri = self._resolve_redirect_uri(default_redirect_uri)
        if redirect_uri.startswith("http://"):
            os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"
        flow = Flow.from_client_config(
            oauth_cfg,
            scopes=DRIVE_SCOPE,
            redirect_uri=redirect_uri,
        )
        auth_url, state = flow.authorization_url(
            access_type="offline",
            include_granted_scopes="true",
            prompt="consent",
        )
        with self._lock:
            self._oauth_states[state] = redirect_uri
        return auth_url

    def finish_oauth_callback(self, state: str, authorization_response: str) -> None:
        with self._lock:
            redirect_uri = self._oauth_states.pop(state, None)
        if not redirect_uri:
            raise DriveConfigError("Invalid or expired OAuth state. Please try connecting again.")

        oauth_cfg = self._load_oauth_client_config()
        if not oauth_cfg:
            raise DriveConfigError("OAuth credentials are missing.")

        from google_auth_oauthlib.flow import Flow

        if redirect_uri.startswith("http://"):
            os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"
        flow = Flow.from_client_config(
            oauth_cfg,
            scopes=DRIVE_SCOPE,
            state=state,
            redirect_uri=redirect_uri,
        )
        flow.fetch_token(authorization_response=authorization_response)
        creds = flow.credentials
        settings.GOOGLE_OAUTH_TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
        settings.GOOGLE_OAUTH_TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")

    def disconnect_oauth(self) -> None:
        if settings.GOOGLE_OAUTH_TOKEN_FILE.is_file():
            settings.GOOGLE_OAUTH_TOKEN_FILE.unlink()

    # ---------- Drive API client ----------

    def _build_drive_client(self):
        from googleapiclient.discovery import build

        sa_info = self._load_service_account_info()
        if sa_info:
            from google.oauth2 import service_account

            creds = service_account.Credentials.from_service_account_info(
                sa_info, scopes=SERVICE_ACCOUNT_SCOPE
            )
            return build("drive", "v3", credentials=creds, cache_discovery=False)

        oauth_cfg = self._load_oauth_client_config()
        token_file = settings.GOOGLE_OAUTH_TOKEN_FILE
        if oauth_cfg and token_file.is_file():
            from google.auth.transport.requests import Request
            from google.oauth2.credentials import Credentials

            creds = Credentials.from_authorized_user_file(str(token_file), DRIVE_SCOPE)
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
                token_file.write_text(creds.to_json(), encoding="utf-8")
            if not creds or not creds.valid:
                raise DriveConfigError("Google OAuth session expired. Please reconnect your account.")
            return build("drive", "v3", credentials=creds, cache_discovery=False)

        raise DriveConfigError(
            "Google Drive credentials are not configured. Set GOOGLE_SERVICE_ACCOUNT_JSON / "
            "GOOGLE_OAUTH_CREDENTIALS_JSON or place client_secret.json / service_account.json in backend/data/."
        )

    # ---------- Upload ----------

    def upload_download(self, db: Session, download_id: str) -> Download:
        job = db.query(Download).filter(Download.id == download_id).first()
        if not job:
            raise DriveUploadError("Download job not found.")
        if job.status != DownloadStatus.COMPLETED or not job.file_path:
            raise DriveUploadError("Convert the song first before saving it to Google Drive.")

        folder_id, _folder_url, _auto = self.get_saved_folder(db)
        if not folder_id:
            raise DriveConfigError("Paste and save a Google Drive folder link first.")

        file_path = resolve_storage_path(job.file_path)
        if not file_path or not file_path.is_file():
            raise DriveUploadError("Converted audio file is missing from local storage.")

        # Validate credentials before changing status
        service = self._build_drive_client()

        job.drive_status = "UPLOADING"
        job.drive_error = None
        db.commit()
        db.refresh(job)

        try:
            from googleapiclient.http import MediaFileUpload

            mime_type = MIME_TYPES.get(job.file_format.lower(), "application/octet-stream")
            file_metadata = {
                "name": job.file_name or file_path.name,
                "parents": [folder_id],
            }
            media = MediaFileUpload(str(file_path), mimetype=mime_type, resumable=True)
            created = (
                service.files()
                .create(
                    body=file_metadata,
                    media_body=media,
                    fields="id,name,webViewLink",
                    supportsAllDrives=True,
                )
                .execute()
            )
            file_id = created.get("id")
            web_link = created.get("webViewLink") or (
                f"https://drive.google.com/file/d/{file_id}/view" if file_id else None
            )

            job.drive_file_id = file_id
            job.drive_web_link = web_link
            job.drive_status = "UPLOADED"
            job.drive_error = None
            db.commit()
            db.refresh(job)
            logger.info("Uploaded %s to Google Drive folder %s -> %s", download_id, folder_id, file_id)
            return job
        except Exception as exc:
            err_msg = str(exc).strip()[:400] or "Google Drive upload failed."
            logger.warning("Google Drive upload failed for %s: %s", download_id, err_msg)
            job.drive_status = "FAILED"
            job.drive_error = err_msg
            db.commit()
            db.refresh(job)
            raise DriveUploadError(err_msg) from exc

    def maybe_auto_upload(self, download_id: str) -> None:
        """Called after conversion finishes; uploads automatically if enabled and ready."""
        db = SessionLocal()
        try:
            status = self.get_status(db)
            if status.ready_to_upload and status.auto_upload:
                self.upload_download(db, download_id)
        except Exception as exc:
            logger.warning("Auto-upload to Google Drive skipped/failed for %s: %s", download_id, exc)
        finally:
            db.close()


drive_service = GoogleDriveService()
