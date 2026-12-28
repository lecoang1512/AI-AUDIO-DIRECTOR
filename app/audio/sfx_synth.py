"""Procedural sound-effect synthesis (pure numpy) for the SFX designer.

When the user's SFX library has no suitable asset for a context moment (scene
transition, impact, UI/pop accent, suspense accent…), the sound effect designer
asks this module to **synthesise** one from scratch instead of skipping the
placement.  Everything is deterministic (seeded RNG) so the same design always
produces the same WAV files, which are written once to
``<home>/generated/sfx/sfx_<recipe>_<seed>.wav`` (48 kHz, stereo, 24-bit PCM)
and reused afterwards.

Recipes (chosen from the context category + keywords, see :func:`choose_recipe`):

===========  ================================================================
category     recipes
===========  ================================================================
transitions  ``whoosh``, ``swipe``, ``riser``
impacts      ``impact``, ``boom``, ``hit``
ui           ``pop``, ``click``, ``boing``, ``chime``, ``glitch``
real_world   ``thud``
emotional    ``suspense``, ``swell``
===========  ================================================================

No external audio, sample library or network access is used: only numpy
oscillators, seeded noise and FFT filters, so the generated sounds carry no
third-party licensing obligations.
"""

from __future__ import annotations

import logging
import math
import zlib
from pathlib import Path
from typing import Iterable, Optional

import numpy as np

from app.audio import io
from app.core.util import clamp

logger = logging.getLogger(__name__)

SR_DEFAULT = 48000
SYNTH_VERSION = 1

#: duration range (seconds) for each recipe before the seed / intensity pick
RECIPE_DURATIONS: dict[str, tuple[float, float]] = {
    "whoosh": (0.55, 1.05),
    "swipe": (0.30, 0.50),
    "riser": (1.40, 2.40),
    "impact": (0.90, 1.40),
    "boom": (1.80, 2.80),
    "hit": (0.30, 0.55),
    "pop": (0.10, 0.22),
    "click": (0.04, 0.07),
    "boing": (0.35, 0.65),
    "chime": (0.60, 1.00),
    "glitch": (0.22, 0.42),
    "thud": (0.18, 0.32),
    "suspense": (1.20, 1.90),
    "swell": (0.90, 1.50),
}

RECIPE_LABELS: dict[str, str] = {
    "whoosh": "Whoosh chuyển cảnh",
    "swipe": "Swipe nhanh",
    "riser": "Riser dẫn vào",
    "impact": "Impact",
    "boom": "Boom điện ảnh",
    "hit": "Hit / cú đấm",
    "pop": "Pop",
    "click": "Click",
    "boing": "Boing hài",
    "chime": "Chuông thông báo",
    "glitch": "Glitch kỹ thuật số",
    "thud": "Thud (bước chân / đồ vật)",
    "suspense": "Hồi hộp (drone căng)",
    "swell": "Swell dâng lên",
}

#: keyword → recipe per category, checked in order; the last entry is the default
STYLE_RULES: dict[str, tuple[tuple[tuple[str, ...], str], ...]] = {
    "transitions": (
        (("riser", "rise", "build", "sweep", "uplift"), "riser"),
        (("whoosh",), "whoosh"),
        (("swipe", "slide", "swoosh", "snap", "fast"), "swipe"),
        ((), "whoosh"),
    ),
    "impacts": (
        (("boom", "cinematic", "sub", "rumble", "earthquake"), "boom"),
        (("hit", "punch", "knock", "kick", "stomp", "thud"), "hit"),
        ((), "impact"),
    ),
    "ui": (
        (("glitch", "digital", "tech", "error", "data"), "glitch"),
        (("boing", "comedy", "funny", "cartoon", "spring"), "boing"),
        (("notification", "chime", "bell", "ding", "message", "alert", "success"), "chime"),
        (("click", "tap", "toggle", "button"), "click"),
        ((), "pop"),
    ),
    "real_world": (
        ((), "thud"),
    ),
    "emotional": (
        (("surprise", "accent", "reveal", "swell", "reverse"), "swell"),
        ((), "suspense"),
    ),
}


# ---------------------------------------------------------------------------
# Public helpers
# ---------------------------------------------------------------------------

def choose_recipe(category: str, keywords: Iterable[str] = ()) -> str:
    """Pick a synthesis recipe for a context category + keyword list."""
    text = " " + " ".join(str(k).lower() for k in (keywords or ())) + " "
    rules = STYLE_RULES.get(str(category or "").strip().lower())
    if not rules:
        rules = STYLE_RULES["transitions"]
    for needles, recipe in rules:
        if not needles or any(needle in text for needle in needles):
            return recipe
    return "whoosh"


def seed_for(parts: Iterable[object]) -> int:
    """Stable 32-bit seed from context values (same context → same sound)."""
    payload = "|".join(str(p) for p in parts)
    return zlib.crc32(payload.encode("utf-8")) & 0xFFFFFFFF


def synth_dir_for(home_dir: Optional[Path | str] = None, fallback_dir: Optional[Path | str] = None) -> Path:
    """Folder holding the generated SFX WAV files (persistent, not a throw-away cache)."""
    if home_dir:
        return Path(home_dir).expanduser() / "generated" / "sfx"
    if fallback_dir:
        return Path(fallback_dir).expanduser() / "generated" / "sfx"
    return Path.home() / ".ai_audio_director" / "generated" / "sfx"


def sfx_filename(recipe: str, seed: int) -> str:
    return f"sfx_{recipe}_{int(seed) & 0xFFFFFFFF:08x}.wav"


def recipe_duration(
    recipe: str,
    rng: np.random.Generator,
    intensity: float = 0.5,
    max_duration: Optional[float] = None,
) -> float:
    lo, hi = RECIPE_DURATIONS.get(recipe, (0.4, 0.8))
    span = hi - lo
    dur = lo + span * float(0.25 + 0.6 * float(rng.random()) + 0.15 * clamp(intensity, 0.0, 1.0))
    dur = float(np.clip(dur, 0.03, 5.0))
    if max_duration is not None and float(max_duration) > 0:
        dur = min(dur, max(0.06, float(max_duration)))
    return max(0.03, dur)


def render_sfx(
    recipe: str,
    seed: int = 0,
    sr: int = SR_DEFAULT,
    duration: Optional[float] = None,
    intensity: float = 0.5,
) -> np.ndarray:
    """Synthesise one sound effect. Returns a stereo float32 array (n, 2), peak −3 dBFS."""
    name = str(recipe or "").strip().lower()
    if name not in _RECIPES:
        name = choose_recipe(name if name in STYLE_RULES else "", [name])
    sr = int(sr)
    rng = np.random.default_rng(int(seed) & 0xFFFFFFFF)
    if duration is None or float(duration) <= 0:
        dur = recipe_duration(name, rng, intensity)
    else:
        dur = float(np.clip(float(duration), 0.03, 5.0))
    audio = _RECIPES[name](rng, sr, dur, float(intensity))
    return _finalize(audio, sr)


def ensure_sfx_file(
    synth_dir: Path | str,
    recipe: str,
    seed: int,
    sr: int = SR_DEFAULT,
    duration: Optional[float] = None,
    intensity: float = 0.5,
) -> tuple[Path, float]:
    """Return ``(path, duration_seconds)`` of the cached WAV for this recipe+seed, writing it if needed."""
    folder = Path(synth_dir)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / sfx_filename(recipe, seed)
    if path.is_file():
        try:
            info = io.wav_info(path)
            if int(info.get("frames", 0) or 0) > 0:
                return path, float(info["duration"])
        except Exception:  # noqa: BLE001 - unreadable file → regenerate below
            logger.debug("Regenerating unreadable synth SFX %s", path, exc_info=True)
    audio = render_sfx(recipe, seed=seed, sr=int(sr), duration=duration, intensity=intensity)
    tmp = path.with_suffix(".tmp.wav")
    io.write_wav(tmp, audio, int(sr), 24)
    tmp.replace(path)
    return path, len(audio) / float(sr)


# ---------------------------------------------------------------------------
# DSP building blocks (numpy only)
# ---------------------------------------------------------------------------

def _fft_filter(x: np.ndarray, sr: int, low: Optional[float] = None, high: Optional[float] = None, order: int = 2) -> np.ndarray:
    """Zero-phase low/high-pass filter applied in the frequency domain."""
    x = np.asarray(x, dtype=np.float64)
    n = len(x)
    if n < 8:
        return x.astype(np.float32)
    spec = np.fft.rfft(x)
    freqs = np.maximum(np.fft.rfftfreq(n, 1.0 / float(sr)), 1e-3)
    gain = np.ones_like(freqs)
    if low:
        r = (freqs / float(low)) ** order
        gain *= r / (1.0 + r)
    if high:
        r = (freqs / float(high)) ** order
        gain *= 1.0 / (1.0 + r)
    return np.fft.irfft(spec * gain, n).astype(np.float32)


def _norm(x: np.ndarray, peak: Optional[float] = None, rms: Optional[float] = None) -> np.ndarray:
    x = np.asarray(x, dtype=np.float32)
    if rms is not None:
        value = float(np.sqrt(np.mean(x.astype(np.float64) ** 2))) or 1e-9
        return (x * (float(rms) / value)).astype(np.float32)
    if peak is not None:
        value = float(np.max(np.abs(x))) or 1e-9
        return (x * (float(peak) / value)).astype(np.float32)
    return x


def _noise(
    rng: np.random.Generator,
    n: int,
    sr: int,
    low: Optional[float] = None,
    high: Optional[float] = None,
    pink: bool = False,
    rms: float = 1.0,
) -> np.ndarray:
    x = rng.standard_normal(n).astype(np.float64)
    if pink and n >= 8:
        freqs = np.maximum(np.fft.rfftfreq(n, 1.0 / float(sr)), 20.0)
        x = np.fft.irfft(np.fft.rfft(x) / np.sqrt(freqs), n)
    x = _fft_filter(x, sr, low=low, high=high)
    return _norm(x, rms=rms)


def _sweep_noise(
    rng: np.random.Generator,
    n: int,
    sr: int,
    f0: float,
    f1: float,
    bands: int = 5,
    curve: float = 1.0,
    width_oct: float = 0.65,
    pink: bool = True,
) -> np.ndarray:
    """Band-limited noise whose centre frequency glides from *f0* to *f1*."""
    u = np.linspace(0.0, 1.0, n, dtype=np.float64)
    lo = max(60.0, min(float(f0), float(f1)))
    hi = min(sr * 0.45, max(float(f0), float(f1)))
    centers = np.geomspace(lo, hi, bands) if bands > 1 else np.array([lo])
    base = _noise(rng, n, sr, pink=pink, rms=1.0).astype(np.float64)
    signals = [
        _fft_filter(base, sr, low=c / (2 ** (width_oct / 2.0)), high=c * (2 ** (width_oct / 2.0)))
        for c in centers
    ]
    center_t = float(f0) * (float(f1) / float(f0)) ** (u ** curve)
    log_center = np.log2(np.maximum(center_t, 1.0))
    weights = [
        np.exp(-0.5 * ((log_center - math.log2(float(c))) / width_oct) ** 2)
        for c in centers
    ]
    total = np.sum(weights, axis=0) + 1e-9
    out = np.zeros(n, dtype=np.float64)
    for sig, weight in zip(signals, weights):
        out += sig.astype(np.float64) * weight
    return _norm(out / total, peak=1.0)


def _pan_stereo(mono: np.ndarray, pan_from: float = 0.0, pan_to: float = 0.0, curve: float = 1.0) -> np.ndarray:
    mono = np.asarray(mono, dtype=np.float32)
    n = len(mono)
    u = np.linspace(0.0, 1.0, n, dtype=np.float32) ** float(curve)
    pan = float(pan_from) + (float(pan_to) - float(pan_from)) * u
    angle = (pan + 1.0) * (np.pi / 4.0)
    left = np.cos(angle) * mono
    right = np.sin(angle) * mono
    return np.stack([left, right], axis=1).astype(np.float32)


def _center(mono: np.ndarray) -> np.ndarray:
    return _pan_stereo(mono, 0.0, 0.0)


def _finalize(stereo: np.ndarray, sr: int, peak_db: float = -3.0) -> np.ndarray:
    x = np.asarray(stereo, dtype=np.float32)
    if x.ndim == 1:
        x = np.stack([x, x], axis=1)
    x = x - np.mean(x, axis=0, keepdims=True)
    n = len(x)
    fade_in = min(n, max(1, int(0.002 * sr)))
    fade_out = min(n, max(1, int(0.012 * sr)))
    x[:fade_in] *= np.linspace(0.0, 1.0, fade_in, dtype=np.float32)[:, None]
    x[-fade_out:] *= np.linspace(1.0, 0.0, fade_out, dtype=np.float32)[:, None]
    peak = float(np.max(np.abs(x))) or 1e-9
    x = x * (float(10 ** (peak_db / 20.0)) / peak)
    return np.clip(x, -1.0, 1.0).astype(np.float32)


# ---------------------------------------------------------------------------
# Recipes
# ---------------------------------------------------------------------------

def _recipe_whoosh(rng: np.random.Generator, sr: int, dur: float, intensity: float) -> np.ndarray:
    n = max(64, int(round(sr * dur)))
    u = np.linspace(0.0, 1.0, n, dtype=np.float32)
    up = bool(rng.integers(0, 2))
    f0, f1 = (220.0, 4200.0) if up else (4200.0, 220.0)
    sweep = _sweep_noise(rng, n, sr, f0, f1, bands=5, curve=0.8, width_oct=0.75)
    peak_at = float(rng.uniform(0.38, 0.55))
    env = np.where(u < peak_at, (u / peak_at) ** 2.2, ((1.0 - u) / (1.0 - peak_at)) ** 1.7).astype(np.float32)
    air = _noise(rng, n, sr, low=90, high=520, rms=1.0)
    mono = _norm((0.85 * sweep + 0.3 * air) * env, peak=1.0)
    pan = float(rng.uniform(0.35, 0.65))
    return _pan_stereo(mono, -pan if up else pan, pan if up else -pan, curve=0.9)


def _recipe_swipe(rng: np.random.Generator, sr: int, dur: float, intensity: float) -> np.ndarray:
    n = max(64, int(round(sr * dur)))
    u = np.linspace(0.0, 1.0, n, dtype=np.float32)
    up = bool(rng.random() < 0.6)
    f0, f1 = (700.0, 7500.0) if up else (7500.0, 700.0)
    sweep = _sweep_noise(rng, n, sr, f0, f1, bands=5, curve=0.65, width_oct=0.5)
    env = np.where(u < 0.3, (u / 0.3) ** 2.5, ((1.0 - u) / 0.7) ** 2.0).astype(np.float32)
    mono = _norm(sweep * env, peak=1.0)
    pan = float(rng.uniform(0.6, 0.85))
    return _pan_stereo(mono, -pan if up else pan, pan if up else -pan, curve=0.8)


def _recipe_riser(rng: np.random.Generator, sr: int, dur: float, intensity: float) -> np.ndarray:
    n = max(64, int(round(sr * dur)))
    u = np.linspace(0.0, 1.0, n, dtype=np.float32)
    sweep = _sweep_noise(rng, n, sr, 180.0, 6500.0, bands=6, curve=1.3, width_oct=0.7)
    env = (u ** 2.6).astype(np.float32)
    base = float(rng.uniform(110.0, 160.0))
    freq = base * (2.0 ** (2.2 * u))
    phase = 2.0 * np.pi * np.cumsum(freq.astype(np.float64)) / float(sr)
    tone = (np.sin(phase) + 0.4 * np.sin(2.0 * phase) + 0.25 * np.sin(3.0 * phase)).astype(np.float32)
    tremolo = 0.75 + 0.25 * np.sin(2.0 * np.pi * np.cumsum(4.0 + 10.0 * u.astype(np.float64)) / float(sr)).astype(np.float32)
    mono = _norm((0.7 * sweep + 0.55 * tone * tremolo) * env, peak=1.0)
    return _pan_stereo(mono, -0.25, 0.25, curve=0.9)


def _boom_like(
    rng: np.random.Generator,
    sr: int,
    dur: float,
    *,
    f_start: float,
    f_end: float,
    tau_sub: float,
    tau_body: float,
    body_low: float,
    body_high: float,
    click_gain: float,
    rumble_gain: float,
    rumble_tau: float,
    glide: float = 0.045,
) -> np.ndarray:
    n = max(64, int(round(sr * dur)))
    t = np.arange(n, dtype=np.float64) / float(sr)
    freq = f_end + (f_start - f_end) * np.exp(-t / glide)
    phase = 2.0 * np.pi * np.cumsum(freq) / float(sr)
    sub = np.sin(phase) * np.exp(-t / tau_sub)
    body = _noise(rng, n, sr, low=body_low, high=body_high, rms=1.0).astype(np.float64) * np.exp(-t / tau_body)
    click_n = min(n, int(sr * 0.03))
    click_t = np.arange(click_n, dtype=np.float64) / float(sr)
    click = _fft_filter(rng.standard_normal(click_n), sr, low=600, high=7000) * np.exp(-click_t / 0.005)
    click = _norm(click, peak=1.0).astype(np.float64)
    out = 0.95 * sub + 0.55 * body
    out[:click_n] += click_gain * click
    if rumble_gain > 0:
        rumble = _noise(rng, n, sr, low=22, high=140, rms=1.0).astype(np.float64) * np.exp(-t / rumble_tau)
        out += rumble_gain * rumble
    # make sure the sound dies out before the end of the clip
    tail_frac = max(0.05, 0.35 * dur)
    out *= np.clip((dur - t) / tail_frac, 0.0, 1.0) ** 1.5
    return _norm(out, peak=1.0)


def _recipe_impact(rng: np.random.Generator, sr: int, dur: float, intensity: float) -> np.ndarray:
    mono = _boom_like(
        rng, sr, dur, f_start=90.0 * float(rng.uniform(0.9, 1.1)), f_end=42.0,
        tau_sub=0.22, tau_body=0.10, body_low=70, body_high=1200,
        click_gain=0.7, rumble_gain=0.25, rumble_tau=0.45,
    )
    return _center(mono)


def _recipe_boom(rng: np.random.Generator, sr: int, dur: float, intensity: float) -> np.ndarray:
    mono = _boom_like(
        rng, sr, dur, f_start=68.0, f_end=26.0,
        tau_sub=0.5, tau_body=0.22, body_low=30, body_high=280,
        click_gain=0.35, rumble_gain=0.55, rumble_tau=0.9, glide=0.07,
    )
    return _center(mono)


def _recipe_hit(rng: np.random.Generator, sr: int, dur: float, intensity: float) -> np.ndarray:
    mono = _boom_like(
        rng, sr, dur, f_start=170.0 * float(rng.uniform(0.92, 1.08)), f_end=85.0,
        tau_sub=0.06, tau_body=0.035, body_low=180, body_high=3200,
        click_gain=0.9, rumble_gain=0.0, rumble_tau=0.1, glide=0.02,
    )
    return _center(mono)


def _recipe_pop(rng: np.random.Generator, sr: int, dur: float, intensity: float) -> np.ndarray:
    n = max(64, int(round(sr * dur)))
    t = np.arange(n, dtype=np.float64) / float(sr)
    u = t / float(dur)
    f0 = float(rng.uniform(480.0, 820.0))
    f1 = f0 * float(rng.uniform(1.8, 2.6))
    freq = f0 + (f1 - f0) * (u ** 0.7)
    phase = 2.0 * np.pi * np.cumsum(freq) / float(sr)
    env = ((1.0 - u) ** 2.2) * np.minimum(1.0, t / 0.004)
    tone = np.sin(phase) + 0.25 * np.sin(2.0 * phase)
    return _center(_norm(tone * env, peak=1.0))


def _recipe_click(rng: np.random.Generator, sr: int, dur: float, intensity: float) -> np.ndarray:
    n = max(64, int(round(sr * dur)))
    t = np.arange(n, dtype=np.float64) / float(sr)
    burst = _fft_filter(rng.standard_normal(n), sr, low=1500, high=7000).astype(np.float64) * np.exp(-t / 0.0022)
    tone = np.sin(2.0 * np.pi * 2200.0 * t) * np.exp(-t / 0.004) * 0.5
    return _center(_norm(burst + tone, peak=1.0))


def _recipe_boing(rng: np.random.Generator, sr: int, dur: float, intensity: float) -> np.ndarray:
    n = max(64, int(round(sr * dur)))
    t = np.arange(n, dtype=np.float64) / float(sr)
    f0 = float(rng.uniform(190.0, 280.0))
    wobble = 0.45 * np.sin(2.0 * np.pi * float(rng.uniform(9.0, 14.0)) * t) * np.exp(-t / (dur * 0.55))
    freq = f0 * (1.0 + wobble)
    phase = 2.0 * np.pi * np.cumsum(freq) / float(sr)
    env = np.exp(-t / (dur * 0.42)) * np.minimum(1.0, t / 0.003)
    tone = (np.sin(phase) + 0.35 * np.sin(2.0 * phase) + 0.15 * np.sin(3.0 * phase)) * env
    return _center(_norm(tone, peak=1.0))


def _recipe_chime(rng: np.random.Generator, sr: int, dur: float, intensity: float) -> np.ndarray:
    n = max(64, int(round(sr * dur)))
    t = np.arange(n, dtype=np.float64) / float(sr)
    base = float(rng.uniform(880.0, 1320.0))
    out = np.zeros(n, dtype=np.float64)
    for ratio, amp, tau in ((1.0, 1.0, 0.32), (2.76, 0.35, 0.18), (5.4, 0.18, 0.09)):
        out += amp * np.sin(2.0 * np.pi * base * ratio * t) * np.exp(-t / tau)
    # a soft second strike (ding-ding) for a clearer notification feel
    delay = int(sr * (0.16 if dur >= 0.6 else 0.09))
    if delay < n - 8:
        tail_t = t[: n - delay]
        second = 0.45 * np.sin(2.0 * np.pi * base * 1.5 * tail_t) * np.exp(-tail_t / 0.25)
        second *= np.minimum(1.0, tail_t / 0.002)
        out[delay:] += second
    env = np.minimum(1.0, t / 0.002)
    return _center(_norm(out * env, peak=1.0))


def _recipe_glitch(rng: np.random.Generator, sr: int, dur: float, intensity: float) -> np.ndarray:
    n = max(64, int(round(sr * dur)))
    out = np.zeros(n, dtype=np.float32)
    pos = 0
    while pos < n - 64:
        burst = int(round(float(rng.uniform(0.015, 0.045)) * sr))
        burst = min(burst, n - pos)
        if burst < 16:
            break
        hold = int(rng.integers(6, 24))
        raw = rng.standard_normal(burst).astype(np.float32)
        held = np.repeat(raw[::hold], hold)[:burst]
        seg = _fft_filter(held, sr, low=300, high=6000) * np.hanning(burst).astype(np.float32)
        out[pos:pos + burst] += seg * float(rng.uniform(0.4, 1.0))
        pos += burst + int(round(float(rng.uniform(0.012, 0.04)) * sr))
    return _center(_norm(out, peak=1.0))


def _recipe_thud(rng: np.random.Generator, sr: int, dur: float, intensity: float) -> np.ndarray:
    n = max(64, int(round(sr * dur)))
    t = np.arange(n, dtype=np.float64) / float(sr)
    f0, f1 = 120.0 * float(rng.uniform(0.9, 1.1)), 55.0
    freq = f1 + (f0 - f1) * np.exp(-t / 0.02)
    phase = 2.0 * np.pi * np.cumsum(freq) / float(sr)
    sub = np.sin(phase) * np.exp(-t / 0.055)
    body = _noise(rng, n, sr, low=90, high=700, rms=1.0).astype(np.float64) * np.exp(-t / 0.028)
    return _center(_norm(0.9 * sub + 0.6 * body, peak=1.0))


def _recipe_suspense(rng: np.random.Generator, sr: int, dur: float, intensity: float) -> np.ndarray:
    n = max(64, int(round(sr * dur)))
    t = np.arange(n, dtype=np.float64) / float(sr)
    u = t / float(dur)
    f = float(rng.uniform(52.0, 66.0))
    drone = np.sin(2.0 * np.pi * f * t) + 0.6 * np.sin(2.0 * np.pi * f * 1.06 * t) + 0.35 * np.sin(2.0 * np.pi * f * 1.5 * t)
    high = float(rng.uniform(420.0, 560.0))
    shimmer = np.sin(2.0 * np.pi * high * t) + 0.7 * np.sin(2.0 * np.pi * high * 1.059 * t)
    tremolo = 0.6 + 0.4 * np.sin(2.0 * np.pi * float(rng.uniform(2.5, 4.0)) * t)
    env = np.sin(np.pi * np.clip(u, 0.0, 1.0)) ** 1.2
    mono = _norm((0.6 * drone + 0.22 * shimmer * tremolo) * env, peak=1.0)
    return _pan_stereo(mono, -0.35, 0.35)


def _recipe_swell(rng: np.random.Generator, sr: int, dur: float, intensity: float) -> np.ndarray:
    n = max(64, int(round(sr * dur)))
    u = np.linspace(0.0, 1.0, n, dtype=np.float32)
    sweep = _sweep_noise(rng, n, sr, 350.0, 5200.0, bands=5, curve=1.4, width_oct=0.6)
    env = (u ** 3.0).astype(np.float32)
    mono = _norm(sweep * env, peak=1.0)
    return _pan_stereo(mono, -0.5, 0.5, curve=1.2)


_RECIPES = {
    "whoosh": _recipe_whoosh,
    "swipe": _recipe_swipe,
    "riser": _recipe_riser,
    "impact": _recipe_impact,
    "boom": _recipe_boom,
    "hit": _recipe_hit,
    "pop": _recipe_pop,
    "click": _recipe_click,
    "boing": _recipe_boing,
    "chime": _recipe_chime,
    "glitch": _recipe_glitch,
    "thud": _recipe_thud,
    "suspense": _recipe_suspense,
    "swell": _recipe_swell,
}
