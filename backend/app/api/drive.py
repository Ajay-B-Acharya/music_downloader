from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.schemas.download import DownloadResponse, MessageResponse
from app.schemas.drive import DriveAuthUrlResponse, DriveFolderRequest, DriveStatusResponse
from app.services.download_service import serialize_download
from app.services.drive_service import DriveConfigError, DriveUploadError, drive_service
from app.utils.validators import InvalidURLError

router = APIRouter(prefix="/api/drive", tags=["Google Drive"])


@router.get("/status", response_model=DriveStatusResponse)
def get_drive_status(db: Session = Depends(get_db)) -> DriveStatusResponse:
    return drive_service.get_status(db)


@router.post("/folder", response_model=DriveStatusResponse)
def save_drive_folder(
    payload: DriveFolderRequest,
    db: Session = Depends(get_db),
) -> DriveStatusResponse:
    try:
        return drive_service.save_folder(db, payload.folder_url, payload.auto_upload)
    except InvalidURLError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/folder", response_model=DriveStatusResponse)
def clear_drive_folder(db: Session = Depends(get_db)) -> DriveStatusResponse:
    return drive_service.clear_folder(db)


@router.post("/auth/url", response_model=DriveAuthUrlResponse)
def start_google_oauth(request: Request) -> DriveAuthUrlResponse:
    try:
        forwarded_proto = request.headers.get("x-forwarded-proto")
        base_url = str(request.base_url).rstrip("/")
        if forwarded_proto == "https" and base_url.startswith("http://"):
            base_url = "https://" + base_url[len("http://"):]
        default_redirect = f"{base_url}/api/drive/auth/callback"
        return DriveAuthUrlResponse(auth_url=drive_service.create_oauth_url(default_redirect))
    except DriveConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/auth/callback")
def google_oauth_callback(request: Request, state: str = "", error: str = ""):
    if error:
        return RedirectResponse(url="/?drive=error")
    try:
        drive_service.finish_oauth_callback(state, str(request.url))
        return RedirectResponse(url="/?drive=connected")
    except Exception:
        return RedirectResponse(url="/?drive=error")


@router.post("/auth/disconnect", response_model=MessageResponse)
def disconnect_google_oauth() -> MessageResponse:
    drive_service.disconnect_oauth()
    return MessageResponse(message="Google Drive account disconnected.")


@router.post("/upload/{download_id}", response_model=DownloadResponse)
def upload_to_drive(
    download_id: str,
    db: Session = Depends(get_db),
) -> DownloadResponse:
    try:
        job = drive_service.upload_download(db, download_id)
        return serialize_download(job)
    except DriveConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except DriveUploadError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
