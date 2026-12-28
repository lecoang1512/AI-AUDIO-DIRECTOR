"""Qt-free video frame reader used by the in-app preview.

Frames are decoded by OpenCV (software H.264/HEVC decoding through its bundled
FFmpeg), which is reliable for 4K phone/drone footage on macOS where Qt
Multimedia's hardware decoder can fail and flood the terminal.  The preview
widget feeds the returned BGR frames to a ``QLabel``.

The class is deliberately independent from Qt so it can be unit-tested headless.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

import numpy as np

logger = logging.getLogger(__name__)


class FrameReader:
    """Sequential + seek access to the frames of a video file (BGR ``uint8`` arrays).

    ``max_width`` downscales every decoded frame (keeping the aspect ratio) right
    after decoding: the preview never needs 4K pixels, and converting/scaling a
    3840-px frame on every playback tick was the main cause of laggy preview.
    """

    def __init__(self, path: str | Path, max_width: int = 0):
        self.path = str(path)
        self._cap = None
        self.fps: float = 25.0
        self.frame_count: int = 0
        self.duration: float = 0.0
        self.last_error: str = ""
        self._next_index: int = 0  # index of the frame the next _read_next() returns
        self.max_width = max(0, int(max_width or 0))

    # ------------------------------------------------------------------ lifecycle
    def open(self) -> bool:
        self.last_error = ""
        try:
            import cv2
        except Exception as exc:  # pragma: no cover - cv2 is a hard dependency
            self.last_error = f"OpenCV import failed: {type(exc).__name__}: {exc}"
            logger.warning("FrameReader: %s", self.last_error)
            return False
        if not Path(self.path).is_file():
            self.last_error = f"file not found: {self.path}"
            return False
        cap = cv2.VideoCapture(self.path)
        if not cap.isOpened():
            self.last_error = "OpenCV VideoCapture could not open the file"
            logger.warning("FrameReader: %s (%s)", self.last_error, Path(self.path).name)
            cap.release()
            return False
        # Verify that frames really decode (a missing FFmpeg videoio library in
        # packaged builds lets VideoCapture "open" some files but never read).
        try:
            ok, first = cap.read()
        except Exception as exc:  # noqa: BLE001
            ok, first = False, None
            self.last_error = f"OpenCV read failed: {exc}"
        if not ok or first is None:
            self.last_error = self.last_error or "OpenCV VideoCapture opened the file but could not decode frames"
            logger.warning("FrameReader: %s (%s)", self.last_error, Path(self.path).name)
            cap.release()
            return False
        self._cap = cap
        try:
            fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        except Exception:
            fps = 0.0
        self.fps = fps if 1.0 <= fps <= 240.0 else 25.0
        try:
            count = float(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0.0)
        except Exception:
            count = 0.0
        self.frame_count = int(count) if count > 0 else 0
        self.duration = (self.frame_count / self.fps) if self.frame_count else 0.0
        try:
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
        except Exception:
            pass
        self._next_index = 0
        return True

    def close(self) -> None:
        if self._cap is not None:
            try:
                self._cap.release()
            except Exception:
                pass
        self._cap = None
        self._next_index = 0

    @property
    def is_open(self) -> bool:
        return self._cap is not None

    # ------------------------------------------------------------------ reading
    def _scale(self, frame: np.ndarray) -> np.ndarray:
        if not self.max_width or frame.shape[1] <= self.max_width:
            return frame
        try:
            import cv2

            height, width = frame.shape[:2]
            new_h = max(2, int(round(height * self.max_width / float(width))))
            new_h -= new_h % 2
            return cv2.resize(frame, (self.max_width, new_h), interpolation=cv2.INTER_AREA)
        except Exception:  # noqa: BLE001 - scaling is an optimisation, never fail the preview
            return frame

    def _read_next(self) -> Optional[np.ndarray]:
        if self._cap is None:
            return None
        ok, frame = self._cap.read()
        if not ok or frame is None:
            return None
        self._next_index += 1
        return self._scale(frame)

    def frame_at_time(self, t_sec: float) -> Optional[np.ndarray]:
        """Seek to *t_sec* and return the frame at that position (None on failure)."""
        if self._cap is None:
            return None
        import cv2

        t_sec = max(0.0, float(t_sec))
        if self.duration > 0:
            t_sec = min(t_sec, max(0.0, self.duration - 1.0 / self.fps))
        try:
            self._cap.set(cv2.CAP_PROP_POS_MSEC, t_sec * 1000.0)
        except Exception:
            return None
        frame = self._read_next()
        if frame is None:
            return None
        self._next_index = int(round(t_sec * self.fps)) + 1
        return frame

    def frame_for_time(self, t_sec: float, max_reads: int = 2) -> Optional[np.ndarray]:
        """Return the newest frame whose timestamp is <= *t_sec* during playback.

        Reads sequentially (cheap) and re-seeks only when the requested time is
        behind the current position.  Returns None when no new frame is needed.
        """
        if self._cap is None:
            return None
        target = int(max(0.0, float(t_sec)) * self.fps)
        if target + 1 < self._next_index:
            return self.frame_at_time(t_sec)
        if target - self._next_index > max(0, int(max_reads)):
            # Tụt lại quá xa (giải mã chậm, tốc độ 2×…) → tua thẳng tới khung hình
            # hiện tại để hình luôn khớp với playhead/âm thanh.
            return self.frame_at_time(t_sec)
        frame: Optional[np.ndarray] = None
        reads = 0
        while self._next_index <= target and reads < max(0, int(max_reads)):
            nxt = self._read_next()
            if nxt is None:
                break
            frame = nxt
            reads += 1
        return frame


# ----------------------------------------------------------------- fallback
def _resolve_binaries(ffmpeg: Optional[str] = None, ffprobe: Optional[str] = None) -> tuple[str, str]:
    """Resolve ffmpeg/ffprobe from the arguments, env vars or the saved Settings."""
    if ffmpeg and ffprobe:
        return str(ffmpeg), str(ffprobe)
    cfg_ffmpeg = cfg_ffprobe = None
    try:
        from app.core.config import AppConfig

        cfg = AppConfig.load()
        cfg_ffmpeg, cfg_ffprobe = cfg.ffmpeg, cfg.ffprobe
    except Exception:  # noqa: BLE001 - config is optional here
        pass
    return str(ffmpeg or cfg_ffmpeg or "ffmpeg"), str(ffprobe or cfg_ffprobe or "ffprobe")


def open_video_reader(
    video_path: str | Path,
    ffmpeg: Optional[str] = None,
    ffprobe: Optional[str] = None,
    duration: float = 0.0,
    max_width: int = 960,
):
    """Open the best frame reader for *video_path*: OpenCV first, FFmpeg pipe as fallback.

    Returns a :class:`FrameReader` or :class:`FFmpegFrameReader`, or ``None`` when
    neither backend can decode the file.
    """
    from app.video.ffmpeg_frames import FFmpegFrameReader

    reader = FrameReader(video_path, max_width=max_width)
    try:
        if reader.open():
            return reader
    except Exception as exc:  # noqa: BLE001 - never crash the preview
        reader.last_error = f"OpenCV reader failed: {exc}"
    logger.warning(
        "OpenCV frame reader unavailable for %s (%s) — trying FFmpeg.",
        Path(str(video_path)).name, reader.last_error or "unknown reason",
    )
    ffmpeg_bin, ffprobe_bin = _resolve_binaries(ffmpeg, ffprobe)
    try:
        fallback = FFmpegFrameReader(
            video_path, ffmpeg=ffmpeg_bin, ffprobe=ffprobe_bin,
            duration=duration, max_width=max_width,
        )
        if fallback.open():
            logger.info("Using FFmpeg frame reader for %s", Path(str(video_path)).name)
            return fallback
        logger.warning(
            "FFmpeg frame reader could not open %s (%s)",
            Path(str(video_path)).name, fallback.last_error or "unknown reason",
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("FFmpeg frame reader failed for %s: %s", Path(str(video_path)).name, exc)
    return None


def decode_diagnostics(video_path: str | Path | None = None) -> str:
    """Human-readable report about the video decoding backends (Help → Diagnostics)."""
    import platform
    import shutil
    import sys

    from app.version import __version__

    lines = [
        f"AI Audio Director {__version__}",
        f"Python {sys.version.split()[0]} · {platform.platform()} · frozen={bool(getattr(sys, 'frozen', False))}",
    ]
    try:
        import cv2

        lines.append(f"OpenCV: {cv2.__version__} — {cv2.__file__}")
        try:
            for line in cv2.getBuildInformation().splitlines():
                if "FFMPEG" in line or "avcodec" in line or "avformat" in line:
                    lines.append("  " + line.strip())
        except Exception:  # noqa: BLE001
            pass
        try:
            names = [cv2.videoio_registry.getBackendName(b) for b in cv2.videoio_registry.getBackends()]
            lines.append("videoio backends: " + ", ".join(names))
        except Exception:  # noqa: BLE001
            pass
    except Exception as exc:  # noqa: BLE001
        lines.append(f"OpenCV import FAILED: {type(exc).__name__}: {exc}")

    ffmpeg_bin, ffprobe_bin = _resolve_binaries()
    for label, exe in (("ffmpeg", ffmpeg_bin), ("ffprobe", ffprobe_bin)):
        found = shutil.which(exe) or (exe if Path(exe).is_file() else "")
        lines.append(f"{label}: {exe} → {found or 'NOT FOUND'}")

    if video_path:
        from app.video.ffmpeg_frames import FFmpegFrameReader

        path = str(video_path)
        lines.append(f"video: {path}")
        reader = FrameReader(path)
        try:
            ok = reader.open()
        except Exception as exc:  # noqa: BLE001
            ok, reader.last_error = False, str(exc)
        lines.append(f"  OpenCV FrameReader: {'OK' if ok else 'FAILED — ' + (reader.last_error or 'unknown')}")
        if ok:
            reader.close()
        fallback = FFmpegFrameReader(path, ffmpeg=ffmpeg_bin, ffprobe=ffprobe_bin)
        try:
            ok2 = fallback.open()
        except Exception as exc:  # noqa: BLE001
            ok2, fallback.last_error = False, str(exc)
        lines.append(f"  FFmpeg FrameReader: {'OK' if ok2 else 'FAILED — ' + (fallback.last_error or 'unknown')}")
        if ok2:
            frame = fallback.frame_at_time(0.0)
            fallback.close()
            lines.append(f"  FFmpeg first frame: {'decoded ' + str(frame.shape) if frame is not None else 'no frame'}")
    return "\n".join(lines)

