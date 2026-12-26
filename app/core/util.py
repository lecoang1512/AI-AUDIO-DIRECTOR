"""Shared utility helpers used across the application (standard library only)."""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import math
import os
import re
import tempfile
import uuid
from pathlib import Path
from typing import Any

_SAFE_RE = re.compile(r"[^A-Za-z0-9._ -]+")


def now_iso() -> str:
    """Current UTC time as an ISO-8601 string."""
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def new_id(prefix: str = "") -> str:
    """Short unique identifier (12 hex chars, optional prefix)."""
    raw = uuid.uuid4().hex[:12]
    return f"{prefix}{raw}" if prefix else raw


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def safe_float(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
        return number if math.isfinite(number) else default
    except (TypeError, ValueError):
        return default


def safe_filename(name: str, fallback: str = "file", max_len: int = 80) -> str:
    """Make a string safe for use as a file name on Windows and POSIX."""
    cleaned = _SAFE_RE.sub("_", str(name or "").strip()).strip(" ._")
    cleaned = re.sub(r"_+", "_", cleaned)
    if not cleaned:
        cleaned = fallback
    # Windows reserved device names
    if cleaned.upper().split(".")[0] in {
        "CON", "PRN", "AUX", "NUL", "COM1", "COM2", "COM3", "COM4", "LPT1", "LPT2", "LPT3",
    }:
        cleaned = f"_{cleaned}"
    return cleaned[:max_len]


def format_clock(seconds: float) -> str:
    """Human friendly clock: 0:05.2 or 1:02:03.4."""
    seconds = max(0.0, float(seconds))
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = seconds % 60
    if hours:
        return f"{hours}:{minutes:02d}:{secs:04.1f}"
    return f"{minutes}:{secs:04.1f}"


def format_timecode(seconds: float, fps: float | None = None) -> str:
    """Timecode string. Without fps returns MM:SS.ss; with fps returns HH:MM:SS:FF."""
    seconds = max(0.0, float(seconds))
    if fps:
        fps_i = max(1, int(round(fps)))
        total_frames = int(round(seconds * fps_i))
        frames = total_frames % fps_i
        total_seconds = total_frames // fps_i
        hours, rem = divmod(total_seconds, 3600)
        minutes, secs = divmod(rem, 60)
        return f"{hours:02d}:{minutes:02d}:{secs:02d}:{frames:02d}"
    minutes = int(seconds // 60)
    secs = seconds % 60
    return f"{minutes:02d}:{secs:05.2f}"


def jsonable(obj: Any) -> Any:
    """Convert numpy scalars/arrays and Paths into JSON-serialisable values."""
    if isinstance(obj, Path):
        return str(obj)
    if isinstance(obj, dict):
        return {str(k): jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [jsonable(v) for v in obj]
    if isinstance(obj, (str, int, float, bool)) or obj is None:
        return obj
    if hasattr(obj, "item"):
        try:
            return obj.item()
        except Exception:  # pragma: no cover - defensive
            pass
    if hasattr(obj, "tolist"):
        try:
            return obj.tolist()
        except Exception:  # pragma: no cover
            pass
    return str(obj)


def atomic_write_text(path: Path | str, text: str) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def atomic_write_json(path: Path | str, data: Any, indent: int = 2) -> None:
    atomic_write_text(Path(path), json.dumps(jsonable(data), indent=indent, ensure_ascii=False))


def read_json(path: Path | str, default: Any = None) -> Any:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def sha256_text(*parts: Any) -> str:
    """Stable hash over arbitrary JSON-serialisable values."""
    digest = hashlib.sha256()
    for part in parts:
        digest.update(json.dumps(jsonable(part), sort_keys=True, ensure_ascii=False).encode("utf-8", "replace"))
        digest.update(b"\x1f")
    return digest.hexdigest()


def sha256_file(path: Path | str, chunk_size: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def file_fingerprint(path: Path | str, block_size: int = 4 << 20) -> str:
    """Cheap content fingerprint for large media: file size + first/last block."""
    path = Path(path)
    size = path.stat().st_size
    digest = hashlib.sha256()
    digest.update(str(size).encode())
    with open(path, "rb") as fh:
        digest.update(fh.read(block_size))
        if size > block_size:
            fh.seek(max(0, size - block_size))
            digest.update(fh.read(block_size))
    return digest.hexdigest()


def human_size(num_bytes: float) -> str:
    num = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(num) < 1024.0 or unit == "TB":
            return f"{num:.1f} {unit}" if unit != "B" else f"{int(num)} B"
        num /= 1024.0
    return f"{num:.1f} TB"


def truncate(text: str, length: int = 80) -> str:
    text = str(text or "")
    return text if len(text) <= length else text[: max(0, length - 1)].rstrip() + "…"


def run_with_progress(progress, percent: int, message: str) -> None:
    """Safely call an optional progress callback."""
    if progress is not None:
        try:
            progress(int(percent), str(message))
        except Exception:  # pragma: no cover - progress must never break the pipeline
            pass
