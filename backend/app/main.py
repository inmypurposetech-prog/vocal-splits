"""Vocal Splits — separate songs into practice stems."""

from __future__ import annotations

import asyncio
import re
import shutil
import uuid
from concurrent.futures import ThreadPoolExecutor
from enum import Enum
from pathlib import Path
from typing import Any

import aiofiles
from fastapi import Depends, FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import db
from .auth import (
    get_optional_user,
    hash_password,
    issue_token,
    public_user,
    require_user,
    session_expiry,
    verify_password,
)
from .separator import SeparationError, separate_stems

ROOT = Path(__file__).resolve().parents[2]
UPLOAD_DIR = ROOT / "uploads"
OUTPUT_DIR = ROOT / "outputs"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

ALLOWED_EXTENSIONS = {".mp3", ".wav", ".flac", ".m4a", ".ogg", ".aac", ".wma"}
MAX_UPLOAD_BYTES = 80 * 1024 * 1024  # 80 MB
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

executor = ThreadPoolExecutor(max_workers=1)
jobs: dict[str, dict[str, Any]] = {}

app = FastAPI(title="Vocal Splits", version="1.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def _startup() -> None:
    db.init_db()
    db.delete_expired_sessions()


class JobStatus(str, Enum):
    queued = "queued"
    processing = "processing"
    ready = "ready"
    error = "error"


class StemInfo(BaseModel):
    name: str
    label: str
    url: str


class JobResponse(BaseModel):
    id: str
    status: JobStatus
    progress: float = 0
    message: str = ""
    filename: str | None = None
    mode: str | None = None
    stems: list[StemInfo] = Field(default_factory=list)
    error: str | None = None
    saved: bool = False


class AuthRequest(BaseModel):
    email: str
    password: str = Field(min_length=6, max_length=128)
    display_name: str | None = Field(default=None, max_length=80)


class AuthResponse(BaseModel):
    token: str
    user: dict[str, str]


class UserResponse(BaseModel):
    id: str
    email: str
    display_name: str


class SongResponse(BaseModel):
    id: str
    job_id: str
    title: str
    mode: str
    status: str
    created_at: str


class PlaylistResponse(BaseModel):
    id: str
    name: str
    created_at: str
    song_count: int = 0


class PlaylistDetailResponse(BaseModel):
    id: str
    name: str
    created_at: str
    songs: list[SongResponse] = Field(default_factory=list)


class PlaylistCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class PlaylistRename(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class PlaylistAddSong(BaseModel):
    song_id: str


def _safe_stem(name: str) -> str:
    cleaned = "".join(c if c.isalnum() or c in "._- " else "_" for c in name)
    return cleaned.strip()[:80] or "track"


def _job_payload(job: dict[str, Any], *, saved: bool = False) -> JobResponse:
    return JobResponse(
        **{k: v for k, v in job.items() if k not in {"source", "output_dir", "user_id"}},
        saved=saved or bool(job.get("user_id")),
    )


def _validate_email(email: str) -> str:
    cleaned = email.strip().lower()
    if not EMAIL_RE.match(cleaned) or len(cleaned) > 254:
        raise HTTPException(status_code=400, detail="Enter a valid email address")
    return cleaned


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/auth/register", response_model=AuthResponse)
async def register(body: AuthRequest) -> AuthResponse:
    email = _validate_email(body.email)
    if db.get_user_by_email(email):
        raise HTTPException(status_code=409, detail="An account with that email already exists")
    display = (body.display_name or email.split("@")[0]).strip() or "Singer"
    user = db.create_user(email, hash_password(body.password), display)
    token = issue_token()
    db.create_session(user["id"], token, session_expiry())
    return AuthResponse(token=token, user=public_user(user))


@app.post("/api/auth/login", response_model=AuthResponse)
async def login(body: AuthRequest) -> AuthResponse:
    email = _validate_email(body.email)
    user = db.get_user_by_email(email)
    if not user or not verify_password(body.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Incorrect email or password")
    token = issue_token()
    db.create_session(user["id"], token, session_expiry())
    return AuthResponse(token=token, user=public_user(user))


@app.post("/api/auth/logout")
async def logout(user: dict = Depends(require_user)) -> dict[str, str]:
    db.delete_session(user["token"])
    return {"status": "ok"}


@app.get("/api/auth/me", response_model=UserResponse)
async def me(user: dict = Depends(require_user)) -> UserResponse:
    return UserResponse(**public_user(user))


@app.get("/api/library/songs", response_model=list[SongResponse])
async def library_songs(user: dict = Depends(require_user)) -> list[SongResponse]:
    return [SongResponse(**s) for s in db.list_songs(user["id"])]


@app.delete("/api/library/songs/{song_id}")
async def remove_library_song(song_id: str, user: dict = Depends(require_user)) -> dict[str, str]:
    song = db.get_song(song_id)
    if not song or song["user_id"] != user["id"]:
        raise HTTPException(status_code=404, detail="Song not found")
    db.delete_song(song_id, user["id"])
    jobs.pop(song["job_id"], None)
    shutil.rmtree(UPLOAD_DIR / song["job_id"], ignore_errors=True)
    shutil.rmtree(OUTPUT_DIR / song["job_id"], ignore_errors=True)
    return {"status": "deleted"}


@app.get("/api/playlists", response_model=list[PlaylistResponse])
async def get_playlists(user: dict = Depends(require_user)) -> list[PlaylistResponse]:
    return [PlaylistResponse(**p) for p in db.list_playlists(user["id"])]


@app.post("/api/playlists", response_model=PlaylistResponse)
async def create_playlist(body: PlaylistCreate, user: dict = Depends(require_user)) -> PlaylistResponse:
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Playlist name required")
    try:
        playlist = db.create_playlist(user["id"], name)
    except Exception as exc:  # noqa: BLE001
        if "UNIQUE" in str(exc).upper():
            raise HTTPException(status_code=409, detail="You already have a playlist with that name") from exc
        raise
    return PlaylistResponse(id=playlist["id"], name=playlist["name"], created_at=playlist["created_at"], song_count=0)


@app.get("/api/playlists/{playlist_id}", response_model=PlaylistDetailResponse)
async def get_playlist_detail(playlist_id: str, user: dict = Depends(require_user)) -> PlaylistDetailResponse:
    playlist = db.get_playlist(playlist_id)
    if not playlist or playlist["user_id"] != user["id"]:
        raise HTTPException(status_code=404, detail="Playlist not found")
    songs = db.list_playlist_songs(playlist_id)
    return PlaylistDetailResponse(
        id=playlist["id"],
        name=playlist["name"],
        created_at=playlist["created_at"],
        songs=[
            SongResponse(
                id=s["id"],
                job_id=s["job_id"],
                title=s["title"],
                mode=s["mode"],
                status=s["status"],
                created_at=s["created_at"],
            )
            for s in songs
        ],
    )


@app.patch("/api/playlists/{playlist_id}", response_model=PlaylistResponse)
async def rename_playlist(
    playlist_id: str,
    body: PlaylistRename,
    user: dict = Depends(require_user),
) -> PlaylistResponse:
    try:
        playlist = db.rename_playlist(playlist_id, user["id"], body.name.strip())
    except Exception as exc:  # noqa: BLE001
        if "UNIQUE" in str(exc).upper():
            raise HTTPException(status_code=409, detail="You already have a playlist with that name") from exc
        raise
    if not playlist:
        raise HTTPException(status_code=404, detail="Playlist not found")
    counts = {p["id"]: p.get("song_count", 0) for p in db.list_playlists(user["id"])}
    return PlaylistResponse(
        id=playlist["id"],
        name=playlist["name"],
        created_at=playlist["created_at"],
        song_count=int(counts.get(playlist_id, 0)),
    )


@app.delete("/api/playlists/{playlist_id}")
async def delete_playlist(playlist_id: str, user: dict = Depends(require_user)) -> dict[str, str]:
    playlist = db.get_playlist(playlist_id)
    if not playlist or playlist["user_id"] != user["id"]:
        raise HTTPException(status_code=404, detail="Playlist not found")
    if not db.delete_playlist(playlist_id, user["id"]):
        raise HTTPException(status_code=400, detail="Keep at least one playlist")
    return {"status": "deleted"}


@app.post("/api/playlists/{playlist_id}/songs")
async def add_to_playlist(
    playlist_id: str,
    body: PlaylistAddSong,
    user: dict = Depends(require_user),
) -> dict[str, str]:
    playlist = db.get_playlist(playlist_id)
    song = db.get_song(body.song_id)
    if not playlist or playlist["user_id"] != user["id"]:
        raise HTTPException(status_code=404, detail="Playlist not found")
    if not song or song["user_id"] != user["id"]:
        raise HTTPException(status_code=404, detail="Song not found")
    db.add_song_to_playlist(playlist_id, body.song_id)
    return {"status": "added"}


@app.delete("/api/playlists/{playlist_id}/songs/{song_id}")
async def remove_from_playlist(
    playlist_id: str,
    song_id: str,
    user: dict = Depends(require_user),
) -> dict[str, str]:
    playlist = db.get_playlist(playlist_id)
    if not playlist or playlist["user_id"] != user["id"]:
        raise HTTPException(status_code=404, detail="Playlist not found")
    if not db.remove_song_from_playlist(playlist_id, song_id):
        raise HTTPException(status_code=404, detail="Song not in playlist")
    return {"status": "removed"}


@app.post("/api/jobs", response_model=JobResponse)
async def create_job(
    file: UploadFile = File(...),
    mode: str = "two_stems",
    user: dict | None = Depends(get_optional_user),
) -> JobResponse:
    if mode not in {"two_stems", "four_stems"}:
        raise HTTPException(status_code=400, detail="mode must be two_stems or four_stems")

    original = file.filename or "upload.wav"
    suffix = Path(original).suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type. Use: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
        )

    job_id = uuid.uuid4().hex
    job_upload = UPLOAD_DIR / job_id
    job_output = OUTPUT_DIR / job_id
    job_upload.mkdir(parents=True, exist_ok=True)
    job_output.mkdir(parents=True, exist_ok=True)

    dest = job_upload / f"source{suffix}"
    size = 0
    async with aiofiles.open(dest, "wb") as out:
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            if size > MAX_UPLOAD_BYTES:
                await out.close()
                shutil.rmtree(job_upload, ignore_errors=True)
                shutil.rmtree(job_output, ignore_errors=True)
                raise HTTPException(status_code=400, detail="File too large (max 80 MB)")
            await out.write(chunk)

    filename = _safe_stem(Path(original).stem)
    jobs[job_id] = {
        "id": job_id,
        "status": JobStatus.queued,
        "progress": 0.0,
        "message": "Queued for separation",
        "filename": filename,
        "mode": mode,
        "stems": [],
        "error": None,
        "source": str(dest),
        "output_dir": str(job_output),
        "user_id": user["id"] if user else None,
    }
    db.persist_job_meta(job_id, jobs[job_id], job_output)

    if user:
        db.upsert_song(
            user_id=user["id"],
            job_id=job_id,
            title=filename,
            mode=mode,
            status=JobStatus.queued.value,
        )

    loop = asyncio.get_running_loop()
    loop.run_in_executor(executor, _run_job, job_id)

    return _job_payload(jobs[job_id], saved=bool(user))


@app.get("/api/jobs/{job_id}", response_model=JobResponse)
async def get_job(
    job_id: str,
    user: dict | None = Depends(get_optional_user),
) -> JobResponse:
    job = jobs.get(job_id)
    song = db.get_song_by_job(job_id)
    if song and (not user or song["user_id"] != user["id"]):
        raise HTTPException(status_code=404, detail="Job not found")
    if not job:
        recovered = _recover_job(job_id)
        if not recovered:
            raise HTTPException(status_code=404, detail="Job not found")
        return _job_payload(recovered, saved=bool(song))
    return _job_payload(job, saved=bool(song))


@app.get("/api/jobs/{job_id}/stems/{stem_name}")
async def get_stem(
    job_id: str,
    stem_name: str,
    user: dict | None = Depends(get_optional_user),
) -> FileResponse:
    song = db.get_song_by_job(job_id)
    if song and (not user or song["user_id"] != user["id"]):
        raise HTTPException(status_code=404, detail="Stem not found")
    safe = stem_name.replace("..", "").replace("/", "")
    path = OUTPUT_DIR / job_id / f"{safe}.wav"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Stem not found")
    return FileResponse(
        path,
        media_type="audio/wav",
        filename=f"{safe}.wav",
        headers={"Cache-Control": "private, max-age=3600"},
    )


@app.delete("/api/jobs/{job_id}")
async def delete_job(
    job_id: str,
    user: dict | None = Depends(get_optional_user),
) -> dict[str, str]:
    song = db.get_song_by_job(job_id)
    # Saved library songs are only removed via the library endpoint
    if song:
        if not user or song["user_id"] != user["id"]:
            raise HTTPException(status_code=403, detail="This song is saved in a library")
        raise HTTPException(
            status_code=400,
            detail="This song is saved. Remove it from your library instead.",
        )
    jobs.pop(job_id, None)
    shutil.rmtree(UPLOAD_DIR / job_id, ignore_errors=True)
    shutil.rmtree(OUTPUT_DIR / job_id, ignore_errors=True)
    return {"status": "deleted"}


def _stem_label(name: str) -> str:
    labels = {
        "vocals": "Vocals",
        "no_vocals": "Instrumental",
        "drums": "Drums",
        "bass": "Bass",
        "other": "Other",
        "guitar": "Guitar",
        "piano": "Piano",
    }
    return labels.get(name, name.replace("_", " ").title())


def _stems_from_dir(job_id: str, directory: Path) -> list[StemInfo]:
    order = ["vocals", "no_vocals", "drums", "bass", "other", "guitar", "piano"]
    found = {p.stem: p for p in directory.glob("*.wav")}
    ordered: list[StemInfo] = []
    for name in order:
        if name in found:
            ordered.append(
                StemInfo(name=name, label=_stem_label(name), url=f"/api/jobs/{job_id}/stems/{name}")
            )
    for name, _path in sorted(found.items()):
        if name not in order:
            ordered.append(
                StemInfo(name=name, label=_stem_label(name), url=f"/api/jobs/{job_id}/stems/{name}")
            )
    return ordered


def _recover_job(job_id: str) -> dict[str, Any] | None:
    out = OUTPUT_DIR / job_id
    if not out.exists() or not any(out.glob("*.wav")):
        return None
    meta = db.load_job_meta(out) or {}
    stems = _stems_from_dir(job_id, out)
    return {
        "id": job_id,
        "status": JobStatus.ready,
        "progress": 1.0,
        "message": "Ready",
        "filename": meta.get("filename") or job_id,
        "mode": meta.get("mode"),
        "stems": [s.model_dump() for s in stems],
        "error": None,
        "user_id": meta.get("user_id"),
    }


def _progress_callback(job_id: str, progress: float, message: str) -> None:
    job = jobs.get(job_id)
    if not job:
        return
    job["progress"] = max(0.0, min(1.0, progress))
    job["message"] = message
    job["status"] = JobStatus.processing
    if job.get("user_id"):
        db.upsert_song(
            user_id=job["user_id"],
            job_id=job_id,
            title=job.get("filename") or job_id,
            mode=job.get("mode") or "two_stems",
            status=JobStatus.processing.value,
        )


def _run_job(job_id: str) -> None:
    job = jobs.get(job_id)
    if not job:
        return
    job["status"] = JobStatus.processing
    job["message"] = "Loading separation model…"
    job["progress"] = 0.05
    try:
        stem_paths = separate_stems(
            source=Path(job["source"]),
            output_dir=Path(job["output_dir"]),
            mode=job["mode"] or "two_stems",
            on_progress=lambda p, m: _progress_callback(job_id, p, m),
        )
        job["stems"] = [
            {"name": p.stem, "label": _stem_label(p.stem), "url": f"/api/jobs/{job_id}/stems/{p.stem}"}
            for p in stem_paths
        ]
        # Prefer canonical order
        job["stems"] = [s.model_dump() for s in _stems_from_dir(job_id, Path(job["output_dir"]))]
        job["status"] = JobStatus.ready
        job["progress"] = 1.0
        job["message"] = "Ready to practice"
        job["error"] = None
        db.persist_job_meta(job_id, job, Path(job["output_dir"]))
        if job.get("user_id"):
            db.upsert_song(
                user_id=job["user_id"],
                job_id=job_id,
                title=job.get("filename") or job_id,
                mode=job.get("mode") or "two_stems",
                status=JobStatus.ready.value,
            )
    except SeparationError as exc:
        job["status"] = JobStatus.error
        job["error"] = str(exc)
        job["message"] = "Separation failed"
        db.persist_job_meta(job_id, job, Path(job["output_dir"]))
        if job.get("user_id"):
            db.upsert_song(
                user_id=job["user_id"],
                job_id=job_id,
                title=job.get("filename") or job_id,
                mode=job.get("mode") or "two_stems",
                status=JobStatus.error.value,
            )
    except Exception as exc:  # noqa: BLE001
        job["status"] = JobStatus.error
        job["error"] = f"Unexpected error: {exc}"
        job["message"] = "Separation failed"
        db.persist_job_meta(job_id, job, Path(job["output_dir"]))
        if job.get("user_id"):
            db.upsert_song(
                user_id=job["user_id"],
                job_id=job_id,
                title=job.get("filename") or job_id,
                mode=job.get("mode") or "two_stems",
                status=JobStatus.error.value,
            )


# Serve built frontend in production when present
FRONTEND_DIST = ROOT / "frontend" / "dist"
if FRONTEND_DIST.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIST), html=True), name="frontend")
