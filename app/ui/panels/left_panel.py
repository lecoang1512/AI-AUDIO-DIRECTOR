"""Left panel: video import, analysis actions and the audio library browser."""

from __future__ import annotations

from html import escape
from pathlib import Path

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.core.util import format_clock

KINDS = [("music", "Music"), ("sfx", "SFX"), ("ambient", "Ambient")]


class LibraryTab(QWidget):
    addRequested = Signal(str, str)  # asset_id, kind
    previewRequested = Signal(str)
    importRequested = Signal(str)
    indexFolderRequested = Signal(str)
    searchChanged = Signal(str, str)

    def __init__(self, kind: str, parent=None):
        super().__init__(parent)
        self.kind = kind
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        self.search_edit = QLineEdit(self)
        self.search_edit.setPlaceholderText(f"Search {kind}  (e.g. 'forest birds', 'whoosh')")
        self.search_edit.setClearButtonEnabled(True)
        layout.addWidget(self.search_edit)

        self.list_widget = QListWidget(self)
        self.list_widget.setAlternatingRowColors(True)
        self.list_widget.setToolTip("Double-click to add the asset to the timeline at the playhead.")
        layout.addWidget(self.list_widget, 1)

        buttons = QHBoxLayout()
        buttons.setSpacing(4)
        self.import_btn = QPushButton("Import…", self)
        self.import_btn.setToolTip("Import audio files into this library category")
        self.folder_btn = QPushButton("Index folder…", self)
        self.folder_btn.setToolTip("Index every audio file in a folder (recursive)")
        self.add_btn = QPushButton("Add to timeline", self)
        self.add_btn.setProperty("class", "accent")
        self.add_btn.setToolTip("Add the selected asset at the playhead")
        self.preview_btn = QPushButton("▶", self)
        self.preview_btn.setFixedWidth(32)
        self.preview_btn.setToolTip("Preview the selected asset")
        for button in (self.import_btn, self.folder_btn, self.add_btn, self.preview_btn):
            buttons.addWidget(button)
        layout.addLayout(buttons)

        self.status = QLabel("0 asset(s)", self)
        self.status.setObjectName("Muted")
        layout.addWidget(self.status)

        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(250)
        self._debounce.timeout.connect(self._emit_search)
        self.search_edit.textChanged.connect(lambda _text: self._debounce.start())
        self.import_btn.clicked.connect(lambda: self.importRequested.emit(self.kind))
        self.folder_btn.clicked.connect(lambda: self.indexFolderRequested.emit(self.kind))
        self.add_btn.clicked.connect(self._emit_add)
        self.preview_btn.clicked.connect(self._emit_preview)
        self.list_widget.itemDoubleClicked.connect(lambda _item: self._emit_add())

    def _emit_search(self) -> None:
        self.searchChanged.emit(self.kind, self.search_edit.text().strip())

    def selected_asset_id(self) -> str | None:
        item = self.list_widget.currentItem()
        if item is None:
            return None
        data = item.data(Qt.ItemDataRole.UserRole)
        return str(data) if data else None

    def _emit_add(self) -> None:
        asset_id = self.selected_asset_id()
        if asset_id:
            self.addRequested.emit(asset_id, self.kind)

    def _emit_preview(self) -> None:
        asset_id = self.selected_asset_id()
        if asset_id:
            self.previewRequested.emit(asset_id)

    def set_assets(self, assets, note: str = "") -> None:
        self.list_widget.clear()
        for asset in assets:
            meta = f"{asset.duration:5.1f}s"
            if asset.category:
                meta += f" · {asset.category}"
            if asset.mood:
                meta += f" · {asset.mood}"
            item = QListWidgetItem(f"{asset.name}   [{meta}]")
            item.setData(Qt.ItemDataRole.UserRole, asset.id)
            tooltip = f"{asset.path}\nTags: {', '.join(asset.tags[:14]) or '–'}"
            tooltip += f"\nLicense: {asset.license or 'not recorded'} | Attribution: {asset.attribution or '–'}"
            if asset.loudness_lufs is not None:
                tooltip += f"\nLoudness: {asset.loudness_lufs} LUFS | Energy: {asset.energy:.2f}"
            item.setToolTip(tooltip)
            self.list_widget.addItem(item)
        text = f"{len(assets)} asset(s)"
        if note:
            text += f" · {note}"
        self.status.setText(text)

    def set_busy(self, busy: bool, enabled: bool = True) -> None:
        for button in (self.import_btn, self.folder_btn, self.add_btn, self.preview_btn):
            button.setEnabled(not busy and enabled)


class LeftPanel(QFrame):
    importVideoRequested = Signal()
    analyzeRequested = Signal()
    generateRequested = Signal()
    assetAddRequested = Signal(str, str)
    assetPreviewRequested = Signal(str)
    libraryImportRequested = Signal(str)
    libraryIndexRequested = Signal(str)
    librarySearchChanged = Signal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Panel")
        self.setMinimumWidth(280)
        self.setMaximumWidth(420)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        title = QLabel("PROJECT", self)
        title.setObjectName("PanelTitle")
        layout.addWidget(title)

        self.video_label = QLabel("No video imported yet.\nUse <b>Import Video</b> to begin.", self)
        self.video_label.setWordWrap(True)
        self.video_label.setObjectName("VideoInfo")
        self.video_label.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(self.video_label)

        self.import_btn = QPushButton("Import Video…", self)
        self.import_btn.setObjectName("ImportVideoButton")
        self.import_btn.setToolTip("Import a video file (Ctrl+I)")
        layout.addWidget(self.import_btn)

        self.analyze_btn = QPushButton("Analyze Video", self)
        self.analyze_btn.setProperty("class", "primary")
        self.analyze_btn.setObjectName("AnalyzeButton")
        self.analyze_btn.setToolTip("Detect scenes, analyse visuals, transcribe dialogue and emotions (F5). AI providers are optional.")
        layout.addWidget(self.analyze_btn)

        self.generate_btn = QPushButton("Generate Sound Design", self)
        self.generate_btn.setProperty("class", "accent")
        self.generate_btn.setObjectName("GenerateButton")
        self.generate_btn.setToolTip("Build music, SFX and ambience with the selected preset and mode (F6)")
        layout.addWidget(self.generate_btn)

        library_title = QLabel("AUDIO LIBRARY", self)
        library_title.setObjectName("PanelTitle")
        layout.addWidget(library_title)

        self.tabs = QTabWidget(self)
        self.tabs_map: dict[str, LibraryTab] = {}
        for kind, label in KINDS:
            tab = LibraryTab(kind, self)
            self.tabs_map[kind] = tab
            self.tabs.addTab(tab, label)
            tab.addRequested.connect(self.assetAddRequested.emit)
            tab.previewRequested.connect(self.assetPreviewRequested.emit)
            tab.importRequested.connect(self.libraryImportRequested.emit)
            tab.indexFolderRequested.connect(self.libraryIndexRequested.emit)
            tab.searchChanged.connect(self.librarySearchChanged.emit)
        layout.addWidget(self.tabs, 1)

        hint = QLabel(
            "Import your own licensed music, SFX and ambience recordings. "
            "The app never downloads audio or needs internet access for the core pipeline.",
            self,
        )
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.import_btn.clicked.connect(self.importVideoRequested.emit)
        self.analyze_btn.clicked.connect(self.analyzeRequested.emit)
        self.generate_btn.clicked.connect(self.generateRequested.emit)

    def set_video_info(self, video) -> None:
        if video is None:
            self.video_label.setText("No video imported yet.<br>Use <b>Import Video</b> to begin.")
            return
        audio = f"{video.sample_rate} Hz · {video.channels} ch" if video.has_audio else "no audio stream"
        self.video_label.setText(
            f"<b>{escape(Path(video.path).name)}</b><br>"
            f"{format_clock(video.duration)} · {video.width}×{video.height} · {video.fps:.2f} fps<br>"
            f"Video: {escape(video.video_codec or '–')} · Audio: {escape(video.audio_codec or 'none')} ({audio})"
        )

    def set_busy(self, busy: bool, has_video: bool = False, has_analysis: bool = False) -> None:
        self.import_btn.setEnabled(not busy)
        self.analyze_btn.setEnabled(not busy and has_video)
        self.generate_btn.setEnabled(not busy and has_analysis)
        for tab in self.tabs_map.values():
            tab.set_busy(busy)

    def set_library_assets(self, kind: str, assets, note: str = "") -> None:
        tab = self.tabs_map.get(kind)
        if tab is not None:
            tab.set_assets(assets, note)
