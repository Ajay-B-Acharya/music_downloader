import json
import logging
import re
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import yt_dlp
from sqlalchemy.orm import Session, joinedload

from app.config import settings
from app.database.connection import SessionLocal
from app.models.download import Download, DownloadStatus
from app.models.track import Track
from app.schemas.download import DownloadResponse
from app.services.conversion_service import ConversionError, conversion_service
from app.services.metadata_service import MetadataExtractionError, metadata_service
from app.utils.ffmpeg import get_ffmpeg_path
from app.utils.file_manager import (
    build_download_filename,
    format_duration,
    format_file_size,
    resolve_storage_path,
    safe_delete_file,
)
from app.utils.validators import InvalidURLError, extract_youtube_video_id, validate_and_normalize_url
from app.utils.ytdlp_opts import format_ydl_error, run_with_ytdlp_fallback

logger = logging.getLogger(__name__)

_ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;]*m")


class _DownloadCancelled(Exception):
    """Internal signal raised when a user cancels an active download."""


def _strip_ansi(text: Optional[str]) -> Optional[str]:
    if not text:
        return None
    return _ANSI_ESCAPE.sub("", str(text)).strip() or None


def _write_metadata_sidecar(
    download_id: str,
    info: dict,
    audio_format: str,
    bitrate: int,
    sample_rate: Optional[int],
    file_size: int,
) -> Optional[Path]:
    """Save one lightweight, minified JSON metadata+hashtags file per song in STORAGE_DIR."""
    payload: dict = {
        "id": info.get("source_id"),
        "url": info.get("source_url"),
        "title": info.get("title"),
        "artist": info.get("artist"),
        "channel": info.get("channel"),
        "album": info.get("album"),
        "duration": info.get("duration"),
        "upload_date": info.get("upload_date"),
        "view_count": info.get("view_count"),
        "like_count": info.get("like_count"),
        "thumbnail": info.get("thumbnail"),
        "categories": info.get("categories") or None,
        "tags": info.get("tags") or None,
        "hashtags": info.get("hashtags") or None,
        "description": info.get("full_description") or info.get("description"),
        "audio": {
            "format": audio_format,
            "bitrate": bitrate,
            "sample_rate": sample_rate,
            "size": file_size,
        },
    }
    # Strip empty/null keys to keep the JSON file as small as possible
    compact = {k: v for k, v in payload.items() if v is not None and v != ""}
    compact["audio"] = {k: v for k, v in compact["audio"].items() if v is not None}

    target = settings.STORAGE_DIR / f"{download_id}.json"
    tmp_target = settings.STORAGE_DIR / f"{download_id}.json.tmp"
    try:
        tmp_target.write_text(
            json.dumps(compact, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
        tmp_target.replace(target)
        return target
    except OSError as exc:
        safe_delete_file(tmp_target)
        logger.warning("Failed writing metadata JSON for %s: %s", download_id, exc)
        return None


def serialize_download(record: Download) -> DownloadResponse:
    track: Optional[Track] = record.track
    has_file = (
        record.status == DownloadStatus.COMPLETED
        and bool(record.file_path)
        and (resolve_storage_path(record.file_path) or Path("__missing__")).is_file()
    )
    return DownloadResponse(
        id=record.id,
        track_id=record.track_id,
        title=track.title if track else "Untitled Audio",
        artist=track.artist if track else "Unknown Artist",
        thumbnail=track.thumbnail if track else None,
        duration=track.duration if track else 0,
        duration_formatted=format_duration(track.duration if track else 0),
        source=track.source if track else "youtube",
        source_url=record.source_url,
        file_name=record.file_name,
        file_format=record.file_format,
        bitrate=record.bitrate,
        sample_rate=record.sample_rate,
        file_size=record.file_size,
        file_size_formatted=format_file_size(record.file_size),
        status=record.status,
        progress=round(float(record.progress or 0.0), 1),
        speed=record.speed,
        eta=record.eta,
        status_message=record.status_message,
        error_message=record.error_message,
        embed_metadata=record.embed_metadata,
        download_url=f"/api/audio/download/{record.id}/file" if has_file else None,
        stream_url=f"/api/audio/stream/{record.id}" if has_file else None,
        drive_file_id=record.drive_file_id,
        drive_web_link=record.drive_web_link,
        drive_status=record.drive_status,
        drive_error=record.drive_error,
        created_at=record.created_at,
        completed_at=record.completed_at,
    )


class DownloadManager:
    def __init__(self) -> None:
        self._executor = ThreadPoolExecutor(
            max_workers=settings.MAX_CONCURRENT_DOWNLOADS,
            thread_name_prefix="audio-dl",
        )
        self._cancel_events: Dict[str, threading.Event] = {}
        self._lock = threading.Lock()

    def _register_cancel_event(self, download_id: str) -> threading.Event:
        with self._lock:
            event = threading.Event()
            self._cancel_events[download_id] = event
            return event

    def _clear_cancel_event(self, download_id: str) -> None:
        with self._lock:
            self._cancel_events.pop(download_id, None)

    def _is_cancelled(self, download_id: str) -> bool:
        with self._lock:
            ev = self._cancel_events.get(download_id)
            return bool(ev and ev.is_set())

    def mark_stale_jobs_interrupted(self) -> None:
        """On server startup, recover jobs left in active state from a previous shutdown."""
        db = SessionLocal()
        try:
            active = (
                db.query(Download)
                .filter(
                    Download.status.in_(
                        [
                            DownloadStatus.PENDING,
                            DownloadStatus.DOWNLOADING,
                            DownloadStatus.PROCESSING,
                        ]
                    )
                )
                .all()
            )
            for job in active:
                job.status = DownloadStatus.FAILED
                job.status_message = "Interrupted"
                job.error_message = "Server restarted before this job completed. Click retry to restart."
                job.speed = None
                job.eta = None
            if active:
                db.commit()
        finally:
            db.close()

    def start_download(
        self,
        db: Session,
        raw_url: str,
        file_format: str,
        bitrate: int,
        embed_metadata: bool = True,
    ) -> Tuple[Download, bool]:
        """Create (or return an existing active/completed duplicate) download job."""
        normalized_url = validate_and_normalize_url(raw_url)
        info = metadata_service.extract_info(normalized_url)
        track = metadata_service.upsert_track(db, info)

        # Prevent duplicate simultaneous or identical completed downloads when file still exists
        existing = (
            db.query(Download)
            .options(joinedload(Download.track))
            .filter(
                Download.track_id == track.id,
                Download.file_format == file_format,
                Download.bitrate == (0 if file_format in ("wav", "flac") else bitrate),
                Download.status.in_(
                    [
                        DownloadStatus.PENDING,
                        DownloadStatus.DOWNLOADING,
                        DownloadStatus.PROCESSING,
                        DownloadStatus.COMPLETED,
                    ]
                ),
            )
            .order_by(Download.created_at.desc())
            .first()
        )
        if existing:
            if existing.status != DownloadStatus.COMPLETED:
                return existing, True
            if existing.file_path:
                resolved = resolve_storage_path(existing.file_path)
                if resolved and resolved.is_file():
                    return existing, True

        effective_bitrate = 0 if file_format in ("wav", "flac") else bitrate
        download_id = str(uuid.uuid4())
        job = Download(
            id=download_id,
            track_id=track.id,
            source_url=info["source_url"],
            file_name=build_download_filename(track.title, track.artist, file_format),
            file_format=file_format,
            bitrate=effective_bitrate,
            status=DownloadStatus.PENDING,
            progress=0.0,
            status_message="Queued for download...",
            embed_metadata=embed_metadata,
        )
        db.add(job)
        db.commit()
        db.refresh(job)
        # Ensure track relationship is populated
        _ = job.track

        self._register_cancel_event(download_id)
        self._executor.submit(self._run_job, download_id, info)
        return job, False

    def start_batch_downloads(
        self,
        db: Session,
        tracks: List[dict],
        file_format: str,
        bitrate: int,
    ) -> Tuple[List[Download], int, int]:
        """Queue multiple tracks immediately using channel metadata; workers fetch streams asynchronously."""
        queued_jobs: List[Download] = []
        skipped_duplicates = 0
        failed_count = 0
        effective_bitrate = 0 if file_format in ("wav", "flac") else bitrate

        for item in tracks:
            try:
                normalized_url = validate_and_normalize_url(item["url"])
            except InvalidURLError:
                failed_count += 1
                continue

            source_id = item.get("source_id") or extract_youtube_video_id(normalized_url)
            if not source_id:
                failed_count += 1
                continue

            track_info = {
                "source": "youtube",
                "source_id": str(source_id),
                "source_url": normalized_url,
                "title": (item.get("title") or "Untitled Audio").strip(),
                "artist": (item.get("artist") or "Unknown Artist").strip(),
                "album": None,
                "thumbnail": item.get("thumbnail"),
                "duration": int(item.get("duration") or 0),
            }
            track = metadata_service.upsert_track(db, track_info)

            existing = (
                db.query(Download)
                .options(joinedload(Download.track))
                .filter(
                    Download.track_id == track.id,
                    Download.file_format == file_format,
                    Download.bitrate == effective_bitrate,
                    Download.status.in_(
                        [
                            DownloadStatus.PENDING,
                            DownloadStatus.DOWNLOADING,
                            DownloadStatus.PROCESSING,
                            DownloadStatus.COMPLETED,
                        ]
                    ),
                )
                .order_by(Download.created_at.desc())
                .first()
            )
            if existing:
                if existing.status != DownloadStatus.COMPLETED:
                    skipped_duplicates += 1
                    continue
                if existing.file_path:
                    resolved = resolve_storage_path(existing.file_path)
                    if resolved and resolved.is_file():
                        skipped_duplicates += 1
                        continue

            download_id = str(uuid.uuid4())
            job = Download(
                id=download_id,
                track_id=track.id,
                source_url=normalized_url,
                file_name=build_download_filename(track.title, track.artist, file_format),
                file_format=file_format,
                bitrate=effective_bitrate,
                status=DownloadStatus.PENDING,
                progress=0.0,
                status_message="Queued for download...",
                embed_metadata=False,
            )
            db.add(job)
            db.commit()
            db.refresh(job)
            _ = job.track

            self._register_cancel_event(download_id)
            self._executor.submit(self._run_job, download_id, None)
            queued_jobs.append(job)

        return queued_jobs, skipped_duplicates, failed_count

    def retry_download(self, db: Session, download_id: str) -> Optional[Download]:
        job = (
            db.query(Download)
            .options(joinedload(Download.track))
            .filter(Download.id == download_id)
            .first()
        )
        if not job:
            return None
        if job.status in (
            DownloadStatus.PENDING,
            DownloadStatus.DOWNLOADING,
            DownloadStatus.PROCESSING,
        ):
            return job

        if job.file_path:
            safe_delete_file(resolve_storage_path(job.file_path))

        job.status = DownloadStatus.PENDING
        job.progress = 0.0
        job.speed = None
        job.eta = None
        job.error_message = None
        job.status_message = "Retrying download..."
        job.file_path = None
        job.file_size = 0
        job.completed_at = None
        db.commit()
        db.refresh(job)
        _ = job.track

        self._register_cancel_event(download_id)
        self._executor.submit(self._run_job, download_id, None)
        return job

    def cancel_download(self, db: Session, download_id: str) -> Optional[Download]:
        job = (
            db.query(Download)
            .options(joinedload(Download.track))
            .filter(Download.id == download_id)
            .first()
        )
        if not job:
            return None

        if job.status in (
            DownloadStatus.PENDING,
            DownloadStatus.DOWNLOADING,
            DownloadStatus.PROCESSING,
        ):
            with self._lock:
                ev = self._cancel_events.get(download_id)
                if ev:
                    ev.set()
            job.status = DownloadStatus.CANCELLED
            job.status_message = "Cancelled by user"
            job.speed = None
            job.eta = None
            db.commit()
            db.refresh(job)
            _ = job.track
        return job

    def delete_download(self, db: Session, download_id: str) -> bool:
        job = db.query(Download).filter(Download.id == download_id).first()
        if not job:
            return False

        # Cancel if currently active
        if job.status in (
            DownloadStatus.PENDING,
            DownloadStatus.DOWNLOADING,
            DownloadStatus.PROCESSING,
        ):
            with self._lock:
                ev = self._cancel_events.get(download_id)
                if ev:
                    ev.set()

        if job.file_path:
            safe_delete_file(resolve_storage_path(job.file_path))
        safe_delete_file(resolve_storage_path(f"{download_id}.json"))

        db.delete(job)
        db.commit()
        return True

    def list_downloads(self, db: Session, limit: int = 50, offset: int = 0) -> Tuple[List[Download], int]:
        total = db.query(Download).count()
        items = (
            db.query(Download)
            .options(joinedload(Download.track))
            .order_by(Download.created_at.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )
        return items, total

    def get_download(self, db: Session, download_id: str) -> Optional[Download]:
        return (
            db.query(Download)
            .options(joinedload(Download.track))
            .filter(Download.id == download_id)
            .first()
        )

    def _update_job(self, download_id: str, **fields) -> None:
        db = SessionLocal()
        try:
            job = db.query(Download).filter(Download.id == download_id).first()
            if not job:
                return
            for key, value in fields.items():
                setattr(job, key, value)
            db.commit()
        except Exception as exc:
            logger.debug("Failed to update job %s: %s", download_id, exc)
            db.rollback()
        finally:
            db.close()

    def _run_job(self, download_id: str, cached_info: Optional[dict]) -> None:
        temp_prefix = settings.TEMP_DIR / f"{download_id}_src"
        downloaded_source: Optional[Path] = None
        output_file: Optional[Path] = None
        last_update = [0.0]

        try:
            db = SessionLocal()
            try:
                job = (
                    db.query(Download)
                    .options(joinedload(Download.track))
                    .filter(Download.id == download_id)
                    .first()
                )
                if not job or self._is_cancelled(download_id):
                    return
                source_url = job.source_url
                target_format = job.file_format
                bitrate = job.bitrate or settings.DEFAULT_BITRATE
                embed_metadata = job.embed_metadata
                track_title = job.track.title if job.track else "Untitled Audio"
                track_artist = job.track.artist if job.track else "Unknown Artist"
                track_album = job.track.album if job.track else None
                thumbnail_url = job.track.thumbnail if job.track else None
            finally:
                db.close()

            if cached_info is None:
                self._update_job(
                    download_id,
                    status=DownloadStatus.DOWNLOADING,
                    progress=2.0,
                    status_message="Fetching audio stream info...",
                )
                cached_info = metadata_service.extract_info(source_url)
                track_title = cached_info["title"]
                track_artist = cached_info["artist"]
                track_album = cached_info.get("album")
                thumbnail_url = cached_info.get("thumbnail")

            if self._is_cancelled(download_id):
                raise _DownloadCancelled()

            self._update_job(
                download_id,
                status=DownloadStatus.DOWNLOADING,
                progress=3.0,
                status_message="Downloading audio stream...",
            )

            def progress_hook(d: dict) -> None:
                if self._is_cancelled(download_id):
                    raise _DownloadCancelled()
                status = d.get("status")
                now = time.time()
                if status == "downloading":
                    # Throttle DB writes to avoid excessive I/O
                    if now - last_update[0] < 0.35:
                        return
                    last_update[0] = now
                    total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                    downloaded = d.get("downloaded_bytes") or 0
                    pct = (downloaded / total * 78.0) + 3.0 if total > 0 else 25.0
                    pct = max(3.0, min(81.0, pct))
                    self._update_job(
                        download_id,
                        status=DownloadStatus.DOWNLOADING,
                        progress=round(pct, 1),
                        speed=_strip_ansi(d.get("_speed_str")),
                        eta=_strip_ansi(d.get("_eta_str")),
                        status_message="Downloading audio stream...",
                    )
                elif status == "finished":
                    self._update_job(
                        download_id,
                        status=DownloadStatus.PROCESSING,
                        progress=84.0,
                        speed=None,
                        eta=None,
                        status_message=f"Converting to {target_format.upper()}...",
                    )

            ffmpeg_bin = get_ffmpeg_path()
            base_opts = {
                "format": "bestaudio/best",
                "outtmpl": f"{temp_prefix}.%(ext)s",
                "noplaylist": True,
                "quiet": True,
                "no_warnings": True,
                "progress_hooks": [progress_hook],
                "socket_timeout": 30,
                "retries": 3,
                "fragment_retries": 3,
            }
            if ffmpeg_bin:
                base_opts["ffmpeg_location"] = ffmpeg_bin

            def _download(opts: dict) -> None:
                with yt_dlp.YoutubeDL(opts) as ydl:
                    ydl.download([source_url])

            run_with_ytdlp_fallback(base_opts, _download, label=f"download:{download_id[:8]}")

            if self._is_cancelled(download_id):
                raise _DownloadCancelled()

            # Locate the downloaded temp source file
            candidates = sorted(
                settings.TEMP_DIR.glob(f"{download_id}_src.*"),
                key=lambda p: p.stat().st_size if p.is_file() else 0,
                reverse=True,
            )
            candidates = [c for c in candidates if not c.name.endswith(".part")]
            if not candidates:
                raise ConversionError("Audio stream download produced no output file.")
            downloaded_source = candidates[0]

            self._update_job(
                download_id,
                status=DownloadStatus.PROCESSING,
                progress=88.0,
                speed=None,
                eta=None,
                status_message=f"Converting to {target_format.upper()} with FFmpeg...",
            )

            stored_name = f"{download_id}.{target_format}"
            output_file = settings.STORAGE_DIR / stored_name
            final_display_name = build_download_filename(track_title, track_artist, target_format)

            _, sample_rate = conversion_service.convert(
                input_path=downloaded_source,
                output_path=output_file,
                target_format=target_format,
                bitrate=bitrate,
                metadata={
                    "title": track_title,
                    "artist": track_artist,
                    "album": track_album or "",
                },
                embed_metadata=embed_metadata,
                thumbnail_url=thumbnail_url,
                temp_dir=settings.TEMP_DIR,
            )

            if self._is_cancelled(download_id):
                safe_delete_file(output_file)
                raise _DownloadCancelled()

            file_size = output_file.stat().st_size
            _write_metadata_sidecar(
                download_id=download_id,
                info=cached_info,
                audio_format=target_format,
                bitrate=bitrate,
                sample_rate=sample_rate,
                file_size=file_size,
            )
            self._update_job(
                download_id,
                status=DownloadStatus.COMPLETED,
                progress=100.0,
                speed=None,
                eta=None,
                file_name=final_display_name,
                file_path=stored_name,
                file_size=file_size,
                sample_rate=sample_rate,
                status_message="Ready to play and download",
                error_message=None,
                completed_at=datetime.now(timezone.utc),
            )
            logger.info("Completed download %s -> %s (%d bytes)", download_id, final_display_name, file_size)

            # Optional auto-upload to Google Drive when configured and enabled
            from app.services.drive_service import drive_service

            drive_service.maybe_auto_upload(download_id)

        except _DownloadCancelled:
            logger.info("Download cancelled: %s", download_id)
            if output_file:
                safe_delete_file(output_file)
            self._update_job(
                download_id,
                status=DownloadStatus.CANCELLED,
                speed=None,
                eta=None,
                status_message="Cancelled by user",
            )
        except (MetadataExtractionError, ConversionError, yt_dlp.utils.DownloadError) as exc:
            msg = format_ydl_error(str(exc))
            logger.warning("Download failed (%s): %s", download_id, msg)
            if output_file:
                safe_delete_file(output_file)
            self._update_job(
                download_id,
                status=DownloadStatus.FAILED,
                speed=None,
                eta=None,
                status_message="Download failed",
                error_message=msg or "Failed to download or convert this track.",
            )
        except Exception as exc:
            logger.exception("Unexpected error during download %s", download_id)
            if output_file:
                safe_delete_file(output_file)
            self._update_job(
                download_id,
                status=DownloadStatus.FAILED,
                speed=None,
                eta=None,
                status_message="Download failed",
                error_message=f"Unexpected error: {exc}",
            )
        finally:
            self._clear_cancel_event(download_id)
            # Clean up all temporary files belonging to this job
            for leftover in settings.TEMP_DIR.glob(f"{download_id}*"):
                safe_delete_file(leftover)

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)


download_manager = DownloadManager()
