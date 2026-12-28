import logging
import os
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple, TypeVar

import yt_dlp

from app.config import BASE_DIR, settings

logger = logging.getLogger(__name__)

T = TypeVar("T")

_GENERATED_COOKIES_PATH = BASE_DIR / "data" / "ytdlp_cookies.txt"
_DEFAULT_COOKIES_PATHS = [
    BASE_DIR / "data" / "cookies.txt",
    BASE_DIR / "cookies.txt",
    BASE_DIR / "YTDLP_COOKIES_CONTENT",
    Path("/etc/secrets/cookies.txt"),
    Path("/etc/secrets/YTDLP_COOKIES_CONTENT"),
]
_written_content_hash: Optional[int] = None

# Errors that often succeed when switching YouTube player clients or toggling cookies
_RETRYABLE_ERROR_MARKERS = (
    "the page needs to be reloaded",
    "no player url available",
    "cannot identify player",
    "requested format is not available",
    "only images are available",
    "sign in to confirm",
    "not a bot",
    "unplayable",
    "sabr",
    "signature solving failed",
    "n challenge solving failed",
)


def _read_cookies_content() -> Optional[str]:
    """Read raw Netscape cookies text from env vars, configured file, or Render Secret Files."""
    if settings.YTDLP_COOKIES_CONTENT.strip():
        content = settings.YTDLP_COOKIES_CONTENT
        # Support single-line env vars with escaped newlines (\n)
        if "\\n" in content and "\n" not in content:
            content = content.replace("\\n", "\n")
        return content

    candidates: List[Path] = []
    if settings.YTDLP_COOKIES_FILE:
        candidates.append(Path(settings.YTDLP_COOKIES_FILE))
    candidates.extend(_DEFAULT_COOKIES_PATHS)

    for candidate in candidates:
        if candidate.is_file():
            try:
                content = candidate.read_text(encoding="utf-8")
                if content.strip():
                    return content
            except OSError as exc:
                logger.warning("Could not read cookies file %s: %s", candidate, exc)

    return None


def _write_cookies_file(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def resolve_cookies_file() -> Optional[str]:
    """Return path to a writable Netscape cookies.txt file from env vars or Render Secret Files."""
    global _written_content_hash
    content = _read_cookies_content()
    if not content:
        return None

    content_hash = hash(content)
    if _written_content_hash != content_hash or not _GENERATED_COOKIES_PATH.is_file():
        try:
            _write_cookies_file(_GENERATED_COOKIES_PATH, content)
            _written_content_hash = content_hash
        except OSError as exc:
            logger.warning("Could not write cookies file %s: %s", _GENERATED_COOKIES_PATH, exc)
            return None
    return str(_GENERATED_COOKIES_PATH)


@contextmanager
def temporary_cookies_file() -> Iterator[Optional[str]]:
    """Yield an isolated per-call copy of cookies.txt so yt-dlp cannot mutate or race the source."""
    content = _read_cookies_content()
    if not content:
        yield None
        return

    fd, tmp_name = tempfile.mkstemp(prefix="ytdlp_cookies_", suffix=".txt", dir=str(settings.TEMP_DIR))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
        try:
            os.chmod(tmp_path, 0o600)
        except OSError:
            pass
        yield str(tmp_path)
    finally:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass


def detect_js_runtime() -> Optional[str]:
    """Return the first available JS runtime supported by yt-dlp."""
    for runtime in ("deno", "node", "bun"):
        if shutil.which(runtime):
            return runtime
    return None


def apply_common_ydl_opts(opts: Dict[str, Any], cookies_file: Optional[str] = None) -> Dict[str, Any]:
    """Attach cookies and JS runtime configuration to a yt-dlp options dict."""
    if cookies_file:
        opts["cookiefile"] = cookies_file

    # Deno is enabled by default in yt-dlp; explicitly opt into Node/Bun if Deno isn't installed
    runtime = detect_js_runtime()
    if runtime and runtime != "deno":
        opts.setdefault("js_runtimes", {runtime: {}})

    return opts


def _is_retryable_ydl_error(exc: Exception) -> bool:
    lower = str(exc).lower()
    return any(marker in lower for marker in _RETRYABLE_ERROR_MARKERS)


def _merge_player_clients(base_opts: Dict[str, Any], clients: List[str]) -> Dict[str, Any]:
    opts = dict(base_opts)
    extractor_args = dict(opts.get("extractor_args") or {})
    yt_args = dict(extractor_args.get("youtube") or {})
    yt_args["player_client"] = clients
    extractor_args["youtube"] = yt_args
    opts["extractor_args"] = extractor_args
    return opts


def run_with_ytdlp_fallback(
    base_opts: Dict[str, Any],
    operation: Callable[[Dict[str, Any]], T],
    label: str = "yt-dlp",
) -> T:
    """Execute a yt-dlp operation with isolated cookies and YouTube player_client fallbacks."""
    has_cookies = bool(_read_cookies_content())
    attempts: List[Tuple[str, bool, Optional[List[str]]]] = (
        [
            ("authed-default", True, None),
            ("authed-web-fallback", True, ["web_safari", "web_embedded", "web", "mweb"]),
            ("anon-jsless-fallback", False, ["visionos", "android_vr"]),
        ]
        if has_cookies
        else [
            ("anon-default", False, None),
            ("anon-jsless-fallback", False, ["visionos", "android_vr"]),
        ]
    )

    first_error: Optional[Exception] = None
    for idx, (name, use_cookies, player_clients) in enumerate(attempts):
        opts = dict(base_opts)
        if player_clients:
            opts = _merge_player_clients(opts, player_clients)

        try:
            if use_cookies:
                with temporary_cookies_file() as cookie_path:
                    apply_common_ydl_opts(opts, cookies_file=cookie_path)
                    return operation(opts)
            else:
                apply_common_ydl_opts(opts, cookies_file=None)
                return operation(opts)
        except yt_dlp.utils.DownloadError as exc:
            if first_error is None:
                first_error = exc
            if idx + 1 < len(attempts) and _is_retryable_ydl_error(exc):
                logger.warning(
                    "%s attempt '%s' failed (%s); retrying with fallback...",
                    label,
                    name,
                    str(exc).replace("ERROR:", "").strip().splitlines()[0],
                )
                continue
            raise first_error from exc

    assert first_error is not None
    raise first_error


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
    if "the page needs to be reloaded" in lower or "no player url available" in lower:
        return (
            "YouTube rejected the playback session or did not return a player configuration. "
            "Your cookies may be expired or flagged—try re-exporting fresh cookies.txt "
            "from an incognito/logged-in session and ensure Deno/yt-dlp-ejs are available."
        )
    return msg or "Video may be unavailable or private."
