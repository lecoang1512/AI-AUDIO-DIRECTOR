"""Cửa sổ chính (phiên bản đơn giản) của AI Audio Director.

Luồng chính: Import Video → Analyze Video (F5) → Generate Sound Design (F6) →
Render Preview (F7) → Export Package (Ctrl+E).
Chỉnh sửa: chọn clip trong bảng/timeline → sửa thông số ở panel phải;
âm thanh gốc của video được điều khiển trong mục "Âm thanh gốc của video".
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any, Callable, Optional

from PySide6.QtCore import QEvent, QProcess, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QGuiApplication, QKeySequence
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QDialog,
    QFileDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QSplitter,
    QStackedWidget,
    QStatusBar,
    QTextEdit,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from app.audio.library import LibraryError
from app.core import updater
from app.core.config import AppConfig
from app.core.labels_vi import emotion_vi, env_vi
from app.core.models import find_clip, find_track
from app.core.project_manager import ProjectError, ProjectManager
from app.core.recent import collect_projects, remember_project
from app.core.util import format_clock, safe_filename
from app.timeline import engine as timeline_engine
from app.ui.dialogs.export_dialog import ExportDialog
from app.ui.dialogs.import_dialog import ImportMediaDialog
from app.ui.dialogs.settings_dialog import SettingsDialog
from app.ui.panels.bottom_panel import BottomPanel
from app.ui.panels.center_panel import CenterPanel
from app.ui.panels.left_panel import LeftPanel
from app.ui.panels.right_panel import RightPanel
from app.ui.start_page import StartPage
from app.ui.widgets.audio_preview import AudioPreview
from app.ui.widgets.workers import TaskWorker
from app.version import APP_NAME, PROJECT_FILE_EXTENSION, __version__

logger = logging.getLogger(__name__)

DIALOGUE_ROLES = ("dialogue", "dialogue_processed")
QC_PLACEHOLDER = "Bấm **Render Preview** (F7) hoặc **Export** để chạy kiểm tra chất lượng (QC)."
AUDIO_FILE_FILTER = "Audio files (*.wav *.mp3 *.flac *.ogg *.opus *.m4a *.aac *.aiff *.wma);;All files (*)"
VIDEO_FILE_FILTER = "Video files (*.mp4 *.mov *.mkv *.avi *.webm *.m4v *.ts *.wmv);;All files (*)"


class MainWindow(QMainWindow):
    def __init__(self, config: Optional[AppConfig] = None, parent=None):
        super().__init__(parent)
        self.config = config or AppConfig.load()
        self.config.ensure_dirs()
        self.manager = ProjectManager(self.config)
        self.audio_preview = AudioPreview(self)
        self._worker: Optional[TaskWorker] = None
        self._audio_preview_tag: tuple = ()
        self._selected_clip_id = ""
        self._playhead = 0.0
        self._qc_md_text = QC_PLACEHOLDER
        self._rewind_active = False
        self._rewind_timer = QTimer(self)
        self._rewind_timer.setInterval(180)
        self._rewind_timer.timeout.connect(self._on_rewind_tick)
        # Tự động render lại bản nghe thử (mix) sau khi thiết kế thay đổi
        self._autorender_timer = QTimer(self)
        self._autorender_timer.setSingleShot(True)
        self._autorender_timer.setInterval(350)
        self._autorender_timer.timeout.connect(self._autorender_timeout)
        # Kéo playhead trên timeline phát ra nhiều yêu cầu seek liên tiếp: gộp lại,
        # chỉ giải mã khung hình mới nhất (~70 ms/lần) để kéo mượt không bị kẹt.
        self._seek_timer = QTimer(self)
        self._seek_timer.setSingleShot(True)
        self._seek_timer.setInterval(70)
        self._seek_timer.timeout.connect(self._flush_pending_seek)
        self._pending_seek_ms: Optional[int] = None

        self.setWindowTitle(f"{APP_NAME} {__version__}")
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            self.resize(
                min(1500, max(1120, avail.width() - 30)),
                min(980, max(780, avail.height() - 50)),
            )
        else:
            self.resize(1500, 980)
        self.setMinimumSize(1120, 780)

        self._build_actions()
        self._build_menu()
        self._build_toolbar()
        self._build_layout()
        self._connect_signals()
        self._update_provider_label()
        self._refresh_all()
        self._load_library_views()
        # Theo dõi cú nhấp chuột toàn ứng dụng để trả focus khỏi ô nhập liệu
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
        # Bắt đầu ở trang chọn dự án (phải tạo mới / mở dự án mới vào màn hình chỉnh sửa)
        self._show_start_page()
        # Kiểm tra cập nhật trên GitHub sau khi cửa sổ hiện ra (không chặn khởi động)
        QTimer.singleShot(2500, self._startup_update_check)

    # ------------------------------------------------------------ UI building
    def _make_action(self, text: str, slot: Callable, shortcut: Optional[str] = None, tip: str = "") -> QAction:
        action = QAction(text, self)
        if shortcut:
            action.setShortcut(QKeySequence(shortcut))
        if tip:
            action.setStatusTip(tip)
            action.setToolTip(tip)
        action.triggered.connect(lambda _checked=False: slot())
        return action

    def _build_actions(self) -> None:
        self.act_home = self._make_action("Trang dự án", self._on_home, None, "Quay lại trang chọn / tạo dự án (Start page)")
        self.act_new = self._make_action("New Project", self._on_new, "Ctrl+N", "Start an empty project")
        self.act_open = self._make_action("Open Project…", self._on_open, "Ctrl+O", "Open a .aadproj project file")
        self.act_save = self._make_action("Save Project", self._on_save, "Ctrl+S", "Save the project")
        self.act_save_as = self._make_action("Save Project As…", self._on_save_as, "Ctrl+Shift+S")
        self.act_import = self._make_action("Import Video…", self._on_import_video, "Ctrl+I", "Import the video to design sound for")
        self.act_analyze = self._make_action("Analyze Video", self._on_analyze, "F5", "Detect scenes, visuals, dialogue and emotions")
        self.act_generate = self._make_action("Generate Sound Design", self._on_generate, "F6", "Build music, SFX, ambience and voice settings")
        self.act_render_preview = self._make_action("Render Preview", self._on_render_preview, "F7", "Render the mix, run QC and preview it with the video")
        self.act_export = self._make_action("Export Package…", self._on_export, "Ctrl+E", "Export the Premiere-ready package")
        self.act_settings = self._make_action("Settings…", self._on_settings, "Ctrl+,", "AI providers, models and paths")
        self.act_check_update = self._make_action(
            "Check for Updates…", lambda: self._on_check_updates(interactive=True), None,
            "Kiểm tra bản mới trên GitHub Releases và tự cập nhật (bản chạy từ mã nguồn)",
        )
        self.act_diagnostics = self._make_action(
            "Chẩn đoán giải mã video…", self._on_diagnostics, None,
            "Kiểm tra OpenCV / FFmpeg có giải mã được hình video không (gửi thông tin khi báo lỗi)",
        )
        self.act_about = self._make_action("About", self._on_about)
        self.act_quit = self._make_action("Quit", self.close, "Ctrl+Q")

    def _build_menu(self) -> None:
        bar = self.menuBar()
        file_menu = bar.addMenu("&File")
        file_menu.addAction(self.act_home)
        file_menu.addSeparator()
        for action in (self.act_new, self.act_open, self.act_save, self.act_save_as):
            file_menu.addAction(action)
        file_menu.addSeparator()
        file_menu.addAction(self.act_import)
        file_menu.addAction(self.act_export)
        file_menu.addSeparator()
        file_menu.addAction(self.act_quit)
        edit_menu = bar.addMenu("&Edit")
        edit_menu.addAction(self.act_settings)
        sound_menu = bar.addMenu("&Sound Design")
        sound_menu.addAction(self.act_analyze)
        sound_menu.addAction(self.act_generate)
        sound_menu.addAction(self.act_render_preview)
        help_menu = bar.addMenu("&Help")
        help_menu.addAction(self.act_check_update)
        help_menu.addAction(self.act_diagnostics)
        help_menu.addSeparator()
        help_menu.addAction(self.act_about)

    def _build_toolbar(self) -> None:
        toolbar = QToolBar("Main", self)
        toolbar.setObjectName("MainToolbar")
        toolbar.setMovable(False)
        toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.addToolBar(toolbar)
        self.toolbar = toolbar
        toolbar.addAction(self.act_home)
        toolbar.addSeparator()
        for action in (self.act_new, self.act_open, self.act_save):
            toolbar.addAction(action)
        toolbar.addSeparator()
        toolbar.addAction(self.act_import)
        toolbar.addAction(self.act_analyze)
        toolbar.addAction(self.act_generate)
        toolbar.addSeparator()
        toolbar.addAction(self.act_render_preview)
        toolbar.addAction(self.act_export)
        toolbar.addSeparator()
        toolbar.addAction(self.act_settings)

    def _build_layout(self) -> None:
        self._stack = QStackedWidget(self)
        self.setCentralWidget(self._stack)

        # Trang mở đầu: chọn dự án đã lưu hoặc tạo dự án mới rồi mới vào phần chỉnh sửa
        self.start_page = StartPage(self._stack)
        self.start_page.newProjectRequested.connect(self._on_new)
        self.start_page.openProjectRequested.connect(self.open_project_file)
        self.start_page.browseRequested.connect(self._on_open)
        self._stack.addWidget(self.start_page)

        central = QWidget(self._stack)
        self._editor_page = central
        outer = QVBoxLayout(central)
        outer.setContentsMargins(8, 8, 8, 8)

        self.splitter = QSplitter(Qt.Orientation.Horizontal, central)
        self.left = LeftPanel(self.splitter)
        self.right = RightPanel(self.splitter)
        self.middle_splitter = QSplitter(Qt.Orientation.Vertical, self.splitter)
        self.center = CenterPanel(self.middle_splitter)
        self.bottom = BottomPanel(self.middle_splitter)
        self.middle_splitter.addWidget(self.center)
        self.middle_splitter.addWidget(self.bottom)
        self.middle_splitter.setStretchFactor(0, 3)
        self.middle_splitter.setStretchFactor(1, 2)
        self.middle_splitter.setSizes([450, 410])
        self.center.setMinimumHeight(250)
        self.bottom.setMinimumHeight(370)

        self.splitter.addWidget(self.left)
        self.splitter.addWidget(self.middle_splitter)
        self.splitter.addWidget(self.right)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setStretchFactor(2, 0)
        self.splitter.setSizes([300, 880, 340])
        outer.addWidget(self.splitter)

        status = QStatusBar(self)
        self.setStatusBar(status)
        self.status_label = QLabel("Sẵn sàng — Import Video (Ctrl+I) để bắt đầu.", self)
        status.addWidget(self.status_label, 1)
        self.progress = QProgressBar(self)
        self.progress.setRange(0, 100)
        self.progress.setFixedWidth(220)
        self.progress.setVisible(False)
        status.addPermanentWidget(self.progress)
        self.provider_label = QLabel("", self)
        self.provider_label.setObjectName("Muted")
        status.addPermanentWidget(self.provider_label)
        self._stack.addWidget(central)

    def _connect_signals(self) -> None:
        # left panel
        self.left.importVideoRequested.connect(self._on_import_video)
        self.left.analyzeRequested.connect(self._on_analyze)
        self.left.generateRequested.connect(self._on_generate)
        self.left.assetAddRequested.connect(self._on_add_asset)
        self.left.assetPreviewRequested.connect(self._on_asset_preview)
        self.left.libraryImportRequested.connect(self._on_library_import)
        self.left.libraryIndexRequested.connect(self._on_library_index)
        self.left.librarySearchChanged.connect(self._on_library_search)
        # center panel
        self.center.sceneSelected.connect(self._on_scene_selected)
        self.center.preview.positionChanged.connect(self._on_video_position)
        self.center.preview.playbackStarted.connect(self._on_video_playback_started)
        # bottom panel (timeline + clip table)
        self.bottom.clipSelected.connect(self._on_clip_selected)
        self.bottom.selectionCleared.connect(self._on_selection_cleared)
        self.bottom.previewClipRequested.connect(self._on_preview_clip)
        self.bottom.seekRequested.connect(self._on_seek_requested)
        self.bottom.clipEdited.connect(self._on_clip_update_requested)
        self.bottom.trackMuteToggled.connect(self._on_track_mute_toggled)
        self.bottom.trackSoloToggled.connect(self._on_track_solo_toggled)
        # right panel
        self.right.dialogueSettingsApplyRequested.connect(self._on_dialogue_settings_apply)
        self.right.voicePreviewRequested.connect(self._on_voice_preview)
        self.right.stopAudioRequested.connect(self._on_stop_audio_preview)
        self.right.clipUpdateRequested.connect(self._on_clip_update_requested)
        self.right.previewClipRequested.connect(self._on_preview_clip)
        self.right.deleteClipRequested.connect(self._on_delete_clip)
        self.right.designSettingsApplyRequested.connect(self._on_design_settings_apply)

    # ------------------------------------------------------- keyboard / focus
    @staticmethod
    def _is_text_input(widget) -> bool:
        if widget is None:
            return False
        return isinstance(widget, (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox))

    def _is_inside_text_input(self, widget) -> bool:
        current = widget
        while current is not None:
            if self._is_text_input(current):
                return True
            current = current.parentWidget()
        return False

    @staticmethod
    def _accepts_click_focus(widget) -> bool:
        if widget is None:
            return False
        policy = widget.focusPolicy()
        return bool(policy & (Qt.FocusPolicy.ClickFocus | Qt.FocusPolicy.StrongFocus | Qt.FocusPolicy.WheelFocus))

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt override
        """Nhấp chuột ra ngoài ô nhập liệu → trả focus về vùng vừa nhấp.

        Phím tắt phát (Space/J/K/L) chỉ có tác dụng khi vùng timeline/preview
        đang được chọn: nếu con trỏ còn trong ô tìm kiếm Audio Library thì gõ
        chữ vào ô đó, còn sau khi nhấp sang timeline/preview thì phím điều
        khiển phát.
        """
        if event.type() == QEvent.Type.MouseButtonPress:
            try:
                app = QApplication.instance()
                if app is not None and app.activeWindow() is self:
                    focus = app.focusWidget()
                    if self._is_text_input(focus) and hasattr(event, "globalPosition"):
                        clicked = app.widgetAt(event.globalPosition().toPoint())
                        if clicked is not None and not self._is_inside_text_input(clicked):
                            target = clicked if self._accepts_click_focus(clicked) else self.center.preview
                            target.setFocus(Qt.FocusReason.MouseFocusReason)
            except Exception:  # noqa: BLE001 - never break clicking
                pass
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt override
        if self._handle_playback_key(event):
            event.accept()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event) -> None:  # noqa: N802 - Qt override
        if event.key() == Qt.Key.Key_J and not event.isAutoRepeat():
            self._stop_rewind()
        super().keyReleaseEvent(event)

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt override
        if event.type() == QEvent.Type.ActivationChange and not self.isActiveWindow():
            self._stop_rewind()
        super().changeEvent(event)

    def _handle_playback_key(self, event) -> bool:
        key = event.key()
        preview = self.center.preview
        if key == Qt.Key.Key_Space:
            if event.isAutoRepeat():
                return True
            preview.toggle()
            return True
        if key == Qt.Key.Key_K:
            if event.isAutoRepeat():
                return True
            if preview.duration_ms() > 0:
                preview.pause()
                self._set_status("Đã tạm dừng phát (K). Space: phát/tạm dừng · J: tua ngược · L: tốc độ 2×.")
            return True
        if key == Qt.Key.Key_L:
            if event.isAutoRepeat():
                return True
            self._toggle_preview_speed()
            return True
        if key == Qt.Key.Key_J:
            if event.isAutoRepeat():
                return True
            self._start_rewind()
            return True
        return False

    def _toggle_preview_speed(self) -> None:
        preview = self.center.preview
        if preview.duration_ms() <= 0:
            return
        if preview.speed() >= 1.99:
            preview.set_speed(1.0)
            self._set_status("Tốc độ phát: 1× (bình thường).")
            return
        preview.set_speed(2.0)
        if not preview.is_playing():
            preview.play()
        self._set_status("Tốc độ phát: 2× (bấm L lần nữa để về 1×).")

    def _seek_preview_relative(self, delta_seconds: float) -> None:
        preview = self.center.preview
        if preview.duration_ms() <= 0:
            return
        target = max(0.0, (preview.position_ms() + delta_seconds * 1000.0) / 1000.0)
        self._on_seek_requested(target)

    def _start_rewind(self) -> None:
        preview = self.center.preview
        if preview.duration_ms() <= 0:
            return
        if not self._rewind_active:
            self._rewind_active = True
            self._seek_preview_relative(-5.0)
            self._rewind_timer.start()
            self._set_status("Đang tua ngược (giữ J để tua liên tục, thả ra để dừng)…")

    def _on_rewind_tick(self) -> None:
        if not self._rewind_active:
            self._rewind_timer.stop()
            return
        if self.center.preview.position_ms() <= 0:
            return
        self._seek_preview_relative(-2.0)

    def _stop_rewind(self) -> None:
        if self._rewind_active:
            self._rewind_active = False
            self._rewind_timer.stop()
            self._set_status(f"Playhead: {format_clock(self._playhead)}.")

    # ------------------------------------------------------------- small UI
    def _update_provider_label(self) -> None:
        parts = []
        for label, provider in (("Vision", self.config.vision), ("LLM", self.config.llm), ("STT", self.config.stt)):
            parts.append(f"{label}: {'configured' if provider.is_available() else 'off'}")
        self.provider_label.setText("  ·  ".join(parts))

    def _update_title(self) -> None:
        project = self.manager.project
        dirty = " *" if self.manager.dirty else ""
        self.setWindowTitle(f"{APP_NAME} {__version__} — {project.name}{dirty}")

    def _update_action_states(self) -> None:
        project = self.manager.project
        busy = self._worker is not None
        has_video = project.video is not None and bool(project.video.path)
        has_analysis = project.analysis is not None and bool(project.analysis.scenes)
        has_design = project.design is not None
        has_approved = has_design and any(c.enabled and c.status == "approved" for c in project.design.clips)
        for action in (self.act_new, self.act_open, self.act_import, self.act_settings):
            action.setEnabled(not busy)
        self.act_save.setEnabled(not busy)
        self.act_save_as.setEnabled(not busy)
        self.act_analyze.setEnabled(not busy and has_video)
        self.act_generate.setEnabled(not busy and has_analysis)
        self.act_render_preview.setEnabled(not busy and has_design and has_approved)
        self.act_export.setEnabled(not busy and has_design and has_approved)
        self.left.set_busy(busy, has_video, has_analysis)
        self.bottom.set_busy(busy)
        self.right.set_busy(busy)
        self.right.set_has_audio(bool(project.video is not None and project.video.has_audio))

    def _set_status(self, text: str) -> None:
        self.status_label.setText(text)

    def _invalidate_preview(self) -> None:
        self._qc_md_text = QC_PLACEHOLDER
        self.bottom.clear_waveform()

    def _cancel_pending_seek(self) -> None:
        self._pending_seek_ms = None
        if hasattr(self, "_seek_timer"):
            self._seek_timer.stop()

    def _load_original_video(self) -> None:
        self._cancel_pending_seek()
        video = self.manager.project.video
        if video is not None and Path(video.path).is_file():
            audio = self.manager.preview_source_audio() if video.has_audio else None
            self.center.preview.load(
                video.path,
                audio_path=audio,
                label=f"Original video · {Path(video.path).name}",
                duration_ms=int(round(float(video.duration or 0.0) * 1000)),
            )
        else:
            self.center.preview.clear()

    def _load_video_pending_mix(self) -> None:
        """Hiện khung hình video không tiếng trong lúc bản mix đang được render.

        Sau Generate / khi mở lại dự án đã có thiết kế, preview không phát âm
        thanh gốc của video nữa: chờ render xong bản mix thì nút Play phát đúng
        WAV bản mix (tôn trọng M/S).
        """
        self._cancel_pending_seek()
        video = self.manager.project.video
        if video is not None and Path(video.path).is_file():
            self.center.preview.load(
                video.path,
                audio_path=None,
                label="Đang render bản mix — nút Play sẽ phát bản mix khi xong",
                duration_ms=int(round(float(video.duration or 0.0) * 1000)),
            )
        else:
            self.center.preview.clear()

    @staticmethod
    def _has_approved_clips(design) -> bool:
        return design is not None and any(c.enabled and c.status == "approved" for c in design.clips)

    # ---------------------------------------------------------------- refresh
    def _refresh_after_design_change(self) -> None:
        project = self.manager.project
        design = project.design
        duration = project.video.duration if project.video is not None else 0.0
        self.bottom.set_design(design, duration)
        if design is not None and self._selected_clip_id:
            clip = find_clip(design, self._selected_clip_id)
            if clip is None:
                self._selected_clip_id = ""
                self.right.set_clip(None)
            else:
                self.right.set_clip(clip)
                self.bottom.select_clip(self._selected_clip_id)
        else:
            if design is None:
                self._selected_clip_id = ""
            self.bottom.select_clip(self._selected_clip_id)
            if not self._selected_clip_id:
                self.right.set_clip(None)
        self.right.set_design(design)
        self.center.refresh(project)
        self._refresh_reports()
        self._update_title()
        self._update_action_states()

    def _refresh_reports(self) -> None:
        project = self.manager.project
        if project.design is not None:
            design_md = self.manager.build_report(render=None, qc=None)
        else:
            design_md = self._empty_report_text(project)
        self.center.set_reports(design_md, self._qc_md_text)

    @staticmethod
    def _empty_report_text(project) -> str:
        lines = [f"# Báo cáo thiết kế âm thanh — {project.name}", ""]
        analysis = project.analysis
        if analysis is not None:
            lines += ["## Phân tích video", "", analysis.summary or "", ""]
            if analysis.emotional_arc:
                lines += [f"**Cung bậc cảm xúc:** {analysis.emotional_arc}", ""]
            lines += ["| # | Bắt đầu | Kết thúc | Bối cảnh | Cảm xúc | Mô tả |", "|---|---|---|---|---|---|"]
            for scene in analysis.scenes:
                lines.append(
                    f"| {scene.index + 1} | {scene.start:.2f}s | {scene.end:.2f}s | {env_vi(scene.environment)} | "
                    f"{emotion_vi(scene.emotion)} | {scene.description[:180]} |"
                )
            lines += ["", "*Bấm Generate Sound Design (F6) để tạo kế hoạch âm thanh và báo cáo đầy đủ.*"]
        else:
            lines += ["Chưa có phân tích. Hãy làm theo thứ tự: **Import Video → Analyze Video (F5) → Generate Sound Design (F6)**."]
        return "\n".join(lines)

    def _refresh_all(self) -> None:
        project = self.manager.project
        self.left.set_video_info(project.video)
        self._refresh_after_design_change()

    # ---------------------------------------------------------------- tasks
    def _run_task(self, label: str, fn: Callable, on_success: Callable[[Any], None]) -> None:
        if self._worker is not None:
            return
        self._set_status(label)
        self.progress.setValue(0)
        self.progress.setVisible(True)
        worker = TaskWorker(fn, self)
        self._worker = worker
        worker.progressed.connect(self._on_task_progress)
        worker.succeeded.connect(lambda result, cb=on_success: self._finish_task(result, cb))
        worker.failed.connect(self._fail_task)
        worker.finished.connect(worker.deleteLater)
        self._update_action_states()
        worker.start()

    def _on_task_progress(self, pct: int, msg: str) -> None:
        self.progress.setValue(max(0, min(100, int(pct))))
        self._set_status(msg)

    def _finish_task(self, result: Any, on_success: Callable[[Any], None]) -> None:
        self._worker = None
        self.progress.setVisible(False)
        try:
            on_success(result)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Post-task handler failed")
            QMessageBox.critical(self, f"{APP_NAME} — Error", f"{type(exc).__name__}: {exc}")
        self._update_action_states()

    def _fail_task(self, message: str) -> None:
        self._worker = None
        self.progress.setVisible(False)
        self._set_status("Tác vụ thất bại")
        self._update_action_states()
        QMessageBox.critical(self, f"{APP_NAME} — Error", str(message)[:3000])

    # ----------------------------------------------------------- file actions
    def _confirm_discard(self) -> bool:
        if not self.manager.dirty:
            return True
        box = QMessageBox(self)
        box.setWindowTitle("Unsaved changes")
        box.setText("The current project has unsaved changes. Save before continuing?")
        box.setStandardButtons(
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel
        )
        box.setDefaultButton(QMessageBox.StandardButton.Save)
        choice = box.exec()
        if choice == QMessageBox.StandardButton.Save:
            return bool(self._on_save())
        return choice == QMessageBox.StandardButton.Discard

    # ------------------------------------------------------------ start page
    def _remember_project(self, path: str | Path) -> None:
        """Ghi nhớ dự án vừa lưu/mở để hiện ở trang mở đầu (recent projects)."""
        try:
            self.config.recent_projects = remember_project(getattr(self.config, "recent_projects", []), path)
            self.config.save_local()
        except Exception:  # noqa: BLE001 - never fail a save because of the recent list
            logger.debug("Could not update recent projects", exc_info=True)

    def _show_start_page(self) -> None:
        try:
            self.center.preview.stop()
            self.audio_preview.stop()
            self._audio_preview_tag = ()
        except Exception:  # noqa: BLE001
            pass
        entries = collect_projects(
            getattr(self.config, "recent_projects", []),
            self.config.projects_dir,
            PROJECT_FILE_EXTENSION,
        )
        self.start_page.set_projects(entries)
        self._stack.setCurrentWidget(self.start_page)
        if hasattr(self, "toolbar"):
            self.toolbar.setVisible(False)
        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self._set_status("Chọn một dự án đã lưu hoặc bấm “Dự án mới” để bắt đầu.")

    def _enter_editor(self) -> None:
        self._stack.setCurrentWidget(self._editor_page)
        if hasattr(self, "toolbar"):
            self.toolbar.setVisible(True)

    def _on_home(self) -> None:
        if not self._confirm_discard():
            return
        self._show_start_page()

    def _on_new(self) -> None:
        if not self._confirm_discard():
            return
        self.manager.new_project()
        self._selected_clip_id = ""
        self._playhead = 0.0
        self._invalidate_preview()
        self.center.preview.clear()
        self.bottom.set_playhead(0.0)
        self._refresh_all()
        self._enter_editor()
        self._set_status("Đã tạo project mới. Bấm Import Video (Ctrl+I) để bắt đầu.")

    def _on_open(self) -> None:
        if not self._confirm_discard():
            return
        start_dir = str(self.manager.file_path.parent) if self.manager.file_path else str(self.config.projects_dir)
        path, _ = QFileDialog.getOpenFileName(self, "Open Project", start_dir, f"AI Audio Director Project (*.{PROJECT_FILE_EXTENSION});;All files (*)")
        if path:
            self.open_project_file(path)

    def open_project_file(self, path: str | Path) -> None:
        try:
            self.manager.open_project(path)
        except ProjectError as exc:
            QMessageBox.critical(self, APP_NAME, str(exc))
            return
        self._selected_clip_id = ""
        self._playhead = 0.0
        self._invalidate_preview()
        has_design = self._has_approved_clips(self.manager.project.design)
        if has_design:
            self._load_video_pending_mix()
        else:
            self._load_original_video()
        self.bottom.set_playhead(0.0)
        self._refresh_all()
        self._enter_editor()
        self._remember_project(path)
        if has_design:
            self._set_status(f"Đã mở project: {Path(path).name} — đang render bản mix để nghe thử…")
            self._schedule_preview_render()
        else:
            self._set_status(f"Đã mở project: {Path(path).name}")

    def _on_save(self) -> bool:
        if self.manager.file_path is None:
            return self._on_save_as()
        try:
            path = self.manager.save_project()
        except ProjectError as exc:
            QMessageBox.warning(self, APP_NAME, str(exc))
            return False
        self._update_title()
        self._remember_project(path)
        self._set_status(f"Đã lưu project: {path}")
        return True

    def _on_save_as(self) -> bool:
        default = self.manager.file_path or (
            Path(self.config.projects_dir) / f"{safe_filename(self.manager.project.name, 'project')}.{PROJECT_FILE_EXTENSION}"
        )
        path, _ = QFileDialog.getSaveFileName(self, "Save Project As", str(default), f"AI Audio Director Project (*.{PROJECT_FILE_EXTENSION})")
        if not path:
            return False
        try:
            saved = self.manager.save_project(path)
        except (ProjectError, OSError) as exc:
            QMessageBox.warning(self, APP_NAME, str(exc))
            return False
        self._update_title()
        self._remember_project(saved)
        self._set_status(f"Đã lưu project: {saved}")
        return True

    # ------------------------------------------------------------ video/analyze
    def _on_import_video(self) -> None:
        project = self.manager.project
        if (project.analysis is not None or project.design is not None) and self.manager.dirty and not self._confirm_discard():
            return
        start_dir = str(Path(project.video.path).parent) if project.video is not None else ""
        path, _ = QFileDialog.getOpenFileName(self, "Import Video", start_dir, VIDEO_FILE_FILTER)
        if path:
            self._import_video_path(path)

    def _import_video_path(self, path: str) -> None:
        try:
            info = self.manager.import_video(path)
        except ProjectError as exc:
            QMessageBox.warning(self, "Import Video", str(exc))
            return
        self._selected_clip_id = ""
        self._playhead = 0.0
        self._invalidate_preview()
        self._load_original_video()
        self.bottom.set_playhead(0.0)
        self._refresh_all()
        self._set_status(
            f"Đã nhập {Path(path).name}: {format_clock(info.duration)} · {info.width}×{info.height} @ {info.fps:.2f} fps · "
            f"âm thanh: {'có' if info.has_audio else 'không'}. Bước tiếp theo: Analyze Video (F5)."
        )

    def _on_analyze(self) -> None:
        if self.manager.project.video is None:
            QMessageBox.information(self, APP_NAME, "Hãy Import Video trước.")
            return
        self._run_task("Đang phân tích video…", lambda cb: self.manager.analyze_video(use_ai=True, progress=cb), self._on_analyzed)

    def _on_analyzed(self, result) -> None:
        info = result.provider_info or {}
        mode = "AI" if info.get("mode") == "ai" else "heuristic cục bộ (offline)"
        self._invalidate_preview()
        self._load_original_video()
        self._refresh_all()
        self.center.tabs.setCurrentIndex(0)
        self._set_status(
            f"Phân tích xong: {len(result.scenes)} cảnh · {len(result.transcript)} đoạn lời thoại · chế độ: {mode}. "
            "Bước tiếp theo: Generate Sound Design (F6)."
        )

    # ----------------------------------------------------------------- design
    def _on_generate(self) -> None:
        project = self.manager.project
        if project.analysis is None or not project.analysis.scenes:
            QMessageBox.information(self, APP_NAME, "Hãy bấm Analyze Video (F5) trước khi Generate Sound Design.")
            return
        preset_id = self.right.current_preset_id()
        self._run_task(
            f"Đang tạo thiết kế âm thanh (preset {preset_id})…",
            lambda cb: self.manager.generate_design(preset_id, "auto", 0, cb),
            self._on_design_generated,
        )

    def _on_design_generated(self, design) -> None:
        self._selected_clip_id = ""
        self._invalidate_preview()
        self._load_video_pending_mix()
        self._refresh_all()
        self.center.tabs.setCurrentIndex(1)
        stats = design.stats or {}
        self._set_status(
            f"Đã tạo thiết kế âm thanh: {len(design.clips)} clip "
            f"({stats.get('music_clips', 0)} nhạc, {stats.get('sfx_clips', 0)} hiệu ứng, {stats.get('ambient_clips', 0)} môi trường). "
            "Đang render bản nghe thử (mix) — nút Play sẽ phát bản mix có đủ nhạc/SFX/môi trường/giọng."
        )
        # Tự render bản mix để nghe được ngay thiết kế vừa tạo (không phải âm thanh gốc)
        self._schedule_preview_render()

    def _on_dialogue_settings_apply(self, changes: dict) -> None:
        if self.manager.project.design is None:
            QMessageBox.information(self, APP_NAME, "Hãy Generate Sound Design trước.")
            return
        try:
            self.manager.update_design_settings(changes)
        except ProjectError as exc:
            QMessageBox.warning(self, APP_NAME, str(exc))
            return
        self.manager.dirty = True
        self._invalidate_preview()
        self._refresh_after_design_change()
        design = self.manager.project.design
        stats = design.stats or {}
        if not stats.get("dialogue_enabled", True):
            self._set_status("Đã TẮT âm thanh gốc của video — bản mix chỉ còn nhạc/hiệu ứng/môi trường. Đang render lại bản nghe thử…")
        elif design.voice.enabled:
            self._set_status(
                f"Âm thanh gốc: BẬT + tăng cường giọng bằng AI (âm lượng {stats.get('dialogue_gain_db', 0.0):+.1f} dB) — "
                "dòng A1 tắt, A2 (giọng đã xử lý) được dùng trong bản mix. Đang render lại bản nghe thử…"
            )
        else:
            self._set_status(
                f"Âm thanh gốc: BẬT giọng gốc chưa xử lý (âm lượng {stats.get('dialogue_gain_db', 0.0):+.1f} dB) — "
                "dòng A1 được dùng trong bản mix, A2 tắt. Đang render lại bản nghe thử…"
            )
        self._schedule_preview_render()

    def _on_design_settings_apply(self, changes: dict) -> None:
        if self.manager.project.design is None:
            QMessageBox.information(self, APP_NAME, "Hãy Generate Sound Design trước.")
            return
        try:
            self.manager.update_design_settings(changes)
        except ProjectError as exc:
            QMessageBox.warning(self, APP_NAME, str(exc))
            return
        self.manager.dirty = True
        self._invalidate_preview()
        self._refresh_after_design_change()
        self._set_status("Đã áp dụng cài đặt. Nếu vừa đổi Preset, bấm Generate Sound Design (F6) để tạo lại các clip theo preset mới. Đang render lại bản nghe thử…")
        self._schedule_preview_render()

    # ---------------------------------------------------------- clip actions
    def _on_clip_selected(self, clip_id: str) -> None:
        clip = find_clip(self.manager.project.design, clip_id)
        if clip is None:
            return
        self._selected_clip_id = clip_id
        self.bottom.select_clip(clip_id)
        self.right.set_clip(clip)

    def _on_selection_cleared(self) -> None:
        self._selected_clip_id = ""
        self.bottom.select_clip("")
        self.right.set_clip(None)

    def _on_clip_update_requested(self, clip_id: str, changes: dict) -> None:
        project = self.manager.project
        if project.design is None:
            return
        duration = project.video.duration if project.video is not None else 0.0
        updated = timeline_engine.apply_clip_changes(project.design, clip_id, changes, duration)
        if updated is None:
            QMessageBox.warning(self, APP_NAME, "Clip không còn tồn tại.")
            return
        self.manager.dirty = True
        self._selected_clip_id = clip_id
        self._invalidate_preview()
        self._refresh_after_design_change()
        clip = find_clip(self.manager.project.design, clip_id)
        if clip is not None:
            self.right.set_clip(clip)
        self._set_status(f"Đã cập nhật clip '{updated.name}'. Đang render lại bản nghe thử…")
        self._schedule_preview_render()

    def _on_delete_clip(self, clip_id: str) -> None:
        project = self.manager.project
        if project.design is None:
            return
        if not timeline_engine.remove_clip(project.design, clip_id):
            QMessageBox.warning(self, APP_NAME, "Clip không còn tồn tại.")
            return
        self.manager.dirty = True
        self._selected_clip_id = ""
        self._invalidate_preview()
        self._refresh_after_design_change()
        self._set_status("Đã xoá clip. Bấm Generate Sound Design (F6) nếu muốn AI tạo lại. Đang render lại bản nghe thử…")
        self._schedule_preview_render()

    def _on_preview_clip(self, clip_id: str) -> None:
        if self.manager.project.design is None:
            return
        tag = ("clip", clip_id)
        if self._stop_if_same_preview_playing(tag):
            return
        self._audio_preview_tag = tag
        self.center.preview.pause()
        self._run_task("Đang render clip để nghe thử…", lambda cb: self.manager.preview_clip_audio(clip_id), self._on_clip_preview_ready)

    def _on_clip_preview_ready(self, info: dict) -> None:
        if self._audio_preview_tag[:1] != ("clip",):
            return
        self.audio_preview.play(info["path"])
        loud = (info.get("loudness") or {}).get("integrated_lufs")
        self._set_status(
            f"Đang phát thử clip ({info.get('duration', 0):.2f} giây, {loud} LUFS) — "
            "bấm đúp lại dòng hoặc '■ Dừng phát' để dừng."
        )

    # ------------------------------------------------- audio preview control
    def _stop_if_same_preview_playing(self, tag: tuple) -> bool:
        """Bấm lại đúng nút đang phát → dừng phát. Trả về True nếu đã dừng."""
        if tag and self._audio_preview_tag == tag and self.audio_preview.is_playing():
            self.audio_preview.stop()
            self._audio_preview_tag = ()
            self._set_status("Đã dừng phát thử.")
            return True
        return False

    def _on_stop_audio_preview(self) -> None:
        self.audio_preview.stop()
        self._audio_preview_tag = ()
        self._set_status("Đã dừng phát thử.")

    def _on_video_playback_started(self) -> None:
        if self.audio_preview.is_playing() or self._audio_preview_tag:
            self.audio_preview.stop()
            self._audio_preview_tag = ()

    # ---------------------------------------------------- track mute / solo
    def _on_track_mute_toggled(self, track_id: str) -> None:
        """Nút M trên timeline: tắt/bật một dòng A1–A6 trong bản mix.

        Riêng A1 (giọng gốc) và A2 (giọng đã xử lý) là hai phiên bản của cùng một
        nguồn tiếng video: bấm M ở một trong hai dòng = tắt/bật **tiếng gốc của
        video** (cả A1 + A2 cùng tắt hoặc bật lại theo cài đặt tăng cường giọng).
        Nhờ vậy bấm M ở A1 khi A1 đang tắt sẵn (vì A2 đang phát) sẽ không vô tình
        bật lại giọng gốc chưa xử lý.
        """
        design = self.manager.project.design
        track = find_track(design, track_id)
        if track is None:
            return
        if track_id in ("A1", "A2") and self._toggle_dialogue_voice_mute(design):
            return
        track.muted = not track.muted
        self.manager.dirty = True
        self._refresh_after_design_change()
        state = "TẮT" if track.muted else "BẬT"
        hint = " — bản mix giờ chỉ còn các dòng đang bật." if track.muted else "."
        self._set_status(f"Dòng {track_id} ({track_vi(track_id)}): {state}{hint} Đang render lại bản nghe thử…")
        self._schedule_preview_render()

    def _toggle_dialogue_voice_mute(self, design) -> bool:
        """Tắt/bật tiếng gốc của video (A1 + A2) như một nhóm. Trả về True nếu đã xử lý."""
        a1 = find_track(design, "A1")
        a2 = find_track(design, "A2")
        if a1 is None or a2 is None:
            return False
        both_muted = bool(a1.muted) and bool(a2.muted)
        turn_on = both_muted
        try:
            self.manager.update_design_settings({"dialogue_enabled": turn_on})
        except ProjectError as exc:
            QMessageBox.warning(self, APP_NAME, str(exc))
            return True
        self.manager.dirty = True
        self._refresh_after_design_change()
        if turn_on:
            active = "A2 (giọng đã xử lý)" if design.voice.enabled else "A1 (giọng gốc)"
            self._set_status(
                f"Đã BẬT tiếng gốc của video — dòng {active} đang phát. "
                "Bấm M ở A1 hoặc A2 lần nữa để tắt hẳn tiếng gốc. Đang render lại bản nghe thử…"
            )
        else:
            self._set_status(
                "Đã TẮT tiếng gốc của video (cả A1 và A2) — bản mix chỉ còn nhạc A3, hiệu ứng A4, "
                "môi trường A5, lớp điện ảnh A6. Bấm M ở A1/A2 lần nữa để bật lại. Đang render lại bản nghe thử…"
            )
        self._schedule_preview_render()
        return True

    def _on_track_solo_toggled(self, track_id: str) -> None:
        """Nút S trên timeline: chỉ nghe riêng dòng này (bỏ S để nghe lại toàn bộ)."""
        design = self.manager.project.design
        track = find_track(design, track_id)
        if track is None:
            return
        track.solo = not track.solo
        self.manager.dirty = True
        self._refresh_after_design_change()
        if track.solo:
            self._set_status(f"Nghe riêng dòng {track_id} ({track_vi(track_id)}) — bản mix chỉ còn dòng này. Bấm S lần nữa để nghe lại tất cả.")
        else:
            self._set_status(f"Bỏ nghe riêng dòng {track_id} ({track_vi(track_id)}) — bản mix trở lại bình thường.")
        self._schedule_preview_render()

    # ---------------------------------------------------------------- preview
    def _schedule_preview_render(self) -> None:
        """Hẹn render lại bản mix (nghe thử) sau khi thiết kế thay đổi.

        Nhờ vậy nút Play trên preview luôn phát bản mix mới nhất (có nhạc/SFX/
        môi trường/giọng đã xử lý) thay vì âm thanh gốc của video.
        """
        design = self.manager.project.design
        if design is None or self.manager.project.video is None:
            return
        if not any(c.enabled and c.status == "approved" for c in design.clips):
            return
        self._autorender_timer.start()

    def _autorender_timeout(self) -> None:
        if self._worker is not None:
            # đang có tác vụ khác → thử lại sau ít giây
            self._autorender_timer.start()
            return
        self._on_render_preview(auto=True)

    def _on_render_preview(self, auto: bool = False) -> None:
        design = self.manager.project.design
        if design is None:
            if not auto:
                QMessageBox.information(self, APP_NAME, "Hãy Generate Sound Design trước.")
            return
        if self._worker is not None:
            return
        if not any(c.enabled and c.status == "approved" for c in design.clips):
            if not auto:
                QMessageBox.information(self, APP_NAME, "Chưa có clip nào được duyệt trong thiết kế.")
            return
        self.audio_preview.stop()
        self._audio_preview_tag = ()
        label = "Đang render lại bản nghe thử (mix)…" if auto else "Đang render bản mix để nghe thử…"
        self._run_task(
            label,
            # Auto preview chỉ cần WAV + QC (player phát WAV + khung hình OpenCV);
            # bỏ bước mux MP4 để mỗi lần chỉnh sửa nghe lại nhanh hơn nhiều.
            lambda cb, with_mux=not auto: self.manager.render_preview_video(progress=cb, mux=with_mux),
            lambda result, is_auto=auto: self._on_preview_rendered(result, auto=is_auto),
        )

    def _on_preview_rendered(self, info: dict, auto: bool = False) -> None:
        loud = info.get("loudness") or {}
        qc = info.get("qc")
        self._qc_md_text = info.get("qc_markdown") or QC_PLACEHOLDER
        resume_ms = int(round(max(0.0, self._playhead) * 1000.0)) if auto else 0
        self._playhead = resume_ms / 1000.0
        self.bottom.set_playhead(self._playhead)
        self.bottom.set_waveform(
            info.get("peaks"), float(info.get("duration", 0.0)),
            label=f"Bản mix cuối (preview) · {loud.get('integrated_lufs')} LUFS · đỉnh {loud.get('true_peak_db')} dBTP · QC: {qc.status if qc else 'n/a'}",
        )
        video = self.manager.project.video
        video_path = info.get("video_path") or (video.path if video is not None else info["path"])
        audio_only = bool(info.get("audio_only"))
        audio_path = info.get("audio_path") or (info["path"] if audio_only else None)
        label = "Mix preview (audio only)" if audio_only else "Sound design preview"
        self._cancel_pending_seek()
        swapped = False
        if auto and not audio_only:
            # Chỉ đổi WAV bản mix, giữ nguyên khung hình/reader đang mở → không
            # "load lại" video, không nháy hình khi nghe lại sau mỗi lần chỉnh sửa.
            swapped = self.center.preview.swap_audio(audio_path, label=label, start_ms=resume_ms, autoplay=True)
        if not swapped:
            self.center.preview.load(
                video_path,
                audio_path=audio_path,
                label=label,
                autoplay=True,
                duration_ms=int(round(float(info.get("duration", 0.0)) * 1000)),
                audio_only=audio_only,
                start_ms=resume_ms,
            )
        self._refresh_reports()
        if not auto:
            self.center.tabs.setCurrentIndex(2)
            self.center.show_qc_report()
        self._set_status(
            f"Xong bản xem trước — {loud.get('integrated_lufs')} LUFS · true peak {loud.get('true_peak_db')} dBTP · QC: {qc.status if qc else 'n/a'}. "
            + ("Bản mix đã cập nhật theo thay đổi (phát lại từ vị trí playhead)." if auto else "Xem chi tiết ở thẻ Báo cáo → Báo cáo QC.")
        )

    def _on_voice_preview(self, processed: bool) -> None:
        video = self.manager.project.video
        if video is None or not video.has_audio:
            self._set_status("Video không có âm thanh để nghe thử.")
            return
        tag = ("voice", processed)
        if self._stop_if_same_preview_playing(tag):
            return
        self._audio_preview_tag = tag
        self.center.preview.pause()
        # Nghe thử giọng bắt đầu từ vị trí playhead hiện tại trên timeline
        start = max(0.0, float(self._playhead or 0.0))
        self._run_task(
            f"Đang chuẩn bị nghe thử giọng nói (từ {format_clock(start)}, 30 giây)…",
            lambda cb: self.manager.preview_voice_audio(processed, max_seconds=30.0, start_seconds=start),
            self._on_voice_preview_ready,
        )

    def _on_voice_preview_ready(self, info: dict) -> None:
        if self._audio_preview_tag[:1] != ("voice",):
            return
        self.audio_preview.play(info["path"])
        loud = (info.get("loudness") or {}).get("integrated_lufs")
        report = info.get("report") or {}
        start = float(info.get("start_seconds") or 0.0)
        processed = bool(info.get("processed"))
        detail = ""
        lines: list[str] = []
        if processed and report.get("enabled"):
            detail = (
                f" · {report.get('loudness_before_lufs')} → {report.get('loudness_after_lufs')} LUFS"
                f" · nền ồn {report.get('noise_floor_before_db')} → {report.get('noise_floor_after_db')} dBFS"
            )
            hum = report.get("hum_detected_hz")
            gain = report.get("gain_applied_db")
            lines.append(
                f"Giọng đã xử lý: {report.get('loudness_before_lufs')} → {report.get('loudness_after_lufs')} LUFS "
                f"({gain:+.1f} dB) · nền ồn {report.get('noise_floor_before_db')} → {report.get('noise_floor_after_db')} dBFS · "
                + (f"đã lọc ù {hum} Hz · " if hum else "không phát hiện ù điện · ")
                + "khử ồn, EQ hiện diện, nén, chuẩn hoá."
            )
        else:
            lines.append(f"Giọng gốc chưa xử lý: {loud} LUFS.")
        if info.get("used_in_mix"):
            lines.append(
                "Bản mix hiện tại ĐANG dùng dòng A2 (giọng đã xử lý)." if processed
                else "Bản mix hiện tại ĐANG dùng dòng A1 (giọng gốc)."
            )
        elif processed:
            if not info.get("voice_enabled", True):
                lines.append("Ô 'Tăng cường giọng nói bằng AI' đang TẮT → bản mix dùng A1 (giọng gốc); bật ô rồi bấm 'Áp dụng âm thanh gốc' để dùng A2.")
            elif not info.get("dialogue_enabled", True):
                lines.append("Ô 'Dùng tiếng gốc của video' đang TẮT → bản mix không có giọng nói.")
        else:
            lines.append("Bản mix hiện tại đang dùng A2 (giọng đã xử lý) — nghe giọng gốc chỉ để so sánh.")
        self.right.set_voice_preview_info(" ".join(lines))
        self._set_status(
            f"Đang phát thử giọng: {info.get('label')} từ {format_clock(start)} ({loud} LUFS){detail} — "
            "bấm lại nút hoặc '■ Dừng phát' để dừng."
        )

    # ----------------------------------------------------------------- export
    def _on_export(self) -> None:
        if self.manager.project.design is None:
            QMessageBox.information(self, APP_NAME, "Hãy Generate Sound Design trước.")
            return
        default_dir = str(self.manager.file_path.parent / "exports") if self.manager.file_path else str(self.config.projects_dir)
        video = self.manager.project.video
        dialog = ExportDialog(
            default_dir, self,
            duration_seconds=float(video.duration or 0.0) if video is not None else 0.0,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        out_dir = dialog.selected_dir()
        if not out_dir:
            QMessageBox.warning(self, APP_NAME, "Hãy chọn thư mục xuất file.")
            return
        options = dialog.options()
        self._run_task(
            "Đang render và xuất gói xuất bản…",
            lambda cb: self.manager.export_package(out_dir, options, progress=cb),
            self._on_exported,
        )

    def _on_exported(self, manifest) -> None:
        if self.manager.last_qc is not None:
            self._qc_md_text = self.manager.build_qc_markdown(self.manager.last_qc)
        self._refresh_reports()
        qc_status = (manifest.qc or {}).get("status", "not run")
        package_dir = manifest.package_dir
        video_info = (manifest.counts or {}).get("final_video") or {}
        video_line = ""
        if video_info:
            size_mb = float(video_info.get("size_bytes") or 0) / (1024 * 1024)
            video_line = (
                f"\nVideo hoàn chỉnh: Final_Video/ · {video_info.get('resolution', '')} · "
                f"{video_info.get('bitrate_mbps', '')} Mbps · {size_mb:.1f} MB"
            )
        box = QMessageBox(self)
        box.setWindowTitle("Export complete")
        box.setIcon(QMessageBox.Icon.Information)
        box.setText(
            f"Đã xuất gói Premiere-ready:\n{package_dir}\n\n"
            f"Số file: {len(manifest.files)} · QC: {qc_status}"
            + video_line
            + (f"\nFile zip: {manifest.zip_path}" if manifest.zip_path else "")
        )
        open_btn = box.addButton("Open Folder", QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Close)
        box.exec()
        if box.clickedButton() is open_btn:
            QDesktopServices.openUrl(QUrl.fromLocalFile(package_dir))
        self._update_title()
        self._update_action_states()
        self._set_status(f"Xuất xong: {package_dir} · QC: {qc_status}")

    # ------------------------------------------------------------ timeline/seek
    def _on_video_position(self, ms: int) -> None:
        t = max(0.0, ms / 1000.0)
        video = self.manager.project.video
        if video is not None:
            t = min(t, float(video.duration or t))
        self._playhead = t
        self.bottom.set_playhead(t)

    def _on_seek_requested(self, t: float) -> None:
        video = self.manager.project.video
        duration = float(video.duration) if video is not None else 0.0
        t = max(0.0, min(float(t), duration) if duration else max(0.0, float(t)))
        self._playhead = t
        self.bottom.set_playhead(t)
        self._pending_seek_ms = int(round(t * 1000))
        if not self._seek_timer.isActive():
            self._seek_timer.start()

    def _flush_pending_seek(self) -> None:
        ms = self._pending_seek_ms
        self._pending_seek_ms = None
        if ms is None:
            return
        self.center.preview.seek(int(ms))

    def _on_scene_selected(self, start: float) -> None:
        self._on_seek_requested(start)

    # ---------------------------------------------------------------- library
    def _refresh_library_tab(self, kind: str, query: str = "") -> None:
        try:
            hits = self.manager.library.search(kind=kind, query=query or "", limit=200)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Library search failed")
            self._set_status(f"Lỗi thư viện: {exc}")
            return
        assets = [hit.asset for hit in hits]
        note = f"{len(assets)} kết quả" if query else ""
        self.left.set_library_assets(kind, assets, note)

    def _load_library_views(self) -> None:
        for kind in ("music", "sfx", "ambient"):
            tab = self.left.tabs_map.get(kind)
            query = tab.search_edit.text().strip() if tab is not None else ""
            self._refresh_library_tab(kind, query)

    def _on_library_search(self, kind: str, text: str) -> None:
        self._refresh_library_tab(kind, text)

    def _on_asset_preview(self, asset_id: str) -> None:
        asset = self.manager.library.get(asset_id)
        if asset is None:
            return
        if not Path(asset.path).is_file():
            self._set_status(f"Không tìm thấy file: {asset.path}")
            return
        tag = ("asset", asset_id)
        if self._stop_if_same_preview_playing(tag):
            return
        self._audio_preview_tag = tag
        self.center.preview.pause()
        self.audio_preview.play(asset.path)
        self._set_status(f"Đang phát thử: {asset.name} — bấm lại ▶ hoặc '■ Dừng phát' để dừng.")

    def _on_add_asset(self, asset_id: str, _kind: str) -> None:
        if self.manager.project.video is None:
            QMessageBox.information(self, APP_NAME, "Hãy Import Video trước.")
            return
        try:
            clip = self.manager.add_asset_to_timeline(asset_id, at_time=self._playhead)
        except ProjectError as exc:
            QMessageBox.warning(self, APP_NAME, str(exc))
            return
        self.manager.dirty = True
        self._selected_clip_id = clip.id
        self._invalidate_preview()
        self._refresh_after_design_change()
        self._set_status(f"Đã thêm '{clip.name}' vào track {clip.track} lúc {clip.start:.2f}s.")

    def _on_library_import(self, kind: str) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, f"Import {kind} files", "", AUDIO_FILE_FILTER)
        if not paths:
            return
        dialog = ImportMediaDialog(kind, f"{len(paths)} file(s): {', '.join(Path(p).name for p in paths[:3])}{' …' if len(paths) > 3 else ''}", self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        opts = dialog.options()

        def task(cb):
            added = 0
            errors: list[str] = []
            for i, path in enumerate(paths):
                cb(int(100 * i / max(1, len(paths))), f"Đang lập chỉ mục {Path(path).name}…")
                try:
                    self.manager.library.add_asset(
                        path, kind=kind, category=opts["category"], tags=opts["tags"],
                        license=opts["license"], attribution=opts["attribution"],
                        loopable=opts["loopable"] if kind in ("music", "ambient") else None,
                    )
                    added += 1
                except LibraryError as exc:
                    errors.append(f"{Path(path).name}: {exc}")
            return {"added": added, "skipped": 0, "errors": errors}

        self._run_task("Đang nhập âm thanh vào thư viện…", task, self._on_library_changed)

    def _on_library_index(self, kind: str) -> None:
        folder = QFileDialog.getExistingDirectory(self, f"Choose a folder of {kind} files to index", "")
        if not folder:
            return
        dialog = ImportMediaDialog(kind, f"Folder: {folder}", self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        opts = dialog.options()

        def task(cb):
            return self.manager.library.index_folder(
                folder, kind=kind, category=opts["category"], tags=opts["tags"], license=opts["license"],
                attribution=opts["attribution"],
                loopable=opts["loopable"] if kind in ("music", "ambient") else None,
                progress=cb,
            )

        self._run_task("Đang lập chỉ mục thư mục…", task, self._on_library_changed)

    def _on_library_changed(self, result: dict) -> None:
        self._load_library_views()
        added = int(result.get("added", 0))
        skipped = int(result.get("skipped", 0))
        errors = list(result.get("errors", []))
        self._set_status(f"Thư viện đã cập nhật: thêm {added} file, bỏ qua {skipped} file đã có, {len(errors)} lỗi.")
        if errors:
            QMessageBox.warning(self, "Library import", "Một số file không đọc được:\n\n" + "\n".join(errors[:10]))

    # ------------------------------------------------------------------ update
    def _startup_update_check(self) -> None:
        """Silent check when the app starts (skipped offline / not configured / packaged builds)."""
        if not self.config.auto_check_updates:
            return
        if not updater.is_repo_configured(self.config.update_repo):
            return
        if updater.is_frozen():
            return
        if self._worker is not None:
            return
        self._on_check_updates(interactive=False)

    def _on_check_updates(self, interactive: bool = True) -> None:
        repo = self.config.update_repo
        if not updater.is_repo_configured(repo):
            if interactive:
                QMessageBox.information(
                    self,
                    "Kiểm tra cập nhật",
                    "Chưa cấu hình GitHub repo.\n\nVào Settings (Ctrl+,) → tab 'Paths & Data' → mục "
                    "'Cập nhật từ GitHub' và nhập dạng owner/AI-AUDIO-DIRECTOR "
                    "(ví dụ: ten-tai-khoan/AI-AUDIO-DIRECTOR).",
                )
            return
        if self._worker is not None:
            if interactive:
                self._set_status("Đang có tác vụ khác chạy — thử lại sau khi xong.")
            return

        def task(_cb):
            try:
                return ("ok", updater.check_for_update(repo, __version__))
            except updater.UpdateError as exc:
                return ("error", str(exc))

        self._run_task(
            "Đang kiểm tra cập nhật từ GitHub…",
            task,
            lambda result: self._on_update_result(result, interactive),
        )

    def _on_update_result(self, result, interactive: bool) -> None:
        status, payload = result if isinstance(result, tuple) and len(result) == 2 else ("error", "Lỗi không xác định")
        if status == "error":
            if interactive:
                QMessageBox.warning(self, "Kiểm tra cập nhật", str(payload))
            else:
                self._set_status("Không kiểm tra được cập nhật (ngoại tuyến?).")
            return
        self._on_update_checked(payload, interactive)

    def _on_update_checked(self, release, interactive: bool) -> None:
        if release is None:
            if interactive:
                QMessageBox.information(self, "Kiểm tra cập nhật", f"Bạn đang dùng bản mới nhất (v{__version__}).")
            else:
                self._set_status(f"Đã kiểm tra cập nhật: đang dùng bản mới nhất (v{__version__}).")
            return
        notes = (release.notes or "").strip()
        if len(notes) > 1200:
            notes = notes[:1200] + "…"
        if updater.is_frozen():
            box = QMessageBox(self)
            box.setWindowTitle("Có bản cập nhật mới")
            box.setIcon(QMessageBox.Icon.Information)
            box.setText(f"Có bản mới v{release.version} trên GitHub (bạn đang dùng v{__version__}).")
            info = (
                "Bản cài đặt (app đóng gói) không tự cập nhật được — bấm nút bên dưới để mở trang tải bản mới "
                "trên GitHub rồi tải đúng bản cho máy của bạn."
            )
            if notes:
                info += "\n\n" + notes
            box.setInformativeText(info)
            open_btn = box.addButton("Mở trang tải bản mới", QMessageBox.ButtonRole.AcceptRole)
            box.addButton(QMessageBox.StandardButton.Close)
            box.exec()
            if box.clickedButton() is open_btn:
                QDesktopServices.openUrl(QUrl(release.html_url))
            return
        box = QMessageBox(self)
        box.setWindowTitle("Có bản cập nhật mới")
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(f"Có bản mới v{release.version} trên GitHub (bạn đang dùng v{__version__}). Cập nhật ngay bây giờ?")
        info = (
            "App sẽ tải gói nguồn, ghi đè mã nguồn trong thư mục ứng dụng rồi khởi động lại. "
            "Dữ liệu của bạn (~/.ai_audio_director), .venv và .env giữ nguyên."
        )
        if notes:
            info += "\n\n" + notes
        box.setInformativeText(info)
        yes_btn = box.addButton("Cập nhật ngay", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Để sau", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is not yes_btn:
            self._set_status(f"Đã bỏ qua bản mới v{release.version} — có thể cập nhật sau ở Help → Check for Updates.")
            return
        app_root = updater.app_root_dir()
        self._run_task(
            f"Đang tải và cài bản cập nhật v{release.version}…",
            lambda cb: updater.download_and_apply_update(release, app_root),
            self._on_update_applied,
        )

    def _on_update_applied(self, result: dict) -> None:
        version = str(result.get("version", ""))
        deps_ok = bool(result.get("dependencies_ok", True))
        box = QMessageBox(self)
        box.setWindowTitle("Cập nhật xong")
        box.setIcon(QMessageBox.Icon.Information)
        box.setText(f"Đã cập nhật lên v{version}. Ứng dụng cần khởi động lại để dùng bản mới.")
        if not deps_ok:
            box.setInformativeText(
                "Lưu ý: chưa cài được thư viện mới (có thể do mất mạng). Nếu app báo thiếu thư viện, "
                "hãy chạy trong Terminal:\n    pip install -r requirements.txt"
            )
        restart_btn = box.addButton("Khởi động lại ngay", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Để sau", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is restart_btn:
            self._restart_app()
        else:
            self._set_status(f"Đã cập nhật lên v{version} — đóng và mở lại app để dùng bản mới.")

    def _restart_app(self) -> None:
        if self.manager.dirty and not self._confirm_discard():
            return
        app_root = str(updater.app_root_dir())
        try:
            if updater.is_frozen():
                result = QProcess.startDetached(sys.executable, [])
            else:
                result = QProcess.startDetached(sys.executable, ["-m", "app.main"], app_root)
            # PySide6 returns (bool, pid) for the static overload; plain bool for others
            started = bool(result[0]) if isinstance(result, tuple) else bool(result)
        except Exception:  # noqa: BLE001 - defensive: never crash on restart
            started = False
        if not started:
            QMessageBox.information(
                self, APP_NAME,
                "Không tự khởi động lại được. Anh hãy đóng app rồi chạy lại bằng lệnh quen thuộc (python -m app.main).",
            )
            return
        self.close()

    # ------------------------------------------------------- settings / about
    def _on_settings(self) -> None:
        dialog = SettingsDialog(self.config, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        dialog.apply_to_config()
        try:
            saved = self.config.save_local()
        except OSError as exc:
            QMessageBox.warning(self, APP_NAME, f"Không lưu được cấu hình: {exc}")
            return
        self._update_provider_label()
        self._set_status(f"Đã lưu cài đặt vào máy (không nằm trong repo): {saved}")

    def _on_diagnostics(self) -> None:
        """Show which video decoding backends work (OpenCV / FFmpeg) for the current video."""
        from app.video.frame_reader import decode_diagnostics

        video_path = ""
        try:
            video = getattr(self.manager.project, "video", None)
            video_path = str(getattr(video, "path", "") or "")
        except Exception:  # noqa: BLE001
            video_path = ""
        text = decode_diagnostics(video_path or None)
        saved = ""
        try:
            log_dir = Path(self.config.log_dir)
            log_dir.mkdir(parents=True, exist_ok=True)
            target = log_dir / "diagnostics.txt"
            target.write_text(text, encoding="utf-8")
            saved = str(target)
        except Exception:  # noqa: BLE001
            saved = ""
        try:
            QGuiApplication.clipboard().setText(text)
        except Exception:  # noqa: BLE001
            pass
        box = QMessageBox(self)
        box.setWindowTitle("Chẩn đoán giải mã video")
        box.setIcon(QMessageBox.Icon.Information)
        box.setText(
            "Thông tin giải mã hình video (đã copy vào bộ nhớ tạm"
            + (f", lưu tại: {saved}" if saved else "")
            + "). Nếu hình không hiển thị, gửi nội dung này cho người phát triển:"
        )
        box.setDetailedText(text)
        box.setStandardButtons(QMessageBox.StandardButton.Ok)
        box.exec()

    def _on_about(self) -> None:
        QMessageBox.about(
            self,
            f"About {APP_NAME}",
            f"<h3>{APP_NAME} {__version__}</h3>"
            "<p><b>Intelligent AI Video Sound Design Studio</b> (bản đơn giản hoá)</p>"
            "<p>Quy trình: <b>Import Video → Analyze Video (F5) → Generate Sound Design (F6) → Render Preview (F7) → Export (Ctrl+E)</b>.</p>"
            "<p>Chỉnh sửa: chọn clip trong bảng clip / timeline rồi sửa ở panel phải; âm thanh gốc của video được điều khiển trong mục "
            "'Âm thanh gốc của video'. Nội dung cảnh và báo cáo hiển thị bằng tiếng Việt.</p>"
            "<p>Phần lõi (phân tích, thiết kế âm thanh, trộn/mastering, QC, xuất gói Premiere) chạy offline với heuristic cục bộ + thư viện "
            "âm thanh của bạn; có thể cấu hình AI provider trong Settings.</p>",
        )

    # ------------------------------------------------------------------ close
    def closeEvent(self, event) -> None:  # noqa: N802 - Qt override
        if self._worker is not None:
            QMessageBox.information(self, APP_NAME, "Đang có tác vụ chạy nền — hãy đợi xong rồi hãy đóng ứng dụng.")
            event.ignore()
            return
        if not self._confirm_discard():
            event.ignore()
            return
        try:
            self.audio_preview.stop()
            self.center.preview.stop()
        except Exception:  # noqa: BLE001
            pass
        event.accept()
