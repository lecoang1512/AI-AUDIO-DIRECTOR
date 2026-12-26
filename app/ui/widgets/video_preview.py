"""Video preview widget backed by Qt Multimedia, with a graceful fallback when
QtMultimedia is unavailable."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSlider, QVBoxLayout

try:  # Qt Multimedia ships with PySide6; keep the UI importable if it is missing.
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
    from PySide6.QtMultimediaWidgets import QVideoWidget

    MULTIMEDIA_AVAILABLE = True
except Exception:  # pragma: no cover - depends on Qt installation
    QAudioOutput = None  # type: ignore
    QMediaPlayer = None  # type: ignore
    QVideoWidget = None  # type: ignore
    MULTIMEDIA_AVAILABLE = False


def _fmt_ms(ms: int) -> str:
    ms = max(0, int(ms))
    total = ms // 1000
    minutes = total // 60
    seconds = total % 60
    return f"{minutes:02d}:{seconds:02d}"


class VideoPreview(QFrame):
    """Plays the original video or the rendered sound-design preview."""

    positionChanged = Signal(int)  # milliseconds
    durationChanged = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._player = None
        self._audio = None
        self._duration_ms = 0
        self._slider_down = False
        self._loading = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._stage = QFrame(self)
        self._stage.setObjectName("VideoStage")
        self._stage.setMinimumHeight(180)
        stage_layout = QVBoxLayout(self._stage)
        stage_layout.setContentsMargins(2, 2, 2, 2)
        if MULTIMEDIA_AVAILABLE:
            self._video = QVideoWidget(self._stage)
            self._video.setMinimumHeight(180)
            stage_layout.addWidget(self._video)
            self._player = QMediaPlayer(self)
            self._audio = QAudioOutput(self)
            self._player.setAudioOutput(self._audio)
            self._player.setVideoOutput(self._video)
            self._player.positionChanged.connect(self._on_position)
            self._player.durationChanged.connect(self._on_duration)
            self._audio.setVolume(0.9)
        else:
            self._video = None
            placeholder = QLabel(
                "Video preview needs Qt Multimedia (included in the normal PySide6 install).\n"
                "Analysis, sound design and export remain available from the CLI (python -m app.cli).",
                self._stage,
            )
            placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
            placeholder.setWordWrap(True)
            placeholder.setObjectName("Muted")
            stage_layout.addWidget(placeholder)
        layout.addWidget(self._stage, 1)

        controls = QFrame(self)
        controls.setObjectName("VideoControls")
        bar = QHBoxLayout(controls)
        bar.setContentsMargins(8, 6, 8, 6)
        bar.setSpacing(8)
        self._play_btn = QPushButton("▶", controls)
        self._play_btn.setFixedWidth(38)
        self._play_btn.setToolTip("Play / pause")
        self._play_btn.clicked.connect(self.toggle)
        self._stop_btn = QPushButton("■", controls)
        self._stop_btn.setFixedWidth(34)
        self._stop_btn.setToolTip("Stop")
        self._stop_btn.clicked.connect(self.stop)
        self._slider = QSlider(Qt.Orientation.Horizontal, controls)
        self._slider.setRange(0, 0)
        self._slider.sliderPressed.connect(self._on_slider_pressed)
        self._slider.sliderReleased.connect(self._on_slider_released)
        self._slider.sliderMoved.connect(self._on_slider_moved)
        self._time_label = QLabel("00:00 / 00:00", controls)
        self._time_label.setObjectName("Timecode")
        self._mode_label = QLabel("No media", controls)
        self._mode_label.setObjectName("Muted")
        bar.addWidget(self._play_btn)
        bar.addWidget(self._stop_btn)
        bar.addWidget(self._slider, 1)
        bar.addWidget(self._time_label)
        bar.addWidget(self._mode_label)
        layout.addWidget(controls)

        self._play_btn.setEnabled(MULTIMEDIA_AVAILABLE)
        self._stop_btn.setEnabled(MULTIMEDIA_AVAILABLE)

    # ----------------------------------------------------------------- loading
    def load(self, path: str | Path, label: str | None = None, autoplay: bool = False) -> None:
        if self._player is None:
            self._mode_label.setText("Preview unavailable (QtMultimedia missing)")
            return
        self._loading = True
        try:
            self._player.stop()
            self._player.setSource(QUrl.fromLocalFile(str(path)))
            self._duration_ms = 0
            self._slider.setRange(0, 0)
            self._slider.setValue(0)
            self._time_label.setText("00:00 / 00:00")
            self._mode_label.setText(label or Path(path).name)
            self._play_btn.setText("▶")
        finally:
            self._loading = False
        if autoplay:
            self.play()

    def clear(self) -> None:
        if self._player is not None:
            self._player.stop()
            self._player.setSource(QUrl())
        self._duration_ms = 0
        self._slider.setRange(0, 0)
        self._time_label.setText("00:00 / 00:00")
        self._mode_label.setText("No media")
        self._play_btn.setText("▶")

    # --------------------------------------------------------------- playback
    def play(self) -> None:
        if self._player is not None:
            self._player.play()
            self._play_btn.setText("⏸")

    def pause(self) -> None:
        if self._player is not None:
            self._player.pause()
            self._play_btn.setText("▶")

    def toggle(self) -> None:
        if self._player is None:
            return
        if self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.pause()
        else:
            self.play()

    def stop(self) -> None:
        if self._player is not None:
            self._player.stop()
            self._play_btn.setText("▶")

    def seek(self, ms: int) -> None:
        if self._player is None:
            return
        ms = max(0, int(ms))
        if self._duration_ms:
            ms = min(ms, self._duration_ms)
        self._player.setPosition(ms)
        if not self._slider_down:
            self._slider.setValue(ms)
        self._update_time_label(ms)

    def position_ms(self) -> int:
        return int(self._player.position()) if self._player is not None else 0

    def duration_ms(self) -> int:
        return self._duration_ms

    def set_volume(self, percent: int) -> None:
        if self._audio is not None:
            self._audio.setVolume(max(0.0, min(1.0, percent / 100.0)))

    def set_muted(self, muted: bool) -> None:
        if self._audio is not None:
            self._audio.setMuted(bool(muted))

    # ------------------------------------------------------------------ slots
    def _update_time_label(self, position_ms: int) -> None:
        self._time_label.setText(f"{_fmt_ms(position_ms)} / {_fmt_ms(self._duration_ms)}")

    def _on_position(self, ms: int) -> None:
        if not self._slider_down:
            self._slider.setValue(int(ms))
        self._update_time_label(int(ms))
        self.positionChanged.emit(int(ms))

    def _on_duration(self, ms: int) -> None:
        self._duration_ms = int(ms)
        self._slider.setRange(0, int(ms))
        self._update_time_label(self.position_ms())
        self.durationChanged.emit(int(ms))

    def _on_slider_pressed(self) -> None:
        self._slider_down = True

    def _on_slider_released(self) -> None:
        self._slider_down = False
        self.seek(self._slider.value())

    def _on_slider_moved(self, value: int) -> None:
        self._update_time_label(int(value))
