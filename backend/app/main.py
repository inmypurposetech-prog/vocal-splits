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

ROOT = Path(__file__).resolve().parents[2]
UPLOAD_DIR = ROOT / "uploads"
OUTPUT_DIR = ROOT / "outputs"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

ALLOWED_EXTENSIONS = {".mp3", ".wav", ".flac", ".m4a", ".ogg", ".aac", ".wma"}
MAX_UPLOAD_BYTES = 80 * 1024 * 1024  # 80 MB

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


class SeparateRequest(BaseModel):
    mode: str = Field(
        default="two_stems",
        description="two_stems (vocals + instrumental) or four_stems (vocals/drums/bass/other)",
    )


def _safe_stem(name: str) -> str:
    cleaned = "".join(c if c.isalnum() or c in "._- " else "_" for c in name)
    return cleaned.strip()[:80] or "track"


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/jobs", response_model=JobResponse)
async def create_job(
    file: UploadFile = File(...),
    mode: str = "two_stems",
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
    }

    loop = asyncio.get_running_loop()
    loop.run_in_executor(executor, _run_job, job_id)

    return JobResponse(**{k: v for k, v in jobs[job_id].items() if k not in {"source", "output_dir"}})


@app.get("/api/jobs/{job_id}", response_model=JobResponse)
async def get_job(job_id: str) -> JobResponse:
    job = jobs.get(job_id)
    if not job:
        # Recover from disk if server restarted
        out = OUTPUT_DIR / job_id
        if out.exists() and any(out.glob("*.wav")):
            stems = _stems_from_dir(job_id, out)
            return JobResponse(
                id=job_id,
                status=JobStatus.ready,
                progress=1.0,
                message="Ready",
                filename=job_id,
                stems=stems,
            )
        raise HTTPException(status_code=404, detail="Job not found")
    return JobResponse(**{k: v for k, v in job.items() if k not in {"source", "output_dir"}})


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


def _progress_callback(job_id: str, progress: float, message: str) -> None:
    job = jobs.get(job_id)
    if not job:
        return
    job["progress"] = max(0.0, min(1.0, progress))
    job["message"] = message
    job["status"] = JobStatus.processing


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
    except SeparationError as exc:
        job["status"] = JobStatus.error
        job["error"] = str(exc)
        job["message"] = "Separation failed"
    except Exception as exc:  # noqa: BLE001
        job["status"] = JobStatus.error
        job["error"] = f"Unexpected error: {exc}"
        job["message"] = "Separation failed"


# Serve built frontend in production when present
FRONTEND_DIST = ROOT / "frontend" / "dist"
if FRONTEND_DIST.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIST), html=True), name="frontend")
