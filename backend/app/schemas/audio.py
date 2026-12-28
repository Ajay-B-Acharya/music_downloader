from typing import List, Optional
from pydantic import BaseModel, Field


class AudioTrackMetadata(BaseModel):
    id: str
    title: str
    artist: str
    album: Optional[str] = None
    thumbnail: Optional[str] = None
    duration: int = 0
    duration_formatted: str = "0:00"
    source: str = "youtube"
    source_id: str
    source_url: str
    view_count: Optional[int] = None
    upload_date: Optional[str] = None
    is_live: bool = False
    description: Optional[str] = None
    available_formats: List[str] = Field(default_factory=list)


class SearchResultItem(BaseModel):
    id: str
    title: str
    artist: str
    thumbnail: Optional[str] = None
    duration: int = 0
    duration_formatted: str = "0:00"
    source: str = "youtube"
    source_url: str
    view_count: Optional[int] = None


class SearchResponse(BaseModel):
    query: str
    results: List[SearchResultItem]


class FormatOption(BaseModel):
    id: str
    label: str
    extension: str
    mime_type: str
    lossless: bool
    supports_cover_art: bool
    description: str


class FormatsResponse(BaseModel):
    formats: List[FormatOption]
    bitrates: List[int]
    default_format: str
    default_bitrate: int
