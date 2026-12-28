from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.config import settings
from app.database.connection import get_db
from app.models.download import DownloadStatus
from app.schemas.audio import (
    AudioTrackMetadata,
    ChannelResponse,
    FormatsResponse,
    SearchResponse,
)
from app.services.channel_service import ChannelExtractionError, channel_service
from app.services.conversion_service import FORMAT_CATALOG
from app.services.download_service import download_manager
from app.services.metadata_service import MetadataExtractionError, metadata_service
from app.services.search_service import search_service
from app.utils.file_manager import MIME_TYPES, resolve_storage_path
from app.utils.validators import InvalidURLError

router = APIRouter(prefix="/api/audio", tags=["Audio"])


@router.get("/formats", response_model=FormatsResponse)
def get_supported_formats() -> FormatsResponse:
    return FormatsResponse(
        formats=FORMAT_CATALOG,
        bitrates=settings.SUPPORTED_BITRATES,
        default_format=settings.DEFAULT_FORMAT,
        default_bitrate=settings.DEFAULT_BITRATE,
    )


@router.get("/metadata", response_model=AudioTrackMetadata)
def get_track_metadata(
    url: str = Query(..., min_length=8, max_length=2048, description="YouTube video URL"),
    db: Session = Depends(get_db),
) -> AudioTrackMetadata:
    try:
        return metadata_service.get_metadata(db, url)
    except InvalidURLError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except MetadataExtractionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/search", response_model=SearchResponse)
def search_audio(
    q: str = Query(..., min_length=1, max_length=200, description="Search query"),
    limit: int = Query(default=8, ge=1, le=15),
) -> SearchResponse:
    try:
        results = search_service.search(q, limit=limit)
        return SearchResponse(query=q.strip(), results=results)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/channel", response_model=ChannelResponse)
def get_channel_songs(
    q: str = Query(..., min_length=2, max_length=512, description="YouTube channel URL, @handle, or unique name"),
    limit: Optional[int] = Query(default=None, ge=1, description="Optional cap; omit to fetch all videos"),
) -> ChannelResponse:
    try:
        return channel_service.fetch_channel(q, limit=limit)
    except InvalidURLError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ChannelExtractionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/channel/start")
def start_channel_fetch(
    q: str = Query(..., min_length=2, max_length=512, description="YouTube channel URL, @handle, or unique name"),
    limit: Optional[int] = Query(default=None, ge=1, description="Optional cap; omit to fetch all videos"),
):
    try:
        return channel_service.start_fetch_job(q, limit=limit)
    except InvalidURLError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/channel/job/{job_id}")
def get_channel_fetch_job(job_id: str):
    job = channel_service.get_fetch_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Channel fetch job not found.")
    return job


@router.get("/stream/{download_id}")
def stream_downloaded_audio(download_id: str, db: Session = Depends(get_db)):
    job = download_manager.get_download(db, download_id)
    if not job:
        raise HTTPException(status_code=404, detail="Audio track not found.")
    if job.status != DownloadStatus.COMPLETED or not job.file_path:
        raise HTTPException(status_code=409, detail="Audio file is not ready for playback yet.")

    resolved = resolve_storage_path(job.file_path)
    if not resolved or not resolved.is_file():
        raise HTTPException(status_code=404, detail="Audio file is missing from storage.")

    media_type = MIME_TYPES.get(job.file_format.lower(), "application/octet-stream")
    return FileResponse(
        path=resolved,
        media_type=media_type,
        headers={"Accept-Ranges": "bytes"},
    )
