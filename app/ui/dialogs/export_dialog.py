"""Export dialog: choose the output folder and package contents."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)


class ExportDialog(QDialog):
    def __init__(self, default_dir: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Export Premiere-ready package")
        self.setMinimumWidth(560)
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
        layout.addLayout(form)

        note = QLabel(
            "Outputs are written to a new folder '<project>_Premiere_Package' (an existing package is never overwritten). "
            "The original video and source audio are never modified. Stems include gain, fades, automation and ducking; "
            "the final mix additionally includes mastering gain and true-peak limiting.",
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
        }
