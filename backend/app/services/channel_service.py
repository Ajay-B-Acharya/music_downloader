import logging
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional, Tuple

import yt_dlp

from app.config import settings
from app.schemas.audio import ChannelResponse, ChannelVideoItem
from app.utils.file_manager import format_duration
from app.utils.validators import validate_and_normalize_channel_input
from app.utils.ytdlp_opts import apply_common_ydl_opts, format_ydl_error, temporary_cookies_file

logger = logging.getLogger(__name__)

_SKIP_TITLES = {"[private video]", "[deleted video]"}


class ChannelExtractionError(RuntimeError):
    """Raised when a YouTube channel or its videos cannot be fetched."""


class ChannelService:
    def __init__(self) -> None:
        self._cache: Dict[str, Tuple[float, ChannelResponse]] = {}
        self._jobs: Dict[str, Dict[str, Any]] = {}
        self._executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="channel-fetch")
        self._lock = threading.Lock()

    def _prune_old_jobs(self) -> None:
        cutoff = time.time() - 900  # Keep job results for 15 minutes
        stale = [jid for jid, job in self._jobs.items() if job.get("updated_at", 0) < cutoff]
        for jid in stale:
            self._jobs.pop(jid, None)

    def start_fetch_job(self, raw_input: str, limit: Optional[int] = None) -> Dict[str, Any]:
        # Validate immediately so bad inputs fail with 400 right away
        normalized_url = validate_and_normalize_channel_input(raw_input)
        job_id = str(uuid.uuid4())
        now = time.time()
        record: Dict[str, Any] = {
            "job_id": job_id,
            "status": "FETCHING",
            "channel_url": normalized_url.removesuffix("/videos"),
            "started_at": now,
            "updated_at": now,
            "elapsed_seconds": 0,
            "result": None,
            "error": None,
        }
        with self._lock:
            self._prune_old_jobs()
            self._jobs[job_id] = record

        def _worker() -> None:
            try:
                res = self.fetch_channel(normalized_url, limit=limit)
                with self._lock:
                    if job_id in self._jobs:
                        self._jobs[job_id]["status"] = "COMPLETED"
                        self._jobs[job_id]["result"] = res.model_dump()
                        self._jobs[job_id]["updated_at"] = time.time()
                        self._jobs[job_id]["elapsed_seconds"] = int(time.time() - now)
            except Exception as exc:
                with self._lock:
                    if job_id in self._jobs:
                        self._jobs[job_id]["status"] = "FAILED"
                        self._jobs[job_id]["error"] = str(exc) or "Could not fetch channel."
                        self._jobs[job_id]["updated_at"] = time.time()
                        self._jobs[job_id]["elapsed_seconds"] = int(time.time() - now)

        self._executor.submit(_worker)
        return dict(record)

    def get_fetch_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return None
            out = dict(job)
            if out["status"] == "FETCHING":
                out["elapsed_seconds"] = int(time.time() - out["started_at"])
            return out

    def fetch_channel(self, raw_input: str, limit: Optional[int] = None) -> ChannelResponse:
        channel_url = validate_and_normalize_channel_input(raw_input)
        effective_limit = max(1, limit) if limit is not None else None
        cache_key = f"{effective_limit or 'all'}:{channel_url.lower()}"

        with self._lock:
            entry = self._cache.get(cache_key)
            if entry and time.time() < entry[0]:
                return entry[1]

        ydl_opts: dict = {
            "quiet": True,
            "no_warnings": True,
            "extract_flat": "in_playlist",
            "skip_download": True,
            "socket_timeout": 45,
            "ignoreerrors": True,
        }
        if effective_limit is not None:
            # Fetch limit + 1 to detect whether more videos exist beyond the requested cap
            ydl_opts["playlistend"] = effective_limit + 1

        try:
            with temporary_cookies_file() as cookie_path:
                apply_common_ydl_opts(ydl_opts, cookies_file=cookie_path)
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    data = ydl.extract_info(channel_url, download=False)
        except yt_dlp.utils.DownloadError as exc:
            msg = format_ydl_error(str(exc))
            logger.warning("yt-dlp channel error for %s: %s", channel_url, msg)
            raise ChannelExtractionError(f"Could not fetch channel: {msg}") from exc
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

        truncated = effective_limit is not None and len(videos) > effective_limit
        if truncated and effective_limit is not None:
            videos = videos[:effective_limit]

        result = ChannelResponse(
            channel_name=str(channel_name).strip(),
            channel_handle=channel_handle,
            channel_url=channel_url.removesuffix("/videos"),
            thumbnail=channel_thumb or (videos[0].thumbnail if videos else None),
            video_count=len(videos),
            truncated=truncated,
            limit=effective_limit,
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
