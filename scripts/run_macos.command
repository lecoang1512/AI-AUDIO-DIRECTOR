#!/bin/bash
# Double-click this file in Finder (macOS) to start AI Audio Director from the
# project folder (source installation — this is the copy that can self-update
# from GitHub Releases).
#
# First-time setup (once, in Terminal inside the project folder):
#   /opt/homebrew/bin/python3.12 -m venv .venv
#   source .venv/bin/activate
#   pip install -r requirements.txt
#
# The same launch from Terminal:  .venv/bin/python -m app.main
cd "$(dirname "$0")/.." || exit 1

PY=".venv/bin/python"
if [ ! -x "$PY" ]; then
  echo "Chưa có môi trường .venv trong thư mục dự án: $(pwd)"
  echo ""
  echo "Mở Terminal tại thư mục này và chạy 3 lệnh (chỉ cần một lần):"
  echo "  /opt/homebrew/bin/python3.12 -m venv .venv"
  echo "  source .venv/bin/activate"
  echo "  pip install -r requirements.txt"
  echo ""
  echo "Sau đó nhấp đôi lại file này. Hướng dẫn đầy đủ: docs/BUILD.md"
  read -r -p "Nhấn Enter để đóng..."
  exit 1
fi

exec "$PY" -m app.main "$@"
