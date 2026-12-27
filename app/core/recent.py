"""Helpers for the start page: list saved / recent projects and remember opened ones."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Iterable, Optional

from app.core.util import read_json


def project_summary(path: Path | str) -> Optional[dict]:
    """Return display info for a ``.aadproj`` file (None when missing/unreadable)."""
    file_path = Path(path)
    if not file_path.is_file():
        return None
    try:
        stat = file_path.stat()
        modified_ts = float(stat.st_mtime)
    except OSError:
        return None
    name = file_path.stem
    video_name = ""
    try:
        data = read_json(file_path, default={}) or {}
        if isinstance(data, dict):
            raw_name = data.get("name")
            if isinstance(raw_name, str) and raw_name.strip():
                name = raw_name.strip()
            video = data.get("video")
            if isinstance(video, dict) and video.get("path"):
                video_name = Path(str(video["path"])).name
    except Exception:  # noqa: BLE001 - a broken project file should still be listed by name
        pass
    return {
        "path": str(file_path),
        "name": name,
        "video": video_name,
        "modified": datetime.fromtimestamp(modified_ts).strftime("%d/%m/%Y %H:%M"),
        "modified_ts": modified_ts,
    }


def collect_projects(
    recent: Iterable[str],
    projects_dir: Path | str | None,
    extension: str = "aadproj",
    limit: int = 30,
) -> list[dict]:
    """Recent projects first (newest opened first), then other saved projects in *projects_dir*."""
    entries: list[dict] = []
    seen: set[str] = set()
    for raw in recent or []:
        try:
            key = str(Path(raw).expanduser().resolve())
        except Exception:  # noqa: BLE001
            continue
        if key in seen:
            continue
        info = project_summary(key)
        if info is None:
            continue
        seen.add(key)
        info["recent"] = True
        entries.append(info)
    if projects_dir:
        folder = Path(projects_dir).expanduser()
        try:
            files = sorted(folder.glob(f"*.{extension}"), key=lambda p: p.stat().st_mtime, reverse=True)
        except OSError:
            files = []
        for file_path in files:
            try:
                key = str(file_path.resolve())
            except OSError:
                key = str(file_path)
            if key in seen:
                continue
            info = project_summary(file_path)
            if info is None:
                continue
            seen.add(key)
            info["recent"] = False
            entries.append(info)
    return entries[: max(1, int(limit))]


def remember_project(recent: Iterable[str], path: Path | str, limit: int = 12) -> list[str]:
    """Return the updated recent-projects list (newest first, unique, max *limit*)."""
    try:
        key = str(Path(path).expanduser().resolve())
    except Exception:  # noqa: BLE001
        return list(recent or [])
    out = [str(item) for item in (recent or []) if str(item) != key]
    out.insert(0, key)
    return out[: max(1, int(limit))]
