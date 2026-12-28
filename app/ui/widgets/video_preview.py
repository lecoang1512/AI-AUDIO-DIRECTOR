"""Video preview widget: OpenCV frames + WAV audio through Qt Multimedia.

* Frames are decoded in software by OpenCV (:class:`app.video.frame_reader.FrameReader`)
  and painted into a ``QLabel`` — Qt never decodes video, so 4K H.264/HEVC phone or
  drone footage cannot trigger the macOS VideoToolbox decoder errors
  (``vt decoder cb: output image buffer is null``) any more.
* Sound is a plain WAV played by ``QMediaPlayer`` (audio only).  The audio clock is
  the master clock: while playing, the widget emits ``positionChanged`` every tick,
  which moves the timeline playhead, and ``seek(ms)`` (from the timeline ruler or a
  scene row) moves both the sound and the displayed frame.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import numpy as np
from PySide6.QtCore import QElapsedTimer, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
)

from app.video.frame_reader import FrameReader, open_video_reader

try:  # Qt Multimedia ships with PySide6; keep the UI usable if it is missing.
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

    MULTIMEDIA_AVAILABLE = True
except Exception:  # pragma: no cover - depends on Qt installation
    QAudioOutput = None  # type: ignore
    QMediaPlayer = None  # type: ignore
    MULTIMEDIA_AVAILABLE = False

EMPTY_MESSAGE = "Chưa có video — bấm Import Video (Ctrl+I)"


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
    playbackStarted = Signal()

    TICK_MS = 33

    def __init__(self, parent=None):
        super().__init__(parent)
        self._reader: Optional[FrameReader] = None
        self._video_path = ""
        self._audio_path = ""
        self._label_text = "No media"
        self._duration_ms = 0
        self._position_ms = 0
        self._slider_down = False
        self._playing = False
        self._speed = 1.0
        self._current_pixmap: Optional[QPixmap] = None
        self._use_wallclock = True
        self._wall_base_ms = 0
        self._clock = QElapsedTimer()
        # Nhấp vào vùng preview → nhận focus để Space/J/K/L điều khiển phát (không
        # gõ nhầm vào ô tìm kiếm của Audio Library).
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._stage = QFrame(self)
        self._stage.setObjectName("VideoStage")
        self._stage.setMinimumHeight(160)
        self._stage.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        stage_layout = QVBoxLayout(self._stage)
        stage_layout.setContentsMargins(2, 2, 2, 2)
        self._video = QLabel(self._stage)
        self._video.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._video.setMinimumHeight(150)
        self._video.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self._video.setStyleSheet("background: #05080c; color: #8b98a5;")
        self._video.setText(EMPTY_MESSAGE)
        stage_layout.addWidget(self._video)
        layout.addWidget(self._stage, 1)

        controls = QFrame(self)
        controls.setObjectName("VideoControls")
        bar = QHBoxLayout(controls)
        bar.setContentsMargins(8, 6, 8, 6)
        bar.setSpacing(8)
        self._play_btn = QPushButton("▶", controls)
        self._play_btn.setFixedWidth(38)
        self._play_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._play_btn.setToolTip("Play / pause — phím Space")
        self._play_btn.clicked.connect(self.toggle)
        self._stop_btn = QPushButton("■", controls)
        self._stop_btn.setFixedWidth(34)
        self._stop_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._stop_btn.setToolTip("Stop (Dừng và về đầu) — phím K để tạm dừng")
        self._stop_btn.clicked.connect(self.stop)
        self._slider = QSlider(Qt.Orientation.Horizontal, controls)
        self._slider.setRange(0, 0)
        self._slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._slider.sliderPressed.connect(self._on_slider_pressed)
        self._slider.sliderReleased.connect(self._on_slider_released)
        self._slider.sliderMoved.connect(self._on_slider_moved)
        self._time_label = QLabel("00:00 / 00:00", controls)
        self._time_label.setObjectName("Timecode")
        self._speed_label = QLabel("", controls)
        self._speed_label.setObjectName("Timecode")
        self._speed_label.setStyleSheet("color: #f5a623; font-weight: 600;")
        self._speed_label.setToolTip("Tốc độ phát (phím L: 2×)")
        self._speed_label.setVisible(False)
        self._mode_label = QLabel("No media", controls)
        self._mode_label.setObjectName("Muted")
        bar.addWidget(self._play_btn)
        bar.addWidget(self._stop_btn)
        bar.addWidget(self._slider, 1)
        bar.addWidget(self._time_label)
        bar.addWidget(self._speed_label)
        bar.addWidget(self._mode_label)
        layout.addWidget(controls)

        # Audio playback: WAV only (never a video container → no Qt video decoder).
        self._player = None
        self._audio = None
        if MULTIMEDIA_AVAILABLE:
            self._player = QMediaPlayer(self)
            self._audio = QAudioOutput(self)
            self._player.setAudioOutput(self._audio)
            self._audio.setVolume(0.9)
            self._player.mediaStatusChanged.connect(self._on_media_status)
            self._player.durationChanged.connect(self._on_player_duration)

        self._timer = QTimer(self)
        self._timer.setInterval(self.TICK_MS)
        self._timer.timeout.connect(self._on_tick)

        self._play_btn.setEnabled(True)
        self._stop_btn.setEnabled(True)

    # ----------------------------------------------------------------- helpers
    def _close_reader(self) -> None:
        if self._reader is not None:
            self._reader.close()
        self._reader = None

    def _has_media(self) -> bool:
        return self._reader is not None or bool(self._audio_path)

    def _set_message(self, text: str) -> None:
        self._current_pixmap = None
        self._video.setPixmap(QPixmap())
        self._video.setText(text)

    def _set_frame(self, frame: np.ndarray) -> None:
        rgb = np.ascontiguousarray(frame[:, :, ::-1])
        h, w = rgb.shape[:2]
        if h <= 0 or w <= 0:
            return
        image = QImage(rgb.data, w, h, 3 * w, QImage.Format.Format_RGB888).copy()
        self._current_pixmap = QPixmap.fromImage(image)
        self._rescale_pixmap()

    def _rescale_pixmap(self) -> None:
        if self._current_pixmap is None or self._current_pixmap.isNull():
            return
        size = self._video.size()
        if size.width() < 8 or size.height() < 8:
            return
        self._video.setPixmap(
            self._current_pixmap.scaled(
                size,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )

    def _show_frame_at_ms(self, ms: int) -> None:
        if self._reader is None:
            return
        frame = self._reader.frame_at_time(max(0.0, ms / 1000.0))
        if frame is not None:
            self._set_frame(frame)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._rescale_pixmap()

    # ----------------------------------------------------------------- loading
    def load(
        self,
        video_path: str | Path,
        audio_path: str | Path | None = None,
        label: str | None = None,
        autoplay: bool = False,
        duration_ms: int | None = None,
        audio_only: bool = False,
        start_ms: int = 0,
    ) -> None:
        """Load what should be previewed.

        * ``video_path`` — file whose frames are shown with OpenCV (the original video;
          the rendered preview uses the same video stream).
        * ``audio_path`` — WAV to play (original audio extract, or the rendered mix WAV).
        * ``audio_only=True`` — no video frames (muxing failed); only sound + a message.
        """
        self.stop()
        self._close_reader()

        self._video_path = str(video_path) if video_path else ""
        self._audio_path = str(audio_path) if audio_path else ""
        self._label_text = label or (Path(self._video_path).name if self._video_path else "No media")
        self._mode_label.setText(self._label_text)
        self._position_ms = 0

        if self._video_path and not audio_only:
            # OpenCV first; the FFmpeg pipe reader is the fallback for packaged
            # builds where OpenCV's video decoder is unavailable.
            reader = open_video_reader(self._video_path, duration=(duration_ms or 0) / 1000.0)
            if reader is not None:
                self._reader = reader

        dur = int(duration_ms or 0)
        if dur <= 0 and self._reader is not None and self._reader.duration > 0:
            dur = int(round(self._reader.duration * 1000.0))
        self._duration_ms = max(0, dur)
        self._slider.setRange(0, self._duration_ms)
        self._slider.setValue(0)
        self._update_time_label(0)

        has_audio = bool(self._audio_path) and Path(self._audio_path).is_file()
        if self._player is not None:
            if has_audio:
                self._player.setSource(QUrl.fromLocalFile(self._audio_path))
                self._use_wallclock = False
            else:
                self._player.setSource(QUrl())
                self._use_wallclock = True
        else:
            self._use_wallclock = True

        self._play_btn.setText("▶")
        if self._reader is not None:
            self._show_frame_at_ms(0)
        elif audio_only or (not self._video_path and has_audio):
            self._set_message("Không có hình để xem trước — chỉ phát âm thanh")
        elif not has_audio:
            self._set_message("Không có hình ảnh/âm thanh để xem trước")
        else:
            self._set_message("Không giải mã được hình video — vẫn phát được âm thanh")

        self.set_speed(1.0)  # mỗi media mới bắt đầu ở tốc độ 1×
        if start_ms and int(start_ms) > 0:
            self.seek(int(start_ms))
        else:
            self.positionChanged.emit(0)
        self.durationChanged.emit(self._duration_ms)
        if autoplay:
            self.play()

    def swap_audio(self, audio_path: str | Path | None, label: str | None = None, start_ms: int = 0, autoplay: bool = True) -> bool:
        """Swap only the audio WAV, keeping the open video reader and its position.

        Used when the mix is re-rendered after an edit: the frames keep playing
        (no reader reopen / no black frame) and only the sound is replaced.
        Returns False when there is no video reader to keep (caller falls back to
        :meth:`load`).
        """
        if not self._video_path or self._reader is None:
            return False
        self._timer.stop()
        self._playing = False
        self._audio_path = str(audio_path) if audio_path else ""
        if label is not None:
            self._label_text = label
            self._mode_label.setText(label)
        ms = max(0, int(start_ms))
        if self._duration_ms > 0:
            ms = min(ms, self._duration_ms)
        self._position_ms = ms
        has_audio = bool(self._audio_path) and Path(self._audio_path).is_file()
        if self._player is not None:
            if has_audio:
                self._player.setSource(QUrl.fromLocalFile(self._audio_path))
                self._use_wallclock = False
            else:
                self._player.setSource(QUrl())
                self._use_wallclock = True
        else:
            self._use_wallclock = True
        self.set_speed(1.0)
        if ms > 0:
            if self._player is not None and not self._use_wallclock:
                self._player.setPosition(ms)
            self._wall_base_ms = ms
        if not self._slider_down:
            self._slider.setValue(ms)
        self._update_time_label(ms)
        self.positionChanged.emit(ms)
        if autoplay:
            self.play()
        return True

    def clear(self) -> None:
        self._playing = False
        self._timer.stop()
        self._close_reader()
        if self._player is not None:
            self._player.stop()
            self._player.setSource(QUrl())
        self._video_path = ""
        self._audio_path = ""
        self._label_text = "No media"
        self._use_wallclock = True
        self._duration_ms = 0
        self._position_ms = 0
        self.set_speed(1.0)
        self._slider.setRange(0, 0)
        self._slider.setValue(0)
        self._time_label.setText("00:00 / 00:00")
        self._mode_label.setText("No media")
        self._play_btn.setText("▶")
        self._set_message(EMPTY_MESSAGE)
        self.positionChanged.emit(0)

    # --------------------------------------------------------------- playback
    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt override
        # Nhấp vào hình/thanh điều khiển → chuyển focus về preview để phím tắt
        # Space/J/K/L điều khiển phát, không gõ vào ô tìm kiếm thư viện.
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        super().mousePressEvent(event)

    def _take_focus(self) -> None:
        self.setFocus(Qt.FocusReason.MouseFocusReason)

    def is_playing(self) -> bool:
        return bool(self._playing)

    def speed(self) -> float:
        return float(self._speed)

    def set_speed(self, rate: float) -> None:
        """Đổi tốc độ phát (1.0 = bình thường, 2.0 = 2×)."""
        rate = max(0.25, min(4.0, float(rate or 1.0)))
        if abs(rate - self._speed) > 1e-6:
            if self._playing and self._use_wallclock:
                # giữ vị trí hiện tại khi đổi tốc độ trên đồng hồ tường
                self._wall_base_ms = int(self._wall_base_ms + self._clock.elapsed() * self._speed)
                self._clock.restart()
            self._speed = rate
        if self._player is not None:
            try:
                self._player.setPlaybackRate(self._speed)
            except Exception:  # noqa: BLE001 - backend may not support rate changes
                pass
        self._update_speed_label()

    def _update_speed_label(self) -> None:
        label = self._speed_label
        if label is None:
            return
        if abs(self._speed - 1.0) < 1e-6:
            label.setVisible(False)
            label.setText("")
        else:
            label.setText(f"{self._speed:g}×")
            label.setVisible(True)

    def play(self) -> None:
        if not self._has_media():
            return
        self._take_focus()
        if self._duration_ms > 0 and self._position_ms >= self._duration_ms - 40:
            self.seek(0)
        self.playbackStarted.emit()
        self._playing = True
        if self._player is not None and not self._use_wallclock:
            try:
                self._player.setPlaybackRate(self._speed)
            except Exception:  # noqa: BLE001
                pass
            self._player.play()
        else:
            self._clock.restart()
            self._wall_base_ms = self._position_ms
        self._timer.start()
        self._play_btn.setText("⏸")

    def pause(self) -> None:
        if not self._playing:
            return
        self._playing = False
        self._timer.stop()
        if self._player is not None and not self._use_wallclock:
            try:
                ms = int(self._player.position())
            except Exception:  # noqa: BLE001
                ms = self._position_ms
            self._player.pause()
            # Chốt đúng vị trí dừng để playhead trên timeline khớp với hình/tiếng
            if ms > 0 and ms != self._position_ms:
                self._position_ms = ms
                if not self._slider_down:
                    self._slider.setValue(ms)
                self._update_time_label(ms)
                self.positionChanged.emit(ms)
        elif self._use_wallclock:
            ms = int(self._wall_base_ms + self._clock.elapsed() * self._speed)
            if self._duration_ms > 0:
                ms = min(ms, self._duration_ms)
            if ms != self._position_ms:
                self._position_ms = ms
                if not self._slider_down:
                    self._slider.setValue(ms)
                self._update_time_label(ms)
                self.positionChanged.emit(ms)
        self._play_btn.setText("▶")

    def toggle(self) -> None:
        self._take_focus()
        if self._playing:
            self.pause()
        else:
            self.play()

    def stop(self) -> None:
        self._take_focus()
        self._playing = False
        self._timer.stop()
        if self._player is not None:
            self._player.stop()
        self._position_ms = 0
        self.set_speed(1.0)
        if self._reader is not None:
            self._show_frame_at_ms(0)
        if not self._slider_down:
            self._slider.setValue(0)
        self._update_time_label(0)
        self._play_btn.setText("▶")
        self.positionChanged.emit(0)

    def seek(self, ms: int) -> None:
        ms = max(0, int(ms))
        if self._duration_ms > 0:
            ms = min(ms, self._duration_ms)
        self._position_ms = ms
        if self._player is not None and not self._use_wallclock:
            self._player.setPosition(ms)
        elif self._playing:
            self._wall_base_ms = ms
            self._clock.restart()
        self._show_frame_at_ms(ms)
        if not self._slider_down:
            self._slider.setValue(ms)
        self._update_time_label(ms)
        self.positionChanged.emit(ms)

    def position_ms(self) -> int:
        return int(self._position_ms)

    def duration_ms(self) -> int:
        return int(self._duration_ms)

    def set_volume(self, percent: int) -> None:
        if self._audio is not None:
            self._audio.setVolume(max(0.0, min(1.0, percent / 100.0)))

    def set_muted(self, muted: bool) -> None:
        if self._audio is not None:
            self._audio.setMuted(bool(muted))

    # ------------------------------------------------------------------ slots
    def _update_time_label(self, position_ms: int) -> None:
        self._time_label.setText(f"{_fmt_ms(position_ms)} / {_fmt_ms(self._duration_ms)}")

    def _on_tick(self) -> None:
        if not self._playing:
            return
        if self._player is not None and not self._use_wallclock:
            ms = int(self._player.position())
        else:
            ms = int(self._wall_base_ms + self._clock.elapsed() * self._speed)
        if self._duration_ms > 0 and ms >= self._duration_ms:
            self._finish_playback()
            return
        self._position_ms = ms
        if not self._slider_down:
            self._slider.setValue(ms)
        self._update_time_label(ms)
        self.positionChanged.emit(ms)
        if self._reader is not None:
            # ở tốc độ 2× cần đọc nhiều frame hơn mỗi tick để hình không bị trễ
            reads = max(2, int(round(2 * self._speed)) + 1)
            frame = self._reader.frame_for_time(ms / 1000.0, max_reads=reads)
            if frame is not None:
                self._set_frame(frame)

    def _finish_playback(self) -> None:
        self._playing = False
        self._timer.stop()
        if self._player is not None and not self._use_wallclock:
            self._player.pause()
        self._play_btn.setText("▶")
        self.set_speed(1.0)
        end = self._duration_ms if self._duration_ms > 0 else self._position_ms
        self._position_ms = end
        if not self._slider_down:
            self._slider.setValue(end)
        self._update_time_label(end)
        self.positionChanged.emit(end)

    def _on_media_status(self, status) -> None:
        if self._player is None:
            return
        if status == QMediaPlayer.MediaStatus.EndOfMedia and self._playing:
            self._finish_playback()
        elif status == QMediaPlayer.MediaStatus.InvalidMedia:
            # audio could not be played → keep the preview usable on a wall clock
            self._use_wallclock = True
            self._wall_base_ms = self._position_ms
            self._clock.restart()

    def _on_player_duration(self, ms: int) -> None:
        ms = int(ms or 0)
        if ms > 0 and self._duration_ms <= 0:
            self._duration_ms = ms
            self._slider.setRange(0, ms)
            self._update_time_label(self._position_ms)
            self.durationChanged.emit(ms)

    def _on_slider_pressed(self) -> None:
        self._slider_down = True

    def _on_slider_released(self) -> None:
        self._slider_down = False
        self.seek(self._slider.value())

    def _on_slider_moved(self, value: int) -> None:
        self._update_time_label(int(value))
