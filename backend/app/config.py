from pathlib import Path
from typing import List
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "PulseAAC — YouTube to AAC 256 kbps Converter"
    APP_VERSION: str = "1.0.0"
    DEBUG: bool = False

    HOST: str = "127.0.0.1"
    PORT: int = 8000

    # Database: defaults to SQLite for zero-setup local runs; swap to PostgreSQL URL in production
    DATABASE_URL: str = f"sqlite:///{(BASE_DIR / 'data' / 'audio_converter.db').as_posix()}"

    # Storage directories
    STORAGE_DIR: Path = BASE_DIR / "storage"
    TEMP_DIR: Path = BASE_DIR / "temp"
    FRONTEND_DIR: Path = BASE_DIR.parent / "frontend"

    # Limits & cleanup
    MAX_DURATION_SECONDS: int = 3600 * 3  # 3 hours max per track
    MAX_CONCURRENT_DOWNLOADS: int = 3
    METADATA_CACHE_TTL_SECONDS: int = 600  # 10 minutes
    TEMP_FILE_MAX_AGE_SECONDS: int = 3600  # 1 hour
    RATE_LIMIT_REQUESTS_PER_MINUTE: int = 60

    # CORS
    CORS_ORIGINS: List[str] = ["*"]

    # Fixed output format & quality
    SUPPORTED_FORMATS: List[str] = ["aac"]
    SUPPORTED_BITRATES: List[int] = [256]
    DEFAULT_FORMAT: str = "aac"
    DEFAULT_BITRATE: int = 256

    # Optional explicit ffmpeg path override
    FFMPEG_PATH: str = ""
    FFPROBE_PATH: str = ""

    # Optional yt-dlp cookies configuration (user-provided cookies for authenticated sessions)
    YTDLP_COOKIES_FILE: str = ""
    YTDLP_COOKIES_CONTENT: str = ""

    # Google Drive integration (optional; supports files OR raw JSON env vars for cloud hosting)
    GOOGLE_SERVICE_ACCOUNT_FILE: str = ""
    GOOGLE_SERVICE_ACCOUNT_JSON: str = ""
    GOOGLE_OAUTH_CREDENTIALS_FILE: str = ""
    GOOGLE_OAUTH_CREDENTIALS_JSON: str = ""
    GOOGLE_OAUTH_TOKEN_FILE: Path = BASE_DIR / "data" / "gdrive_token.json"
    GOOGLE_OAUTH_REDIRECT_URI: str = ""

    def ensure_directories(self) -> None:
        self.STORAGE_DIR.mkdir(parents=True, exist_ok=True)
        self.TEMP_DIR.mkdir(parents=True, exist_ok=True)
        (BASE_DIR / "data").mkdir(parents=True, exist_ok=True)


settings = Settings()
settings.ensure_directories()
