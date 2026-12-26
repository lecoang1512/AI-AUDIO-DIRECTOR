"""Bottom panel: multitrack timeline, zoom/scroll controls and the waveform strip."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollBar,
    QSlider,
    QVBoxLayout,
)

from app.core.models import TRACK_NAMES, TRACK_ORDER
from app.ui.widgets.timeline_widget import TimelineWidget
from app.ui.widgets.waveform_widget import WaveformWidget


class BottomPanel(QFrame):
    seekRequested = Signal(float)
    clipSelected = Signal(str)
    selectionCleared = Signal()
    clipEdited = Signal(str, dict)
    previewClipRequested = Signal(str)
    replaceClipRequested = Signal(str)
    deleteClipRequested = Signal(str)
    duplicateClipRequested = Signal(str)
    splitClipRequested = Signal(str, float)
    trackMuteToggled = Signal(str)
    trackSoloToggled = Signal(str)
    previewTrackRequested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Panel")
        self.setMinimumHeight(340)
        self._syncing = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 10)
        layout.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(8)
        title = QLabel("TIMELINE", self)
        title.setObjectName("PanelTitle")
        top.addWidget(title)
        self.time_label = QLabel("Playhead 0.0s", self)
        self.time_label.setObjectName("Muted")
        top.addWidget(self.time_label)
        top.addStretch(1)
        top.addWidget(QLabel("Track:", self))
        self.track_combo = QComboBox(self)
        for track_id in TRACK_ORDER:
            self.track_combo.addItem(TRACK_NAMES.get(track_id, track_id), track_id)
        top.addWidget(self.track_combo)
        self.preview_track_btn = QPushButton("Preview Track", self)
        self.preview_track_btn.setToolTip("Render and play this track on its own (waveform shown below)")
        top.addWidget(self.preview_track_btn)
        top.addWidget(QLabel("Zoom:", self))
        self.zoom_slider = QSlider(Qt.Orientation.Horizontal, self)
        self.zoom_slider.setRange(10, 320)
        self.zoom_slider.setValue(60)
        self.zoom_slider.setFixedWidth(150)
        self.zoom_slider.setToolTip("Timeline zoom (Ctrl + mouse wheel over the timeline)")
        top.addWidget(self.zoom_slider)
        layout.addLayout(top)

        self.timeline = TimelineWidget(self)
        layout.addWidget(self.timeline)

        self.scrollbar = QScrollBar(Qt.Orientation.Horizontal, self)
        layout.addWidget(self.scrollbar)

        self.waveform = WaveformWidget(self)
        layout.addWidget(self.waveform)

        # wiring
        self.zoom_slider.valueChanged.connect(self._on_zoom_changed)
        self.scrollbar.valueChanged.connect(self._on_scroll_changed)
        self.timeline.viewRangeChanged.connect(self._on_view_range_changed)
        self.preview_track_btn.clicked.connect(self._emit_preview_track)

        self.timeline.seekRequested.connect(self.seekRequested.emit)
        self.timeline.clipSelected.connect(self.clipSelected.emit)
        self.timeline.selectionCleared.connect(self.selectionCleared.emit)
        self.timeline.clipEdited.connect(self.clipEdited.emit)
        self.timeline.previewClipRequested.connect(self.previewClipRequested.emit)
        self.timeline.replaceClipRequested.connect(self.replaceClipRequested.emit)
        self.timeline.deleteClipRequested.connect(self.deleteClipRequested.emit)
        self.timeline.duplicateClipRequested.connect(self.duplicateClipRequested.emit)
        self.timeline.splitClipRequested.connect(self.splitClipRequested.emit)
        self.timeline.trackMuteToggled.connect(self.trackMuteToggled.emit)
        self.timeline.trackSoloToggled.connect(self.trackSoloToggled.emit)

    # ---------------------------------------------------------------- helpers
    def _emit_preview_track(self) -> None:
        track_id = self.track_combo.currentData()
        if track_id:
            self.previewTrackRequested.emit(str(track_id))

    def _on_zoom_changed(self, value: int) -> None:
        self.timeline.set_zoom(float(value))

    def _on_view_range_changed(self, view_start: float, visible: float, _px_per_sec: float) -> None:
        self._syncing = True
        try:
            total = max(0.0, self.timeline.duration - visible)
            self.scrollbar.setRange(0, int(round(total * 100)))
            self.scrollbar.setPageStep(max(1, int(round(visible * 100))))
            self.scrollbar.setSingleStep(10)
            self.scrollbar.setValue(int(round(view_start * 100)))
        finally:
            self._syncing = False

    def _on_scroll_changed(self, value: int) -> None:
        if self._syncing:
            return
        self.timeline.set_view_start(value / 100.0)

    # ------------------------------------------------------------------ API
    def set_design(self, design, duration: float) -> None:
        self.timeline.set_design(design, duration)

    def set_playhead(self, t: float) -> None:
        self.timeline.set_playhead(t)
        self.waveform.set_playhead(t)
        self.time_label.setText(f"Playhead {t:.1f}s")

    def set_waveform(self, peaks, duration: float, label: str = "") -> None:
        self.waveform.set_waveform(peaks, duration, label)

    def clear_waveform(self) -> None:
        self.waveform.clear()

    def ensure_visible(self, t: float) -> None:
        self.timeline.ensure_visible(float(t))

    def set_busy(self, busy: bool) -> None:
        self.preview_track_btn.setEnabled(not busy)
        self.timeline.setEnabled(not busy)
