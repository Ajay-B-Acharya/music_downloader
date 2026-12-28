import logging
import re
import threading
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple

import yt_dlp
from sqlalchemy.orm import Session

from app.config import settings
from app.models.track import Track
from app.schemas.audio import AudioTrackMetadata
from app.utils.file_manager import format_duration
from app.utils.validators import validate_and_normalize_url
from app.utils.ytdlp_opts import format_ydl_error, run_with_ytdlp_fallback

logger = logging.getLogger(__name__)


class MetadataExtractionError(RuntimeError):
    """Raised when track metadata cannot be retrieved."""


_HASHTAG_RE = re.compile(r"(?:^|\s)(#[A-Za-z0-9_\u00C0-\u024F]+)")


def extract_hashtags(*texts: Optional[str]) -> List[str]:
    """Extract unique #hashtags from title/description while preserving order."""
    seen: set[str] = set()
    tags: List[str] = []
    for text in texts:
        if not text:
            continue
        for match in _HASHTAG_RE.findall(str(text)):
            key = match.lower()
            if key not in seen:
                seen.add(key)
                tags.append(match)
    return tags


class MetadataService:
    def __init__(self) -> None:
        self._cache: Dict[str, Tuple[float, Dict[str, Any]]] = {}
        self._lock = threading.Lock()

    def _get_cached(self, key: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            entry = self._cache.get(key)
            if not entry:
                return None
            expires_at, data = entry
            if time.time() >= expires_at:
                del self._cache[key]
                return None
            return dict(data)

    def _set_cached(self, key: str, data: Dict[str, Any]) -> None:
        with self._lock:
            # Simple cap to prevent unbounded memory growth
            if len(self._cache) > 500:
                now = time.time()
                stale = [k for k, (exp, _) in self._cache.items() if now >= exp]
                for k in stale:
                    self._cache.pop(k, None)
            self._cache[key] = (
                time.time() + settings.METADATA_CACHE_TTL_SECONDS,
                dict(data),
            )

    @staticmethod
    def _best_thumbnail(info: Dict[str, Any]) -> Optional[str]:
        thumb = info.get("thumbnail")
        thumbnails = info.get("thumbnails") or []
        if thumbnails:
            # Prefer a reasonably high-res non-webp thumbnail when available
            ranked = [
                t for t in thumbnails if isinstance(t, dict) and t.get("url")
            ]
            ranked.sort(
                key=lambda t: (
                    1 if str(t.get("url", "")).lower().split("?")[0].endswith(".jpg") else 0,
                    (t.get("width") or 0) * (t.get("height") or 0),
                ),
                reverse=True,
            )
            if ranked:
                return ranked[0]["url"]
        return thumb

    @staticmethod
    def _clean_artist_title(info: Dict[str, Any]) -> Tuple[str, str]:
        title = (info.get("title") or "Untitled Audio").strip()
        artist = (
            info.get("artist")
            or info.get("creator")
            or info.get("uploader")
            or info.get("channel")
            or "Unknown Artist"
        )
        if isinstance(artist, list):
            artist = ", ".join(str(a) for a in artist if a)
        artist = str(artist).strip() or "Unknown Artist"
        return title, artist

    def extract_info(self, raw_url: str, force_refresh: bool = False) -> Dict[str, Any]:
        normalized_url = validate_and_normalize_url(raw_url)
        if not force_refresh:
            cached = self._get_cached(normalized_url)
            if cached:
                return cached

        base_opts = {
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "skip_download": True,
            "extract_flat": False,
            "socket_timeout": 20,
        }

        try:
            def _extract(opts: Dict[str, Any]) -> Any:
                with yt_dlp.YoutubeDL(opts) as ydl:
                    return ydl.extract_info(normalized_url, download=False)

            info = run_with_ytdlp_fallback(base_opts, _extract, label="metadata")
        except yt_dlp.utils.DownloadError as exc:
            msg = format_ydl_error(str(exc))
            logger.warning("yt-dlp metadata error for %s: %s", normalized_url, msg)
            raise MetadataExtractionError(f"Could not fetch video details: {msg}") from exc
        except Exception as exc:
            logger.exception("Unexpected metadata error for %s", normalized_url)
            raise MetadataExtractionError(
                "Failed to connect to YouTube. Please try again in a moment."
            ) from exc

        if not info:
            raise MetadataExtractionError("No metadata was returned for this URL.")

        if info.get("_type") == "playlist" and info.get("entries"):
            info = next((e for e in info["entries"] if e), None) or {}

        source_id = str(info.get("id") or "")
        if not source_id:
            raise MetadataExtractionError("Could not identify the video ID.")

        title, artist = self._clean_artist_title(info)
        duration = int(info.get("duration") or 0)
        is_live = bool(info.get("is_live"))

        if is_live:
            raise MetadataExtractionError(
                "Live streams cannot be converted to audio files while broadcasting."
            )
        if duration > settings.MAX_DURATION_SECONDS:
            max_hours = settings.MAX_DURATION_SECONDS / 3600
            raise MetadataExtractionError(
                f"Audio duration exceeds the {max_hours:.0f}-hour maximum limit."
            )

        raw_description = (info.get("description") or "").strip()
        short_description = raw_description
        if len(short_description) > 300:
            short_description = short_description[:297].rstrip() + "..."

        # Lightweight metadata sidecar keeps a compact description + all hashtags & tags
        sidecar_description = raw_description
        if len(sidecar_description) > 1000:
            sidecar_description = sidecar_description[:997].rstrip() + "..."

        hashtags = extract_hashtags(title, raw_description)
        raw_tags = [str(t).strip() for t in (info.get("tags") or []) if str(t).strip()]
        categories = [str(c).strip() for c in (info.get("categories") or []) if str(c).strip()]

        normalized = {
            "source_id": source_id,
            "source": "youtube",
            "source_url": f"https://www.youtube.com/watch?v={source_id}",
            "title": title,
            "artist": artist,
            "channel": (info.get("channel") or info.get("uploader") or artist).strip(),
            "album": info.get("album"),
            "thumbnail": self._best_thumbnail(info),
            "duration": duration,
            "duration_formatted": format_duration(duration),
            "view_count": info.get("view_count"),
            "like_count": info.get("like_count"),
            "upload_date": info.get("upload_date"),
            "is_live": is_live,
            "description": short_description or None,
            "full_description": sidecar_description or None,
            "categories": categories,
            "tags": raw_tags,
            "hashtags": hashtags,
            "available_formats": list(settings.SUPPORTED_FORMATS),
        }

        self._set_cached(normalized_url, normalized)
        return normalized

    def upsert_track(self, db: Session, info: Dict[str, Any]) -> Track:
        track = (
            db.query(Track)
            .filter(Track.source == info["source"], Track.source_id == info["source_id"])
            .first()
        )
        if track:
            track.title = info["title"]
            track.artist = info["artist"]
            track.album = info.get("album")
            track.thumbnail = info.get("thumbnail")
            track.duration = info.get("duration") or 0
            track.source_url = info["source_url"]
        else:
            track = Track(
                id=str(uuid.uuid4()),
                title=info["title"],
                artist=info["artist"],
                album=info.get("album"),
                thumbnail=info.get("thumbnail"),
                duration=info.get("duration") or 0,
                source=info["source"],
                source_id=info["source_id"],
                source_url=info["source_url"],
            )
            db.add(track)
        db.commit()
        db.refresh(track)
        return track

    def get_metadata(self, db: Session, raw_url: str) -> AudioTrackMetadata:
        info = self.extract_info(raw_url)
        track = self.upsert_track(db, info)
        return AudioTrackMetadata(
            id=track.id,
            title=track.title,
            artist=track.artist,
            album=track.album,
            thumbnail=track.thumbnail,
            duration=track.duration,
            duration_formatted=format_duration(track.duration),
            source=track.source,
            source_id=track.source_id,
            source_url=track.source_url,
            view_count=info.get("view_count"),
            upload_date=info.get("upload_date"),
            is_live=info.get("is_live", False),
            description=info.get("description"),
            available_formats=info.get("available_formats", list(settings.SUPPORTED_FORMATS)),
        )


metadata_service = MetadataService()
