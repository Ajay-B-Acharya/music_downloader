from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.models.download import DownloadStatus
from app.schemas.download import (
    BatchDownloadRequest,
    BatchDownloadResponse,
    DownloadCreateRequest,
    DownloadListResponse,
    DownloadResponse,
    MessageResponse,
)
from app.services.download_service import download_manager, serialize_download
from app.services.metadata_service import MetadataExtractionError
from app.utils.file_manager import MIME_TYPES, resolve_storage_path
from app.utils.validators import InvalidURLError

router = APIRouter(prefix="/api/audio", tags=["Downloads"])


@router.post("/download", response_model=DownloadResponse)
def create_download(
    payload: DownloadCreateRequest,
    db: Session = Depends(get_db),
) -> DownloadResponse:
    try:
        job, _is_duplicate = download_manager.start_download(
            db=db,
            raw_url=payload.url,
            file_format=payload.file_format,
            bitrate=payload.bitrate,
            embed_metadata=payload.embed_metadata,
        )
        return serialize_download(job)
    except InvalidURLError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except MetadataExtractionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/download/batch", response_model=BatchDownloadResponse)
def create_batch_download(
    payload: BatchDownloadRequest,
    db: Session = Depends(get_db),
) -> BatchDownloadResponse:
    queued, skipped, failed = download_manager.start_batch_downloads(
        db=db,
        tracks=[t.model_dump() for t in payload.tracks],
        file_format=payload.file_format,
        bitrate=payload.bitrate,
    )
    return BatchDownloadResponse(
        queued=len(queued),
        skipped_duplicates=skipped,
        failed=failed,
        items=[serialize_download(job) for job in queued],
    )


@router.get("/downloads", response_model=DownloadListResponse)
def list_downloads(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> DownloadListResponse:
    items, total = download_manager.list_downloads(db, limit=limit, offset=offset)
    return DownloadListResponse(
        items=[serialize_download(item) for item in items],
        total=total,
    )


@router.get("/download/{download_id}/status", response_model=DownloadResponse)
def get_download_status(
    download_id: str,
    db: Session = Depends(get_db),
) -> DownloadResponse:
    job = download_manager.get_download(db, download_id)
    if not job:
        raise HTTPException(status_code=404, detail="Download job not found.")
    return serialize_download(job)


@router.get("/download/{download_id}/file")
def download_audio_file(
    download_id: str,
    db: Session = Depends(get_db),
):
    job = download_manager.get_download(db, download_id)
    if not job:
        raise HTTPException(status_code=404, detail="Download job not found.")
    if job.status != DownloadStatus.COMPLETED or not job.file_path:
        raise HTTPException(status_code=409, detail="File is not ready for download yet.")

    resolved = resolve_storage_path(job.file_path)
    if not resolved or not resolved.is_file():
        raise HTTPException(status_code=404, detail="Stored audio file was not found.")

    display_name = job.file_name or f"audio.{job.file_format}"
    ascii_fallback = display_name.encode("ascii", "ignore").decode("ascii").strip() or f"audio.{job.file_format}"
    encoded_name = quote(display_name)
    media_type = MIME_TYPES.get(job.file_format.lower(), "application/octet-stream")

    return FileResponse(
        path=resolved,
        media_type=media_type,
        headers={
            "Content-Disposition": (
                f'attachment; filename="{ascii_fallback}"; filename*=UTF-8\'\'{encoded_name}'
            )
        },
    )


@router.post("/download/{download_id}/cancel", response_model=DownloadResponse)
def cancel_download(
    download_id: str,
    db: Session = Depends(get_db),
) -> DownloadResponse:
    job = download_manager.cancel_download(db, download_id)
    if not job:
        raise HTTPException(status_code=404, detail="Download job not found.")
    return serialize_download(job)


@router.post("/download/{download_id}/retry", response_model=DownloadResponse)
def retry_download(
    download_id: str,
    db: Session = Depends(get_db),
) -> DownloadResponse:
    job = download_manager.retry_download(db, download_id)
    if not job:
        raise HTTPException(status_code=404, detail="Download job not found.")
    return serialize_download(job)


@router.delete("/download/{download_id}", response_model=MessageResponse)
def delete_download(
    download_id: str,
    db: Session = Depends(get_db),
) -> MessageResponse:
    deleted = download_manager.delete_download(db, download_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Download job not found.")
    return MessageResponse(message="Download deleted.", id=download_id)
