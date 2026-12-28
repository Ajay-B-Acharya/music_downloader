import re
from typing import Optional
from urllib.parse import parse_qs, urlparse

YOUTUBE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be",
    "www.youtu.be",
    "youtube-nocookie.com",
    "www.youtube-nocookie.com",
}

_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")


class InvalidURLError(ValueError):
    """Raised when a submitted URL is malformed or unsupported."""


def extract_youtube_video_id(url: str) -> Optional[str]:
    try:
        parsed = urlparse(url)
    except Exception:
        return None
    host = (parsed.hostname or "").lower()
    if host in ("youtu.be", "www.youtu.be"):
        candidate = parsed.path.strip("/").split("/")[0]
        return candidate if _VIDEO_ID_RE.match(candidate) else None
    if host in YOUTUBE_HOSTS:
        if parsed.path == "/watch":
            qs = parse_qs(parsed.query)
            vid = qs.get("v", [None])[0]
            return vid if vid and _VIDEO_ID_RE.match(vid) else None
        for prefix in ("/shorts/", "/embed/", "/live/", "/v/"):
            if parsed.path.startswith(prefix):
                candidate = parsed.path[len(prefix):].split("/")[0]
                return candidate if _VIDEO_ID_RE.match(candidate) else None
    return None


def validate_and_normalize_url(raw_url: str) -> str:
    """Validate URL scheme/host and normalize YouTube video URLs."""
    if not raw_url or not isinstance(raw_url, str):
        raise InvalidURLError("Please enter a valid YouTube link.")

    url = raw_url.strip()
    if not url:
        raise InvalidURLError("Please enter a valid YouTube link.")

    if not re.match(r"^https?://", url, flags=re.IGNORECASE):
        # Allow users to paste "youtu.be/..." or "youtube.com/..." without scheme
        if re.match(r"^(www\.|m\.|music\.)?(youtube\.com|youtu\.be)/", url, flags=re.IGNORECASE):
            url = "https://" + url
        else:
            raise InvalidURLError("URL must start with https:// or http://.")

    parsed = urlparse(url)
    if parsed.scheme.lower() not in ("http", "https"):
        raise InvalidURLError("Only HTTP and HTTPS URLs are supported.")

    host = (parsed.hostname or "").lower()
    if not host:
        raise InvalidURLError("Invalid URL: missing hostname.")

    # Reject local/private hosts for SSRF safety
    if host in ("localhost", "127.0.0.1", "0.0.0.0", "::1") or host.startswith(("10.", "192.168.", "172.16.")):
        raise InvalidURLError("Private or local network URLs are not allowed.")

    if host not in YOUTUBE_HOSTS:
        raise InvalidURLError(
            "Please enter a valid YouTube URL (youtube.com, music.youtube.com, or youtu.be)."
        )

    video_id = extract_youtube_video_id(url)
    if not video_id:
        raise InvalidURLError(
            "Could not find a YouTube video ID in that link. Please paste a single video or Shorts URL."
        )

    return f"https://www.youtube.com/watch?v={video_id}"
