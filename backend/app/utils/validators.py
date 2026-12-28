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


GOOGLE_DRIVE_HOSTS = {
    "drive.google.com",
    "www.drive.google.com",
}

_GDRIVE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{10,}$")


def validate_google_drive_folder_url(raw_url: str) -> tuple[str, str]:
    """Validate a Google Drive folder link and return (folder_id, normalized_url)."""
    if not raw_url or not isinstance(raw_url, str):
        raise InvalidURLError("Please paste a valid Google Drive folder link.")

    url = raw_url.strip()
    if not url:
        raise InvalidURLError("Please paste a valid Google Drive folder link.")

    if not re.match(r"^https?://", url, flags=re.IGNORECASE):
        if re.match(r"^(www\.)?drive\.google\.com/", url, flags=re.IGNORECASE):
            url = "https://" + url
        else:
            raise InvalidURLError(
                "Please paste a valid Google Drive folder URL (https://drive.google.com/drive/folders/...)."
            )

    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme.lower() not in ("http", "https") or host not in GOOGLE_DRIVE_HOSTS:
        raise InvalidURLError(
            "Link must be from drive.google.com (e.g. https://drive.google.com/drive/folders/...)."
        )

    folder_id: Optional[str] = None
    match = re.search(r"/folders/([A-Za-z0-9_-]{10,})", parsed.path)
    if match:
        folder_id = match.group(1)
    else:
        qs = parse_qs(parsed.query)
        candidate = qs.get("id", [None])[0]
        if candidate and _GDRIVE_ID_RE.match(candidate):
            folder_id = candidate

    if not folder_id:
        raise InvalidURLError(
            "Could not find a folder ID in that link. Open the folder in Google Drive and copy its URL."
        )

    normalized = f"https://drive.google.com/drive/folders/{folder_id}"
    return folder_id, normalized


_HANDLE_RE = re.compile(r"^@?[A-Za-z0-9._-]{2,100}$")
_CHANNEL_TABS = ("/videos", "/shorts", "/streams", "/releases", "/featured", "/playlists", "/podcasts")


def validate_and_normalize_channel_input(raw_input: str) -> str:
    """Accept a YouTube channel URL, @handle, or unique channel name and return its /videos URL."""
    if not raw_input or not isinstance(raw_input, str):
        raise InvalidURLError("Please enter a YouTube channel link or @handle.")

    value = raw_input.strip()
    if not value:
        raise InvalidURLError("Please enter a YouTube channel link or @handle.")

    # Direct @handle or bare unique channel name (no scheme, no slashes, no spaces)
    if "://" not in value and "/" not in value and " " not in value:
        if value.startswith("youtube.com") or value.startswith("www.youtube.com"):
            value = "https://" + value
        elif _HANDLE_RE.match(value):
            handle = value if value.startswith("@") else f"@{value}"
            return f"https://www.youtube.com/{handle}/videos"
        else:
            raise InvalidURLError(
                "Enter a valid YouTube channel URL or handle (e.g. @channelname)."
            )

    if not re.match(r"^https?://", value, flags=re.IGNORECASE):
        if re.match(r"^(www\.|m\.|music\.)?youtube\.com/", value, flags=re.IGNORECASE):
            value = "https://" + value
        else:
            raise InvalidURLError(
                "Enter a valid YouTube channel URL (youtube.com/@handle) or @handle."
            )

    parsed = urlparse(value)
    host = (parsed.hostname or "").lower()
    if parsed.scheme.lower() not in ("http", "https") or host not in YOUTUBE_HOSTS:
        raise InvalidURLError(
            "Please enter a YouTube channel URL (youtube.com/@handle, /channel/..., /c/..., or /user/...)."
        )

    if host in ("youtu.be", "www.youtu.be"):
        raise InvalidURLError(
            "That looks like a single video link. Use the 'Paste Link' tab for individual songs."
        )

    path = parsed.path.rstrip("/")
    if not path or path == "/":
        raise InvalidURLError("Please include a channel name or ID in the YouTube URL.")
    if path == "/watch" or path.startswith(("/shorts/", "/embed/", "/live/", "/v/")):
        raise InvalidURLError(
            "That looks like a single video link. Use the 'Paste Link' tab for individual songs."
        )

    # Check valid channel path formats
    is_channel_path = (
        path.startswith("/@")
        or path.startswith("/channel/")
        or path.startswith("/c/")
        or path.startswith("/user/")
    )
    if not is_channel_path:
        # Handle legacy single-segment custom URL like youtube.com/SomeChannel
        segments = [s for s in path.split("/") if s]
        if len(segments) == 1 and _HANDLE_RE.match(segments[0]):
            return f"https://www.youtube.com/@{segments[0].lstrip('@')}/videos"
        raise InvalidURLError(
            "Could not recognize that YouTube channel link. Try https://www.youtube.com/@handle."
        )

    # Strip trailing tab name and default to /videos for clean song listing
    for tab in _CHANNEL_TABS:
        if path.lower().endswith(tab):
            path = path[: -len(tab)]
            break

    return f"https://www.youtube.com{path}/videos"
