"""Visual theme for the AI Audio Director desktop UI (dark studio look)."""

from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

COLORS = {
    "bg": "#0d1117",
    "panel": "#131a22",
    "panel_alt": "#17202a",
    "raised": "#1f2a36",
    "border": "#2a3644",
    "text": "#e6edf3",
    "muted": "#8b98a5",
    "accent": "#f5a623",
    "accent_dark": "#14181d",
    "teal": "#3dd6c6",
    "danger": "#ef5350",
    "ok": "#4caf7a",
    "warning": "#f2c14e",
    "track_dialogue": "#4f83cc",
    "track_voice": "#3dd6c6",
    "track_music": "#9b6bff",
    "track_sfx": "#f5a623",
    "track_ambient": "#4caf7a",
    "track_cinematic": "#ef6c8b",
}

TRACK_COLORS = {
    "A1": COLORS["track_dialogue"],
    "A2": COLORS["track_voice"],
    "A3": COLORS["track_music"],
    "A4": COLORS["track_sfx"],
    "A5": COLORS["track_ambient"],
    "A6": COLORS["track_cinematic"],
}

TRACK_SHORT_LABELS = {
    "A1": "A1 · Dialogue",
    "A2": "A2 · Voice",
    "A3": "A3 · Music",
    "A4": "A4 · SFX",
    "A5": "A5 · Ambient",
    "A6": "A6 · Cinematic",
}

STYLESHEET = """
QMainWindow, QDialog { background: #0d1117; }
QWidget { color: #e6edf3; font-size: 13px; }
QFrame#Panel, QWidget#Panel { background: #131a22; border: 1px solid #2a3644; border-radius: 8px; }
QLabel#PanelTitle { color: #8b98a5; font-weight: 700; font-size: 11px; letter-spacing: 1px; }
QLabel#Muted { color: #8b98a5; }
QLabel#VideoInfo { background: #0f151c; border: 1px solid #2a3644; border-radius: 6px; padding: 8px; }
QLabel#Timecode { font-family: Consolas, "Courier New", monospace; color: #3dd6c6; }
QFrame#VideoStage { background: #05080c; border: 1px solid #2a3644; border-radius: 6px; }
QFrame#VideoControls { background: #101720; border: 1px solid #2a3644; border-top: none; border-bottom-left-radius: 6px; border-bottom-right-radius: 6px; }
QPushButton { background: #1f2a36; border: 1px solid #2a3644; border-radius: 6px; padding: 6px 10px; }
QPushButton:hover { background: #273545; border-color: #3a4a5c; }
QPushButton:pressed { background: #18212b; }
QPushButton:disabled { color: #5b6773; background: #161d26; border-color: #1f2a36; }
QPushButton[class="primary"] { background: #f5a623; color: #14181d; border: 1px solid #f5a623; font-weight: 700; }
QPushButton[class="primary"]:hover { background: #ffb944; }
QPushButton[class="primary"]:disabled { background: #4a3d24; color: #8f8064; border-color: #4a3d24; }
QPushButton[class="accent"] { background: #123f3b; color: #3dd6c6; border: 1px solid #1f6b64; font-weight: 700; }
QPushButton[class="accent"]:hover { background: #185551; }
QPushButton[class="accent"]:disabled { background: #16282a; color: #4d6a67; border-color: #1c3436; }
QPushButton[class="danger"] { color: #ef5350; border-color: #5c2a2a; }
QPushButton[class="danger"]:hover { background: #3a1f1f; }
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox { background: #0d131a; border: 1px solid #2a3644; border-radius: 5px; padding: 4px 6px; selection-background-color: #f5a623; selection-color: #14181d; }
QComboBox QAbstractItemView { background: #131a22; border: 1px solid #2a3644; selection-background-color: #273545; }
QListWidget, QTableWidget, QTextBrowser { background: #0f151c; border: 1px solid #2a3644; border-radius: 6px; alternate-background-color: #121a22; }
QListWidget::item { padding: 5px 6px; border-bottom: 1px solid #18212b; }
QListWidget::item:selected, QTableWidget::item:selected { background: #1f3347; color: #e6edf3; }
QHeaderView::section { background: #131a22; color: #8b98a5; border: none; border-bottom: 1px solid #2a3644; padding: 5px; font-weight: 600; }
QTabWidget::pane { border: 1px solid #2a3644; border-radius: 6px; top: -1px; }
QTabBar::tab { background: transparent; color: #8b98a5; padding: 6px 12px; border-bottom: 2px solid transparent; }
QTabBar::tab:selected { color: #e6edf3; border-bottom: 2px solid #f5a623; }
QGroupBox { border: 1px solid #2a3644; border-radius: 6px; margin-top: 14px; padding-top: 10px; font-weight: 600; color: #8b98a5; }
QGroupBox::title { subcontrol-origin: margin; left: 8px; padding: 0 4px; }
QSlider::groove:horizontal { height: 4px; background: #2a3644; border-radius: 2px; }
QSlider::handle:horizontal { background: #f5a623; width: 12px; margin: -5px 0; border-radius: 6px; }
QProgressBar { border: 1px solid #2a3644; border-radius: 5px; text-align: center; background: #0f151c; max-height: 14px; }
QProgressBar::chunk { background: #f5a623; border-radius: 4px; }
QScrollArea { border: none; background: transparent; }
QScrollBar:vertical { background: transparent; width: 10px; }
QScrollBar::handle:vertical { background: #2a3644; border-radius: 5px; min-height: 24px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { background: transparent; height: 10px; }
QScrollBar::handle:horizontal { background: #2a3644; border-radius: 5px; min-width: 24px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QToolBar { background: #0f151c; border: none; border-bottom: 1px solid #2a3644; spacing: 4px; padding: 4px 8px; }
QToolButton { color: #e6edf3; padding: 5px 9px; border-radius: 5px; }
QToolButton:hover { background: #1f2a36; }
QToolButton:disabled { color: #5b6773; }
QStatusBar { background: #0f151c; color: #8b98a5; border-top: 1px solid #2a3644; }
QSplitter::handle { background: #0d1117; }
QSplitter::handle:horizontal { width: 4px; }
QSplitter::handle:vertical { height: 4px; }
QMenu { background: #131a22; border: 1px solid #2a3644; }
QMenu::item { padding: 5px 18px; }
QMenu::item:selected { background: #273545; }
QMenu::separator { height: 1px; background: #2a3644; margin: 4px 8px; }
QCheckBox { spacing: 6px; }
QToolTip { background: #1f2a36; color: #e6edf3; border: 1px solid #2a3644; padding: 4px; }
"""


def apply_theme(app: QApplication) -> None:
    """Apply the Fusion style, a dark palette and the studio stylesheet."""
    try:
        app.setStyle("Fusion")
    except Exception:  # pragma: no cover
        pass
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(COLORS["bg"]))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(COLORS["text"]))
    palette.setColor(QPalette.ColorRole.Base, QColor("#0f151c"))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#121a22"))
    palette.setColor(QPalette.ColorRole.Text, QColor(COLORS["text"]))
    palette.setColor(QPalette.ColorRole.Button, QColor(COLORS["raised"]))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(COLORS["text"]))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(COLORS["accent"]))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor(COLORS["accent_dark"]))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(COLORS["raised"]))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor(COLORS["text"]))
    app.setPalette(palette)
    app.setStyleSheet(STYLESHEET)


def font(point_size: int = 10, bold: bool = False, mono: bool = False) -> QFont:
    f = QFont()
    if mono:
        f.setFamilies(["Consolas", "JetBrains Mono", "Menlo", "DejaVu Sans Mono", "Courier New"])
        f.setStyleHint(QFont.StyleHint.Monospace)
    else:
        f.setFamilies(["Segoe UI", "Inter", "Helvetica Neue", "DejaVu Sans", "Arial"])
    f.setPointSize(point_size)
    f.setBold(bold)
    return f
