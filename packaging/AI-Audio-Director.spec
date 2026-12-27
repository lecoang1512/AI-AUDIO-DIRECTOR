# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for AI Audio Director (Windows / macOS / Linux, one-folder mode).

Build (from the project root, inside the build venv)::

    pip install -r requirements.txt -r requirements-build.txt
    pyinstaller --noconfirm --clean packaging/AI-Audio-Director.spec

Outputs::

    Windows/Linux : dist/AI Audio Director/AI Audio Director(.exe)
    macOS         : dist/AI Audio Director.app

FFmpeg/FFprobe are NOT bundled: install FFmpeg separately (winget / brew) or set
their paths in Settings → Paths & Data.
"""

import importlib.util
import re
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = Path(SPECPATH).resolve().parent  # project root (this file lives in packaging/)
APP_NAME = "AI Audio Director"

_version_text = (ROOT / "app" / "version.py").read_text(encoding="utf-8")
_match = re.search(r'__version__\s*=\s*"([^"]+)"', _version_text)
APP_VERSION = _match.group(1) if _match else "0.0.0"

ICON_ICO = ROOT / "assets" / "icons" / "app_icon.ico"
ICON_ICNS = ROOT / "assets" / "icons" / "app_icon.icns"
EXE_ICON = str(ICON_ICO) if sys.platform == "win32" and ICON_ICO.is_file() else None
BUNDLE_ICON = str(ICON_ICNS) if sys.platform == "darwin" and ICON_ICNS.is_file() else None

hiddenimports = collect_submodules("app") + [
    "PySide6.QtMultimedia",  # audio-only preview player (QMediaPlayer / QAudioOutput)
    "PySide6.QtSvg",         # SVG window icon
]

# --- OpenCV: collect every binary/data file of the cv2 package (including its
# bundled FFmpeg libraries in cv2/.dylibs on macOS, cv2/*.dll on Windows and
# the sibling opencv_python*.libs directory on Linux).  Without these,
# cv2.VideoCapture cannot decode video inside the packaged app.  cv2's own Qt
# plugins/data are skipped (PySide6 provides Qt).
cv2_binaries = []
cv2_hidden = []
try:
    _cv2_datas, cv2_binaries, cv2_hidden = collect_all("cv2")
except Exception as _exc:  # pragma: no cover - build-time best effort
    print("WARNING: collect_all('cv2') failed:", _exc)
_cv2_spec = importlib.util.find_spec("cv2")
if _cv2_spec and _cv2_spec.origin:
    _cv2_pkg = Path(_cv2_spec.origin).parent
    for _libs_dir in _cv2_pkg.parent.glob("opencv_python*.libs"):
        for _lib_file in _libs_dir.rglob("*"):
            if _lib_file.is_file():
                cv2_binaries.append((str(_lib_file), _libs_dir.name))
hiddenimports = hiddenimports + cv2_hidden

a = Analysis(
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(ROOT)],
    binaries=cv2_binaries,
    datas=[(str(ROOT / "assets"), "assets")],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "scipy", "pytest", "IPython", "PyQt5", "PyQt6", "PySide2"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
    icon=EXE_ICON,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name=APP_NAME,
)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name=f"{APP_NAME}.app",
        icon=BUNDLE_ICON,
        bundle_identifier="com.aiaudiodirector.app",
        info_plist={
            "CFBundleName": APP_NAME,
            "CFBundleDisplayName": APP_NAME,
            "CFBundleShortVersionString": APP_VERSION,
            "CFBundleVersion": APP_VERSION,
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "12.0",
            "LSApplicationCategoryType": "public.app-category.video",
        },
    )
