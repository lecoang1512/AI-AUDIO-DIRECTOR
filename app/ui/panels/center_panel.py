"""Center panel: video preview + các thẻ Cảnh / Kế hoạch âm thanh / Báo cáo (nội dung tiếng Việt)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from app.core.labels_vi import emotion_vi, env_vi, mood_vi, track_vi
from app.core.models import TRACK_ORDER
from app.core.util import format_clock
from app.ui.widgets.video_preview import VideoPreview


class CenterPanel(QFrame):
    sceneSelected = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Panel")
        self._scenes: list = []
        self._design_md = ""
        self._qc_md = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        self.preview = VideoPreview(self)
        layout.addWidget(self.preview, 3)

        self.tabs = QTabWidget(self)
        layout.addWidget(self.tabs, 2)

        # ------------------------------------------------------ thẻ Cảnh
        scenes_widget = QWidget(self)
        scenes_layout = QVBoxLayout(scenes_widget)
        scenes_layout.setContentsMargins(6, 6, 6, 6)
        self.scenes_info = QLabel("Bấm Analyze Video (F5) để phân tích cảnh của video.", scenes_widget)
        self.scenes_info.setObjectName("Muted")
        self.scenes_info.setWordWrap(True)
        scenes_layout.addWidget(self.scenes_info)
        self.scenes_table = QTableWidget(0, 8, scenes_widget)
        self.scenes_table.setHorizontalHeaderLabels(
            ["#", "Bắt đầu", "Kết thúc", "Bối cảnh", "Cảm xúc", "Tâm trạng", "Độ quan trọng", "Mô tả"]
        )
        self.scenes_table.verticalHeader().setVisible(False)
        self.scenes_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.scenes_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.scenes_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.scenes_table.setAlternatingRowColors(True)
        self.scenes_table.verticalHeader().setDefaultSectionSize(30)
        header = self.scenes_table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(7, QHeaderView.ResizeMode.Stretch)
        for col, width in ((0, 36), (1, 66), (2, 66), (3, 84), (4, 88), (5, 96), (6, 88)):
            self.scenes_table.setColumnWidth(col, width)
        self.scenes_table.cellClicked.connect(self._on_scene_clicked)
        scenes_layout.addWidget(self.scenes_table, 1)
        self.tabs.addTab(scenes_widget, "Cảnh")

        # -------------------------------------------- thẻ Kế hoạch âm thanh
        plan_widget = QWidget(self)
        plan_layout = QVBoxLayout(plan_widget)
        plan_layout.setContentsMargins(6, 6, 6, 6)
        self.plan_info = QLabel("Bấm Generate Sound Design (F6) để AI tạo kế hoạch âm thanh (nhạc, hiệu ứng, môi trường).", plan_widget)
        self.plan_info.setObjectName("Muted")
        self.plan_info.setWordWrap(True)
        plan_layout.addWidget(self.plan_info)
        self.plan_table = QTableWidget(0, 6, plan_widget)
        self.plan_table.setHorizontalHeaderLabels(["Track", "Bắt đầu (s)", "Kết thúc (s)", "Âm thanh", "Âm lượng (dB)", "Lý do"])
        self.plan_table.verticalHeader().setVisible(False)
        self.plan_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.plan_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.plan_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.plan_table.setAlternatingRowColors(True)
        plan_header = self.plan_table.horizontalHeader()
        plan_header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        plan_header.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        for col, width in ((0, 130), (1, 82), (2, 82), (3, 170), (4, 86)):
            self.plan_table.setColumnWidth(col, width)
        plan_layout.addWidget(self.plan_table, 1)
        self.tabs.addTab(plan_widget, "Kế hoạch âm thanh")

        # ---------------------------------------------------- thẻ Báo cáo
        report_widget = QWidget(self)
        report_layout = QVBoxLayout(report_widget)
        report_layout.setContentsMargins(6, 6, 6, 6)
        report_layout.setSpacing(6)
        report_top = QHBoxLayout()
        report_top.addWidget(QLabel("Loại báo cáo:", report_widget))
        self.report_combo = QComboBox(report_widget)
        self.report_combo.addItems(["Báo cáo thiết kế", "Báo cáo QC"])
        report_top.addWidget(self.report_combo)
        report_top.addStretch(1)
        report_layout.addLayout(report_top)
        self.report_browser = QTextBrowser(report_widget)
        self.report_browser.setOpenExternalLinks(False)
        self.report_browser.setPlaceholderText("Báo cáo chi tiết (tiếng Việt) sẽ hiện ở đây sau khi phân tích và tạo thiết kế âm thanh.")
        report_layout.addWidget(self.report_browser, 1)
        self.report_combo.currentIndexChanged.connect(lambda _index: self._show_report())
        self.tabs.addTab(report_widget, "Báo cáo")

    # -------------------------------------------------------------- scenes
    def _on_scene_clicked(self, row: int, _col: int) -> None:
        if 0 <= row < len(self._scenes):
            self.sceneSelected.emit(float(self._scenes[row].start))

    # -------------------------------------------------------------- reports
    def set_reports(self, design_md: str, qc_md: str) -> None:
        self._design_md = design_md or ""
        self._qc_md = qc_md or ""
        self._show_report()

    def show_qc_report(self) -> None:
        self.report_combo.setCurrentIndex(1)

    def show_design_report(self) -> None:
        self.report_combo.setCurrentIndex(0)

    def _show_report(self) -> None:
        text = self._qc_md if self.report_combo.currentIndex() == 1 else self._design_md
        self.report_browser.setMarkdown(text or "")

    # -------------------------------------------------------------- refresh
    def refresh(self, project) -> None:
        analysis = project.analysis
        self._scenes = list(analysis.scenes) if analysis is not None else []
        self.scenes_table.setRowCount(len(self._scenes))
        for row, scene in enumerate(self._scenes):
            values = [
                str(scene.index + 1), format_clock(scene.start), format_clock(scene.end),
                env_vi(scene.environment), emotion_vi(scene.emotion), mood_vi(scene.mood) or "–",
                f"{scene.importance:.0%}", scene.description,
            ]
            for col, text in enumerate(values):
                item = QTableWidgetItem(text)
                item.setToolTip(scene.description)
                if col == 0 and scene.thumbnail and Path(scene.thumbnail).is_file():
                    pixmap = QPixmap(scene.thumbnail)
                    if not pixmap.isNull():
                        item.setIcon(QIcon(pixmap.scaled(56, 32, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)))
                self.scenes_table.setItem(row, col, item)
        if analysis is not None and self._scenes:
            mode = "AI" if (analysis.provider_info or {}).get("mode") == "ai" else "heuristic cục bộ"
            self.scenes_info.setText(
                f"{len(self._scenes)} cảnh · chế độ phân tích: {mode} · bấm vào một dòng để tua video tới đầu cảnh. "
                f"{analysis.summary}"
            )
        else:
            self.scenes_info.setText("Bấm Analyze Video (F5) để phân tích cảnh của video.")
        self.refresh_plan(project)

    def refresh_plan(self, project) -> None:
        design = project.design
        clips = []
        if design is not None:
            order = {tid: i for i, tid in enumerate(TRACK_ORDER)}
            clips = sorted(design.clips, key=lambda c: (order.get(c.track, 99), c.start))
        self.plan_table.setRowCount(len(clips))
        for row, clip in enumerate(clips):
            values = [
                track_vi(clip.track), f"{clip.start:.2f}", f"{clip.end:.2f}", clip.name,
                f"{clip.gain_db:+.1f}", clip.reason,
            ]
            for col, text in enumerate(values):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                self.plan_table.setItem(row, col, item)
        if design is None:
            self.plan_info.setText("Bấm Generate Sound Design (F6) để AI tạo kế hoạch âm thanh (nhạc, hiệu ứng, môi trường).")
            return
        counts: dict[str, int] = {}
        for clip in clips:
            counts[clip.track] = counts.get(clip.track, 0) + 1
        summary = " · ".join(f"{track_vi(tid)}: {counts[tid]}" for tid in TRACK_ORDER if counts.get(tid))
        preset_name = (design.stats or {}).get("preset_name", design.preset_id)
        self.plan_info.setText(
            f"Kế hoạch âm thanh (preset {preset_name}) — {len(clips)} clip [{summary}]. "
            "Cột 'Lý do' giải thích vì sao AI đặt từng âm thanh; chọn clip trong bảng dưới hoặc timeline để chỉnh sửa."
        )
