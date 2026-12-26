"""Dialog collecting metadata when importing/ indexing audio library assets."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
)

CATEGORIES = {
    "music": ["", "cinematic", "emotional", "corporate", "documentary", "energetic", "dramatic", "suspense", "minimal", "inspirational", "comedy"],
    "sfx": ["", "transitions", "impacts", "ui", "real_world", "emotional"],
    "ambient": ["", "forest", "beach", "city", "office", "restaurant", "factory", "rain", "night", "wind", "indoor", "outdoor"],
}


class ImportMediaDialog(QDialog):
    def __init__(self, kind: str, summary: str, parent=None):
        super().__init__(parent)
        self.kind = kind
        self.setWindowTitle(f"Import {kind.upper()} into the library")
        self.setMinimumWidth(460)
        form = QFormLayout(self)
        form.setSpacing(8)
        kind_label = QLabel(kind.upper(), self)
        kind_label.setObjectName("Muted")
        form.addRow("Type", kind_label)
        summary_label = QLabel(summary, self)
        summary_label.setWordWrap(True)
        form.addRow("Selection", summary_label)

        self.category_combo = QComboBox(self)
        self.category_combo.setEditable(True)
        self.category_combo.addItems(CATEGORIES.get(kind, [""]))
        self.category_combo.setToolTip("Leave blank to let AI Audio Director infer the category from the filename and audio features.")
        form.addRow("Category", self.category_combo)

        self.tags_edit = QLineEdit(self)
        self.tags_edit.setPlaceholderText("comma, separated, tags (optional)")
        form.addRow("Tags", self.tags_edit)
        self.license_edit = QLineEdit(self)
        self.license_edit.setPlaceholderText("e.g. CC0, CC-BY 4.0, purchased royalty-free licence")
        form.addRow("License", self.license_edit)
        self.attribution_edit = QLineEdit(self)
        self.attribution_edit.setPlaceholderText("artist / source credit (preserved in reports)")
        form.addRow("Attribution", self.attribution_edit)
        self.loop_check = QCheckBox("Treat files as seamless loops", self)
        self.loop_check.setChecked(kind in ("ambient", "music"))
        form.addRow("", self.loop_check)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def options(self) -> dict:
        return {
            "category": self.category_combo.currentText().strip(),
            "tags": [t.strip() for t in self.tags_edit.text().split(",") if t.strip()],
            "license": self.license_edit.text().strip(),
            "attribution": self.attribution_edit.text().strip(),
            "loopable": bool(self.loop_check.isChecked()),
        }
