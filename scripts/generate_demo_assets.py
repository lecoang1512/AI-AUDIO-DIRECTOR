#!/usr/bin/env python3
"""Generate an original, royalty-free (CC0) demo sound library.

Everything in this script is synthesized procedurally with NumPy - no samples
are downloaded and nothing is copyrighted.  It produces:

    demo_library/music/*.wav     original music loops (several moods/BPM)
    demo_library/sfx/*.wav       designed sound effects for every category
    demo_library/ambient/*.wav   seamless periodic ambience loops

Usage:
    python scripts/generate_demo_assets.py --out demo_library --index

``--index`` adds the generated files to the local AI Audio Director library
database (``<AAD_HOME>/library.sqlite`` or ``--home``/``--db``).
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

from app.audio import dsp, io  # noqa: E402

SR = 48000
TWO_PI = 2.0 * np.pi


# ---------------------------------------------------------------------------
# Basic synthesis helpers
# ---------------------------------------------------------------------------

def _t(dur: float) -> np.ndarray:
    return np.arange(max(1, int(round(dur * SR))), dtype=np.float64) / SR


def _norm(x: np.ndarray, peak_db: float = -3.0) -> np.ndarray:
    x = np.asarray(x, dtype=np.float64)
    peak = float(np.max(np.abs(x))) if x.size else 0.0
    if peak <= 1e-12:
        return x.astype(np.float32)
    return (x * (10.0 ** (peak_db / 20.0) / peak)).astype(np.float32)


def _stereo(x: np.ndarray, delay_samples: int = 0, width: float = 0.0) -> np.ndarray:
    """Mono → stereo (optional tiny decorrelation for a wider ambience image)."""
    x = np.asarray(x, dtype=np.float32)
    if delay_samples > 0:
        right = np.concatenate([np.zeros(delay_samples, dtype=np.float32), x[:-delay_samples]]) * (1.0 - width) + x * width
    else:
        right = x
    return np.stack([x, right.astype(np.float32)], axis=1)


def _lp(x: np.ndarray, fc: float, order: int = 2) -> np.ndarray:
    return dsp.freq_filter(x, SR, dsp.lp_response(fc, order, SR))


def _hp(x: np.ndarray, fc: float, order: int = 2) -> np.ndarray:
    return dsp.freq_filter(x, SR, dsp.hp_response(fc, order, SR))


def _bp(x: np.ndarray, f1: float, f2: float, order: int = 2) -> np.ndarray:
    return _lp(_hp(x, f1, order), f2, order)


def _bell(u: np.ndarray, center: float, width: float) -> np.ndarray:
    return np.exp(-0.5 * ((u - center) / max(width, 1e-4)) ** 2)


def _sweep_phase(freq: np.ndarray) -> np.ndarray:
    return TWO_PI * np.cumsum(freq) / SR


# ---------------------------------------------------------------------------
# Sound effects
# ---------------------------------------------------------------------------

def sfx_whoosh(dur=0.55, peak=0.45, seed=1, bright=1.0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(dur * SR)
    t = np.arange(n) / SR
    u = t / dur
    noise = rng.standard_normal(n)
    low = _bp(noise, 140, 650)
    mid = _bp(noise, 650, 2600)
    high = _bp(noise, 2600, 9000)
    y = (
        low * _bell(u, peak - 0.14, 0.2) * 0.9
        + mid * _bell(u, peak, 0.15) * bright
        + high * _bell(u, peak + 0.12, 0.11) * 0.7 * bright
    )
    return _norm(dsp.apply_fades(y, SR, 0.01, dur * 0.25), -6.0)


def sfx_swipe(dur=0.24) -> np.ndarray:
    rng = np.random.default_rng(3)
    n = int(dur * SR)
    u = np.linspace(0, 1, n)
    y = _bp(rng.standard_normal(n), 1800, 9000, 2) * (_bell(u, 0.35, 0.2) ** 1.2)
    return _norm(dsp.apply_fades(y, SR, 0.004, 0.06), -8.0)


def sfx_riser_tonal(dur=2.2) -> np.ndarray:
    t = _t(dur)
    u = t / dur
    freq = 170.0 * (5.2 ** u)  # 170 -> ~880 Hz exponential rise
    phase = _sweep_phase(freq)
    tone = np.zeros_like(t)
    for h, amp in enumerate((1.0, 0.5, 0.3, 0.18, 0.1), start=1):
        tone += amp * np.sin(h * phase)
    rng = np.random.default_rng(4)
    noise = _bp(rng.standard_normal(len(t)), 800, 6000) * 0.35
    env = (u ** 1.6) * np.minimum(1.0, (dur - t) / 0.04)
    y = (tone * 0.6 + noise * (u ** 2.0)) * env
    return _norm(y, -5.0)


def sfx_riser_noise(dur=2.4) -> np.ndarray:
    rng = np.random.default_rng(5)
    n = int(dur * SR)
    u = np.linspace(0, 1, n)
    noise = rng.standard_normal(n)
    bands = [(_bp(noise, 150, 700), 0.15), (_bp(noise, 500, 2000), 0.42), (_bp(noise, 1500, 5500), 0.68), (_bp(noise, 4000, 11000), 0.9)]
    y = sum(band * _bell(u, c, 0.24) for band, c in bands) * (u ** 1.4)
    y *= np.minimum(1.0, (1.0 - u) / 0.02)
    return _norm(y, -5.0)


def sfx_reverse_whoosh(dur=0.9) -> np.ndarray:
    rng = np.random.default_rng(6)
    n = int(dur * SR)
    u = np.linspace(0, 1, n)
    noise = rng.standard_normal(n)
    y = (_bp(noise, 600, 3000) * (u ** 2.4) + _bp(noise, 2500, 8000) * (u ** 4.0) * 0.6) * np.minimum(1.0, (1.0 - u) / 0.02)
    return _norm(y, -6.0)


def sfx_impact_deep(dur=1.2) -> np.ndarray:
    t = _t(dur)
    freq = 38.0 + (88.0 - 38.0) * np.exp(-t * 9.0)
    phase = _sweep_phase(freq)
    body = np.sin(phase) * np.exp(-t * 4.5) + 0.45 * np.sin(2.0 * phase) * np.exp(-t * 9.0)
    rng = np.random.default_rng(7)
    click = _bp(rng.standard_normal(len(t)), 700, 4200) * np.exp(-t * 55.0) * 0.35
    y = np.tanh((body + click) * 1.5) * 0.8
    return _norm(dsp.apply_fades(y, SR, 0.002, 0.25), -3.0)


def sfx_boom_cinematic(dur=2.4) -> np.ndarray:
    t = _t(dur)
    freq = 30.0 + (62.0 - 30.0) * np.exp(-t * 3.5)
    phase = _sweep_phase(freq)
    body = np.sin(phase) * np.exp(-t * 2.1) + 0.3 * np.sin(2.0 * phase) * np.exp(-t * 5.0)
    rng = np.random.default_rng(8)
    rumble = _lp(rng.standard_normal(len(t)), 160) * np.exp(-t * 2.4) * 0.8
    y = np.tanh((body + rumble) * 1.4)
    return _norm(dsp.apply_fades(y, SR, 0.003, 0.5), -3.0)


def sfx_punch(dur=0.3) -> np.ndarray:
    t = _t(dur)
    rng = np.random.default_rng(9)
    body = np.sin(_sweep_phase(60.0 + 70.0 * np.exp(-t * 40.0))) * np.exp(-t * 26.0)
    slap = _bp(rng.standard_normal(len(t)), 250, 1400) * np.exp(-t * 45.0) * 0.6
    return _norm(dsp.apply_fades(body + slap, SR, 0.001, 0.05), -4.0)


def sfx_hit_metal(dur=0.5) -> np.ndarray:
    t = _t(dur)
    y = np.zeros_like(t)
    for i, (f, decay) in enumerate(((810.0, 16.0), (1230.0, 20.0), (1670.0, 24.0), (2450.0, 30.0), (3310.0, 36.0))):
        y += (1.0 / (i + 1)) * np.sin(TWO_PI * f * t + i) * np.exp(-t * decay)
    rng = np.random.default_rng(10)
    y += _hp(rng.standard_normal(len(t)), 2000) * np.exp(-t * 120.0) * 0.5
    return _norm(dsp.apply_fades(y, SR, 0.001, 0.08), -6.0)


def sfx_bass_drop(dur=1.6) -> np.ndarray:
    t = _t(dur)
    freq = 32.0 + (150.0 - 32.0) * np.exp(-t * 2.6)
    phase = _sweep_phase(freq)
    y = (np.sin(phase) + 0.35 * np.sin(2 * phase) + 0.15 * np.sin(3 * phase)) * np.exp(-t * 2.0)
    y = np.tanh(y * 1.5)
    return _norm(dsp.apply_fades(y, SR, 0.003, 0.25), -4.0)


def sfx_pop_ui(dur=0.12) -> np.ndarray:
    t = _t(dur)
    freq = 220.0 + 520.0 * np.exp(-t * 38.0)
    y = np.sin(_sweep_phase(freq)) * np.exp(-t * 34.0)
    return _norm(dsp.apply_fades(y, SR, 0.002, 0.02), -8.0)


def sfx_click_ui(dur=0.045) -> np.ndarray:
    t = _t(dur)
    rng = np.random.default_rng(11)
    y = _hp(rng.standard_normal(len(t)), 2500) * np.exp(-t * 260.0) + 0.5 * np.sin(TWO_PI * 3200 * t) * np.exp(-t * 180.0)
    return _norm(dsp.apply_fades(y, SR, 0.0005, 0.008), -8.0)


def sfx_notification_ding(dur=0.7) -> np.ndarray:
    t = _t(dur)
    y = np.zeros_like(t)
    for i, (f, a, d) in enumerate(((1318.5, 1.0, 7.0), (1760.0, 0.5, 9.0), (2637.0, 0.25, 12.0))):
        start = 0.0 if i == 0 else 0.09
        tt = np.maximum(t - start, 0.0)
        y += a * np.sin(TWO_PI * f * t) * np.exp(-tt * d) * (t >= start)
    return _norm(dsp.apply_fades(y, SR, 0.002, 0.1), -8.0)


def sfx_digital_glitch(dur=0.35) -> np.ndarray:
    rng = np.random.default_rng(12)
    n = int(dur * SR)
    t = np.arange(n) / SR
    y = np.zeros(n)
    # random chopped square chirps + noise bursts
    pos = 0
    while pos < n - 100:
        length = int(rng.uniform(0.015, 0.06) * SR)
        seg = slice(pos, min(n, pos + length))
        kind = rng.integers(0, 2)
        if kind == 0:
            f = rng.choice([220.0, 440.0, 880.0, 1760.0, 3520.0])
            y[seg] = np.sign(np.sin(TWO_PI * f * t[seg])) * 0.5
        else:
            y[seg] = rng.standard_normal(seg.stop - seg.start) * 0.6
        pos += length + int(rng.uniform(0.01, 0.05) * SR)
    y = _hp(y, 600)
    return _norm(dsp.apply_fades(y, SR, 0.001, 0.02), -8.0)


def sfx_footsteps(dur=2.0) -> np.ndarray:
    rng = np.random.default_rng(13)
    n = int(dur * SR)
    y = np.zeros(n)
    for i in range(4):
        step_t = i * 0.5 + 0.05
        length = int(0.22 * SR)
        t = np.arange(length) / SR
        thud = _lp(rng.standard_normal(length), 900) * np.exp(-t * 34.0) * (0.7 + 0.3 * rng.random())
        thud += np.sin(TWO_PI * 95.0 * t) * np.exp(-t * 30.0) * 0.7
        start = int(step_t * SR)
        if start + length <= n:
            y[start:start + length] += thud
    return _norm(dsp.apply_fades(y, SR, 0.005, 0.05), -8.0)


def sfx_door_close(dur=0.5) -> np.ndarray:
    t = _t(dur)
    rng = np.random.default_rng(14)
    thud = np.sin(TWO_PI * (70.0 + 40.0 * np.exp(-t * 30.0)) * t) * np.exp(-t * 22.0)
    knock = _bp(rng.standard_normal(len(t)), 250, 1600) * np.exp(-t * 42.0) * 0.7
    latch = _bp(rng.standard_normal(len(t)), 2500, 7000) * np.exp(-((t - 0.08) ** 2) / 0.0005) * 0.25
    return _norm(dsp.apply_fades(thud + knock + latch, SR, 0.002, 0.08), -6.0)


def sfx_car_engine_passby(dur=2.0) -> np.ndarray:
    rng = np.random.default_rng(15)
    n = int(dur * SR)
    u = np.linspace(0, 1, n)
    noise = rng.standard_normal(n)
    env = _bell(u, 0.45, 0.2)
    body = _lp(noise, 500) * env
    tone = np.sin(_sweep_phase(55.0 + 45.0 * _bell(u, 0.45, 0.3))) * env * 0.6
    hiss = _bp(noise, 1200, 5000) * _bell(u, 0.52, 0.14) * 0.25
    return _norm(dsp.apply_fades(body + tone + hiss, SR, 0.05, 0.2), -6.0)


def sfx_keyboard_typing(dur=1.6) -> np.ndarray:
    rng = np.random.default_rng(16)
    n = int(dur * SR)
    y = np.zeros(n)
    tpos = 0.05
    while tpos < dur - 0.12:
        length = int(0.035 * SR)
        t = np.arange(length) / SR
        click = _hp(rng.standard_normal(length), 2200) * np.exp(-t * (180.0 + 80.0 * rng.random()))
        start = int(tpos * SR)
        y[start:start + length] += click * (0.6 + 0.4 * rng.random())
        tpos += float(rng.uniform(0.07, 0.18))
    return _norm(dsp.apply_fades(y, SR, 0.004, 0.05), -10.0)


def sfx_suspense_sting(dur=2.2) -> np.ndarray:
    t = _t(dur)
    u = t / dur
    y = np.zeros_like(t)
    for f, a in ((55.0, 1.0), (58.27, 0.8), (82.41, 0.5), (116.5, 0.25)):
        y += a * np.sin(TWO_PI * f * t + f)
    env = np.sin(np.pi * u) ** 1.5
    rng = np.random.default_rng(17)
    shimmer = _hp(rng.standard_normal(len(t)), 3500) * (u ** 2) * 0.12
    return _norm(dsp.apply_fades(y * env * 0.5 + shimmer, SR, 0.05, 0.3), -7.0)


def sfx_surprise_stab(dur=0.6) -> np.ndarray:
    t = _t(dur)
    rng = np.random.default_rng(18)
    y = np.zeros_like(t)
    for f in (233.0, 247.0, 349.0, 494.0, 698.0):
        y += np.sign(np.sin(TWO_PI * f * t + rng.random() * 6.28)) * 0.25
    y = _lp(y, 5000) * np.exp(-t * 7.0) * np.minimum(1.0, t / 0.004)
    y += _hp(rng.standard_normal(len(t)), 2500) * np.exp(-t * 40.0) * 0.3
    return _norm(dsp.apply_fades(y, SR, 0.002, 0.12), -4.0)


def sfx_comedy_boing(dur=0.6) -> np.ndarray:
    t = _t(dur)
    u = t / dur
    freq = 170.0 + 130.0 * np.exp(-t * 5.0) + 45.0 * np.sin(TWO_PI * 11.0 * t) * np.exp(-t * 2.0)
    y = np.sin(_sweep_phase(freq)) * np.exp(-t * 3.2) * np.minimum(1.0, t / 0.005)
    y += 0.3 * np.sin(2 * _sweep_phase(freq)) * np.exp(-t * 5.0)
    return _norm(dsp.apply_fades(y, SR, 0.002, 0.1), -6.0)


def sfx_drama_hit(dur=1.5) -> np.ndarray:
    base = sfx_impact_deep(1.2).astype(np.float64)
    rng = np.random.default_rng(19)
    n = int(dur * SR)
    y = np.zeros(n)
    y[:len(base)] += base
    tail_len = n - int(0.02 * SR)
    u = np.linspace(0, 1, tail_len)
    tail = _bp(rng.standard_normal(tail_len), 400, 4000) * (u ** 2.5) * 0.25
    tail *= np.linspace(1, 0, tail_len) ** 0.5
    y[int(0.02 * SR):] += tail[:n - int(0.02 * SR)]
    return _norm(dsp.apply_fades(y, SR, 0.002, 0.2), -4.0)


def sfx_cinematic_swell(dur=2.5) -> np.ndarray:
    t = _t(dur)
    u = t / dur
    y = np.zeros_like(t)
    for f in (110.0, 164.8, 220.0, 329.6, 440.0):
        y += np.sin(TWO_PI * f * t) + 0.3 * np.sin(2 * TWO_PI * f * t)
    env = (u ** 2.2) * np.minimum(1.0, (1.0 - u) / 0.03)
    return _norm(dsp.apply_fades(y * env, SR, 0.05, 0.02), -6.0)


# ---------------------------------------------------------------------------
# Ambience loops (built from periodic signals so they loop seamlessly)
# ---------------------------------------------------------------------------

def _periodic_noise(dur: float, rng, shape: Callable[[np.ndarray], np.ndarray]) -> np.ndarray:
    n = int(round(dur * SR))
    freqs = np.fft.rfftfreq(n, 1.0 / SR)
    mag = np.maximum(shape(np.maximum(freqs, 1.0)), 1e-6)
    mag[0] = 0.0
    phase = rng.uniform(0.0, TWO_PI, len(freqs))
    x = np.fft.irfft(mag * np.exp(1j * phase), n)
    return x / (np.max(np.abs(x)) + 1e-12)


def _shape_low(cut: float, order: int = 2):
    return lambda f: 1.0 / (1.0 + (f / cut) ** order)


def _shape_band(fc: float, width_oct: float = 0.9):
    return lambda f: np.exp(-0.5 * (np.log2(np.maximum(f, 20.0) / fc) / width_oct) ** 2)


def _shape_pink(alpha: float = 0.5, f_cut: float = 9000.0):
    return lambda f: (1.0 / np.maximum(f, 20.0) ** alpha) * (1.0 / (1.0 + (f / f_cut) ** 3))


def _loop_add(buf: np.ndarray, sig: np.ndarray, start_sec: float) -> None:
    """Add a sound into a periodic buffer (wraps around the loop boundary)."""
    n = len(buf)
    s = int(round(start_sec * SR)) % n
    idx = (s + np.arange(len(sig))) % n
    np.add.at(buf, idx, sig)


def _bird_chirp(rng, dur: float) -> np.ndarray:
    n = int(dur * SR)
    t = np.arange(n) / SR
    u = t / dur
    f0 = rng.uniform(2600.0, 4300.0)
    f = f0 * (1.0 + 0.13 * np.sin(TWO_PI * rng.uniform(9, 17) * t) + 0.16 * u)
    phase = TWO_PI * np.cumsum(f) / SR
    syllables = int(rng.integers(2, 4))
    env = (np.sin(np.pi * u) ** 1.3) * (0.45 + 0.55 * np.abs(np.sin(np.pi * syllables * u)) ** 0.8)
    return (np.sin(phase) * env).astype(np.float32)


def amb_forest(dur=24.0) -> np.ndarray:
    rng = np.random.default_rng(101)
    n = int(dur * SR)
    wind = _periodic_noise(dur, rng, _shape_pink(0.6, 1800.0)) * 0.22
    leaves = _periodic_noise(dur, rng, _shape_band(5200.0, 0.7)) * 0.05
    buf = (wind + leaves).astype(np.float64)
    for _ in range(16):
        chirp = _bird_chirp(rng, float(rng.uniform(0.14, 0.34))) * float(rng.uniform(0.08, 0.2))
        _loop_add(buf, chirp, float(rng.uniform(0.2, dur - 0.4)))
    return _norm(buf, -12.0)


def amb_city(dur=24.0) -> np.ndarray:
    rng = np.random.default_rng(102)
    n = int(dur * SR)
    u = np.arange(n) / n
    rumble = _periodic_noise(dur, rng, _shape_low(320.0, 2)) * 0.7
    mid = _periodic_noise(dur, rng, _shape_band(900.0, 1.0)) * 0.16
    swell = 0.75 + 0.25 * np.sin(TWO_PI * 2 * u + 0.7) * np.sin(TWO_PI * 3 * u + 1.9)
    y = (rumble * 0.9 + mid) * swell
    return _norm(y, -13.0)


def amb_office(dur=24.0) -> np.ndarray:
    rng = np.random.default_rng(103)
    n = int(dur * SR)
    tone = _periodic_noise(dur, rng, _shape_low(280.0, 2)) * 0.5 + _periodic_noise(dur, rng, _shape_band(1800.0, 0.8)) * 0.05
    buf = tone.astype(np.float64)
    for _ in range(10):
        length = int(0.03 * SR)
        t = np.arange(length) / SR
        click = _hp(rng.standard_normal(length), 2000) * np.exp(-t * 200.0) * float(rng.uniform(0.02, 0.05))
        _loop_add(buf, click.astype(np.float32), float(rng.uniform(0.3, dur - 0.3)))
    return _norm(buf, -20.0)


def amb_restaurant(dur=24.0) -> np.ndarray:
    rng = np.random.default_rng(104)
    n = int(dur * SR)
    u = np.arange(n) / n
    babble = _periodic_noise(dur, rng, _shape_band(700.0, 1.1))
    mod = 0.65 + 0.2 * np.sin(TWO_PI * 5 * u) + 0.12 * np.sin(TWO_PI * 9 * u + 1.0) + 0.08 * np.sin(TWO_PI * 14 * u + 2.0)
    buf = (babble * mod * 0.8).astype(np.float64)
    for _ in range(6):
        t = np.arange(int(0.25 * SR)) / SR
        ping = np.sin(TWO_PI * rng.uniform(3200, 5200) * t) * np.exp(-t * 30.0) * 0.12
        _loop_add(buf, ping.astype(np.float32), float(rng.uniform(0.2, dur - 0.3)))
    return _norm(buf, -13.0)


def amb_beach(dur=24.0) -> np.ndarray:
    rng = np.random.default_rng(105)
    n = int(dur * SR)
    u = np.arange(n) / n
    waves = (0.5 + 0.5 * np.cos(TWO_PI * 3 * u + 0.4)) ** 2.2
    body = _periodic_noise(dur, rng, _shape_low(1300.0, 2)) * waves
    hiss = _periodic_noise(dur, rng, _shape_band(4200.0, 0.9)) * (waves ** 3.0) * 0.4
    return _norm(body + hiss, -11.0)


def amb_factory(dur=24.0) -> np.ndarray:
    rng = np.random.default_rng(106)
    n = int(dur * SR)
    t = np.arange(n) / SR
    hum = 0.55 * np.sin(TWO_PI * 60.0 * t) + 0.3 * np.sin(TWO_PI * 120.0 * t + 0.5) + 0.12 * np.sin(TWO_PI * 180.0 * t + 1.1)
    hum *= 0.85 + 0.15 * np.sin(TWO_PI * 1.5 * t)
    bed = _periodic_noise(dur, rng, _shape_low(450.0, 2)) * 0.5
    buf = (hum * 0.4 + bed).astype(np.float64)
    for k in range(8):
        length = int(0.3 * SR)
        tt = np.arange(length) / SR
        clank = sum(np.sin(TWO_PI * f * tt) * np.exp(-tt * (18 + 6 * i)) * (0.6 ** i) for i, f in enumerate((420.0, 811.0, 1330.0)))
        _loop_add(buf, (clank * 0.15).astype(np.float32), k * 3.0 + 0.6)
    return _norm(buf, -12.0)


def amb_rain(dur=24.0) -> np.ndarray:
    rng = np.random.default_rng(107)
    n = int(dur * SR)
    rain = _periodic_noise(dur, rng, _shape_band(3000.0, 1.2)) * 0.9 + _periodic_noise(dur, rng, _shape_low(900.0, 2)) * 0.3
    buf = rain.astype(np.float64)
    for _ in range(40):
        length = int(0.04 * SR)
        tt = np.arange(length) / SR
        drop = np.sin(TWO_PI * rng.uniform(1800, 4500) * tt) * np.exp(-tt * 120.0) * rng.uniform(0.02, 0.08)
        _loop_add(buf, drop.astype(np.float32), float(rng.uniform(0, dur)))
    return _norm(buf, -12.0)


def amb_thunder(dur=12.0) -> np.ndarray:
    rng = np.random.default_rng(108)
    n = int(dur * SR)
    u = np.arange(n) / n
    env = np.exp(-0.5 * ((u - 0.45) / 0.16) ** 2) ** 1.5
    rumble = _periodic_noise(dur, rng, _shape_low(140.0, 2))
    crack = _periodic_noise(dur, rng, _shape_band(700.0, 1.0)) * np.exp(-0.5 * ((u - 0.35) / 0.03) ** 2) * 0.2
    return _norm(rumble * env + crack, -9.0)


def amb_night(dur=24.0) -> np.ndarray:
    rng = np.random.default_rng(109)
    n = int(dur * SR)
    t = np.arange(n) / SR
    carrier = np.sin(TWO_PI * 4350.0 * t) * np.sin(TWO_PI * 31.25 * t) ** 2
    gate = np.maximum(0.0, np.sin(TWO_PI * (4.0 / dur) * t)) ** 6
    crickets = carrier * gate * 0.5
    bed = _periodic_noise(dur, rng, _shape_low(350.0, 2)) * 0.25
    return _norm(crickets + bed, -14.0)


def amb_wind(dur=24.0) -> np.ndarray:
    rng = np.random.default_rng(110)
    n = int(dur * SR)
    u = np.arange(n) / n
    noise = _periodic_noise(dur, rng, _shape_low(520.0, 2))
    gust = 0.55 + 0.3 * np.sin(TWO_PI * 2 * u + 0.3) + 0.15 * np.sin(TWO_PI * 5 * u + 1.4)
    air = _periodic_noise(dur, rng, _shape_band(1600.0, 0.8)) * 0.15
    return _norm(noise * gust + air * gust, -14.0)


# ---------------------------------------------------------------------------
# Music loops
# ---------------------------------------------------------------------------

def _midi_freq(m: float) -> float:
    return 440.0 * 2.0 ** ((m - 69.0) / 12.0)


def _tone(freq: float, dur: float, harmonics=(1.0,), attack=0.01, decay=0.0, release=0.05, detune=0.0) -> np.ndarray:
    n = max(1, int(round(dur * SR)))
    t = np.arange(n) / SR
    sig = np.zeros(n)
    for i, amp in enumerate(harmonics, start=1):
        f = freq * i * (1.0 + detune * (1 if i % 2 else -1))
        if 20.0 < f < SR * 0.45:
            sig += amp * np.sin(TWO_PI * f * t)
    env = np.ones(n)
    if attack > 0:
        env *= np.minimum(1.0, t / max(attack, 1e-4))
    if decay > 0:
        env *= np.exp(-t * decay)
    if release > 0:
        env *= np.minimum(1.0, (dur - t) / max(release, 1e-4))
    return (sig * np.clip(env, 0.0, 1.0)).astype(np.float32)


def _kick() -> np.ndarray:
    t = np.arange(int(0.28 * SR)) / SR
    freq = 45.0 + 95.0 * np.exp(-t * 28.0)
    y = np.sin(_sweep_phase(freq)) * np.exp(-t * 13.0)
    return (np.tanh(y * 1.4) * 0.9).astype(np.float32)


def _add_sig(buf: np.ndarray, sig: np.ndarray, start_sec: float, gain: float = 1.0) -> None:
    s = int(round(start_sec * SR))
    if s >= len(buf):
        return
    e = min(len(buf), s + len(sig))
    buf[s:e] += gain * sig[: e - s]


def build_music(bars: int, bpm: float, chords: list[list[int]], layers: list[dict], seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    beat = 60.0 / bpm
    bar = 4.0 * beat
    dur = bars * bar
    n = int(round(dur * SR))
    buf = np.zeros(n, dtype=np.float64)
    for b in range(bars):
        chord = chords[b % len(chords)]
        bar_start = b * bar
        for layer in layers:
            kind = layer["type"]
            gain = float(layer.get("gain", 0.2))
            if kind == "pad":
                for m in chord:
                    sig = _tone(
                        _midi_freq(m + layer.get("octave", 0)), bar * float(layer.get("length_bars", 1.0)),
                        harmonics=layer.get("harmonics", (1.0, 0.25, 0.1)),
                        attack=bar * float(layer.get("attack", 0.22)), release=bar * float(layer.get("release", 0.3)),
                        detune=float(layer.get("detune", 0.0)),
                    )
                    _add_sig(buf, sig, bar_start, gain)
            elif kind == "arp":
                npb = int(layer.get("notes_per_bar", 8))
                step = bar / npb
                order = layer.get("order", [0, 1, 2, 3, 2, 1, 0, 2])
                prob = float(layer.get("probability", 1.0))
                for i in range(npb):
                    if rng.random() > prob:
                        continue
                    m = chord[order[i % len(order)] % len(chord)] + 12 * int(layer.get("octave", 1))
                    sig = _tone(
                        _midi_freq(m), step * float(layer.get("len_mult", 1.5)),
                        harmonics=layer.get("harmonics", (1.0, 0.3, 0.12)),
                        attack=0.005, decay=float(layer.get("decay", 6.0)), release=step * 0.4,
                    )
                    _add_sig(buf, sig, bar_start + i * step, gain)
            elif kind == "bass":
                npb = int(layer.get("notes_per_bar", 4))
                step = bar / npb
                m = chord[0] - 12 + int(layer.get("octave", 0))
                for i in range(npb):
                    sig = _tone(_midi_freq(m), step * float(layer.get("len_mult", 0.9)), harmonics=(1.0, 0.4, 0.15), attack=0.005, decay=4.0, release=0.03)
                    _add_sig(buf, sig, bar_start + i * step, gain)
            elif kind == "kick":
                for k in layer.get("beats", [0, 1, 2, 3]):
                    _add_sig(buf, _kick(), bar_start + float(k) * beat, gain)
            elif kind == "stab":
                for k in layer.get("beats", [0, 2]):
                    for m in chord:
                        sig = _tone(_midi_freq(m), beat * 0.45, harmonics=(1.0, 0.4, 0.2, 0.1), attack=0.004, decay=9.0, release=0.05)
                        _add_sig(buf, sig, bar_start + float(k) * beat, gain)
            elif kind == "sparse":
                if b % int(layer.get("every", 2)) == 0:
                    for i, m in enumerate(chord[::2]):
                        sig = _tone(_midi_freq(m + 12), beat * float(layer.get("len_beats", 2.0)), harmonics=(1.0, 0.2), attack=0.01, decay=2.5, release=0.3)
                        _add_sig(buf, sig, bar_start + i * beat * 0.5, gain)
    out = np.tanh(buf * 1.1) / 1.1
    return out.astype(np.float32)


PAD = {"type": "pad", "gain": 0.14, "harmonics": (1.0, 0.3, 0.12)}
SOFT_PAD = {"type": "pad", "gain": 0.12, "harmonics": (1.0, 0.15), "attack": 0.3, "release": 0.35}

MUSIC_SPECS: list[dict] = [
    {
        "name": "cinematic_epic_90bpm", "bpm": 90, "bars": 8, "seed": 201,
        "chords": [[45, 57, 60, 64], [41, 53, 57, 60], [48, 60, 64, 67], [43, 55, 59, 62]],
        "layers": [
            {"type": "pad", "gain": 0.16, "harmonics": (1.0, 0.45, 0.2), "octave": 0, "detune": 0.002},
            {"type": "bass", "gain": 0.16, "notes_per_bar": 2, "len_mult": 1.7, "octave": 0},
            {"type": "kick", "gain": 0.16, "beats": [0]},
            {"type": "kick", "gain": 0.1, "beats": [2.5]},
        ],
    },
    {
        "name": "cinematic_swell_pad_80bpm", "bpm": 80, "bars": 8, "seed": 202,
        "chords": [[41, 53, 57, 60], [43, 55, 59, 62], [45, 57, 60, 64], [48, 60, 64, 67]],
        "layers": [
            {"type": "pad", "gain": 0.16, "harmonics": (1.0, 0.4, 0.2, 0.1), "attack": 0.35, "release": 0.4},
            {"type": "bass", "gain": 0.12, "notes_per_bar": 1, "len_mult": 3.4},
        ],
    },
    {
        "name": "emotional_piano_72bpm", "bpm": 72, "bars": 8, "seed": 203,
        "chords": [[57, 60, 64, 67], [53, 57, 60, 64], [48, 52, 55, 60], [50, 53, 57, 60]],
        "layers": [
            {"type": "pad", "gain": 0.07, "harmonics": (1.0, 0.2), "attack": 0.3, "release": 0.35},
            {"type": "arp", "gain": 0.17, "notes_per_bar": 8, "octave": 0, "harmonics": (1.0, 0.35, 0.12), "decay": 3.2, "len_mult": 1.8,
             "order": [0, 1, 2, 3, 2, 1, 2, 3], "probability": 0.85},
        ],
    },
    {
        "name": "emotional_tender_strings_70bpm", "bpm": 70, "bars": 8, "seed": 204,
        "chords": [[53, 57, 60, 64], [52, 55, 59, 62], [50, 53, 57, 60], [48, 52, 55, 59]],
        "layers": [
            {"type": "pad", "gain": 0.16, "harmonics": (1.0, 0.5, 0.25, 0.12), "attack": 0.3, "release": 0.4, "detune": 0.003},
        ],
    },
    {
        "name": "corporate_clean_110bpm", "bpm": 110, "bars": 8, "seed": 205,
        "chords": [[60, 64, 67, 72], [65, 69, 72, 77], [55, 59, 62, 67], [57, 60, 64, 69]],
        "layers": [
            {"type": "arp", "gain": 0.15, "notes_per_bar": 8, "octave": 0, "harmonics": (1.0, 0.25, 0.1), "decay": 8.0, "len_mult": 1.1,
             "order": [0, 2, 1, 3, 2, 1, 3, 2]},
            {"type": "bass", "gain": 0.14, "notes_per_bar": 4, "len_mult": 0.8},
            {"type": "kick", "gain": 0.1, "beats": [0, 2]},
            {"type": "pad", "gain": 0.06, "harmonics": (1.0, 0.2), "attack": 0.3, "release": 0.3},
        ],
    },
    {
        "name": "documentary_reflective_84bpm", "bpm": 84, "bars": 8, "seed": 206,
        "chords": [[50, 57, 62, 65], [48, 55, 60, 64], [46, 53, 58, 62], [45, 52, 57, 60]],
        "layers": [
            {"type": "pad", "gain": 0.13, "harmonics": (1.0, 0.25, 0.1), "attack": 0.3, "release": 0.35},
            {"type": "sparse", "gain": 0.14, "every": 2, "len_beats": 2.5},
            {"type": "bass", "gain": 0.1, "notes_per_bar": 1, "len_mult": 3.4},
        ],
    },
    {
        "name": "energetic_drive_128bpm", "bpm": 128, "bars": 10, "seed": 207,
        "chords": [[57, 60, 64, 69], [53, 57, 60, 65], [48, 52, 55, 60], [55, 59, 62, 67]],
        "layers": [
            {"type": "kick", "gain": 0.22, "beats": [0, 1, 2, 3]},
            {"type": "bass", "gain": 0.17, "notes_per_bar": 8, "len_mult": 0.7, "harmonics": (1.0, 0.5, 0.25)},
            {"type": "arp", "gain": 0.11, "notes_per_bar": 8, "octave": 1, "harmonics": (1.0, 0.4, 0.2, 0.1), "decay": 5.0, "len_mult": 1.2,
             "order": [0, 1, 2, 3, 1, 2, 3, 2]},
            {"type": "pad", "gain": 0.05, "harmonics": (1.0, 0.3), "attack": 0.2, "release": 0.25},
        ],
    },
    {
        "name": "dramatic_intense_pulse_96bpm", "bpm": 96, "bars": 8, "seed": 208,
        "chords": [[38, 50, 53, 57], [36, 48, 52, 55], [41, 53, 56, 60], [40, 52, 55, 59]],
        "layers": [
            {"type": "bass", "gain": 0.2, "notes_per_bar": 8, "len_mult": 0.65, "octave": 0, "harmonics": (1.0, 0.5, 0.3)},
            {"type": "stab", "gain": 0.11, "beats": [0, 1.5]},
            {"type": "pad", "gain": 0.07, "harmonics": (1.0, 0.4, 0.2), "attack": 0.15, "release": 0.2},
            {"type": "kick", "gain": 0.17, "beats": [0, 2]},
        ],
    },
    {
        "name": "suspense_drone_60bpm", "bpm": 60, "bars": 8, "seed": 209,
        "chords": [[33, 34, 40, 45], [33, 35, 40, 46]],
        "layers": [
            {"type": "pad", "gain": 0.2, "harmonics": (1.0, 0.5, 0.25, 0.1), "attack": 0.4, "release": 0.4, "detune": 0.004},
            {"type": "arp", "gain": 0.05, "notes_per_bar": 4, "octave": 3, "harmonics": (1.0, 0.1), "decay": 3.0, "len_mult": 2.0, "probability": 0.3,
             "order": [0, 1, 0, 2]},
        ],
    },
    {
        "name": "minimal_keys_76bpm", "bpm": 76, "bars": 8, "seed": 210,
        "chords": [[60, 64, 67, 72], [57, 60, 64, 69]],
        "layers": [
            {"type": "sparse", "gain": 0.16, "every": 2, "len_beats": 2.5},
            {"type": "pad", "gain": 0.05, "harmonics": (1.0, 0.15), "attack": 0.35, "release": 0.4},
        ],
    },
    {
        "name": "inspirational_uplift_104bpm", "bpm": 104, "bars": 8, "seed": 211,
        "chords": [[48, 60, 64, 67], [55, 67, 71, 74], [57, 69, 72, 76], [53, 65, 69, 72]],
        "layers": [
            {"type": "pad", "gain": 0.13, "harmonics": (1.0, 0.35, 0.15), "attack": 0.25, "release": 0.3, "detune": 0.002},
            {"type": "arp", "gain": 0.13, "notes_per_bar": 8, "octave": 1, "harmonics": (1.0, 0.3, 0.12), "decay": 6.0, "len_mult": 1.3,
             "order": [0, 1, 2, 3, 1, 2, 3, 0]},
            {"type": "kick", "gain": 0.13, "beats": [0, 2]},
            {"type": "bass", "gain": 0.12, "notes_per_bar": 2, "len_mult": 1.6},
        ],
    },
    {
        "name": "comedy_quirky_120bpm", "bpm": 120, "bars": 8, "seed": 212,
        "chords": [[60, 64, 67], [65, 69, 72], [67, 71, 74], [60, 64, 67]],
        "layers": [
            {"type": "arp", "gain": 0.18, "notes_per_bar": 8, "octave": 0, "harmonics": (1.0, 0.5, 0.25), "decay": 14.0, "len_mult": 0.7,
             "order": [0, 1, 2, 1, 0, 2, 1, 2], "probability": 0.9},
            {"type": "kick", "gain": 0.09, "beats": [0, 2, 3.5]},
        ],
    },
    {
        "name": "uplifting_bright_116bpm", "bpm": 116, "bars": 8, "seed": 213,
        "chords": [[60, 64, 67, 72], [67, 71, 74, 79], [69, 72, 76, 81], [65, 69, 72, 77]],
        "layers": [
            {"type": "arp", "gain": 0.14, "notes_per_bar": 8, "octave": 0, "harmonics": (1.0, 0.35, 0.15), "decay": 7.0, "len_mult": 1.2,
             "order": [0, 2, 1, 3, 2, 3, 1, 2]},
            {"type": "pad", "gain": 0.09, "harmonics": (1.0, 0.3), "attack": 0.25, "release": 0.3},
            {"type": "kick", "gain": 0.14, "beats": [0, 2]},
            {"type": "bass", "gain": 0.12, "notes_per_bar": 4, "len_mult": 0.8},
        ],
    },
    {
        "name": "calm_ambient_60bpm", "bpm": 60, "bars": 6, "seed": 214,
        "chords": [[48, 55, 60, 64], [45, 52, 57, 60]],
        "layers": [
            {"type": "pad", "gain": 0.14, "harmonics": (1.0, 0.2, 0.08), "attack": 0.4, "release": 0.45, "detune": 0.002},
            {"type": "sparse", "gain": 0.09, "every": 2, "len_beats": 3.0},
        ],
    },
]

SFX_SPECS: list[tuple[str, Callable[[], np.ndarray], float]] = [
    ("whoosh_fast", lambda: sfx_whoosh(0.55, 0.45, 1), -6.0),
    ("whoosh_soft", lambda: sfx_whoosh(0.8, 0.5, 2, bright=0.7), -8.0),
    ("transition_whoosh_cinematic", lambda: sfx_whoosh(1.6, 0.55, 3, bright=1.1), -5.0),
    ("swipe_quick", sfx_swipe, -8.0),
    ("riser_tonal", sfx_riser_tonal, -5.0),
    ("riser_noise_sweep", sfx_riser_noise, -5.0),
    ("reverse_whoosh", sfx_reverse_whoosh, -6.0),
    ("impact_deep", sfx_impact_deep, -3.0),
    ("boom_cinematic", sfx_boom_cinematic, -3.0),
    ("punch_hit", sfx_punch, -4.0),
    ("hit_metal", sfx_hit_metal, -6.0),
    ("bass_drop", sfx_bass_drop, -4.0),
    ("pop_ui", sfx_pop_ui, -8.0),
    ("click_ui", sfx_click_ui, -8.0),
    ("notification_ding", sfx_notification_ding, -8.0),
    ("digital_glitch", sfx_digital_glitch, -8.0),
    ("footsteps_light", sfx_footsteps, -8.0),
    ("door_close", sfx_door_close, -6.0),
    ("car_engine_passby", sfx_car_engine_passby, -6.0),
    ("keyboard_typing", sfx_keyboard_typing, -10.0),
    ("suspense_sting", sfx_suspense_sting, -7.0),
    ("surprise_stab", sfx_surprise_stab, -4.0),
    ("comedy_boing", sfx_comedy_boing, -6.0),
    ("drama_hit", sfx_drama_hit, -4.0),
    ("cinematic_swell", sfx_cinematic_swell, -6.0),
]

AMBIENT_SPECS: list[tuple[str, Callable[[], np.ndarray]]] = [
    ("forest_ambience_birds", amb_forest),
    ("city_traffic_ambience", amb_city),
    ("office_roomtone_ambience", amb_office),
    ("restaurant_crowd_ambience", amb_restaurant),
    ("beach_waves_ambience", amb_beach),
    ("factory_machinery_ambience", amb_factory),
    ("rain_ambience", amb_rain),
    ("rain_thunder_ambient", amb_thunder),
    ("night_crickets_ambience", amb_night),
    ("wind_ambience", amb_wind),
]

DEMO_LICENSE = """AI Audio Director - generated demo sound library
====================================================
Every file in this folder was synthesized procedurally by
scripts/generate_demo_assets.py using NumPy only.  No recordings, samples or
third-party copyrighted works were used.

License: CC0 1.0 Universal (public domain dedication) - you may use, modify and
redistribute these files for any purpose, including commercial projects.

Attribution (optional): "AI Audio Director demo library"
"""


def generate_all(out_dir: Path | str, progress: Callable[[str], None] | None = None) -> dict:
    out = Path(out_dir)
    counts = {"music": 0, "sfx": 0, "ambient": 0, "skipped": 0}
    for sub in ("music", "sfx", "ambient"):
        (out / sub).mkdir(parents=True, exist_ok=True)

    def report(msg: str) -> None:
        if progress:
            progress(msg)

    for name, fn, peak_db in SFX_SPECS:
        path = out / "sfx" / f"{name}.wav"
        if path.exists():
            counts["skipped"] += 1
            continue
        report(f"SFX  {name}")
        io.write_wav(path, _stereo(_norm(fn(), peak_db)), SR, 24)
        counts["sfx"] += 1
    for name, fn in AMBIENT_SPECS:
        path = out / "ambient" / f"{name}.wav"
        if path.exists():
            counts["skipped"] += 1
            continue
        report(f"AMB  {name}")
        io.write_wav(path, _stereo(_norm(fn(), -12.0), delay_samples=11, width=0.5), SR, 24)
        counts["ambient"] += 1
    for spec in MUSIC_SPECS:
        path = out / "music" / f"{spec['name']}.wav"
        if path.exists():
            counts["skipped"] += 1
            continue
        report(f"MUS  {spec['name']}")
        music = build_music(spec["bars"], spec["bpm"], spec["chords"], spec["layers"], spec.get("seed", 0))
        io.write_wav(path, _stereo(_norm(music, -6.0), delay_samples=7, width=0.6), SR, 24)
        counts["music"] += 1
    (out / "LICENSE_DEMO_ASSETS.txt").write_text(DEMO_LICENSE, encoding="utf-8")
    return counts


def index_demo_library(library_dir: Path, db_path: Path | None = None, home: Path | None = None) -> dict:
    from app.audio.library import AudioLibrary
    from app.core.config import AppConfig

    cfg = AppConfig(home_dir=home) if home else AppConfig.load()
    cfg.ensure_dirs()
    lib = AudioLibrary(db_path or cfg.library_db, cfg)
    summary = {}
    for kind in ("music", "sfx", "ambient"):
        folder = library_dir / kind
        if not folder.is_dir():
            continue
        summary[kind] = lib.index_folder(
            folder, kind=kind,
            license="CC0 1.0 (generated demo asset)",
            attribution="AI Audio Director demo generator",
            loopable=True if kind in ("music", "ambient") else None,
        )
    summary["stats"] = lib.stats()
    return summary


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Generate the license-free demo audio library.")
    parser.add_argument("--out", default="demo_library", help="Output folder (default: demo_library)")
    parser.add_argument("--index", action="store_true", help="Index the generated files into the local library DB")
    parser.add_argument("--home", default=None, help="AAD home directory to use when indexing")
    parser.add_argument("--db", default=None, help="Library SQLite path to use when indexing")
    args = parser.parse_args(argv)

    out = Path(args.out).expanduser()
    counts = generate_all(out, progress=lambda msg: print("  generating", msg, flush=True))
    print(f"Generated in {out}: music={counts['music']} sfx={counts['sfx']} ambient={counts['ambient']} skipped={counts['skipped']}")
    if args.index:
        summary = index_demo_library(out, Path(args.db) if args.db else None, Path(args.home) if args.home else None)
        for kind in ("music", "sfx", "ambient"):
            if kind in summary:
                item = summary[kind]
                print(f"Indexed {kind}: added={item['added']} skipped={item['skipped']} errors={len(item['errors'])}")
                for err in item["errors"][:5]:
                    print("   error:", err)
        print("Library:", summary["stats"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
