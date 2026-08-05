"""Separate stacked vocals into harmony parts (lead / SATB / VP).

Uses the JaCappella-trained CrossNet-Open-Unmix (X-UMX) model, which outputs:
lead_vocal, soprano, alto, tenor, bass, vocal_percussion.

Long files are processed in overlapping chunks so CPU/memory stay bounded.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable

import numpy as np
import soundfile as sf
import torch


class HarmonyError(Exception):
    """Raised when harmony-part separation fails."""


ProgressCallback = Callable[[float, str], None]

HARMONY_SOURCES = [
    "lead_vocal",
    "soprano",
    "alto",
    "tenor",
    "bass",
    "vocal_percussion",
]

MODEL_REPO = "jaCappella/XUMX_jaCappella_VES_48k"
# Keep chunks short enough for CPU RAM; overlap hides seams.
CHUNK_SECONDS = 45.0
CHUNK_OVERLAP_SECONDS = 1.0
# Practice stems: lighter than full-rate WAV so browsers can load long songs.
PRACTICE_SAMPLE_RATE = 22050

_MODEL_CACHE: dict[str, object] = {}


def _load_model(device: str = "cpu"):
    if "model" in _MODEL_CACHE and _MODEL_CACHE.get("device") == device:
        return _MODEL_CACHE["model"], _MODEL_CACHE["sources"]

    try:
        from asteroid.models.x_umx import BrokenXUMX
        from huggingface_hub import hf_hub_download
    except ImportError as exc:
        raise HarmonyError(
            "Harmony separation requires asteroid and huggingface_hub. "
            "Run: pip install asteroid huggingface_hub norbert resampy"
        ) from exc

    path = hf_hub_download(MODEL_REPO, "best_model.pth")
    conf = torch.load(path, map_location="cpu", weights_only=False)
    # Asteroid stubs XUMX on torch>=2; BrokenXUMX is the real implementation.
    model = BrokenXUMX(**conf["model_args"])
    model.load_state_dict(conf["state_dict"])
    model.eval()
    model.to(device)

    _MODEL_CACHE["model"] = model
    _MODEL_CACHE["sources"] = list(model.sources)
    _MODEL_CACHE["device"] = device
    return model, list(model.sources)


def _istft(X: np.ndarray, rate: int, n_fft: int, n_hopsize: int) -> np.ndarray:
    import scipy.signal

    _t, audio = scipy.signal.istft(
        X / (n_fft / 2),
        rate,
        nperseg=n_fft,
        noverlap=n_fft - n_hopsize,
        boundary=True,
    )
    return audio


def _separate_mono(
    audio: np.ndarray,
    model,
    instruments: list[str],
    device: str = "cpu",
    niter: int = 1,
) -> dict[str, np.ndarray]:
    """Run X-UMX + Wiener filtering on mono audio shaped (1, timesteps)."""
    import norbert
    from asteroid.complex_nn import torch_complex_from_magphase

    V: list[np.ndarray] = []
    X = None
    source_names = list(instruments)

    with torch.inference_mode():
        for c in range(audio.shape[0]):
            audio_torch = torch.tensor(audio[c : c + 1, None, :]).float().to(device)
            masked_tf_rep, _ = model(audio_torch)
            for j, _target in enumerate(instruments):
                Vj = masked_tf_rep[j].detach().cpu().numpy()
                if c == 0:
                    V.append(Vj[:, 0, ...])
                else:
                    V[j] = np.concatenate((V[j], Vj[:, 0, ...]), axis=1)

            tmp = model.encoder(audio_torch)
            Xc = torch_complex_from_magphase(tmp[0].permute(1, 2, 3, 0), tmp[1])
            Xc = Xc.detach().cpu().numpy()[0].transpose(2, 1, 0)
            X = Xc if c == 0 else np.concatenate((X, Xc), axis=2)

    V_arr = np.transpose(np.array(V), (1, 3, 2, 0))
    Y = norbert.wiener(V_arr, X.astype(np.complex128), niter, use_softmask=False)

    estimates: dict[str, np.ndarray] = {}
    for j, name in enumerate(source_names):
        audio_hat = _istft(
            Y[..., j].T,
            rate=int(model.sample_rate),
            n_fft=int(model.in_chan),
            n_hopsize=int(model.n_hop),
        )
        estimates[name] = audio_hat.T  # time x channels
    return estimates


def _chunk_bounds(total: int, chunk: int, hop: int) -> list[tuple[int, int]]:
    if total <= chunk:
        return [(0, total)]
    bounds: list[tuple[int, int]] = []
    start = 0
    while start < total:
        end = min(start + chunk, total)
        bounds.append((start, end))
        if end >= total:
            break
        start += hop
    return bounds


def _overlap_add(
    dest: np.ndarray,
    piece: np.ndarray,
    start: int,
    overlap: int,
) -> None:
    """Write piece into dest at start, crossfading the overlap region."""
    length = piece.shape[0]
    end = min(start + length, dest.shape[0])
    usable = end - start
    if usable <= 0:
        return
    piece = piece[:usable]

    if start == 0 or overlap <= 0:
        dest[start:end] = piece
        return

    ov = min(overlap, usable, start)
    if ov > 0:
        fade_in = np.linspace(0.0, 1.0, ov, dtype=np.float32)[:, None]
        fade_out = 1.0 - fade_in
        dest[start : start + ov] = dest[start : start + ov] * fade_out + piece[:ov] * fade_in
        if usable > ov:
            dest[start + ov : end] = piece[ov:]
    else:
        dest[start:end] = piece


def separate_harmony_parts(
    source: Path,
    output_dir: Path,
    on_progress: ProgressCallback | None = None,
) -> list[Path]:
    """Separate a vocal (or a cappella) mix into harmony parts.

    Returns paths to written WAV stems in a learner-friendly order.
    """
    if not source.exists():
        raise HarmonyError(f"Source file not found: {source}")

    def report(progress: float, message: str) -> None:
        if on_progress:
            on_progress(progress, message)

    report(0.05, "Loading harmony separation model…")
    device = "cuda" if torch.cuda.is_available() else "cpu"
    try:
        model, sources = _load_model(device)
    except Exception as exc:  # noqa: BLE001
        raise HarmonyError(f"Could not load harmony model: {exc}") from exc

    report(0.12, "Reading audio for harmony split…")
    try:
        import resampy
    except ImportError as exc:
        raise HarmonyError("resampy is required for harmony separation") from exc

    audio, org_sr = sf.read(str(source), always_2d=True)  # time x ch
    if audio.shape[1] > 1:
        mono = audio.mean(axis=1, keepdims=True)
    else:
        mono = audio

    model_sr = int(model.sample_rate)
    if org_sr != model_sr:
        mono = resampy.resample(mono, org_sr, model_sr, axis=0)

    mono = mono.astype(np.float32)
    total = mono.shape[0]
    chunk = int(CHUNK_SECONDS * model_sr)
    overlap = int(CHUNK_OVERLAP_SECONDS * model_sr)
    hop = max(chunk - overlap, 1)
    bounds = _chunk_bounds(total, chunk, hop)

    report(0.18, f"Separating harmony parts in {len(bounds)} chunk(s)…")

    assembled: dict[str, np.ndarray] = {
        name: np.zeros((total, 1), dtype=np.float32) for name in sources
    }

    try:
        for idx, (start, end) in enumerate(bounds):
            frac = idx / max(len(bounds), 1)
            report(
                0.2 + 0.65 * frac,
                f"Harmony chunk {idx + 1}/{len(bounds)}…",
            )
            segment = mono[start:end].T  # 1 x T
            # Pad very short tails so STFT is stable
            if segment.shape[1] < model_sr:
                pad = np.zeros((1, model_sr - segment.shape[1]), dtype=np.float32)
                segment = np.concatenate([segment, pad], axis=1)

            estimates = _separate_mono(
                segment,
                model,
                sources,
                device=device,
                niter=1,
            )
            for name in sources:
                est = estimates[name]
                if est.ndim == 1:
                    est = est[:, None]
                # Trim to original chunk length (ignore pad)
                want = end - start
                if est.shape[0] > want:
                    est = est[:want]
                elif est.shape[0] < want:
                    pad = np.zeros((want - est.shape[0], est.shape[1]), dtype=est.dtype)
                    est = np.concatenate([est, pad], axis=0)
                _overlap_add(assembled[name], est.astype(np.float32), start, overlap)

            # Free intermediates between chunks
            del estimates
            if device == "cpu":
                # Encourage allocator to release peak tensors
                pass
    except Exception as exc:  # noqa: BLE001
        raise HarmonyError(f"Harmony separation failed: {exc}") from exc

    output_dir.mkdir(parents=True, exist_ok=True)
    for name in HARMONY_SOURCES + list(sources):
        old = output_dir / f"{name}.wav"
        if old.exists():
            old.unlink()

    report(0.88, "Writing harmony stems…")
    preferred = [n for n in HARMONY_SOURCES if n in assembled] + [
        n for n in assembled if n not in HARMONY_SOURCES
    ]
    written: list[Path] = []
    out_sr = PRACTICE_SAMPLE_RATE
    for name in preferred:
        est = assembled[name]
        # Resample to lighter practice rate
        if model_sr != out_sr:
            est = resampy.resample(est, model_sr, out_sr, axis=0)
        # Peak normalize lightly so quiet stems are audible
        peak = float(np.max(np.abs(est))) if est.size else 0.0
        if peak > 1e-6:
            est = est * min(1.0, 0.95 / peak)

        path = output_dir / f"{name}.wav"
        sf.write(str(path), est, out_sr, subtype="PCM_16")
        written.append(path)

    report(1.0, "Harmony parts ready")
    return written
