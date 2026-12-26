"""Center panel: video preview, scene analysis table, AI recommendations and reports."""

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
    QPushButton,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from app.core.util import format_clock
from app.ui.widgets.video_preview import VideoPreview

DIALOGUE_ROLES = ("dialogue", "dialogue_processed")


class CenterPanel(QFrame):
    sceneSelected = Signal(float)
    directorApplyRequested = Signal(dict)  # clip_id -> approved bool

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Panel")
        self._scenes: list = []
        self._rec_ids: list[str] = []
        self._design_md = ""
        self._qc_md = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        self.preview = VideoPreview(self)
        layout.addWidget(self.preview, 3)

        self.tabs = QTabWidget(self)
        layout.addWidget(self.tabs, 2)

        # ------------------------------------------------------------ Scenes
        self.scenes_table = QTableWidget(0, 8, self)
        self.scenes_table.setHorizontalHeaderLabels(["#", "Start", "End", "Environment", "Emotion", "Mood", "Importance", "Description"])
        self.scenes_table.verticalHeader().setVisible(False)
        self.scenes_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.scenes_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.scenes_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.scenes_table.setAlternatingRowColors(True)
        self.scenes_table.verticalHeader().setDefaultSectionSize(30)
        header = self.scenes_table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(7, QHeaderView.ResizeMode.Stretch)
        for col, width in ((0, 38), (1, 70), (2, 70), (3, 96), (4, 98), (5, 96), (6, 84)):
            self.scenes_table.setColumnWidth(col, width)
        self.scenes_table.cellClicked.connect(self._on_scene_clicked)
        self.tabs.addTab(self.scenes_table, "Scenes")

        # --------------------------------------------------- Recommendations
        rec_widget = QWidget(self)
        rec_layout = QVBoxLayout(rec_widget)
        rec_layout.setContentsMargins(6, 6, 6, 6)
        rec_layout.setSpacing(6)
        self.rec_info = QLabel("Generate a sound design to see AI recommendations.", rec_widget)
        self.rec_info.setWordWrap(True)
        self.rec_info.setObjectName("Muted")
        rec_layout.addWidget(self.rec_info)
        self.rec_table = QTableWidget(0, 6, rec_widget)
        self.rec_table.setHorizontalHeaderLabels(["Approve", "Track", "Time", "Sound", "Gain", "Why"])
        self.rec_table.verticalHeader().setVisible(False)
        self.rec_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.rec_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.rec_table.setAlternatingRowColors(True)
        rec_header = self.rec_table.horizontalHeader()
        rec_header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        rec_header.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        for col, width in ((0, 68), (1, 52), (2, 100), (3, 180), (4, 60)):
            self.rec_table.setColumnWidth(col, width)
        rec_layout.addWidget(self.rec_table, 1)
        rec_buttons = QHBoxLayout()
        rec_buttons.setSpacing(6)
        self.approve_all_btn = QPushButton("Approve All", rec_widget)
        self.reject_all_btn = QPushButton("Reject All", rec_widget)
        self.apply_btn = QPushButton("Apply Decisions", rec_widget)
        self.apply_btn.setProperty("class", "accent")
        rec_buttons.addWidget(self.approve_all_btn)
        rec_buttons.addWidget(self.reject_all_btn)
        rec_buttons.addStretch(1)
        rec_buttons.addWidget(self.apply_btn)
        rec_layout.addLayout(rec_buttons)
        self.approve_all_btn.clicked.connect(lambda: self._set_all_checks(Qt.CheckState.Checked))
        self.reject_all_btn.clicked.connect(lambda: self._set_all_checks(Qt.CheckState.Unchecked))
        self.apply_btn.clicked.connect(self._emit_decisions)
        self.tabs.addTab(rec_widget, "Recommendations")

        # ------------------------------------------------------------- Report
        report_widget = QWidget(self)
        report_layout = QVBoxLayout(report_widget)
        report_layout.setContentsMargins(6, 6, 6, 6)
        report_layout.setSpacing(6)
        report_top = QHBoxLayout()
        report_top.addWidget(QLabel("Report:", report_widget))
        self.report_combo = QComboBox(report_widget)
        self.report_combo.addItems(["Design Report", "QC Report"])
        report_top.addWidget(self.report_combo)
        report_top.addStretch(1)
        report_layout.addLayout(report_top)
        self.report_browser = QTextBrowser(report_widget)
        self.report_browser.setOpenExternalLinks(False)
        self.report_browser.setPlaceholderText("The sound design report appears here after analysis and sound design generation.")
        report_layout.addWidget(self.report_browser, 1)
        self.report_combo.currentIndexChanged.connect(lambda _index: self._show_report())
        self.tabs.addTab(report_widget, "Report")

    # -------------------------------------------------------------- scenes
    def _on_scene_clicked(self, row: int, _col: int) -> None:
        if 0 <= row < len(self._scenes):
            self.sceneSelected.emit(float(self._scenes[row].start))

    # ----------------------------------------------------- recommendations
    def _set_all_checks(self, state) -> None:
        for row in range(self.rec_table.rowCount()):
            item = self.rec_table.item(row, 0)
            if item is not None:
                item.setCheckState(state)

    def _emit_decisions(self) -> None:
        decisions: dict[str, bool] = {}
        for row, clip_id in enumerate(self._rec_ids):
            item = self.rec_table.item(row, 0)
            if item is None:
                continue
            decisions[clip_id] = item.checkState() == Qt.CheckState.Checked
        if decisions:
            self.directorApplyRequested.emit(decisions)

    # -------------------------------------------------------------- reports
    def set_reports(self, design_md: str, qc_md: str) -> None:
        self._design_md = design_md or ""
        self._qc_md = qc_md or ""
        self._show_report()

    def show_qc_tab(self) -> None:
        self.report_combo.setCurrentIndex(1)

    def show_design_tab(self) -> None:
        self.report_combo.setCurrentIndex(0)

    def _show_report(self) -> None:
        text = self._qc_md if self.report_combo.currentIndex() == 1 else self._design_md
        self.report_browser.setMarkdown(text or "")

    # --------------------------------------------------------------- refresh
    def refresh(self, project) -> None:
        self._scenes = list(project.analysis.scenes) if project.analysis is not None else []
        self.scenes_table.setRowCount(len(self._scenes))
        for row, scene in enumerate(self._scenes):
            values = [
                str(scene.index + 1), format_clock(scene.start), format_clock(scene.end),
                scene.environment, scene.emotion, scene.mood, f"{scene.importance:.0%}", scene.description,
            ]
            for col, text in enumerate(values):
                item = QTableWidgetItem(text)
                item.setToolTip(scene.description)
                if col == 0 and scene.thumbnail and Path(scene.thumbnail).is_file():
                    pixmap = QPixmap(scene.thumbnail)
                    if not pixmap.isNull():
                        item.setIcon(QIcon(pixmap.scaled(56, 32, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)))
                self.scenes_table.setItem(row, col, item)
        self.refresh_recommendations(project)

    def refresh_recommendations(self, project) -> None:
        design = project.design
        clips = [c for c in design.clips if c.role not in DIALOGUE_ROLES] if design is not None else []
        clips.sort(key=lambda c: (c.track, c.start))
        proposed = [c for c in clips if c.status == "proposed"]
        self._rec_ids = []
        self.rec_table.setRowCount(len(clips))
        for row, clip in enumerate(clips):
            check = QTableWidgetItem()
            check.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            check.setCheckState(Qt.CheckState.Checked if clip.status == "approved" else Qt.CheckState.Unchecked)
            self.rec_table.setItem(row, 0, check)
            values = [clip.track, f"{clip.start:.1f}–{clip.end:.1f}s", clip.name, f"{clip.gain_db:+.0f} dB", clip.reason]
            for col, text in enumerate(values, start=1):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                self.rec_table.setItem(row, col, item)
            self._rec_ids.append(clip.id)
        if design is None:
            self.rec_info.setText("Generate a sound design to see AI recommendations.")
        elif proposed:
            self.rec_info.setText(
                f"Director Mode: {len(proposed)} recommendation(s) awaiting your decision. "
                "Tick the sounds you want to keep and press Apply Decisions (unticked proposed clips become rejected)."
            )
        elif design.mode == "director":
            self.rec_info.setText("Director Mode: every recommendation has been decided. Press Generate Sound Design again to re-plan.")
        else:
            self.rec_info.setText("Auto Mode: all AI recommendations are approved automatically. Untick anything you dislike and press Apply Decisions to reject it.")
        self.approve_all_btn.setEnabled(bool(clips))
        self.reject_all_btn.setEnabled(bool(clips))
        self.apply_btn.setEnabled(bool(clips))
