"""File based JSON/binary cache used to avoid repeated (paid) AI calls and
redundant media analysis."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from app.core.util import atomic_write_json, atomic_write_text, jsonable, read_json, sha256_text


class CacheManager:
    def __init__(self, cache_dir: Path | str):
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    # ----------------------------------------------------------------- paths
    def key(self, *parts: Any) -> str:
        return sha256_text(*parts)[:32]

    def path_for(self, namespace: str, key_parts: Any, ext: str = "json") -> Path:
        parts = key_parts if isinstance(key_parts, (list, tuple)) else [key_parts]
        digest = self.key(namespace, *parts)
        folder = self.cache_dir / namespace
        folder.mkdir(parents=True, exist_ok=True)
        return folder / f"{digest}.{ext}"

    def subdir(self, namespace: str) -> Path:
        folder = self.cache_dir / namespace
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    # ------------------------------------------------------------------- json
    def get_json(self, namespace: str, key_parts: Any) -> Any:
        path = self.path_for(namespace, key_parts, "json")
        if not path.is_file():
            return None
        return read_json(path, default=None)

    def put_json(self, namespace: str, key_parts: Any, data: Any) -> Path:
        path = self.path_for(namespace, key_parts, "json")
        atomic_write_json(path, data)
        return path

    def has_json(self, namespace: str, key_parts: Any) -> bool:
        return self.path_for(namespace, key_parts, "json").is_file()

    # ------------------------------------------------------------------- text
    def get_text(self, namespace: str, key_parts: Any) -> str | None:
        path = self.path_for(namespace, key_parts, "txt")
        if not path.is_file():
            return None
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            return None

    def put_text(self, namespace: str, key_parts: Any, text: str) -> Path:
        path = self.path_for(namespace, key_parts, "txt")
        atomic_write_text(path, text)
        return path

    # ---------------------------------------------------------------- raw file
    def file_path(self, namespace: str, key_parts: Any, ext: str) -> Path:
        return self.path_for(namespace, key_parts, ext)

    # --------------------------------------------------------------- cleanup
    def clear(self, namespace: str | None = None) -> None:
        target = self.cache_dir / namespace if namespace else self.cache_dir
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)
        if namespace:
            target.mkdir(parents=True, exist_ok=True)

    def stats(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        if not self.cache_dir.exists():
            return counts
        for child in self.cache_dir.iterdir():
            if child.is_dir():
                counts[child.name] = sum(1 for _ in child.rglob("*") if _.is_file())
        return counts
