"""Download audio from YouTube for stem separation."""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path
from typing import Callable

MAX_DURATION_SECONDS = 15 * 60  # 15 minutes
COOKIES_ENV = "VOCAL_SPLITS_YT_COOKIES"


class YoutubeError(Exception):
    """Raised when a YouTube download fails."""


ProgressCallback = Callable[[float, str], None]

_YOUTUBE_HOSTS = re.compile(
    r"^(https?://)?(www\.)?(youtube\.com|youtu\.be|m\.youtube\.com|music\.youtube\.com)/",
    re.IGNORECASE,
)


def is_youtube_url(url: str) -> bool:
    return bool(_YOUTUBE_HOSTS.match(url.strip()))


def _friendly_error(exc: Exception) -> str:
    message = str(exc)
    lower = message.lower()
    if "sign in" in lower or "not a bot" in lower or "cookies" in lower:
        return (
            "YouTube blocked this download (bot check). "
            "On some servers you need a cookies.txt file — set VOCAL_SPLITS_YT_COOKIES "
            "to its path, then try again. Export cookies while signed into YouTube."
        )
    if "private video" in lower or "private" in lower:
        return "That video is private"
    if "unavailable" in lower:
        return "That video is unavailable"
    if "confirm your age" in lower or "age" in lower and "confirm" in lower:
        return "That video requires age verification or sign-in"
    return f"YouTube download failed: {exc}"


def download_youtube_audio(
    url: str,
    output_dir: Path,
    on_progress: ProgressCallback | None = None,
) -> tuple[Path, str]:
    """Download best audio from a YouTube URL.

    Returns (path_to_audio_file, title).
    """
    url = url.strip()
    if not is_youtube_url(url):
        raise YoutubeError("Please paste a valid YouTube (or YouTube Music) link")

    try:
        import yt_dlp
    except ImportError as exc:
        raise YoutubeError("yt-dlp is not installed") from exc

    if not shutil.which("ffmpeg"):
        raise YoutubeError("ffmpeg is required to convert YouTube audio")

    output_dir.mkdir(parents=True, exist_ok=True)
    outtmpl = str(output_dir / "source.%(ext)s")

    def hook(data: dict) -> None:
        if not on_progress:
            return
        status = data.get("status")
        if status == "downloading":
            total = data.get("total_bytes") or data.get("total_bytes_estimate") or 0
            downloaded = data.get("downloaded_bytes") or 0
            if total:
                frac = min(downloaded / total, 1.0)
                on_progress(0.05 + 0.2 * frac, "Downloading from YouTube…")
            else:
                on_progress(0.12, "Downloading from YouTube…")
        elif status == "finished":
            on_progress(0.28, "Converting audio…")

    ydl_opts: dict = {
        "format": "bestaudio/best",
        "outtmpl": outtmpl,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "progress_hooks": [hook],
        "retries": 3,
        "fragment_retries": 3,
        # Prefer clients that often work without interactive login
        "extractor_args": {
            "youtube": {
                "player_client": ["android", "ios", "web"],
            }
        },
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "wav",
                "preferredquality": "0",
            }
        ],
        "writethumbnail": False,
        "writesubtitles": False,
        "writeinfojson": False,
    }

    # Optional cookies for environments where YouTube requires sign-in
    cookies = os.environ.get(COOKIES_ENV, "").strip()
    if cookies:
        cookie_path = Path(cookies)
        if not cookie_path.exists():
            raise YoutubeError(
                f"{COOKIES_ENV} points to a missing file: {cookie_path}"
            )
        ydl_opts["cookiefile"] = str(cookie_path)

    # Use Node for JS challenges when available
    if shutil.which("node"):
        ydl_opts["js_runtimes"] = {"node": {}}

    if on_progress:
        on_progress(0.04, "Fetching video info…")

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            if info is None:
                raise YoutubeError("Could not read that YouTube link")

            duration = info.get("duration") or 0
            if duration and duration > MAX_DURATION_SECONDS:
                minutes = MAX_DURATION_SECONDS // 60
                raise YoutubeError(
                    f"Video is too long ({int(duration) // 60} min). "
                    f"Please use a clip under {minutes} minutes."
                )

            title = (info.get("title") or "youtube_track").strip()
            ydl.download([url])
    except YoutubeError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise YoutubeError(_friendly_error(exc)) from exc

    wav = output_dir / "source.wav"
    if wav.exists():
        if on_progress:
            on_progress(0.32, "Download complete")
        return wav, title

    matches = sorted(output_dir.glob("source.*"))
    if not matches:
        raise YoutubeError("Download finished but no audio file was found")
    if on_progress:
        on_progress(0.32, "Download complete")
    return matches[0], title
