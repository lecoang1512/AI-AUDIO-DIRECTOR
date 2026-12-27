"""Scene cut detection, motion curve and frame sampling.

A single sequential pass over the video (grab every frame, analyse ~4 per
second) detects hard cuts with an HSV-histogram + pixel-difference rule and
records a motion curve used by the SFX selector for impact/motion moments.

OpenCV (``cv2.VideoCapture``) is the primary decoder.  When OpenCV's video
decoder is unavailable — e.g. inside a packaged build whose OpenCV bundle
lacks the FFmpeg videoio libraries — the same analysis runs on frames decoded
by an ``ffmpeg`` subprocess (which the app already requires) and the image
statistics fall back to numpy (:mod:`app.video.imgproc`).
"""

from __future__ import annotations

import logging
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import numpy as np

from app.core.models import VideoInfo
from app.core.util import clamp, run_with_progress

logger = logging.getLogger(__name__)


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


def _ffmpeg_cmd() -> tuple[str, str]:
    from app.video.ffmpeg_frames import resolve_ffmpeg, resolve_ffprobe

    ffmpeg = resolve_ffmpeg()
    return ffmpeg, resolve_ffprobe(None, ffmpeg)


# ---------------------------------------------------------------------------
# Shared cut logic
# ---------------------------------------------------------------------------

def _cuts_from_samples(
    sample_times: list[float],
    hist_corrs: list[float],
    pixel_diffs: list[float],
    min_scene_seconds: float,
    duration: float,
    fps: float,
) -> list[SceneCut]:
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
    return cuts


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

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
    path = str(video_path)
    fps = float(video_info.fps or 0.0)
    duration = float(video_info.duration or 0.0)

    cv2 = None
    try:
        cv2 = _require_cv2()
    except SceneDetectionError as exc:
        logger.warning("OpenCV unavailable for scene detection (%s) — using FFmpeg.", exc)
    if cv2 is not None:
        cap = cv2.VideoCapture(path)
        if cap.isOpened():
            try:
                return _analyze_visuals_cv2(cap, cv2, fps, duration, analysis_fps, min_scene_seconds, progress)
            finally:
                cap.release()
        cap.release()
        logger.warning("OpenCV could not open %s — using FFmpeg decoder.", Path(path).name)
    return _analyze_visuals_ffmpeg(path, fps, duration, analysis_fps, min_scene_seconds, progress)


def _analyze_visuals_cv2(
    cap,
    cv2,
    fps: float,
    duration: float,
    analysis_fps: float,
    min_scene_seconds: float,
    progress,
) -> tuple[list[SceneCut], list[dict]]:
    try:
        cap_fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
    except Exception:
        cap_fps = 0.0
    if not (1.0 <= fps <= 240.0):
        fps = cap_fps if 1.0 <= cap_fps <= 240.0 else 25.0
    if fps <= 0:
        fps = 25.0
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
    if duration <= 0:
        duration = (len(sample_times) + 1) / max(0.5, analysis_fps)
    return _cuts_from_samples(sample_times, hist_corrs, pixel_diffs, min_scene_seconds, duration, fps), motion


def _analyze_visuals_ffmpeg(
    path: str,
    fps: float,
    duration: float,
    analysis_fps: float,
    min_scene_seconds: float,
    progress,
) -> tuple[list[SceneCut], list[dict]]:
    """FFmpeg-pipe fallback of :func:`_analyze_visuals_cv2` (no OpenCV needed)."""
    from app.video import imgproc
    from app.video.ffmpeg_frames import ffmpeg_exists, probe_video_meta

    ffmpeg, ffprobe = _ffmpeg_cmd()
    if not ffmpeg_exists(ffmpeg):
        raise SceneDetectionError("OpenCV video decoding is unavailable and ffmpeg was not found.")
    if not (1.0 <= fps <= 240.0):
        fps = 25.0
    if duration <= 0:
        meta = probe_video_meta(path, ffprobe)
        duration = float(meta.get("duration") or 0.0)
        if not (1.0 <= fps <= 240.0) and meta.get("fps"):
            fps = float(meta["fps"])
    if duration <= 0:
        raise SceneDetectionError("Video duration is unknown; cannot analyse scenes.")

    w, h = 96, 54
    frame_bytes = w * h * 3
    rate = max(0.5, float(analysis_fps))
    cmd = [
        ffmpeg, "-v", "error", "-nostdin", "-i", path, "-an", "-sn",
        "-vf", f"fps={rate},scale={w}:{h}",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1",
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)

    sample_times: list[float] = []
    hist_corrs: list[float] = []
    pixel_diffs: list[float] = []
    motion: list[dict] = []
    prev_hist: Optional[np.ndarray] = None
    prev_gray: Optional[np.ndarray] = None
    idx = 0
    last_progress = 0.0
    try:
        while True:
            data = proc.stdout.read(frame_bytes)
            if not data or len(data) < frame_bytes:
                break
            rgb = np.frombuffer(data, dtype=np.uint8).reshape(h, w, 3)
            small = rgb[:, :, ::-1]  # RGB → BGR
            hsv = imgproc.bgr_to_hsv(small)
            hist = imgproc.hs_histogram(hsv)
            gray = imgproc.bgr_to_gray(small).astype(np.float32) / 255.0
            t = idx / rate
            if prev_gray is not None:
                diff_px = float(np.mean(np.abs(gray - prev_gray)))
                hist_corr = float(np.sum(np.sqrt(prev_hist * hist)))
                sample_times.append(t)
                hist_corrs.append(hist_corr)
                pixel_diffs.append(diff_px)
                motion.append({"t": round(t, 3), "v": round(clamp(diff_px / 0.10, 0.0, 1.0), 4)})
            prev_hist, prev_gray = hist, gray
            if progress is not None and duration > 0 and t - last_progress > max(1.0, duration / 20.0):
                last_progress = t
                run_with_progress(progress, int(100 * min(1.0, t / duration)), f"Scanning video for scenes… {t:0.0f}s")
            idx += 1
    finally:
        try:
            proc.stdout.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            proc.terminate()
            proc.wait(timeout=2)
        except Exception:  # noqa: BLE001
            try:
                proc.kill()
            except Exception:  # noqa: BLE001
                pass

    if idx == 0:
        raise SceneDetectionError("No video frames could be read (unsupported codec or corrupt file).")
    if duration <= 0:
        duration = (idx + 1) / rate
    return _cuts_from_samples(sample_times, hist_corrs, pixel_diffs, min_scene_seconds, duration, fps), motion


def detect_scenes(video_path: Path | str, video_info: VideoInfo, min_scene_seconds: float = 1.0) -> list[SceneCut]:
    cuts, _ = analyze_visuals(video_path, video_info, min_scene_seconds=min_scene_seconds)
    return cuts


# ---------------------------------------------------------------------------
# Frame sampling
# ---------------------------------------------------------------------------

def grab_frames(video_path: Path | str, times: list[float], fps: float = 25.0, max_width: int = 768) -> list[tuple[float, Optional[np.ndarray]]]:
    """Read BGR frames at the given times (seconds). Missing frames return None."""
    path = str(video_path)
    cv2 = None
    try:
        cv2 = _require_cv2()
    except SceneDetectionError as exc:
        logger.warning("OpenCV unavailable for frame sampling (%s) — using FFmpeg.", exc)
    if cv2 is not None:
        cap = cv2.VideoCapture(path)
        if cap.isOpened():
            try:
                return _grab_frames_cv2(cap, cv2, times, fps, max_width)
            finally:
                cap.release()
        cap.release()
        logger.warning("OpenCV could not open %s for frame sampling — using FFmpeg.", Path(path).name)
    return _grab_frames_ffmpeg(path, times, max_width)


def _grab_frames_cv2(cap, cv2, times: list[float], fps: float, max_width: int) -> list[tuple[float, Optional[np.ndarray]]]:
    results: list[tuple[float, Optional[np.ndarray]]] = []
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
    return results


def _grab_frames_ffmpeg(path: str, times: list[float], max_width: int) -> list[tuple[float, Optional[np.ndarray]]]:
    from app.video.ffmpeg_frames import ffmpeg_exists, probe_video_meta, scaled_size

    ffmpeg, ffprobe = _ffmpeg_cmd()
    if not ffmpeg_exists(ffmpeg):
        raise SceneDetectionError("OpenCV video decoding is unavailable and ffmpeg was not found.")
    meta = probe_video_meta(path, ffprobe)
    out_w, out_h = scaled_size(int(meta.get("width") or 0), int(meta.get("height") or 0), max_width)
    if out_w <= 0 or out_h <= 0:
        raise SceneDetectionError(f"Could not probe video dimensions: {Path(path).name}")
    frame_bytes = out_w * out_h * 3
    results: list[tuple[float, Optional[np.ndarray]]] = []
    for t in times:
        cmd = [
            ffmpeg, "-v", "error", "-nostdin", "-ss", f"{max(0.0, float(t)):.3f}",
            "-i", path, "-an", "-sn", "-frames:v", "1",
            "-vf", f"scale={out_w}:{out_h}",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1",
        ]
        try:
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, timeout=60)
        except Exception:  # noqa: BLE001
            results.append((t, None))
            continue
        data = res.stdout
        if res.returncode != 0 or not data or len(data) < frame_bytes:
            results.append((t, None))
            continue
        rgb = np.frombuffer(data[:frame_bytes], dtype=np.uint8).reshape(out_h, out_w, 3)
        results.append((t, np.ascontiguousarray(rgb[:, :, ::-1])))
    return results


def _resize_bgr_any(frame: np.ndarray, max_width: int) -> np.ndarray:
    h, w = frame.shape[:2]
    if not max_width or w <= max_width:
        return frame
    scale = max_width / float(w)
    new_w, new_h = max(1, int(w * scale)), max(1, int(h * scale))
    try:
        cv2 = _require_cv2()
        return cv2.resize(frame, (new_w, new_h), interpolation=cv2.INTER_AREA)
    except SceneDetectionError:
        from app.video import imgproc

        return imgproc.resize_bgr(frame, new_w, new_h)


def frame_jpeg_bytes(frame: np.ndarray, max_width: int = 768, quality: int = 82) -> bytes:
    img = _resize_bgr_any(frame, max_width)
    try:
        cv2 = _require_cv2()
        ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), int(quality)])
        if ok:
            return buf.tobytes()
    except SceneDetectionError as exc:
        logger.warning("OpenCV unavailable to encode JPEG (%s) — using FFmpeg.", exc)
    return _encode_jpeg_ffmpeg(img, quality)


def _encode_jpeg_ffmpeg(frame: np.ndarray, quality: int = 82) -> bytes:
    from app.video.ffmpeg_frames import ffmpeg_exists

    ffmpeg, _ = _ffmpeg_cmd()
    if not ffmpeg_exists(ffmpeg):
        raise SceneDetectionError("Could not encode frame as JPEG (neither OpenCV nor ffmpeg is available)")
    img = np.ascontiguousarray(frame)
    h, w = img.shape[:2]
    q = max(2, min(31, int(round((100 - int(quality)) / 3.5)) + 2))
    cmd = [
        ffmpeg, "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}",
        "-i", "pipe:0", "-frames:v", "1", "-q:v", str(q), "-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1",
    ]
    try:
        res = subprocess.run(cmd, input=img.tobytes(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=60)
    except Exception as exc:  # noqa: BLE001
        raise SceneDetectionError("Could not encode frame as JPEG") from exc
    if res.returncode != 0 or not res.stdout:
        raise SceneDetectionError("Could not encode frame as JPEG")
    return res.stdout


def save_thumbnail(frame: np.ndarray, path: Path | str, width: int = 320) -> bool:
    try:
        img = _resize_bgr_any(frame, width)
        try:
            cv2 = _require_cv2()
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            return bool(cv2.imwrite(str(path), img, [int(cv2.IMWRITE_JPEG_QUALITY), 85]))
        except SceneDetectionError:
            data = _encode_jpeg_ffmpeg(img, quality=85)
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_bytes(data)
            return True
    except Exception:  # noqa: BLE001
        return False
