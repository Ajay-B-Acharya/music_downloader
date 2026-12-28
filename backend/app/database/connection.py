from typing import Generator
from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings


connect_args = {}
if settings.DATABASE_URL.startswith("sqlite"):
    connect_args["check_same_thread"] = False

engine = create_engine(
    settings.DATABASE_URL,
    connect_args=connect_args,
    pool_pre_ping=True,
    future=True,
)

# Enable foreign keys and WAL mode for SQLite reliability under concurrent access
if settings.DATABASE_URL.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.close()


SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
    expire_on_commit=False,
)


class Base(DeclarativeBase):
    pass


def init_db() -> None:
    # Ensure models are imported before creating tables
    from app.models import download, setting, track  # noqa: F401
    Base.metadata.create_all(bind=engine)
    _ensure_sqlite_columns()


def _ensure_sqlite_columns() -> None:
    """Safely add new Google Drive columns to existing local SQLite DBs."""
    if not settings.DATABASE_URL.startswith("sqlite"):
        return
    required = {
        "drive_file_id": "VARCHAR(128)",
        "drive_web_link": "TEXT",
        "drive_status": "VARCHAR(32)",
        "drive_error": "TEXT",
    }
    with engine.begin() as conn:
        rows = conn.exec_driver_sql("PRAGMA table_info(downloads)").fetchall()
        existing = {row[1] for row in rows}
        for col_name, col_type in required.items():
            if col_name not in existing:
                conn.exec_driver_sql(
                    f"ALTER TABLE downloads ADD COLUMN {col_name} {col_type}"
                )


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
