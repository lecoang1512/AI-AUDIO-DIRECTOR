#!/usr/bin/env bash
# Build "AI Audio Director.app" on macOS with PyInstaller.
#
# Usage (from anywhere):   bash scripts/build_macos.sh
# Needs: Python 3.10–3.12 (python3.12 recommended) + internet for pip.
# Output: dist/AI Audio Director.app  and  dist/AI-Audio-Director-macOS.zip
set -euo pipefail
cd "$(dirname "$0")/.."

PYTHON_BIN="${PYTHON_BIN:-python3.12}"
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  if [ -x /opt/homebrew/bin/python3.12 ]; then
    PYTHON_BIN=/opt/homebrew/bin/python3.12
  elif [ -x /usr/local/bin/python3.12 ]; then
    PYTHON_BIN=/usr/local/bin/python3.12
  else
    echo "Không tìm thấy python3.12. Cài bằng: brew install python@3.12"
    exit 1
  fi
fi
echo "Dùng Python: $PYTHON_BIN ($("$PYTHON_BIN" --version 2>&1))"

if [ ! -d .venv-build ]; then
  "$PYTHON_BIN" -m venv .venv-build
fi
# shellcheck disable=SC1091
source .venv-build/bin/activate
python -m pip install --upgrade pip
pip install -q -r requirements.txt -r requirements-build.txt

pyinstaller --noconfirm --clean packaging/AI-Audio-Director.spec

APP="dist/AI Audio Director.app"
ZIP="dist/AI-Audio-Director-macOS.zip"
if [ ! -d "$APP" ]; then
  echo "Không thấy $APP — xem log PyInstaller ở trên."
  exit 1
fi
rm -f "$ZIP"
ditto -c -k --keepParent "$APP" "$ZIP"

echo ""
echo "Xong: $APP"
echo "File để chia sẻ / upload: $ZIP"
echo "Lần đầu mở trên máy khác (app chưa ký số): chuột phải vào app → Open,"
echo "hoặc chạy: xattr -dr com.apple.quarantine \"$APP\""
echo "FFmpeg vẫn cần cài riêng (brew install ffmpeg); nếu app không thấy, đặt đường dẫn trong Settings → Paths & Data."
