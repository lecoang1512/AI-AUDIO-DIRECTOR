"""Pure NumPy DSP primitives.

The engine intentionally relies only on NumPy so the core pipeline runs on any
machine that has FFmpeg + NumPy (no SciPy required).  Filters are applied in the
frequency domain with overlap-add convolution of a truncated impulse response,
which is fast, exact for static filters and easy to test.
"""

from __future__ import annotations

from typing import Callable, Iterable, Sequence

import numpy as np

TWO_PI = 2.0 * np.pi


# ---------------------------------------------------------------------------
# Level helpers
# ---------------------------------------------------------------------------

def db_to_lin(db) -> np.ndarray:
    return 10.0 ** (np.asarray(db, dtype=np.float64) / 20.0)


def lin_to_db(value) -> np.ndarray:
    return 20.0 * np.log10(np.maximum(np.asarray(value, dtype=np.float64), 1e-12))


def ensure_2d(signal: np.ndarray) -> np.ndarray:
    x = np.asarray(signal, dtype=np.float32)
    if x.ndim == 1:
        return x[:, None]
    return x


def to_mono(signal: np.ndarray) -> np.ndarray:
    x = ensure_2d(signal)
    return x.mean(axis=1).astype(np.float32)


def rms_db(signal: np.ndarray) -> float:
    x = np.asarray(signal, dtype=np.float64)
    if x.size == 0:
        return float("-inf")
    rms = float(np.sqrt(np.mean(x * x)))
    return float(20.0 * np.log10(max(rms, 1e-12)))


def sample_peak_db(signal: np.ndarray) -> float:
    x = np.asarray(signal)
    if x.size == 0:
        return float("-inf")
    peak = float(np.max(np.abs(x)))
    return float(20.0 * np.log10(max(peak, 1e-12)))


# ---------------------------------------------------------------------------
# Frequency responses (callables taking a frequency array in Hz)
# ---------------------------------------------------------------------------

def _biquad_H(b: Sequence[float], a: Sequence[float], freqs: np.ndarray, sr: float) -> np.ndarray:
    z1 = np.exp(-1j * TWO_PI * freqs / sr)
    z2 = z1 * z1
    return (b[0] + b[1] * z1 + b[2] * z2) / (a[0] + a[1] * z1 + a[2] * z2)


def _clamp_freq(fc: float, sr: float) -> float:
    return float(min(max(fc, 1.0), sr * 0.49))


def hp_response(fc: float, order: int = 2, sr: float = 48000.0) -> Callable[[np.ndarray], np.ndarray]:
    fc = _clamp_freq(fc, sr)

    def resp(f: np.ndarray) -> np.ndarray:
        r = f / fc
        base = (-(r ** 2)) / (1.0 - r ** 2 + 1j * np.sqrt(2.0) * r)  # 2nd order Butterworth HP
        if order >= 4:
            return base * base
        if order == 1:
            return (1j * r) / (1.0 + 1j * r)
        return base

    return resp


def lp_response(fc: float, order: int = 2, sr: float = 48000.0) -> Callable[[np.ndarray], np.ndarray]:
    fc = _clamp_freq(fc, sr)

    def resp(f: np.ndarray) -> np.ndarray:
        r = f / fc
        base = 1.0 / (1.0 - r ** 2 + 1j * np.sqrt(2.0) * r)
        if order >= 4:
            return base * base
        if order == 1:
            return 1.0 / (1.0 + 1j * r)
        return base

    return resp


def peak_response(f0: float, gain_db: float, q: float = 1.0, sr: float = 48000.0) -> Callable[[np.ndarray], np.ndarray]:
    f0 = _clamp_freq(f0, sr)
    a = 10.0 ** (gain_db / 40.0)
    w0 = TWO_PI * f0 / sr
    alpha = np.sin(w0) / (2.0 * max(q, 0.05))
    cos_w0 = np.cos(w0)
    b = [1.0 + alpha * a, -2.0 * cos_w0, 1.0 - alpha * a]
    den = [1.0 + alpha / a, -2.0 * cos_w0, 1.0 - alpha / a]

    def resp(f: np.ndarray) -> np.ndarray:
        return _biquad_H(b, den, f, sr)

    return resp


def shelf_high_response(f0: float, gain_db: float, q: float = 0.707, sr: float = 48000.0) -> Callable[[np.ndarray], np.ndarray]:
    f0 = _clamp_freq(f0, sr)
    a = 10.0 ** (gain_db / 40.0)
    w0 = TWO_PI * f0 / sr
    alpha = np.sin(w0) / (2.0 * max(q, 0.05))
    cos_w0 = np.cos(w0)
    sq = 2.0 * np.sqrt(a) * alpha
    b = [
        a * ((a + 1.0) + (a - 1.0) * cos_w0 + sq),
        -2.0 * a * ((a - 1.0) + (a + 1.0) * cos_w0),
        a * ((a + 1.0) + (a - 1.0) * cos_w0 - sq),
    ]
    den = [
        (a + 1.0) - (a - 1.0) * cos_w0 + sq,
        2.0 * ((a - 1.0) - (a + 1.0) * cos_w0),
        (a + 1.0) - (a - 1.0) * cos_w0 - sq,
    ]

    def resp(f: np.ndarray) -> np.ndarray:
        return _biquad_H(b, den, f, sr)

    return resp


def notch_response(f0: float, q: float = 25.0, sr: float = 48000.0) -> Callable[[np.ndarray], np.ndarray]:
    f0 = _clamp_freq(f0, sr)
    w0 = TWO_PI * f0 / sr
    alpha = np.sin(w0) / (2.0 * max(q, 0.1))
    cos_w0 = np.cos(w0)
    b = [1.0, -2.0 * cos_w0, 1.0]
    den = [1.0 + alpha, -2.0 * cos_w0, 1.0 - alpha]

    def resp(f: np.ndarray) -> np.ndarray:
        return _biquad_H(b, den, f, sr)

    return resp


def combine_responses(*responses: Callable[[np.ndarray], np.ndarray]) -> Callable[[np.ndarray], np.ndarray]:
    def resp(f: np.ndarray) -> np.ndarray:
        out = np.ones(f.shape, dtype=np.complex128)
        for fn in responses:
            out = out * fn(f)
        return out

    return resp


def biquad_response_fn(b: Sequence[float], a: Sequence[float], sr: float) -> Callable[[np.ndarray], np.ndarray]:
    def resp(f: np.ndarray) -> np.ndarray:
        return _biquad_H(b, a, f, sr)

    return resp


# ---------------------------------------------------------------------------
# Frequency-domain filter with overlap-add
# ---------------------------------------------------------------------------

def freq_filter(
    signal: np.ndarray,
    sr: float,
    response: Callable[[np.ndarray], np.ndarray],
    block_size: int = 1 << 16,
) -> np.ndarray:
    """Apply a static frequency response to a signal (1D or (n, channels)).

    The response is sampled on an FFT grid of size 2*block_size, converted to a
    truncated impulse response of length block_size, then applied to blocks with
    overlap-add convolution.
    """
    x = np.asarray(signal, dtype=np.float32)
    single = x.ndim == 1
    x2 = x[:, None] if single else x
    n, channels = x2.shape
    if n == 0:
        return x.copy()

    block = int(block_size)
    nfft = 2 * block
    freqs = np.fft.rfftfreq(nfft, 1.0 / float(sr))
    h_freq = np.asarray(response(freqs), dtype=np.complex128)
    ir = np.fft.irfft(h_freq, nfft)[:block]
    h_freq_trunc = np.fft.rfft(ir, nfft)

    out = np.zeros((n, channels), dtype=np.float64)
    for c in range(channels):
        xc = x2[:, c]
        for start in range(0, n, block):
            chunk = xc[start:start + block]
            m = len(chunk)
            if m < block:
                chunk = np.pad(chunk, (0, block - m))
            y = np.fft.irfft(np.fft.rfft(chunk, nfft) * h_freq_trunc, nfft)
            end = min(start + block, n)
            out[start:end, c] += y[: end - start]
            tail_end = min(start + nfft, n)
            if tail_end > end:
                out[end:tail_end, c] += y[block: block + (tail_end - end)]
    result = out.astype(np.float32)
    return result[:, 0] if single else result


# ---------------------------------------------------------------------------
# STFT / ISTFT
# ---------------------------------------------------------------------------

def _hann(n_fft: int) -> np.ndarray:
    return np.hanning(n_fft + 1)[:-1].astype(np.float32)  # periodic Hann


def stft(signal: np.ndarray, n_fft: int = 1024, hop: int = 512) -> np.ndarray:
    """Short-time Fourier transform. Returns complex64 array (frames, n_fft//2+1)."""
    x = np.asarray(signal, dtype=np.float32).ravel()
    window = _hann(n_fft)
    pad = n_fft // 2
    xp = np.pad(x, (pad, pad + n_fft))
    n_frames = 1 + (len(xp) - n_fft) // hop
    frames = np.lib.stride_tricks.sliding_window_view(xp, n_fft)[::hop][:n_frames]
    return np.fft.rfft(frames * window, axis=1).astype(np.complex64)


def istft(S: np.ndarray, n_fft: int = 1024, hop: int = 512, length: int | None = None) -> np.ndarray:
    """Inverse STFT matching :func:`stft` (window-normalised overlap-add)."""
    S = np.asarray(S)
    n_frames = S.shape[0]
    window = _hann(n_fft).astype(np.float64)
    frames = np.fft.irfft(S.astype(np.complex128), n_fft, axis=1)
    padded_len = (n_frames - 1) * hop + n_fft
    y = np.zeros(padded_len, dtype=np.float64)
    norm = np.zeros(padded_len, dtype=np.float64)
    w2 = window * window
    for i in range(n_frames):
        pos = i * hop
        y[pos:pos + n_fft] += frames[i] * window
        norm[pos:pos + n_fft] += w2
    y = y / np.maximum(norm, 1e-8)
    start = n_fft // 2
    if length is None:
        end = padded_len - (n_fft // 2)
    else:
        end = start + int(length)
    return y[start:end].astype(np.float32)


# ---------------------------------------------------------------------------
# Envelopes, fades, loops, automation
# ---------------------------------------------------------------------------

def moving_average(x: np.ndarray, win: int, mode: str = "center") -> np.ndarray:
    x = np.asarray(x, dtype=np.float64).ravel()
    n = len(x)
    win = max(1, int(win))
    if n == 0:
        return x.copy()
    if win == 1:
        return x.copy()
    if win > n:
        win = n
    if mode == "center":
        pad_l = win // 2
        pad_r = win - 1 - pad_l
        xp = np.pad(x, (pad_l, pad_r), mode="edge")
    else:  # causal: average of x[i-win+1 .. i]
        xp = np.pad(x, (win - 1, 0), mode="edge")
    cs = np.concatenate([[0.0], np.cumsum(xp)])
    return (cs[win:] - cs[:-win]) / float(win)


def sliding_min_forward(x: np.ndarray, win: int) -> np.ndarray:
    """out[i] = min(x[i : i + win]) with truncated windows at the end (O(n))."""
    x = np.asarray(x, dtype=np.float64)
    n = len(x)
    win = max(1, int(win))
    if win == 1 or n == 0:
        return x.copy()
    pad = (-n) % win
    xp = np.concatenate([x, np.full(pad, x[-1])]) if pad else x.copy()
    blocks = xp.reshape(-1, win)
    prefix = np.minimum.accumulate(blocks, axis=1).ravel()
    suffix = np.minimum.accumulate(blocks[:, ::-1], axis=1)[:, ::-1].ravel()
    idx = np.arange(n)
    second_idx = np.minimum(idx + win - 1, len(xp) - 1)
    return np.minimum(suffix[:n], prefix[second_idx])


def fade_curve(length: int, kind: str = "equal_power", fade_in: bool = True) -> np.ndarray:
    length = int(length)
    if length <= 0:
        return np.zeros(0, dtype=np.float32)
    if length == 1:
        t = np.array([0.0])
    else:
        t = np.linspace(0.0, 1.0, length, endpoint=True)
    if kind == "linear":
        g = t if fade_in else 1.0 - t
    else:  # equal power
        g = np.sin(t * np.pi / 2.0) if fade_in else np.cos(t * np.pi / 2.0)
    return g.astype(np.float32)


def apply_fades(audio: np.ndarray, sr: float, fade_in: float, fade_out: float, curve: str = "equal_power") -> np.ndarray:
    x = np.array(audio, dtype=np.float32, copy=True)
    n = len(x)
    if n == 0:
        return x
    n_in = min(n, max(0, int(round(max(0.0, fade_in) * sr))))
    n_out = min(n, max(0, int(round(max(0.0, fade_out) * sr))))
    if n_in + n_out > n:
        n_out = max(0, n - n_in)
    was_1d = x.ndim == 1
    if was_1d:
        x = x[:, None]
    if n_in > 0:
        g = fade_curve(n_in, curve, True)[:, None]
        x[:n_in] *= g
    if n_out > 0:
        g = fade_curve(n_out, curve, False)[:, None]
        x[n - n_out:] *= g
    return x[:, 0] if was_1d else x


def loop_fill(audio: np.ndarray, target_len: int, crossfade_len: int) -> np.ndarray:
    """Extend audio to ``target_len`` samples by looping with equal-power crossfades."""
    x = np.asarray(audio, dtype=np.float32)
    single = x.ndim == 1
    x2 = x[:, None] if single else x
    n = len(x2)
    target_len = int(max(0, target_len))
    if n == 0:
        out = np.zeros((target_len, x2.shape[1]), dtype=np.float32)
    elif n >= target_len:
        out = x2[:target_len].copy()
    else:
        xf = int(min(max(0, crossfade_len), n // 2))
        if xf < 16:
            reps = int(np.ceil(target_len / n))
            out = np.tile(x2, (reps, 1))[:target_len]
        else:
            step = n - xf
            est_reps = int(np.ceil((target_len - xf) / step)) + 1
            buf_len = (est_reps - 1) * step + n
            buf = np.zeros((buf_len, x2.shape[1]), dtype=np.float32)
            t = np.linspace(0.0, np.pi / 2.0, xf, endpoint=False, dtype=np.float32)
            fin = np.sin(t)[:, None]
            fout = np.cos(t)[:, None]
            buf[:n] += x2
            for k in range(1, est_reps):
                pos = k * step
                buf[pos:pos + xf] *= fout
                seg = x2.copy()
                seg[:xf] *= fin
                buf[pos:pos + n] += seg
            out = buf[:target_len]
    return out[:, 0] if single else out


def apply_gain_automation(audio: np.ndarray, sr: float, points: Iterable[tuple[float, float]] | None, track_gain_db: float = 0.0) -> np.ndarray:
    """Multiply audio by a linear interpolation of (time_s, gain_db) points."""
    x = np.asarray(audio, dtype=np.float32)
    n = len(x)
    if n == 0:
        return x
    pts = sorted((float(t), float(g)) for t, g in (points or []))
    if pts:
        times = np.array([p[0] for p in pts], dtype=np.float64)
        gains = np.array([p[1] for p in pts], dtype=np.float64)
        t = np.arange(n, dtype=np.float64) / float(sr)
        gain_db = np.interp(t, times, gains)
    else:
        gain_db = np.zeros(n, dtype=np.float64)
    gain = db_to_lin(gain_db + float(track_gain_db)).astype(np.float32)
    return x * (gain[:, None] if x.ndim == 2 else gain)


# ---------------------------------------------------------------------------
# Limiter / compressor / ducking helpers
# ---------------------------------------------------------------------------

def limiter(signal: np.ndarray, sr: float, ceiling_db: float = -1.0, lookahead_ms: float = 5.0, release_ms: float = 80.0) -> np.ndarray:
    """Stereo-linked look-ahead peak limiter with smooth attack/release.

    Guarantees that |output| <= ceiling for every sample.
    """
    x = np.asarray(signal, dtype=np.float32)
    single = x.ndim == 1
    x2 = x[:, None] if single else x
    if len(x2) == 0:
        return x.copy()
    ceiling = float(db_to_lin(ceiling_db))
    peak = np.max(np.abs(x2), axis=1).astype(np.float64)
    g = np.minimum(1.0, ceiling / np.maximum(peak, 1e-12))
    if np.all(g >= 1.0):
        return x.copy()
    window = max(1, int(sr * (lookahead_ms + release_ms) / 1000.0))
    rel = max(1, int(sr * release_ms / 1000.0))
    g_la = sliding_min_forward(g, window)
    g_smooth = np.minimum(moving_average(g_la, rel, mode="causal"), 1.0)
    out = (x2 * g_smooth.astype(np.float32)[:, None]).astype(np.float32)
    return out[:, 0] if single else out


def compress(
    signal: np.ndarray,
    sr: float,
    threshold_db: float = -18.0,
    ratio: float = 2.5,
    release_ms: float = 80.0,
    makeup: bool = True,
) -> np.ndarray:
    """Simple stereo-linked feed-forward compressor based on a 20 ms RMS envelope."""
    x = np.asarray(signal, dtype=np.float32)
    single = x.ndim == 1
    x2 = x[:, None] if single else x
    if len(x2) == 0:
        return x.copy()
    ratio = max(1.0, float(ratio))
    link = np.max(np.abs(x2), axis=1).astype(np.float64)
    win = max(1, int(sr * 0.02))
    env = np.sqrt(np.maximum(moving_average(link * link, win, mode="center"), 1e-12))
    level_db = 20.0 * np.log10(env + 1e-12)
    over = np.maximum(0.0, level_db - threshold_db)
    gain_db = -over * (1.0 - 1.0 / ratio)
    gain_db = moving_average(gain_db, max(1, int(sr * release_ms / 1000.0)), mode="center")
    if makeup:
        gain_db = gain_db + 0.5 * (1.0 - 1.0 / ratio) * abs(threshold_db)
    gain = db_to_lin(gain_db).astype(np.float32)
    out = (x2 * gain[:, None]).astype(np.float32)
    return out[:, 0] if single else out


def _morph(mask: np.ndarray, radius: int, dilate: bool) -> np.ndarray:
    mask = np.asarray(mask, dtype=bool)
    n = len(mask)
    if n == 0 or radius <= 0:
        return mask.copy()
    radius = min(radius, n)
    padded = np.pad(mask.astype(np.float64), radius, mode="constant", constant_values=0.0)
    kernel = np.ones(2 * radius + 1, dtype=np.float64)
    conv = np.convolve(padded, kernel, mode="valid")
    return conv > 0.5 if dilate else conv > (2 * radius + 1) - 0.5


def binary_closing(mask: np.ndarray, radius: int) -> np.ndarray:
    """Fill short gaps (<= 2*radius frames) inside True regions."""
    return _morph(_morph(mask, radius, True), radius, False)


def rms_envelope_db(audio: np.ndarray, sr: float, hop_seconds: float = 0.05) -> tuple[np.ndarray, float]:
    """Frame RMS in dBFS for a (n, ch) or (n,) signal."""
    x = ensure_2d(audio).astype(np.float64)
    hop = max(1, int(round(hop_seconds * sr)))
    n = len(x)
    if n == 0:
        return np.zeros(0, dtype=np.float64), hop * hop_seconds
    # mean power across channels
    power = np.mean(x * x, axis=1)
    n_frames = int(np.ceil(n / hop))
    pad = n_frames * hop - n
    if pad:
        power = np.pad(power, (0, pad))
    frames = power.reshape(n_frames, hop).mean(axis=1)
    env = 10.0 * np.log10(np.maximum(frames, 1e-14))
    return env, hop


def duck_gain_curve(
    dialogue_bus: np.ndarray | None,
    sr: float,
    length: int,
    duck_db: float,
    threshold_db: float = -45.0,
    attack: float = 0.08,
    release: float = 0.35,
) -> np.ndarray:
    """Linear gain curve (length samples) that lowers a bed while dialogue is active.

    ``duck_db`` is negative (e.g. -12).  Returns ones when there is no dialogue.
    """
    if dialogue_bus is None or length <= 0 or duck_db >= 0.0:
        return np.ones(max(0, length), dtype=np.float32)
    db = ensure_2d(dialogue_bus)
    if len(db) == 0 or float(np.max(np.abs(db))) < 1e-6:
        return np.ones(length, dtype=np.float32)
    hop_s = 0.05
    env_db, hop = rms_envelope_db(db, sr, hop_s)
    if env_db.size == 0:
        return np.ones(length, dtype=np.float32)
    active = env_db > threshold_db
    if not np.any(active):
        return np.ones(length, dtype=np.float32)
    active = binary_closing(active, radius=3)
    target = np.where(active, float(db_to_lin(duck_db)), 1.0)
    hop_s = hop / float(sr)
    attack = max(1e-3, float(attack))
    release = max(1e-3, float(release))
    ca = float(np.exp(-hop_s / attack))
    cr = float(np.exp(-hop_s / release))
    smooth = np.empty_like(target)
    state = target[0]
    for i in range(len(target)):
        g = target[i]
        coeff = ca if g < state else cr
        state = g + (state - g) * coeff
        smooth[i] = state
    times = (np.arange(len(smooth)) + 0.5) * hop_s
    t = np.arange(length, dtype=np.float64) / float(sr)
    curve = np.interp(t, times, smooth, left=smooth[0], right=smooth[-1])
    return curve.astype(np.float32)


def envelope_peaks(audio: np.ndarray, n_points: int = 1000) -> np.ndarray:
    """Downsampled peak envelope (0..1) for waveform drawing."""
    x = ensure_2d(audio)
    n_points = max(8, int(n_points))
    if len(x) == 0:
        return np.zeros(n_points, dtype=np.float32)
    mono = np.max(np.abs(x), axis=1)
    n = len(mono)
    if n <= n_points:
        idx = np.linspace(0, n - 1, n_points).astype(int)
        return mono[idx].astype(np.float32)
    edges = np.linspace(0, n, n_points + 1).astype(int)
    out = np.empty(n_points, dtype=np.float32)
    for i in range(n_points):
        a = edges[i]
        b = max(a + 1, edges[i + 1])
        out[i] = float(np.max(mono[a:b]))
    peak = float(np.max(out))
    if peak > 0:
        out = out / peak
    return out


def pan_gains(pan: float) -> tuple[float, float]:
    """Constant-power pan law, pan in [-1, 1] -> (left, right) gains."""
    p = float(np.clip(pan, -1.0, 1.0))
    angle = (p + 1.0) * np.pi / 4.0
    return float(np.cos(angle) * np.sqrt(2.0)), float(np.sin(angle) * np.sqrt(2.0))


def apply_pan(audio: np.ndarray, pan: float) -> np.ndarray:
    x = np.asarray(audio, dtype=np.float32)
    if abs(pan) < 1e-4 or x.ndim != 2 or x.shape[1] < 2:
        return x
    lg, rg = pan_gains(pan)
    out = x.copy()
    out[:, 0] *= lg
    out[:, 1] *= rg
    return out
