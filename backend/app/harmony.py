"""Separate stacked vocals into harmony parts (lead / SATB / VP).

Uses the JaCappella-trained CrossNet-Open-Unmix (X-UMX) model, which outputs:
lead_vocal, soprano, alto, tenor, bass, vocal_percussion.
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

    report(0.2, "Reading audio for harmony split…")
    try:
        import resampy
    except ImportError as exc:
        raise HarmonyError("resampy is required for harmony separation") from exc

    audio, org_sr = sf.read(str(source), always_2d=True)  # time x ch
    # Model is mono — downmix
    if audio.shape[1] > 1:
        mono = audio.mean(axis=1, keepdims=True)
    else:
        mono = audio

    if org_sr != model.sample_rate:
        mono = resampy.resample(mono, org_sr, model.sample_rate, axis=0)

    report(0.4, "Separating lead / soprano / alto / tenor / bass…")
    try:
        estimates = _separate_mono(
            mono.T.astype(np.float32),
            model,
            sources,
            device=device,
            niter=1,
        )
    except Exception as exc:  # noqa: BLE001
        raise HarmonyError(f"Harmony separation failed: {exc}") from exc

    output_dir.mkdir(parents=True, exist_ok=True)
    # Clear previous harmony stems only (keep instrumental if present)
    for name in HARMONY_SOURCES + list(sources):
        old = output_dir / f"{name}.wav"
        if old.exists():
            old.unlink()

    report(0.85, "Writing harmony stems…")
    preferred = [n for n in HARMONY_SOURCES if n in estimates] + [
        n for n in estimates if n not in HARMONY_SOURCES
    ]
    written: list[Path] = []
    for name in preferred:
        est = estimates[name]
        if org_sr != model.sample_rate:
            est = resampy.resample(est, model.sample_rate, org_sr, axis=0)
        # Match original length as closely as possible
        target_len = audio.shape[0]
        if est.shape[0] > target_len:
            est = est[:target_len]
        elif est.shape[0] < target_len:
            pad = np.zeros((target_len - est.shape[0], est.shape[1]), dtype=est.dtype)
            est = np.concatenate([est, pad], axis=0)

        # Write mono (or duplicate to stereo to match mixer expectations)
        if est.ndim == 1:
            est = est[:, None]
        if est.shape[1] == 1:
            # Keep mono — Web Audio handles it fine
            path = output_dir / f"{name}.wav"
            sf.write(str(path), est, org_sr)
        else:
            path = output_dir / f"{name}.wav"
            sf.write(str(path), est, org_sr)
        written.append(path)

    report(1.0, "Harmony parts ready")
    return written
