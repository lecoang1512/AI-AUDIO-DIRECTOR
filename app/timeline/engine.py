"""Audio timeline model operations (pure functions on :class:`SoundDesign`).

All timing is stored in seconds (float).  Conversions to frame-accurate video
references and sample-accurate audio positions are provided here so the UI,
mixer and exporters agree on rounding.
"""

from __future__ import annotations

from typing import Any, Iterable, Optional

from app.core.models import (
    TRACK_ORDER,
    AudioClip,
    AutomationPoint,
    SoundDesign,
    TrackInfo,
    clone_dataclass,
    default_tracks,
    find_clip,
    find_track,
)
from app.core.util import clamp, new_id

MIN_CLIP_DURATION = 0.05
EDITABLE_FIELDS = {
    "name", "start", "duration", "in_point", "gain_db", "fade_in", "fade_out", "fade_curve",
    "pitch_semitones", "pan", "loop", "loop_crossfade", "intensity", "enabled", "status",
    "reason", "locked", "asset_id", "source_path", "track",
}


# ---------------------------------------------------------------------------
# Time helpers
# ---------------------------------------------------------------------------

def time_to_samples(seconds: float, sample_rate: int) -> int:
    return int(round(float(seconds) * float(sample_rate)))


def time_to_frame(seconds: float, fps: float) -> int:
    return int(round(float(seconds) * float(fps or 25.0)))


def ensure_tracks(design: SoundDesign) -> None:
    """Make sure the six standard tracks exist and are in order."""
    existing = {t.id for t in design.tracks}
    for track in default_tracks():
        if track.id not in existing:
            design.tracks.append(track)
    design.tracks.sort(key=lambda t: TRACK_ORDER.index(t.id) if t.id in TRACK_ORDER else 99)


# ---------------------------------------------------------------------------
# Clip operations
# ---------------------------------------------------------------------------

def add_clip(design: SoundDesign, clip: AudioClip) -> AudioClip:
    design.clips.append(clip)
    return clip


def remove_clip(design: SoundDesign, clip_id: str) -> bool:
    before = len(design.clips)
    design.clips = [c for c in design.clips if c.id != clip_id]
    return len(design.clips) != before


def duplicate_clip(design: SoundDesign, clip_id: str, time_offset: float = 0.5) -> Optional[AudioClip]:
    clip = find_clip(design, clip_id)
    if clip is None:
        return None
    copy = clone_dataclass(clip)
    copy.id = new_id("cl_")
    copy.start = max(0.0, clip.start + time_offset)
    design.clips.append(copy)
    return copy


def split_clip(design: SoundDesign, clip_id: str, at_time: float, min_gap: float = 0.05) -> Optional[tuple[AudioClip, AudioClip]]:
    clip = find_clip(design, clip_id)
    if clip is None or not (clip.start + min_gap <= at_time <= clip.end - min_gap):
        return None
    left_duration = at_time - clip.start
    right = clone_dataclass(clip)
    right.id = new_id("cl_")
    right.start = at_time
    right.duration = clip.duration - left_duration
    right.in_point = clip.in_point + left_duration
    right.fade_in = min(0.01, right.duration * 0.2)
    clip.duration = left_duration
    clip.fade_out = min(0.01, clip.duration * 0.2)
    design.clips.append(right)
    return clip, right


def clamp_clip(clip: AudioClip, timeline_duration: Optional[float] = None) -> AudioClip:
    clip.start = max(0.0, float(clip.start))
    clip.duration = max(MIN_CLIP_DURATION, float(clip.duration))
    if timeline_duration and timeline_duration > 0:
        clip.start = min(clip.start, max(0.0, timeline_duration - MIN_CLIP_DURATION))
        clip.duration = min(clip.duration, max(MIN_CLIP_DURATION, timeline_duration - clip.start))
    clip.in_point = max(0.0, float(clip.in_point))
    clip.gain_db = float(clamp(clip.gain_db, -60.0, 12.0))
    clip.fade_in = max(0.0, float(clip.fade_in))
    clip.fade_out = max(0.0, float(clip.fade_out))
    if clip.fade_in + clip.fade_out > clip.duration and clip.fade_in + clip.fade_out > 0:
        scale = clip.duration / (clip.fade_in + clip.fade_out)
        clip.fade_in *= scale
        clip.fade_out *= scale
    clip.pitch_semitones = float(clamp(clip.pitch_semitones, -24.0, 24.0))
    clip.pan = float(clamp(clip.pan, -1.0, 1.0))
    clip.intensity = float(clamp(clip.intensity, 0.0, 1.0))
    clip.loop_crossfade = float(clamp(clip.loop_crossfade, 0.0, 5.0))
    if clip.fade_curve not in ("linear", "equal_power"):
        clip.fade_curve = "equal_power"
    return clip


def apply_clip_changes(design: SoundDesign, clip_id: str, changes: dict[str, Any], timeline_duration: Optional[float] = None) -> Optional[AudioClip]:
    clip = find_clip(design, clip_id)
    if clip is None:
        return None
    for key, value in changes.items():
        if key in EDITABLE_FIELDS and value is not None:
            setattr(clip, key, value)
    return clamp_clip(clip, timeline_duration)


def overlaps_in_track(design: SoundDesign, clip: AudioClip, exclude_id: Optional[str] = None) -> list[AudioClip]:
    return [
        other for other in design.clips
        if other.id != clip.id and other.id != exclude_id and other.track == clip.track
        and other.enabled and clip.enabled and other.start < clip.end - 1e-3 and other.end > clip.start + 1e-3
    ]


def clips_in_range(design: SoundDesign, t0: float, t1: float, tracks: Optional[Iterable[str]] = None) -> list[AudioClip]:
    track_set = set(tracks) if tracks else None
    return [
        c for c in design.clips
        if c.start < t1 and c.end > t0 and (track_set is None or c.track in track_set)
    ]


# ---------------------------------------------------------------------------
# Track operations
# ---------------------------------------------------------------------------

def set_track_flags(
    design: SoundDesign,
    track_id: str,
    muted: Optional[bool] = None,
    solo: Optional[bool] = None,
    gain_db: Optional[float] = None,
) -> Optional[TrackInfo]:
    track = find_track(design, track_id)
    if track is None:
        return None
    if muted is not None:
        track.muted = bool(muted)
    if solo is not None:
        track.solo = bool(solo)
    if gain_db is not None:
        track.gain_db = float(clamp(gain_db, -60.0, 12.0))
    return track


def set_track_automation(design: SoundDesign, track_id: str, points: Iterable[tuple[float, float]]) -> Optional[TrackInfo]:
    track = find_track(design, track_id)
    if track is None:
        return None
    track.automation = [AutomationPoint(time=float(t), gain_db=float(g)) for t, g in sorted(points)]
    return track


def active_timeline_clips(design: SoundDesign) -> list[AudioClip]:
    return [c for c in sorted(design.clips, key=lambda c: c.start) if c.enabled and c.status == "approved"]
