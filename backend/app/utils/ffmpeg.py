import logging
import shutil
from functools import lru_cache
from pathlib import Path
from typing import Optional

from app.config import settings

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def get_ffmpeg_path() -> Optional[str]:
    """Locate ffmpeg binary from config override, system PATH, or imageio-ffmpeg."""
    if settings.FFMPEG_PATH:
        candidate = Path(settings.FFMPEG_PATH)
        if candidate.is_file():
            return str(candidate)

    system_ffmpeg = shutil.which("ffmpeg")
    if system_ffmpeg:
        return system_ffmpeg

    try:
        import imageio_ffmpeg  # type: ignore

        bundled = imageio_ffmpeg.get_ffmpeg_exe()
        if bundled and Path(bundled).is_file():
            return bundled
    except Exception as exc:
        logger.debug("imageio-ffmpeg lookup failed: %s", exc)

    return None


@lru_cache(maxsize=1)
def get_ffprobe_path() -> Optional[str]:
    """Locate ffprobe binary from config override, system PATH, or next to ffmpeg."""
    if settings.FFPROBE_PATH:
        candidate = Path(settings.FFPROBE_PATH)
        if candidate.is_file():
            return str(candidate)

    system_ffprobe = shutil.which("ffprobe")
    if system_ffprobe:
        return system_ffprobe

    ffmpeg_path = get_ffmpeg_path()
    if ffmpeg_path:
        sibling_name = "ffprobe.exe" if ffmpeg_path.lower().endswith(".exe") else "ffprobe"
        sibling = Path(ffmpeg_path).with_name(sibling_name)
        if sibling.is_file():
            return str(sibling)

    return None


def ffmpeg_available() -> bool:
    return get_ffmpeg_path() is not None
