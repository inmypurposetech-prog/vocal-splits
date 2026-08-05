"""Demucs-based stem separation (and harmony-part pipeline)."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

import torch


class SeparationError(Exception):
    """Raised when stem separation fails."""


ProgressCallback = Callable[[float, str], None]


def separate_stems(
    source: Path,
    output_dir: Path,
    mode: str = "two_stems",
    on_progress: ProgressCallback | None = None,
) -> list[Path]:
    """Separate an audio file into stems.

    mode:
      - two_stems: vocals + instrumental (no_vocals)
      - four_stems: vocals, drums, bass, other
      - harmony_parts: isolate vocals, then split into lead / SATB / VP
    """
    if mode == "harmony_parts":
        return _separate_harmony_pipeline(source, output_dir, on_progress)

    if not source.exists():
        raise SeparationError(f"Source file not found: {source}")

    def report(progress: float, message: str) -> None:
        if on_progress:
            on_progress(progress, message)

    report(0.08, "Loading Demucs model…")

    try:
        from demucs.separate import Separator, save_audio
    except ImportError as exc:
        raise SeparationError(
            "Demucs is not installed. Run: pip install -r backend/requirements.txt"
        ) from exc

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


def _separate_harmony_pipeline(
    source: Path,
    output_dir: Path,
    on_progress: ProgressCallback | None = None,
) -> list[Path]:
    """Demucs vocals first, then JaCappella X-UMX harmony split."""
    from .harmony import HarmonyError, separate_harmony_parts

    def report(progress: float, message: str) -> None:
        if on_progress:
            on_progress(progress, message)

    report(0.02, "Isolating vocals from the mix…")

    def demucs_progress(p: float, m: str) -> None:
        report(0.05 + 0.4 * p, m)

    two_stem_paths = separate_stems(
        source=source,
        output_dir=output_dir,
        mode="two_stems",
        on_progress=demucs_progress,
    )

    vocals_path = next((p for p in two_stem_paths if p.stem == "vocals"), None)
    instr_path = next((p for p in two_stem_paths if p.stem == "no_vocals"), None)
    if vocals_path is None:
        raise SeparationError("Could not isolate vocals for harmony split")

    def harmony_progress(p: float, m: str) -> None:
        report(0.45 + 0.55 * p, m)

    try:
        harmony_paths = separate_harmony_parts(
            source=vocals_path,
            output_dir=output_dir,
            on_progress=harmony_progress,
        )
    except HarmonyError as exc:
        raise SeparationError(str(exc)) from exc

    # Parts replace the combined vocals stem; keep instrumental for context.
    if vocals_path.exists():
        vocals_path.unlink()

    written = list(harmony_paths)
    if instr_path and instr_path.exists():
        # Downsample instrumental to match practice stems (lighter browser load)
        try:
            import resampy
            import soundfile as sf
            import numpy as np
            from .harmony import PRACTICE_SAMPLE_RATE

            audio, sr = sf.read(str(instr_path), always_2d=True)
            if audio.shape[1] > 1:
                audio = audio.mean(axis=1, keepdims=True)
            if sr != PRACTICE_SAMPLE_RATE:
                audio = resampy.resample(audio.astype(np.float32), sr, PRACTICE_SAMPLE_RATE, axis=0)
            sf.write(str(instr_path), audio, PRACTICE_SAMPLE_RATE, subtype="PCM_16")
        except Exception:  # noqa: BLE001
            pass
        written.append(instr_path)

    report(1.0, "Harmony parts ready")
    return written
