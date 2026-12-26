"""Main window of the AI Audio Director desktop application.

It wires the left/center/bottom/right panels to :class:`ProjectManager`, runs
long operations in :class:`TaskWorker` threads and implements undo/redo, clip
editing, Director-mode decisions, previews and export.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Callable, Optional

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QKeySequence
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QSplitter,
    QStatusBar,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from app.audio.library import LibraryError
from app.core.config import AppConfig
from app.core.models import (
    STATUS_PROPOSED,
    SoundDesign,
    find_clip,
    find_track,
    from_dict,
    to_dict,
)
from app.core.project_manager import ProjectError, ProjectManager
from app.core.undo import UndoManager
from app.core.util import format_clock, safe_filename
from app.engines import sound_designer
from app.engines.quality_control import QCReport
from app.timeline import engine as timeline_engine
from app.ui.dialogs.export_dialog import ExportDialog
from app.ui.dialogs.import_dialog import ImportMediaDialog
from app.ui.dialogs.settings_dialog import SettingsDialog
from app.ui.panels.bottom_panel import BottomPanel
from app.ui.panels.center_panel import CenterPanel
from app.ui.panels.left_panel import LeftPanel
from app.ui.panels.right_panel import RightPanel
from app.ui.widgets.audio_preview import AudioPreview
from app.ui.widgets.workers import TaskWorker
from app.version import APP_NAME, PROJECT_FILE_EXTENSION, __version__

logger = logging.getLogger(__name__)

DIALOGUE_ROLES = ("dialogue", "dialogue_processed")
GENERATED_TRACKS = ("A3", "A4", "A5", "A6")
QC_PLACEHOLDER = "Run **Render Preview** (F7) or **Export** to run quality control."
AUDIO_FILE_FILTER = "Audio files (*.wav *.mp3 *.flac *.ogg *.opus *.m4a *.aac *.aiff *.wma);;All files (*)"
VIDEO_FILE_FILTER = "Video files (*.mp4 *.mov *.mkv *.avi *.webm *.m4v *.ts *.wmv);;All files (*)"


class MainWindow(QMainWindow):
    def __init__(self, config: Optional[AppConfig] = None, parent=None):
        super().__init__(parent)
        self.config = config or AppConfig.load()
        self.config.ensure_dirs()
        self.manager = ProjectManager(self.config)
        self.undo = UndoManager()
        self.audio_preview = AudioPreview(self)
        self._worker: Optional[TaskWorker] = None
        self._selected_clip_id = ""
        self._playhead = 0.0
        self._qc_md_text = QC_PLACEHOLDER
        self._pending_generate_before = ""

        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.resize(1560, 960)
        self.setMinimumSize(1180, 760)

        self._build_actions()
        self._build_menu()
        self._build_toolbar()
        self._build_layout()
        self._connect_signals()
        self._update_provider_label()
        self._refresh_all()
        self._load_library_views()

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
        self.act_new = self._make_action("New Project", self._on_new, "Ctrl+N", "Start an empty project")
        self.act_open = self._make_action("Open Project…", self._on_open, "Ctrl+O", "Open a .aadproj project file")
        self.act_save = self._make_action("Save Project", self._on_save, "Ctrl+S", "Save the project")
        self.act_save_as = self._make_action("Save Project As…", self._on_save_as, "Ctrl+Shift+S")
        self.act_import = self._make_action("Import Video…", self._on_import_video, "Ctrl+I", "Import the video to design sound for")
        self.act_analyze = self._make_action("Analyze Video", self._on_analyze, "F5", "Detect scenes, visuals, dialogue and emotions")
        self.act_generate = self._make_action("Generate Sound Design", self._on_generate, "F6", "Generate music, SFX, ambience and voice settings")
        self.act_render_preview = self._make_action("Render Preview", self._on_render_preview, "F7", "Render the mix, run QC and preview it with the video")
        self.act_export = self._make_action("Export Package…", self._on_export, "Ctrl+E", "Export the Premiere-ready package")
        self.act_undo = self._make_action("Undo", self._on_undo, "Ctrl+Z")
        self.act_redo = self._make_action("Redo", self._on_redo, "Ctrl+Y")
        self.act_settings = self._make_action("Settings…", self._on_settings, "Ctrl+,", "AI providers, models and paths")
        self.act_about = self._make_action("About", self._on_about)
        self.act_quit = self._make_action("Quit", self.close, "Ctrl+Q")

    def _build_menu(self) -> None:
        bar = self.menuBar()
        file_menu = bar.addMenu("&File")
        for action in (self.act_new, self.act_open, self.act_save, self.act_save_as):
            file_menu.addAction(action)
        file_menu.addSeparator()
        file_menu.addAction(self.act_import)
        file_menu.addAction(self.act_export)
        file_menu.addSeparator()
        file_menu.addAction(self.act_quit)
        edit_menu = bar.addMenu("&Edit")
        edit_menu.addAction(self.act_undo)
        edit_menu.addAction(self.act_redo)
        edit_menu.addSeparator()
        edit_menu.addAction(self.act_settings)
        sound_menu = bar.addMenu("&Sound Design")
        sound_menu.addAction(self.act_analyze)
        sound_menu.addAction(self.act_generate)
        sound_menu.addAction(self.act_render_preview)
        help_menu = bar.addMenu("&Help")
        help_menu.addAction(self.act_about)

    def _build_toolbar(self) -> None:
        toolbar = QToolBar("Main", self)
        toolbar.setObjectName("MainToolbar")
        toolbar.setMovable(False)
        toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.addToolBar(toolbar)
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
        toolbar.addAction(self.act_undo)
        toolbar.addAction(self.act_redo)
        toolbar.addSeparator()
        toolbar.addAction(self.act_settings)

    def _build_layout(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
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
        self.middle_splitter.setSizes([520, 380])

        self.splitter.addWidget(self.left)
        self.splitter.addWidget(self.middle_splitter)
        self.splitter.addWidget(self.right)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setStretchFactor(2, 0)
        self.splitter.setSizes([300, 900, 330])
        outer.addWidget(self.splitter)

        status = QStatusBar(self)
        self.setStatusBar(status)
        self.status_label = QLabel("Ready", self)
        status.addWidget(self.status_label, 1)
        self.progress = QProgressBar(self)
        self.progress.setRange(0, 100)
        self.progress.setFixedWidth(220)
        self.progress.setVisible(False)
        status.addPermanentWidget(self.progress)
        self.provider_label = QLabel("", self)
        self.provider_label.setObjectName("Muted")
        status.addPermanentWidget(self.provider_label)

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
        self.center.directorApplyRequested.connect(self._on_apply_decisions)
        self.center.preview.positionChanged.connect(self._on_video_position)
        # bottom panel / timeline
        self.bottom.seekRequested.connect(self._on_seek_requested)
        self.bottom.clipSelected.connect(self._on_clip_selected)
        self.bottom.selectionCleared.connect(self._on_selection_cleared)
        self.bottom.clipEdited.connect(self._on_clip_edited)
        self.bottom.previewClipRequested.connect(self._on_preview_clip)
        self.bottom.replaceClipRequested.connect(self._on_replace_clip)
        self.bottom.deleteClipRequested.connect(self._on_delete_clip)
        self.bottom.duplicateClipRequested.connect(self._on_duplicate_clip)
        self.bottom.splitClipRequested.connect(self._on_split_clip)
        self.bottom.trackMuteToggled.connect(self._on_track_mute_toggled)
        self.bottom.trackSoloToggled.connect(self._on_track_solo_toggled)
        self.bottom.previewTrackRequested.connect(self._on_preview_track)
        # right panel
        self.right.clipUpdateRequested.connect(self._on_clip_update_requested)
        self.right.previewClipRequested.connect(self._on_preview_clip)
        self.right.replaceClipRequested.connect(self._on_replace_clip)
        self.right.deleteClipRequested.connect(self._on_delete_clip)
        self.right.regenerateRequested.connect(self._on_regenerate)
        self.right.designSettingsApplyRequested.connect(self._on_design_settings_apply)
        self.right.voicePreviewRequested.connect(self._on_voice_preview)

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
        self.act_undo.setEnabled(not busy and self.undo.can_undo)
        self.act_redo.setEnabled(not busy and self.undo.can_redo)
        self.act_undo.setText("Undo" + (f" ({self.undo.undo_label()})" if self.undo.can_undo else ""))
        self.act_redo.setText("Redo" + (f" ({self.undo.redo_label()})" if self.undo.can_redo else ""))
        self.left.set_busy(busy, has_video, has_analysis)
        self.bottom.set_busy(busy)
        self.right.set_busy(busy)
        self.right.set_voice_available(has_video and bool(project.video and project.video.has_audio))

    def _set_status(self, text: str) -> None:
        self.status_label.setText(text)

    def _invalidate_preview(self) -> None:
        self._qc_md_text = QC_PLACEHOLDER
        self.bottom.clear_waveform()

    def _load_original_video(self) -> None:
        video = self.manager.project.video
        if video is not None and Path(video.path).is_file():
            self.center.preview.load(video.path, label=f"Original video · {Path(video.path).name}")
        else:
            self.center.preview.clear()

    # ------------------------------------------------------ undo / refresh
    def _snapshot(self) -> str:
        design = self.manager.project.design
        if design is None:
            return ""
        return json.dumps(to_dict(design), sort_keys=True)

    def _restore_snapshot(self, state: str) -> None:
        project = self.manager.project
        if not state:
            project.design = None
        else:
            try:
                project.design = from_dict(SoundDesign, json.loads(state))
            except Exception as exc:  # noqa: BLE001
                QMessageBox.warning(self, APP_NAME, f"Could not restore the saved state: {exc}")
                return
        self.manager.dirty = True
        self._selected_clip_id = ""
        self._invalidate_preview()
        self._refresh_after_design_change()

    def _mutate_design(self, label: str, mutate: Callable[[Any], Any]) -> bool:
        project = self.manager.project
        before = self._snapshot()
        try:
            mutate(project)
        except ProjectError as exc:
            QMessageBox.warning(self, APP_NAME, str(exc))
            return False
        after = self._snapshot()
        if before == after:
            return False
        self.undo.push(label, before, after)
        self.manager.dirty = True
        self._invalidate_preview()
        self._refresh_after_design_change()
        return True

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
        else:
            if design is None:
                self._selected_clip_id = ""
            self.right.set_clip(None)
        self.bottom.timeline.set_selected(self._selected_clip_id)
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
        lines = [f"# Sound Design Report — {project.name}", ""]
        if project.analysis is not None:
            lines += ["## AI video analysis", "", project.analysis.summary or "", "", f"**Emotional arc:** {project.analysis.emotional_arc or '–'}", ""]
            lines += ["| # | Start | End | Environment | Emotion | Mood | Description |", "|---|---|---|---|---|---|---|"]
            for scene in project.analysis.scenes:
                lines.append(f"| {scene.index + 1} | {scene.start:.2f}s | {scene.end:.2f}s | {scene.environment} | {scene.emotion} | {scene.mood} | {scene.description[:160]} |")
        else:
            lines += ["Import a video, press **Analyze Video**, then **Generate Sound Design** to build the full report."]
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
        self._set_status("Task failed")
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

    def _on_new(self) -> None:
        if not self._confirm_discard():
            return
        self.manager.new_project()
        self.undo.clear()
        self._selected_clip_id = ""
        self._playhead = 0.0
        self._invalidate_preview()
        self.center.preview.clear()
        self.bottom.set_playhead(0.0)
        self._refresh_all()
        self._set_status("New project created.")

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
        self.undo.clear()
        self._selected_clip_id = ""
        self._playhead = 0.0
        self._invalidate_preview()
        self._load_original_video()
        self.bottom.set_playhead(0.0)
        self._refresh_all()
        self._set_status(f"Opened project: {Path(path).name}")

    def _on_save(self) -> bool:
        if self.manager.file_path is None:
            return self._on_save_as()
        try:
            path = self.manager.save_project()
        except ProjectError as exc:
            QMessageBox.warning(self, APP_NAME, str(exc))
            return False
        self._update_title()
        self._set_status(f"Project saved: {path}")
        return True

    def _on_save_as(self) -> bool:
        default = self.manager.file_path or (Path(self.config.projects_dir) / f"{safe_filename(self.manager.project.name, 'project')}.{PROJECT_FILE_EXTENSION}")
        path, _ = QFileDialog.getSaveFileName(self, "Save Project As", str(default), f"AI Audio Director Project (*.{PROJECT_FILE_EXTENSION})")
        if not path:
            return False
        try:
            saved = self.manager.save_project(path)
        except (ProjectError, OSError) as exc:
            QMessageBox.warning(self, APP_NAME, str(exc))
            return False
        self._update_title()
        self._set_status(f"Project saved: {saved}")
        return True

    # ------------------------------------------------------------ video/analyze
    def _on_import_video(self) -> None:
        project = self.manager.project
        if (project.analysis is not None or project.design is not None) and not self._confirm_discard_for_new_video():
            return
        start_dir = str(Path(project.video.path).parent) if project.video is not None else ""
        path, _ = QFileDialog.getOpenFileName(self, "Import Video", start_dir, VIDEO_FILE_FILTER)
        if path:
            self._import_video_path(path)

    def _confirm_discard_for_new_video(self) -> bool:
        if not self.manager.dirty:
            return True
        return self._confirm_discard()

    def _import_video_path(self, path: str) -> None:
        try:
            info = self.manager.import_video(path)
        except ProjectError as exc:
            QMessageBox.warning(self, "Import Video", str(exc))
            return
        self.undo.clear()
        self._selected_clip_id = ""
        self._playhead = 0.0
        self._invalidate_preview()
        self.center.preview.load(path, label=f"Original video · {Path(path).name}")
        self.bottom.set_playhead(0.0)
        self._refresh_all()
        self._set_status(
            f"Imported {Path(path).name}: {format_clock(info.duration)} · {info.width}×{info.height} @ {info.fps:.2f} fps · "
            f"audio: {'yes' if info.has_audio else 'no'}. Next: Analyze Video (F5)."
        )

    def _on_analyze(self) -> None:
        if self.manager.project.video is None:
            QMessageBox.information(self, APP_NAME, "Import a video first.")
            return
        self._run_task(
            "Analyzing video…",
            lambda cb: self.manager.analyze_video(use_ai=True, progress=cb),
            self._on_analyzed,
        )

    def _on_analyzed(self, result) -> None:
        info = result.provider_info or {}
        mode = info.get("mode", "heuristic")
        self._invalidate_preview()
        self._load_original_video()
        self._refresh_all()
        self.center.tabs.setCurrentIndex(0)
        self._set_status(
            f"Analysis complete: {len(result.scenes)} scene(s) · {len(result.transcript)} transcript segment(s) · "
            f"mode: {mode}. Next: Generate Sound Design (F6)."
        )

    # ----------------------------------------------------------------- design
    def _on_generate(self) -> None:
        project = self.manager.project
        if project.analysis is None or not project.analysis.scenes:
            QMessageBox.information(self, APP_NAME, "Run Analyze Video (F5) before generating a sound design.")
            return
        preset_id = self.right.current_preset_id()
        mode = self.right.current_mode()
        self._pending_generate_before = self._snapshot()
        self._run_task(
            f"Generating sound design ({preset_id}, {mode} mode)…",
            lambda cb: self.manager.generate_design(preset_id, mode, 0, cb),
            self._on_design_generated,
        )

    def _on_design_generated(self, design: SoundDesign) -> None:
        after = self._snapshot()
        self.undo.push("Generate sound design", self._pending_generate_before, after)
        self._selected_clip_id = ""
        self._invalidate_preview()
        self._load_original_video()
        self._refresh_all()
        self.center.tabs.setCurrentIndex(1 if design.mode == "director" else 0)
        proposed = sum(1 for c in design.clips if c.status == STATUS_PROPOSED)
        extra = f" · {proposed} recommendation(s) awaiting review in Director Mode" if proposed else ""
        self._set_status(f"Sound design generated: {len(design.clips)} clip(s){extra}. Press Render Preview (F7) to hear it.")

    def _on_apply_decisions(self, decisions: dict) -> None:
        if self.manager.project.design is None:
            return
        changed_box = {"n": 0}

        def mutate(project):
            changed_box["n"] = sound_designer.apply_director_decisions(project.design, decisions)

        if self._mutate_design("Apply recommendations", mutate):
            self._set_status(f"Recommendations applied ({changed_box['n']} clip(s) changed). Rejected clips will not be rendered.")
        else:
            self._set_status("No recommendation decisions changed.")

    def _on_design_settings_apply(self, changes: dict) -> None:
        if self.manager.project.design is None:
            QMessageBox.information(self, APP_NAME, "Generate a sound design first.")
            return
        if self._mutate_design("Update design settings", lambda project: self.manager.update_design_settings(changes)):
            self._set_status("Design settings applied. Preset/Mode changes take effect for clips when you press Generate Sound Design again.")

    # ---------------------------------------------------------------- preview
    def _on_render_preview(self) -> None:
        if self.manager.project.design is None:
            QMessageBox.information(self, APP_NAME, "Generate a sound design first.")
            return
        self._run_task(
            "Rendering preview mix…",
            lambda cb: self.manager.render_preview_video(progress=cb),
            self._on_preview_rendered,
        )

    def _on_preview_rendered(self, info: dict) -> None:
        loud = info.get("loudness") or {}
        qc = info.get("qc")
        self._qc_md_text = info.get("qc_markdown") or QC_PLACEHOLDER
        self._playhead = 0.0
        self.bottom.set_playhead(0.0)
        self.bottom.set_waveform(
            info.get("peaks"), float(info.get("duration", 0.0)),
            label=f"Final mix preview · {loud.get('integrated_lufs')} LUFS · {loud.get('true_peak_db')} dBTP · QC: {qc.status if qc else 'n/a'}",
        )
        self.center.preview.load(info["path"], label="Sound design preview" if not info.get("audio_only") else "Mix preview (audio only)", autoplay=True)
        self._refresh_reports()
        self.center.tabs.setCurrentIndex(2)
        status = qc.status if qc is not None else "n/a"
        self._set_status(
            f"Preview ready — {loud.get('integrated_lufs')} LUFS · true peak {loud.get('true_peak_db')} dBTP · QC: {status}. "
            "See the Report tab for details."
        )

    def _on_preview_clip(self, clip_id: str) -> None:
        if self.manager.project.design is None:
            return
        self._run_task(
            "Rendering clip preview…",
            lambda cb: self.manager.preview_clip_audio(clip_id),
            self._on_clip_preview_ready,
        )

    def _on_clip_preview_ready(self, info: dict) -> None:
        self.audio_preview.play(info["path"])
        loud = (info.get("loudness") or {}).get("integrated_lufs")
        self._set_status(f"Previewing clip ({info.get('duration', 0):.2f}s, {loud} LUFS).")

    def _on_preview_track(self, track_id: str) -> None:
        if self.manager.project.design is None:
            QMessageBox.information(self, APP_NAME, "Generate a sound design first.")
            return
        self._run_task(
            f"Rendering track {track_id} preview…",
            lambda cb: self.manager.preview_track_audio(track_id),
            self._on_track_preview_ready,
        )

    def _on_track_preview_ready(self, info: dict) -> None:
        loud = (info.get("loudness") or {}).get("integrated_lufs")
        self.bottom.set_waveform(info["peaks"], float(info["duration"]), label=f"{info.get('label', 'Track')} · solo preview · {loud} LUFS")
        self.audio_preview.play(info["path"])
        self._set_status(f"Previewing track: {info.get('label')} ({loud} LUFS).")

    def _on_voice_preview(self, processed: bool) -> None:
        video = self.manager.project.video
        if video is None or not video.has_audio:
            self._set_status("The imported video has no audio stream to preview.")
            return
        self._run_task(
            "Preparing voice preview (first 30 s)…",
            lambda cb: self.manager.preview_voice_audio(processed, max_seconds=30.0),
            self._on_voice_preview_ready,
        )

    def _on_voice_preview_ready(self, info: dict) -> None:
        self.audio_preview.play(info["path"])
        loud = (info.get("loudness") or {}).get("integrated_lufs")
        report = info.get("report") or {}
        detail = ""
        if processed and report.get("enabled"):
            detail = (
                f" · {report.get('loudness_before_lufs')} → {report.get('loudness_after_lufs')} LUFS"
                f" · noise floor {report.get('noise_floor_before_db')} → {report.get('noise_floor_after_db')} dBFS"
            )
        self._set_status(f"Voice preview: {info.get('label')} ({loud} LUFS){detail}")

    # ----------------------------------------------------------------- export
    def _on_export(self) -> None:
        if self.manager.project.design is None:
            QMessageBox.information(self, APP_NAME, "Generate a sound design first.")
            return
        default_dir = str(self.manager.file_path.parent / "exports") if self.manager.file_path else str(self.config.projects_dir)
        dialog = ExportDialog(default_dir, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        out_dir = dialog.selected_dir()
        if not out_dir:
            QMessageBox.warning(self, APP_NAME, "Choose an output folder for the export.")
            return
        options = dialog.options()
        self._run_task(
            "Rendering and exporting package…",
            lambda cb: self.manager.export_package(out_dir, options, progress=cb),
            self._on_exported,
        )

    def _on_exported(self, manifest) -> None:
        if self.manager.last_qc is not None:
            self._qc_md_text = self.manager.build_qc_markdown(self.manager.last_qc)
        self._refresh_reports()
        qc_status = (manifest.qc or {}).get("status", "not run")
        package_dir = manifest.package_dir
        box = QMessageBox(self)
        box.setWindowTitle("Export complete")
        box.setIcon(QMessageBox.Icon.Information)
        box.setText(
            f"Premiere-ready package created:\n{package_dir}\n\n"
            f"Files: {len(manifest.files)} · QC: {qc_status}"
            + (f"\nZip: {manifest.zip_path}" if manifest.zip_path else "")
        )
        open_btn = box.addButton("Open Folder", QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Close)
        box.exec()
        if box.clickedButton() is open_btn:
            QDesktopServices.openUrl(QUrl.fromLocalFile(package_dir))
        self._update_title()
        self._update_action_states()
        self._set_status(f"Export complete: {package_dir} · QC: {qc_status}")

    # ----------------------------------------------------------- clip actions
    def _on_clip_selected(self, clip_id: str) -> None:
        design = self.manager.project.design
        clip = find_clip(design, clip_id)
        if clip is None:
            return
        self._selected_clip_id = clip_id
        self.bottom.timeline.set_selected(clip_id)
        self.right.set_clip(clip)

    def _on_selection_cleared(self) -> None:
        self._selected_clip_id = ""
        self.right.set_clip(None)

    def _apply_clip_changes(self, clip_id: str, changes: dict, label: str = "Edit clip") -> None:
        project = self.manager.project
        duration = project.video.duration if project.video is not None else 0.0

        def mutate(proj):
            updated = timeline_engine.apply_clip_changes(proj.design, clip_id, changes, duration)
            if updated is None:
                raise ProjectError("The clip no longer exists.")

        self._selected_clip_id = clip_id
        if self._mutate_design(label, mutate):
            clip = find_clip(self.manager.project.design, clip_id)
            if clip is not None:
                self.right.set_clip(clip)
            self._set_status(f"Clip updated: {label}.")

    def _on_clip_edited(self, clip_id: str, changes: dict) -> None:
        self._apply_clip_changes(clip_id, changes, "Move / trim clip")

    def _on_clip_update_requested(self, clip_id: str, changes: dict) -> None:
        self._apply_clip_changes(clip_id, changes, "Edit clip properties")

    def _on_delete_clip(self, clip_id: str) -> None:
        def mutate(project):
            if not timeline_engine.remove_clip(project.design, clip_id):
                raise ProjectError("The clip no longer exists.")

        if self._mutate_design("Delete clip", mutate):
            self._selected_clip_id = ""
            self.right.set_clip(None)
            self._set_status("Clip deleted (Ctrl+Z restores it).")

    def _on_duplicate_clip(self, clip_id: str) -> None:
        holder: dict = {}

        def mutate(project):
            copy = timeline_engine.duplicate_clip(project.design, clip_id, 0.5)
            if copy is None:
                raise ProjectError("The clip no longer exists.")
            timeline_engine.clamp_clip(copy, project.video.duration if project.video else None)
            holder["id"] = copy.id

        if self._mutate_design("Duplicate clip", mutate) and holder.get("id"):
            self._selected_clip_id = holder["id"]
            self.bottom.timeline.set_selected(holder["id"])
            self.right.set_clip(find_clip(self.manager.project.design, holder["id"]))
            self._set_status("Clip duplicated 0.5 s later.")

    def _on_split_clip(self, clip_id: str, at_time: float) -> None:
        def mutate(project):
            result = timeline_engine.split_clip(project.design, clip_id, float(at_time))
            if result is None:
                raise ProjectError("Move the playhead inside the clip (away from its edges) to split it.")

        if self._mutate_design("Split clip", mutate):
            self._set_status(f"Clip split at {at_time:.2f}s.")

    def _on_replace_clip(self, clip_id: str) -> None:
        design = self.manager.project.design
        clip = find_clip(design, clip_id)
        if clip is None:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Replace clip asset", str(Path(clip.source_path).parent) if clip.source_path else "", AUDIO_FILE_FILTER)
        if not path:
            return
        kind = {"music": "music", "ambient": "ambient"}.get(clip.role, "sfx")
        self._run_task(
            "Importing replacement asset…",
            lambda cb: self.manager.library.add_asset(path, kind=kind, merge_existing=True),
            lambda asset: self._apply_replacement(clip_id, asset),
        )

    def _apply_replacement(self, clip_id: str, asset) -> None:
        if asset is None:
            return
        if self._mutate_design("Replace clip asset", lambda project: self.manager.replace_clip_asset(clip_id, asset.id)):
            clip = find_clip(self.manager.project.design, clip_id)
            if clip is not None:
                self.right.set_clip(clip)
            self._refresh_library_tab(asset.kind)
            self._set_status(f"Clip replaced with '{asset.name}'.")

    def _on_track_mute_toggled(self, track_id: str) -> None:
        def mutate(project):
            track = find_track(project.design, track_id)
            if track is None:
                raise ProjectError("Track not found.")
            timeline_engine.set_track_flags(project.design, track_id, muted=not track.muted)

        self._mutate_design(f"Toggle mute {track_id}", mutate)

    def _on_track_solo_toggled(self, track_id: str) -> None:
        def mutate(project):
            track = find_track(project.design, track_id)
            if track is None:
                raise ProjectError("Track not found.")
            timeline_engine.set_track_flags(project.design, track_id, solo=not track.solo)

        self._mutate_design(f"Toggle solo {track_id}", mutate)

    def _scene_for_time(self, t: float):
        analysis = self.manager.project.analysis
        if analysis is None or not analysis.scenes:
            return None
        for scene in analysis.scenes:
            if scene.start <= t < scene.end:
                return scene
        return min(analysis.scenes, key=lambda s: abs(s.start - t))

    def _on_regenerate(self) -> None:
        project = self.manager.project
        if project.design is None:
            QMessageBox.information(self, APP_NAME, "Generate a sound design first.")
            return
        if project.analysis is None:
            QMessageBox.information(self, APP_NAME, "Video analysis is required to regenerate sections.")
            return
        selected = find_clip(project.design, self._selected_clip_id) if self._selected_clip_id else None
        tracks = None
        anchor_time = selected.start if selected is not None else self._playhead
        if selected is not None and selected.track in GENERATED_TRACKS and selected.role not in DIALOGUE_ROLES:
            tracks = [selected.track]
        scene = self._scene_for_time(anchor_time)
        if scene is not None:
            t0, t1 = scene.start, scene.end
        elif selected is not None:
            t0, t1 = selected.start, selected.end
        else:
            t0, t1 = max(0.0, anchor_time - 2.0), min(project.video.duration, anchor_time + 2.0)
        label = ", ".join(tracks) if tracks else "all generated tracks"

        def mutate(proj):
            self.manager.regenerate_range(t0, t1, tracks=tracks)

        if self._mutate_design("Regenerate section", mutate):
            self._set_status(f"Regenerated {label} for scene {t0:.2f}–{t1:.2f}s with a different library pick.")

    # ------------------------------------------------------------- timeline IO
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
        self.center.preview.seek(int(round(t * 1000)))

    def _on_scene_selected(self, start: float) -> None:
        self._on_seek_requested(start)
        self.bottom.ensure_visible(start)

    # ---------------------------------------------------------------- library
    def _refresh_library_tab(self, kind: str, query: str = "") -> None:
        try:
            hits = self.manager.library.search(kind=kind, query=query or "", limit=200)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Library search failed")
            self._set_status(f"Library error: {exc}")
            return
        assets = [hit.asset for hit in hits]
        note = f"{len(assets)} match(es)" if query else ""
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
        if Path(asset.path).is_file():
            self.audio_preview.play(asset.path)
            self._set_status(f"Previewing library asset: {asset.name}")
        else:
            self._set_status(f"Asset file is missing on disk: {asset.path}")

    def _on_add_asset(self, asset_id: str, _kind: str) -> None:
        project = self.manager.project
        if project.video is None:
            QMessageBox.information(self, APP_NAME, "Import a video first.")
            return
        holder: dict = {}

        def mutate(proj):
            clip = self.manager.add_asset_to_timeline(asset_id, at_time=self._playhead)
            holder["id"] = clip.id

        if self._mutate_design("Add asset to timeline", mutate) and holder.get("id"):
            self._selected_clip_id = holder["id"]
            self.bottom.timeline.set_selected(holder["id"])
            self.right.set_clip(find_clip(self.manager.project.design, holder["id"]))
            asset = self.manager.library.get(asset_id)
            self._set_status(f"Added '{asset.name if asset else asset_id}' at {self._playhead:.2f}s.")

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
                cb(int(100 * i / max(1, len(paths))), f"Indexing {Path(path).name}…")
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

        self._run_task("Importing audio assets into the library…", task, self._on_library_changed)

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

        self._run_task("Indexing folder into the library…", task, self._on_library_changed)

    def _on_library_changed(self, result: dict) -> None:
        self._load_library_views()
        added = int(result.get("added", 0))
        skipped = int(result.get("skipped", 0))
        errors = list(result.get("errors", []))
        self._set_status(f"Library updated: {added} asset(s) added, {skipped} already indexed, {len(errors)} error(s).")
        if errors:
            QMessageBox.warning(self, "Library import", "Some files could not be indexed:\n\n" + "\n".join(errors[:10]))

    # ------------------------------------------------------------- undo/redo
    def _on_undo(self) -> None:
        result = self.undo.undo()
        if result is None:
            return
        label, state = result
        self._restore_snapshot(state)
        self._set_status(f"Undo: {label}")

    def _on_redo(self) -> None:
        result = self.undo.redo()
        if result is None:
            return
        label, state = result
        self._restore_snapshot(state)
        self._set_status(f"Redo: {label}")

    # ------------------------------------------------------- settings / about
    def _on_settings(self) -> None:
        dialog = SettingsDialog(self.config, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        dialog.apply_to_config()
        try:
            saved = self.config.save_local()
        except OSError as exc:
            QMessageBox.warning(self, APP_NAME, f"Could not save the local configuration: {exc}")
            return
        self._update_provider_label()
        self._set_status(f"Settings saved locally (not part of the repository): {saved}")

    def _on_about(self) -> None:
        QMessageBox.about(
            self,
            f"About {APP_NAME}",
            f"<h3>{APP_NAME} {__version__}</h3>"
            "<p><b>Intelligent AI Video Sound Design Studio</b></p>"
            "<p>AI-assisted scene understanding, music direction, sound effects, ambience, voice enhancement, "
            "multitrack mixing, mastering and Premiere-ready export.</p>"
            "<p>The core pipeline works offline with local heuristics and your own licensed audio library. "
            "Configure an AI vision / language / speech provider in Settings for richer understanding.</p>"
            "<p><b>Workflow:</b> Import Video → Analyze Video (F5) → Generate Sound Design (F6) → Render Preview (F7) → Export (Ctrl+E)</p>"
            "<p><b>Timeline:</b> drag clips to move, drag edges to trim, Ctrl+wheel to zoom, M/S in track headers to mute/solo, "
            "right-click a clip for more actions. Ctrl+Z / Ctrl+Y undo and redo.</p>",
        )

    # ------------------------------------------------------------- close
    def closeEvent(self, event) -> None:  # noqa: N802 - Qt override
        if self._worker is not None:
            QMessageBox.information(self, APP_NAME, "A background task is still running. Wait for it to finish before closing.")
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
