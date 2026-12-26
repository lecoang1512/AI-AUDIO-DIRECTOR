"""Custom-painted multitrack timeline widget (A1-A6).

Interactions
------------
* click a clip to select it, drag to move, drag the edges to trim;
* Ctrl + mouse wheel zooms, plain wheel scrolls horizontally;
* click the ruler to seek, drag along the ruler to scrub;
* click the M / S buttons in a track header to mute / solo;
* right-click a clip for Preview / Split at playhead / Duplicate / Replace /
  Delete; Delete key removes the selected clip; double-click previews a clip.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QMenu, QWidget

from app.core.models import TRACK_ORDER, find_clip, find_track
from app.ui.theme import COLORS, TRACK_COLORS, TRACK_SHORT_LABELS, font

RULER_H = 26
HEADER_W = 138
TRACK_H = 46
EDGE_GRAB = 7


def _clock(seconds: float) -> str:
    seconds = max(0.0, seconds)
    minutes = int(seconds // 60)
    secs = seconds % 60
    if abs(secs - round(secs)) < 0.02:
        return f"{minutes}:{int(round(secs)):02d}"
    return f"{minutes}:{secs:04.1f}"


class TimelineWidget(QWidget):
    clipSelected = Signal(str)
    selectionCleared = Signal()
    clipEdited = Signal(str, dict)
    seekRequested = Signal(float)
    previewClipRequested = Signal(str)
    replaceClipRequested = Signal(str)
    deleteClipRequested = Signal(str)
    duplicateClipRequested = Signal(str)
    splitClipRequested = Signal(str, float)
    trackMuteToggled = Signal(str)
    trackSoloToggled = Signal(str)
    viewRangeChanged = Signal(float, float, float)  # view_start, visible_seconds, px_per_sec

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(RULER_H + TRACK_H * len(TRACK_ORDER) + 4)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._design = None
        self._duration = 0.1
        self._px_per_sec = 60.0
        self._view_start = 0.0
        self._playhead = 0.0
        self._selected = ""
        self._drag: dict | None = None
        self._mute_rects: dict[str, QRectF] = {}
        self._solo_rects: dict[str, QRectF] = {}

    # --------------------------------------------------------------- setters
    @property
    def duration(self) -> float:
        return self._duration

    def set_design(self, design, duration: float | None = None) -> None:
        self._design = design
        if duration is not None:
            self._duration = max(0.1, float(duration or 0.0))
        if self._selected and find_clip(design, self._selected) is None:
            self._selected = ""
        self._drag = None
        self._clamp_view()
        self.update()
        self._emit_view_range()

    def set_duration(self, duration: float) -> None:
        self._duration = max(0.1, float(duration or 0.0))
        self._clamp_view()
        self.update()
        self._emit_view_range()

    def selected_clip_id(self) -> str:
        return self._selected

    def set_selected(self, clip_id: str) -> None:
        self._selected = clip_id or ""
        self.update()

    def set_playhead(self, t: float) -> None:
        self._playhead = max(0.0, float(t))
        self.update()

    def set_zoom(self, px_per_sec: float) -> None:
        self._px_per_sec = max(6.0, min(600.0, float(px_per_sec)))
        self._clamp_view()
        self.update()
        self._emit_view_range()

    def zoom(self) -> float:
        return self._px_per_sec

    def set_view_start(self, t: float) -> None:
        self._view_start = max(0.0, float(t))
        self._clamp_view()
        self.update()
        self._emit_view_range()

    def visible_seconds(self) -> float:
        usable = max(1, self.width() - HEADER_W)
        return max(0.05, usable / self._px_per_sec)

    def _max_view_start(self) -> float:
        return max(0.0, self._duration - self.visible_seconds())

    def _clamp_view(self) -> None:
        self._view_start = max(0.0, min(self._view_start, self._max_view_start()))

    def _emit_view_range(self) -> None:
        self.viewRangeChanged.emit(float(self._view_start), float(self.visible_seconds()), float(self._px_per_sec))

    def ensure_visible(self, t: float) -> None:
        visible = self.visible_seconds()
        changed = False
        if t < self._view_start:
            self._view_start = max(0.0, t - visible * 0.1)
            changed = True
        elif t > self._view_start + visible * 0.95:
            self._view_start = min(self._max_view_start(), t - visible * 0.8)
            changed = True
        if changed:
            self._clamp_view()
            self.update()
            self._emit_view_range()

    # ----------------------------------------------------------- coordinates
    def _t_to_x(self, t: float) -> float:
        return HEADER_W + (float(t) - self._view_start) * self._px_per_sec

    def _x_to_t(self, x: float) -> float:
        return self._view_start + (float(x) - HEADER_W) / self._px_per_sec

    def _track_index(self, y: float) -> int:
        index = int((float(y) - RULER_H) // TRACK_H)
        return index if 0 <= index < len(TRACK_ORDER) else -1

    def _clip_view(self, clip) -> dict:
        if self._drag and self._drag.get("clip_id") == clip.id and self._drag.get("mode") in ("move", "trim_l", "trim_r"):
            return {"start": self._drag["cur_start"], "dur": self._drag["cur_dur"], "in_point": self._drag["cur_in"]}
        return {"start": clip.start, "dur": clip.duration, "in_point": clip.in_point}

    def _clip_rect(self, clip, track_index: int) -> QRectF:
        view = self._clip_view(clip)
        x0 = self._t_to_x(view["start"])
        x1 = self._t_to_x(view["start"] + view["dur"])
        return QRectF(x0, RULER_H + track_index * TRACK_H + 4, max(3.0, x1 - x0), TRACK_H - 8)

    def _choose_step(self) -> float:
        for step in (0.25, 0.5, 1.0, 2.0, 5.0, 10.0, 15.0, 30.0, 60.0, 120.0, 300.0, 600.0):
            if step * self._px_per_sec >= 72.0:
                return step
        return 600.0

    # -------------------------------------------------------------- painting
    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        painter = QPainter(self)
        w = self.width()
        h = self.height()
        painter.fillRect(0, 0, w, h, QColor(COLORS["bg"]))
        design = self._design
        # ---- ruler
        painter.fillRect(0, 0, w, RULER_H, QColor(COLORS["panel"]))
        painter.setPen(QPen(QColor(COLORS["border"]), 1))
        painter.drawLine(0, RULER_H, w, RULER_H)
        painter.setFont(font(8))
        step = self._choose_step()
        t = math.floor(self._view_start / step) * step
        end_t = self._view_start + self.visible_seconds() + step
        while t <= end_t:
            x = int(self._t_to_x(t))
            if x >= HEADER_W:
                painter.setPen(QPen(QColor(COLORS["border"]), 1))
                painter.drawLine(x, RULER_H - 7, x, RULER_H)
                painter.setPen(QColor(COLORS["muted"]))
                painter.drawText(x + 3, RULER_H - 9, _clock(t))
            t += step
        painter.setPen(QColor(COLORS["muted"]))
        painter.setFont(font(8, bold=True))
        painter.drawText(8, 17, "TIMELINE")

        # ---- lanes and headers
        for i, track_id in enumerate(TRACK_ORDER):
            y = RULER_H + i * TRACK_H
            lane_color = QColor("#151d27" if i % 2 else "#121922")
            painter.fillRect(0, y, w, TRACK_H, lane_color)
            painter.fillRect(0, y, HEADER_W, TRACK_H, QColor("#0f161e"))
            painter.setPen(QPen(QColor(COLORS["border"]), 1))
            painter.drawLine(0, y, w, y)
            painter.setPen(QColor(COLORS["text"]))
            painter.setFont(font(9, bold=True))
            painter.drawText(8, y + 18, TRACK_SHORT_LABELS.get(track_id, track_id))
            track = find_track(design, track_id) if design is not None else None
            muted = bool(track.muted) if track is not None else False
            solo = bool(track.solo) if track is not None else False
            mrect = QRectF(HEADER_W - 52, y + 12, 21, 21)
            srect = QRectF(HEADER_W - 27, y + 12, 21, 21)
            self._mute_rects[track_id] = mrect
            self._solo_rects[track_id] = srect
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(COLORS["danger"] if muted else "#1f2a36"))
            painter.drawRoundedRect(mrect, 4, 4)
            painter.setBrush(QColor(COLORS["accent"] if solo else "#1f2a36"))
            painter.drawRoundedRect(srect, 4, 4)
            painter.setPen(QColor("#14181d" if (muted or solo) else COLORS["muted"]))
            painter.setFont(font(8, bold=True))
            painter.drawText(mrect, Qt.AlignmentFlag.AlignCenter, "M")
            painter.drawText(srect, Qt.AlignmentFlag.AlignCenter, "S")
            # vertical separator between header and lanes
            painter.setPen(QPen(QColor(COLORS["border"]), 1))
            painter.drawLine(HEADER_W, y, HEADER_W, y + TRACK_H)

        # ---- clips
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if design is not None:
            for clip in design.clips:
                if clip.track not in TRACK_ORDER:
                    continue
                index = TRACK_ORDER.index(clip.track)
                rect = self._clip_rect(clip, index)
                if rect.right() < HEADER_W or rect.left() > w or rect.bottom() < RULER_H:
                    continue
                self._paint_clip(painter, clip, rect)

        # ---- playhead
        px = int(self._t_to_x(self._playhead))
        if px >= HEADER_W and px <= w:
            painter.setPen(QPen(QColor(COLORS["accent"]), 2))
            painter.drawLine(px, 0, px, h)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(COLORS["accent"]))
            painter.drawPolygon(QPolygonF([QPointF(px - 5, 0), QPointF(px + 5, 0), QPointF(px, 8)]))
        painter.end()

    def _paint_clip(self, painter: QPainter, clip, rect: QRectF) -> None:
        color = QColor(TRACK_COLORS.get(clip.track, "#8899aa"))
        dim = (clip.status == "rejected") or (not clip.enabled)
        proposed = clip.status == "proposed"
        fill = QColor(color)
        fill.setAlpha(55 if dim else (85 if proposed else 140))
        border = QColor(color)
        border.setAlpha(110 if dim else 255)
        pen = QPen(border, 2 if clip.id == self._selected else 1)
        if proposed:
            pen.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.setBrush(QBrush(fill))
        painter.drawRoundedRect(rect, 5, 5)

        view = self._clip_view(clip)
        dur = max(1e-3, float(view["dur"]))
        total_px = max(1.0, rect.width())
        painter.setPen(QPen(QColor(255, 255, 255, 150), 1))
        if clip.fade_in > 0.001:
            fx = rect.left() + min(total_px, (clip.fade_in / dur) * total_px)
            painter.drawLine(QPointF(rect.left(), rect.bottom()), QPointF(fx, rect.top()))
        if clip.fade_out > 0.001:
            fx = rect.right() - min(total_px, (clip.fade_out / dur) * total_px)
            painter.drawLine(QPointF(fx, rect.top()), QPointF(rect.right(), rect.bottom()))

        text_rect = rect.adjusted(6, 2, -6, -2)
        if text_rect.width() > 12:
            name = clip.name or clip.role or clip.id
            if clip.loop:
                name += "  ↻"
            if proposed:
                name += "  ?"
            painter.setFont(font(9, bold=False))
            painter.setPen(QColor(COLORS["text"] if not dim else COLORS["muted"]))
            metrics = painter.fontMetrics()
            elided = metrics.elidedText(name, Qt.TextElideMode.ElideRight, int(text_rect.width()))
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, elided)
            meta = f"{clip.gain_db:+.0f} dB · {view['start']:.1f}s"
            if abs(clip.pitch_semitones) > 0.01:
                meta += f" · {clip.pitch_semitones:+.0f} st"
            painter.setFont(font(8))
            painter.setPen(QColor("#cfd9e3" if not dim else COLORS["muted"]))
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom, meta)

    # ----------------------------------------------------------------- mouse
    def _hit_clip(self, pos: QPointF) -> tuple[str | None, str]:
        if self._design is None:
            return None, ""
        index = self._track_index(pos.y())
        if index < 0:
            return None, ""
        track_id = TRACK_ORDER[index]
        for clip in reversed(self._design.clips):
            if clip.track != track_id:
                continue
            rect = self._clip_rect(clip, index)
            if rect.contains(pos):
                if rect.width() > 20 and (pos.x() - rect.left()) <= EDGE_GRAB:
                    return clip.id, "trim_l"
                if rect.width() > 20 and (rect.right() - pos.x()) <= EDGE_GRAB:
                    return clip.id, "trim_r"
                return clip.id, "move"
        return None, ""

    def _seek_from_x(self, x: float) -> None:
        t = max(0.0, min(self._duration, self._x_to_t(x)))
        self._playhead = t
        self.update()
        self.seekRequested.emit(float(t))

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt override
        pos = event.position()
        if event.button() == Qt.MouseButton.LeftButton:
            if pos.x() < HEADER_W:
                for track_id, rect in self._mute_rects.items():
                    if rect.contains(pos):
                        self.trackMuteToggled.emit(track_id)
                        return
                for track_id, rect in self._solo_rects.items():
                    if rect.contains(pos):
                        self.trackSoloToggled.emit(track_id)
                        return
                return
            if pos.y() < RULER_H:
                self._seek_from_x(pos.x())
                self._drag = {"mode": "seek"}
                return
            clip_id, mode = self._hit_clip(pos)
            if clip_id is None:
                if self._selected:
                    self._selected = ""
                    self.selectionCleared.emit()
                    self.update()
                return
            clip = find_clip(self._design, clip_id)
            if clip is None:
                return
            self._selected = clip_id
            self.clipSelected.emit(clip_id)
            self.update()
            if clip.locked:
                self._drag = None
                return
            self._drag = {
                "mode": mode, "clip_id": clip_id, "press_t": self._x_to_t(pos.x()),
                "orig_start": clip.start, "orig_dur": clip.duration, "orig_in": clip.in_point,
                "cur_start": clip.start, "cur_dur": clip.duration, "cur_in": clip.in_point, "moved": False,
            }
        elif event.button() == Qt.MouseButton.RightButton:
            clip_id, _ = self._hit_clip(pos)
            if clip_id is not None:
                self._selected = clip_id
                self.clipSelected.emit(clip_id)
                self.update()
                self._context_menu(clip_id, event.globalPosition().toPoint())
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt override
        pos = event.position()
        if self._drag is not None:
            mode = self._drag.get("mode")
            if mode == "seek":
                self._seek_from_x(pos.x())
            elif mode in ("move", "trim_l", "trim_r"):
                self._apply_drag(pos)
                self.update()
            return
        # hover cursor feedback
        if pos.x() >= HEADER_W and pos.y() >= RULER_H:
            _, mode = self._hit_clip(pos)
            if mode in ("trim_l", "trim_r"):
                self.setCursor(Qt.CursorShape.SizeHorCursor)
            elif mode == "move":
                self.setCursor(Qt.CursorShape.OpenHandCursor)
            else:
                self.unsetCursor()
        else:
            self.unsetCursor()
        super().mouseMoveEvent(event)

    def _apply_drag(self, pos: QPointF) -> None:
        drag = self._drag
        if drag is None:
            return
        delta = self._x_to_t(pos.x()) - drag["press_t"]
        mode = drag["mode"]
        if mode == "move":
            new_start = max(0.0, min(drag["orig_start"] + delta, max(0.0, self._duration - 0.05)))
            drag["cur_start"] = round(new_start, 3)
        elif mode == "trim_l":
            min_delta = -min(drag["orig_start"], drag["orig_in"])
            max_delta = drag["orig_dur"] - 0.1
            delta = max(min_delta, min(max_delta, delta))
            drag["cur_start"] = round(drag["orig_start"] + delta, 3)
            drag["cur_dur"] = round(drag["orig_dur"] - delta, 3)
            drag["cur_in"] = round(max(0.0, drag["orig_in"] + delta), 3)
        elif mode == "trim_r":
            max_dur = max(0.1, self._duration - drag["orig_start"])
            drag["cur_dur"] = round(max(0.1, min(drag["orig_dur"] + delta, max_dur)), 3)
        drag["moved"] = True

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt override
        if self._drag is not None and event.button() == Qt.MouseButton.LeftButton:
            drag = self._drag
            self._drag = None
            if drag.get("mode") in ("move", "trim_l", "trim_r") and drag.get("moved"):
                changes: dict = {}
                if abs(drag["cur_start"] - drag["orig_start"]) > 1e-4:
                    changes["start"] = drag["cur_start"]
                if abs(drag["cur_dur"] - drag["orig_dur"]) > 1e-4:
                    changes["duration"] = drag["cur_dur"]
                if abs(drag["cur_in"] - drag["orig_in"]) > 1e-4:
                    changes["in_point"] = drag["cur_in"]
                if changes:
                    self.clipEdited.emit(drag["clip_id"], changes)
            self.update()
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802 - Qt override
        if event.button() == Qt.MouseButton.LeftButton and event.position().x() >= HEADER_W:
            clip_id, _ = self._hit_clip(event.position())
            if clip_id is not None:
                self.previewClipRequested.emit(clip_id)
                return
        super().mouseDoubleClickEvent(event)

    def wheelEvent(self, event) -> None:  # noqa: N802 - Qt override
        delta = event.angleDelta().y()
        if delta == 0:
            return
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.set_zoom(self._px_per_sec * (1.2 if delta > 0 else 1.0 / 1.2))
        else:
            self.set_view_start(self._view_start - (delta / 120.0) * self.visible_seconds() * 0.15)
        event.accept()

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt override
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self._selected:
            self.deleteClipRequested.emit(self._selected)
            return
        super().keyPressEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802 - Qt override
        self.unsetCursor()
        super().leaveEvent(event)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._clamp_view()
        self._emit_view_range()

    def _context_menu(self, clip_id: str, global_pos) -> None:
        menu = QMenu(self)
        act_preview = menu.addAction("Preview clip")
        act_split = menu.addAction("Split at playhead")
        act_duplicate = menu.addAction("Duplicate")
        act_replace = menu.addAction("Replace asset…")
        menu.addSeparator()
        act_delete = menu.addAction("Delete clip")
        chosen = menu.exec(global_pos)
        if chosen is act_preview:
            self.previewClipRequested.emit(clip_id)
        elif chosen is act_split:
            self.splitClipRequested.emit(clip_id, float(self._playhead))
        elif chosen is act_duplicate:
            self.duplicateClipRequested.emit(clip_id)
        elif chosen is act_replace:
            self.replaceClipRequested.emit(clip_id)
        elif chosen is act_delete:
            self.deleteClipRequested.emit(clip_id)
