"""Encode the final video: original picture + mastered mix, at a chosen resolution/bitrate.

Used by the export package when ``ExportOptions.export_video`` is enabled:

* resolution: 480p / 720p / 1080p / 1440p / 2160p (4K) — height in pixels, width
  follows the source aspect ratio (even number);
* bitrate: 10–80 Mbps video (H.264 ``libx264``, ``-b:v``/``-maxrate`` capped so the
  bitrate stays close to the selected value), AAC 320 kbps 48 kHz audio, MP4 with
  ``+faststart``.

Everything runs through the external ``ffmpeg`` binary the app already requires.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any, Optional

from app.core.util import run_with_progress

VIDEO_RESOLUTIONS: dict[str, int] = {
    "480p": 480,
    "720p": 720,
    "1080p": 1080,
    "1440p": 1440,
    "2160p": 2160,
}

VIDEO_RESOLUTION_LABELS: dict[str, str] = {
    "480p": "480p (SD)",
    "720p": "720p (HD)",
    "1080p": "1080p (Full HD)",
    "1440p": "1440p (2K)",
    "2160p": "2160p (4K UHD)",
}

MIN_BITRATE_MBPS = 10.0
MAX_BITRATE_MBPS = 80.0
DEFAULT_BITRATE_MBPS = 12.0
DEFAULT_RESOLUTION = "1080p"
AUDIO_BITRATE_KBPS = 320


class VideoExportError(RuntimeError):
    """Raised when the final video cannot be encoded."""


def clamp_bitrate(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = DEFAULT_BITRATE_MBPS
    return max(MIN_BITRATE_MBPS, min(MAX_BITRATE_MBPS, number))


def normalize_resolution(value: Any) -> str:
    """Accept ``'1080p'``, ``'1080'``, ``'2160'``… → a key of :data:`VIDEO_RESOLUTIONS`."""
    key = str(value or "").strip().lower()
    if key in VIDEO_RESOLUTIONS:
        return key
    for name, height in VIDEO_RESOLUTIONS.items():
        if key in (str(height), f"{height}p"):
            return name
    return DEFAULT_RESOLUTION


def estimate_size_mb(duration_seconds: float, bitrate_mbps: float) -> float:
    """Rough output size in MB: (video bitrate + audio bitrate) × duration / 8."""
    duration = max(0.0, float(duration_seconds or 0.0))
    mbps = clamp_bitrate(bitrate_mbps) + AUDIO_BITRATE_KBPS / 1000.0
    return duration * mbps / 8.0


def video_export_filename(project_name: str, resolution: Any = DEFAULT_RESOLUTION, bitrate_mbps: Any = DEFAULT_BITRATE_MBPS) -> str:
    res = normalize_resolution(resolution)
    mbps = clamp_bitrate(bitrate_mbps)
    return f"{project_name}_{res}_{mbps:g}Mbps.mp4"


def export_final_video(
    video_path: Path | str,
    audio_path: Path | str,
    out_path: Path | str,
    resolution: Any = DEFAULT_RESOLUTION,
    bitrate_mbps: Any = DEFAULT_BITRATE_MBPS,
    ffmpeg: str = "ffmpeg",
    duration: Optional[float] = None,
    progress=None,
    progress_range: tuple[int, int] = (0, 100),
) -> dict:
    """Encode *video_path* (picture) + *audio_path* (mastered WAV) into an MP4."""
    video_path = Path(video_path)
    audio_path = Path(audio_path)
    out_path = Path(out_path)
    if not video_path.is_file():
        raise VideoExportError(f"Video gốc không tồn tại: {video_path}")
    if not audio_path.is_file():
        raise VideoExportError(f"Chưa có bản mix cuối: {audio_path}")
    if not (shutil.which(ffmpeg) or Path(ffmpeg).is_file()):
        raise VideoExportError(f"Không tìm thấy ffmpeg: {ffmpeg}")

    res = normalize_resolution(resolution)
    height = VIDEO_RESOLUTIONS[res]
    mbps = clamp_bitrate(bitrate_mbps)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        ffmpeg, "-y", "-v", "error", "-nostdin",
        "-i", str(video_path), "-i", str(audio_path),
        "-map", "0:v:0", "-map", "1:a:0",
        "-vf", f"scale=-2:{height}:flags=lanczos",
        "-c:v", "libx264", "-preset", "medium",
        "-b:v", f"{mbps:g}M", "-maxrate", f"{mbps:g}M", "-bufsize", f"{2 * mbps:g}M",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", f"{AUDIO_BITRATE_KBPS}k", "-ar", "48000",
        "-movflags", "+faststart",
    ]
    if duration and float(duration) > 0:
        cmd += ["-t", f"{float(duration):.3f}"]
    cmd += [str(out_path)]

    run_with_progress(progress, progress_range[0], f"Encoding final video ({res}, {mbps:g} Mbps)…")
    try:
        result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=3600)
    except Exception as exc:  # noqa: BLE001
        raise VideoExportError(f"Không chạy được ffmpeg: {exc}") from exc
    if result.returncode != 0 or not out_path.is_file() or out_path.stat().st_size == 0:
        stderr = (result.stderr or "").strip()
        last = stderr.splitlines()[-1] if stderr else "ffmpeg error"
        raise VideoExportError(f"Xuất video thất bại: {last}")
    run_with_progress(progress, progress_range[1], f"Final video written: {out_path.name}")
    return {
        "path": str(out_path),
        "resolution": res,
        "height": height,
        "bitrate_mbps": mbps,
        "size_bytes": out_path.stat().st_size,
    }
