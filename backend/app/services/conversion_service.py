import json
import logging
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import httpx
from mutagen import File as MutagenFile
from mutagen.flac import FLAC, Picture
from mutagen.id3 import APIC, ID3, ID3NoHeaderError, TALB, TIT2, TPE1
from mutagen.mp4 import MP4, MP4Cover

from app.schemas.audio import FormatOption
from app.utils.ffmpeg import get_ffmpeg_path, get_ffprobe_path
from app.utils.file_manager import MIME_TYPES, safe_delete_file

logger = logging.getLogger(__name__)


FORMAT_CATALOG: List[FormatOption] = [
    FormatOption(
        id="aac",
        label="AAC",
        extension="aac",
        mime_type=MIME_TYPES["aac"],
        lossless=False,
        supports_cover_art=False,
        description="Fixed high-quality AAC 256 kbps audio output.",
    ),
]


class ConversionError(RuntimeError):
    """Raised when FFmpeg conversion fails."""


class ConversionService:
    def _build_codec_args(self, target_format: str, bitrate: int) -> List[str]:
        fmt = target_format.lower()
        if fmt == "aac" and bitrate == 256:
            return ["-codec:a", "aac", "-b:a", "256k", "-f", "adts"]
        raise ConversionError(
            f"Unsupported output setting: {target_format} {bitrate}kbps. Only AAC 256 kbps is enabled."
        )

    def convert(
        self,
        input_path: Path,
        output_path: Path,
        target_format: str,
        bitrate: int,
        metadata: Optional[Dict[str, str]] = None,
        embed_metadata: bool = True,
        thumbnail_url: Optional[str] = None,
        temp_dir: Optional[Path] = None,
    ) -> Tuple[Path, Optional[int]]:
        ffmpeg_bin = get_ffmpeg_path()
        if not ffmpeg_bin:
            raise ConversionError(
                "FFmpeg is not installed. Please install imageio-ffmpeg or add FFmpeg to PATH."
            )

        if not input_path.is_file() or input_path.stat().st_size == 0:
            raise ConversionError("Downloaded source audio file is missing or empty.")

        cmd: List[str] = [
            ffmpeg_bin,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(input_path),
            "-vn",
        ]
        cmd.extend(self._build_codec_args(target_format, bitrate))

        if embed_metadata and metadata:
            if metadata.get("title"):
                cmd.extend(["-metadata", f"title={metadata['title']}"])
            if metadata.get("artist"):
                cmd.extend(["-metadata", f"artist={metadata['artist']}"])
            if metadata.get("album"):
                cmd.extend(["-metadata", f"album={metadata['album']}"])

        cmd.append(str(output_path))

        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=600,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            safe_delete_file(output_path)
            raise ConversionError("Audio conversion timed out.") from exc
        except OSError as exc:
            safe_delete_file(output_path)
            raise ConversionError(f"Could not start FFmpeg: {exc}") from exc

        if proc.returncode != 0:
            safe_delete_file(output_path)
            stderr = (proc.stderr or "").strip()
            logger.error("FFmpeg failed (code %s): %s", proc.returncode, stderr)
            raise ConversionError(f"Audio conversion failed: {stderr[:300] or 'FFmpeg error'}")

        if not output_path.is_file() or output_path.stat().st_size == 0:
            raise ConversionError("Conversion completed but output file is empty.")

        if embed_metadata:
            self._embed_tags_and_cover(
                output_path=output_path,
                target_format=target_format,
                metadata=metadata or {},
                thumbnail_url=thumbnail_url,
                temp_dir=temp_dir or output_path.parent,
                ffmpeg_bin=ffmpeg_bin,
            )

        sample_rate = self.probe_sample_rate(output_path)
        return output_path, sample_rate

    def _download_cover_jpeg(
        self, thumbnail_url: str, temp_dir: Path, stem: str, ffmpeg_bin: str
    ) -> Optional[Path]:
        raw_path = temp_dir / f"{stem}_thumb_raw"
        jpg_path = temp_dir / f"{stem}_cover.jpg"
        try:
            with httpx.Client(timeout=15.0, follow_redirects=True) as client:
                resp = client.get(thumbnail_url)
                if resp.status_code != 200 or not resp.content:
                    return None
                # Cap thumbnail size to 10 MB
                if len(resp.content) > 10 * 1024 * 1024:
                    return None
                raw_path.write_bytes(resp.content)

            proc = subprocess.run(
                [
                    ffmpeg_bin,
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-i",
                    str(raw_path),
                    "-vf",
                    "scale='min(1000,iw)':-2",
                    "-q:v",
                    "3",
                    str(jpg_path),
                ],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            if proc.returncode == 0 and jpg_path.is_file() and jpg_path.stat().st_size > 0:
                return jpg_path
        except Exception as exc:
            logger.debug("Cover art fetch/convert skipped: %s", exc)
        finally:
            safe_delete_file(raw_path)
        return None

    def _embed_tags_and_cover(
        self,
        output_path: Path,
        target_format: str,
        metadata: Dict[str, str],
        thumbnail_url: Optional[str],
        temp_dir: Path,
        ffmpeg_bin: str,
    ) -> None:
        cover_path: Optional[Path] = None
        fmt = target_format.lower()
        try:
            if thumbnail_url and fmt in ("mp3", "m4a", "flac"):
                cover_path = self._download_cover_jpeg(
                    thumbnail_url, temp_dir, output_path.stem, ffmpeg_bin
                )

            cover_bytes = cover_path.read_bytes() if cover_path else None
            title = metadata.get("title") or ""
            artist = metadata.get("artist") or ""
            album = metadata.get("album") or ""

            if fmt == "mp3":
                try:
                    tags = ID3(str(output_path))
                except ID3NoHeaderError:
                    tags = ID3()
                if title:
                    tags.delall("TIT2")
                    tags.add(TIT2(encoding=3, text=title))
                if artist:
                    tags.delall("TPE1")
                    tags.add(TPE1(encoding=3, text=artist))
                if album:
                    tags.delall("TALB")
                    tags.add(TALB(encoding=3, text=album))
                if cover_bytes:
                    tags.delall("APIC")
                    tags.add(
                        APIC(
                            encoding=3,
                            mime="image/jpeg",
                            type=3,
                            desc="Cover",
                            data=cover_bytes,
                        )
                    )
                tags.save(str(output_path), v2_version=3)

            elif fmt == "m4a":
                audio = MP4(str(output_path))
                if title:
                    audio["\xa9nam"] = [title]
                if artist:
                    audio["\xa9ART"] = [artist]
                if album:
                    audio["\xa9alb"] = [album]
                if cover_bytes:
                    audio["covr"] = [MP4Cover(cover_bytes, imageformat=MP4Cover.FORMAT_JPEG)]
                audio.save()

            elif fmt == "flac":
                audio = FLAC(str(output_path))
                if title:
                    audio["title"] = title
                if artist:
                    audio["artist"] = artist
                if album:
                    audio["album"] = album
                if cover_bytes:
                    pic = Picture()
                    pic.type = 3
                    pic.mime = "image/jpeg"
                    pic.desc = "Cover"
                    pic.data = cover_bytes
                    audio.clear_pictures()
                    audio.add_picture(pic)
                audio.save()
        except Exception as exc:
            # Tag/artwork failure should never ruin a valid converted audio file
            logger.warning("Metadata/cover embedding skipped for %s: %s", output_path.name, exc)
        finally:
            safe_delete_file(cover_path)

    def probe_sample_rate(self, audio_path: Path) -> Optional[int]:
        ffprobe_bin = get_ffprobe_path()
        if ffprobe_bin:
            try:
                proc = subprocess.run(
                    [
                        ffprobe_bin,
                        "-v",
                        "error",
                        "-select_streams",
                        "a:0",
                        "-show_entries",
                        "stream=sample_rate",
                        "-of",
                        "json",
                        str(audio_path),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=15,
                    check=False,
                )
                if proc.returncode == 0 and proc.stdout:
                    payload = json.loads(proc.stdout)
                    streams = payload.get("streams") or []
                    if streams and streams[0].get("sample_rate"):
                        return int(streams[0]["sample_rate"])
            except Exception:
                pass

        try:
            mf = MutagenFile(str(audio_path))
            if mf and mf.info and getattr(mf.info, "sample_rate", None):
                return int(mf.info.sample_rate)
        except Exception:
            pass
        return None


conversion_service = ConversionService()
