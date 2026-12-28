import logging
import threading
import time
from typing import Dict, List, Tuple

import yt_dlp

from app.config import settings
from app.schemas.audio import SearchResultItem
from app.utils.file_manager import format_duration
from app.utils.ytdlp_opts import apply_common_ydl_opts, format_ydl_error, temporary_cookies_file

logger = logging.getLogger(__name__)


class SearchService:
    def __init__(self) -> None:
        self._cache: Dict[str, Tuple[float, List[SearchResultItem]]] = {}
        self._lock = threading.Lock()

    def search(self, query: str, limit: int = 8) -> List[SearchResultItem]:
        cleaned = (query or "").strip()
        if not cleaned:
            return []
        limit = max(1, min(limit, 15))
        cache_key = f"{limit}:{cleaned.lower()}"

        with self._lock:
            entry = self._cache.get(cache_key)
            if entry and time.time() < entry[0]:
                return list(entry[1])

        ydl_opts = {
            "quiet": True,
            "no_warnings": True,
            "extract_flat": True,
            "skip_download": True,
            "socket_timeout": 15,
        }

        try:
            with temporary_cookies_file() as cookie_path:
                apply_common_ydl_opts(ydl_opts, cookies_file=cookie_path)
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    data = ydl.extract_info(f"ytsearch{limit}:{cleaned}", download=False)
        except Exception as exc:
            logger.warning("YouTube search failed for '%s': %s", cleaned, exc)
            raise RuntimeError(format_ydl_error(str(exc))) from exc

        results: List[SearchResultItem] = []
        for entry in (data or {}).get("entries") or []:
            if not isinstance(entry, dict):
                continue
            vid = entry.get("id")
            if not vid:
                continue
            duration = int(entry.get("duration") or 0)
            thumbnails = entry.get("thumbnails") or []
            thumb = entry.get("thumbnail")
            if not thumb and thumbnails:
                last = thumbnails[-1]
                thumb = last.get("url") if isinstance(last, dict) else None
            if not thumb:
                thumb = f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
            url = entry.get("url") or f"https://www.youtube.com/watch?v={vid}"
            if not url.startswith("http"):
                url = f"https://www.youtube.com/watch?v={vid}"

            results.append(
                SearchResultItem(
                    id=str(vid),
                    title=(entry.get("title") or "Untitled").strip(),
                    artist=(entry.get("channel") or entry.get("uploader") or "YouTube").strip(),
                    thumbnail=thumb,
                    duration=duration,
                    duration_formatted=format_duration(duration),
                    source="youtube",
                    source_url=url,
                    view_count=entry.get("view_count"),
                )
            )

        with self._lock:
            if len(self._cache) > 200:
                self._cache.clear()
            self._cache[cache_key] = (
                time.time() + settings.METADATA_CACHE_TTL_SECONDS,
                list(results),
            )

        return results


search_service = SearchService()
