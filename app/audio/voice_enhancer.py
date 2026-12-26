"""Dialogue / voice enhancement chain in pure NumPy.

Chain (each step optional through :class:`VoiceSettings`):

1. Clipping detection (reported, not "repaired").
2. High-pass filter + automatic 50/60 Hz hum notch (fundamental + harmonics).
3. Spectral noise reduction (noise profile estimated from the quietest frames)
   combined with a dynamic de-esser in the same STFT pass.
4. Gentle corrective EQ (low-mid cut + presence lift).
5. Stereo-linked compressor with automatic makeup.
6. Dialogue bus loudness normalisation + safety limiter.

The processing is intentionally conservative to preserve natural voice
characteristics.  The module returns a JSON-friendly report for the QC and the
sound-design report.
"""

from __future__ import annotations

import time

import numpy as np

from app.audio import dsp, loudness
from app.core.models import VoiceSettings

N_FFT = 1024
HOP = 512
SEGMENT_SECONDS = 120.0


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def count_clipping_events(signal: np.ndarray, threshold: float = 0.999) -> int:
    x = dsp.ensure_2d(signal)
    hot = np.max(np.abs(x), axis=1) >= threshold
    if not np.any(hot):
        return 0
    diffs = np.diff(hot.astype(np.int8))
    starts = int(np.sum(diffs == 1))
    if hot[0]:
        starts += 1
    return starts


def detect_hum_frequency(signal: np.ndarray, sr: float) -> int | None:
    """Detect whether 50 Hz or 60 Hz mains hum is present. Returns 50/60 or None."""
    mono = dsp.to_mono(signal)
    if len(mono) < sr * 0.5:
        return None
    seg = mono[: min(len(mono), int(sr * 20))].astype(np.float64)
    spec = np.abs(np.fft.rfft(seg * np.hanning(len(seg))))
    freqs = np.fft.rfftfreq(len(seg), 1.0 / float(sr))
    scores: dict[int, float] = {}
    for fc in (50, 60):
        band = (freqs >= fc - 1.5) & (freqs <= fc + 1.5)
        if not np.any(band):
            scores[fc] = 0.0
            continue
        peak = float(np.max(spec[band]))
        neigh = ((freqs >= fc - 6) & (freqs <= fc - 3)) | ((freqs >= fc + 3) & (freqs <= fc + 6))
        base = float(np.median(spec[neigh])) if np.any(neigh) else 1e-9
        scores[fc] = peak / max(base, 1e-9)
    best = max(scores, key=scores.get)
    return int(best) if scores[best] >= 4.0 else None


def estimate_noise_profile(mono: np.ndarray, sr: float) -> np.ndarray:
    """Per-bin noise magnitude from the quietest ~8% of STFT frames."""
    seg = np.asarray(mono, dtype=np.float32)[: int(min(len(mono), sr * 120))]
    if len(seg) < N_FFT * 2:
        return np.zeros(N_FFT // 2 + 1, dtype=np.float32)
    S = dsp.stft(seg, N_FFT, HOP)
    mag = np.abs(S).astype(np.float32)
    energy = np.sum(mag * mag, axis=1)
    k = max(3, min(len(energy), int(len(energy) * 0.08)))
    idx = np.argsort(energy)[:k]
    noise = mag[idx].mean(axis=0)
    kernel = np.array([0.25, 0.5, 0.25], dtype=np.float32)
    noise = np.convolve(np.pad(noise, 1, mode="edge"), kernel, mode="valid")
    return noise.astype(np.float32)


def _smooth_time(g: np.ndarray, k: int = 3) -> np.ndarray:
    r = k // 2
    if r == 0:
        return g
    padded = np.pad(g, ((r, r), (0, 0)), mode="edge")
    acc = np.zeros_like(g)
    for i in range(k):
        acc = acc + padded[i:i + len(g)]
    return (acc / float(k)).astype(np.float32)


def _spectral_pass(seg: np.ndarray, sr: float, noise_profile: np.ndarray | None, settings: VoiceSettings) -> np.ndarray:
    """Noise reduction + de-essing for a (n, ch) segment (same gain on all channels)."""
    channels = seg.shape[1]
    S_list = [dsp.stft(seg[:, c], N_FFT, HOP) for c in range(channels)]
    mag = np.mean([np.abs(S) for S in S_list], axis=0).astype(np.float32)
    gain = np.ones_like(mag)
    bins = mag.shape[1]

    if settings.denoise and settings.denoise_strength > 0 and noise_profile is not None and len(noise_profile) == bins:
        strength = float(np.clip(settings.denoise_strength, 0.0, 0.95))
        ratio = noise_profile[None, :] / (mag + 1e-9)
        gd = 1.0 - strength * ratio
        floor = max(0.05, 0.04 + 0.15 * (1.0 - strength))
        gd = np.clip(gd, floor, 1.0).astype(np.float32)
        gain *= _smooth_time(gd, 3)

    if settings.deess and settings.deess_strength > 0 and bins > 16:
        freqs = np.fft.rfftfreq(N_FFT, 1.0 / float(sr))
        band = (freqs >= 4500.0) & (freqs <= 11000.0)
        if np.any(band):
            power = mag.astype(np.float64) ** 2
            band_energy = power[:, band].sum(axis=1)
            total_energy = power.sum(axis=1) + 1e-12
            fraction = band_energy / total_energy
            threshold = 0.24
            max_db = 2.0 + 6.0 * float(np.clip(settings.deess_strength, 0.0, 1.0))
            floor_g = float(10.0 ** (-max_db / 20.0))
            gs = np.ones(len(fraction), dtype=np.float32)
            hot = fraction > threshold
            gs[hot] = np.clip((threshold / fraction[hot]) ** 0.8, floor_g, 1.0).astype(np.float32)
            gs = _smooth_time(gs[:, None], 3)[:, 0]
            gain[:, band] *= gs[:, None]

    outputs = []
    for S in S_list:
        out = (S * gain).astype(np.complex64)
        outputs.append(dsp.istft(out, N_FFT, HOP, length=len(seg)))
    return np.stack(outputs, axis=1) if len(outputs) > 1 else outputs[0][:, None]


def _spectral_pass_segmented(x: np.ndarray, sr: float, noise_profile: np.ndarray | None, settings: VoiceSettings) -> np.ndarray:
    n = len(x)
    core = int(SEGMENT_SECONDS * sr)
    if n <= core * 1.2:
        return _spectral_pass(x, sr, noise_profile, settings)
    ctx = int(0.25 * sr)
    out = np.empty_like(x)
    pos = 0
    while pos < n:
        end_core = min(n, pos + core)
        a = max(0, pos - ctx)
        b = min(n, end_core + ctx)
        processed = _spectral_pass(x[a:b], sr, noise_profile, settings)
        out[pos:end_core] = processed[pos - a: pos - a + (end_core - pos)]
        pos = end_core
    return out


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def process_dialogue(
    signal: np.ndarray,
    sr: float,
    settings: VoiceSettings,
    progress=None,
) -> tuple[np.ndarray, dict]:
    """Run the voice enhancement chain. Returns ``(processed_audio, report)``."""
    t0 = time.time()
    x = dsp.ensure_2d(signal)
    if x.shape[1] > 2:
        x = x[:, :2]
    x = x.astype(np.float32, copy=True)
    n = len(x)
    report: dict = {
        "enabled": bool(settings.enabled),
        "profile": settings.profile,
        "clipping_events": int(count_clipping_events(x)),
        "hum_detected_hz": None,
        "loudness_before_lufs": None,
        "loudness_after_lufs": None,
        "noise_floor_before_db": None,
        "noise_floor_after_db": None,
        "gain_applied_db": 0.0,
        "sample_peak_after_db": None,
        "processing_seconds": 0.0,
    }
    if n == 0:
        return x, report

    env_before, _ = dsp.rms_envelope_db(x, sr, 0.02)
    if env_before.size:
        report["noise_floor_before_db"] = round(float(np.percentile(env_before, 10)), 2)
    before = loudness.integrated_lufs(x, sr)
    report["loudness_before_lufs"] = round(float(before), 2) if np.isfinite(before) else None

    if not settings.enabled:
        report["loudness_after_lufs"] = report["loudness_before_lufs"]
        report["noise_floor_after_db"] = report["noise_floor_before_db"]
        report["sample_peak_after_db"] = round(float(dsp.sample_peak_db(x)), 2)
        report["processing_seconds"] = round(time.time() - t0, 3)
        return x, report

    # 1) high-pass + hum notches
    responses = []
    if settings.highpass_hz and settings.highpass_hz > 0:
        responses.append(dsp.hp_response(float(settings.highpass_hz), 2, sr))
    hum_freq: int | None = None
    if settings.hum_removal:
        hum_freq = int(settings.hum_freq) if settings.hum_freq else detect_hum_frequency(x, sr)
        if hum_freq:
            for mult in (1, 2, 3):
                f = hum_freq * mult
                if f < sr * 0.45:
                    responses.append(dsp.notch_response(float(f), 25.0, sr))
    report["hum_detected_hz"] = hum_freq
    if responses:
        x = dsp.freq_filter(x, sr, dsp.combine_responses(*responses))

    # 2) spectral noise reduction + de-essing
    if (settings.denoise and settings.denoise_strength > 0) or (settings.deess and settings.deess_strength > 0):
        noise_profile = estimate_noise_profile(dsp.to_mono(x), sr) if settings.denoise else None
        x = _spectral_pass_segmented(x, sr, noise_profile, settings)

    # 3) EQ
    if settings.eq:
        eq_resp = dsp.combine_responses(
            dsp.peak_response(250.0, float(settings.lowmid_cut_db), 0.9, sr),
            dsp.peak_response(3000.0, float(settings.presence_db), 0.8, sr),
        )
        x = dsp.freq_filter(x, sr, eq_resp)

    # 4) compressor
    if settings.compressor and settings.comp_ratio > 1.0:
        x = dsp.compress(x, sr, threshold_db=float(settings.comp_threshold_db), ratio=float(settings.comp_ratio))

    # 5) loudness normalisation + safety limiter
    if settings.normalize_lufs is not None:
        current = loudness.integrated_lufs(x, sr)
        if np.isfinite(current):
            gain_db = float(np.clip(float(settings.normalize_lufs) - current, -12.0, 24.0))
            x = (x * float(dsp.db_to_lin(gain_db))).astype(np.float32)
            report["gain_applied_db"] = round(gain_db, 2)
    if dsp.sample_peak_db(x) > -0.5:
        x = dsp.limiter(x, sr, ceiling_db=-0.5, lookahead_ms=5.0, release_ms=100.0)

    env_after, _ = dsp.rms_envelope_db(x, sr, 0.02)
    if env_after.size:
        report["noise_floor_after_db"] = round(float(np.percentile(env_after, 10)), 2)
    after = loudness.integrated_lufs(x, sr)
    report["loudness_after_lufs"] = round(float(after), 2) if np.isfinite(after) else None
    report["sample_peak_after_db"] = round(float(dsp.sample_peak_db(x)), 2)
    report["processing_seconds"] = round(time.time() - t0, 3)
    return x, report
