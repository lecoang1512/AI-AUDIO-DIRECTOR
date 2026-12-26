"""Entry point for the PyInstaller builds (Windows / macOS / Linux).

When frozen, Finder / Explorer may pass platform arguments (e.g. ``-psn_0_…``);
only a real ``.aadproj`` path is forwarded to the application.
"""

from __future__ import annotations

import sys

from app.main import main


def _run() -> int:
    if getattr(sys, "frozen", False):
        projects = [a for a in sys.argv[1:] if not a.startswith("-") and a.lower().endswith(".aadproj")]
        return main(projects or [])
    return main()


if __name__ == "__main__":
    raise SystemExit(_run())
