# PulseMP3 — YouTube to MP3 & Audio Converter

A clean, modular web app for extracting, converting, previewing, and downloading audio from YouTube links, modeled after a layered FastAPI audio service architecture.

## Features

- **Paste Link, Search, or Entire Channel** — Paste a single YouTube link, search by song name, or paste a channel link / `@handle` to list all songs with both individual **Download** and one-click **Download All** buttons.
- **Rich Track Preview** — Displays thumbnail, title, artist/channel, duration, and view count before conversion.
- **Fixed High-Quality Output** — Converts directly to **AAC 256 kbps** (`.aac`) with no extra format clutter.
- **Google Drive Folder Integration** — Paste a Google Drive folder link directly in the UI, optionally enable auto-save, and upload converted songs with one click via Google Drive API v3.
- **Real-Time Download Manager** — Background job queue with live progress, speed, ETA, cancellation, retry, duplicate detection, and history statuses (`PENDING`, `DOWNLOADING`, `PROCESSING`, `COMPLETED`, `FAILED`, `CANCELLED`).
- **Built-In Preview Player** — Sticky HTML5 audio player with range-request seeking, volume control, mute, and one-click file saving.
- **Safe Storage & Cleanup** — UUID filenames on disk, path-traversal protection, automatic temporary file cleanup, URL validation, and lightweight API rate limiting.
- **Zero-Setup FFmpeg** — Auto-detects system FFmpeg or uses the bundled binary from `imageio-ffmpeg`.

## Project Structure

```text
├── backend/
│   ├── app/
│   │   ├── main.py                  # FastAPI app, lifespan cleanup, rate limit, static mount
│   │   ├── config.py                # Env-driven settings (SQLite default, PostgreSQL-ready)
│   │   ├── api/
│   │   │   ├── audio.py             # /formats, /metadata, /search, /stream
│   │   │   └── downloads.py         # /download, /downloads, /status, /file, /cancel, /retry, DELETE
│   │   ├── services/
│   │   │   ├── metadata_service.py  # yt-dlp metadata extraction + TTL cache
│   │   │   ├── search_service.py    # yt-dlp search + TTL cache
│   │   │   ├── conversion_service.py# FFmpeg conversion + Mutagen tagging/cover art
│   │   │   └── download_service.py  # Background download queue & status tracking
│   │   ├── models/                  # SQLAlchemy ORM models (Track, Download)
│   │   ├── schemas/                 # Pydantic request/response schemas
│   │   ├── database/connection.py   # Engine & session setup
│   │   └── utils/                   # FFmpeg discovery, file safety, URL validation
│   ├── storage/                     # Converted audio files (gitignored)
│   ├── temp/                        # Temporary downloads (gitignored)
│   ├── data/                        # SQLite DB (gitignored)
│   └── requirements.txt
├── frontend/
│   ├── index.html
│   ├── styles.css
│   └── js/
│       ├── api.js
│       ├── player.js
│       └── app.js
└── start.bat                        # Windows one-click launch script
```

## Quick Start (Windows)

### Option 1: One-click
Double-click [`start.bat`](./start.bat). It creates `.venv`, installs dependencies, opens `http://127.0.0.1:8000`, and starts the server.

### Option 2: Manual
```powershell
python -m venv .venv
.\.venv\Scripts\pip.exe install -r backend\requirements.txt
cd backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Then open **http://127.0.0.1:8000** in your browser.

## REST API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/health` | Service & FFmpeg status |
| `GET` | `/api/audio/formats` | Fixed output spec (`aac`, `256 kbps`) |
| `GET` | `/api/audio/metadata?url={url}` | Validate URL and fetch track metadata |
| `GET` | `/api/audio/search?q={query}&limit=8` | Search YouTube for tracks |
| `GET` | `/api/audio/channel?q={url_or_handle}&limit=100` | Fetch songs from a YouTube channel link or `@handle` |
| `POST` | `/api/audio/download` | Start download & conversion job |
| `POST` | `/api/audio/download/batch` | Queue multiple tracks (e.g. entire channel) immediately |
| `GET` | `/api/audio/downloads` | List download history |
| `GET` | `/api/audio/download/{id}/status` | Live job progress & status |
| `GET` | `/api/audio/download/{id}/file` | Download converted file as attachment |
| `GET` | `/api/audio/stream/{id}` | Stream converted audio (supports Range seeking) |
| `POST` | `/api/audio/download/{id}/cancel` | Cancel an active job |
| `POST` | `/api/audio/download/{id}/retry` | Retry a failed or cancelled job |
| `DELETE` | `/api/audio/download/{id}` | Delete job record and stored file |
| `GET` | `/api/drive/status` | Google Drive auth & saved folder status |
| `POST` | `/api/drive/folder` | Validate and save pasted Google Drive folder link |
| `DELETE` | `/api/drive/folder` | Clear saved Google Drive folder link |
| `POST` | `/api/drive/auth/url` | Start Google OAuth sign-in flow |
| `POST` | `/api/drive/upload/{id}` | Upload a converted `.aac` track to the saved Drive folder |

## Google Drive Setup (Optional)

Because Google Drive requires authorization to upload files, paste your destination folder link in the UI **and** place one of the following in `backend/data/` (both are gitignored):

- **Option A — OAuth 2.0 (Personal Google Drive)**
  1. In Google Cloud Console, enable the **Google Drive API**.
  2. Create an **OAuth Client ID** (*Web application*) with authorized redirect URI: `http://127.0.0.1:8000/api/drive/auth/callback`.
  3. Download the JSON file and save it as `backend/data/client_secret.json`.
  4. Refresh the app and click **Connect Google**.
- **Option B — Service Account**
  1. Enable the **Google Drive API** and create a Service Account JSON key.
  2. Save it as `backend/data/service_account.json`.
  3. Share your target Google Drive folder as **Editor** with the service account's email address (shown in the app UI).
  4. Paste the folder link into the **Save directly to Google Drive** bar.

## Easy Hosting / Deployment

This repo includes ready-to-use configs for **Render**, **Railway**, **Docker**, and any Procfile-based host.

### Option 1: Render (Easiest — Blueprint)
1. Push this repo to GitHub.
2. Go to [render.com](https://render.com) → **New** → **Blueprint** → select `music_downloader`.
3. Render automatically reads [`render.yaml`](./render.yaml), builds the [`Dockerfile`](./Dockerfile) (with FFmpeg pre-installed), and runs health checks at `/api/health`.
4. *(Optional)* In Render **Environment**, paste your Google Service Account JSON into `GOOGLE_SERVICE_ACCOUNT_JSON` (or OAuth client JSON into `GOOGLE_OAUTH_CREDENTIALS_JSON`) to enable Google Drive uploads without committing any files.

### Option 2: Railway
1. Go to [railway.app](https://railway.app) → **New Project** → **Deploy from GitHub repo** → pick `music_downloader`.
2. Railway automatically detects [`railway.json`](./railway.json) and [`Dockerfile`](./Dockerfile).
3. *(Optional)* Add `GOOGLE_SERVICE_ACCOUNT_JSON` in **Variables** for Google Drive uploads.

### Option 3: Docker (Any VPS / Local)
```bash
docker build -t pulseaac .
docker run -d -p 8000:8000 --name pulseaac pulseaac
```
Open **http://localhost:8000**.

> Tip: On free cloud tiers with ephemeral storage, enable **Auto-save finished songs to this Drive folder** so converted `.aac` files are persisted in your Google Drive automatically.

## PostgreSQL Configuration (Optional)

SQLite is used by default for instant local setup. To switch to PostgreSQL, copy `backend/.env.example` to `backend/.env`, set `DATABASE_URL=postgresql://user:pass@host:5432/dbname`, and install `psycopg2-binary`.

## Notice

Please only download and convert audio that you own or are explicitly authorized to download, in accordance with applicable copyright law and platform terms.
