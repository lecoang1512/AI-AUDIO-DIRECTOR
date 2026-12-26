"""Qt-free video frame reader used by the in-app preview.

Frames are decoded by OpenCV (software H.264/HEVC decoding through its bundled
FFmpeg), which is reliable for 4K phone/drone footage on macOS where Qt
Multimedia's hardware decoder can fail and flood the terminal.  The preview
widget feeds the returned BGR frames to a ``QLabel``.

The class is deliberately independent from Qt so it can be unit-tested headless.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import numpy as np


class FrameReader:
    """Sequential + seek access to the frames of a video file (BGR ``uint8`` arrays)."""

    def __init__(self, path: str | Path):
        self.path = str(path)
        self._cap = None
        self.fps: float = 25.0
        self.frame_count: int = 0
        self.duration: float = 0.0
        self._next_index: int = 0  # index of the frame the next _read_next() returns

    # ------------------------------------------------------------------ lifecycle
    def open(self) -> bool:
        try:
            import cv2
        except Exception:  # pragma: no cover - cv2 is a hard dependency
            return False
        if not Path(self.path).is_file():
            return False
        cap = cv2.VideoCapture(self.path)
        if not cap.isOpened():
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
    def _read_next(self) -> Optional[np.ndarray]:
        if self._cap is None:
            return None
        ok, frame = self._cap.read()
        if not ok or frame is None:
            return None
        self._next_index += 1
        return frame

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
        frame: Optional[np.ndarray] = None
        reads = 0
        while self._next_index <= target and reads < max(0, int(max_reads)):
            nxt = self._read_next()
            if nxt is None:
                break
            frame = nxt
            reads += 1
        return frame
