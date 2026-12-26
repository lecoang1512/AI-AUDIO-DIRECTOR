#!/usr/bin/env python3
"""Generate a small synthetic demo video (3 scenes + speech-like bursts).

Useful for trying AI Audio Director without using private footage:

    python scripts/generate_demo_video.py --out demo.mp4

Scene 1 (green / vegetation look), scene 2 (grey urban look), scene 3 (bright
office look).  Audio is a simple speech-like sawtooth burst pattern so the
speech-activity heuristic has something to detect.  All content is synthetic.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

from app.audio import io  # noqa: E402

SR = 48000


def _forest_frame(i: int, w: int, h: int) -> np.ndarray:
    frame = np.zeros((h, w, 3), dtype=np.uint8)
    yy = np.linspace(0, 1, h)[:, None]
    frame[:, :, 1] = (95 + 70 * yy).astype(np.uint8)
    frame[:, :, 0] = (35 + 35 * yy).astype(np.uint8)
    frame[:, :, 2] = (40 + 25 * yy).astype(np.uint8)
    for k in range(6):
        x = int((40 + k * w / 6 + (i * 2) % 60) % (w - 20))
        top = int(h * (0.35 + 0.06 * (k % 3)))
        cv2_rect(frame, x, top, x + 16, h, (25, 75, 32))
    bx = int((i * 6) % (w - 20))
    cv2_rect(frame, bx, int(h * 0.18), bx + 18, int(h * 0.18) + 10, (20, 20, 20))
    return frame


def _city_frame(i: int, w: int, h: int) -> np.ndarray:
    frame = np.full((h, w, 3), 128, dtype=np.uint8)
    for k in range(8):
        x = int(k * w / 8)
        top = int(h * (0.2 + 0.08 * (k % 2)))
        cv2_rect(frame, x, top, x + int(w / 10), h, (92, 92, 92))
        for wy in range(top + 14, h - 10, 26):
            cv2_rect(frame, x + 6, wy, x + 12, wy + 10, (150, 150, 150))
    cx = int((i * 9) % (w - 40))
    cv2_rect(frame, cx, int(h * 0.84), cx + 40, int(h * 0.9), (55, 55, 55))
    return frame


def _office_frame(i: int, w: int, h: int) -> np.ndarray:
    frame = np.full((h, w, 3), 235, dtype=np.uint8)
    frame[:, :] = (240, 235, 225)
    cv2_rect(frame, int(w * 0.08), int(h * 0.5), int(w * 0.45), int(h * 0.85), (198, 188, 170))
    cv2_rect(frame, int(w * 0.58), int(h * 0.32), int(w * 0.9), int(h * 0.74), (182, 202, 222))
    frame[int(h * 0.36):int(h * 0.4), int(w * 0.6):int(w * 0.88)] = (140, 160, 190)
    cx = int(w * 0.6) + (i % 30)
    cv2_rect(frame, cx, int(h * 0.78), cx + 50, int(h * 0.86), (120, 130, 150))
    return frame


def cv2_rect(frame: np.ndarray, x0: int, y0: int, x1: int, y1: int, color) -> None:
    h, w = frame.shape[:2]
    x0, x1 = max(0, min(w, x0)), max(0, min(w, x1))
    y0, y1 = max(0, min(h, y0)), max(0, min(h, y1))
    if x1 > x0 and y1 > y0:
        frame[y0:y1, x0:x1] = color


def _speech_like_audio(duration: float, bursts: list[float], burst_len: float = 0.9) -> np.ndarray:
    n = int(round(duration * SR))
    out = np.zeros(n, dtype=np.float32)
    for start in bursts:
        a = int(start * SR)
        length = int(burst_len * SR)
        if a + length > n:
            length = max(0, n - a)
        if length <= 0:
            continue
        x = np.arange(length) / SR
        saw = sum((1.0 / k) * np.sin(2 * np.pi * 172.0 * k * x) for k in range(1, 14))
        saw = saw / (np.max(np.abs(saw)) + 1e-9)
        env = np.hanning(length)
        out[a:a + length] += (0.28 * saw * env).astype(np.float32)
    return out


def generate_demo_video(
    out_path: Path | str,
    scene_seconds: float = 4.0,
    fps: int = 24,
    width: int = 640,
    height: int = 360,
) -> Path:
    import cv2

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    duration = scene_seconds * 3.0
    with tempfile.TemporaryDirectory(prefix="aad_demo_") as tmp:
        tmpdir = Path(tmp)
        silent = tmpdir / "silent.mp4"
        writer = cv2.VideoWriter(str(silent), cv2.VideoWriter_fourcc(*"mp4v"), fps, (width, height))
        if not writer.isOpened():
            raise RuntimeError("OpenCV VideoWriter could not be opened (mp4v codec missing?)")
        total_frames = int(round(duration * fps))
        for i in range(total_frames):
            seg = min(2, int(i // (scene_seconds * fps)))
            frame = (_forest_frame, _city_frame, _office_frame)[seg](i, width, height)
            writer.write(frame)
        writer.release()
        bursts = [0.4, 2.0, scene_seconds + 1.0, scene_seconds + 2.6, 2 * scene_seconds + 0.5, 2 * scene_seconds + 2.1]
        audio = _speech_like_audio(duration, bursts)
        wav_path = tmpdir / "audio.wav"
        io.write_wav(wav_path, np.stack([audio, audio], axis=1), SR, 24)
        cmd = [
            "ffmpeg", "-y", "-v", "error", "-i", str(silent), "-i", str(wav_path),
            "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-crf", "20",
            "-c:a", "aac", "-b:a", "160k", "-shortest", str(out_path),
        ]
        result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"FFmpeg mux failed: {result.stderr.strip()[:400]}")
    return out_path


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Generate a synthetic demo video.")
    parser.add_argument("--out", default="demo.mp4")
    parser.add_argument("--scene-seconds", type=float, default=4.0)
    parser.add_argument("--fps", type=int, default=24)
    args = parser.parse_args(argv)
    path = generate_demo_video(args.out, scene_seconds=args.scene_seconds, fps=args.fps)
    print(f"Demo video written to {path} ({args.scene_seconds * 3:.0f}s, 3 scenes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
