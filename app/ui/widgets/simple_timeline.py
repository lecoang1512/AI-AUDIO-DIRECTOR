"""Thanh timeline tổng quan đơn giản (chỉ đọc) cho 6 track A1–A6.

- Nhãn track nằm trong cột trái cố định (HEADER_W); clip được ``setClipRect`` vào
  vùng nội dung nên không bao giờ đè lên nhãn.
- Click vào clip để chọn; click vào thước thời gian để tua video.
- Không kéo/thả/sửa trực tiếp ở đây — chỉnh sửa nằm ở bảng clip (dưới) và panel phải.
"""

from __future__ import annotations

from PySide6.QtCore import QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

from app.core.labels_vi import track_vi
from app.core.models import TRACK_ORDER, find_clip
from app.ui.theme import COLORS, TRACK_COLORS, font

HEADER_W = 156
RULER_H = 22
ROW_H = 26


class SimpleTimeline(QWidget):
    clipSelected = Signal(str)
    selectionCleared = Signal()
    seekRequested = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._design = None
        self._duration = 0.1
        self._playhead = 0.0
        self._selected = ""
        self.setFixedHeight(RULER_H + ROW_H * len(TRACK_ORDER) + 2)
        self.setMinimumWidth(420)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Bấm vào clip để chọn (chỉnh sửa ở bảng bên dưới / panel phải). Bấm vào thước thời gian để tua video.")

    # ------------------------------------------------------------- setters
    def set_design(self, design, duration: float) -> None:
        self._design = design
        self._duration = max(0.1, float(duration or 0.0))
        if self._selected and find_clip(design, self._selected) is None:
            self._selected = ""
        self.update()

    def set_playhead(self, t: float) -> None:
        self._playhead = max(0.0, float(t))
        self.update()

    def selected_clip_id(self) -> str:
        return self._selected

    def set_selected(self, clip_id: str) -> None:
        self._selected = clip_id or ""
        self.update()

    # ----------------------------------------------------------- coordinates
    def _content_width(self) -> float:
        return float(max(1, self.width() - HEADER_W))

    def time_to_x(self, t: float) -> float:
        return HEADER_W + max(0.0, min(1.0, float(t) / self._duration)) * self._content_width()

    def x_to_time(self, x: float) -> float:
        return max(0.0, min(1.0, (float(x) - HEADER_W) / self._content_width())) * self._duration

    def _row_at(self, y: float) -> int:
        idx = int((float(y) - RULER_H) // ROW_H)
        return idx if 0 <= idx < len(TRACK_ORDER) else -1

    # -------------------------------------------------------------- painting
    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        painter = QPainter(self)
        try:
            self._paint(painter)
        finally:
            # Luôn kết thúc painter, kể cả khi có lỗi Python bên trong: nếu painter
            # còn active khi Qt kết thúc paint, Qt sẽ bị crash ở lần vẽ kế tiếp.
            painter.end()

    def _paint(self, painter: QPainter) -> None:
        w = self.width()
        h = self.height()
        painter.fillRect(0, 0, w, h, QColor(COLORS["bg"]))

        # thước thời gian
        painter.fillRect(0, 0, w, RULER_H, QColor(COLORS["panel"]))
        painter.setFont(font(8))
        painter.setPen(QColor(COLORS["muted"]))
        for i in range(11):
            t = self._duration * i / 10.0
            x = int(self.time_to_x(t))
            painter.drawLine(x, RULER_H - 5, x, RULER_H)
            if i in (0, 5):
                painter.drawText(min(x + 3, max(3, w - 46)), RULER_H - 8, f"{int(t // 60)}:{t % 60:04.1f}")
            elif i == 10:
                painter.drawText(max(HEADER_W + 3, x - 44), RULER_H - 8, f"{int(t // 60)}:{t % 60:04.1f}")
        painter.setPen(QPen(QColor(COLORS["border"]), 1))
        painter.drawLine(0, RULER_H, w, RULER_H)

        # nền các hàng
        for i in range(len(TRACK_ORDER)):
            y = RULER_H + i * ROW_H
            painter.fillRect(0, y, w, ROW_H, QColor("#151d27" if i % 2 else "#121922"))
            painter.setPen(QPen(QColor(COLORS["border"]), 1))
            painter.drawLine(0, y + ROW_H, w, y + ROW_H)

        # clip — cắt gọn trong vùng nội dung (không bao giờ đè lên cột nhãn)
        painter.save()
        try:
            painter.setClipRect(QRect(HEADER_W + 1, 0, max(0, w - HEADER_W - 1), h))
            if self._design is not None:
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                for clip in self._design.clips:
                    if clip.track not in TRACK_ORDER:
                        continue
                    row = TRACK_ORDER.index(clip.track)
                    x0 = self.time_to_x(clip.start)
                    x1 = self.time_to_x(clip.end)
                    rect = QRectF(x0, RULER_H + row * ROW_H + 3, max(2.0, x1 - x0), ROW_H - 6)
                    color = QColor(TRACK_COLORS.get(clip.track, "#8899aa"))
                    visible = clip.enabled and clip.status == "approved"
                    color.setAlpha(160 if visible else 60)
                    painter.setBrush(color)
                    selected = clip.id == self._selected
                    painter.setPen(QPen(QColor("#ffffff") if selected else QColor(COLORS["border"]), 1.6 if selected else 1.0))
                    painter.drawRoundedRect(rect, 3, 3)
            # playhead
            px = int(self.time_to_x(self._playhead))
            painter.setPen(QPen(QColor(COLORS["accent"]), 1.5))
            painter.drawLine(px, 0, px, h)
        finally:
            painter.restore()

        # cột nhãn track vẽ SAU CÙNG để luôn nằm trên và sạch sẽ
        painter.fillRect(0, RULER_H, HEADER_W, h - RULER_H, QColor("#0f161e"))
        for i, track_id in enumerate(TRACK_ORDER):
            y = RULER_H + i * ROW_H
            accent = QColor(TRACK_COLORS.get(track_id, COLORS["text"]))
            painter.fillRect(6, y + 8, 3, ROW_H - 16, accent)
            painter.setFont(font(8, bold=True))
            painter.setPen(QColor(COLORS["text"]))
            painter.drawText(14, y + 17, track_vi(track_id))
        painter.setPen(QPen(QColor(COLORS["border"]), 1))
        painter.drawLine(HEADER_W, 0, HEADER_W, h)

    # ----------------------------------------------------------------- mouse
    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt override
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        pos = event.position()
        if pos.x() < HEADER_W:
            return
        if pos.y() < RULER_H:
            self.seekRequested.emit(float(self.x_to_time(pos.x())))
            return
        row = self._row_at(pos.y())
        if row < 0 or self._design is None:
            if self._selected:
                self._selected = ""
                self.selectionCleared.emit()
                self.update()
            return
        track_id = TRACK_ORDER[row]
        t = self.x_to_time(pos.x())
        hit = None
        for clip in self._design.clips:
            if clip.track == track_id and clip.start <= t <= clip.end:
                hit = clip
                break
        if hit is not None:
            self._selected = hit.id
            self.clipSelected.emit(hit.id)
        elif self._selected:
            self._selected = ""
            self.selectionCleared.emit()
        self.update()
        super().mousePressEvent(event)
