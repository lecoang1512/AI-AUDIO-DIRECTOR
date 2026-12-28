"""Shared project data model.

Every engine (analysis, music direction, SFX, ambience, voice, mixing, exporting)
reads and writes these dataclasses.  All of them serialise to plain JSON so a
project file (``*.aadproj``) is human readable and forward compatible.
"""

from __future__ import annotations

import dataclasses
import types
import typing
from dataclasses import dataclass, field
from typing import Any, Optional

from app.core.util import new_id, now_iso

SCHEMA_VERSION = 1

TRACK_ORDER = ["A1", "A2", "A3", "A4", "A5", "A6"]
TRACK_DEFINITIONS = {
    "A1": ("A1 Main Dialogue", "dialogue"),
    "A2": ("A2 Voice Processing", "voice"),
    "A3": ("A3 Background Music", "music"),
    "A4": ("A4 Sound Effects", "sfx"),
    "A5": ("A5 Ambient Sound", "ambient"),
    "A6": ("A6 Cinematic Layers", "cinematic"),
}
TRACK_NAMES = {k: v[0] for k, v in TRACK_DEFINITIONS.items()}
TRACK_ROLE = {k: v[1] for k, v in TRACK_DEFINITIONS.items()}

STATUS_APPROVED = "approved"
STATUS_PROPOSED = "proposed"
STATUS_REJECTED = "rejected"

SOURCE_KIND_ASSET = "asset"
SOURCE_KIND_VIDEO_AUDIO = "video_audio"
SOURCE_KIND_VIDEO_AUDIO_PROCESSED = "video_audio_processed"
SOURCE_KIND_SYNTH = "synth"  # SFX synthesised by code (app/audio/sfx_synth.py)

EMOTIONS = [
    "happy", "sad", "exciting", "suspenseful", "dramatic", "funny",
    "inspirational", "calm", "tense", "neutral",
]


# ---------------------------------------------------------------------------
# Video / audio metadata
# ---------------------------------------------------------------------------

@dataclass
class VideoInfo:
    path: str = ""
    duration: float = 0.0
    fps: float = 0.0
    width: int = 0
    height: int = 0
    video_codec: str = ""
    audio_codec: str = ""
    has_video: bool = True
    has_audio: bool = False
    sample_rate: int = 48000
    channels: int = 2
    frame_count: int = 0
    size_bytes: int = 0
    bit_rate: int = 0
    rotation: int = 0


@dataclass
class TranscriptSegment:
    index: int = 0
    start: float = 0.0
    end: float = 0.0
    text: str = ""
    speaker: str = "Speaker 1"
    confidence: float = 1.0
    emphasis: float = 0.0
    is_key_statement: bool = False
    emotion: str = "neutral"


@dataclass
class Scene:
    index: int = 0
    start: float = 0.0
    end: float = 0.0
    start_frame: int = 0
    end_frame: int = 0
    thumbnail: str = ""
    description: str = ""
    location: str = ""
    environment: str = "unknown"
    indoor: Optional[bool] = None
    people: list[str] = field(default_factory=list)
    objects: list[str] = field(default_factory=list)
    actions: list[str] = field(default_factory=list)
    vehicles: list[str] = field(default_factory=list)
    nature: list[str] = field(default_factory=list)
    machines: list[str] = field(default_factory=list)
    transitions: list[str] = field(default_factory=list)
    events: list[str] = field(default_factory=list)
    emotion: str = "neutral"
    emotion_confidence: float = 0.0
    mood: str = "neutral"
    energy: float = 0.5
    importance: float = 0.5
    dialogue_present: bool = False
    dialogue_density: float = 0.0
    music_needed: bool = True
    sfx_moments: list[dict] = field(default_factory=list)
    features: dict = field(default_factory=dict)
    notes: str = ""
    source: str = "heuristic"
    motion: float = 0.0


@dataclass
class AnalysisResult:
    video_hash: str = ""
    analyzed_at: str = ""
    analyzer_version: str = ""
    duration: float = 0.0
    scenes: list[Scene] = field(default_factory=list)
    transcript: list[TranscriptSegment] = field(default_factory=list)
    speakers: list[str] = field(default_factory=list)
    summary: str = ""
    emotional_arc: str = ""
    key_moments: list[dict] = field(default_factory=list)
    music_hints: list[dict] = field(default_factory=list)
    sfx_hints: list[dict] = field(default_factory=list)
    motion_curve: list[dict] = field(default_factory=list)
    environment_summary: str = ""
    provider_info: dict = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Library asset
# ---------------------------------------------------------------------------

@dataclass
class AudioAsset:
    id: str = field(default_factory=lambda: new_id("as_"))
    path: str = ""
    name: str = ""
    kind: str = "sfx"  # music | sfx | ambient
    category: str = ""
    duration: float = 0.0
    bpm: Optional[float] = None
    mood: str = ""
    energy: float = 0.5
    tags: list[str] = field(default_factory=list)
    sample_rate: int = 0
    channels: int = 0
    bit_depth: int = 0
    loudness_lufs: Optional[float] = None
    loopable: bool = False
    license: str = ""
    attribution: str = ""
    source: str = ""
    created_at: str = field(default_factory=now_iso)
    fingerprint: str = ""
    notes: str = ""


# ---------------------------------------------------------------------------
# Sound design (timeline)
# ---------------------------------------------------------------------------

@dataclass
class AutomationPoint:
    time: float = 0.0
    gain_db: float = 0.0


@dataclass
class TrackInfo:
    id: str = "A1"
    name: str = "A1 Main Dialogue"
    role: str = "dialogue"
    gain_db: float = 0.0
    muted: bool = False
    solo: bool = False
    automation: list[AutomationPoint] = field(default_factory=list)


def default_tracks() -> list[TrackInfo]:
    return [TrackInfo(id=tid, name=TRACK_NAMES[tid], role=TRACK_ROLE[tid]) for tid in TRACK_ORDER]


@dataclass
class AudioClip:
    id: str = field(default_factory=lambda: new_id("cl_"))
    track: str = "A4"
    asset_id: Optional[str] = None
    source_path: str = ""
    name: str = ""
    start: float = 0.0
    duration: float = 0.0
    in_point: float = 0.0
    gain_db: float = 0.0
    fade_in: float = 0.0
    fade_out: float = 0.0
    fade_curve: str = "equal_power"  # linear | equal_power
    pitch_semitones: float = 0.0
    pan: float = 0.0
    loop: bool = False
    loop_crossfade: float = 0.5
    intensity: float = 0.5
    reason: str = ""
    role: str = ""  # music | sfx | ambient | cinematic | dialogue | dialogue_processed
    sfx_category: str = ""
    source_kind: str = SOURCE_KIND_ASSET
    status: str = STATUS_APPROVED
    enabled: bool = True
    locked: bool = False

    @property
    def end(self) -> float:
        return self.start + self.duration

    def overlaps(self, t0: float, t1: float) -> bool:
        return self.start < t1 and self.end > t0


@dataclass
class DuckingSettings:
    enabled: bool = True
    music_db: float = -12.0
    ambient_db: float = -6.0
    cinematic_db: float = 0.0
    sfx_db: float = -4.0
    threshold_db: float = -45.0
    attack: float = 0.08
    release: float = 0.35


@dataclass
class MasteringSettings:
    preset: str = "youtube"
    target_lufs: float = -14.0
    true_peak_db: float = -1.0
    sample_rate: int = 48000
    bit_depth: int = 24
    highpass_hz: float = 25.0
    limiter: bool = True


@dataclass
class VoiceSettings:
    enabled: bool = True
    profile: str = "clean"
    denoise: bool = True
    denoise_strength: float = 0.5
    hum_removal: bool = True
    hum_freq: float = 0.0  # 0 = auto (50/60 Hz)
    eq: bool = True
    presence_db: float = 2.0
    lowmid_cut_db: float = -1.5
    compressor: bool = True
    comp_ratio: float = 2.5
    comp_threshold_db: float = -18.0
    deess: bool = True
    deess_strength: float = 0.5
    normalize_lufs: Optional[float] = -16.0
    highpass_hz: float = 80.0


@dataclass
class SoundDesign:
    preset_id: str = "youtube_education"
    mode: str = "auto"
    tracks: list[TrackInfo] = field(default_factory=default_tracks)
    clips: list[AudioClip] = field(default_factory=list)
    ducking: DuckingSettings = field(default_factory=DuckingSettings)
    master: MasteringSettings = field(default_factory=MasteringSettings)
    voice: VoiceSettings = field(default_factory=VoiceSettings)
    notes: list[str] = field(default_factory=list)
    stats: dict = field(default_factory=dict)


@dataclass
class ProjectSettings:
    sample_rate: int = 48000
    autosave: bool = True


@dataclass
class Project:
    schema_version: int = SCHEMA_VERSION
    app_version: str = ""
    id: str = field(default_factory=lambda: new_id("pr_"))
    name: str = "Untitled Project"
    created_at: str = field(default_factory=now_iso)
    updated_at: str = field(default_factory=now_iso)
    video: Optional[VideoInfo] = None
    analysis: Optional[AnalysisResult] = None
    design: Optional[SoundDesign] = None
    exports: list[dict] = field(default_factory=list)
    notes: str = ""
    settings: ProjectSettings = field(default_factory=ProjectSettings)


# ---------------------------------------------------------------------------
# Lookup helpers
# ---------------------------------------------------------------------------

def find_clip(design: Optional[SoundDesign], clip_id: str) -> Optional[AudioClip]:
    if design is None:
        return None
    for clip in design.clips:
        if clip.id == clip_id:
            return clip
    return None


def find_track(design: Optional[SoundDesign], track_id: str) -> Optional[TrackInfo]:
    if design is None:
        return None
    for track in design.tracks:
        if track.id == track_id:
            return track
    return None


def active_clips(design: Optional[SoundDesign]) -> list[AudioClip]:
    """Clips that participate in rendering (approved + enabled)."""
    if design is None:
        return []
    return [c for c in design.clips if c.enabled and c.status == STATUS_APPROVED]


# ---------------------------------------------------------------------------
# Serialisation (dataclass <-> JSON-safe dict) without third-party libraries
# ---------------------------------------------------------------------------

def to_dict(obj: Any) -> Any:
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return {f.name: to_dict(getattr(obj, f.name)) for f in dataclasses.fields(obj)}
    if isinstance(obj, dict):
        return {str(k): to_dict(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [to_dict(v) for v in obj]
    if isinstance(obj, (str, int, float, bool)) or obj is None:
        return obj
    return str(obj)


def _is_union(tp: Any) -> bool:
    origin = typing.get_origin(tp)
    return origin is typing.Union or origin is types.UnionType


def _from_value(tp: Any, value: Any) -> Any:
    if value is None:
        return None
    origin = typing.get_origin(tp)
    if origin is None and isinstance(tp, type):
        if dataclasses.is_dataclass(tp):
            if isinstance(value, tp):
                return value
            if not isinstance(value, dict):
                return tp() if _all_defaults(tp) else None
            hints = typing.get_type_hints(tp)
            kwargs: dict[str, Any] = {}
            for f in dataclasses.fields(tp):
                if not f.init:
                    continue
                if f.name in value:
                    kwargs[f.name] = _from_value(hints.get(f.name, Any), value[f.name])
            return tp(**kwargs)
        return value
    if _is_union(tp):
        args = [a for a in typing.get_args(tp) if a is not type(None)]
        for a in args:
            if a is bool and isinstance(value, bool):
                return value
            if a is int and isinstance(value, (int, float)) and not isinstance(value, bool):
                return int(value)
            if a is float and isinstance(value, (int, float)) and not isinstance(value, bool):
                return float(value)
            if a is str and isinstance(value, str):
                return value
            if dataclasses.is_dataclass(a) and isinstance(value, dict):
                return _from_value(a, value)
            if typing.get_origin(a) in (list, dict):
                return _from_value(a, value)
        return value
    if origin in (list, typing.List):
        args = typing.get_args(tp)
        item_tp = args[0] if args else Any
        return [_from_value(item_tp, v) for v in value]
    if origin in (dict, typing.Dict):
        args = typing.get_args(tp)
        val_tp = args[1] if len(args) > 1 else Any
        return {str(k): _from_value(val_tp, v) for k, v in (value or {}).items()}
    return value


def _all_defaults(cls: type) -> bool:
    for f in dataclasses.fields(cls):
        if f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING:  # type: ignore[misc]
            return False
    return True


def from_dict(cls: Any, data: Any) -> Any:
    """Rebuild a dataclass (or nested structure) from a dict produced by ``to_dict``."""
    return _from_value(cls, data)


def clone_dataclass(obj: Any) -> Any:
    return from_dict(type(obj), to_dict(obj))
