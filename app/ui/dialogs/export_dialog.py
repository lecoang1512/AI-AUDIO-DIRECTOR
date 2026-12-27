"""Export dialog: choose the output folder, package contents and optional final video."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSlider,
    QVBoxLayout,
)

from app.core.util import format_clock
from app.exporters.video_export import (
    DEFAULT_BITRATE_MBPS,
    DEFAULT_RESOLUTION,
    MAX_BITRATE_MBPS,
    MIN_BITRATE_MBPS,
    VIDEO_RESOLUTION_LABELS,
    VIDEO_RESOLUTIONS,
    clamp_bitrate,
    estimate_size_mb,
    normalize_resolution,
)


class ExportDialog(QDialog):
    def __init__(self, default_dir: str, parent=None, duration_seconds: float = 0.0):
        super().__init__(parent)
        self._duration = max(0.0, float(duration_seconds or 0.0))
        self.setWindowTitle("Export package (Premiere + final video)")
        self.setMinimumWidth(600)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(8)

        row = QHBoxLayout()
        self.dir_edit = QLineEdit(default_dir, self)
        browse = QPushButton("Browse…", self)
        browse.clicked.connect(self._browse)
        row.addWidget(self.dir_edit, 1)
        row.addWidget(browse)
        form.addRow("Output folder", row)

        self.stems_check = QCheckBox("Separate stems: dialogue (raw + voice processed), music, SFX, ambient, cinematic", self)
        self.stems_check.setChecked(True)
        self.assets_check = QCheckBox("Copy the source audio assets used in the design into the package", self)
        self.assets_check.setChecked(True)
        self.xml_check = QCheckBox("Premiere-ready timeline XML (FCP7 xmeml, imported by Adobe Premiere Pro)", self)
        self.xml_check.setChecked(True)
        self.reports_check = QCheckBox("Sound design report, QC report, loudness report and licensing info", self)
        self.reports_check.setChecked(True)
        self.zip_check = QCheckBox("Also create a .zip archive of the package", self)
        self.zip_check.setChecked(True)
        self.qc_check = QCheckBox("Run quality control before export", self)
        self.qc_check.setChecked(True)
        for check in (self.stems_check, self.assets_check, self.xml_check, self.reports_check, self.zip_check, self.qc_check):
            form.addRow("", check)

        # ---- final video (original picture + mastered mix) --------------------
        self.video_check = QCheckBox("Xuất luôn video hoàn chỉnh (video gốc + bản mix cuối → MP4 H.264/AAC)", self)
        self.video_check.setChecked(False)
        form.addRow("", self.video_check)

        self.res_combo = QComboBox(self)
        for key in VIDEO_RESOLUTIONS:
            self.res_combo.addItem(VIDEO_RESOLUTION_LABELS.get(key, key), key)
        index = self.res_combo.findData(normalize_resolution(DEFAULT_RESOLUTION))
        if index >= 0:
            self.res_combo.setCurrentIndex(index)
        form.addRow("Độ phân giải video", self.res_combo)

        bitrate_row = QHBoxLayout()
        self.bitrate_slider = QSlider(Qt.Orientation.Horizontal, self)
        self.bitrate_slider.setRange(int(MIN_BITRATE_MBPS), int(MAX_BITRATE_MBPS))
        self.bitrate_slider.setSingleStep(1)
        self.bitrate_slider.setPageStep(5)
        self.bitrate_slider.setTickInterval(10)
        self.bitrate_slider.setTickPosition(QSlider.TickPosition.TicksBelow)
        self.bitrate_slider.setValue(int(DEFAULT_BITRATE_MBPS))
        self.bitrate_value = QLabel(f"{DEFAULT_BITRATE_MBPS:g} Mbps", self)
        self.bitrate_value.setMinimumWidth(84)
        bitrate_row.addWidget(self.bitrate_slider, 1)
        bitrate_row.addWidget(self.bitrate_value)
        form.addRow("Bitrate video (10–80 Mbps)", bitrate_row)

        self.video_note = QLabel("", self)
        self.video_note.setObjectName("Muted")
        self.video_note.setWordWrap(True)
        form.addRow("", self.video_note)

        self.video_check.toggled.connect(self._update_video_controls)
        self.res_combo.currentIndexChanged.connect(self._update_video_controls)
        self.bitrate_slider.valueChanged.connect(self._update_video_controls)
        layout.addLayout(form)

        note = QLabel(
            "Outputs are written to a new folder '<project>_Premiere_Package' (an existing package is never overwritten). "
            "The original video and source audio are never modified. Stems include gain, fades, automation and ducking; "
            "the final mix additionally includes mastering gain and true-peak limiting. "
            "Video hoàn chỉnh (nếu chọn) nằm ở Final_Video/ với hình từ video gốc (re-encode) và tiếng là bản mix cuối.",
            self,
        )
        note.setObjectName("Muted")
        note.setWordWrap(True)
        layout.addWidget(note)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        if ok_button is not None:
            ok_button.setText("Export")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._update_video_controls()

    # ------------------------------------------------------------------ video
    def _update_video_controls(self, *_args) -> None:
        enabled = bool(self.video_check.isChecked())
        self.res_combo.setEnabled(enabled)
        self.bitrate_slider.setEnabled(enabled)
        res = self.selected_resolution()
        mbps = self.selected_bitrate_mbps()
        self.bitrate_value.setText(f"{mbps:g} Mbps")
        if not enabled:
            self.video_note.setText("Chưa chọn xuất video (chỉ xuất gói Premiere).")
            return
        size_mb = estimate_size_mb(self._duration, mbps)
        dur = f" cho video {format_clock(self._duration)}" if self._duration > 0 else ""
        size = f"~ {size_mb:.0f} MB" if size_mb >= 1 else "~ < 1 MB"
        self.video_note.setText(
            f"MP4 · {VIDEO_RESOLUTION_LABELS.get(res, res)} · {mbps:g} Mbps · AAC 320 kbps · dung lượng ước tính {size}{dur}."
        )

    def selected_resolution(self) -> str:
        return normalize_resolution(self.res_combo.currentData() or DEFAULT_RESOLUTION)

    def selected_bitrate_mbps(self) -> float:
        return clamp_bitrate(self.bitrate_slider.value())

    def _browse(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Choose export folder", self.dir_edit.text() or "")
        if folder:
            self.dir_edit.setText(folder)

    def selected_dir(self) -> str:
        return self.dir_edit.text().strip()

    def options(self) -> dict:
        return {
            "include_stems": bool(self.stems_check.isChecked()),
            "include_assets": bool(self.assets_check.isChecked()),
            "include_premiere_xml": bool(self.xml_check.isChecked()),
            "include_reports": bool(self.reports_check.isChecked()),
            "include_zip": bool(self.zip_check.isChecked()),
            "run_qc": bool(self.qc_check.isChecked()),
            "export_video": bool(self.video_check.isChecked()),
            "video_resolution": self.selected_resolution(),
            "video_bitrate_mbps": self.selected_bitrate_mbps(),
        }
