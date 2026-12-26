"""Scene cut detection, motion curve and frame sampling (OpenCV).

A single sequential pass over the video (grab every frame, analyse ~4 per
second) detects hard cuts with an HSV-histogram + pixel-difference rule and
records a motion curve used by the SFX selector for impact/motion moments.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import numpy as np

from app.core.models import VideoInfo
from app.core.util import clamp, run_with_progress


class SceneDetectionError(RuntimeError):
    pass


@dataclass
class SceneCut:
    start: float
    end: float
    start_frame: int
    end_frame: int


def _require_cv2():
    try:
        import cv2  # noqa: F401
        return cv2
    except Exception as exc:  # pragma: no cover - dependency missing
        raise SceneDetectionError("OpenCV (cv2) is required for scene detection. Install opencv-python.") from exc


def analyze_visuals(
    video_path: Path | str,
    video_info: VideoInfo,
    analysis_fps: float = 4.0,
    min_scene_seconds: float = 1.0,
    progress=None,
) -> tuple[list[SceneCut], list[dict]]:
    """Detect scene cuts and compute a 0..1 motion curve.

    Returns ``(cuts, motion_curve)`` where motion_curve items are ``{"t": s, "v": 0..1}``.
    """
    cv2 = _require_cv2()
    path = str(video_path)
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        raise SceneDetectionError(f"OpenCV could not open video: {Path(path).name}")
    fps = float(video_info.fps or cap.get(cv2.CAP_PROP_FPS) or 25.0)
    if fps <= 0:
        fps = 25.0
    duration = float(video_info.duration or 0.0)
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    if duration <= 0 and total_frames > 0:
        duration = total_frames / fps
    if total_frames <= 0 and duration > 0:
        total_frames = int(round(duration * fps))
    step = max(1, int(round(fps / max(0.5, analysis_fps))))

    sample_times: list[float] = []
    hist_corrs: list[float] = []
    pixel_diffs: list[float] = []
    motion: list[dict] = []
    prev_hist: Optional[np.ndarray] = None
    prev_gray: Optional[np.ndarray] = None
    frame_idx = 0
    last_progress = 0.0
    try:
        while True:
            ok = cap.grab()
            if not ok:
                break
            if frame_idx % step == 0:
                ok2, frame = cap.retrieve()
                if not ok2 or frame is None:
                    frame_idx += 1
                    continue
                small = cv2.resize(frame, (96, 54), interpolation=cv2.INTER_AREA)
                hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
                hist = cv2.calcHist([hsv], [0, 1], None, [24, 12], [0, 180, 0, 256]).flatten()
                hist = hist / (float(hist.sum()) + 1e-6)
                gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255.0
                t = frame_idx / fps
                if prev_gray is not None:
                    diff_px = float(np.mean(np.abs(gray - prev_gray)))  # 0..1
                    hist_corr = float(np.sum(np.sqrt(prev_hist * hist)))  # Bhattacharyya coefficient
                    sample_times.append(t)
                    hist_corrs.append(hist_corr)
                    pixel_diffs.append(diff_px)
                    motion.append({"t": round(t, 3), "v": round(clamp(diff_px / 0.10, 0.0, 1.0), 4)})
                prev_hist, prev_gray = hist, gray
                if progress is not None and duration > 0 and t - last_progress > max(1.0, duration / 20.0):
                    last_progress = t
                    run_with_progress(progress, int(100 * min(1.0, t / duration)), f"Scanning video for scenes… {t:0.0f}s")
            frame_idx += 1
    finally:
        cap.release()

    if frame_idx == 0:
        raise SceneDetectionError("No video frames could be read (unsupported codec or corrupt file).")

    cut_times_raw: list[float] = []
    for t, hist_corr, diff_px in zip(sample_times, hist_corrs, pixel_diffs):
        is_cut = diff_px > 0.30 or (hist_corr < 0.55 and diff_px > 0.08)
        if is_cut:
            cut_times_raw.append(t)

    # Merge cuts that are too close: keep the strongest (largest pixel diff) in a cluster.
    cuts_sorted: list[float] = []
    if cut_times_raw:
        clusters: list[list[float]] = []
        for t in cut_times_raw:
            if clusters and t - clusters[-1][-1] < min_scene_seconds:
                clusters[-1].append(t)
            else:
                clusters.append([t])
        for cluster in clusters:
            best_t, best_diff = cluster[0], -1.0
            for ct in cluster:
                try:
                    idx = sample_times.index(ct)
                    d = pixel_diffs[idx]
                except ValueError:
                    d = 0.0
                if d > best_diff:
                    best_diff, best_t = d, ct
            if min_scene_seconds * 0.5 <= best_t <= duration - min_scene_seconds * 0.5:
                cuts_sorted.append(best_t)

    boundaries = [0.0] + cuts_sorted + [duration]
    cuts: list[SceneCut] = []
    for a, b in zip(boundaries, boundaries[1:]):
        if b - a < 0.05:
            continue
        cuts.append(SceneCut(start=round(a, 3), end=round(b, 3), start_frame=int(round(a * fps)), end_frame=int(round(b * fps))))
    if not cuts:
        cuts = [SceneCut(0.0, round(duration, 3), 0, int(round(duration * fps)))]
    return cuts, motion


def detect_scenes(video_path: Path | str, video_info: VideoInfo, min_scene_seconds: float = 1.0) -> list[SceneCut]:
    cuts, _ = analyze_visuals(video_path, video_info, min_scene_seconds=min_scene_seconds)
    return cuts


# ---------------------------------------------------------------------------
# Frame sampling
# ---------------------------------------------------------------------------

def grab_frames(video_path: Path | str, times: list[float], fps: float = 25.0, max_width: int = 768) -> list[tuple[float, Optional[np.ndarray]]]:
    """Read BGR frames at the given times (seconds). Missing frames return None."""
    cv2 = _require_cv2()
    cap = cv2.VideoCapture(str(video_path))
    results: list[tuple[float, Optional[np.ndarray]]] = []
    if not cap.isOpened():
        raise SceneDetectionError(f"OpenCV could not open video: {Path(video_path).name}")
    try:
        for t in times:
            frame_idx = max(0, int(round(float(t) * fps)))
            cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
            ok, frame = cap.read()
            if not ok or frame is None:
                results.append((t, None))
                continue
            h, w = frame.shape[:2]
            if max_width and w > max_width:
                scale = max_width / float(w)
                frame = cv2.resize(frame, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
            results.append((t, frame))
    finally:
        cap.release()
    return results


def frame_jpeg_bytes(frame: np.ndarray, max_width: int = 768, quality: int = 82) -> bytes:
    cv2 = _require_cv2()
    img = frame
    h, w = img.shape[:2]
    if max_width and w > max_width:
        scale = max_width / float(w)
        img = cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), int(quality)])
    if not ok:
        raise SceneDetectionError("Could not encode frame as JPEG")
    return buf.tobytes()


def save_thumbnail(frame: np.ndarray, path: Path | str, width: int = 320) -> bool:
    cv2 = _require_cv2()
    try:
        img = frame
        h, w = img.shape[:2]
        if w > width:
            scale = width / float(w)
            img = cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        return bool(cv2.imwrite(str(path), img, [int(cv2.IMWRITE_JPEG_QUALITY), 85]))
    except Exception:
        return False
