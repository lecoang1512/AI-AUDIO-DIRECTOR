"""Small audio-only preview player used for clips, tracks, assets and voice before/after."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QUrl

from app.ui.widgets.video_preview import MULTIMEDIA_AVAILABLE

if MULTIMEDIA_AVAILABLE:  # noqa: python-branch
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
            self._player.mediaStatusChanged.connect(self._on_media_status)

    @property
    def available(self) -> bool:
        return self._player is not None

    @property
    def current_path(self) -> str:
        return self._current

    def is_playing(self) -> bool:
        if self._player is None:
            return False
        try:
            return self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        except Exception:  # pragma: no cover - defensive
            return False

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
        self._current = ""

    def set_volume(self, percent: int) -> None:
        if self._audio is not None:
            self._audio.setVolume(max(0.0, min(1.0, percent / 100.0)))

    def _on_media_status(self, status) -> None:
        if self._player is None:
            return
        if status in (
            QMediaPlayer.MediaStatus.EndOfMedia,
            QMediaPlayer.MediaStatus.InvalidMedia,
        ):
            self._current = ""
