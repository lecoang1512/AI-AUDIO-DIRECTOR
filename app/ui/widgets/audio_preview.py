"""Small audio-only preview player used for clips, tracks, assets and voice before/after."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QUrl

from app.ui.widgets.video_preview import MULTIMEDIA_AVAILABLE

if MULTIMEDIA_AVAILABLE:  # pragma: no branch
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer


class AudioPreview:
    """Plays a single audio file at a time (no UI)."""

    def __init__(self, parent=None):
        self._player = None
        self._audio = None
        self._current = ""
        if MULTIMEDIA_AVAILABLE:
            self._player = QMediaPlayer(parent)
            self._audio = QAudioOutput(parent)
            self._player.setAudioOutput(self._audio)
            self._audio.setVolume(1.0)

    @property
    def available(self) -> bool:
        return self._player is not None

    def play(self, path: str | Path) -> bool:
        if self._player is None or not Path(path).is_file():
            return False
        self._player.stop()
        self._player.setSource(QUrl.fromLocalFile(str(path)))
        self._player.play()
        self._current = str(path)
        return True

    def stop(self) -> None:
        if self._player is not None:
            self._player.stop()

    def set_volume(self, percent: int) -> None:
        if self._audio is not None:
            self._audio.setVolume(max(0.0, min(1.0, percent / 100.0)))
