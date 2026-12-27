#!/usr/bin/env python3
"""Regenerate the platform icon files from ``assets/icons/app_icon.svg``.

Writes (next to the SVG):

* ``app_icon.icns`` — macOS app icon (16…1024 px PNG chunks, used by the
  PyInstaller BUNDLE in packaging/AI-Audio-Director.spec)
* ``app_icon.ico``  — Windows icon (16…256 px, used by the PyInstaller EXE and
  the Inno Setup installer)

Needs: ImageMagick's ``convert`` (renders the SVG) and Pillow.  On macOS the
built-in ``sips``/``iconutil`` are an alternative, but this works on any OS.

Usage::

    python scripts/make_icons.py
"""

from __future__ import annotations

import io
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ICON_DIR = ROOT / "assets" / "icons"
SVG = ICON_DIR / "app_icon.svg"
MASTER = 1024


def render_master() -> "PIL.Image.Image":
    from PIL import Image

    convert = shutil.which("convert") or shutil.which("magick")
    if not convert:
        raise SystemExit("ImageMagick (convert) không có trong PATH — cần để render SVG.")
    with tempfile.TemporaryDirectory() as tmp:
        png = Path(tmp) / "master.png"
        cmd = [convert, "-background", "none", "-density", str(MASTER * 96 // 128), str(SVG),
               "-resize", f"{MASTER}x{MASTER}", str(png)]
        subprocess.run(cmd, check=True)
        img = Image.open(png).convert("RGBA")
        if img.size != (MASTER, MASTER):
            img = img.resize((MASTER, MASTER), Image.LANCZOS)
        return img


def write_icns(master: "PIL.Image.Image", out: Path) -> None:
    from PIL import Image

    # ICNS chunk types → pixel size (modern PNG-based representations).
    chunks = [
        ("icp4", 16), ("icp5", 32), ("ic11", 32), ("ic12", 64),
        ("ic07", 128), ("ic08", 256), ("ic13", 256),
        ("ic09", 512), ("ic14", 512), ("ic10", 1024),
    ]
    body = b""
    for kind, size in chunks:
        img = master.resize((size, size), Image.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="PNG", optimize=True)
        data = buf.getvalue()
        body += kind.encode("ascii") + struct.pack(">I", 8 + len(data)) + data
    out.write_bytes(b"icns" + struct.pack(">I", 8 + len(body)) + body)


def write_ico(master: "PIL.Image.Image", out: Path) -> None:
    from PIL import Image

    sizes = [16, 24, 32, 48, 64, 128, 256]
    imgs = [master.resize((s, s), Image.LANCZOS) for s in sizes]
    imgs[-1].save(out, format="ICO", append_images=imgs[:-1])


def main() -> int:
    from PIL import Image  # noqa: F401  (fail early when Pillow is missing)

    if not SVG.is_file():
        raise SystemExit(f"Không thấy {SVG}")
    master = render_master()
    icns = ICON_DIR / "app_icon.icns"
    ico = ICON_DIR / "app_icon.ico"
    write_icns(master, icns)
    write_ico(master, ico)
    print(f"Đã ghi {icns.relative_to(ROOT)} ({icns.stat().st_size} bytes)")
    print(f"Đã ghi {ico.relative_to(ROOT)} ({ico.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
