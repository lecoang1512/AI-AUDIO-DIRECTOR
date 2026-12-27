"""Right panel (phiên bản đơn giản): âm thanh gốc của video, thuộc tính clip đang chọn,
preset + mastering. Toàn bộ thao tác làm việc bằng nút bấm / ô số, không có kéo-thả."""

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
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.core.labels_vi import track_vi
from app.core.presets import design_preset_names, get_mastering_preset, load_mastering_presets
from app.core.util import clamp

DIALOGUE_ROLES = ("dialogue", "dialogue_processed")


class RightPanel(QFrame):
    dialogueSettingsApplyRequested = Signal(dict)   # {dialogue_enabled, voice_enabled, dialogue_gain_db}
    voicePreviewRequested = Signal(bool)            # True = giọng đã xử lý, False = giọng gốc
    stopAudioRequested = Signal()                   # dừng mọi âm thanh đang phát thử
    clipUpdateRequested = Signal(str, dict)
    previewClipRequested = Signal(str)
    deleteClipRequested = Signal(str)
    designSettingsApplyRequested = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Panel")
        self.setMinimumWidth(320)
        self.setMaximumWidth(430)
        self._clip_id = ""
        self._design = None
        self._loading = False
        self._has_audio = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll = scroll
        outer.addWidget(scroll)
        content = QWidget()
        content.setMinimumWidth(0)
        scroll.setWidget(content)
        self._content = content
        layout = QVBoxLayout(content)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        title = QLabel("PROPERTIES", content)
        title.setObjectName("PanelTitle")
        layout.addWidget(title)

        # ============================================ ÂM THANH GỐC CỦA VIDEO
        self.audio_group = QGroupBox("Âm thanh gốc của video", content)
        audio_layout = QVBoxLayout(self.audio_group)
        audio_layout.setSpacing(6)
        self.audio_hint = QLabel(
            "Giọng nói lấy từ chính video. Bỏ tick 'Dùng tiếng gốc' để tắt hẳn giọng (chỉ còn nhạc/hiệu ứng); "
            "bật 'Tăng cường giọng bằng AI' để khử ồn/ù, nén và chuẩn hoá âm lượng.",
            self.audio_group,
        )
        self.audio_hint.setObjectName("Muted")
        self.audio_hint.setWordWrap(True)
        audio_layout.addWidget(self.audio_hint)
        self.dialogue_check = QCheckBox("Dùng tiếng gốc của video (giọng nói)", self.audio_group)
        self.voice_check = QCheckBox("Tăng cường giọng nói bằng AI", self.audio_group)
        audio_layout.addWidget(self.dialogue_check)
        audio_layout.addWidget(self.voice_check)
        gain_form = QFormLayout()
        gain_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        self.dialogue_gain_spin = QDoubleSpinBox(self.audio_group)
        self.dialogue_gain_spin.setRange(-24.0, 12.0)
        self.dialogue_gain_spin.setSingleStep(0.5)
        self.dialogue_gain_spin.setDecimals(1)
        self.dialogue_gain_spin.setSuffix(" dB")
        self.dialogue_gain_spin.setToolTip("Tăng/giảm âm lượng giọng nói gốc của video (tối đa +12 dB, giảm tối đa -24 dB)")
        gain_form.addRow("Âm lượng giọng gốc", self.dialogue_gain_spin)
        audio_layout.addLayout(gain_form)
        voice_row = QHBoxLayout()
        voice_row.setSpacing(5)
        self.voice_before_btn = QPushButton("Nghe giọng gốc", self.audio_group)
        self.voice_after_btn = QPushButton("Nghe giọng đã xử lý", self.audio_group)
        self.voice_before_btn.setToolTip("Phát 30 giây âm thanh gốc, bắt đầu từ vị trí playhead trên timeline")
        self.voice_after_btn.setToolTip("Phát 30 giây sau khi tăng cường giọng bằng AI, bắt đầu từ vị trí playhead trên timeline")
        voice_row.addWidget(self.voice_before_btn)
        voice_row.addWidget(self.voice_after_btn)
        audio_layout.addLayout(voice_row)
        self.voice_info_label = QLabel("", self.audio_group)
        self.voice_info_label.setObjectName("Muted")
        self.voice_info_label.setWordWrap(True)
        self.voice_info_label.setToolTip(
            "Kết quả nghe thử giọng gần nhất: độ lớn trước/sau khi xử lý, nền ồn, lọc ù và dòng nào (A1/A2) đang được dùng trong bản mix."
        )
        audio_layout.addWidget(self.voice_info_label)
        self.apply_dialogue_btn = QPushButton("Áp dụng âm thanh gốc", self.audio_group)
        self.apply_dialogue_btn.setProperty("class", "accent")
        self.apply_dialogue_btn.setToolTip("Lưu lựa chọn bật/tắt tiếng gốc, tăng cường giọng và âm lượng vào thiết kế hiện tại")
        self.stop_audio_btn = QPushButton("■ Dừng phát", self.audio_group)
        self.stop_audio_btn.setFixedWidth(96)
        self.stop_audio_btn.setToolTip("Dừng mọi âm thanh đang phát thử (giọng gốc, clip, nhạc nền, SFX, ambient)")
        audio_btn_row = QHBoxLayout()
        audio_btn_row.setSpacing(5)
        audio_btn_row.addWidget(self.apply_dialogue_btn, 1)
        audio_btn_row.addWidget(self.stop_audio_btn)
        audio_layout.addLayout(audio_btn_row)
        layout.addWidget(self.audio_group)

        # ================================================ CLIP ĐANG CHỌN
        self.clip_group = QGroupBox("Clip đang chọn", content)
        clip_layout = QVBoxLayout(self.clip_group)
        clip_layout.setSpacing(6)
        self.clip_hint = QLabel("Chọn một clip trong bảng clip hoặc trên timeline để chỉnh sửa.", self.clip_group)
        self.clip_hint.setObjectName("Muted")
        self.clip_hint.setWordWrap(True)
        clip_layout.addWidget(self.clip_hint)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setSpacing(5)
        self.name_label = QLabel("—", self.clip_group)
        self.name_label.setWordWrap(True)
        self.track_label = QLabel("—", self.clip_group)
        form.addRow("Âm thanh", self.name_label)
        form.addRow("Track", self.track_label)
        self.start_spin = self._seconds_spin(self.clip_group, 0.0, 100000.0)
        self.duration_spin = self._seconds_spin(self.clip_group, 0.05, 100000.0)
        self.gain_spin = QDoubleSpinBox(self.clip_group)
        self.gain_spin.setRange(-60.0, 12.0)
        self.gain_spin.setSingleStep(0.5)
        self.gain_spin.setDecimals(1)
        self.gain_spin.setSuffix(" dB")
        self.fade_in_spin = self._seconds_spin(self.clip_group, 0.0, 60.0)
        self.fade_out_spin = self._seconds_spin(self.clip_group, 0.0, 60.0)
        form.addRow("Bắt đầu", self.start_spin)
        form.addRow("Thời lượng", self.duration_spin)
        form.addRow("Âm lượng", self.gain_spin)
        form.addRow("Fade vào", self.fade_in_spin)
        form.addRow("Fade ra", self.fade_out_spin)
        clip_layout.addLayout(form)
        grid = QGridLayout()
        grid.setSpacing(5)
        self.apply_clip_btn = QPushButton("Áp dụng thay đổi", self.clip_group)
        self.apply_clip_btn.setProperty("class", "primary")
        self.preview_clip_btn = QPushButton("Nghe thử clip", self.clip_group)
        self.delete_clip_btn = QPushButton("Xoá clip", self.clip_group)
        self.delete_clip_btn.setProperty("class", "danger")
        grid.addWidget(self.apply_clip_btn, 0, 0)
        grid.addWidget(self.preview_clip_btn, 0, 1)
        grid.addWidget(self.delete_clip_btn, 1, 0, 1, 2)
        clip_layout.addLayout(grid)
        layout.addWidget(self.clip_group)

        # ============================================ THIẾT KẾ ÂM THANH
        self.design_group = QGroupBox("Thiết kế âm thanh", content)
        design_layout = QVBoxLayout(self.design_group)
        design_layout.setSpacing(6)
        design_form = QFormLayout()
        design_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        design_form.setSpacing(5)
        self.preset_combo = QComboBox(self.design_group)
        for preset_id, name in design_preset_names():
            self.preset_combo.addItem(name, preset_id)
        self.mastering_combo = QComboBox(self.design_group)
        for preset_id, data in load_mastering_presets().items():
            self.mastering_combo.addItem(str(data.get("name", preset_id)), preset_id)
        for combo in (self.preset_combo, self.mastering_combo):
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(6)
            combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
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
        design_form.addRow("Preset", self.preset_combo)
        design_form.addRow("Mastering", self.mastering_combo)
        design_form.addRow("Loudness mục tiêu", self.target_spin)
        design_form.addRow("Trần true-peak", self.peak_spin)
        design_layout.addLayout(design_form)
        self.design_info = QLabel("Chưa có thiết kế âm thanh. Hãy Analyze Video rồi bấm Generate Sound Design.", self.design_group)
        self.design_info.setObjectName("Muted")
        self.design_info.setWordWrap(True)
        design_layout.addWidget(self.design_info)
        self.apply_design_btn = QPushButton("Áp dụng cài đặt", self.design_group)
        self.apply_design_btn.setProperty("class", "accent")
        self.apply_design_btn.setToolTip(
            "Preset được dùng khi bấm Generate Sound Design; mastering áp dụng ngay cho thiết kế hiện tại."
        )
        design_layout.addWidget(self.apply_design_btn)
        layout.addWidget(self.design_group)
        layout.addStretch(1)

        for spin in (
            self.dialogue_gain_spin, self.start_spin, self.duration_spin, self.gain_spin,
            self.fade_in_spin, self.fade_out_spin, self.target_spin, self.peak_spin,
        ):
            spin.setMinimumWidth(92)
            spin.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        # giữ nội dung đúng bằng bề rộng khung nhìn → không bao giờ bị cắt ngang
        self._scroll.verticalScrollBar().rangeChanged.connect(self._fit_content_width)

        # wiring
        self.apply_dialogue_btn.clicked.connect(self._on_apply_dialogue)
        self.stop_audio_btn.clicked.connect(self.stopAudioRequested.emit)
        self.voice_before_btn.clicked.connect(lambda: self.voicePreviewRequested.emit(False))
        self.voice_after_btn.clicked.connect(lambda: self.voicePreviewRequested.emit(True))
        self.apply_clip_btn.clicked.connect(self._on_apply_clip)
        self.preview_clip_btn.clicked.connect(lambda: self._clip_id and self.previewClipRequested.emit(self._clip_id))
        self.delete_clip_btn.clicked.connect(lambda: self._clip_id and self.deleteClipRequested.emit(self._clip_id))
        self.apply_design_btn.clicked.connect(self._on_apply_design)
        self.mastering_combo.currentIndexChanged.connect(self._on_mastering_changed)

        self._clip_widgets = [self.start_spin, self.duration_spin, self.gain_spin, self.fade_in_spin, self.fade_out_spin]
        self.set_clip(None)
        self.set_design(None)

    @staticmethod
    def _seconds_spin(parent, minimum: float, maximum: float) -> QDoubleSpinBox:
        spin = QDoubleSpinBox(parent)
        spin.setRange(minimum, maximum)
        spin.setSingleStep(0.05)
        spin.setDecimals(2)
        spin.setSuffix(" s")
        spin.setMinimumWidth(92)
        spin.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        return spin

    # ---------------------------------------------------- âm thanh gốc
    def _update_audio_buttons(self) -> None:
        has_design = self._design is not None
        can_play = self._has_audio
        self.apply_dialogue_btn.setEnabled(has_design and not self._loading)
        self.voice_before_btn.setEnabled(can_play)
        self.voice_after_btn.setEnabled(can_play and has_design)
        self.dialogue_check.setEnabled(has_design and not self._loading)
        self.voice_check.setEnabled(has_design and not self._loading)
        self.dialogue_gain_spin.setEnabled(has_design and not self._loading)

    def set_has_audio(self, has_audio: bool) -> None:
        self._has_audio = bool(has_audio)
        self._update_audio_buttons()

    def _on_apply_dialogue(self) -> None:
        if self._design is None:
            return
        self.dialogueSettingsApplyRequested.emit({
            "dialogue_enabled": bool(self.dialogue_check.isChecked()),
            "voice_enabled": bool(self.voice_check.isChecked()),
            "dialogue_gain_db": float(clamp(self.dialogue_gain_spin.value(), -24.0, 12.0)),
        })

    # ---------------------------------------------------------- clip APIs
    def set_clip(self, clip) -> None:
        self._loading = True
        try:
            if clip is None:
                self._clip_id = ""
                self.name_label.setText("—")
                self.track_label.setText("—")
                self.clip_hint.setText("Chọn một clip trong bảng clip hoặc trên timeline để chỉnh sửa.")
                for widget in self._clip_widgets:
                    widget.setEnabled(False)
                self.apply_clip_btn.setEnabled(False)
                self.preview_clip_btn.setEnabled(False)
                self.delete_clip_btn.setEnabled(False)
                return
            self._clip_id = clip.id
            is_dialogue = clip.role in DIALOGUE_ROLES
            self.name_label.setText(clip.name or clip.id)
            self.track_label.setText(track_vi(clip.track))
            self.start_spin.setValue(float(clip.start))
            self.duration_spin.setValue(float(clip.duration))
            self.gain_spin.setValue(float(clip.gain_db))
            self.fade_in_spin.setValue(float(clip.fade_in))
            self.fade_out_spin.setValue(float(clip.fade_out))
            for widget in self._clip_widgets:
                widget.setEnabled(True)
            self.apply_clip_btn.setEnabled(True)
            self.preview_clip_btn.setEnabled(True)
            self.delete_clip_btn.setEnabled(True)
            hint = f"Đang chọn: '{clip.name or clip.id}' — {track_vi(clip.track)}."
            if is_dialogue:
                hint += (
                    " Đây là âm thanh gốc của video — kéo mép clip trên timeline để cắt/dời; "
                    "bật/tắt và âm lượng tổng ở mục 'Âm thanh gốc của video' phía trên."
                )
            self.clip_hint.setText(hint)
        finally:
            self._loading = False

    def _on_apply_clip(self) -> None:
        if not self._clip_id:
            return
        self.clipUpdateRequested.emit(self._clip_id, {
            "start": float(self.start_spin.value()),
            "duration": float(self.duration_spin.value()),
            "gain_db": float(self.gain_spin.value()),
            "fade_in": float(self.fade_in_spin.value()),
            "fade_out": float(self.fade_out_spin.value()),
        })

    def set_voice_preview_info(self, text: str) -> None:
        """Hiển thị kết quả so sánh giọng gốc / giọng đã xử lý sau khi bấm nghe thử."""
        self.voice_info_label.setText(text or "")

    # ---------------------------------------------------------- design APIs
    def current_preset_id(self) -> str:
        return str(self.preset_combo.currentData() or "youtube_education")

    def set_design(self, design) -> None:
        self._loading = True
        try:
            self._design = design
            if design is None:
                self.dialogue_check.setChecked(True)
                self.voice_check.setChecked(True)
                self.dialogue_gain_spin.setValue(0.0)
                self.voice_info_label.setText("")
                self.mode_default_preset()
                self._fill_mastering_spins("youtube")
                self.design_info.setText("Chưa có thiết kế âm thanh. Hãy Analyze Video rồi bấm Generate Sound Design.")
            else:
                stats = design.stats or {}
                self.dialogue_check.setChecked(bool(stats.get("dialogue_enabled", True)))
                self.voice_check.setChecked(bool(design.voice.enabled))
                self.dialogue_gain_spin.setValue(float(stats.get("dialogue_gain_db", 0.0) or 0.0))
                index = self.preset_combo.findData(design.preset_id)
                if index >= 0:
                    self.preset_combo.setCurrentIndex(index)
                preset_index = self.mastering_combo.findData(design.master.preset)
                if preset_index >= 0:
                    self.mastering_combo.setCurrentIndex(preset_index)
                self.target_spin.setValue(float(design.master.target_lufs if design.master.target_lufs is not None else -14.0))
                self.peak_spin.setValue(float(design.master.true_peak_db if design.master.true_peak_db is not None else -1.0))
                self.design_info.setText(
                    f"Preset '{self.preset_combo.currentText()}' · {len(design.clips)} clip. "
                    "Đổi Preset rồi bấm Generate Sound Design để tạo lại các clip; nút 'Áp dụng cài đặt' áp dụng mastering ngay."
                )
        finally:
            self._loading = False
        self.apply_design_btn.setEnabled(self._design is not None)
        self._update_audio_buttons()

    def mode_default_preset(self) -> None:
        index = self.preset_combo.findData("youtube_education")
        if index >= 0:
            self.preset_combo.setCurrentIndex(index)

    def _fill_mastering_spins(self, preset_id: str) -> None:
        data = get_mastering_preset(preset_id)
        self.target_spin.setValue(float(data.get("target_lufs", -14.0)))
        self.peak_spin.setValue(float(data.get("true_peak_db", -1.0)))

    def _on_mastering_changed(self, _index: int) -> None:
        if self._loading:
            return
        preset_id = str(self.mastering_combo.currentData() or "youtube")
        self._loading = True
        try:
            self._fill_mastering_spins(preset_id)
        finally:
            self._loading = False

    def _on_apply_design(self) -> None:
        if self._design is None:
            return
        self.designSettingsApplyRequested.emit({
            "preset_id": self.current_preset_id(),
            "mode": "auto",
            "mastering_preset": str(self.mastering_combo.currentData() or "youtube"),
            "target_lufs": float(clamp(self.target_spin.value(), -40.0, -5.0)),
            "true_peak_db": float(clamp(self.peak_spin.value(), -9.0, 0.0)),
        })

    def set_busy(self, busy: bool) -> None:
        self.setEnabled(not busy)

    # ---------------------------------------------------------- layout giữ khung
    def _fit_content_width(self, *_args) -> None:
        width = self._scroll.viewport().width()
        if width > 0 and self._content.width() != width:
            self._content.setFixedWidth(width)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._fit_content_width()
