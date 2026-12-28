import logging
import threading
import time
from typing import Dict, List, Optional, Tuple

import yt_dlp

from app.config import settings
from app.schemas.audio import ChannelResponse, ChannelVideoItem
from app.utils.file_manager import format_duration
from app.utils.validators import validate_and_normalize_channel_input

logger = logging.getLogger(__name__)

_SKIP_TITLES = {"[private video]", "[deleted video]"}


class ChannelExtractionError(RuntimeError):
    """Raised when a YouTube channel or its videos cannot be fetched."""


class ChannelService:
    def __init__(self) -> None:
        self._cache: Dict[str, Tuple[float, ChannelResponse]] = {}
        self._lock = threading.Lock()

    def fetch_channel(self, raw_input: str, limit: int = 100) -> ChannelResponse:
        channel_url = validate_and_normalize_channel_input(raw_input)
        limit = max(1, min(limit, 300))
        cache_key = f"{limit}:{channel_url.lower()}"

        with self._lock:
            entry = self._cache.get(cache_key)
            if entry and time.time() < entry[0]:
                return entry[1]

        # Fetch limit + 1 to detect whether more videos exist beyond the cap
        ydl_opts = {
            "quiet": True,
            "no_warnings": True,
            "extract_flat": "in_playlist",
            "skip_download": True,
            "playlistend": limit + 1,
            "socket_timeout": 25,
            "ignoreerrors": True,
        }

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                data = ydl.extract_info(channel_url, download=False)
        except yt_dlp.utils.DownloadError as exc:
            msg = str(exc).replace("ERROR:", "").strip()
            logger.warning("yt-dlp channel error for %s: %s", channel_url, msg)
            raise ChannelExtractionError(
                f"Could not fetch channel: {msg or 'Channel not found or unavailable.'}"
            ) from exc
        except Exception as exc:
            logger.exception("Unexpected channel error for %s", channel_url)
            raise ChannelExtractionError(
                "Could not load this YouTube channel. Double-check the link or @handle."
            ) from exc

        if not data:
            raise ChannelExtractionError(
                "Channel not found. Double-check the channel link or @handle."
            )

        raw_entries = [e for e in (data.get("entries") or []) if isinstance(e, dict)]
        channel_name = (
            data.get("channel")
            or data.get("uploader")
            or data.get("title")
            or "YouTube Channel"
        )
        # Strip trailing " - Videos" suffix added by YouTube flat extraction
        if isinstance(channel_name, str) and channel_name.endswith(" - Videos"):
            channel_name = channel_name[: -len(" - Videos")].strip()

        channel_handle: Optional[str] = data.get("uploader_id") or None
        channel_thumb: Optional[str] = None
        thumbs = data.get("thumbnails") or []
        if thumbs:
            last = thumbs[-1]
            if isinstance(last, dict):
                channel_thumb = last.get("url")

        videos: List[ChannelVideoItem] = []
        seen_ids: set[str] = set()
        for entry in raw_entries:
            vid = entry.get("id")
            if not vid or len(str(vid)) != 11 or vid in seen_ids:
                continue
            title = (entry.get("title") or "").strip()
            if not title or title.lower() in _SKIP_TITLES:
                continue
            seen_ids.add(str(vid))

            duration = int(entry.get("duration") or 0)
            entry_thumbs = entry.get("thumbnails") or []
            thumb = entry.get("thumbnail")
            if not thumb and entry_thumbs:
                last_t = entry_thumbs[-1]
                thumb = last_t.get("url") if isinstance(last_t, dict) else None
            if not thumb:
                thumb = f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"

            artist = (
                entry.get("channel")
                or entry.get("uploader")
                or channel_name
                or "YouTube"
            ).strip()

            videos.append(
                ChannelVideoItem(
                    id=str(vid),
                    title=title,
                    artist=artist,
                    thumbnail=thumb,
                    duration=duration,
                    duration_formatted=format_duration(duration),
                    source="youtube",
                    source_url=f"https://www.youtube.com/watch?v={vid}",
                    view_count=entry.get("view_count"),
                )
            )

        if not videos:
            raise ChannelExtractionError(
                "No public videos were found on this channel."
            )

        truncated = len(videos) > limit
        if truncated:
            videos = videos[:limit]

        result = ChannelResponse(
            channel_name=str(channel_name).strip(),
            channel_handle=channel_handle,
            channel_url=channel_url.removesuffix("/videos"),
            thumbnail=channel_thumb or (videos[0].thumbnail if videos else None),
            video_count=len(videos),
            truncated=truncated,
            limit=limit,
            videos=videos,
        )

        with self._lock:
            if len(self._cache) > 100:
                self._cache.clear()
            self._cache[cache_key] = (
                time.time() + settings.METADATA_CACHE_TTL_SECONDS,
                result,
            )

        return result


channel_service = ChannelService()
