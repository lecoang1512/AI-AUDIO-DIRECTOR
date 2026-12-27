"""Start page shown before the editor: open a saved project or create a new one.

Simple by design: title, two buttons (Dự án mới / Mở dự án khác…), and the list of
saved projects (recent ones first, then every ``*.aadproj`` in the projects folder).
Double-click a project (or press Enter) to open it and enter the editor.
"""

from __future__ import annotations

import time

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.ui.theme import COLORS, font
from app.version import APP_NAME, APP_TAGLINE, __version__


class StartPage(QWidget):
    newProjectRequested = Signal()
    openProjectRequested = Signal(str)  # .aadproj path
    browseRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("StartPage")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(48, 36, 48, 30)
        outer.setSpacing(14)

        title = QLabel(APP_NAME, self)
        title.setFont(font(22, bold=True))
        title.setStyleSheet(f"color: {COLORS['accent']};")
        outer.addWidget(title)

        subtitle = QLabel(f"{APP_TAGLINE} · v{__version__}", self)
        subtitle.setObjectName("Muted")
        outer.addWidget(subtitle)

        row = QHBoxLayout()
        row.setSpacing(10)
        self.new_btn = QPushButton("＋  Dự án mới", self)
        self.new_btn.setProperty("class", "primary")
        self.new_btn.setMinimumHeight(38)
        self.new_btn.setMinimumWidth(170)
        self.new_btn.setToolTip("Tạo dự án trống rồi vào màn hình chỉnh sửa")
        self.new_btn.clicked.connect(self.newProjectRequested.emit)
        self.open_btn = QPushButton("Mở dự án khác…", self)
        self.open_btn.setMinimumHeight(38)
        self.open_btn.setToolTip("Chọn một file .aadproj bất kỳ trên máy")
        self.open_btn.clicked.connect(self.browseRequested.emit)
        row.addWidget(self.new_btn)
        row.addWidget(self.open_btn)
        row.addStretch(1)
        outer.addLayout(row)
        outer.addSpacing(6)

        heading = QLabel("DỰ ÁN ĐÃ LƯU", self)
        heading.setObjectName("PanelTitle")
        outer.addWidget(heading)

        panel = QFrame(self)
        panel.setObjectName("Panel")
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(8, 8, 8, 8)
        panel_layout.setSpacing(6)

        self.list = QListWidget(panel)
        self.list.setAlternatingRowColors(True)
        self.list.setStyleSheet("QListWidget::item { padding: 9px 8px; }")
        self.list.itemDoubleClicked.connect(self._on_activated)
        self.list.itemActivated.connect(self._on_activated)
        self.list.currentItemChanged.connect(lambda *_: self._update_open_state())
        panel_layout.addWidget(self.list, 1)

        self.empty_label = QLabel("Chưa có dự án nào được lưu. Bấm “＋ Dự án mới” để bắt đầu.", panel)
        self.empty_label.setObjectName("Muted")
        self.empty_label.setWordWrap(True)
        panel_layout.addWidget(self.empty_label)

        self.open_selected_btn = QPushButton("Mở dự án đã chọn", panel)
        self.open_selected_btn.setProperty("class", "accent")
        self.open_selected_btn.setMinimumHeight(34)
        self.open_selected_btn.setEnabled(False)
        self.open_selected_btn.clicked.connect(self._open_selected)
        panel_layout.addWidget(self.open_selected_btn, 0, Qt.AlignmentFlag.AlignRight)
        outer.addWidget(panel, 1)

        hint = QLabel(
            "Nhấp đúp một dự án (hoặc chọn rồi bấm “Mở dự án đã chọn” / Enter) để vào màn hình chỉnh sửa. "
            "Dự án đã lưu nằm trong thư mục dự án của app (~/.ai_audio_director/projects).",
            self,
        )
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        outer.addWidget(hint)
        self._paths: list[str] = []
        self._last_activated: tuple[str, float] = ("", 0.0)

    # ------------------------------------------------------------------ data
    def set_projects(self, entries: list[dict]) -> None:
        self.list.clear()
        self._paths = []
        for entry in entries or []:
            name = str(entry.get("name") or "Untitled")
            extras: list[str] = []
            if entry.get("video"):
                extras.append(f"video: {entry['video']}")
            if entry.get("modified"):
                extras.append(f"sửa lần cuối: {entry['modified']}")
            if entry.get("recent"):
                extras.append("gần đây")
            text = name + ("   —   " + " · ".join(extras) if extras else "")
            item = QListWidgetItem(text)
            path = str(entry.get("path") or "")
            item.setData(Qt.ItemDataRole.UserRole, path)
            item.setToolTip(path)
            self.list.addItem(item)
            self._paths.append(path)
        has_entries = bool(entries)
        self.list.setVisible(has_entries)
        self.empty_label.setVisible(not has_entries)
        self.open_selected_btn.setVisible(has_entries)
        if has_entries:
            self.list.setCurrentRow(0)
        self._update_open_state()

    def project_count(self) -> int:
        return len(self._paths)

    # --------------------------------------------------------------- actions
    def _update_open_state(self) -> None:
        item = self.list.currentItem()
        self.open_selected_btn.setEnabled(bool(item is not None and item.isSelected()))

    def _open_selected(self) -> None:
        item = self.list.currentItem()
        if item is None:
            return
        path = item.data(Qt.ItemDataRole.UserRole)
        if path:
            self.openProjectRequested.emit(str(path))

    def _on_activated(self, item) -> None:
        path = str(item.data(Qt.ItemDataRole.UserRole) or "")
        if not path:
            return
        now = time.monotonic()
        # itemDoubleClicked and itemActivated can both fire for one double-click
        if path == self._last_activated[0] and now - self._last_activated[1] < 0.6:
            return
        self._last_activated = (path, now)
        self.openProjectRequested.emit(path)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt override
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._open_selected()
            event.accept()
            return
        super().keyPressEvent(event)
