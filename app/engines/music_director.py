"""AI Music Director.

For every scene the director:
1. Reads the scene mood / importance (AI analysis or heuristics) and optional
   LLM music hints.
2. Queries the user's own music library (mood + energy + duration scoring).
3. Places the track on A3 with natural equal-power crossfade fades, looping the
   asset with crossfade when it is shorter than the scene.
4. Lowers the level automatically during dialogue (handled by the mixer's
   ducking bus, configured by the preset), boosts intensity for high-importance
   scenes and skips music when the analysis says silence is stronger.

No music is ever downloaded - only the user's licensed library is used.
"""

from __future__ import annotations

from typing import Any, Optional, Sequence

from app.audio.library import AudioLibrary, SearchHit
from app.core.models import (
    STATUS_APPROVED,
    STATUS_PROPOSED,
    SOURCE_KIND_ASSET,
    AnalysisResult,
    AudioClip,
    Scene,
)
from app.core.labels_vi import emotion_vi, mood_vi
from app.core.util import clamp
from app.engines.emotion_analyzer import moods_for_emotion, normalize_emotion, normalize_mood


def _window(scene: Scene, range_: Optional[tuple[float, float]]) -> Optional[tuple[float, float]]:
    if range_ is None:
        return scene.start, scene.end
    a = max(scene.start, float(range_[0]))
    b = min(scene.end, float(range_[1]))
    return (a, b) if (b - a) >= 0.5 else None


def hint_for_scene(analysis: AnalysisResult, scene: Scene) -> Optional[dict]:
    for hint in analysis.music_hints or []:
        try:
            if float(hint.get("start", 0.0)) < scene.end and float(hint.get("end", 0.0)) > scene.start:
                return hint
        except (TypeError, ValueError):
            continue
    return None


def plan_music(
    analysis: AnalysisResult,
    preset: dict,
    library: AudioLibrary,
    timeline_duration: float,
    variant: int = 0,
    range_: Optional[tuple[float, float]] = None,
    exclude_assets: Optional[set[str]] = None,
    mode: str = "auto",
) -> tuple[list[AudioClip], list[str]]:
    clips: list[AudioClip] = []
    notes: list[str] = []
    if not analysis or not analysis.scenes:
        return clips, notes
    if not preset.get("music_enabled", True) or float(preset.get("music_intensity", 0.0)) <= 0:
        return clips, notes

    status = STATUS_APPROVED if mode == "auto" else STATUS_PROPOSED
    base_intensity = float(preset.get("music_intensity", 0.5))
    transition = float(preset.get("transition_seconds", 0.8))
    exclude = set(exclude_assets or [])
    used: set[str] = set()
    missing_note_added = False

    for scene in analysis.scenes:
        window = _window(scene, range_)
        if window is None:
            continue
        w0, w1 = window
        wlen = w1 - w0
        if not scene.music_needed:
            notes.append(f"Cảnh {scene.index + 1}: bỏ nhạc — phân tích cho thấy im lặng hiệu quả hơn ở cảnh này.")
            continue

        hint = hint_for_scene(analysis, scene)
        emotions = {normalize_emotion(scene.emotion)}
        moods: list[str] = []
        if hint:
            mood_hint = normalize_mood(hint.get("mood"))
            if mood_hint:
                moods.append(mood_hint)
        moods += moods_for_emotion(scene.emotion)
        if normalize_mood(scene.mood) and scene.source == "ai-vision":
            moods.append(normalize_mood(scene.mood))
        moods = [m for m in dict.fromkeys(moods) if m]

        scene_intensity = base_intensity
        if hint:
            scene_intensity = base_intensity * (0.6 + 0.4 * float(hint.get("intensity", 0.6)))
        # High-importance scenes get a little more music energy.
        scene_intensity = clamp(scene_intensity * (0.85 + 0.3 * float(scene.importance)), 0.0, 1.0)
        target_energy = clamp(0.25 + 0.45 * float(scene.energy) + 0.3 * scene_intensity, 0.0, 1.0)

        hits = library.search(kind="music", query=" ".join(moods), moods=moods, energy_target=target_energy, limit=12)
        if not hits:
            hits = library.search(kind="music", query="", limit=12)
        if exclude:
            filtered = [h for h in hits if h.asset.id not in exclude]
            if filtered:
                hits = filtered
        if not hits:
            if not missing_note_added:
                notes.append("Thư viện chưa có nhạc — hãy nhập nhạc bản quyền hợp lệ của bạn để bật nhạc nền.")
                missing_note_added = True
            continue

        def rank(hit: SearchHit) -> tuple:
            unused = 1 if hit.asset.id in used else 0
            fits = 0.5 if hit.asset.duration >= wlen else 0.0
            loop_bonus = 0.15 if hit.asset.loopable else 0.0
            return (unused, -(hit.score + fits + loop_bonus), hit.asset.name.lower())

        ranked = sorted(hits, key=rank)
        pick_index = 0
        if variant:
            pick_index = int(variant) % min(len(ranked), 5)
        asset = ranked[pick_index].asset
        used.add(asset.id)

        clip_gain = clamp(-22.0 + 14.0 * scene_intensity + 2.0 * float(scene.energy), -30.0, -6.0)
        fade = min(transition, wlen * 0.3, max(0.05, float(asset.duration or 1.0) * 0.25))
        need_loop = float(asset.duration or 0.0) < wlen - 0.05
        loop_xfade = min(0.8, float(asset.duration or 1.0) * 0.25) if float(asset.duration or 0.0) > 1.5 else 0.1
        clip = AudioClip(
            track="A3",
            asset_id=asset.id,
            source_path=asset.path,
            name=asset.name,
            start=round(w0, 3),
            duration=round(wlen, 3),
            in_point=0.0,
            gain_db=round(clip_gain, 1),
            fade_in=round(fade, 3),
            fade_out=round(fade, 3),
            fade_curve="equal_power",
            loop=bool(need_loop),
            loop_crossfade=round(loop_xfade, 2),
            intensity=round(scene_intensity, 2),
            reason=(
                f"Nhạc cho cảnh {scene.index + 1} ({emotion_vi(normalize_emotion(scene.emotion))}): "
                f"tâm trạng '{mood_vi(moods[0]) if moods else 'tùy chọn'}', năng lượng mục tiêu {target_energy:.2f} → "
                f"'{asset.name}'" + (" (lặp để phủ hết cảnh)." if need_loop else ".")
            ),
            role="music",
            source_kind=SOURCE_KIND_ASSET,
            status=status,
        )
        clips.append(clip)
    return clips, notes
