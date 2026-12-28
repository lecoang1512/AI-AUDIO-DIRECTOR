"""Sound design orchestration: base design, Auto / Director modes, section regeneration."""

from __future__ import annotations

from typing import Any, Iterable, Optional

from app.audio.library import AudioLibrary
from app.core.models import (
    TRACK_ORDER,
    STATUS_APPROVED,
    STATUS_PROPOSED,
    STATUS_REJECTED,
    SOURCE_KIND_SYNTH,
    SOURCE_KIND_VIDEO_AUDIO,
    SOURCE_KIND_VIDEO_AUDIO_PROCESSED,
    AudioClip,
    DuckingSettings,
    Project,
    SoundDesign,
    default_tracks,
    find_clip,
    find_track,
)
from app.core.presets import (
    get_design_preset,
    mastering_settings_from_preset,
    voice_settings_from_profile,
)
from app.core.util import clamp, now_iso, run_with_progress
from app.engines import ambient_designer, music_director, sfx_selector

DIALOGUE_ROLES = ("dialogue", "dialogue_processed")
GENERATED_TRACKS = ["A3", "A4", "A5", "A6"]


def _allow_sfx_synth(library: AudioLibrary) -> bool:
    """Whether the SFX designer may synthesise SFX by code when the library has no match."""
    config = getattr(library, "config", None)
    if config is None:
        return True
    return bool(getattr(config, "synth_sfx", True))


# ---------------------------------------------------------------------------
# Dialogue clips / base design
# ---------------------------------------------------------------------------

def _ensure_tracks(design: SoundDesign) -> None:
    existing = {t.id for t in design.tracks}
    for track in default_tracks():
        if track.id not in existing:
            design.tracks.append(track)
    design.tracks.sort(key=lambda t: TRACK_ORDER.index(t.id) if t.id in TRACK_ORDER else 99)


def sync_dialogue_clips(project: Project, design: SoundDesign) -> None:
    """(Re)build the A1 raw dialogue clip and the A2 enhanced dialogue clip."""
    _ensure_tracks(design)
    design.clips = [c for c in design.clips if c.role not in DIALOGUE_ROLES]
    video = project.video
    if video is None or not video.path or not video.has_audio or video.duration <= 0:
        return
    raw_clip = AudioClip(
        track="A1", asset_id=None, source_path=video.path, name="Original dialogue",
        start=0.0, duration=round(float(video.duration), 3), role="dialogue",
        source_kind=SOURCE_KIND_VIDEO_AUDIO, status=STATUS_APPROVED,
        reason="Âm thanh gốc của video (giọng gốc chưa xử lý — dùng khi tắt tăng cường giọng nói).",
    )
    design.clips.insert(0, raw_clip)
    track_a1 = find_track(design, "A1")
    if design.voice.enabled:
        if track_a1:
            track_a1.muted = True
        processed = AudioClip(
            track="A2", asset_id=None, source_path=video.path, name="Enhanced dialogue",
            start=0.0, duration=round(float(video.duration), 3), role="dialogue_processed",
            source_kind=SOURCE_KIND_VIDEO_AUDIO_PROCESSED, status=STATUS_APPROVED,
            reason=f"Giọng nói đã tăng cường bằng AI (hồ sơ '{design.voice.profile}'): khử ồn, khử ù, EQ, nén, chuẩn hoá âm lượng.",
        )
        design.clips.insert(1, processed)
        track_a2 = find_track(design, "A2")
        if track_a2:
            track_a2.muted = False
    else:
        if track_a1:
            track_a1.muted = False
        track_a2 = find_track(design, "A2")
        if track_a2:
            track_a2.muted = True


def build_base_design(project: Project, preset_id: Optional[str] = None, mode: str = "auto") -> SoundDesign:
    preset = get_design_preset(preset_id or (project.design.preset_id if project.design else None))
    design = SoundDesign(preset_id=preset["id"], mode=mode if mode in ("auto", "director") else "auto")
    design.tracks = default_tracks()
    design.voice = voice_settings_from_profile(preset.get("voice_profile", "clean"))
    design.master = mastering_settings_from_preset(preset.get("mastering_preset", "youtube"))
    design.ducking = DuckingSettings(
        enabled=True,
        music_db=float(preset.get("music_duck_db", -12.0)),
        ambient_db=float(preset.get("ambient_duck_db", -6.0)),
        cinematic_db=float(preset.get("cinematic_duck_db", 0.0)),
        sfx_db=float(preset.get("sfx_duck_db", -4.0)),
    )
    design.stats = {"dialogue_enabled": True, "dialogue_gain_db": 0.0}
    sync_dialogue_clips(project, design)
    return design


def apply_dialogue_settings(
    project: Project,
    dialogue_enabled: Optional[bool] = None,
    voice_enabled: Optional[bool] = None,
    dialogue_gain_db: Optional[float] = None,
) -> SoundDesign:
    """Điều khiển âm thanh gốc của video (giọng gốc): bật/tắt, tăng cường AI, âm lượng.

    Trạng thái được lưu trong ``design.stats`` (dialogue_enabled, dialogue_gain_db) và
    đồng bộ track A1/A2 (clip, mute, gain) để mixer render đúng.
    """
    design = project.design
    if design is None:
        raise ValueError("There is no sound design yet.")
    stats = design.stats if isinstance(design.stats, dict) else {}
    design.stats = stats
    enabled = bool(stats.get("dialogue_enabled", True)) if dialogue_enabled is None else bool(dialogue_enabled)
    voice_on = bool(design.voice.enabled) if voice_enabled is None else bool(voice_enabled)
    gain = float(stats.get("dialogue_gain_db", 0.0)) if dialogue_gain_db is None else float(dialogue_gain_db)
    gain = float(clamp(gain, -24.0, 12.0))
    design.voice.enabled = voice_on
    sync_dialogue_clips(project, design)
    for track_id in ("A1", "A2"):
        track = find_track(design, track_id)
        if track is not None:
            track.gain_db = gain
            if not enabled:
                track.muted = True
    stats["dialogue_enabled"] = enabled
    stats["dialogue_gain_db"] = gain
    return design


# ---------------------------------------------------------------------------
# Full generation
# ---------------------------------------------------------------------------

def generate_sound_design(
    project: Project,
    library: AudioLibrary,
    preset_id: Optional[str] = None,
    mode: str = "auto",
    variant: int = 0,
    progress=None,
) -> SoundDesign:
    if project.video is None or not project.video.path:
        raise ValueError("Import a video first.")
    if project.analysis is None or not project.analysis.scenes:
        raise ValueError("Run 'Analyze Video' before generating a sound design.")
    preset = get_design_preset(preset_id or (project.design.preset_id if project.design else None))
    mode = mode if mode in ("auto", "director") else "auto"
    design = build_base_design(project, preset["id"], mode)
    duration = float(project.video.duration)
    analysis = project.analysis

    run_with_progress(progress, 10, "Music director is planning the score…")
    music_clips, notes_music = music_director.plan_music(analysis, preset, library, duration, variant=variant, mode=mode)
    run_with_progress(progress, 45, "Sound effect designer is spotting effects…")
    sfx_clips, notes_sfx = sfx_selector.plan_sfx(
        analysis, preset, library, duration, variant=variant, mode=mode, allow_synth=_allow_sfx_synth(library),
    )
    run_with_progress(progress, 75, "Ambient designer is building the sound beds…")
    ambient_clips, notes_ambient = ambient_designer.plan_ambient(analysis, preset, library, duration, variant=variant, mode=mode)

    design.clips.extend(music_clips + sfx_clips + ambient_clips)
    design.notes = (notes_music + notes_sfx + notes_ambient)[:20]
    design.stats = {
        "generated_at": now_iso(),
        "preset_name": preset.get("name", preset["id"]),
        "mode": mode,
        "scene_count": len(analysis.scenes),
        "music_clips": len(music_clips),
        "sfx_clips": len(sfx_clips),
        "synth_sfx_clips": sum(1 for c in sfx_clips if c.source_kind == SOURCE_KIND_SYNTH),
        "ambient_clips": len(ambient_clips),
        "cinematic_clips": sum(1 for c in sfx_clips if c.role == "cinematic"),
        "variant": variant,
        "dialogue_enabled": True,
        "dialogue_gain_db": 0.0,
    }
    run_with_progress(progress, 100, "Sound design ready")
    return design


# ---------------------------------------------------------------------------
# Regenerate a section
# ---------------------------------------------------------------------------

def _overlaps_range(clip: AudioClip, t0: float, t1: float) -> bool:
    return clip.start < t1 and clip.end > t0


def regenerate_range(
    project: Project,
    library: AudioLibrary,
    t0: float,
    t1: float,
    tracks: Optional[Iterable[str]] = None,
    variant: int = 1,
) -> SoundDesign:
    design = project.design
    if design is None:
        raise ValueError("There is no sound design to regenerate.")
    if project.analysis is None or not project.analysis.scenes:
        raise ValueError("Video analysis is required to regenerate sections.")
    preset = get_design_preset(design.preset_id)
    track_set = set(tracks) if tracks else set(GENERATED_TRACKS)
    track_set &= set(GENERATED_TRACKS)
    duration = float(project.video.duration)
    t0 = max(0.0, min(float(t0), duration))
    t1 = max(t0 + 0.1, min(float(t1), duration))

    def targeted(clip: AudioClip) -> bool:
        return clip.track in track_set and clip.role not in DIALOGUE_ROLES and _overlaps_range(clip, t0, t1)

    design.clips = [c for c in design.clips if not targeted(c)]
    exclude = {c.asset_id for c in design.clips if c.asset_id and c.track in track_set}
    mode = design.mode
    new_clips: list[AudioClip] = []
    if "A3" in track_set:
        music_clips, notes = music_director.plan_music(
            project.analysis, preset, library, duration, variant=variant,
            range_=(t0, t1), exclude_assets=exclude, mode=mode,
        )
        new_clips += music_clips
        design.notes.extend(notes)
    if "A4" in track_set or "A6" in track_set:
        sfx_clips, notes = sfx_selector.plan_sfx(
            project.analysis, preset, library, duration, variant=variant,
            range_=(t0, t1), exclude_assets=exclude, mode=mode, allow_synth=_allow_sfx_synth(library),
        )
        new_clips += [c for c in sfx_clips if c.track in track_set]
        design.notes.extend(notes)
    if "A5" in track_set:
        ambient_clips, notes = ambient_designer.plan_ambient(
            project.analysis, preset, library, duration, variant=variant,
            range_=(t0, t1), exclude_assets=exclude, mode=mode,
        )
        new_clips += ambient_clips
        design.notes.extend(notes)

    design.clips.extend(new_clips)
    design.notes = design.notes[-24:]
    design.stats["regenerated_at"] = now_iso()
    design.stats["last_regenerated_range"] = [round(t0, 2), round(t1, 2)]
    design.stats["last_regenerated_tracks"] = sorted(track_set)
    return design


# ---------------------------------------------------------------------------
# Director mode decisions + settings
# ---------------------------------------------------------------------------

def apply_director_decisions(design: SoundDesign, decisions: dict[str, bool]) -> int:
    """Apply approve/reject decisions for proposed clips. Returns number changed."""
    changed = 0
    for clip_id, approved in decisions.items():
        clip = find_clip(design, clip_id)
        if clip is None or clip.role in DIALOGUE_ROLES:
            continue
        new_status = STATUS_APPROVED if approved else STATUS_REJECTED
        if clip.status != new_status:
            clip.status = new_status
            changed += 1
    return changed


def approve_all_proposed(design: SoundDesign) -> int:
    return apply_director_decisions(
        design,
        {c.id: True for c in design.clips if c.status == STATUS_PROPOSED and c.role not in DIALOGUE_ROLES},
    )


def apply_design_settings(project: Project, changes: dict[str, Any]) -> SoundDesign:
    """Update preset/mode/voice/mastering fields of an existing design.

    Changing the preset does NOT regenerate clips (the user can press Generate
    again for that); it updates mastering, voice profile, ducking and notes.
    """
    design = project.design
    if design is None:
        raise ValueError("There is no sound design yet.")
    preset_changed = False
    if changes.get("preset_id"):
        preset = get_design_preset(changes["preset_id"])
        if preset["id"] != design.preset_id:
            design.preset_id = preset["id"]
            preset_changed = True
            design.voice = voice_settings_from_profile(preset.get("voice_profile", "clean"), enabled=design.voice.enabled)
            design.master = mastering_settings_from_preset(preset.get("mastering_preset", "youtube"))
            design.ducking = DuckingSettings(
                enabled=True,
                music_db=float(preset.get("music_duck_db", -12.0)),
                ambient_db=float(preset.get("ambient_duck_db", -6.0)),
                cinematic_db=float(preset.get("cinematic_duck_db", 0.0)),
                sfx_db=float(preset.get("sfx_duck_db", -4.0)),
            )
    if changes.get("mode") in ("auto", "director"):
        design.mode = changes["mode"]
    if changes.get("voice_enabled") is not None:
        design.voice.enabled = bool(changes["voice_enabled"])
    if changes.get("voice_profile"):
        enabled = design.voice.enabled if changes.get("voice_enabled") is None else bool(changes["voice_enabled"])
        design.voice = voice_settings_from_profile(changes["voice_profile"], enabled=enabled)
    if changes.get("mastering_preset"):
        design.master = mastering_settings_from_preset(changes["mastering_preset"])
    for field_name in ("target_lufs", "true_peak_db", "highpass_hz"):
        if changes.get(field_name) is not None:
            setattr(design.master, field_name, float(changes[field_name]))
    if changes.get("limiter") is not None:
        design.master.limiter = bool(changes["limiter"])
    apply_dialogue_settings(
        project,
        dialogue_enabled=changes.get("dialogue_enabled"),
        voice_enabled=design.voice.enabled,
        dialogue_gain_db=changes.get("dialogue_gain_db"),
    )
    if preset_changed:
        design.notes.append(
            f"Đã đổi preset sang '{get_design_preset(design.preset_id).get('name')}' — cài đặt mastering/giọng đã cập nhật. "
            "Bấm Generate Sound Design để tạo lại các clip theo preset mới."
        )
        design.notes = design.notes[-24:]
    return design
