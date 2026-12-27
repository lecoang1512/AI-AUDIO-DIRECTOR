"""FFmpeg-pipe frame reader — fallback when OpenCV's video decoder is unavailable.

Packaged desktop builds (PyInstaller) can ship OpenCV without its FFmpeg
videoio libraries, so ``cv2.VideoCapture`` fails to open files even though the
external ``ffmpeg`` binary — which AI Audio Director already requires for audio
extraction, probing, mixing and export — works everywhere.

:class:`FFmpegFrameReader` decodes frames through an ``ffmpeg`` subprocess that
writes raw RGB24 frames to stdout.  It exposes the same small API as
:class:`app.video.frame_reader.FrameReader` (``open`` / ``close`` /
``frame_at_time`` / ``frame_for_time`` / ``is_open`` / ``fps`` / ``duration``)
so the preview can use either reader transparently.  Qt-free and unit-tested.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
from pathlib import Path
from typing import Optional

import numpy as np

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------- binaries
def resolve_ffmpeg(ffmpeg: Optional[str] = None) -> str:
    return str(ffmpeg or os.environ.get("AAD_FFMPEG") or "ffmpeg")


def resolve_ffprobe(ffprobe: Optional[str] = None, ffmpeg: Optional[str] = None) -> str:
    if ffprobe:
        return str(ffprobe)
    env = os.environ.get("AAD_FFPROBE")
    if env:
        return env
    ff = resolve_ffmpeg(ffmpeg)
    path = Path(ff)
    if path.parent != Path("."):
        candidate = path.with_name("ffprobe" + path.suffix)
        if candidate.is_file():
            return str(candidate)
    return "ffprobe"


def ffmpeg_exists(ffmpeg: Optional[str] = None) -> bool:
    ff = resolve_ffmpeg(ffmpeg)
    return bool(shutil.which(ff) or Path(ff).is_file())


def _ratio(value) -> float:
    try:
        text = str(value or "")
        if "/" in text:
            num, den = text.split("/", 1)
            return float(num) / float(den) if float(den) else 0.0
        return float(text) if text else 0.0
    except (TypeError, ValueError, ZeroDivisionError):
        return 0.0


def probe_video_meta(path: Path | str, ffprobe: str = "ffprobe") -> dict:
    """``{"width", "height", "fps", "duration"}`` of the first video stream ({} on failure)."""
    try:
        from app.audio import io

        data = io.probe_media(Path(path), ffprobe)
    except Exception as exc:  # noqa: BLE001 - probing is best-effort here
        logger.debug("ffprobe failed for %s: %s", path, exc)
        return {}
    stream = None
    for item in data.get("streams", []) or []:
        if item.get("codec_type") != "video":
            continue
        if (item.get("disposition") or {}).get("attached_pic"):
            continue
        stream = item
        break
    if stream is None:
        return {}
    fps = _ratio(stream.get("avg_frame_rate")) or _ratio(stream.get("r_frame_rate")) or 0.0
    duration = 0.0
    for candidate in ((data.get("format") or {}).get("duration"), stream.get("duration")):
        try:
            value = float(candidate)
            if value > 0:
                duration = value
                break
        except (TypeError, ValueError):
            continue
    return {
        "width": int(stream.get("width") or 0),
        "height": int(stream.get("height") or 0),
        "fps": fps,
        "duration": duration,
    }


def scaled_size(width: int, height: int, max_width: int) -> tuple[int, int]:
    """Even-dimension size no wider than *max_width* (0×0 when input is invalid)."""
    if width <= 0 or height <= 0:
        return 0, 0
    if max_width and width > max_width:
        out_w = int(max_width)
        out_h = int(round(height * out_w / float(width)))
    else:
        out_w, out_h = int(width), int(height)
    out_w -= out_w % 2
    out_h -= out_h % 2
    return max(2, out_w), max(2, out_h)


class FFmpegFrameReader:
    """Sequential + seek access to video frames decoded by an ``ffmpeg`` pipe (BGR uint8)."""

    def __init__(
        self,
        path: str | Path,
        ffmpeg: Optional[str] = None,
        ffprobe: Optional[str] = None,
        duration: float = 0.0,
        max_width: int = 960,
    ):
        self.path = str(path)
        self._ffmpeg = resolve_ffmpeg(ffmpeg)
        self._ffprobe = resolve_ffprobe(ffprobe, self._ffmpeg)
        self.max_width = int(max_width or 960)
        self.fps: float = 25.0
        self.frame_count: int = 0
        self.duration: float = float(duration or 0.0)
        self.last_error: str = ""
        self._proc: Optional[subprocess.Popen] = None
        self._w = 0
        self._h = 0
        self._frame_bytes = 0
        self._next_index = 0  # index of the frame the pipe yields next
        self._start_index = 0  # frame index of the first frame of the current pipe
        self._eof = False
        self._opened = False

    # ------------------------------------------------------------------ lifecycle
    def open(self) -> bool:
        if not Path(self.path).is_file():
            self.last_error = "file not found"
            return False
        if not ffmpeg_exists(self._ffmpeg):
            self.last_error = f"ffmpeg not found: {self._ffmpeg}"
            return False
        meta = probe_video_meta(self.path, self._ffprobe)
        width, height = int(meta.get("width") or 0), int(meta.get("height") or 0)
        if width <= 0 or height <= 0:
            self.last_error = "ffprobe could not read the video stream"
            return False
        self._w, self._h = scaled_size(width, height, self.max_width)
        self._frame_bytes = self._w * self._h * 3
        fps = float(meta.get("fps") or 0.0)
        self.fps = fps if 1.0 <= fps <= 240.0 else 25.0
        if float(meta.get("duration") or 0.0) > 0:
            self.duration = float(meta["duration"])
        self.frame_count = int(round(self.duration * self.fps)) if self.duration > 0 else 0
        self._opened = True
        self._next_index = 0
        self._start_index = 0
        return True

    def close(self) -> None:
        self._stop_pipe()
        self._opened = False
        self._next_index = 0
        self._start_index = 0

    @property
    def is_open(self) -> bool:
        return self._opened

    # ------------------------------------------------------------------ pipe
    def _stop_pipe(self) -> None:
        proc, self._proc = self._proc, None
        self._eof = False
        if proc is None:
            return
        try:
            if proc.stdout is not None:
                proc.stdout.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            proc.terminate()
            proc.wait(timeout=1.5)
        except Exception:  # noqa: BLE001
            try:
                proc.kill()
            except Exception:  # noqa: BLE001
                pass

    def _start_pipe(self, start_index: int) -> None:
        self._stop_pipe()
        start_index = max(0, int(start_index))
        cmd = [self._ffmpeg, "-v", "error", "-nostdin"]
        if start_index > 0:
            cmd += ["-ss", f"{start_index / self.fps:.3f}"]
        cmd += [
            "-i", self.path, "-an", "-sn",
            "-vf", f"scale={self._w}:{self._h}",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1",
        ]
        self._proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            bufsize=self._frame_bytes * 4,
        )
        self._start_index = start_index
        self._next_index = start_index
        self._eof = False

    def _read_frame(self) -> Optional[np.ndarray]:
        proc = self._proc
        if proc is None or proc.stdout is None or self._eof:
            return None
        data = proc.stdout.read(self._frame_bytes)
        if not data or len(data) < self._frame_bytes:
            self._eof = True
            return None
        rgb = np.frombuffer(data, dtype=np.uint8).reshape(self._h, self._w, 3)
        frame = np.ascontiguousarray(rgb[:, :, ::-1])  # RGB → BGR (same as OpenCV)
        self._next_index += 1
        return frame

    def _index_for_time(self, t_sec: float) -> int:
        t = max(0.0, float(t_sec))
        if self.duration > 0:
            t = min(t, max(0.0, self.duration - 1.0 / self.fps))
        return int(t * self.fps)

    # ------------------------------------------------------------------ reading
    def frame_at_time(self, t_sec: float) -> Optional[np.ndarray]:
        """Seek to *t_sec* and return the frame at that position (None on failure)."""
        if not self._opened:
            return None
        target = self._index_for_time(t_sec)
        # Start the pipe one frame early: -ss is frame-accurate for transcodes,
        # so the first (or second) frame read is the requested one.
        self._start_pipe(max(0, target - 1))
        frame = None
        for _ in range(3):
            got = self._read_frame()
            if got is None:
                break
            frame = got
            if self._next_index > target:
                break
        if frame is None:
            logger.debug("ffmpeg produced no frame for %s at %.3fs", self.path, t_sec)
        return frame

    def frame_for_time(self, t_sec: float, max_reads: int = 2) -> Optional[np.ndarray]:
        """Return the newest frame whose timestamp is <= *t_sec* during playback.

        Reads sequentially from the pipe (cheap) and restarts ffmpeg with a fast
        input seek when the requested time is behind the current position.
        """
        if not self._opened:
            return None
        target = self._index_for_time(t_sec)
        if self._proc is None or self._eof or target + 1 < self._next_index:
            return self.frame_at_time(t_sec)
        if target - self._next_index > max(0, int(max_reads)):
            # Tụt lại quá xa (giải mã chậm, tốc độ 2×…) → tua thẳng tới khung hình
            # hiện tại để hình luôn khớp với playhead/âm thanh.
            return self.frame_at_time(t_sec)
        frame: Optional[np.ndarray] = None
        reads = 0
        while self._next_index <= target and reads < max(0, int(max_reads)):
            got = self._read_frame()
            if got is None:
                break
            frame = got
            reads += 1
        return frame
