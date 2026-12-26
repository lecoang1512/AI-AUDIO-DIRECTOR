"""Shared synthetic-media helpers for the test-suite (no external assets)."""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.audio import dsp, io  # noqa: E402
from app.audio.library import AudioLibrary  # noqa: E402
from app.core.config import AppConfig  # noqa: E402
from app.core.models import Project  # noqa: E402
from app.engines.video_analyzer import VideoAnalyzer  # noqa: E402
from app.video.probe import probe_video  # noqa: E402

SR = 48000
FFMPEG = shutil.which("ffmpeg") or "ffmpeg"


def tone(freq: float, dur: float, amp: float = 0.3, sr: int = SR, phase: float = 0.0) -> np.ndarray:
    t = np.arange(int(round(dur * sr)), dtype=np.float64) / sr
    return (amp * np.sin(2 * np.pi * freq * t + phase)).astype(np.float32)


def stereo(x: np.ndarray) -> np.ndarray:
    x = np.asarray(x, dtype=np.float32)
    return x if x.ndim == 2 else np.stack([x, x], axis=1)


def write_asset(path: Path, mono: np.ndarray, sr: int = SR, peak: float | None = None) -> Path:
    x = np.asarray(mono, dtype=np.float32)
    if peak is not None:
        x = (x / max(float(np.max(np.abs(x))), 1e-9) * peak).astype(np.float32)
    io.write_wav(path, stereo(x), sr, 24)
    return path


def _chord_track(dur: float, freqs: list[float], pulse_hz: float = 0.0, sr: int = SR) -> np.ndarray:
    t = np.arange(int(dur * sr), dtype=np.float64) / sr
    x = sum(0.18 * np.sin(2 * np.pi * f * t) for f in freqs)
    if pulse_hz:
        x = x * (0.55 + 0.45 * (np.sin(2 * np.pi * pulse_hz * t) > 0.5))
    return x.astype(np.float32)


def make_library_assets(folder: Path) -> dict[str, Path]:
    folder.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(7)
    files: dict[str, Path] = {}
    # --- SFX ---
    n = int(0.5 * SR)
    files["whoosh_fast"] = write_asset(folder / "whoosh_fast.wav", rng.standard_normal(n) * np.hanning(n), peak=0.5)
    t = np.arange(int(0.4 * SR)) / SR
    files["impact_deep"] = write_asset(
        folder / "impact_deep.wav", np.sin(2 * np.pi * (45 + 60 * np.exp(-t * 20)) * t) * np.exp(-t * 10), peak=0.7)
    t = np.arange(int(1.2 * SR)) / SR
    files["riser_tonal"] = write_asset(folder / "riser_tonal.wav", np.sin(2 * np.pi * (180 + 300 * t) * t) * (t / 1.2) ** 1.5, peak=0.5)
    t = np.arange(int(0.12 * SR)) / SR
    files["pop_ui"] = write_asset(folder / "pop_ui.wav", np.sin(2 * np.pi * 700 * t) * np.exp(-t * 30), peak=0.5)
    t = np.arange(int(0.4 * SR)) / SR
    files["door_close"] = write_asset(folder / "door_close.wav", np.sin(2 * np.pi * 90 * t) * np.exp(-t * 18), peak=0.6)
    t = np.arange(int(0.6 * SR)) / SR
    files["suspense_sting"] = write_asset(folder / "suspense_sting.wav", np.sin(2 * np.pi * 70 * t) * np.sin(np.pi * t / 0.6), peak=0.4)
    # --- ambient (4 s loops) ---
    for name, cut in (("forest_ambience_birds", 1800.0), ("city_traffic_ambience", 600.0), ("office_roomtone_ambience", 400.0)):
        n = int(4 * SR)
        noise = dsp.freq_filter(rng.standard_normal(n).astype(np.float32), SR, dsp.lp_response(cut, 2, SR))
        files[name] = write_asset(folder / f"{name}.wav", noise, peak=0.15)
    # --- music (6 s loops) ---
    files["cinematic_epic_90bpm"] = write_asset(folder / "cinematic_epic_90bpm.wav", _chord_track(6.0, [220, 277, 330]), peak=0.35)
    files["emotional_piano_72bpm"] = write_asset(folder / "emotional_piano_72bpm.wav", _chord_track(6.0, [261, 329, 392]), peak=0.3)
    files["energetic_drive_128bpm"] = write_asset(folder / "energetic_drive_128bpm.wav", _chord_track(6.0, [110, 220, 330], pulse_hz=2.13), peak=0.35)
    files["documentary_reflective_84bpm"] = write_asset(folder / "documentary_reflective_84bpm.wav", _chord_track(6.0, [196, 294, 392]), peak=0.3)
    files["comedy_quirky_120bpm"] = write_asset(folder / "comedy_quirky_120bpm.wav", _chord_track(4.0, [330, 392, 494]), peak=0.3)
    return files


def make_library(tmpdir: Path, config: AppConfig | None = None) -> tuple[AudioLibrary, dict[str, Path]]:
    cfg = config or AppConfig(home_dir=tmpdir / "home")
    cfg.ensure_dirs()
    lib = AudioLibrary(cfg.library_db, cfg)
    files = make_library_assets(tmpdir / "assets")
    for name, path in files.items():
        if "ambience" in name or "roomtone" in name:
            kind = "ambient"
        elif any(tag in name for tag in ("bpm",)):
            kind = "music"
        else:
            kind = "sfx"
        lib.add_asset(path, kind=kind, loopable=(kind in ("ambient", "music")))
    return lib, files


# ---------------------------------------------------------------------------
# Synthetic video with 3 scenes (forest-like / city-like / office-like)
# ---------------------------------------------------------------------------

def _rect(frame: np.ndarray, x0: int, y0: int, x1: int, y1: int, color) -> None:
    h, w = frame.shape[:2]
    x0, x1 = max(0, min(w, int(x0))), max(0, min(w, int(x1)))
    y0, y1 = max(0, min(h, int(y0))), max(0, min(h, int(y1)))
    if x1 > x0 and y1 > y0:
        frame[y0:y1, x0:x1] = color


def _scene_frame(seg: int, i: int, w: int, h: int) -> np.ndarray:
    import cv2
    if seg == 0:  # forest-like: green gradient + moving bird
        frame = np.zeros((h, w, 3), dtype=np.uint8)
        yy = np.linspace(0, 1, h)[:, None]
        frame[:, :, 1] = (100 + 70 * yy).astype(np.uint8)
        frame[:, :, 0] = (35 + 30 * yy).astype(np.uint8)
        frame[:, :, 2] = (40 + 20 * yy).astype(np.uint8)
        for k in range(5):
            x = int((20 + k * w / 5 + (i * 2) % 40) % (w - 14))
            _rect(frame, x, int(h * (0.35 + 0.05 * (k % 3))), x + 12, h, (25, 75, 32))
        bx = int((i * 5) % (w - 20))
        _rect(frame, bx, int(h * 0.15), bx + 16, int(h * 0.15) + 8, (15, 15, 15))
        return frame
    if seg == 1:  # city-like: grey + moving car
        frame = np.full((h, w, 3), 128, dtype=np.uint8)
        for k in range(6):
            x = int(k * w / 6)
            _rect(frame, x, int(h * (0.25 + 0.08 * (k % 2))), x + int(w / 8), h, (96, 96, 96))
        cx = int((i * 7) % (w - 30))
        _rect(frame, cx, int(h * 0.82), cx + 30, int(h * 0.9), (60, 60, 60))
        return frame
    frame = np.full((h, w, 3), 235, dtype=np.uint8)
    frame[:, :] = (240, 234, 224)
    _rect(frame, int(w * 0.08), int(h * 0.5), int(w * 0.44), int(h * 0.85), (198, 188, 170))
    _rect(frame, int(w * 0.58), int(h * 0.32), int(w * 0.9), int(h * 0.74), (182, 202, 222))
    cx = int(w * 0.6) + (i % 20)
    _rect(frame, cx, int(h * 0.78), cx + 36, int(h * 0.86), (120, 130, 150))
    return frame


def make_video(path: Path, scene_seconds: float = 3.0, fps: int = 12, width: int = 320, height: int = 180,
               with_audio: bool = True) -> Path:
    import cv2

    path = Path(path)
    tmp = path.parent
    tmp.mkdir(parents=True, exist_ok=True)
    silent = tmp / f"{path.stem}_silent.mp4"
    writer = cv2.VideoWriter(str(silent), cv2.VideoWriter_fourcc(*"mp4v"), fps, (width, height))
    if not writer.isOpened():
        raise RuntimeError("VideoWriter could not be opened")
    total = int(round(scene_seconds * 3 * fps))
    for i in range(total):
        writer.write(_scene_frame(min(2, int(i // (scene_seconds * fps))), i, width, height))
    writer.release()
    if not with_audio:
        shutil.move(str(silent), str(path))
        return path
    duration = scene_seconds * 3
    n = int(duration * SR)
    audio = np.zeros(n, dtype=np.float32)
    bursts = [0.3, 1.5, scene_seconds + 0.4, scene_seconds + 1.7, 2 * scene_seconds + 0.3, 2 * scene_seconds + 1.6]
    burst_len = 0.7
    for start in bursts:
        a = int(start * SR)
        length = min(int(burst_len * SR), n - a)
        if length <= 0:
            continue
        x = np.arange(length) / SR
        saw = sum((1.0 / k) * np.sin(2 * np.pi * 172.0 * k * x) for k in range(1, 12))
        saw = saw / (np.max(np.abs(saw)) + 1e-9)
        audio[a:a + length] += (0.25 * saw * np.hanning(length)).astype(np.float32)
    wav = tmp / f"{path.stem}_audio.wav"
    io.write_wav(wav, np.stack([audio, audio], axis=1), SR, 24)
    cmd = [
        FFMPEG, "-y", "-v", "error", "-i", str(silent), "-i", str(wav),
        "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
        "-shortest", str(path),
    ]
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg mux failed: {result.stderr[-300:]}")
    return path


def make_analysed_project(tmpdir: Path, preset_id: str | None = None, mode: str = "auto") -> tuple[Project, AppConfig, AudioLibrary, dict[str, Path]]:
    """Create a temp project with synthetic video, analysis and library assets."""
    cfg = AppConfig(home_dir=tmpdir / "home")
    cfg.ensure_dirs()
    lib, files = make_library(tmpdir, cfg)
    video_path = make_video(tmpdir / "video" / "demo.mp4")
    project = Project(name="Unit Test")
    project.video = probe_video(video_path, cfg)
    from app.core.cache import CacheManager
    project.analysis = VideoAnalyzer(cfg, CacheManager(cfg.cache_dir), use_ai=False).analyze(project.video)
    return project, cfg, lib, files
