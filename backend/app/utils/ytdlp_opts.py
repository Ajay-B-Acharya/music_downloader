import logging
import os
from pathlib import Path
from typing import Any, Dict, Optional

from app.config import BASE_DIR, settings

logger = logging.getLogger(__name__)

_GENERATED_COOKIES_PATH = BASE_DIR / "data" / "ytdlp_cookies.txt"
_DEFAULT_COOKIES_PATHS = [
    BASE_DIR / "data" / "cookies.txt",
    BASE_DIR / "cookies.txt",
    BASE_DIR / "YTDLP_COOKIES_CONTENT",
    Path("/etc/secrets/cookies.txt"),
    Path("/etc/secrets/YTDLP_COOKIES_CONTENT"),
]
_written_content_hash: Optional[int] = None


def _copy_to_writable(source: Path) -> Optional[str]:
    """Copy a (potentially read-only /etc/secrets) cookies file to writable storage for yt-dlp."""
    global _written_content_hash
    try:
        content = source.read_text(encoding="utf-8")
        if not content.strip():
            return None
        content_hash = hash(content)
        if _written_content_hash != content_hash or not _GENERATED_COOKIES_PATH.is_file():
            _GENERATED_COOKIES_PATH.parent.mkdir(parents=True, exist_ok=True)
            _GENERATED_COOKIES_PATH.write_text(content, encoding="utf-8")
            try:
                os.chmod(_GENERATED_COOKIES_PATH, 0o600)
            except OSError:
                pass
            _written_content_hash = content_hash
        return str(_GENERATED_COOKIES_PATH)
    except OSError as exc:
        logger.warning("Could not read cookies file %s: %s", source, exc)
        return None


def resolve_cookies_file() -> Optional[str]:
    """Return path to a writable Netscape cookies.txt file from env vars or Render Secret Files."""
    global _written_content_hash

    if settings.YTDLP_COOKIES_CONTENT.strip():
        content = settings.YTDLP_COOKIES_CONTENT
        # Support single-line env vars with escaped newlines (\n)
        if "\\n" in content and "\n" not in content:
            content = content.replace("\\n", "\n")
        content_hash = hash(content)
        if _written_content_hash != content_hash or not _GENERATED_COOKIES_PATH.is_file():
            try:
                _GENERATED_COOKIES_PATH.parent.mkdir(parents=True, exist_ok=True)
                _GENERATED_COOKIES_PATH.write_text(content, encoding="utf-8")
                try:
                    os.chmod(_GENERATED_COOKIES_PATH, 0o600)
                except OSError:
                    pass
                _written_content_hash = content_hash
            except OSError as exc:
                logger.warning("Could not write YTDLP_COOKIES_CONTENT: %s", exc)
                return None
        return str(_GENERATED_COOKIES_PATH)

    if settings.YTDLP_COOKIES_FILE:
        candidate = Path(settings.YTDLP_COOKIES_FILE)
        if candidate.is_file():
            return _copy_to_writable(candidate)

    for candidate in _DEFAULT_COOKIES_PATHS:
        if candidate.is_file():
            return _copy_to_writable(candidate)

    return None


def apply_common_ydl_opts(opts: Dict[str, Any]) -> Dict[str, Any]:
    """Attach optional user-provided cookies configuration to a yt-dlp options dict."""
    cookies_file = resolve_cookies_file()
    if cookies_file:
        opts["cookiefile"] = cookies_file
    return opts


def format_ydl_error(raw_message: str) -> str:
    """Turn verbose yt-dlp error strings into clear, actionable messages."""
    msg = (raw_message or "").replace("ERROR:", "").strip()
    lower = msg.lower()
    if "sign in to confirm" in lower or "not a bot" in lower:
        return (
            "YouTube requested authentication for this server IP. "
            "Export your browser cookies to backend/data/cookies.txt (locally) "
            "or set YTDLP_COOKIES_CONTENT (on Render), or run the app locally."
        )
    return msg or "Video may be unavailable or private."
