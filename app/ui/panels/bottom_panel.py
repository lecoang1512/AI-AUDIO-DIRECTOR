"""Bottom panel: timeline tổng quan + bảng clip (chọn để sửa ở panel phải) + waveform."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from app.core.labels_vi import status_vi, track_vi
from app.core.models import TRACK_ORDER
from app.ui.widgets.simple_timeline import SimpleTimeline
from app.ui.widgets.waveform_widget import WaveformWidget


class BottomPanel(QFrame):
    clipSelected = Signal(str)
    selectionCleared = Signal()
    previewClipRequested = Signal(str)
    seekRequested = Signal(float)
    clipEdited = Signal(str, dict)
    trackMuteToggled = Signal(str)
    trackSoloToggled = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Panel")
        self.setMinimumHeight(370)
        self._syncing = False
        self._clip_ids: list[str] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 10)
        layout.setSpacing(6)

        top = QHBoxLayout()
        title = QLabel("TIMELINE", self)
        title.setObjectName("PanelTitle")
        top.addWidget(title)
        self.hint = QLabel(
            "Kéo thân clip để dời · kéo mép clip để thu ngắn/kéo dài · bấm clip để chọn và sửa ở panel phải · "
            "bấm/kéo thước thời gian hoặc đường playhead để tua · "
            "nút M (tắt/bật dòng; M ở A1/A2 = tắt/bật tiếng gốc video) và S (nghe riêng dòng) ở cột tên track A1–A6 · "
            "Space phát/tạm dừng · J tua ngược · K dừng · L tốc độ 2× · "
            "nhấp đúp dòng trong bảng để nghe thử clip",
            self,
        )
        self.hint.setObjectName("Muted")
        self.hint.setWordWrap(True)
        top.addWidget(self.hint, 1)
        layout.addLayout(top)

        self.timeline = SimpleTimeline(self)
        layout.addWidget(self.timeline)

        self.clip_table = QTableWidget(0, 7, self)
        self.clip_table.setHorizontalHeaderLabels(
            ["Track", "Bắt đầu (s)", "Kết thúc (s)", "Âm thanh", "Âm lượng (dB)", "Fade vào/ra (s)", "Trạng thái"]
        )
        self.clip_table.verticalHeader().setVisible(False)
        self.clip_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.clip_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.clip_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.clip_table.setAlternatingRowColors(True)
        self.clip_table.setMinimumHeight(110)
        header = self.clip_table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        for col, width in ((0, 160), (1, 82), (2, 82), (4, 88), (5, 108), (6, 86)):
            self.clip_table.setColumnWidth(col, width)
        self.clip_table.itemSelectionChanged.connect(self._on_table_selection_changed)
        self.clip_table.cellDoubleClicked.connect(self._on_cell_double_clicked)
        layout.addWidget(self.clip_table, 1)

        self.waveform = WaveformWidget(self)
        layout.addWidget(self.waveform)

        self.timeline.clipSelected.connect(self._on_timeline_selected)
        self.timeline.selectionCleared.connect(self._on_timeline_cleared)
        self.timeline.seekRequested.connect(self.seekRequested.emit)
        self.timeline.clipEdited.connect(self.clipEdited.emit)
        self.timeline.trackMuteToggled.connect(self.trackMuteToggled.emit)
        self.timeline.trackSoloToggled.connect(self.trackSoloToggled.emit)

    # ------------------------------------------------------------- internal
    def _row_of(self, clip_id: str) -> int:
        try:
            return self._clip_ids.index(clip_id)
        except ValueError:
            return -1

    def _select_row_silently(self, clip_id: str) -> None:
        self._syncing = True
        try:
            row = self._row_of(clip_id) if clip_id else -1
            if row >= 0:
                self.clip_table.selectRow(row)
                item = self.clip_table.item(row, 0)
                if item is not None:
                    self.clip_table.scrollToItem(item)
            else:
                self.clip_table.clearSelection()
        finally:
            self._syncing = False

    def _on_timeline_selected(self, clip_id: str) -> None:
        self._select_row_silently(clip_id)
        self.clipSelected.emit(clip_id)

    def _on_timeline_cleared(self) -> None:
        self._select_row_silently("")
        self.selectionCleared.emit()

    def _on_table_selection_changed(self) -> None:
        if self._syncing:
            return
        rows = self.clip_table.selectionModel().selectedRows()
        if not rows:
            return
        row = rows[0].row()
        if 0 <= row < len(self._clip_ids):
            clip_id = self._clip_ids[row]
            self.timeline.set_selected(clip_id)
            self.clipSelected.emit(clip_id)

    def _on_cell_double_clicked(self, row: int, _col: int) -> None:
        if 0 <= row < len(self._clip_ids):
            self.previewClipRequested.emit(self._clip_ids[row])

    # ------------------------------------------------------------------ API
    def set_design(self, design, duration: float) -> None:
        selected = self.timeline.selected_clip_id()
        self._syncing = True
        try:
            self.clip_table.clearSelection()
            self.clip_table.setRowCount(0)
            self._clip_ids = []
        finally:
            self._syncing = False
        self.timeline.set_design(design, duration)
        if design is not None:
            order = {tid: i for i, tid in enumerate(TRACK_ORDER)}
            clips = sorted(design.clips, key=lambda c: (order.get(c.track, 99), c.start))
            self.clip_table.setRowCount(len(clips))
            for row, clip in enumerate(clips):
                values = [
                    track_vi(clip.track), f"{clip.start:.2f}", f"{clip.end:.2f}", clip.name,
                    f"{clip.gain_db:+.1f}", f"{clip.fade_in:.2f} / {clip.fade_out:.2f}", status_vi(clip.status),
                ]
                for col, text in enumerate(values):
                    item = QTableWidgetItem(text)
                    item.setToolTip(text)
                    self.clip_table.setItem(row, col, item)
                self._clip_ids.append(clip.id)
        if selected:
            self._select_row_silently(selected if selected in self._clip_ids else "")
            if selected not in self._clip_ids:
                self.timeline.set_selected("")

    def select_clip(self, clip_id: str) -> None:
        clip_id = clip_id or ""
        self.timeline.set_selected(clip_id)
        self._select_row_silently(clip_id)

    def set_playhead(self, t: float) -> None:
        self.timeline.set_playhead(t)
        self.waveform.set_playhead(t)

    def set_waveform(self, peaks, duration: float, label: str = "") -> None:
        self.waveform.set_waveform(peaks, duration, label)

    def clear_waveform(self) -> None:
        self.waveform.clear()

    def set_busy(self, busy: bool) -> None:
        self.timeline.setEnabled(not busy)
        self.clip_table.setEnabled(not busy)
