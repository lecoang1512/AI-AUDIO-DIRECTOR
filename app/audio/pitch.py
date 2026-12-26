"""Pitch shifting (phase-vocoder time-stretch + linear resampling).

Used for the per-clip "Pitch" property (mainly sound effects).  Duration is
preserved.  Quality is suitable for +/- 12 semitones on short effects; it is not
intended as a forensic-quality vocal pitch corrector.
"""

from __future__ import annotations

import numpy as np

from app.audio import dsp


def time_stretch(x: np.ndarray, sr: float, stretch: float, n_fft: int = 1024, hop: int = 256) -> np.ndarray:
    """Phase-vocoder time stretch. ``stretch > 1`` makes the audio longer (same pitch)."""
    x = np.asarray(x, dtype=np.float32)
    single = x.ndim == 1
    x2 = x[:, None] if single else x
    if abs(stretch - 1.0) < 1e-4 or len(x2) == 0:
        return x.copy()
    hs = max(1, int(round(hop * float(stretch))))
    freqs = np.fft.rfftfreq(n_fft, 1.0 / float(sr))
    omega = (2.0 * np.pi * freqs * hop / float(sr)).astype(np.float32)
    channels = []
    for c in range(x2.shape[1]):
        S = dsp.stft(x2[:, c], n_fft, hop)
        n_frames = S.shape[0]
        mag = np.abs(S).astype(np.float32)
        phase = np.angle(S).astype(np.float32)
        acc = phase[0].astype(np.float64)
        out = np.empty_like(S)
        out[0] = (mag[0] * np.exp(1j * acc)).astype(np.complex64)
        ratio = hs / float(hop)
        for k in range(1, n_frames):
            dphi = phase[k].astype(np.float64) - phase[k - 1].astype(np.float64) - omega
            dphi = dphi - 2.0 * np.pi * np.round(dphi / (2.0 * np.pi))
            acc = acc + (omega + dphi) * ratio
            out[k] = (mag[k] * np.exp(1j * acc)).astype(np.complex64)
        y = dsp.istft(out, n_fft, hs)
        target_len = int(round(len(x2) * (hs / float(hop))))
        if len(y) < target_len:
            y = np.pad(y, (0, target_len - len(y)))
        channels.append(y[:target_len])
    result = np.stack(channels, axis=1) if len(channels) > 1 else channels[0][:, None]
    return result[:, 0] if single else result


def resample_linear(x: np.ndarray, target_len: int) -> np.ndarray:
    x = np.asarray(x, dtype=np.float32)
    n = len(x)
    if target_len <= 0:
        return np.zeros((0,) + x.shape[1:], dtype=np.float32)
    if n == 0:
        return np.zeros((target_len,) + x.shape[1:], dtype=np.float32)
    if n == target_len:
        return x.copy()
    idx = np.linspace(0.0, n - 1.0, int(target_len))
    src = np.arange(n, dtype=np.float64)
    if x.ndim == 1:
        return np.interp(idx, src, x).astype(np.float32)
    return np.stack([np.interp(idx, src, x[:, c]) for c in range(x.shape[1])], axis=1).astype(np.float32)


def pitch_shift(x: np.ndarray, sr: float, semitones: float) -> np.ndarray:
    """Shift pitch by ``semitones`` while preserving duration."""
    x = np.asarray(x, dtype=np.float32)
    if abs(float(semitones)) < 1e-3 or len(x) == 0:
        return x.copy()
    rate = float(np.clip(2.0 ** (float(semitones) / 12.0), 0.25, 4.0))
    n = len(x)
    stretched = time_stretch(x, sr, rate)
    return resample_linear(stretched, n)
