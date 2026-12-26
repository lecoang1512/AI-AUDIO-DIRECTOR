"""Snapshot-based undo/redo manager for sound-design edits (framework independent)."""

from __future__ import annotations

from typing import Optional


class UndoManager:
    def __init__(self, capacity: int = 80):
        self.capacity = max(1, int(capacity))
        self._undo: list[tuple[str, str, str]] = []
        self._redo: list[tuple[str, str, str]] = []

    def clear(self) -> None:
        self._undo.clear()
        self._redo.clear()

    def push(self, label: str, before: str, after: str) -> bool:
        """Record a completed change. Returns False when nothing changed."""
        if before == after:
            return False
        self._undo.append((label, before, after))
        if len(self._undo) > self.capacity:
            self._undo = self._undo[-self.capacity:]
        self._redo.clear()
        return True

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo_label(self) -> str:
        return self._undo[-1][0] if self._undo else ""

    def redo_label(self) -> str:
        return self._redo[-1][0] if self._redo else ""

    def undo(self) -> Optional[tuple[str, str]]:
        """Return ``(label, state_to_restore)`` or None."""
        if not self._undo:
            return None
        label, before, after = self._undo.pop()
        self._redo.append((label, before, after))
        return label, before

    def redo(self) -> Optional[tuple[str, str]]:
        """Return ``(label, state_to_restore)`` or None."""
        if not self._redo:
            return None
        label, before, after = self._redo.pop()
        self._undo.append((label, before, after))
        return label, after

    def __len__(self) -> int:
        return len(self._undo)
