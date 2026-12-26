"""AI Audio Director desktop application entry point.

Run with::

    python -m app.main            (or "python -m app")
    python -m app.main project.aadproj
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from app.version import APP_NAME, __version__


def _parse_args(argv):
    parser = argparse.ArgumentParser(prog="ai-audio-director", description=f"{APP_NAME} desktop application")
    parser.add_argument("project", nargs="?", default=None, help="optional .aadproj project file to open on start")
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = _parse_args(sys.argv[1:] if argv is None else argv)
    try:
        from PySide6.QtWidgets import QApplication
    except Exception as exc:  # pragma: no cover - depends on optional GUI dependency
        print(
            "PySide6 is required for the desktop interface.\n"
            "Install the dependencies first:  pip install -r requirements.txt\n"
            f"Details: {exc}",
            file=sys.stderr,
        )
        return 1

    from app.core.config import AppConfig
    from app.ui.main_window import MainWindow
    from app.ui.theme import apply_theme

    config = AppConfig.load()
    config.ensure_dirs()
    try:
        logging.basicConfig(
            filename=str(Path(config.log_dir) / "app.log"), level=logging.INFO,
            format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        )
    except OSError:  # pragma: no cover
        pass

    app = QApplication([sys.argv[0]])
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setOrganizationName("AI Audio Director")
    icon_path = Path(__file__).resolve().parents[1] / "assets" / "icons" / "app_icon.svg"
    if icon_path.is_file():
        try:
            from PySide6.QtGui import QIcon

            app.setWindowIcon(QIcon(str(icon_path)))
        except Exception:  # pragma: no cover
            pass
    apply_theme(app)

    window = MainWindow(config)
    window.show()
    if args.project and Path(args.project).is_file():
        window.open_project_file(args.project)
    return int(app.exec())


if __name__ == "__main__":
    raise SystemExit(main())
