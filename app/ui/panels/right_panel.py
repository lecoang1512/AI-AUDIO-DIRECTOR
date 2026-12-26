"""Right panel: selected-clip properties and sound-design / mastering / voice settings."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.core.presets import design_preset_names, get_mastering_preset, load_mastering_presets
from app.core.util import clamp

DIALOGUE_ROLES = ("dialogue", "dialogue_processed")


class RightPanel(QFrame):
    clipUpdateRequested = Signal(str, dict)
    previewClipRequested = Signal(str)
    replaceClipRequested = Signal(str)
    deleteClipRequested = Signal(str)
    regenerateRequested = Signal()
    designSettingsApplyRequested = Signal(dict)
    voicePreviewRequested = Signal(bool)  # True = enhanced, False = original

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Panel")
        self.setMinimumWidth(310)
        self.setMaximumWidth(420)
        self._clip_id = ""
        self._design = None
        self._loading = False
        self._voice_available = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(scroll)

        content = QWidget(scroll)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)
        scroll.setWidget(content)

        title = QLabel("PROPERTIES", content)
        title.setObjectName("PanelTitle")
        layout.addWidget(title)

        # ------------------------------------------------------ clip group
        self.clip_group = QGroupBox("Clip", content)
        clip_layout = QVBoxLayout(self.clip_group)
        clip_layout.setSpacing(6)
        self.clip_hint = QLabel("Select a clip on the timeline to edit it.", self.clip_group)
        self.clip_hint.setObjectName("Muted")
        self.clip_hint.setWordWrap(True)
        clip_layout.addWidget(self.clip_hint)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setSpacing(5)
        self.name_label = QLabel("—", self.clip_group)
        self.name_label.setWordWrap(True)
        self.track_label = QLabel("—", self.clip_group)
        form.addRow("Sound", self.name_label)
        form.addRow("Track", self.track_label)

        self.start_spin = self._seconds_spin(self.clip_group, 0.0, 100000.0, 0.05)
        self.duration_spin = self._seconds_spin(self.clip_group, 0.05, 100000.0, 0.05)
        self.in_spin = self._seconds_spin(self.clip_group, 0.0, 100000.0, 0.05)
        self.gain_spin = QDoubleSpinBox(self.clip_group)
        self.gain_spin.setRange(-60.0, 12.0)
        self.gain_spin.setSingleStep(0.5)
        self.gain_spin.setDecimals(1)
        self.gain_spin.setSuffix(" dB")
        self.fade_in_spin = self._seconds_spin(self.clip_group, 0.0, 60.0, 0.05)
        self.fade_out_spin = self._seconds_spin(self.clip_group, 0.0, 60.0, 0.05)
        self.intensity_spin = QDoubleSpinBox(self.clip_group)
        self.intensity_spin.setRange(0.0, 1.0)
        self.intensity_spin.setSingleStep(0.05)
        self.intensity_spin.setDecimals(2)
        self.pitch_spin = QDoubleSpinBox(self.clip_group)
        self.pitch_spin.setRange(-24.0, 24.0)
        self.pitch_spin.setSingleStep(1.0)
        self.pitch_spin.setDecimals(1)
        self.pitch_spin.setSuffix(" st")
        self.pitch_spin.setToolTip("Pitch shift in semitones (duration preserved; best for short sound effects)")
        self.loop_check = QCheckBox("Loop with crossfade", self.clip_group)

        form.addRow("Start", self.start_spin)
        form.addRow("Duration", self.duration_spin)
        form.addRow("Source in-point", self.in_spin)
        form.addRow("Volume", self.gain_spin)
        form.addRow("Fade in", self.fade_in_spin)
        form.addRow("Fade out", self.fade_out_spin)
        form.addRow("Intensity", self.intensity_spin)
        form.addRow("Pitch", self.pitch_spin)
        form.addRow("", self.loop_check)
        clip_layout.addLayout(form)

        grid = QGridLayout()
        grid.setSpacing(5)
        self.apply_clip_btn = QPushButton("Apply Changes", self.clip_group)
        self.apply_clip_btn.setProperty("class", "primary")
        self.preview_clip_btn = QPushButton("Preview Clip", self.clip_group)
        self.replace_clip_btn = QPushButton("Replace Asset…", self.clip_group)
        self.delete_clip_btn = QPushButton("Delete", self.clip_group)
        self.delete_clip_btn.setProperty("class", "danger")
        self.regenerate_btn = QPushButton("Regenerate Section", self.clip_group)
        self.regenerate_btn.setProperty("class", "accent")
        self.regenerate_btn.setToolTip("Re-plan this scene/section for the selected clip's track with a different library pick")
        grid.addWidget(self.apply_clip_btn, 0, 0)
        grid.addWidget(self.preview_clip_btn, 0, 1)
        grid.addWidget(self.replace_clip_btn, 1, 0)
        grid.addWidget(self.delete_clip_btn, 1, 1)
        grid.addWidget(self.regenerate_btn, 2, 0, 1, 2)
        clip_layout.addLayout(grid)
        layout.addWidget(self.clip_group)

        # ---------------------------------------------------- design group
        self.design_group = QGroupBox("Sound Design", content)
        design_layout = QVBoxLayout(self.design_group)
        design_layout.setSpacing(6)
        design_form = QFormLayout()
        design_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        design_form.setSpacing(5)
        self.preset_combo = QComboBox(self.design_group)
        for preset_id, name in design_preset_names():
            self.preset_combo.addItem(name, preset_id)
        self.mode_combo = QComboBox(self.design_group)
        self.mode_combo.addItem("Auto Mode — full automatic design", "auto")
        self.mode_combo.addItem("Director Mode — review recommendations", "director")
        self.mastering_combo = QComboBox(self.design_group)
        for preset_id, data in load_mastering_presets().items():
            self.mastering_combo.addItem(str(data.get("name", preset_id)), preset_id)
        self.target_spin = QDoubleSpinBox(self.design_group)
        self.target_spin.setRange(-40.0, -5.0)
        self.target_spin.setSingleStep(0.5)
        self.target_spin.setDecimals(1)
        self.target_spin.setSuffix(" LUFS")
        self.peak_spin = QDoubleSpinBox(self.design_group)
        self.peak_spin.setRange(-9.0, 0.0)
        self.peak_spin.setSingleStep(0.1)
        self.peak_spin.setDecimals(1)
        self.peak_spin.setSuffix(" dBTP")
        self.voice_check = QCheckBox("Enhance dialogue (voice processing)", self.design_group)
        design_form.addRow("Preset", self.preset_combo)
        design_form.addRow("Mode", self.mode_combo)
        design_form.addRow("Mastering", self.mastering_combo)
        design_form.addRow("Target loudness", self.target_spin)
        design_form.addRow("True peak ceiling", self.peak_spin)
        design_form.addRow("", self.voice_check)
        design_layout.addLayout(design_form)

        self.design_info = QLabel("Generate a sound design to edit voice and mastering settings.", self.design_group)
        self.design_info.setObjectName("Muted")
        self.design_info.setWordWrap(True)
        design_layout.addWidget(self.design_info)

        self.apply_design_btn = QPushButton("Apply Settings to Design", self.design_group)
        self.apply_design_btn.setProperty("class", "accent")
        self.apply_design_btn.setToolTip("Preset + Mode are used when you press Generate Sound Design. Mastering and voice settings apply to the current design immediately.")
        design_layout.addWidget(self.apply_design_btn)

        voice_row = QHBoxLayout()
        voice_row.setSpacing(5)
        self.voice_before_btn = QPushButton("Voice: Before", self.design_group)
        self.voice_after_btn = QPushButton("Voice: After", self.design_group)
        self.voice_before_btn.setToolTip("Play the first 30 s of the original dialogue")
        self.voice_after_btn.setToolTip("Play the first 30 s after the voice-enhancement chain")
        voice_row.addWidget(self.voice_before_btn)
        voice_row.addWidget(self.voice_after_btn)
        design_layout.addLayout(voice_row)
        layout.addWidget(self.design_group)
        layout.addStretch(1)

        # wiring
        self.apply_clip_btn.clicked.connect(self._on_apply_clip)
        self.preview_clip_btn.clicked.connect(lambda: self._clip_id and self.previewClipRequested.emit(self._clip_id))
        self.replace_clip_btn.clicked.connect(lambda: self._clip_id and self.replaceClipRequested.emit(self._clip_id))
        self.delete_clip_btn.clicked.connect(lambda: self._clip_id and self.deleteClipRequested.emit(self._clip_id))
        self.regenerate_btn.clicked.connect(self.regenerateRequested.emit)
        self.apply_design_btn.clicked.connect(self._on_apply_design)
        self.voice_before_btn.clicked.connect(lambda: self.voicePreviewRequested.emit(False))
        self.voice_after_btn.clicked.connect(lambda: self.voicePreviewRequested.emit(True))
        self.mastering_combo.currentIndexChanged.connect(self._on_mastering_changed)

        self._clip_widgets = [
            self.start_spin, self.duration_spin, self.in_spin, self.gain_spin, self.fade_in_spin,
            self.fade_out_spin, self.intensity_spin, self.pitch_spin, self.loop_check,
        ]
        self.set_clip(None)
        self.set_design(None)

    @staticmethod
    def _seconds_spin(parent, minimum: float, maximum: float, step: float) -> QDoubleSpinBox:
        spin = QDoubleSpinBox(parent)
        spin.setRange(minimum, maximum)
        spin.setSingleStep(step)
        spin.setDecimals(2)
        spin.setSuffix(" s")
        return spin

    # ------------------------------------------------------------ clip APIs
    def set_clip(self, clip) -> None:
        self._loading = True
        try:
            if clip is None:
                self._clip_id = ""
                self.name_label.setText("—")
                self.track_label.setText("—")
                self.clip_hint.setText("Select a clip on the timeline to edit its properties.")
                for widget in self._clip_widgets:
                    widget.setEnabled(False)
                self.apply_clip_btn.setEnabled(False)
                self.preview_clip_btn.setEnabled(False)
                self.replace_clip_btn.setEnabled(False)
                self.delete_clip_btn.setEnabled(False)
                self.regenerate_btn.setEnabled(False)
                return
            self._clip_id = clip.id
            is_dialogue = clip.role in DIALOGUE_ROLES
            self.name_label.setText(clip.name or clip.id)
            self.track_label.setText(clip.track)
            self.start_spin.setValue(float(clip.start))
            self.duration_spin.setValue(float(clip.duration))
            self.in_spin.setValue(float(clip.in_point))
            self.gain_spin.setValue(float(clip.gain_db))
            self.fade_in_spin.setValue(float(clip.fade_in))
            self.fade_out_spin.setValue(float(clip.fade_out))
            self.intensity_spin.setValue(float(clip.intensity))
            self.pitch_spin.setValue(float(clip.pitch_semitones))
            self.loop_check.setChecked(bool(clip.loop))
            for widget in self._clip_widgets:
                widget.setEnabled(not is_dialogue)
            self.apply_clip_btn.setEnabled(not is_dialogue)
            self.preview_clip_btn.setEnabled(True)
            self.replace_clip_btn.setEnabled(not is_dialogue)
            self.delete_clip_btn.setEnabled(not is_dialogue)
            self.regenerate_btn.setEnabled((not is_dialogue) and clip.track in ("A3", "A4", "A5", "A6"))
            self.clip_hint.setText(
                f"Editing '{clip.name or clip.id}' on {clip.track}."
                + (" Dialogue clips come from the video; change voice settings below." if is_dialogue else "")
            )
        finally:
            self._loading = False

    def _on_apply_clip(self) -> None:
        if not self._clip_id:
            return
        self.clipUpdateRequested.emit(self._clip_id, {
            "start": float(self.start_spin.value()),
            "duration": float(self.duration_spin.value()),
            "in_point": float(self.in_spin.value()),
            "gain_db": float(self.gain_spin.value()),
            "fade_in": float(self.fade_in_spin.value()),
            "fade_out": float(self.fade_out_spin.value()),
            "intensity": float(self.intensity_spin.value()),
            "pitch_semitones": float(self.pitch_spin.value()),
            "loop": bool(self.loop_check.isChecked()),
        })

    # ---------------------------------------------------------- design APIs
    def current_preset_id(self) -> str:
        return str(self.preset_combo.currentData() or "youtube_education")

    def current_mode(self) -> str:
        return str(self.mode_combo.currentData() or "auto")

    def set_voice_available(self, available: bool) -> None:
        self._voice_available = bool(available)
        self._update_design_buttons()

    def _update_design_buttons(self) -> None:
        has_design = self._design is not None
        self.apply_design_btn.setEnabled(has_design and not self._loading)
        self.voice_before_btn.setEnabled(self._voice_available)
        self.voice_after_btn.setEnabled(self._voice_available)

    def set_design(self, design) -> None:
        self._loading = True
        try:
            self._design = design
            if design is None:
                self.mode_combo.setCurrentIndex(0)
                self.voice_check.setChecked(True)
                preset_index = self.mastering_combo.findData("youtube")
                if preset_index >= 0:
                    self.mastering_combo.setCurrentIndex(preset_index)
                self._fill_mastering_spins("youtube")
                self.design_info.setText("Generate a sound design to edit voice and mastering settings.")
            else:
                index = self.preset_combo.findData(design.preset_id)
                if index >= 0:
                    self.preset_combo.setCurrentIndex(index)
                self.mode_combo.setCurrentIndex(0 if design.mode == "auto" else 1)
                self.voice_check.setChecked(bool(design.voice.enabled))
                preset_index = self.mastering_combo.findData(design.master.preset)
                if preset_index >= 0:
                    self.mastering_combo.setCurrentIndex(preset_index)
                self.target_spin.setValue(float(design.master.target_lufs if design.master.target_lufs is not None else -14.0))
                self.peak_spin.setValue(float(design.master.true_peak_db if design.master.true_peak_db is not None else -1.0))
                preset_name = self.preset_combo.currentText()
                self.design_info.setText(
                    f"Preset '{preset_name}' · {design.mode.title()} mode. "
                    "Preset/Mode are used when pressing Generate Sound Design; mastering and voice changes are applied to the current design when you press Apply."
                )
        finally:
            self._loading = False
        self._update_design_buttons()

    def _fill_mastering_spins(self, preset_id: str) -> None:
        data = get_mastering_preset(preset_id)
        self.target_spin.setValue(float(data.get("target_lufs", -14.0)))
        self.peak_spin.setValue(float(data.get("true_peak_db", -1.0)))

    def _on_mastering_changed(self, _index: int) -> None:
        if self._loading:
            return
        preset_id = str(self.mastering_combo.currentData() or "youtube")
        previous = self._loading
        self._loading = True
        try:
            self._fill_mastering_spins(preset_id)
        finally:
            self._loading = previous

    def _on_apply_design(self) -> None:
        if self._design is None:
            return
        self.designSettingsApplyRequested.emit({
            "preset_id": self.current_preset_id(),
            "mode": self.current_mode(),
            "voice_enabled": bool(self.voice_check.isChecked()),
            "mastering_preset": str(self.mastering_combo.currentData() or "youtube"),
            "target_lufs": float(clamp(self.target_spin.value(), -40.0, -5.0)),
            "true_peak_db": float(clamp(self.peak_spin.value(), -9.0, 0.0)),
        })

    def set_busy(self, busy: bool) -> None:
        self.setEnabled(not busy)
