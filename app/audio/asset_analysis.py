"""Lightweight audio feature extraction used when indexing library assets.

These are deliberately dependency-free heuristics (spectral flux tempo estimate,
RMS-based energy, spectral centroid brightness).  They give useful automatic
metadata for un-tagged files; user supplied tags/moods always take priority.
"""

from __future__ import annotations

import numpy as np

from app.audio import dsp

N_FFT = 1024
HOP = 512


def estimate_bpm(mono: np.ndarray, sr: float) -> float | None:
    """Autocorrelation tempo estimate folded into the 70-180 BPM range."""
    x = np.asarray(mono, dtype=np.float32)
    if len(x) < sr * 4:
        return None
    mag = np.abs(dsp.stft(x, N_FFT, HOP)).astype(np.float32)
    if len(mag) < 30:
        return None
    flux = np.maximum(0.0, np.diff(mag, axis=0)).sum(axis=1)
    if float(flux.std()) <= 1e-9:
        return None
    flux = np.maximum(flux - dsp.moving_average(flux, 43, mode="center"), 0.0)
    if float(flux.std()) <= 1e-9:
        return None
    fps = sr / float(HOP)
    ac = np.correlate(flux, flux, mode="full")[len(flux) - 1:]
    if ac[0] <= 0:
        return None
    lag_min = max(1, int(round(60.0 / 180.0 * fps)))
    lag_max = min(len(ac) - 1, int(round(60.0 / 55.0 * fps)))
    if lag_max <= lag_min + 2:
        return None
    window = ac[lag_min:lag_max + 1]
    best = int(np.argmax(window)) + lag_min
    confidence = float(ac[best] / ac[0])
    if confidence < 0.12:
        return None
    bpm = 60.0 * fps / float(best)
    while bpm < 70.0:
        bpm *= 2.0
    while bpm > 180.0:
        bpm /= 2.0
    return round(float(bpm), 1)


def heuristic_mood(energy: float, brightness: float, bpm: float | None) -> str:
    if energy < 0.3:
        return "calm"
    if energy >= 0.65 and bpm is not None and bpm >= 110:
        return "energetic"
    if brightness < 0.35:
        return "cinematic" if energy > 0.45 else "emotional"
    if energy > 0.55:
        return "uplifting"
    return "documentary"


def analyze_audio_features(mono: np.ndarray, sr: float) -> dict:
    """Return bpm, energy (0..1), brightness (0..1), centroid and a mood hint."""
    x = np.asarray(mono, dtype=np.float32)
    if len(x) == 0:
        return {"bpm": None, "energy": 0.0, "brightness": 0.0, "centroid_hz": 0.0, "onset_rate": 0.0, "rms_dbfs": -120.0, "mood_hint": ""}
    duration = len(x) / float(sr)
    rms = float(np.sqrt(np.mean(x.astype(np.float64) ** 2)))
    rms_dbfs = float(20.0 * np.log10(max(rms, 1e-9)))
    mag = np.abs(dsp.stft(x, N_FFT, HOP)).astype(np.float64)
    freqs = np.fft.rfftfreq(N_FFT, 1.0 / float(sr))
    power = mag * mag
    total_power = float(power.sum()) + 1e-12
    centroid = float((power.sum(axis=0) * freqs).sum() / total_power)
    # onset rate: peaks in positive spectral flux
    if len(mag) > 4:
        flux = np.maximum(0.0, np.diff(mag, axis=0)).sum(axis=1)
        flux = flux - dsp.moving_average(flux, 21, mode="center")
        thresh = float(flux.mean() + flux.std())
        peaks = 0
        last = -10
        for i in range(1, len(flux) - 1):
            if flux[i] > thresh and flux[i] >= flux[i - 1] and flux[i] > flux[i + 1] and i - last > 4:
                peaks += 1
                last = i
        onset_rate = peaks / max(duration, 1e-6)
    else:
        onset_rate = 0.0
    bpm = estimate_bpm(x, sr)
    density = float(np.clip(onset_rate / 6.0, 0.0, 1.0))
    level_energy = float(np.clip((rms_dbfs + 38.0) / 32.0, 0.0, 1.0))
    energy = float(np.clip(0.6 * level_energy + 0.4 * density, 0.0, 1.0))
    brightness = float(np.clip((centroid - 500.0) / 3500.0, 0.0, 1.0))
    return {
        "bpm": bpm,
        "energy": round(energy, 3),
        "brightness": round(brightness, 3),
        "centroid_hz": round(centroid, 1),
        "onset_rate": round(onset_rate, 2),
        "rms_dbfs": round(rms_dbfs, 2),
        "mood_hint": heuristic_mood(energy, brightness, bpm),
    }
