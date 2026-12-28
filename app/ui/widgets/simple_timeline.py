"""Timeline tổng quan 6 track A1–A6 (thao tác trực tiếp bằng chuột).

- Nhãn track nằm trong cột trái cố định (HEADER_W); clip được ``setClipRect`` vào
  vùng nội dung nên không bao giờ đè lên nhãn.
- **Kéo thân clip** để dời clip (đổi ``start``).
- **Kéo mép trái** clip để cắt/ nối dài phần đầu (đổi ``start`` + ``duration`` và
  tăng/giảm ``in_point`` để âm thanh vẫn khớp hình).
- **Kéo mép phải** clip để thu ngắn hoặc kéo dài phần cuối (đổi ``duration``).
- Click vào thước thời gian để tua video/preview tới vị trí đó.
- Khi thả chuột, phát tín hiệu ``clipEdited(clip_id, {start, duration, in_point})``
  để cửa sổ chính áp dụng vào thiết kế (cùng đường xử lý với panel phải).
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QElapsedTimer, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

from app.core.labels_vi import track_vi
from app.core.models import TRACK_ORDER
from app.timeline.engine import compute_drag_edit
from app.ui.theme import COLORS, TRACK_COLORS, font

HEADER_W = 196
RULER_H = 22
ROW_H = 26
EDGE_PX = 7            # vùng bắt mép clip để kéo thu ngắn / kéo dài
MIN_TRIM_PX = 18       # clip quá hẹp thì chỉ kéo dời, không trim
PLAYHEAD_HIT_PX = 6    # bán kính bắt đường playhead để kéo tua
SCRUB_INTERVAL_MS = 40 # giãn cách phát seekRequested khi kéo (tránh nghẽn giải mã frame)
CHIP_W = 20            # nút M (tắt/bật) và S (nghe riêng) trong cột nhãn track
CHIP_H = 16
CHIP_GAP = 3


class SimpleTimeline(QWidget):
    clipSelected = Signal(str)
    selectionCleared = Signal()
    seekRequested = Signal(float)
    clipEdited = Signal(str, dict)
    trackMuteToggled = Signal(str)
    trackSoloToggled = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._design = None
        self._duration = 0.1
        self._playhead = 0.0
        self._selected = ""
        self._drag_clip_id = ""
        self._drag_mode = ""
        self._drag_press_x = 0.0
        self._drag_press_time = 0.0
        self._drag_orig_start = 0.0
        self._drag_orig_dur = 0.0
        self._drag_orig_in = 0.0
        self._drag_new_start: Optional[float] = None
        self._drag_new_dur: Optional[float] = None
        self._drag_edit: Optional[dict] = None
        self._drag_moved = False
        self._scrub_active = False
        self._scrub_clock = QElapsedTimer()
        self.setFixedHeight(RULER_H + ROW_H * len(TRACK_ORDER) + 2)
        self.setMinimumWidth(420)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(
            "Kéo thân clip để dời clip · kéo mép trái/phải để thu ngắn hoặc kéo dài · "
            "bấm vào clip để chọn (sửa chi tiết ở panel phải) · "
            "bấm/kéo trên thước thời gian hoặc kéo đường playhead để tua video · "
            "nút M: tắt/bật từng dòng (A1–A6) · nút S: chỉ nghe riêng dòng đó."
        )

    # ------------------------------------------------------------- setters
    def set_design(self, design, duration: float) -> None:
        self._design = design
        self._duration = max(0.1, float(duration or 0.0))
        if self._selected and self._clip_by_id(self._selected) is None:
            self._selected = ""
        self._cancel_drag()
        self.update()

    def set_playhead(self, t: float) -> None:
        self._playhead = max(0.0, float(t))
        self.update()

    def selected_clip_id(self) -> str:
        return self._selected

    def set_selected(self, clip_id: str) -> None:
        self._selected = clip_id or ""
        self.update()

    def _clip_by_id(self, clip_id: str):
        if self._design is None or not clip_id:
            return None
        for clip in self._design.clips:
            if clip.id == clip_id:
                return clip
        return None

    def _cancel_drag(self) -> None:
        self._drag_clip_id = ""
        self._drag_mode = ""
        self._drag_new_start = None
        self._drag_new_dur = None
        self._drag_edit = None
        self._drag_moved = False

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

    def _display_range(self, clip) -> tuple[float, float]:
        """(start, end) đang hiển thị — trong lúc kéo dùng giá trị xem trước."""
        if clip.id == self._drag_clip_id and self._drag_new_start is not None and self._drag_new_dur is not None:
            return self._drag_new_start, self._drag_new_start + self._drag_new_dur
        return float(clip.start), float(clip.end)

    def _hit_test(self, x: float, y: float):
        """Trả về (clip, mode) với mode ∈ {'trim_l', 'trim_r', 'move'} hoặc (None, '')."""
        if x < HEADER_W or self._design is None:
            return None, ""
        row = self._row_at(y)
        if row < 0:
            return None, ""
        track_id = TRACK_ORDER[row]
        best_edge = None
        best_dist = 1e9
        containing = None
        for clip in self._design.clips:
            if clip.track != track_id:
                continue
            start, end = self._display_range(clip)
            x0 = self.time_to_x(start)
            x1 = self.time_to_x(end)
            if x1 - x0 >= MIN_TRIM_PX:
                d_left = abs(x - x0)
                d_right = abs(x - x1)
                if d_left <= EDGE_PX and d_left < best_dist:
                    best_edge, best_dist = (clip, "trim_l"), d_left
                if d_right <= EDGE_PX and d_right < best_dist:
                    best_edge, best_dist = (clip, "trim_r"), d_right
            if x0 <= x <= x1 and containing is None:
                containing = clip
        if best_edge is not None:
            return best_edge
        if containing is not None:
            return containing, "move"
        return None, ""

    # ------------------------------------------------------- track M/S state
    def _tracks_by_id(self) -> dict:
        if self._design is None:
            return {}
        return {t.id: t for t in getattr(self._design, "tracks", [])}

    def _chip_rects(self, row: int) -> tuple[QRectF, QRectF]:
        """Vùng bấm nút M (tắt/bật) và S (nghe riêng) của hàng track *row*."""
        y = RULER_H + row * ROW_H + (ROW_H - CHIP_H) / 2.0
        solo_x = HEADER_W - 4 - CHIP_W
        mute_x = solo_x - CHIP_GAP - CHIP_W
        return QRectF(mute_x, y, CHIP_W, CHIP_H), QRectF(solo_x, y, CHIP_W, CHIP_H)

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

        tracks = self._tracks_by_id()
        solo_active = any(bool(t.solo) for t in tracks.values())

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
                    c_start, c_end = self._display_range(clip)
                    x0 = self.time_to_x(c_start)
                    x1 = self.time_to_x(c_end)
                    rect = QRectF(x0, RULER_H + row * ROW_H + 3, max(2.0, x1 - x0), ROW_H - 6)
                    color = QColor(TRACK_COLORS.get(clip.track, "#8899aa"))
                    track_info = tracks.get(clip.track)
                    track_muted = bool(track_info.muted) if track_info is not None else False
                    track_solo = bool(track_info.solo) if track_info is not None else False
                    visible = (
                        clip.enabled and clip.status == "approved"
                        and not track_muted and (not solo_active or track_solo)
                    )
                    color.setAlpha(170 if visible else 55)
                    painter.setBrush(color)
                    selected = clip.id == self._selected
                    painter.setPen(QPen(QColor("#ffffff") if selected else QColor(COLORS["border"]), 1.6 if selected else 1.0))
                    painter.drawRoundedRect(rect, 3, 3)
                    # tay nắm kéo mép cho clip đang chọn (đủ rộng)
                    if selected and rect.width() >= MIN_TRIM_PX:
                        handle = QColor("#ffffff")
                        handle.setAlpha(200)
                        painter.fillRect(QRectF(rect.left() + 1, rect.top() + 3, 3, rect.height() - 6), handle)
                        painter.fillRect(QRectF(rect.right() - 4, rect.top() + 3, 3, rect.height() - 6), handle)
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
            track_info = tracks.get(track_id)
            muted = bool(track_info.muted) if track_info is not None else False
            solo = bool(track_info.solo) if track_info is not None else False
            accent = QColor(TRACK_COLORS.get(track_id, COLORS["text"]))
            if muted or (solo_active and not solo):
                accent.setAlpha(90)
            painter.fillRect(6, y + 8, 3, ROW_H - 16, accent)
            painter.setFont(font(8, bold=True))
            label_color = QColor(COLORS["muted"] if (muted or (solo_active and not solo)) else COLORS["text"])
            painter.setPen(label_color)
            painter.drawText(14, y + 17, track_vi(track_id))
            # nút M (tắt/bật) và S (nghe riêng) — bấm để test từng dòng A1–A6
            mute_rect, solo_rect = self._chip_rects(i)
            for rect, letter, active, active_color, text_on_color in (
                (mute_rect, "M", muted, "#d9534f", "#ffffff"),
                (solo_rect, "S", solo, COLORS["accent"], "#101820"),
            ):
                painter.setPen(QPen(QColor(COLORS["border"]), 1))
                painter.setBrush(QColor(active_color) if active else QColor("#1b2633"))
                painter.drawRoundedRect(rect, 3, 3)
                painter.setPen(QColor(text_on_color if active else COLORS["muted"]))
                painter.setFont(font(7, bold=True))
                painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, letter)
        painter.setPen(QPen(QColor(COLORS["border"]), 1))
        painter.drawLine(HEADER_W, 0, HEADER_W, h)

    # ----------------------------------------------------------------- mouse
    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt override
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        # Nhấp vào timeline → nhận focus (phím Space/J/K/L chỉ điều khiển phát khi
        # vùng timeline/preview đang được chọn, không gõ nhầm vào ô tìm kiếm).
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        pos = event.position()
        if pos.x() < HEADER_W:
            # Cột nhãn track: bấm nút M (tắt/bật dòng) hoặc S (nghe riêng dòng)
            if pos.y() >= RULER_H and self._design is not None:
                row = self._row_at(pos.y())
                if row >= 0:
                    track_id = TRACK_ORDER[row]
                    mute_rect, solo_rect = self._chip_rects(row)
                    if mute_rect.contains(pos):
                        self.trackMuteToggled.emit(track_id)
                        event.accept()
                    elif solo_rect.contains(pos):
                        self.trackSoloToggled.emit(track_id)
                        event.accept()
            return
        if pos.y() < RULER_H:
            self._begin_scrub(pos.x())
            event.accept()
            return
        # Kéo đường playhead (bất kỳ đâu trên timeline) cũng để tua
        if abs(pos.x() - self.time_to_x(self._playhead)) <= PLAYHEAD_HIT_PX:
            self._begin_scrub(pos.x())
            event.accept()
            return
        clip, mode = self._hit_test(pos.x(), pos.y())
        if clip is None:
            # Vùng trống của timeline: bỏ chọn clip và bắt đầu kéo playhead luôn
            # (bấm giữ + kéo ở bất kỳ đâu trên timeline đều tua được).
            if self._selected:
                self._selected = ""
                self.selectionCleared.emit()
            self._begin_scrub(pos.x())
            event.accept()
            return
        # chọn clip + bắt đầu kéo
        self._selected = clip.id
        self.clipSelected.emit(clip.id)
        self._drag_clip_id = clip.id
        self._drag_mode = mode
        self._drag_press_x = float(pos.x())
        self._drag_press_time = float(self.x_to_time(pos.x()))
        self._drag_orig_start = float(clip.start)
        self._drag_orig_dur = float(clip.duration)
        self._drag_orig_in = float(clip.in_point)
        self._drag_new_start = self._drag_orig_start
        self._drag_new_dur = self._drag_orig_dur
        self._drag_edit = None
        self._drag_moved = False
        self.update()
        event.accept()

    def _begin_scrub(self, x: float) -> None:
        self._scrub_active = True
        self._scrub_clock.start()
        self.seekRequested.emit(float(self.x_to_time(x)))

    def _scrub_to(self, x: float) -> None:
        if not self._scrub_active:
            return
        if self._scrub_clock.elapsed() >= SCRUB_INTERVAL_MS:
            self._scrub_clock.restart()
            self.seekRequested.emit(float(self.x_to_time(x)))

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt override
        pos = event.position()
        if self._scrub_active and (event.buttons() & Qt.MouseButton.LeftButton):
            self._scrub_to(float(pos.x()))
            event.accept()
            return
        if self._drag_clip_id and (event.buttons() & Qt.MouseButton.LeftButton):
            dx_px = float(pos.x()) - self._drag_press_x
            if abs(dx_px) >= 2.0:
                delta = float(self.x_to_time(pos.x())) - self._drag_press_time
                edit = compute_drag_edit(
                    self._drag_mode,
                    self._drag_orig_start,
                    self._drag_orig_dur,
                    self._drag_orig_in,
                    delta,
                    self._duration,
                )
                self._drag_edit = edit
                self._drag_new_start = edit["start"]
                self._drag_new_dur = edit["duration"]
                self._drag_moved = True
                self.update()
            event.accept()
            return
        # đổi con trỏ theo vùng (mép clip ↔ thân clip)
        if pos.x() < HEADER_W or pos.y() < RULER_H:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            clip, mode = self._hit_test(pos.x(), pos.y())
            if clip is None:
                self.setCursor(Qt.CursorShape.PointingHandCursor)
            elif mode in ("trim_l", "trim_r"):
                self.setCursor(Qt.CursorShape.SizeHorCursor)
            else:
                self.setCursor(Qt.CursorShape.OpenHandCursor)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt override
        if event.button() == Qt.MouseButton.LeftButton and self._scrub_active:
            self._scrub_active = False
            self.seekRequested.emit(float(self.x_to_time(event.position().x())))
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton and self._drag_clip_id:
            clip_id = self._drag_clip_id
            moved = self._drag_moved
            edit = self._drag_edit
            orig = {
                "start": round(self._drag_orig_start, 3),
                "duration": round(self._drag_orig_dur, 3),
                "in_point": round(self._drag_orig_in, 3),
            }
            self._cancel_drag()
            self.update()
            if moved and edit is not None and edit != orig:
                self.clipEdited.emit(clip_id, edit)
            event.accept()
            return
        super().mouseReleaseEvent(event)
