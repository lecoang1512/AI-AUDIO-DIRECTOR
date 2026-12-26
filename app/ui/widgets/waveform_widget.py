"""Waveform strip showing the peak envelope of the rendered preview / selected track."""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

from app.ui.theme import COLORS, font

DEFAULT_LABEL = "Waveform — press Render Preview (F7) or preview a track to see audio here"


class WaveformWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(84)
        self._peaks: np.ndarray | None = None
        self._duration = 0.0
        self._playhead = 0.0
        self._label = DEFAULT_LABEL

    def set_waveform(self, peaks, duration: float, label: str = "") -> None:
        if peaks is None:
            self.clear()
            return
        self._peaks = np.asarray(peaks, dtype=np.float32).ravel()
        self._duration = max(0.001, float(duration or 0.001))
        if label:
            self._label = label
        self.update()

    def clear(self) -> None:
        self._peaks = None
        self._duration = 0.0
        self._playhead = 0.0
        self._label = DEFAULT_LABEL
        self.update()

    def set_playhead(self, t: float) -> None:
        self._playhead = max(0.0, float(t))
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        painter = QPainter(self)
        try:
            self._paint(painter)
        finally:
            # Luôn end() painter để lỗi Python (nếu có) không làm Qt crash.
            painter.end()

    def _paint(self, painter: QPainter) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = self.width()
        h = self.height()
        painter.fillRect(0, 0, w, h, QColor(COLORS["bg"]))
        painter.fillRect(0, 0, w, 22, QColor(COLORS["panel"]))
        painter.setFont(font(8))
        painter.setPen(QColor(COLORS["muted"]))
        painter.drawText(8, 15, self._label)
        top = 24
        mid = top + (h - top) / 2.0
        amp = max(4.0, (h - top) / 2.0 - 4.0)
        painter.setPen(QPen(QColor("#243140"), 1))
        painter.drawLine(0, int(mid), w, int(mid))
        if self._peaks is not None and len(self._peaks) > 0:
            n = len(self._peaks)
            painter.setPen(QPen(QColor(COLORS["teal"]), 1))
            width = max(1, w - 4)
            for x in range(2, w - 2, 2):
                i0 = int((x - 2) / float(width) * (n - 1))
                i1 = min(n, i0 + max(1, n // max(1, width // 2)) + 1)
                value = float(np.max(self._peaks[i0:i1])) if i1 > i0 else 0.0
                half = max(1.0, value * amp)
                painter.drawLine(x, int(mid - half), x, int(mid + half))
        if self._duration > 0:
            x = 2 + (max(0.0, min(self._playhead, self._duration)) / self._duration) * (w - 4)
            painter.setPen(QPen(QColor(COLORS["accent"]), 2))
            painter.drawLine(int(x), top, int(x), h)
