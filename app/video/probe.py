"""Video probing via ffprobe."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.audio import io
from app.core.models import VideoInfo


class VideoProbeError(RuntimeError):
    pass


def _parse_ratio(value: str | None) -> float:
    if not value:
        return 0.0
    try:
        if "/" in str(value):
            num, den = str(value).split("/", 1)
            den_f = float(den)
            return float(num) / den_f if den_f else 0.0
        return float(value)
    except (TypeError, ValueError, ZeroDivisionError):
        return 0.0


def probe_video(path: Path | str, config: Any = None) -> VideoInfo:
    """Probe a video file and build a :class:`VideoInfo`. Requires ffprobe."""
    ffprobe = getattr(config, "ffprobe", "ffprobe") if config else "ffprobe"
    path = Path(path).expanduser().resolve()
    if not path.is_file():
        raise VideoProbeError(f"Video file not found: {path}")
    try:
        data = io.probe_media(path, ffprobe)
    except io.AudioIOError as exc:
        raise VideoProbeError(str(exc)) from exc
    streams = data.get("streams", [])
    video = None
    for stream in streams:
        if stream.get("codec_type") != "video":
            continue
        if stream.get("disposition", {}).get("attached_pic"):
            continue
        video = stream
        break
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if video is None:
        raise VideoProbeError(f"No video stream found in {path.name}")

    fmt = data.get("format", {})
    duration = 0.0
    for candidate in (fmt.get("duration"), video.get("duration")):
        try:
            duration = float(candidate)
            if duration > 0:
                break
        except (TypeError, ValueError):
            continue
    fps = _parse_ratio(video.get("avg_frame_rate")) or _parse_ratio(video.get("r_frame_rate")) or 0.0
    if fps <= 0 or fps > 240:
        fps = 25.0
    frame_count = 0
    try:
        frame_count = int(video.get("nb_frames") or 0)
    except (TypeError, ValueError):
        frame_count = 0
    if frame_count <= 0 and duration > 0:
        frame_count = int(round(duration * fps))
    rotation = 0
    for side in video.get("side_data_list", []) or []:
        if "rotation" in side:
            try:
                rotation = int(round(float(side["rotation"])))
            except (TypeError, ValueError):
                pass
    if not rotation:
        try:
            rotation = int(round(float(video.get("tags", {}).get("rotate", 0) or 0)))
        except (TypeError, ValueError):
            rotation = 0

    has_audio = audio is not None
    sample_rate = 48000
    channels = 2
    audio_codec = ""
    if audio is not None:
        audio_codec = str(audio.get("codec_name", ""))
        try:
            sample_rate = int(audio.get("sample_rate") or 48000)
        except (TypeError, ValueError):
            sample_rate = 48000
        try:
            channels = int(audio.get("channels") or 2)
        except (TypeError, ValueError):
            channels = 2
    try:
        bit_rate = int(float(fmt.get("bit_rate") or 0))
    except (TypeError, ValueError):
        bit_rate = 0

    return VideoInfo(
        path=str(path),
        duration=max(0.0, float(duration)),
        fps=float(fps),
        width=int(video.get("width") or 0),
        height=int(video.get("height") or 0),
        video_codec=str(video.get("codec_name", "")),
        audio_codec=audio_codec,
        has_video=True,
        has_audio=has_audio,
        sample_rate=sample_rate,
        channels=channels,
        frame_count=frame_count,
        size_bytes=path.stat().st_size,
        bit_rate=bit_rate,
        rotation=rotation,
    )
