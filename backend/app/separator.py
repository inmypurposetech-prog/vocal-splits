"""Demucs-based stem separation."""

from __future__ import annotations

from pathlib import Path
from typing import Callable


class SeparationError(Exception):
    """Raised when stem separation fails."""


ProgressCallback = Callable[[float, str], None]


def separate_stems(
    source: Path,
    output_dir: Path,
    mode: str = "two_stems",
    on_progress: ProgressCallback | None = None,
) -> list[Path]:
    """Separate an audio file into stems using Demucs.

    mode:
      - two_stems: vocals + instrumental (no_vocals)
      - four_stems: vocals, drums, bass, other
    """
    try:
        import torch
        from demucs.separate import Separator, save_audio
    except ImportError as exc:
        raise SeparationError(
            "Demucs/PyTorch is not installed. Run: pip install -r backend/requirements.txt"
        ) from exc

    if not source.exists():
        raise SeparationError(f"Source file not found: {source}")

    def report(progress: float, message: str) -> None:
        if on_progress:
            on_progress(progress, message)

    report(0.08, "Loading Demucs model…")

    device = "cuda" if torch.cuda.is_available() else "cpu"

    def demucs_callback(event: dict) -> None:
        state = event.get("state")
        if state == "start":
            report(0.4, "Separating stems…")
        elif state == "end":
            report(0.85, "Finishing stems…")
        elif "segment_offset" in event:
            report(0.55, "Separating stems…")

    try:
        separator = Separator(
            model="htdemucs",
            device=device,
            shifts=1,
            overlap=0.25,
            split=True,
            progress=False,
            callback=demucs_callback,
        )
    except Exception as exc:  # noqa: BLE001
        raise SeparationError(f"Could not load Demucs model: {exc}") from exc

    report(0.25, "Reading and separating audio…")

    try:
        _origin, stems = separator.separate_audio_file(source)
    except Exception as exc:  # noqa: BLE001
        raise SeparationError(f"Separation failed: {exc}") from exc

    if "vocals" not in stems:
        raise SeparationError("Model did not produce a vocals stem")

    output_dir.mkdir(parents=True, exist_ok=True)
    for old in output_dir.glob("*.wav"):
        old.unlink()

    report(0.9, "Writing stem files…")

    written: list[Path] = []
    sr = separator.samplerate

    if mode == "two_stems":
        vocals = stems["vocals"]
        instrumental = sum(wave for name, wave in stems.items() if name != "vocals")
        vocals_path = output_dir / "vocals.wav"
        instr_path = output_dir / "no_vocals.wav"
        save_audio(vocals, str(vocals_path), sr)
        save_audio(instrumental, str(instr_path), sr)
        written = [vocals_path, instr_path]
    else:
        preferred = ["vocals", "drums", "bass", "other"]
        ordered = [n for n in preferred if n in stems] + [
            n for n in stems if n not in preferred
        ]
        for name in ordered:
            path = output_dir / f"{name}.wav"
            save_audio(stems[name], str(path), sr)
            written.append(path)

    report(1.0, "Done")
    return written
