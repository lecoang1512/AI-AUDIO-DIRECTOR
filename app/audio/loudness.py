"""ITU-R BS.1770-4 loudness, EBU Tech 3342 LRA and true-peak measurement in pure NumPy.

Validated against FFmpeg's ``ebur128`` filter in the test-suite.
"""

from __future__ import annotations

from functools import lru_cache

import numpy as np

from app.audio import dsp

LOUDNESS_OFFSET = -0.691


def k_weighting_coeffs(sr: float) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """K-weighting biquad coefficients for an arbitrary sample rate (BS.1770)."""
    # Stage 1: high-shelf "pre-filter"
    f0 = 1681.974450955533
    gain = 3.999843853973347
    q = 0.7071752369554196
    k = np.tan(np.pi * f0 / sr)
    vh = 10.0 ** (gain / 20.0)
    vb = vh ** 0.4996667741545416
    a0 = 1.0 + k / q + k * k
    b1 = np.array([(vh + vb * k / q + k * k) / a0, 2.0 * (k * k - vh) / a0, (vh - vb * k / q + k * k) / a0])
    a1 = np.array([1.0, 2.0 * (k * k - 1.0) / a0, (1.0 - k / q + k * k) / a0])
    # Stage 2: RLB high-pass filter
    f0 = 38.13547087602444
    q = 0.5003270373238773
    k = np.tan(np.pi * f0 / sr)
    a0 = 1.0 + k / q + k * k
    b2 = np.array([1.0 / a0, -2.0 / a0, 1.0 / a0])
    a2 = np.array([1.0, 2.0 * (k * k - 1.0) / a0, (1.0 - k / q + k * k) / a0])
    return b1, a1, b2, a2


@lru_cache(maxsize=16)
def _k_response(sr: float):
    b1, a1, b2, a2 = k_weighting_coeffs(sr)
    r1 = dsp.biquad_response_fn(b1, a1, sr)
    r2 = dsp.biquad_response_fn(b2, a2, sr)
    return dsp.combine_responses(r1, r2)


def k_weight(signal: np.ndarray, sr: float) -> np.ndarray:
    return dsp.freq_filter(signal, sr, _k_response(float(sr)))


def _loudness_from_power(power: np.ndarray) -> np.ndarray:
    with np.errstate(divide="ignore"):
        return LOUDNESS_OFFSET + 10.0 * np.log10(np.maximum(power, 1e-30))


def _prefix_energy(y: np.ndarray) -> list[np.ndarray]:
    """Cumulative energy (prefix sums of y²) for each channel — computed once per signal."""
    out: list[np.ndarray] = []
    for c in range(y.shape[1]):
        yc = np.asarray(y[:, c], dtype=np.float64)
        out.append(np.concatenate([[0.0], np.cumsum(yc * yc)]))
    return out


def _block_powers_from_prefix(prefix: list[np.ndarray], n: int, sr: float, block_s: float, hop_s: float) -> np.ndarray:
    """Mean-square powers over *block_s* / *hop_s* blocks from cumulative energies."""
    if n <= 0:
        return np.zeros(0, dtype=np.float64)
    block = max(1, int(round(block_s * sr)))
    hop = max(1, int(round(hop_s * sr)))
    if n < block:
        # a single block, zero-padded to the block length
        total = sum(float(p[n]) for p in prefix) / float(block)
        return np.array([total], dtype=np.float64)
    starts = np.arange(0, n - block + 1, hop)
    total = np.zeros(len(starts), dtype=np.float64)
    for p in prefix:
        total += (p[starts + block] - p[starts]) / float(block)
    return total


def _block_powers_from_weighted(y: np.ndarray, sr: float, block_s: float, hop_s: float) -> np.ndarray:
    """Mean-square powers of K-weighted signal *y* over 400 ms / gating blocks."""
    y = np.asarray(y)
    if y.shape[0] == 0:
        return np.zeros(0, dtype=np.float64)
    return _block_powers_from_prefix(_prefix_energy(y), int(y.shape[0]), sr, block_s, hop_s)


def _block_powers(signal: np.ndarray, sr: float, block_s: float, hop_s: float) -> np.ndarray:
    x = dsp.ensure_2d(signal).astype(np.float32)
    if len(x) == 0:
        return np.zeros(0, dtype=np.float64)
    return _block_powers_from_weighted(k_weight(x, sr), sr, block_s, hop_s)


def _integrated_from_powers(power: np.ndarray) -> float:
    if power.size == 0:
        return float("-inf")
    loud = _loudness_from_power(power)
    abs_gate = (power > 0) & (loud > -70.0)
    if not np.any(abs_gate):
        return float("-inf")
    relative = _loudness_from_power(np.array([power[abs_gate].mean()]))[0] - 10.0
    keep = abs_gate & (loud > relative)
    if not np.any(keep):
        return float("-inf")
    return float(_loudness_from_power(np.array([power[keep].mean()]))[0])


def _integrated_from_weighted(y: np.ndarray, sr: float) -> float:
    return _integrated_from_powers(_block_powers_from_weighted(y, sr, 0.4, 0.1))


def integrated_lufs(signal: np.ndarray, sr: float) -> float:
    """Gated integrated loudness (LUFS). Returns -inf for silence."""
    x = dsp.ensure_2d(signal).astype(np.float32)
    if len(x) == 0:
        return float("-inf")
    return _integrated_from_weighted(k_weight(x, sr), sr)


def momentary_max_lufs(signal: np.ndarray, sr: float) -> float:
    x = dsp.ensure_2d(signal).astype(np.float32)
    if len(x) == 0:
        return float("-inf")
    power = _block_powers_from_weighted(k_weight(x, sr), sr, 0.4, 0.1)
    power = power[power > 0]
    if power.size == 0:
        return float("-inf")
    return float(np.max(_loudness_from_power(power)))


def _short_term_from_powers(power: np.ndarray) -> float:
    power = power[power > 0]
    if power.size == 0:
        return float("-inf")
    return float(np.max(_loudness_from_power(power)))


def _short_term_from_weighted(y: np.ndarray, sr: float) -> float:
    return _short_term_from_powers(_block_powers_from_weighted(y, sr, 3.0, 0.1))


def short_term_max_lufs(signal: np.ndarray, sr: float) -> float:
    x = dsp.ensure_2d(signal).astype(np.float32)
    if len(x) == 0:
        return float("-inf")
    return _short_term_from_weighted(k_weight(x, sr), sr)


def _lra_from_powers(power: np.ndarray) -> float:
    if power.size < 2:
        return 0.0
    loud = _loudness_from_power(power)
    abs_gate = (power > 0) & (loud > -70.0)
    if not np.any(abs_gate):
        return 0.0
    relative = _loudness_from_power(np.array([power[abs_gate].mean()]))[0] - 20.0
    keep = abs_gate & (loud > relative)
    if np.sum(keep) < 2:
        return 0.0
    values = loud[keep]
    return float(np.percentile(values, 95) - np.percentile(values, 10))


def _lra_from_weighted(y: np.ndarray, sr: float) -> float:
    return _lra_from_powers(_block_powers_from_weighted(y, sr, 3.0, 1.0))


def loudness_range(signal: np.ndarray, sr: float) -> float:
    """EBU Tech 3342 loudness range (LU)."""
    x = dsp.ensure_2d(signal).astype(np.float32)
    if len(x) == 0:
        return 0.0
    return _lra_from_weighted(k_weight(x, sr), sr)


# ---------------------------------------------------------------------------
# True peak (4x oversampling by polyphase windowed-sinc interpolation)
# ---------------------------------------------------------------------------

def _interp_kernel(oversample: int = 4, taps_per_phase: int = 12) -> np.ndarray:
    total = 2 * oversample * taps_per_phase + 1
    m = np.arange(total) - total // 2
    h = np.sinc(m / float(oversample)) * np.kaiser(total, 8.0)
    h = h / (h.sum() / float(oversample))
    return h


def true_peak_db(signal: np.ndarray, sr: float, oversample: int = 4) -> float:
    """Inter-sample peak estimate in dBTP using 4x polyphase oversampling.

    Equivalent to convolving the zero-stuffed signal with the windowed-sinc
    interpolation kernel, but evaluated per polyphase branch with a short direct
    convolution (``np.convolve``) — same result, several times faster than the
    previous FFT-based version, which matters for every mixer preview re-render.
    """
    x = dsp.ensure_2d(signal)
    n = len(x)
    if n == 0:
        return float("-inf")
    kernel = _interp_kernel(oversample)
    context = len(kernel) // 2
    peak = 0.0
    for c in range(x.shape[1]):
        xc = x[:, c].astype(np.float64)
        for phase in range(oversample):
            taps = kernel[phase::oversample]
            conv = np.convolve(xc, taps, mode="full")
            if n > 2 * context:
                lo, hi = context, n - context
            else:  # extremely short signal: measure everything
                lo, hi = 0, len(conv)
            if hi > lo:
                peak = max(peak, float(np.max(np.abs(conv[lo:hi]))))
    return float(20.0 * np.log10(max(peak, 1e-12)))


def measure(signal: np.ndarray, sr: float, with_true_peak: bool = True) -> dict:
    """Full loudness report for a signal (K-weighting computed once)."""
    x = dsp.ensure_2d(signal).astype(np.float32)
    if len(x) == 0:
        integrated, st_max, lra = float("-inf"), float("-inf"), 0.0
    else:
        y = k_weight(x, sr)
        prefix = _prefix_energy(y)
        n = int(y.shape[0])
        integrated = _integrated_from_powers(_block_powers_from_prefix(prefix, n, sr, 0.4, 0.1))
        st_max = _short_term_from_powers(_block_powers_from_prefix(prefix, n, sr, 3.0, 0.1))
        lra = _lra_from_powers(_block_powers_from_prefix(prefix, n, sr, 3.0, 1.0))
    sample_peak = dsp.sample_peak_db(x)
    tp = true_peak_db(x, sr) if with_true_peak else sample_peak
    return {
        "integrated_lufs": round(float(integrated), 2) if np.isfinite(integrated) else None,
        "short_term_max_lufs": round(float(st_max), 2) if np.isfinite(st_max) else None,
        "loudness_range_lu": round(float(lra), 2),
        "true_peak_db": round(float(tp), 2) if np.isfinite(tp) else None,
        "sample_peak_db": round(float(sample_peak), 2) if np.isfinite(sample_peak) else None,
        "crest_factor_db": round(float(tp - integrated), 2) if np.isfinite(integrated) and np.isfinite(tp) else None,
        "duration": round(len(x) / float(sr), 3),
        "channels": int(x.shape[1]),
    }


def parse_ffmpeg_ebur128(stderr_text: str) -> dict:
    """Parse the summary FFmpeg prints for ``-af ebur128=peak=true``."""
    import re

    result: dict = {}
    # The summary block lines start with whitespace (per-frame log lines do not).
    m = re.search(r"^\s+I:\s+(-?[\d.]+)\s+LUFS", stderr_text, re.M)
    if m:
        result["integrated_lufs"] = float(m.group(1))
    m = re.search(r"^\s+LRA:\s+(-?[\d.]+)\s+LU", stderr_text, re.M)
    if m:
        result["loudness_range_lu"] = float(m.group(1))
    m = re.search(r"^\s+Peak:\s+(-?[\d.]+)\s+dBFS", stderr_text, re.M)
    if m:
        result["true_peak_db"] = float(m.group(1))
    return result
