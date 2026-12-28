import logging
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from typing import Deque, Dict

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.audio import router as audio_router
from app.api.downloads import router as downloads_router
from app.api.drive import router as drive_router
from app.config import settings
from app.database.connection import init_db
from app.services.download_service import download_manager
from app.utils.ffmpeg import ffmpeg_available, get_ffmpeg_path
from app.utils.file_manager import cleanup_temp_files
from app.utils.ytdlp_opts import detect_js_runtime, resolve_cookies_file

logging.basicConfig(
    level=logging.DEBUG if settings.DEBUG else logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings.ensure_directories()
    init_db()
    removed = cleanup_temp_files(max_age_seconds=0)
    if removed:
        logger.info("Cleaned up %d stale temporary file(s) on startup.", removed)
    download_manager.mark_stale_jobs_interrupted()
    logger.info(
        "FFmpeg status: %s",
        get_ffmpeg_path() if ffmpeg_available() else "NOT FOUND",
    )
    logger.info(
        "yt-dlp cookies loaded: %s",
        bool(resolve_cookies_file()),
    )
    logger.info(
        "yt-dlp JS runtime: %s",
        detect_js_runtime() or "NOT FOUND",
    )
    yield
    download_manager.shutdown()


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Simple sliding-window rate limiter for API mutations/fetches
_rate_buckets: Dict[str, Deque[float]] = defaultdict(deque)
_EXEMPT_PREFIXES = ("/api/health", "/api/audio/stream/", "/api/audio/download/")


@app.middleware("http")
async def rate_limit_middleware(request: Request, call_next):
    path = request.url.path
    if path.startswith("/api/") and not any(path.startswith(p) for p in _EXEMPT_PREFIXES):
        client_ip = request.client.host if request.client else "unknown"
        now = time.monotonic()
        bucket = _rate_buckets[client_ip]
        while bucket and now - bucket[0] > 60.0:
            bucket.popleft()
        if len(bucket) >= settings.RATE_LIMIT_REQUESTS_PER_MINUTE:
            return JSONResponse(
                status_code=429,
                content={"detail": "Too many requests. Please wait a moment and try again."},
            )
        bucket.append(now)
    return await call_next(request)


@app.get("/api/health", tags=["Health"])
def health_check():
    return {
        "status": "ok",
        "app": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "ffmpeg_available": ffmpeg_available(),
    }


app.include_router(audio_router)
app.include_router(downloads_router)
app.include_router(drive_router)

# Serve frontend static assets from the same origin
if settings.FRONTEND_DIR.exists():
    app.mount(
        "/assets",
        StaticFiles(directory=str(settings.FRONTEND_DIR)),
        name="frontend-assets",
    )

    @app.get("/", include_in_schema=False)
    def serve_index():
        return FileResponse(settings.FRONTEND_DIR / "index.html")

    @app.get("/{file_name:path}", include_in_schema=False)
    def serve_static_fallback(file_name: str):
        if file_name.startswith("api/"):
            return JSONResponse(status_code=404, content={"detail": "Not found"})
        candidate = (settings.FRONTEND_DIR / file_name).resolve()
        try:
            candidate.relative_to(settings.FRONTEND_DIR.resolve())
            if candidate.is_file():
                return FileResponse(candidate)
        except ValueError:
            pass
        return FileResponse(settings.FRONTEND_DIR / "index.html")
