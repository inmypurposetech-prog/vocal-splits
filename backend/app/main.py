"""Vocal Splits — separate songs into practice stems."""

from __future__ import annotations

import asyncio
import shutil
import uuid
from concurrent.futures import ThreadPoolExecutor
from enum import Enum
from pathlib import Path
from typing import Any

import aiofiles
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .separator import SeparationError, separate_stems
from .youtube import YoutubeError, download_youtube_audio, is_youtube_url

ROOT = Path(__file__).resolve().parents[2]
UPLOAD_DIR = ROOT / "uploads"
OUTPUT_DIR = ROOT / "outputs"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

ALLOWED_EXTENSIONS = {".mp3", ".wav", ".flac", ".m4a", ".ogg", ".aac", ".wma"}
MAX_UPLOAD_BYTES = 120 * 1024 * 1024  # 120 MB — long songs as MP3/M4A
STATUS_FILENAME = "status.json"

executor = ThreadPoolExecutor(max_workers=1)
jobs: dict[str, dict[str, Any]] = {}

app = FastAPI(title="Vocal Splits", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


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
    source_type: str | None = None


class YoutubeJobRequest(BaseModel):
    url: str = Field(..., min_length=8, max_length=500)
    mode: str = Field(
        default="harmony_parts",
        description="two_stems, four_stems, or harmony_parts (lead/SATB)",
    )


def _safe_stem(name: str) -> str:
    cleaned = "".join(c if c.isalnum() or c in "._- " else "_" for c in name)
    return cleaned.strip()[:80] or "track"


def _validate_mode(mode: str) -> str:
    if mode not in {"two_stems", "four_stems", "harmony_parts"}:
        raise HTTPException(
            status_code=400,
            detail="mode must be two_stems, four_stems, or harmony_parts",
        )
    return mode


def _public_job(job: dict[str, Any]) -> JobResponse:
    return JobResponse(
        **{
            k: v
            for k, v in job.items()
            if k
            not in {
                "source",
                "output_dir",
                "youtube_url",
                "upload_dir",
            }
        }
    )


def _status_path(job_id: str) -> Path:
    return OUTPUT_DIR / job_id / STATUS_FILENAME


def _persist_job(job_id: str) -> None:
    """Write public job status to disk so polling survives reloads/tunnel blips."""
    job = jobs.get(job_id)
    if not job:
        return
    out_dir = Path(job.get("output_dir") or (OUTPUT_DIR / job_id))
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = _public_job(job).model_dump()
    path = out_dir / STATUS_FILENAME
    path.write_text(__import__("json").dumps(payload), encoding="utf-8")


def _load_persisted_job(job_id: str) -> JobResponse | None:
    path = _status_path(job_id)
    if path.exists():
        import json

        data = json.loads(path.read_text(encoding="utf-8"))
        return JobResponse(**data)
    out = OUTPUT_DIR / job_id
    if out.exists() and any(out.glob("*.wav")):
        # Prefer completed harmony/band stems over intermediate vocals-only
        stems = _stems_from_dir(job_id, out)
        harmony = {"lead_vocal", "soprano", "alto", "tenor", "bass"}
        ready = bool(harmony & {s.name for s in stems}) or any(
            s.name in {"vocals", "drums", "no_vocals"} for s in stems
        )
        if ready and len(stems) >= 2:
            return JobResponse(
                id=job_id,
                status=JobStatus.ready,
                progress=1.0,
                message="Ready",
                filename=job_id,
                stems=stems,
            )
    return None


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/jobs", response_model=JobResponse)
async def create_job(
    file: UploadFile = File(...),
    mode: str = "two_stems",
) -> JobResponse:
    mode = _validate_mode(mode)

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
                raise HTTPException(status_code=400, detail="File too large (max 120 MB)")
            await out.write(chunk)

    jobs[job_id] = {
        "id": job_id,
        "status": JobStatus.queued,
        "progress": 0.0,
        "message": "Queued for separation",
        "filename": _safe_stem(Path(original).stem),
        "mode": mode,
        "stems": [],
        "error": None,
        "source": str(dest),
        "output_dir": str(job_output),
        "source_type": "upload",
        "youtube_url": None,
    }
    _persist_job(job_id)

    loop = asyncio.get_running_loop()
    loop.run_in_executor(executor, _run_job, job_id)

    return _public_job(jobs[job_id])


@app.post("/api/jobs/youtube", response_model=JobResponse)
async def create_youtube_job(body: YoutubeJobRequest) -> JobResponse:
    mode = _validate_mode(body.mode)
    url = body.url.strip()
    if not is_youtube_url(url):
        raise HTTPException(
            status_code=400,
            detail="Please paste a valid YouTube or YouTube Music link",
        )

    job_id = uuid.uuid4().hex
    job_upload = UPLOAD_DIR / job_id
    job_output = OUTPUT_DIR / job_id
    job_upload.mkdir(parents=True, exist_ok=True)
    job_output.mkdir(parents=True, exist_ok=True)

    jobs[job_id] = {
        "id": job_id,
        "status": JobStatus.queued,
        "progress": 0.0,
        "message": "Queued — will download from YouTube",
        "filename": "YouTube track",
        "mode": mode,
        "stems": [],
        "error": None,
        "source": None,
        "output_dir": str(job_output),
        "source_type": "youtube",
        "youtube_url": url,
        "upload_dir": str(job_upload),
    }
    _persist_job(job_id)

    loop = asyncio.get_running_loop()
    loop.run_in_executor(executor, _run_job, job_id)

    return _public_job(jobs[job_id])


@app.get("/api/jobs/{job_id}", response_model=JobResponse)
async def get_job(job_id: str) -> JobResponse:
    job = jobs.get(job_id)
    if job:
        return _public_job(job)
    persisted = _load_persisted_job(job_id)
    if persisted:
        return persisted
    raise HTTPException(status_code=404, detail="Job not found")


@app.get("/api/jobs/{job_id}/stems/{stem_name}")
async def get_stem(job_id: str, stem_name: str) -> FileResponse:
    safe = stem_name.replace("..", "").replace("/", "")
    path = OUTPUT_DIR / job_id / f"{safe}.wav"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Stem not found")
    return FileResponse(
        path,
        media_type="audio/wav",
        filename=f"{safe}.wav",
        headers={"Cache-Control": "public, max-age=3600"},
    )


@app.delete("/api/jobs/{job_id}")
async def delete_job(job_id: str) -> dict[str, str]:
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
        "lead_vocal": "Lead",
        "soprano": "Soprano",
        "alto": "Alto",
        "tenor": "Tenor",
        "vocal_percussion": "Vocal perc",
    }
    return labels.get(name, name.replace("_", " ").title())


def _stems_from_dir(job_id: str, directory: Path) -> list[StemInfo]:
    order = [
        "lead_vocal",
        "soprano",
        "alto",
        "tenor",
        "bass",
        "vocal_percussion",
        "vocals",
        "no_vocals",
        "drums",
        "other",
        "guitar",
        "piano",
    ]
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


def _progress_callback(job_id: str, progress: float, message: str) -> None:
    job = jobs.get(job_id)
    if not job:
        return
    job["progress"] = max(0.0, min(1.0, progress))
    job["message"] = message
    job["status"] = JobStatus.processing
    # Persist periodically so the UI can recover through tunnel blips
    if progress >= 1.0 or int(progress * 20) != int((progress - 0.01) * 20):
        _persist_job(job_id)


def _run_job(job_id: str) -> None:
    job = jobs.get(job_id)
    if not job:
        return
    job["status"] = JobStatus.processing
    job["error"] = None
    _persist_job(job_id)

    try:
        # YouTube jobs download audio first
        if job.get("source_type") == "youtube" and not job.get("source"):
            job["message"] = "Downloading from YouTube…"
            job["progress"] = 0.03
            _persist_job(job_id)
            upload_dir = Path(job["upload_dir"])
            audio_path, title = download_youtube_audio(
                url=job["youtube_url"],
                output_dir=upload_dir,
                on_progress=lambda p, m: _progress_callback(job_id, p, m),
            )
            job["source"] = str(audio_path)
            job["filename"] = _safe_stem(title)

        if not job.get("source"):
            raise SeparationError("No audio source available for this job")

        if job.get("mode") == "harmony_parts":
            job["message"] = "Isolating vocals, then splitting harmony parts…"
            job["progress"] = max(float(job.get("progress") or 0), 0.02)
        else:
            job["message"] = "Loading separation model…"
            job["progress"] = max(float(job.get("progress") or 0), 0.35)
        _persist_job(job_id)

        stem_paths = separate_stems(
            source=Path(job["source"]),
            output_dir=Path(job["output_dir"]),
            mode=job["mode"] or "two_stems",
            on_progress=lambda p, m: _progress_callback(
                job_id,
                # Keep YouTube download progress in the first third
                0.35 + 0.65 * p if job.get("source_type") == "youtube" else p,
                m,
            ),
        )
        _ = stem_paths
        job["stems"] = [s.model_dump() for s in _stems_from_dir(job_id, Path(job["output_dir"]))]
        job["status"] = JobStatus.ready
        job["progress"] = 1.0
        job["message"] = "Ready to practice"
        job["error"] = None
        _persist_job(job_id)
    except YoutubeError as exc:
        job["status"] = JobStatus.error
        job["error"] = str(exc)
        job["message"] = "YouTube download failed"
        _persist_job(job_id)
    except SeparationError as exc:
        job["status"] = JobStatus.error
        job["error"] = str(exc)
        job["message"] = "Separation failed"
        _persist_job(job_id)
    except Exception as exc:  # noqa: BLE001
        job["status"] = JobStatus.error
        job["error"] = f"Unexpected error: {exc}"
        job["message"] = "Separation failed"
        _persist_job(job_id)


# Serve built frontend in production when present
FRONTEND_DIST = ROOT / "frontend" / "dist"
if FRONTEND_DIST.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIST), html=True), name="frontend")
