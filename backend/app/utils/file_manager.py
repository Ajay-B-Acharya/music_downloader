import logging
import re
import time
from pathlib import Path
from typing import Optional

from app.config import settings

logger = logging.getLogger(__name__)

_INVALID_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
_MULTISPACE = re.compile(r"\s+")

MIME_TYPES = {
    "mp3": "audio/mpeg",
    "m4a": "audio/mp4",
    "aac": "audio/aac",
    "wav": "audio/wav",
    "flac": "audio/flac",
    "opus": "audio/ogg; codecs=opus",
}


def sanitize_filename(name: str, max_length: int = 120) -> str:
    """Create a safe, cross-platform filename without path separators."""
    cleaned = _INVALID_CHARS.sub(" ", name or "audio")
    cleaned = _MULTISPACE.sub(" ", cleaned).strip(" ._-")
    if not cleaned:
        cleaned = "audio"
    if len(cleaned) > max_length:
        cleaned = cleaned[:max_length].rstrip(" ._-")
    return cleaned


def build_download_filename(title: str, artist: str | None, extension: str) -> str:
    ext = extension.lower().lstrip(".")
    safe_title = sanitize_filename(title, max_length=95)
    if artist and artist.lower() not in ("unknown artist", "unknown") and artist.lower() not in safe_title.lower():
        safe_artist = sanitize_filename(artist, max_length=45)
        return f"{safe_artist} - {safe_title}.{ext}"
    return f"{safe_title}.{ext}"


def format_duration(seconds: int | float | None) -> str:
    if not seconds or seconds < 0:
        return "0:00"
    total = int(round(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def format_file_size(num_bytes: int | None) -> str:
    if not num_bytes or num_bytes <= 0:
        return "—"
    value = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024.0 or unit == "GB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024.0
    return f"{value:.1f} GB"


def resolve_storage_path(relative_or_name: str) -> Optional[Path]:
    """Safely resolve a stored audio file strictly inside STORAGE_DIR."""
    if not relative_or_name:
        return None
    storage_root = settings.STORAGE_DIR.resolve()
    candidate = Path(relative_or_name)
    if not candidate.is_absolute():
        candidate = storage_root / candidate
    try:
        resolved = candidate.resolve(strict=False)
        resolved.relative_to(storage_root)
    except (ValueError, OSError):
        logger.warning("Blocked unsafe storage path access: %s", relative_or_name)
        return None
    return resolved


def safe_delete_file(path: Path | str | None) -> bool:
    if not path:
        return False
    try:
        p = Path(path)
        if p.is_file():
            p.unlink()
            return True
    except OSError as exc:
        logger.warning("Failed to delete file %s: %s", path, exc)
    return False


def cleanup_temp_files(max_age_seconds: int | None = None) -> int:
    """Remove stale files inside TEMP_DIR older than max_age_seconds."""
    age_limit = settings.TEMP_FILE_MAX_AGE_SECONDS if max_age_seconds is None else max_age_seconds
    now = time.time()
    removed = 0
    temp_root = settings.TEMP_DIR
    if not temp_root.exists():
        return 0
    for item in temp_root.iterdir():
        if item.name == ".gitkeep":
            continue
        try:
            if item.is_file() and (now - item.stat().st_mtime) >= age_limit:
                item.unlink()
                removed += 1
        except OSError as exc:
            logger.debug("Temp cleanup skipped %s: %s", item, exc)
    return removed
