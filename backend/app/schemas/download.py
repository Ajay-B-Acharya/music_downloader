from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel, Field, field_validator

from app.config import settings
from app.models.download import DownloadStatus


class DownloadCreateRequest(BaseModel):
    url: str = Field(..., min_length=8, max_length=2048)
    file_format: str = Field(default=settings.DEFAULT_FORMAT)
    bitrate: int = Field(default=settings.DEFAULT_BITRATE)
    embed_metadata: bool = False

    @field_validator("file_format")
    @classmethod
    def validate_format(cls, value: str) -> str:
        normalized = value.strip().lower().lstrip(".")
        if normalized not in settings.SUPPORTED_FORMATS:
            raise ValueError(
                f"Unsupported format '{value}'. Choose from: {', '.join(settings.SUPPORTED_FORMATS)}"
            )
        return normalized

    @field_validator("bitrate")
    @classmethod
    def validate_bitrate(cls, value: int) -> int:
        if value not in settings.SUPPORTED_BITRATES:
            raise ValueError(
                f"Unsupported bitrate {value}. Choose from: {', '.join(map(str, settings.SUPPORTED_BITRATES))}"
            )
        return value


class DownloadResponse(BaseModel):
    id: str
    track_id: str
    title: str
    artist: str
    thumbnail: Optional[str] = None
    duration: int = 0
    duration_formatted: str = "0:00"
    source: str = "youtube"
    source_url: str
    file_name: Optional[str] = None
    file_format: str
    bitrate: int
    sample_rate: Optional[int] = None
    file_size: int = 0
    file_size_formatted: str = "—"
    status: DownloadStatus
    progress: float = 0.0
    speed: Optional[str] = None
    eta: Optional[str] = None
    status_message: Optional[str] = None
    error_message: Optional[str] = None
    embed_metadata: bool = False
    download_url: Optional[str] = None
    stream_url: Optional[str] = None
    drive_file_id: Optional[str] = None
    drive_web_link: Optional[str] = None
    drive_status: Optional[str] = None
    drive_error: Optional[str] = None
    created_at: datetime
    completed_at: Optional[datetime] = None


class DownloadListResponse(BaseModel):
    items: List[DownloadResponse]
    total: int


class MessageResponse(BaseModel):
    message: str
    id: Optional[str] = None


class BatchDownloadTrackItem(BaseModel):
    url: str = Field(..., min_length=8, max_length=2048)
    source_id: Optional[str] = None
    title: Optional[str] = None
    artist: Optional[str] = None
    thumbnail: Optional[str] = None
    duration: int = 0


class BatchDownloadRequest(BaseModel):
    tracks: List[BatchDownloadTrackItem] = Field(..., min_length=1, max_length=200)
    file_format: str = Field(default=settings.DEFAULT_FORMAT)
    bitrate: int = Field(default=settings.DEFAULT_BITRATE)

    @field_validator("file_format")
    @classmethod
    def validate_format(cls, value: str) -> str:
        normalized = value.strip().lower().lstrip(".")
        if normalized not in settings.SUPPORTED_FORMATS:
            raise ValueError(
                f"Unsupported format '{value}'. Choose from: {', '.join(settings.SUPPORTED_FORMATS)}"
            )
        return normalized

    @field_validator("bitrate")
    @classmethod
    def validate_bitrate(cls, value: int) -> int:
        if value not in settings.SUPPORTED_BITRATES:
            raise ValueError(
                f"Unsupported bitrate {value}. Choose from: {', '.join(map(str, settings.SUPPORTED_BITRATES))}"
            )
        return value


class BatchDownloadResponse(BaseModel):
    queued: int
    skipped_duplicates: int
    failed: int
    items: List[DownloadResponse]
